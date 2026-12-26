"""Example buyer control. Replace this with your current local workflow.

Read only the supplied inputs. Each answer has the same measured field as its
installed counterpart. No test labels, prices, grading logic or authorizations.
"""

import json
import re
import sys


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def run(op, data):
    args = data["args"]
    if op == "flow":
        # A buyer that already batches exact duplicates at checkpoints.
        ready = []
        if args["phase"] == "checkpoint":
            for note in args["notes"]:
                if note not in ready:
                    ready.append(note)
        return dict(deliver=ready)
    if op == "harness":
        # Grep by frequency across a snapshot.
        paths = sorted(
            data["files"], key=lambda k: (-data["files"][k].count(args["query"]), k)
        )
        return dict(matches=[dict(path=p) for p in paths])
    if op == "research":
        # Single-topic keyword coverage.
        query = words(next(iter(args["goals"].values())))
        doc = max(args["documents"], key=lambda d: len(query & words(d["text"])))
        return dict(groups=[dict(witnesses=[dict(id=doc["id"])])])
    if op == "memory":
        # The first matching condition in a plain Python routing table.
        for rule in data["rules"]:
            if all(args["context"].get(k) == v for k, v in rule["when"].items()):
                return dict(action=rule["action"])
        return dict(action="hold")
    if op == "craft":
        # A coverage checklist without claim-level expiry or authority checks.
        needs = set(args["brief"]["needs"])
        covered = {k for f in args["facts"] if f["verified"] for k in f["covers"]}
        return dict(ready_for_review=needs <= covered)
    if op == "business":
        # A basic receipts ledger counts cleared payments net of reversals.
        total = 0
        for e in args["events"]:
            if e.get("cleared") and e["kind"] in ("collected", "refunded"):
                total += e["amount_cents"] * (1 if e["kind"] == "collected" else -1)
        return dict(outcomes=dict(net_collected_cents=total))
    raise ValueError("unknown workflow")


if __name__ == "__main__":
    msg = json.load(sys.stdin)
    if set(msg) != {"operation", "requests"}:
        raise ValueError("unexpected trial inputs")
    print(
        json.dumps(
            {k: run(msg["operation"], item) for k, item in msg["requests"].items()}
        )
    )
