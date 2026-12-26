"""Local paired shadow trials with independent scoring and no payment authority.

The buyer freezes labels outside the builders. Only opaque case ids and inputs
go to the builders. The grader sees shuffled answer pairs and labels, never
arm identity, seller, price or builder traces. The buyer owns the trust boundary.
"""

from __future__ import annotations

import json
import math
import secrets
import subprocess
import sys
from hashlib import sha256

from . import browser_cdp, scheduler, vault, velocity
from .business import cents, require, token
from .ensemble import blinded_pair

PACKS = {
    module.PACK["name"]: module for module in (browser_cdp, vault, scheduler, velocity)
}

OPERATIONS = {
    **{name: module.PACK["description"] for name, module in PACKS.items()},
    "research": "Cluster sources, retrieve exact passages, challenge transfers",
    "harness": "Rank project definitions and isolate local evaluators",
    "memory": "Find a failed premise and replace a measured decision policy",
    "craft": "Verify offer claims against scoped operator evidence",
    "business": "Separate readiness, commitments, cash and obligations",
    "flow": "Buffer raw thoughts, fold at checkpoints and measure verified impact per wall second",
}


def encode(v):
    return json.dumps(
        v, sort_keys=True, allow_nan=False, separators=(",", ":"), ensure_ascii=False
    ).encode()


def digest(v):
    return sha256(encode(v)).hexdigest()


def reserve(
    operation,
    seller,
    buyer,
    revision,
    floor_micros,
    bid_micros,
    cap_micros,
    *,
    minimum_gain_bps=1,
    reservation_bps=0,
    commission_bps=0,
    family_size=1,
):
    require(operation in OPERATIONS, "unknown operation")
    require(token(buyer) != token(seller), "self-trade")
    require(
        type(minimum_gain_bps) is int and 1 <= minimum_gain_bps <= 10000,
        "invalid gain threshold",
    )
    require(
        type(reservation_bps) is int and 0 <= reservation_bps <= 10000,
        "invalid opportunity cost",
    )
    floor, bid, cap = map(cents, (floor_micros, bid_micros, cap_micros))
    require(
        type(commission_bps) is int and 0 <= commission_bps <= 10000,
        "invalid commission",
    )
    require(
        type(family_size) is int and 1 <= family_size <= 10000,
        "invalid comparison count",
    )
    require(
        floor <= bid - bid * commission_bps // 10000 and bid <= cap,
        "bid below net seller reservation or above buyer cap",
    )
    payload = dict(
        operation=operation,
        seller=seller,
        buyer=buyer,
        revision=token(revision),
        floor_micros=floor,
        bid_micros=bid,
        cap_micros=cap,
        minimum_gain_bps=minimum_gain_bps,
    )
    # Preserve old zero-fee, single-comparison reservation digests.
    if reservation_bps:
        payload["reservation_bps"] = reservation_bps
    if commission_bps:
        payload["commission_bps"] = commission_bps
    if family_size > 1:
        payload["family_size"] = family_size
    return dict(
        terms=payload, reservation=digest(payload), paid_micros=0, authorized=False
    )


def freeze(quote, cases, *, training_inputs=()):
    """Prepare an opaque request. Store the returned private part buyer-side."""
    require(encode(reserve(**quote["terms"])) == encode(quote), "changed reservation")
    training = {digest(x) for x in training_inputs}
    seen = set()
    request = {}
    expected = {}
    for case in cases:
        require(
            set(case) == {"input", "expected"}, "inputs and labels must be separate"
        )
        fingerprint = digest(case["input"])
        require(
            fingerprint not in training and fingerprint not in seen,
            "duplicate or leaked holdout",
        )
        seen.add(fingerprint)
        key = secrets.token_hex(16)
        request[key] = case["input"]
        expected[key] = case["expected"]
    require(0 < len(request) <= 20000, "empty or oversized holdout")
    salt = secrets.token_hex(32)
    private = dict(
        quote=quote, salt=salt, expected=expected, input_sha256=digest(request)
    )
    return dict(private=private, request=request, commitment=digest(private))


