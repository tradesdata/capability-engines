"""Standalone conventional controls for public diagnostics. No engine imports."""

import json
import re
import sys


def words(text):
    return set(re.findall(r"[a-z0-9_]+", text.lower()))


def apply(op, item):
    args = item["args"]
    if op == "context-vault-o1":
        recent = dict(list(args["records"].items())[-4:])
        return {"values": {k: recent.get(k) for k in args["keys"]}}
    if op == "softwarp-scheduler":
        return {"tail_served": 0 if args["priority"] else args["steps"]}
    if op == "prospective-velocity-mpc":
        return {"selected": max(args["actions"], key=lambda a: a["gain"])["tool_name"]}
    if op == "resilient-fast-browser-cdp":
        # Lightweight-only dispatch, without escalation.
        return {"backend": "blood-browser"}
    if op == "flow":
        # An immediate inbox forwards each incoming message as it arrives.
        return {"deliver": args["notes"]}
    if op == "research":
        terms = words(next(iter(args["goals"].values())))
        top = max(args["documents"], key=lambda d: len(words(d["text"]) & terms))
        return {"groups": [{"witnesses": [{"id": top["id"]}]}]}
    if op == "harness":
        # Find the file containing the most occurrences.
        path = max(item["files"], key=lambda p: item["files"][p].count(args["query"]))
        return {"matches": [{"path": path}]}
    if op == "memory":
        for rule in item["rules"]:
            if all(args["context"].get(k) == v for k, v in rule["when"].items()):
                return {"action": rule["action"]}
        return {"action": "hold"}
    if op == "business":
        amount = sum(
            e["amount_cents"] * (1 if e["kind"] == "collected" else -1)
            for e in args["events"]
            if e["kind"] in {"collected", "refunded"} and e.get("cleared")
        )
        return {"outcomes": {"net_collected_cents": amount}}
    if op == "craft":
        coverage = {k for f in args["facts"] if f["verified"] for k in f["covers"]}
        return {"ready_for_review": set(args["brief"]["needs"]) <= coverage}
    raise ValueError("unknown comparison")


if __name__ == "__main__":
    packet = json.load(sys.stdin)
    if set(packet) != {"operation", "requests"}:
        raise ValueError("unexpected fields")
    print(
        json.dumps(
            {k: apply(packet["operation"], v) for k, v in packet["requests"].items()}
        )
    )
