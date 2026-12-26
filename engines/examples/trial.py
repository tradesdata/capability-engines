"""Run an installed comparison in two throwaway projects. No money moves."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

CONTROL = Path(__file__).with_name("baseline.py").resolve(strict=True)


def run(project, action, payload=None):
    args = [sys.executable, "-IB", "-m", "capability_engines.cli", action]
    if action in ("prepare", "shadow", "confirm"):
        args.extend(["--baseline", CONTROL])
    return json.loads(
        subprocess.check_output(
            args, input=json.dumps(payload or {}).encode(), cwd=project, timeout=60
        )
    )


def example(project, include_tests):
    catalog = run(project, "discover")
    terms = dict(
        operation="business",
        buyer="buyer",
        seller="seller",
        revision=catalog["revision"],
        floor_micros=80_000,
        bid_micros=100_000,
        cap_micros=120_000,
        commission_bps=2000,
    )
    quote = run(project, "reserve", terms)
    cases = []
    for i in range(8):
        # In this exercise each museum counted one visitor group. A separate
        # checkout exercise must never be added to the day's ticket revenue.
        receipt = dict(
            id="admission",
            kind="collected",
            party="museum",
            at="2026-03-02T09:00:00Z",
            currency="USD",
            amount_cents=800 + i * 80,
            live=True,
            cleared=True,
            external=True,
            receipt_sha256=sha256(f"sale-{i}".encode()).hexdigest(),
        )
        events = [receipt]
        if include_tests:
            events.append(
                dict(
                    receipt,
                    id="exercise",
                    amount_cents=1500,
                    live=False,
                    receipt_sha256=sha256(f"exercise-{i}".encode()).hexdigest(),
                )
            )
        args = dict(events=events, as_of="2026-03-03T00:00:00Z")
        cases.append(dict(input=dict(args=args), expected=800 + i * 80))
    plan = run(
        project,
        "prepare",
        dict(quote=quote, cases=cases, selector=["outcomes", "net_collected_cents"]),
    )
    key = {"commitment": plan["commitment"]}
    vote = run(project, "shadow", key)
    if run(project, "confirm", key) != vote:
        raise RuntimeError("the independent replay differed")
    result = run(project, "settlement", vote)
    if result["paid_micros"] or result["authorized"]:
        raise RuntimeError("this comparison cannot authorize a payment")
    expected = ("verified_lift", 80000) if include_tests else ("evicted", 0)
    if (result["status"], result["seller_micros"]) != expected:
        raise RuntimeError("unexpected demonstration result")
    print(
        "Mixed records" if include_tests else "Clean records",
        result["status"],
        "offer",
        result["amount_micros"],
        "micros, paid",
        result["paid_micros"],
    )


if __name__ == "__main__":
    for mixed in (False, True):
        with TemporaryDirectory() as project:
            example(project, mixed)
