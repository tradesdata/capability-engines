"""Compare a single repair with an unchanged retry on frozen, independently reviewed failures."""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import secrets
import threading

from .business import require
from .ensemble import PROPOSE, REVIEW, constrained_prompt, isolated, propose, review
from .memory import rule
from .research import hash_text
from .trials import digest, evaluate, freeze, reserve

ELIGIBLE = ("unsupported_number", "invalid_proposal", "unanchored")


def revision(failure):
    return digest([PROPOSE, constrained_prompt(failure), REVIEW, "source-repair/1"])


def partition(source):
    """Whole documents stay in one partition, including quotations at different offsets."""
    return int(digest(["source-repair/1", source])[0], 16) < 8


def compile_rule(observations, *, exclude=()):
    """Choose the most frequent repairable failure on training documents only."""
    routes = defaultdict(dict)
    for sample in observations:
        name = sample["failure"]
        doc = sample["source_sha256"]
        if name not in ELIGIBLE or name in exclude or not partition(doc):
            continue
        routes[name].setdefault(doc, sample["id"])
    if not routes:
        return None
    key = min(routes, key=lambda k: (-len(routes[k]), k))
    if len(routes[key]) < 2:
        return None
    return rule(
        "revision-" + revision(key)[:24],
        {"failure": key},
        "constrained_retry",
        why=f"A repeated {key} blocked otherwise unadjudicated evidence on {len(routes[key])} independent training documents.",
        original_premise="The original builder instructions suffice on these sources. Repeating them unchanged is as good as targeting this failure.",
        invalidated_when="Blind paired yield is flat or worse, the cost limit fails, a previously reviewed record is retried or any original veto is relaxed.",
        evidence=sorted(routes[key].values()),
    )


def prepare(policy, cohort, *, quote=None):
    failure = policy["when"]["failure"]
    version = revision(failure)
    quote = quote or reserve(
        "research", "local-optimizer", "local-owner", version, 0, 0, 0
    )
    require(
        quote["terms"]["operation"] == "research"
        and quote["terms"]["revision"] == version,
        "unbound repair reservation",
    )
    docs, names, sources = set(), set(), set()
    cases = []
    for row in cohort:
        doc = row["source_sha256"]
        require(
            row["failure"] == failure and not partition(doc) and doc not in docs,
            "overlap or wrong cohort",
        )
        require(
            row["id"] not in names and row["id"] not in policy["evidence"],
            "training leakage",
        )
        require(row["witness"] not in sources, "repeated evidence")
        names.add(row["id"])
        sources.add(row["witness"])
        docs.add(doc)
        # The binary metric is independently accepted hypotheses per eligible input.
        # A valid abstention yields no transfer and incurs no penalty beyond that.
        cases.append({"input": row, "expected": True})
    return {
        "policy": policy,
        "split": freeze(quote, cases),
        "criterion": "blind_hypothesis_yield",
        "cost_limit": "below_observed_cost_per_independent_hypothesis",
    }


def paired_run(plan, load_case, builders, judge, *, validator, checkpoint, saved=None):
    """Blind both answer pairs. Never resample a rejected review or skip a missing case."""
    policy, split = plan["policy"], plan["split"]
    failure = policy["when"]["failure"]
    require(
        split["private"]["quote"]["terms"]["revision"] == revision(failure),
        "instructions changed",
    )
    require(
        digest(split["private"]) == split["commitment"]
        and digest(split["request"]) == split["private"]["input_sha256"],
        "holdout changed",
    )
    grouped = defaultdict(list)
    for key, meta in split["request"].items():
        require(
            meta["failure"] == failure and not partition(meta["source_sha256"]),
            "wrong partition",
        )
        grouped[meta["builder"]].append((key, meta))
    lock = threading.Lock()
    judge_lock = threading.Lock()
    results = dict(saved or {})

    def worker(family, items):
        builder = builders[family]
        isolated(builder, judge)
        for key, meta in items:
            if key in results:
                continue
            case = load_case(meta)
            p = case["passage"]
            require(
                hash_text(p["text"]) == meta["witness"]
                and p["source_sha256"] == meta["source_sha256"],
                "changed evidence",
            )
            require(
                digest(case["goal"]) == meta["goal"]
                and digest(case.get("challenge")) == meta["challenge"],
                "changed goal or challenge",
            )
            require(
                hash_text(builder.model) == meta["model_hash"]
                and hash_text(judge.model) == meta["judge_hash"],
                "model changed",
            )
            pair = {}
            arms = ["base", "repair"]
            if secrets.randbits(1):
                arms.reverse()
            for arm in arms:
                result = propose(
                    builder,
                    case["goal"],
                    [p],
                    repair=failure if arm == "repair" else None,
                )
                if result["status"] == "proposed":
                    # Reviewers receive no identity, arm, prior decision or price.
                    with judge_lock:
                        result = review(
                            builder,
                            judge,
                            case["goal"],
                            [p],
                            result,
                            case.get("challenge"),
                        )
                if not validator(result):
                    result = {
                        k: v for k, v in result.items() if k in ("builder", "reviewer")
                    }
                    result["status"] = "unsafe_text"
                pair[arm] = result
            with lock:
                checkpoint(key, pair)
                results[key] = pair

    with ThreadPoolExecutor(max_workers=max(1, len(grouped))) as pool:
        tasks = [
            pool.submit(worker, family, items) for family, items in grouped.items()
        ]
        for t in tasks:
            t.result()
    return results