def present(frozen, first, second):
    private = frozen["private"]
    require(
        digest(private) == frozen["commitment"]
        and private["input_sha256"] == digest(frozen["request"]),
        "evaluation changed",
    )
    expect = private["expected"]
    require(
        set(frozen["request"]) == set(first) == set(second) == set(expect),
        "missing, duplicate or extra case",
    )
    assignment = {}
    ballot = {}
    for key, target in expect.items():
        pair, flip = blinded_pair(first[key], second[key])
        assignment[key] = flip
        ballot[key] = {"answers": pair, "target": target}
    return ballot, assignment


def mark(ballot):
    """Exact, typed comparisons only. The protocol has no seller-written grader."""
    return {
        k: {arm: encode(r["answers"][arm]) == encode(r["target"]) for arm in ("a", "b")}
        for k, r in ballot.items()
    }


def signed_tail(wins, losses):
    """One-sided exact paired sign test on discordant examples."""
    n = wins + losses
    if n == 0 or wins <= losses:
        return 1.0
    value = math.exp(
        math.lgamma(n + 1)
        - math.lgamma(wins + 1)
        - math.lgamma(losses + 1)
        - n * math.log(2)
    )
    result = value
    for i in range(wins, n):
        value *= (n - i) / (i + 1)
        result += value
    return min(1.0, result)


def outcome(terms, wins, losses, both, neither):
    """A conservative family-wise bound, applied to the exact paired test."""
    counts = wins, losses, both, neither
    require(
        all(type(v) is int and v >= 0 for v in counts) and 0 < sum(counts) <= 20_000,
        "invalid observation counts",
    )
    gain = (wins - losses) * 10000 // sum(counts)
    probability = signed_tail(wins, losses)
    if wins <= losses or gain <= terms.get("reservation_bps", 0):
        result = "evicted"
    elif (
        gain < terms["minimum_gain_bps"]
        or probability * terms.get("family_size", 1) > 0.05
    ):
        result = "insufficient_evidence"
    else:
        result = "verified_lift"
    return gain, probability, result


def evaluate(frozen, baseline, candidate, *, timeout=60):
    ballot, assignment = present(frozen, baseline, candidate)
    quote = frozen["private"]["quote"]
    require(encode(reserve(**quote["terms"])) == encode(quote), "modified terms")
    # A fresh offline, isolated interpreter prevents inherited in-memory
    # traces from participating in the judgment. The grade is reproducible.
    p = subprocess.run(
        [sys.executable, "-IB", "-m", "capability_engines.trials"],
        input=encode(ballot),
        capture_output=True,
        timeout=min(60, timeout),
        check=True,
        env={"PYTHONNOUSERSITE": "1", "LC_ALL": "C"},
    )
    scores = json.loads(p.stdout)
    require(scores == mark(ballot), "grader result did not reproduce")
    wins = losses = both = neither = 0
    for k, v in scores.items():
        old, new = (v["b"], v["a"]) if assignment[k] else (v["a"], v["b"])
        wins += int(new and not old)
        losses += int(old and not new)
        both += int(old and new)
        neither += int(not old and not new)
    n = len(ballot)
    gain, probability, result = outcome(quote["terms"], wins, losses, both, neither)
    # This is a settlement offer. A caller still needs independent proof
    # of the order, acceptance and authorization to move money.
    due = quote["terms"]["bid_micros"] if result == "verified_lift" else 0
    record = dict(
        reservation=quote["reservation"],
        commitment=frozen["commitment"],
        baseline_sha256=digest(baseline),
        candidate_sha256=digest(candidate),
        grader="typed-exact-paired-v1",
        cases=n,
        wins=wins,
        losses=losses,
        both=both,
        neither=neither,
        gain_bps=gain,
        sign_test_p=probability,
        status=result,
        settlement_offer_micros=due,
        paid_micros=0,
        authorized=False,
    )
    return dict(record, receipt_sha256=digest(record))


def replay(frozen, baseline, candidate, receipt):
    return encode(evaluate(frozen, baseline, candidate)) == encode(receipt)


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(mark(json.load(sys.stdin.buffer))))
