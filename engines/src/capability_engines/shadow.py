"""Buyer-local trials of the installed release against an operator-selected control.

The trusted owner supplies a Python baseline at process launch. Sources and labels
stay in the project. Processes have separate streams and fresh workspaces. Use
an OS sandbox for any code outside the buyer's trust boundary.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from .business import SHA, require
from .harness import atomic
from .memory import exclusive
from .trials import OPERATIONS, digest, encode, evaluate, freeze, outcome, reserve


def revision():
    """Code identity independent of install path and archive timestamps."""
    return digest(
        {
            p.name: sha256(p.read_bytes()).hexdigest()
            for p in Path(__file__).parent.glob("*.py")
        }
    )


def study_path(state):
    return state / "studies.json"


def baseline_code(path):
    require(
        path and Path(path).is_file() and not Path(path).is_symlink(),
        "select a trusted local baseline",
    )
    body = Path(path).read_bytes()
    require(0 < len(body) <= 1_000_000, "invalid baseline size")
    return body


def validate_input(operation, value):
    require(
        type(value) is dict and "args" in value and type(value["args"]) is dict,
        "missing case arguments",
    )
    args = value["args"]
    allowed = {"args"}
    if operation == "harness":
        allowed.add("files")
        files = value["files"]
        require(
            isinstance(files, dict) and 0 < len(files) <= 5000,
            "source snapshot required",
        )
        for name, body in files.items():
            parts = name.split("/")
            require(
                isinstance(body, str)
                and all(
                    p and not p.startswith(".") and "\\" not in p and "\0" not in p
                    for p in parts
                ),
                "unsafe source name",
            )
        require(
            set(args) <= {"query", "limit"} and args.get("query"), "expected a query"
        )
    elif operation == "flow":
        require(
            set(args) == {"action", "notes", "phase"} and args["action"] == "preview",
            "only the deterministic delivery policy can be compared",
        )
    elif operation == "memory":
        allowed.add("rules")
        require(
            set(args) == {"context"} and type(value["rules"]) is list,
            "supply frozen routing rules",
        )
    elif operation == "research":
        require(
            args.get("documents") and not args.get("verify"),
            "provide offline source documents",
        )
    elif operation in ("business", "craft"):
        require(args.get("as_of"), "supply a reproducible decision time")
    require(set(value) == allowed, "unexpected case metadata")


def prepare(
    state, baseline, *, quote, cases, selector, training_inputs=(), deadline=None
):
    """Reserve private inputs before exposure. Only commitments leave this function."""
    terms = quote["terms"]
    require(terms["revision"] == revision(), "quote differs from installed release")
    require(
        isinstance(selector, list)
        and len(selector) <= 16
        and all(
            (type(k) is int and k >= 0) or (isinstance(k, str) and k) for k in selector
        ),
        "selector must be a list of field names and indices",
    )
    op = terms["operation"]
    require(
        isinstance(cases, list) and len(encode(cases)) <= 32 * 1024**2,
        "trial too large",
    )
    frozen = freeze(quote, cases, training_inputs=training_inputs)
    for item in frozen["request"].values():
        validate_input(op, item)
    private = frozen["private"]
    private.update(
        baseline_revision=sha256(baseline_code(baseline)).hexdigest(), selector=selector
    )
    key = frozen["commitment"] = digest(private)
    inputs = {digest(item) for item in frozen["request"].values()}
    training = {digest(item) for item in training_inputs}
    with exclusive(study_path(state), blocking=deadline is None) as file:
        db = (
            json.loads(file.read_bytes())
            if file.exists()
            else {"studies": {}, "used": [], "training": []}
        )
        require(
            not (inputs | training).intersection(db["used"])
            and not inputs.intersection(db["training"]),
            "case was already exposed",
        )
        db["used"] += sorted(inputs)
        db["training"] = sorted(training | set(db["training"]))
        db["studies"][key] = {"op": op, "status": "prepared"}
        private_path = state / (key + ".private")
        require(not private_path.exists(), "commitment already recorded")
        atomic(private_path, encode(frozen))
        atomic(file, encode(db))
    return dict(
        commitment=key,
        reservation=quote["reservation"],
        revision=terms["revision"],
        operation=op,
        cases=len(inputs),
        baseline_revision=private["baseline_revision"],
        paid_micros=0,
        authorized=False,
    )


def project(answer, selector):
    for k in selector:
        require(
            (type(k) is int and isinstance(answer, list) and 0 <= k < len(answer))
            or (isinstance(k, str) and isinstance(answer, dict) and k in answer),
            "runner omitted a measured field",
        )
        answer = answer[k]
    return answer


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate key in response")
    return result


def remaining(deadline):
    if deadline is None:
        return 180
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("shadow deadline reached")
    return left


def participant(packet, selector, control=None, *, deadline=None):
    from .watch import stop_group

    with tempfile.TemporaryDirectory(prefix="trial-arm-") as td:
        work = Path(td)
        command = [sys.executable, "-IB"]
        if control is None:
            command += ["-m", "capability_engines.shadow"]
        else:
            script = work / "baseline.py"
            script.write_bytes(control)
            command.append(str(script))
        run = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            cwd=work,
            env={"HOME": td, "TMPDIR": td, "LC_ALL": "C", "PATH": "/usr/bin:/bin"},
        )
        try:
            output, _ = run.communicate(encode(packet), timeout=remaining(deadline))
        finally:
            stop_group(run)
        require(
            run.returncode == 0 and len(output) <= 64 * 1024**2,
            "runner did not finish cleanly",
        )
        outputs = json.loads(output, object_pairs_hook=unique)
        require(
            isinstance(outputs, dict) and set(outputs) == set(packet["requests"]),
            "incomplete trial",
        )
        return {k: project(value, selector) for k, value in outputs.items()}


def decide(state, baseline, *, commitment, replay=False, deadline=None):
    require(
        isinstance(commitment, str) and SHA.fullmatch(commitment), "invalid commitment"
    )
    control = baseline_code(baseline)
    with exclusive(study_path(state), blocking=deadline is None) as file:
        db = json.loads(file.read_bytes())
        job = db["studies"][commitment]
        f = state / (commitment + ".private")
        require(
            f.is_file() and not f.is_symlink() and f.stat().st_mode & 0o077 == 0,
            "unsafe trial storage",
        )
        frozen = json.loads(f.read_bytes())
        p = frozen["private"]
        terms = p["quote"]["terms"]
        require(
            digest(p) == frozen["commitment"] == commitment
            and digest(frozen["request"]) == p["input_sha256"]
            and encode(reserve(**terms)) == encode(p["quote"])
            and p["baseline_revision"] == sha256(control).hexdigest()
            and terms["revision"] == revision()
            and job["op"] == terms["operation"],
            "trial inputs, release or control changed",
        )
        if replay:
            require("receipt" in job, "trial has no completed result")
        elif "receipt" in job:
            return job["receipt"]
        packet = dict(operation=terms["operation"], requests=frozen["request"])
        # Inputs were consumed before sending either arm. A failed arm can only
        # retry the same commitment, same control and same candidate.
        old = participant(packet, p["selector"], control, deadline=deadline)
        new = participant(packet, p["selector"], deadline=deadline)
        require(revision() == terms["revision"], "installed code changed during trial")
        scored = evaluate(frozen, old, new, timeout=remaining(deadline))
        receipt = dict(
            scope="installed-shadow/1",
            quote=p["quote"],
            result=scored,
            baseline_revision=p["baseline_revision"],
            selector_sha256=digest(p["selector"]),
        )
        receipt["sha256"] = digest(receipt)
        if replay:
            require(
                encode(receipt) == encode(job["receipt"]),
                "comparison did not reproduce",
            )
            return receipt
        job.update(receipt=receipt, status=scored["status"])
        atomic(file, encode(db))
        return receipt


def settlement(receipt):
    """Verify arithmetic and release binding. An independent issuer must attest actual replay."""
    require(
        set(receipt)
        == {
            "scope",
            "quote",
            "result",
            "baseline_revision",
            "selector_sha256",
            "sha256",
        }
        and receipt["scope"] == "installed-shadow/1",
        "expected an installed comparison",
    )
    require(
        digest({k: v for k, v in receipt.items() if k != "sha256"})
        == receipt["sha256"],
        "receipt mismatch",
    )
    quote = receipt["quote"]
    terms = quote["terms"]
    require(encode(reserve(**terms)) == encode(quote), "unrecognized reservation")
    r = receipt["result"]
    require(
        set(r)
        == {
            "reservation",
            "commitment",
            "baseline_sha256",
            "candidate_sha256",
            "grader",
            "cases",
            "wins",
            "losses",
            "both",
            "neither",
            "gain_bps",
            "sign_test_p",
            "status",
            "settlement_offer_micros",
            "paid_micros",
            "authorized",
            "receipt_sha256",
        },
        "invalid score fields",
    )
    require(
        all(
            isinstance(s, str) and SHA.fullmatch(s)
            for s in (
                receipt["baseline_revision"],
                receipt["selector_sha256"],
                terms["revision"],
                r["baseline_sha256"],
                r["candidate_sha256"],
                r["commitment"],
            )
        ),
        "missing digest",
    )
    counts = [r[k] for k in ("wins", "losses", "both", "neither")]
    gain, p, status = outcome(terms, *counts)
    amount = terms["bid_micros"] if status == "verified_lift" else 0
    require(
        r["reservation"] == quote["reservation"]
        and r["grader"] == "typed-exact-paired-v1"
        and digest({k: v for k, v in r.items() if k != "receipt_sha256"})
        == r["receipt_sha256"]
        and encode(
            [
                r[k]
                for k in (
                    "cases",
                    "gain_bps",
                    "sign_test_p",
                    "status",
                    "settlement_offer_micros",
                    "paid_micros",
                    "authorized",
                )
            ]
        )
        == encode([sum(counts), gain, p, status, amount, 0, False]),
        "score does not verify",
    )
    fee = amount * terms.get("commission_bps", 0) // 10000
    return dict(
        amount_micros=amount,
        fee_micros=fee,
        seller_micros=amount - fee,
        status=status,
        receipt=receipt["sha256"],
        paid_micros=0,
        authorized=False,
    )


def candidate(packet):
    from .cli import Project

    op = packet["operation"]
    require(op in OPERATIONS, "unknown product")
    result = {}
    for k, item in packet["requests"].items():
        validate_input(op, item)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, body in item.get("files", {}).items():
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                with file.open("x", encoding="utf-8") as stream:
                    stream.write(body)
            engine = Project(root)
            if op == "memory":
                engine.run("memory", {"initialize": item["rules"]})
            if op == "resilient-fast-browser-cdp":
                # Shadow compares dispatch policy only. Never visit a holdout URL.
                from .browser_cdp import route

                result[k] = {"backend": route(item["args"])}
            else:
                result[k] = engine.run(op, item["args"])
    return result


if __name__ == "__main__":
    os.umask(0o077)
    sys.stdout.buffer.write(
        encode(candidate(json.load(sys.stdin.buffer, object_pairs_hook=unique)))
    )
