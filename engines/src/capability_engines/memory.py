"""Why-first local routing rules. Only a disjoint, measured improvement replaces a rule."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from collections import Counter

from .business import require, token
from .harness import atomic
from .trials import digest, encode, evaluate, freeze, reserve


def rule(rule_id, when, action, *, why, original_premise, invalidated_when, evidence):
    require(
        isinstance(when, dict) and bool(when) and all(isinstance(v, (str, int, bool)) for v in when.values()),
        "nonempty equality conditions required",
    )
    require(
        all(
            isinstance(s, str) and 8 <= len(s.strip()) <= 1500
            for s in (why, original_premise, invalidated_when)
        ),
        "state why, the premise and its falsifier",
    )
    require(
        isinstance(evidence, list) and evidence and all(token(v) for v in evidence), "cite an observation"
    )
    return dict(
        id=token(rule_id),
        when={token(k): v for k, v in when.items()},
        action=token(action),
        why=why,
        original_premise=original_premise,
        invalidated_when=invalidated_when,
        evidence=evidence,
    )


def validate(r):
    item = dict(r)
    return rule(item.pop("id"), **item)


def match(when, context):
    return all(k in context and encode(context[k]) == encode(v) for k, v in when.items())


def decide(rules, context, fallback="hold"):
    for r in rules:
        if match(r["when"], context):
            return dict(action=r["action"], rule_id=r["id"], why=r["why"], evidence=r["evidence"])
    return dict(action=token(fallback), rule_id=None, why="No active premise matches.", evidence=[])


def accuracy(policy, observations, fallback):
    return sum(decide(policy, e["input"], fallback)["action"] == e["expected"] for e in observations)


def synthesize(rules, observations, fallback="hold"):
    """Search deletion, action substitution and single-feature refinements.

    The generator sees only past friction. It cannot supply a score or touch
    executables. An improvement removes the old active branch in the same file.
    """
    rules = [validate(r) for r in rules]
    require(len(set(r["id"] for r in rules)) == len(rules), "duplicate rule")
    require(len(set(token(r["id"]) for r in observations)) == len(observations), "duplicate observation")
    require(len({digest(r["input"]) for r in observations}) == len(observations), "repeated input")
    require(all(token(r["expected"]) for r in observations), "expected actions required")
    incumbent = accuracy(rules, observations, fallback)
    best = incumbent
    plan = None
    for j, r in enumerate(rules):
        triggered = [e for e in observations if decide(rules, e["input"], fallback)["rule_id"] == r["id"]]
        broken = [e for e in triggered if e["expected"] != r["action"]]
        if len(broken) < 2:
            continue
        evidence = [e["id"] for e in broken]
        options = [[]]

        # Prefer smaller programs at equal training performance.
        def revised(when, action):
            return rule(
                "fix-" + digest([r["id"], when, action, evidence])[:20],
                when,
                action,
                why=f"{len(broken)} observed counterexamples to {r['id']} require a different route.",
                original_premise=r["original_premise"],
                invalidated_when="New independent observations erase the accuracy gain or introduce an unsafe route.",
                evidence=evidence,
            )

        for action, n in sorted(Counter(e["expected"] for e in broken).items()):
            if n >= 2:
                options.append([revised(r["when"], action)])
        counts = Counter(
            (k, encode(v), e["expected"])
            for e in broken
            for k, v in e["input"].items()
            if k not in r["when"] and isinstance(v, (str, int, bool))
        )
        for (k, raw, action), n in sorted(counts.items()):
            if n >= 2:
                options.append([revised({**r["when"], k: json.loads(raw)}, action), r])
        for patch in options:
            candidate = rules[:j] + patch + rules[j + 1 :]
            score = accuracy(candidate, observations, fallback)
            if score <= best:
                continue
            best = score
            plan = dict(
                target=r["id"],
                premise=r["original_premise"],
                why=r["why"],
                invalidated_when=r["invalidated_when"],
                witnesses=evidence,
                replaced=r not in patch,
                policy=candidate,
                base_sha256=digest(rules),
                candidate_sha256=digest(candidate),
                correct_before=incumbent,
                correct_after=score,
                training_count=len(observations),
            )
    return plan


@contextmanager
def exclusive(path, *, blocking=True):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        if path.is_symlink():
            raise PermissionError("policy may not be a link")
        yield path


def initialize(path, rules, *, fallback="hold"):
    data = dict(active=[validate(r) for r in rules], fallback=token(fallback), revision=0, history=[])
    require(len({r["id"] for r in data["active"]}) == len(rules), "duplicate rule")
    with exclusive(path) as f:
        require(not f.exists(), "policy already initialized")
        atomic(f, encode(data))
    return digest(data)


def apply(path, observations, holdout, *, quote=None):
    """Consume a fresh labeled holdout once. Persist evidence even for a rejected policy."""
    with exclusive(path) as f:
        state = json.loads(f.read_bytes())
        current = state["active"]
        fallback = state["fallback"]
        training_hashes = {digest(r["input"]) for r in observations}
        seen = {key for item in state["history"] for key in item["holdout"]}
        require(not training_hashes & seen, "previous holdout leaked into training")
        novel = [digest(r["input"]) for r in holdout]
        require(not seen.intersection(novel), "held-out evidence already used")
        plan = synthesize(current, observations, fallback)
        if not plan:
            return dict(status="unchanged", reason="no recurring and repairable failure", authorized=False)
        terms = quote or reserve("memory", "local-builder", "local-owner", plan["candidate_sha256"], 0, 0, 0)
        require(
            terms["terms"]["operation"] == "memory"
            and terms["terms"]["revision"] == plan["candidate_sha256"],
            "reservation must bind to the candidate policy",
        )
        split = freeze(terms, holdout, training_inputs=[r["input"] for r in observations])

        def run(policy):
            return {k: decide(policy, x, fallback)["action"] for k, x in split["request"].items()}

        receipt = evaluate(split, run(current), run(plan["policy"]))
        promoted = receipt["status"] == "verified_lift"
        audit = dict(
            plan={k: v for k, v in plan.items() if k != "policy"},
            receipt=receipt,
            holdout=novel,
            promoted=promoted,
            prior=current if promoted else None,
        )
        state["history"].append(audit)
        if promoted:
            state.update(active=plan["policy"], revision=state["revision"] + 1)
        atomic(f, encode(state))
        require(json.loads(f.read_bytes()) == state, "policy readback failed")
        return dict(
            status=receipt["status"],
            revision=state["revision"],
            target=plan["target"],
            prior_removed=promoted and plan["replaced"],
            receipt=receipt,
            authorized=False,
        )


def revert(path, expected, why):
    """Compare-and-swap rollback. Previously used test examples remain spent."""
    with exclusive(path) as f:
        state = json.loads(f.read_bytes())
        require(
            expected == digest(state["active"]) and len(why.strip()) >= 8, "stale policy or missing reason"
        )
        previous = next(
            (x for x in reversed(state["history"]) if x["promoted"] and not x.get("rolled_back")), None
        )
        require(previous and previous["plan"]["candidate_sha256"] == expected, "no rollback for this policy")
        require(digest(previous["prior"]) == previous["plan"]["base_sha256"], "corrupt rollback")
        previous["rolled_back"] = why
        state.update(active=previous["prior"], revision=state["revision"] + 1)
        atomic(f, encode(state))
        return dict(revision=state["revision"], policy_sha256=digest(state["active"]))
