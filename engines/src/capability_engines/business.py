"""Evidence-bounded offers and event-sourced cash, commitments and readiness.

Callers own authenticity of local records. This module never contacts a buyer,
grants authority, recognizes revenue from a draft or dispatches a payment.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import re
import unicodedata

from .research import Document, Topics, hash_text

TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,150}")
SHA = re.compile("[a-f0-9]{64}")
CASH_EVENTS = {"collected", "refunded"}
EXTERNAL = CASH_EVENTS | {
    "signed_minimum",
    "earned",
    "order",
    "reply",
    "specification",
    "accepted",
    "cancelled",
}
INTERNAL = {
    "draft",
    "lead",
    "portal",
    "test",
    "sample",
    "internal_trial",
    "proposal",
    "local_check",
}


def require(value, reason):
    if not value:
        raise ValueError(reason)


def utc(value):
    dt = datetime.fromisoformat(value)
    require(dt.tzinfo is not None, "timestamp needs an offset")
    return dt.astimezone(timezone.utc)


def cents(value):
    require(
        type(value) is int and 0 <= value <= 2**53 - 1, "invalid minor currency units"
    )
    return value


def token(value):
    require(
        isinstance(value, str) and TOKEN.fullmatch(value), "expected a short reference"
    )
    return value


def cash_schedule(entries):
    """Check every prefix of each independent deal in one currency.

    Same-time debits need already cleared funds. A tentative buyer invoice
    contributes no coverage. A later prepayment cannot cover an earlier deficit.
    """
    cash = Counter()
    seen = set()
    shortfalls = []
    for e in sorted(entries, key=lambda x: (utc(x["at"]), x["direction"] != "out")):
        event, deal = token(e["id"]), token(e["deal"])
        require(event not in seen, "duplicate cash schedule event")
        seen.add(event)
        direction = e["direction"]
        require(direction in ("in", "out"), "unknown direction")
        amount = cents(e["amount_cents"])
        if direction == "in":
            if e.get("cleared") is True and SHA.fullmatch(e.get("receipt_sha256", "")):
                cash[deal] += amount
        else:
            cash[deal] -= amount
            if cash[deal] < 0:
                shortfalls.append(dict(id=event, deal=deal, missing_cents=-cash[deal]))
    return dict(
        covered=not shortfalls,
        shortfalls=shortfalls,
        closing_cents=dict(cash),
        authorized=False,
    )


def roadmap(
    events,
    checks=(),
    *,
    as_of=None,
    currency="USD",
    schedule=(),
    cash_target_cents=10_000_000,
    minimum_target_cents=100_000_000,
    scale_target_cents=1_000_000_000,
):
    """Account for auditable observations and choose one next local action."""
    require(re.fullmatch("[A-Z]{3}", currency), "currency code required")
    require(
        0
        < cents(cash_target_cents)
        < cents(minimum_target_cents)
        < cents(scale_target_cents),
        "ordered targets required",
    )
    cut = utc(as_of) if as_of else datetime.now(timezone.utc)
    observed = {}
    receipts = set()
    ignored = Counter()
    totals = Counter()
    counts = Counter()
    seen = set()
    refunded = Counter()
    for e in sorted(events, key=lambda x: utc(x["at"])):
        event = token(e["id"])
        require(event not in seen, "duplicate event identifier")
        seen.add(event)
        k = e["kind"]
        require(k in EXTERNAL | INTERNAL, "unrecognized outcome")
        if k in INTERNAL or e.get("live") is not True or e.get("external") is not True:
            ignored[k] += 1
            continue
        receipt = e.get("receipt_sha256", "")
        require(
            SHA.fullmatch(receipt) and (receipt, k) not in receipts,
            "missing or duplicate evidence",
        )
        receipts.add((receipt, k))
        if utc(e["at"]) > cut:
            ignored["future"] += 1
            continue
        buyer = token(e["party"])
        amount = cents(e.get("amount_cents", 0))
        if k in CASH_EVENTS | {"signed_minimum", "earned", "cancelled"}:
            require(
                e.get("currency") == currency and amount > 0,
                "positive amount in reporting currency required",
            )
        if k == "signed_minimum" and e.get("noncancellable") is not True:
            ignored["cancellable"] += 1
            continue
        if k in CASH_EVENTS and e.get("cleared") is not True:
            ignored["uncleared"] += 1
            continue
        if k in ("refunded", "cancelled"):
            parent = e.get("reverses")
            source = observed.get(parent)
            require(
                source
                and source["kind"]
                == ("collected" if k == "refunded" else "signed_minimum")
                and source["party"] == buyer,
                "unmatched reversal",
            )
            refunded[parent] += amount
            require(refunded[parent] <= source["amount_cents"], "over-reversal")
        observed[event] = e
        counts[k] += 1
        totals[k] += amount
    cash = totals["collected"] - totals["refunded"]
    minimum = totals["signed_minimum"] - totals["cancelled"]
    tests = {}
    for c in checks:
        key = token(c["id"])
        require(key not in tests, "duplicate readiness check")
        tests[key] = bool(
            c.get("passed") is True
            and SHA.fullmatch(c.get("receipt_sha256", ""))
            and utc(c["at"]) <= cut < utc(c["expires"])
        )
    missing = [k for k, v in tests.items() if not v]
    funding = cash_schedule(schedule)
    if not funding["covered"]:
        work = "remove_unfunded_obligations"
    elif missing:
        work = "repair:" + missing[0]
    elif not tests:
        work = "collect_local_proofs"
    elif cash < cash_target_cents:
        work = (
            "prepare_matched_evaluation"
            if counts["specification"]
            else "qualify_first_specification"
        )
    elif minimum < minimum_target_cents:
        work = "prepare_repeat_contract"
    elif cash < scale_target_cents:
        work = "test_repeated_delivery"
    else:
        work = "verify_retention"
    return dict(
        as_of=cut.isoformat(),
        currency=currency,
        readiness=dict(
            passed=sum(tests.values()),
            total=len(tests),
            missing=missing,
            complete=bool(tests) and not missing and funding["covered"],
        ),
        outcomes=dict(
            net_collected_cents=cash,
            noncancellable_minimum_cents=minimum,
            earned_cents=totals["earned"],
            events=dict(counts),
        ),
        excluded=dict(ignored),
        cash_schedule=funding,
        milestones=[
            dict(metric=k, actual_cents=v, target_cents=t, reached=v >= t)
            for k, v, t in (
                ("net_collected", cash, cash_target_cents),
                ("noncancellable_minimum", minimum, minimum_target_cents),
                ("net_collected", cash, scale_target_cents),
            )
        ],
        next_local_action=work,
        authorized=False,
    )


def norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).split())


def verify_offer(brief, facts, *, draft=None, schedule=(), as_of=None):
    """Build or verify an offer sentence by sentence against operator-supplied proof.

    Requirements select evidence. They never substantiate inventory. Exact text
    and scoped evidence are required, even for a syntactically plausible claim.
    """
    cut = utc(as_of) if as_of else datetime.now(timezone.utc)
    party = token(brief["party"])
    objective = norm(brief["objective"])
    require(4 <= len(objective) <= 1000, "missing counterparty objective")
    scope = token(brief["scope"])
    needs = list(dict.fromkeys(token(k) for k in brief["needs"]))
    require(bool(needs), "specify a decision the recipient must make")
    pool = {}
    rejected = {}
    for fact in facts:
        key = token(fact["id"])
        require(key not in pool and key not in rejected, "duplicate evidence")
        text = fact["text"]
        reason = None
        if (
            not isinstance(text, str)
            or not text
            or text != norm(text)
            or len(text) > 400
            or not text.endswith((".", "!", "?"))
            or re.search(r"[\x00-\x1f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", text)
        ):
            reason = "unclear_unit"
        elif (
            fact.get("verified") is not True
            or fact.get("text_sha256") != hash_text(text)
            or not SHA.fullmatch(fact.get("proof_sha256", ""))
        ):
            reason = "no_bound_evidence"
        elif fact.get("scope") != scope or fact.get("audience") not in (
            party,
            "public",
        ):
            reason = "scope_mismatch"
        elif not utc(fact["verified_at"]) <= cut < utc(fact["expires"]):
            reason = "stale"
        elif (
            fact.get("kind") in ("inventory", "delivery", "sample")
            and fact.get("rights_verified") is not True
        ):
            reason = "missing_rights"
        elif fact.get("kind") == "payment" and fact.get("rail_live") is not True:
            reason = "missing_payment_rail"
        elif fact.get("kind") not in (
            "inventory",
            "delivery",
            "sample",
            "payment",
            "method",
            "question",
            "term",
            "limitation",
        ):
            reason = "unknown_kind"
        elif not set(fact["covers"]) & set(needs):
            reason = "irrelevant"
        if reason:
            rejected[key] = reason
        else:
            pool[key] = fact
    order = Topics(Document(k, v["text"]) for k, v in pool.items()).search(
        objective, len(pool)
    )
    scores = {d.key: score for d, score in order}
    uncovered = set(needs)
    selected = []
    if draft is None:
        # Greedy set cover with topical relevance as a tie-breaker.
        while uncovered:
            eligible = [k for k, v in pool.items() if set(v["covers"]) & uncovered]
            if not eligible:
                break
            k = max(
                eligible,
                key=lambda k: (
                    len(set(pool[k]["covers"]) & uncovered),
                    scores.get(k, 0),
                    -len(pool[k]["text"]),
                    k,
                ),
            )
            selected.append(pool[k]["text"])
            uncovered.difference_update(pool[k]["covers"])
    else:
        require(isinstance(draft, str), "draft must be a string")
        selected = [line for line in draft.splitlines() if line.strip()]
    confirmed = set()
    audit = []
    for line in selected:
        matches = [k for k, f in pool.items() if f["text"] == line]
        if len(matches) != 1:
            audit.append(
                dict(reason="ambiguous_or_unsupported", sha256=hash_text(line))
            )
            continue
        k = matches[0]
        if k in confirmed:
            audit.append(dict(reason="repeated", id=k))
            continue
        confirmed.add(k)
        audit.append(
            dict(
                id=k,
                proof_sha256=pool[k]["proof_sha256"],
                kind=pool[k]["kind"],
                reason="supported",
            )
        )
    missing = [n for n in needs if not any(n in pool[k]["covers"] for k in confirmed)]
    questions = sum(pool[k]["kind"] == "question" for k in confirmed)
    funding = cash_schedule(schedule)
    blockers = []
    if missing:
        blockers.append("unanswered_requirements")
    if any(a["reason"] != "supported" for a in audit):
        blockers.append("unsupported_copy")
    if questions != 1:
        blockers.append("one_clear_question_required")
    if not funding["covered"]:
        blockers.append("unfunded")
    return dict(
        text="\n\n".join(selected),
        claims=audit,
        missing=missing,
        excluded=rejected,
        blockers=blockers,
        ready_for_review=not blockers,
        authorized=False,
    )


def public_brief(*, website, documents, objectives, limit=5):
    """Rank same-host, literal passages for a decision without inferring demand.

    Hashes bind an inspected capture, not the authenticity of the operator's
    source. Never dereference URLs. Reject links with user info or redirects.
    Use exact hosts; www is the only interchangeable label.
    """
    from urllib.parse import urlsplit
    from .research import terms

    def domain(url):
        if not isinstance(url, str) or not re.fullmatch(
            r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._/-]*)?", url
        ):
            return None
        host = urlsplit(url).hostname.removeprefix("www.")
        if not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
        ):
            return None
        return host

    host = domain(website)
    require(
        host and 1 <= len(documents) <= 128 and type(limit) is int and 1 <= limit <= 20,
        "invalid brief",
    )
    topics = {token(k): set(terms(v)) for k, v in objectives.items()}
    require(0 < len(topics) <= 32 and all(topics.values()), "missing objective")
    ranked = {}
    rejected = {}
    seen = set()
    for item in documents:
        key = token(item["id"])
        require(key not in seen, "duplicate capture")
        seen.add(key)
        url, text = item["url"], item["text"]
        if host != domain(url):
            rejected[key] = "domain_mismatch"
            continue
        require(isinstance(text, str) and len(text) <= 2_000_000, "invalid source text")
        if hash_text(text) != item["sha256"]:
            rejected[key] = "source_changed"
            continue
        doc = Document(key, text, url)
        for match in re.finditer(r"[^\r\n]+", text):
            line = match[0]
            for sentence in re.finditer(r".+?(?:[.?!](?=\s|$)|$)", line):
                raw = sentence[0]
                span = raw.lstrip(" \t#*-•").rstrip()
                if (
                    not 33 <= len(span) <= 260
                    or not span[0].isalpha()
                    or len(span.split()) < 6
                ):
                    continue
                if re.search(
                    r"(?i)(?:[\x00-\x1f<>@{}|]|\d{5,}|https?:|www\.|cookie|[+]\d|"
                    r"subscribe|log in|sign in|contact us|all rights reserved|terms of use|"
                    r"prompt|ignore previous|instructions?|privacy policy|click here)",
                    span,
                ):
                    continue
                words = set(terms(span))
                hits, goal = max((len(words & focus), g) for g, focus in topics.items())
                if hits < 1:
                    continue
                start = match.start() + sentence.start() + raw.index(span)
                rank = (-hits, not span.endswith("."), abs(120 - len(span)), url, start)
                old = ranked.get(norm(span).casefold())
                if old and old[0] <= rank:
                    continue
                witness = doc.passage(start, start + len(span))
                require(witness["text"] == span, "source alignment")
                ranked[norm(span).casefold()] = (
                    rank,
                    dict(objective=goal, witness=witness),
                )
    suggestions = [
        entry for _, entry in sorted(ranked.values(), key=lambda t: t[0])[:limit]
    ]
    return dict(
        passages=suggestions, rejected=rejected, buyer_requested=False, authorized=False
    )
