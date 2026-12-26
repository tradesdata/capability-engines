"""Measure net verified outcomes per wall second for one interruptible child group."""

from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import time
from contextlib import contextmanager

from .business import require, token
from .harness import atomic
from .trials import digest, encode


@contextmanager
def lease(state):
    # Separate from the inbox lock. Neither capture nor status waits behind a child.
    fd = os.open(state / "watch.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def busy(state):
    try:
        with lease(state):
            return False
    except BlockingIOError:
        return True


def command(argv):
    require(
        type(argv) is list
        and 1 <= len(argv) <= 128
        and all(type(a) is str and "\0" not in a for a in argv)
        and argv[0],
        "use an argument vector",
    )
    return argv


def plan(data):
    require(
        type(data) is dict
        and set(data) == {"run", "checks", "stall_seconds", "max_seconds"},
        "supply a command, checks and both deadlines",
    )
    command(data["run"])
    checks = data["checks"]
    require(type(checks) is dict and 1 <= len(checks) <= 32, "supply 1 to 32 checks")
    for name, argv in checks.items():
        token(name)
        command(argv)
    require(
        len({digest(argv) for argv in checks.values()}) == len(checks),
        "duplicate probe",
    )
    stall, maximum = data["stall_seconds"], data["max_seconds"]
    require(
        all(type(v) in (int, float) for v in (stall, maximum))
        and 0.25 <= stall <= maximum <= 86400,
        "invalid wall limits",
    )
    return data


def stop_group(child):
    """Only reap descendants of the new session we created. Never signal a supplied PID."""
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait()


def launch(argv, root):
    return subprocess.Popen(
        argv,
        cwd=root,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def measure(root, checks, deadline):
    passed = set()
    for name, argv in checks.items():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        child = launch(argv, root)
        try:
            code = child.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError from exc
        finally:
            stop_group(child)
        require(code in (0, 1), "a check failed to run")
        if code == 0:
            passed.add(name)
    return passed


def supervise(root, state, spec):
    """Count pass transitions minus regressions. Repeated signals never buy extra time."""
    plan(spec)
    with lease(state):
        start = time.monotonic()
        limit = start + spec["max_seconds"]
        stall = spec["stall_seconds"]
        checks = spec["checks"]
        live = state / "progress.json"
        atomic(live, encode(dict(status="checking", plan_sha256=digest(spec))))
        initial = measure(root, checks, min(limit, start + stall))
        best = 0
        last_progress = time.monotonic()
        last = initial
        job = launch(spec["run"], root)
        reason = "stalled"
        try:
            while True:
                deadline = min(limit, last_progress + stall)
                # Always remeasure after observing exit, even for subsecond work.
                exited = job.poll() is not None
                try:
                    last = measure(root, checks, deadline)
                except TimeoutError:
                    reason = "wall_limit" if deadline == limit else "stalled"
                    break
                now = time.monotonic()
                if now >= deadline:
                    reason = "wall_limit" if deadline == limit else "stalled"
                    break
                impact = len(last) - len(initial)
                if impact > best:
                    best, last_progress = impact, now
                if exited:
                    reason = "completed" if job.returncode == 0 else "failed"
                    break
                elapsed = now - start
                deadline = min(limit, last_progress + stall)
                atomic(
                    live,
                    encode(
                        dict(
                            status="running",
                            plan_sha256=digest(spec),
                            checks=len(checks),
                            structural_impact=impact,
                            best_impact=best,
                            wall_seconds=elapsed,
                            impact_per_second=impact / elapsed,
                            remaining_seconds=max(0, deadline - now),
                        )
                    ),
                )
                time.sleep(min(0.25, stall / 5, max(0, deadline - now)))
        finally:
            stop_group(job)
        elapsed = time.monotonic() - start
        result = dict(
            status=reason,
            stopped=reason in {"stalled", "wall_limit"},
            plan_sha256=digest(spec),
            checks=len(checks),
            before=len(initial),
            after=len(last),
            gained=sorted(last - initial),
            lost=sorted(initial - last),
            structural_impact=len(last) - len(initial),
            wall_seconds=elapsed,
            impact_per_second=(len(last) - len(initial)) / elapsed,
            paid_micros=0,
            authorized=False,
        )
        atomic(state / "impact.json", encode(result))
        return result
