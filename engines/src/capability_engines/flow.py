"""A durable, pull-only inbox. Capturing input never calls an agent or edits its work."""

from __future__ import annotations

import json
import secrets
import time

from .business import SHA, require
from .harness import atomic
from .memory import exclusive
from .trials import digest, encode

MAX_TEXT = 512 * 1024
PHASES = ("working", "commit", "review", "checkpoint")


def raw(text):
    require(
        type(text) is str and text.strip() and len(text.encode()) <= MAX_TEXT,
        "supply nonempty UTF-8 text up to 512 KiB",
    )
    return text


def preview(notes, phase):
    """The same deterministic delivery policy is used in production and in shadow."""
    require(phase in PHASES, "unknown work phase")
    require(type(notes) is list and len(notes) <= 4096, "invalid note list")
    unique = list(dict.fromkeys(raw(text) for text in notes))
    return dict(
        deliver=unique if phase == "checkpoint" else [],
        deferred=0 if phase == "checkpoint" else len(notes),
        untrusted_data=True,
        execute=False,
    )


def committing(state):
    """An explicit phase is still required. Do not follow linked Git directories."""
    git = state.parent / ".git"
    if git.is_symlink():
        return True
    return git.is_dir() and any(
        (git / marker).exists()
        for marker in (
            "index.lock",
            "HEAD.lock",
            "MERGE_HEAD",
            "CHERRY_PICK_HEAD",
            "rebase-merge",
            "rebase-apply",
        )
    )


def inbox(state, action, *, text=None, phase=None, batch=None):
    """One short critical section per operation. Never hold it during a trial or job."""
    from .watch import busy

    started = time.monotonic_ns()
    path = state / "inbox.json"
    with exclusive(path):
        db = (
            json.loads(path.read_bytes())
            if path.exists()
            else dict(pending=[], offered=0, last_ack=None)
        )
        pending = db["pending"]
        if action == "capture":
            require(phase is None and batch is None, "unexpected capture option")
            item = dict(id=secrets.token_hex(16), text=raw(text))
            require(
                len(pending) < 4096, "acknowledge a checkpoint before capturing more"
            )
            pending.append(item)
            payload = encode(db)
            require(len(payload) <= 16 * 1024**2, "inbox full")
            atomic(path, payload)
            return dict(
                status="buffered",
                level="L0",
                id=item["id"],
                pending=len(pending),
                capture_ms=(time.monotonic_ns() - started) / 1e6,
                interrupted=False,
                executed=False,
            )

        require(text is None, "unexpected text")
        if action == "status":
            require(phase is None and batch is None, "unexpected status option")
            metrics, live = state / "impact.json", state / "progress.json"
            running = busy(state)
            return dict(
                pending=len(pending),
                offered=db["offered"],
                running=running,
                progress=json.loads(live.read_bytes())
                if running and live.exists()
                else None,
                last_run=json.loads(metrics.read_bytes()) if metrics.exists() else None,
            )

        if action == "fold":
            require(batch is None and phase in PHASES, "supply the current phase")
            # A checkpoint is asserted by the consumer, never inferred from the note.
            # An active supervised job vetoes delivery even if a client asks early.
            if phase != "checkpoint" or busy(state) or committing(state):
                return dict(
                    status="deferred", pending=len(pending), deliver=[], execute=False
                )
            if not pending:
                return dict(status="empty", pending=0, deliver=[], execute=False)
            if not db["offered"]:
                db["offered"] = len(pending)
                atomic(path, encode(db))
            window = pending[: db["offered"]]
            return dict(
                status="review",
                batch=digest(window),
                pending=len(pending),
                **preview([item["text"] for item in window], phase),
            )

        require(action == "ack" and phase is None, "unknown inbox action")
        require(isinstance(batch, str) and SHA.fullmatch(batch), "missing batch digest")
        if batch == db["last_ack"]:
            return dict(status="acknowledged", removed=0, pending=len(pending))
        n = db["offered"]
        require(n and batch == digest(pending[:n]), "stale or unknown batch")
        db.update(pending=pending[n:], offered=0, last_ack=batch)
        atomic(path, encode(db))
        return dict(status="acknowledged", removed=n, pending=len(pending) - n)


def run(project, action="capture", **args):
    if action == "preview":
        return preview(**args)
    if action == "watch":
        from .watch import supervise

        require(not args and project.watch_plan, "operator must pin a plan at launch")
        return supervise(project.root, project.state, project.watch_plan)
    return inbox(project.state, action, **args)


def checkpoint(project, integrate):
    """Fold a stable batch into a trusted agent's next plan, then acknowledge.

    The caller persists its plan idempotently by batch ID. A crash or an explicit
    refusal leaves the exact same notes ready for retry. No lock spans user code.
    """
    batch = project.run("flow", {"action": "fold", "phase": "checkpoint"})
    if batch["status"] != "review":
        return batch
    if integrate(batch["batch"], tuple(batch["deliver"])) is not True:
        return dict(status="pending", batch=batch["batch"], pending=batch["pending"])
    return project.run("flow", {"action": "ack", "batch": batch["batch"]})
