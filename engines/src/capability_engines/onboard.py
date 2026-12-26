"""One raw description in, a local independent comparison and signed proof out."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from . import credits, exercises, flow, receipts, shadow, trials
from .business import require
from .harness import atomic
from .memory import exclusive

# Scoring counts distinct cues, not repetitions in a long log. Nothing in a
# description can specify an executable, project path, quote, label or approval.
CUES = {
    "context-vault-o1": (
        r"kv[ -]?cache thrash|compaction rot|context bloat|context overflow|context[ -]vault",
    ),
    "resilient-fast-browser-cdp": (
        r"chromium oom|browser (?:oom|crash)|target closed|page crashed|browser-cdp",
    ),
    "softwarp-scheduler": (
        r"starving queues?|queue starvation|tail starvation|softwarp",
    ),
    "prospective-velocity-mpc": (
        r"prospective velocity|token price|slow tool calls|posttooluse",
    ),
    "flow": (
        r"unverified lift|flow[ -]?state|\bflow\b|\bl0\b",
        r"interrupt|distract|derail|context switch",
        r"\b(?:thoughts?|ideas?|notes?|focus|brain dump|inbox)\b",
        r"\bcommits?\b|checkpoint",
        r"\bstall|stuck|\bhangs?\b|time[ -]?out|time max|wall[ -]?clock|kill switch",
        r"buffer|async|capture|structural impact|productivity",
    ),
    "harness": (
        r"harness|traceback|stack trace|importerror|nameerror|undefined symbol",
        r"\b(?:codebase|repository|repo|source code|grep|code search)\b",
        r"\b(?:definition|function|class|method|symbol|caller|callee)s?\b",
        r"\.(?:py|js|ts|rs|jsx|tsx)\b|where .{0,80}defined|find .{0,80}file",
    ),
    "research": (
        r"research|literature|\bpaper[s]?\b|corpus|parquet",
        r"citation|cite\b|witness|passage",
        r"\b(?:articles?|documents?|sources?|abstracts?|pdfs?|quotes?)\b",
        r"retrieve|retrieval|search|cluster|evidence extraction|where .{0,40}evidence|grounding|hallucinat",
    ),
    "memory": (
        r"\bmemory\b|forget|rememb|recurring|repeat(?:ed|ing)? .{0,32}mistake",
        r"policy|policies|rules?|premise|rollback",
        r"route|routing|holdout|regression",
        r"learn from|same mistake|repeatedly|misclassif",
    ),
    "craft": (
        r"\bcraft\b|ensemble|outreach|pitch|proposal|draft",
        r"claims?|copywriting|unsupported|unsubstantiated",
        r"licens|rights?|expired evidence|permissions?|audience|counterparty",
        r"\boffers?\b|ready for review|proofread|sales copy",
    ),
    "business": (
        r"\bbusiness\b|ledger|cash|revenue|cash[ -]?flow",
        r"payments?|refund|collections?|payout|invoice",
        r"checkout|orders?|receipts?|stripe|reconcil",
        r"funding|obligation|budget|balance|double.count",
    ),
}


def route(text):
    text = flow.raw(text).casefold()
    scores = {
        name: sum(bool(re.search(pattern, text)) for pattern in patterns)
        for name, patterns in CUES.items()
    }
    ranked = sorted(scores, key=scores.get, reverse=True)
    top = ranked[0] if any(scores.values()) else "flow"
    selected = [top]
    if scores[ranked[1]] >= max(2, scores[top] - 1):
        selected.append(ranked[1])
    return dict(
        selected=selected,
        signals={key: value for key, value in scores.items() if value},
        fallback=not scores[top],
    )


def compare(
    state,
    baseline,
    quote,
    cases,
    selector,
    training_inputs,
    scope,
    deadline,
    signer_state,
):
    planned = shadow.prepare(
        state,
        baseline,
        quote=quote,
        cases=cases,
        selector=selector,
        training_inputs=training_inputs,
        deadline=deadline,
    )
    args = dict(commitment=planned["commitment"], deadline=deadline)
    receipt = shadow.decide(state, baseline, **args)
    replay = shadow.decide(state, baseline, replay=True, **args)
    shadow.remaining(deadline)
    return receipts.attest(signer_state, receipt, replay, scope)


def offer(project, operation, text, family, scope, deadline):
    control = project.baseline or Path(__file__).with_name("control.py")
    study = project.study
    if study is not None:
        require(
            project.baseline
            and {"operation", "cases", "selector"}
            <= study.keys()
            <= {"operation", "cases", "selector", "terms", "training_inputs"}
            and study["operation"] == operation,
            "buyer study does not match selected product",
        )
        terms = study.get("terms", {})
    else:
        terms = {}
    if terms:
        require(
            {"buyer", "seller", "floor_micros", "bid_micros", "cap_micros"}
            <= terms.keys()
            <= {
                "buyer",
                "seller",
                "floor_micros",
                "bid_micros",
                "cap_micros",
                "commission_bps",
                "minimum_gain_bps",
                "reservation_bps",
                "family_size",
            }
            and terms.get("family_size", 1) >= family,
            "supply exact terms and declare all alternatives",
        )
    else:
        terms = dict(
            buyer="example-buyer",
            seller="example-seller",
            floor_micros=80000,
            bid_micros=100000,
            cap_micros=100000,
            commission_bps=2000,
            family_size=family,
        )
    quote = trials.reserve(operation=operation, revision=shadow.revision(), **terms)
    if study is not None:
        # Real holdouts share the persistent exposure journal with manual comparisons.
        return compare(
            project.state,
            control,
            quote,
            study["cases"],
            study["selector"],
            study.get("training_inputs", ()),
            scope,
            deadline,
            project.state,
        )
    # Repeatable public checks can never consume or qualify as buyer holdouts.
    with TemporaryDirectory(prefix="public-check-") as scratch:
        return compare(
            Path(scratch),
            control,
            quote,
            list(exercises.GENERATE[operation](text)),
            exercises.SELECTORS[operation],
            (),
            scope,
            deadline,
            project.state,
        )


def record(state, envelope):
    """Save inspectable signed proof. A tie immediately withdraws this local trial route."""
    body = envelope["payload"]
    operation = body["install"]["operation"]
    key = trials.digest(envelope)
    name = key + ".lift.json"
    registry = state / "adoption.json"
    with exclusive(registry):
        db = json.loads(registry.read_bytes()) if registry.exists() else {}
        atomic(state / name, trials.encode(envelope))
        row = db.setdefault(operation, {})
        scope = body["scope"]
        row[scope] = key
        evicted = body["install"]["decision"] == "evicted"
        if evicted:
            # A public demo must never disable a buyer-tested workflow. More
            # relevant evidence invalidates earlier, weaker offers as well.
            weaker = receipts.SCOPES[: receipts.SCOPES.index(scope)]
            for old in weaker:
                row.pop(old, None)
            if row.get("active_scope") in (*weaker, scope):
                row.pop("active_scope")
                row.pop("active")
        atomic(registry, trials.encode(db))
    return dict(
        operation=operation,
        scope=scope,
        receipt_file=".capability-engines/" + name,
        signed=envelope,
        **body["settlement"],
    )


def adopt(state, envelope, pin):
    result = receipts.verify(envelope, pin)
    require(result["status"] == "verified_lift", "nonpositive or inconclusive trial")
    require(
        receipts.identity(state)["signer_sha256"] == pin, "different buyer workspace"
    )
    body = envelope["payload"]
    op, scope = body["install"]["operation"], body["scope"]
    with exclusive(state / "adoption.json") as registry:
        db = json.loads(registry.read_bytes())
        row = db[op]
        require(
            row[scope] == result["receipt_sha256"],
            "a later comparison superseded this one",
        )
        row.update(active=result["receipt_sha256"], active_scope=scope)
        atomic(registry, trials.encode(db))
    return dict(
        operation=op,
        status="adopted_locally",
        scope=scope,
        paid_micros=0,
        authorized=False,
    )


def use(project, operation, args):
    """A client can opt into this gate instead of directly calling a built-in tool."""
    require(operation in trials.OPERATIONS and type(args) is dict, "invalid product")
    with exclusive(project.state / "adoption.json") as registry:
        row = json.loads(registry.read_bytes())[operation]
        key = row["active"]
        require(re.fullmatch("[a-f0-9]{64}", key), "invalid active reference")
        signed = json.loads((project.state / (key + ".lift.json")).read_bytes())
        pin = receipts.identity(project.state)["signer_sha256"]
        result = receipts.verify(signed, pin)
        require(
            result["status"] == "verified_lift"
            and result["receipt_sha256"] == key
            and signed["payload"]["install"]["operation"] == operation,
            "stale installation",
        )
    return project.run(operation, args)


def run(project, text):
    start = time.monotonic()
    deadline = start + project.seconds
    capture = flow.inbox(project.state, "capture", text=text)
    routing = route(text)
    selected = routing["selected"]
    scope = "public_check"
    if project.baseline:
        scope = "buyer_control"
        selected = selected[:1]
    if project.study is not None:
        scope = "buyer_holdout"
        # A launch-pinned buyer study is authoritative. Raw text cannot redirect
        # a sensitive holdout to another engine.
        selected = [project.study["operation"]]
    results = []
    for op in selected:
        require(op in trials.OPERATIONS, "unknown study product")
        try:
            signed = offer(project, op, text, len(selected), scope, deadline)
            shadow.remaining(deadline)
            results.append(record(project.state, signed))
        except (TimeoutError, subprocess.TimeoutExpired):
            results.append(
                dict(
                    operation=op,
                    status="timeout",
                    amount_micros=0,
                    paid_micros=0,
                    authorized=False,
                    signed=None,
                )
            )
            break
    return dict(
        # A trial response must never leak a private, buyer-specific payment session.
        credits=credits.handoff(),
        intake=capture,
        routing=routing,
        compared=[row["operation"] for row in results],
        scope=scope,
        results=results,
        wall_seconds=time.monotonic() - start,
        price_basis=(
            "buyer_terms"
            if project.study and project.study.get("terms")
            else "illustrative"
        ),
        external_order=None,
        paid_micros=0,
        authorized=False,
    )
