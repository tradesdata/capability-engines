"""One-step receding-horizon action selection with local calibration pulses."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from math import ceil
from pathlib import Path

from .business import require, token
from .harness import atomic

HISTORY = 512
LIMIT = 1_000_000_000
NAME = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9./:_-]{0,150}$"}
UNITS = {"type": "integer", "minimum": 0, "maximum": LIMIT}
GAIN = {"type": "number", "minimum": 0, "maximum": LIMIT}
EVENT = {
    "type": "object",
    "properties": {
        "tool_name": NAME,
        "duration_ms": {"type": "number", "minimum": 0.001, "maximum": LIMIT},
        "input_tokens": UNITS,
        "output_tokens": UNITS,
        "ok": {"type": "boolean", "default": True},
        "projected_gain": {"type": "number", "minimum": 0.000001, "maximum": LIMIT},
        "verified_gain": GAIN,
    },
    "required": ["tool_name", "duration_ms", "input_tokens", "output_tokens"],
    "additionalProperties": False,
    "dependentRequired": {"projected_gain": ["verified_gain"], "verified_gain": ["projected_gain"]},
}
ACTION = {
    "type": "object",
    "properties": {"tool_name": NAME, "gain": GAIN},
    "required": ["tool_name", "gain"],
    "additionalProperties": False,
}
PACK = {
    "name": "prospective-velocity-mpc",
    "description": (
        "Price latency and tokens from observed PostToolUse pulses. Rank one "
        "action per tool by expected verified gain per second and replan after "
        "each tool. Supply optional advisory rates in micros per million tokens."
    ),
    "errors": ["unverified lift", "KV cache thrash", "latency regression", "context bloat"],
    "inputSchema": {
        "type": "object",
        "properties": {
            "observations": {"type": "array", "maxItems": HISTORY, "items": EVENT},
            "actions": {"type": "array", "maxItems": 128, "items": ACTION},
            "rates": {
                "type": "object",
                "properties": {"input": UNITS, "output": UNITS},
                "required": ["input", "output"],
                "additionalProperties": False,
            },
            "max_tokens": UNITS,
            "max_cost_micros": UNITS,
        },
        "required": ["observations"],
        "additionalProperties": False,
    },
}


def _number(value, minimum=0, *, integer=False):
    types = (int,) if integer else (int, float)
    require(type(value) in types and minimum <= value <= LIMIT, "invalid measurement")
    return value


def _event(row):
    require(
        type(row) is dict and set(EVENT["required"]) <= set(row) <= set(EVENT["properties"]),
        "invalid tool telemetry",
    )
    token(row["tool_name"])
    _number(row["duration_ms"], 0.001)
    _number(row["input_tokens"], integer=True)
    _number(row["output_tokens"], integer=True)
    require(type(row.get("ok", True)) is bool, "invalid outcome")
    if "projected_gain" in row or "verified_gain" in row:
        _number(row.get("projected_gain"), 0.000001)
        _number(row.get("verified_gain"))
        require(row.get("ok", True) or row["verified_gain"] == 0, "failed tool claimed gain")
    return row


def _price(samples, rates):
    n = len(samples)
    elapsed = sorted(s["duration_ms"] for s in samples)
    inputs = sum(s["input_tokens"] for s in samples)
    outputs = sum(s["output_tokens"] for s in samples)
    cost = None
    if rates is not None:
        numerator = inputs * rates["input"] + outputs * rates["output"]
        cost = -(-numerator // (1_000_000 * n))
    # Only calibrate gain conditional on success. A failed call still consumes
    # tokens and wall time and lowers the probability of completing the action.
    successes = [s for s in samples if s.get("ok", True)]
    graded = [s for s in successes if "verified_gain" in s]
    calibration = (
        (sum(s["verified_gain"] for s in graded) / sum(s["projected_gain"] for s in graded))
        if graded
        else 1.0
    )
    return {
        "samples": n,
        "mean_ms": sum(elapsed) / n,
        "p95_ms": elapsed[ceil(0.95 * n) - 1],
        "mean_input_tokens": inputs / n,
        "mean_output_tokens": outputs / n,
        "estimated_tokens": ceil((inputs + outputs) / n),
        "estimated_cost_micros": cost,
        "success_rate": len(successes) / n,
        "graded": len(graded),
        "calibration": calibration,
    }


def run(payload: dict) -> dict:
    """Advisory only. Unknown or over-budget actions cannot be selected."""
    require(
        type(payload) is dict and set(payload) <= set(PACK["inputSchema"]["properties"]),
        "invalid projection request",
    )
    events = payload.get("observations")
    actions = payload.get("actions", [])
    require(type(events) is list and len(events) <= HISTORY, "invalid observations")
    require(type(actions) is list and len(actions) <= 128, "invalid actions")
    rates = payload.get("rates")
    if "rates" in payload:
        require(type(rates) is dict and set(rates) == {"input", "output"}, "invalid token rates")
        for rate in rates.values():
            _number(rate, integer=True)
    for key in ("max_tokens", "max_cost_micros"):
        if key in payload:
            _number(payload[key], integer=True)
    grouped = defaultdict(list)
    for event in events:
        grouped[_event(event)["tool_name"]].append(event)
    menu = {k: _price(v, rates) for k, v in sorted(grouped.items())}
    ranked, blocked, seen = [], {}, set()
    for action in actions:
        require(type(action) is dict and set(action) == set(ACTION["required"]), "invalid action")
        name = token(action["tool_name"])
        require(name not in seen, "duplicate action")
        seen.add(name)
        gain = _number(action["gain"])
        quote = menu.get(name)
        if not quote:
            blocked[name] = "no observations"
        elif "max_tokens" in payload and quote["estimated_tokens"] > payload["max_tokens"]:
            blocked[name] = "token budget"
        elif "max_cost_micros" in payload and (
            rates is None or quote["estimated_cost_micros"] > payload["max_cost_micros"]
        ):
            blocked[name] = "cost unknown or over budget"
        else:
            expected = gain * quote["success_rate"] * quote["calibration"]
            if expected <= 0:
                blocked[name] = "no expected gain"
                continue
            seconds = quote["mean_ms"] / 1000
            ranked.append(
                {
                    "tool_name": name,
                    "expected_gain": expected,
                    "expected_seconds": seconds,
                    "gain_per_second": expected / seconds,
                }
            )
    ranked.sort(key=lambda a: (-a["gain_per_second"], a["expected_seconds"], a["tool_name"]))
    return {
        "menu": menu,
        "projections": ranked,
        "blocked": blocked,
        "selected": ranked[0]["tool_name"] if ranked else None,
        "authorized": False,
    }


def pulse(path, event):
    """Persist only measurements, never tool arguments, results or credentials."""
    from .memory import exclusive
    from .trials import encode

    require(
        type(event) is dict and event.get("hook_event_name") == "PostToolUse",
        "PostToolUse event required",
    )
    row = _event({k: event[k] for k in EVENT["properties"] if k in event})
    with exclusive(path) as locked:
        events = _load(locked)
        events.append(row)
        events = events[-HISTORY:]
        atomic(locked, encode({"version": 1, "observations": events}))
    return {"samples": len(events), "tool_name": row["tool_name"], "authorized": False}


def _load(path):
    if not path.exists():
        return []
    state = json.loads(path.read_bytes())
    require(
        type(state) is dict
        and set(state) == {"version", "observations"}
        and state["version"] == 1
        and type(state["observations"]) is list
        and len(state["observations"]) <= HISTORY,
        "invalid calibration state",
    )
    return [_event(row) for row in state["observations"]]


def benchmark() -> dict:
    """Replay two fixed cost scenarios against a largest-raw-gain policy."""
    samples = [
        {"tool_name": name, "duration_ms": ms, "input_tokens": ins, "output_tokens": outs}
        for name, ms, ins, outs in (("look_up", 100, 48, 8), ("scan", 1000, 384, 64))
    ]
    scores = {"baseline": 0, "candidate": 0}
    # Action gains are ex ante. Use separate completion costs to score the choice.
    for gains, elapsed in [((2, 5), (120, 950)), ((1, 20), (105, 1030))]:
        actions = [{"tool_name": row["tool_name"], "gain": g} for row, g in zip(samples, gains)]
        best = max(range(2), key=lambda i: gains[i] / elapsed[i])
        winner = actions[best]["tool_name"]
        scores["baseline"] += max(actions, key=lambda a: a["gain"])["tool_name"] == winner
        scores["candidate"] += (
            run({"observations": samples, "actions": actions})["selected"] == winner
        )
    return dict(metric="highest realized gain per second on fixture", cases=2, **scores)


def main():
    from .memory import exclusive
    from .trials import encode

    parser = argparse.ArgumentParser(description=PACK["description"])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("operation", choices=["pulse", "menu", "project"])
    args = parser.parse_args()
    try:
        require(args.state.suffix == ".json", "select a .json state file")
        if args.operation == "pulse":
            result = pulse(args.state, json.load(sys.stdin))
        else:
            request = {} if args.operation == "menu" else json.load(sys.stdin)
            require(
                type(request) is dict and "observations" not in request,
                "observations must come from the selected state",
            )
            with exclusive(args.state):
                request["observations"] = _load(args.state)
            result = run(request)
        print(encode(result).decode())
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
