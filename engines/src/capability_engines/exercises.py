"""Public behavioral checks with explicit answer rules. Never customer evidence."""

from __future__ import annotations

import re
from hashlib import sha256

SELECTORS = {
    "context-vault-o1": ["values"],
    "softwarp-scheduler": ["tail_served"],
    "prospective-velocity-mpc": ["selected"],
    "resilient-fast-browser-cdp": ["backend"],
    "flow": ["deliver"],
    "research": ["groups", 0, "witnesses", 0, "id"],
    "harness": ["matches", 0, "path"],
    "memory": ["action"],
    "business": ["outcomes", "net_collected_cents"],
    "craft": ["ready_for_review"],
}
AS_OF = "2026-04-21T00:00:00Z"
BEFORE = "2026-04-20T00:00:00Z"
AFTER = "2026-04-22T00:00:00Z"


def proof(text):
    return sha256(text.encode()).hexdigest()


def case(args, expected, **inputs):
    return dict(input=dict(args=args, **inputs), expected=expected)


def flow(text):
    # Drive the delivery policy with the actual raw capture. Answer by inspection
    # of the published boundary rule, without invoking the candidate.
    follow = "Revisit the prior change at the next checkpoint."
    while follow == text:
        follow += "."
    for phase in ("working", "review", "commit"):
        yield case(dict(action="preview", phase=phase, notes=[text]), [])
        yield case(dict(action="preview", phase=phase, notes=[follow, text]), [])
    for notes, expected in (
        ([text], [text]),
        ([text, text], [text]),
        ([text, follow], [text, follow]),
        ([follow, text, follow], [follow, text]),
    ):
        yield case(dict(action="preview", phase="checkpoint", notes=notes), expected)


def harness(text):
    names = re.findall(r"\b[A-Za-z][A-Za-z0-9_]{2,38}\b(?=\()", text)
    if not names:
        names = re.findall(r"\b[A-Za-z][A-Za-z0-9]{0,32}_[A-Za-z0-9_]{2,35}\b", text)
    stem = names[0] if names else "load_record"
    for i in range(8):
        name = f"{stem}_{i}"
        target = f"module_{i}.py"
        files = {
            target: f"def {name}(value):\n    return value\n",
            "consumer.py": f"from module_{i} import {name}\n"
            + f"{name}(1)\n" * (i + 1),
        }
        yield case({"query": name}, target, files=files)


def research(text):
    # An exact term lookup is a useful tie control. The public case has no
    # hidden claim that more elaborate retrieval always improves a lookup.
    for i, subject in enumerate(
        (
            "copper",
            "rivers",
            "coastal",
            "routing",
            "orchards",
            "winter",
            "polymers",
            "optics",
        )
    ):
        docs = [
            dict(
                id="match", text=f"The {subject} archive records the inspection date."
            ),
            dict(id="other", text="The handbook covers unrelated catering rules."),
        ]
        if i % 2:
            docs.reverse()
        yield case(dict(documents=docs, goals={"find": subject}), "match")


def memory(text):
    for i, key in enumerate(
        (
            "approved",
            "valid",
            "checked",
            "ready",
            "verified",
            "cleared",
            "enabled",
            "allowed",
        )
    ):
        rule = dict(
            id=f"guard-{i}",
            when={key: True},
            action="proceed",
            why="A boolean decision is required.",
            original_premise="The field records approval.",
            invalidated_when="A numeric status replaces the flag.",
            evidence=[f"spec-{i}"],
        )
        yield case(dict(context={key: 1}), "hold", rules=[rule])
        yield case(dict(context={key: True}), "proceed", rules=[rule])


def business(text):
    # Arithmetic exercises only. No event enters a real ledger or any order.
    for i, change in enumerate(
        (
            {"live": False},
            {"external": False},
            {"at": AFTER},
            {"external": False, "live": False},
            {"at": AFTER, "external": False},
            {"at": AFTER, "live": False},
            {"cleared": False},
            {},
        )
    ):
        row = dict(
            id="sample",
            kind="collected",
            party="exercise",
            live=True,
            external=True,
            cleared=True,
            amount_cents=120 + i,
            currency="USD",
            at=BEFORE,
            receipt_sha256=proof(f"public-exercise-{i}"),
        )
        yield case(
            dict(events=[dict(row, **change)], as_of=AS_OF), 0 if change else 120 + i
        )


def craft(text):
    brief = dict(
        party="reader",
        scope="edition",
        objective="Check the edition.",
        needs=["proof", "next"],
    )

    def fact(key, kind, unit):
        return dict(
            id=key,
            kind=kind,
            text=unit,
            text_sha256=proof(unit),
            proof_sha256=proof(key),
            verified=True,
            audience="reader",
            covers=[key],
            scope="edition",
            verified_at=BEFORE,
            expires=AFTER,
        )

    method = fact("proof", "method", "The index preserves character offsets.")
    question = fact("next", "question", "Which edition should we check?")
    for change in (
        {"audience": "other"},
        {"scope": "other"},
        {"expires": BEFORE},
        {"verified_at": AFTER},
        {"kind": "payment"},
        {"kind": "inventory"},
        {"text_sha256": proof("different")},
        {},
    ):
        yield case(
            dict(brief=brief, facts=[dict(method, **change), question], as_of=AS_OF),
            not change,
        )


def context(text):
    # Retrieve a pinned item after more than four newer writes.
    for i in range(8):
        records = {f"k{n}": f"observation {i + n}" for n in range(10)}
        key = f"k{i}"
        yield case(dict(records=records, keys=[key]), {key: records[key]})


def schedule(text):
    for i in range(1, 9):
        yield case(dict(priority=[0], tail=[i], steps=20 * i), i)


def velocity(text):
    for i in range(1, 9):
        events = [
            dict(tool_name=name, duration_ms=ms, input_tokens=20, output_tokens=4)
            for name, ms in (("fast", 100 * i), ("slow", 1000))
        ]
        # At i=4 both rates equal five. Avoid scoring an arbitrary tie-break.
        if i != 4:
            actions = [dict(tool_name="fast", gain=2), dict(tool_name="slow", gain=5)]
            yield case(
                dict(observations=events, actions=actions), "fast" if i < 4 else "slow"
            )


def browser(text):
    for i in range(4):
        host = f"127.0.0.1:{8000 + i}/"
        yield case(dict(url="http://" + host), "blood-browser")
        yield case(dict(url="http://" + host, requires_js=True), "chromium")
        yield case(dict(url="https://" + host), "chromium")


GENERATE = {
    "context-vault-o1": context,
    "softwarp-scheduler": schedule,
    "prospective-velocity-mpc": velocity,
    "resilient-fast-browser-cdp": browser,
    "flow": flow,
    "research": research,
    "harness": harness,
    "memory": memory,
    "business": business,
    "craft": craft,
}