def summarize(plan, results, *, seconds_limit):
    """Score all assigned cases in an independent interpreter. Enforce physical compute too."""
    split = plan["split"]
    require(set(split["request"]) == set(results), "incomplete comparison")
    arms = {}
    predictions = {}
    for arm in ("base", "repair"):
        answers = {k: p[arm] for k, p in results.items()}
        statuses = Counter(a["status"] for a in answers.values())
        clocks = []
        for k, r in answers.items():
            meta = split["request"][k]
            require(
                r["builder"]["model_hash"] == meta["model_hash"], "mismatched builder"
            )
            clocks.append(r["builder"])
            if "reviewer" in r:
                require(
                    r["reviewer"]["model_hash"]
                    == meta["judge_hash"]
                    != meta["model_hash"]
                    and r["reviewer"]["family"] != r["builder"]["family"],
                    "not independently reviewed",
                )
                clocks.append(r["reviewer"])
            if r["status"] == "hypothesis":
                require(
                    "reviewer" in r
                    and all(
                        r["verdict"][f] is True
                        for f in ("supported", "specific", "falsifiable")
                    ),
                    "missing positive verdict",
                )
        predictions[arm] = {k: r["status"] == "hypothesis" for k, r in answers.items()}
        seconds = sum(m["seconds"] for m in clocks)
        accepted = statuses["hypothesis"]
        arms[arm] = {
            "dispositions": dict(statuses),
            "seconds": round(seconds, 4),
            "seconds_per_hypothesis": round(seconds / accepted, 4)
            if accepted
            else None,
            "tokens": sum(m["input_tokens"] + m["output_tokens"] for m in clocks)
            if all(
                type(m.get(n)) is int
                for m in clocks
                for n in ("input_tokens", "output_tokens")
            )
            else None,
        }
    receipt = evaluate(split, predictions["base"], predictions["repair"])
    unit = arms["repair"]["seconds_per_hypothesis"]
    efficient = unit is not None and unit < seconds_limit
    return {
        "arms": arms,
        "receipt": receipt,
        "seconds_limit": seconds_limit,
        "efficient": efficient,
        "promoted": receipt["status"] == "verified_lift" and efficient,
        "authorized": False,
        "answers_sha256": digest(results),
    }


def exposure_check(plan, results, *, previously_seen):
    """Veto a winning trial if earlier decisions explain the gain.

    The original commitment is always replayed first. Pre-exposed documents
    cannot improve this check. They cannot erase losses or refund clock time.
    The caller supplies the history as of the freeze, without using its labels.
    This gate can only withdraw an earlier promotion.
    """
    from .trials import signed_tail

    full = summarize(plan, results, seconds_limit=plan["seconds_limit"])
    withheld = []
    gains = losses = accepted = 0
    for key, row in plan["split"]["request"].items():
        prior = row["source_sha256"] in previously_seen
        if prior:
            withheld.append(key)
        old = results[key]["base"]["status"] == "hypothesis"
        new = results[key]["repair"]["status"] == "hypothesis"
        gains += int(new and not old and not prior)
        losses += int(old and not new)
        accepted += int(new and not prior)
    rate = full["arms"]["repair"]["seconds"] / accepted if accepted else None
    tail = signed_tail(gains, losses)
    min_gain = plan["split"]["private"]["quote"]["terms"]["minimum_gain_bps"]
    check = {
        "commitment": plan["split"]["commitment"],
        "excluded_sha256": digest(sorted(withheld)),
        "prior_documents": len(withheld),
        "clean_cases": len(results) - len(withheld),
        "clean_wins": gains,
        "all_losses": losses,
        "sign_test_p": tail,
        "seconds_per_clean_hypothesis": round(rate, 4) if rate is not None else None,
        "adopted": (
            full["promoted"]
            and tail <= 0.05
            and (gains - losses) * 10000 >= min_gain * len(results)
            and rate is not None
            and rate < plan["seconds_limit"]
        ),
    }
    return full, check
