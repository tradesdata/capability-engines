"""Exercise the actual installed CLI, stdio, supervisor, signing and comparison processes."""

import json
import select
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from capability_engines import control, flow, onboard, receipts, shadow, trials, watch
from capability_engines.cli import Project, rpc

CLI = Path(sys.executable).with_name("capability-engines")
IMMEDIATE = Path(control.__file__)
BATCHED = Path(__file__).with_name("baseline.py")
if not BATCHED.exists():
    BATCHED = Path(__file__).parent.parent / "examples" / "baseline.py"


def checksum(x):
    return sha256(x.encode()).hexdigest()


def study(prefix="release", immediate=False):
    rows = []
    for index, name in enumerate(
        (
            "editing",
            "reviewing",
            "rebasing",
            "signing",
            "merging",
            "packing",
            "indexing",
            "tagging",
        )
    ):
        notes = [f"{prefix} {name} {index}", f"Follow up about {name}"]
        phase = ("working", "commit", "review")[index % 3]
        rows.append(
            dict(
                input=dict(args=dict(action="preview", notes=notes, phase=phase)),
                expected=notes if immediate else [],
            )
        )
    return dict(
        operation="flow",
        selector=["deliver"],
        cases=rows,
        terms=dict(
            seller=checksum("seller"),
            buyer=checksum("buyer"),
            floor_micros=160000,
            bid_micros=200000,
            cap_micros=210000,
            commission_bps=2000,
        ),
    )


class Installed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = Project(self.root)
        self.state = self.project.state

    def run_cli(self, *args, stdin=b"", code=0):
        proc = subprocess.run(
            [CLI, *args],
            input=stdin,
            cwd=self.root,
            capture_output=True,
            check=False,
            timeout=55,
        )
        self.assertEqual(proc.returncode, code, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout else None

    def test_exact_capture_and_at_least_once_delivery(self):
        note = "  TODO\r\n保留原文\n$ touch NEVER_RUN\n"
        raw = self.run_cli("capture", stdin=note.encode())
        self.assertEqual(raw["level"], "L0")
        self.assertNotIn(note, str(raw))
        self.project.run("flow", dict(text=note))
        for phase in ("working", "review", "commit"):
            self.assertEqual(
                self.project.run("flow", dict(action="fold", phase=phase))["deliver"],
                [],
            )
        req = dict(action="fold", phase="checkpoint")
        first = self.project.run("flow", req)
        self.assertEqual(first["deliver"], [note])
        self.assertTrue(first["untrusted_data"])
        self.assertFalse(first["execute"])
        self.project.run("flow", dict(text="queued after checkpoint"))
        restarted = Project(self.root)
        self.assertEqual(restarted.run("flow", req)["batch"], first["batch"])
        with self.assertRaises(ValueError):
            restarted.run("flow", dict(action="ack", batch="0" * 64))
        ack = dict(action="ack", batch=first["batch"])
        self.assertEqual(restarted.run("flow", ack)["removed"], 2)
        self.assertEqual(restarted.run("flow", ack)["removed"], 0)
        self.assertEqual(
            restarted.run("flow", req)["deliver"], ["queued after checkpoint"]
        )
        self.assertEqual(self.state.stat().st_mode & 0o077, 0)
        self.assertEqual((self.state / ".gitignore").read_text(), "*\n")
        self.assertFalse((self.root / "NEVER_RUN").exists())

    def test_checkpoint_persists_plan_before_ack_and_supports_retry(self):
        self.project.run("flow", dict(text="review cleanup"))
        target = self.root / "next.json"

        def integrate(key, notes):
            self.project.run("flow", dict(text="new thought during planning"))
            target.write_bytes(trials.encode(dict(batch=key, tasks=notes)))
            return True

        def unresolved(key, notes):
            return False

        pending = flow.checkpoint(self.project, unresolved)
        self.assertEqual(pending["status"], "pending")
        result = flow.checkpoint(self.project, integrate)
        self.assertEqual((result["removed"], result["pending"]), (1, 1))
        self.assertEqual(
            json.loads(target.read_bytes()),
            dict(batch=pending["batch"], tasks=["review cleanup"]),
        )
        self.assertEqual(
            self.project.run("flow", dict(action="fold", phase="checkpoint"))[
                "deliver"
            ],
            ["new thought during planning"],
        )

    def test_all_public_problem_prompts_match(self):
        for name, text in (
            ("flow", "I lose ideas mid-commit."),
            ("harness", "Where is this defined?"),
            ("research", "Where is the evidence?"),
            ("memory", "We keep repeating a mistake."),
            ("craft", "Can I substantiate this claim?"),
            ("business", "Which payments cleared?"),
        ):
            self.assertEqual(onboard.route(text)["selected"], [name])
        large = "where " * 75000 + " Traceback: cannot find a function definition"
        self.assertEqual(onboard.route(large)["selected"][0], "harness")

    def test_concurrent_capture_no_loss_or_duplicate(self):
        def save(i):
            return Project(self.root).run("flow", dict(text=f"item {i}"))

        with ThreadPoolExecutor(max_workers=8) as pool:
            records = list(pool.map(save, range(48)))
        self.assertEqual(len({r["id"] for r in records}), 48)
        self.assertEqual(sorted(r["pending"] for r in records), list(range(1, 49)))
        first = self.project.run("flow", dict(action="fold", phase="checkpoint"))
        self.assertCountEqual(first["deliver"], [f"item {i}" for i in range(48)])

    def test_flow_unsafe_inputs_are_inert(self):
        for req in (
            dict(text="  "),
            dict(action="fold"),
            dict(text="a" * (flow.MAX_TEXT + 1)),
            dict(action="preview", notes=["text"], phase="unknown"),
            dict(action="watch"),
            dict(action="ack", batch="unknown"),
        ):
            with self.assertRaises(ValueError):
                self.project.run("flow", req)
        secret = self.root / "outside"
        secret.write_text("unrelated content")
        (self.state / "inbox.json").symlink_to(secret)
        with self.assertRaises(ValueError):
            self.project.run("flow", dict(text="never append"))
        self.assertEqual(secret.read_text(), "unrelated content")

    def test_all_routes_run_replays_and_signed_decisions(self):
        for op, phrase in {
            "flow": "New ideas interrupt my focus during commits",
            "research": "Check research papers and retrieve exact citations",
            "memory": "My routing policy repeats the same mistakes",
            "harness": "Find the function definition in a codebase",
            "craft": "Review unsupported claims in a proposal",
            "business": "Test checkouts inflate cash receipts",
        }.items():
            with self.subTest(op=op):
                report = self.run_cli("onboard", stdin=phrase.encode())
                self.assertLess(report["wall_seconds"], 50)
                self.assertEqual(report["compared"], [op])
                self.assertEqual(report["scope"], "public_check")
                self.assertNotIn(phrase, str(report))
                (row,) = report["results"]
                signed = row["signed"]
                self.assertEqual(
                    json.loads((self.root / row["receipt_file"]).read_bytes()), signed
                )
                pin = self.run_cli("identity")["signer_sha256"]
                verified = self.run_cli(
                    "verify", "--pin", pin, stdin=trials.encode(signed)
                )
                self.assertTrue(verified["signature_verified"])
                self.assertFalse(verified["authorized"])
                self.assertEqual(verified["paid_micros"], 0)
                self.assertIsNone(signed["payload"]["order"]["external_order"])
                self.assertEqual(
                    row["amount_micros"], 0 if op == "research" else 100000
                )
                with self.assertRaises(ValueError):
                    receipts.intent(
                        signed,
                        pin,
                        checksum("grant"),
                        checksum("holder"),
                        checksum("purpose"),
                    )

    def test_multi_route_and_fallback(self):
        result = self.project.run(
            "onboard",
            dict(text="Codebase function definition and research paper citations"),
        )
        self.assertCountEqual(result["compared"], ["research", "harness"])
        for item in result["results"]:
            self.assertEqual(
                item["signed"]["payload"]["trial"]["quote"]["terms"]["family_size"], 2
            )
        route = onboard.route("🤔 ... なんだろう")
        self.assertTrue(route["fallback"])
        self.assertEqual(route["selected"], ["flow"])

    def test_independent_control_tie_evicts_active_route_and_old_offer(self):
        text = "buffer a thought while I commit"
        public = self.run_cli("onboard", "--text", text)["results"][0]["signed"]
        win = self.run_cli("onboard", "--text", text, "--baseline", IMMEDIATE)[
            "results"
        ][0]
        self.assertEqual(win["scope"], "buyer_control")
        self.assertEqual(win["status"], "verified_lift")
        pin = self.run_cli("identity")["signer_sha256"]
        body = trials.encode(win["signed"])
        self.assertEqual(
            self.run_cli("adopt", "--pin", pin, stdin=body)["status"], "adopted_locally"
        )
        request = trials.encode(dict(operation="flow", args=dict(action="status")))
        self.assertGreaterEqual(self.run_cli("use", stdin=request)["pending"], 1)
        tie = self.run_cli("onboard", "--text", text, "--baseline", BATCHED)["results"][
            0
        ]
        self.assertEqual(
            (tie["status"], tie["amount_micros"], tie["fee_micros"]), ("evicted", 0, 0)
        )
        self.assertEqual(tie["signed"]["payload"]["trial"]["result"]["gain_bps"], 0)
        self.run_cli("adopt", "--pin", pin, stdin=body, code=2)
        self.run_cli("adopt", "--pin", pin, stdin=trials.encode(public), code=2)
        self.run_cli("adopt", "--pin", pin, stdin=trials.encode(tie["signed"]), code=2)
        self.run_cli("use", stdin=request, code=2)

    def test_signed_opportunity_cost_boundary(self):
        private = self.root / "holdout.json"
        args = ("onboard", "--baseline", IMMEDIATE, "--study", private)
        pin = self.run_cli("identity")["signer_sha256"]
        for floor, expected, amount in (
            (9999, "verified_lift", 200000),
            (10000, "evicted", 0),
        ):
            data = study("threshold-" + str(floor))
            data["terms"]["reservation_bps"] = floor
            private.write_bytes(trials.encode(data))
            row = self.run_cli(*args, stdin=b"checkpoint")["results"][0]
            envelope = row["signed"]
            verdict = self.run_cli(
                "verify", "--pin", pin, stdin=trials.encode(envelope)
            )
            self.assertEqual(verdict["status"], expected)
            self.assertEqual(verdict["amount_micros"], amount)
            self.assertEqual(verdict["paid_micros"], 0)
            self.assertFalse(verdict["authorized"])
            self.assertEqual(envelope["payload"]["trial"]["result"]["gain_bps"], 10000)
            envelope["payload"]["trial"]["quote"]["terms"]["reservation_bps"] = 0
            self.run_cli("verify", "--pin", pin, stdin=trials.encode(envelope), code=2)

    def test_private_study_order_intent_and_reuse_guard(self):
        private = self.root / "holdout.json"
        private.write_bytes(trials.encode(study()))
        args = ("onboard", "--baseline", IMMEDIATE, "--study", private)
        result = self.run_cli(*args, stdin=b"Notes arrive during the commit")
        self.assertEqual(result["scope"], "buyer_holdout")
        self.assertEqual(result["price_basis"], "buyer_terms")
        signed = result["results"][0]["signed"]
        pin = self.run_cli("identity")["signer_sha256"]
        refs = dict(
            grant=checksum("g"), beneficiary=checksum("h"), purpose=checksum("p")
        )
        intent = self.run_cli(
            "intent", "--pin", pin, stdin=trials.encode(dict(envelope=signed, **refs))
        )
        self.assertEqual(
            intent["command"]["request"],
            signed["payload"]["trial"]["result"]["commitment"],
        )
        self.assertEqual(intent["command"]["maxMicros"], 200000)
        self.assertFalse(intent["authorized"])
        self.assertIsNone(intent["external_order"])
        self.assertEqual(signed["payload"]["settlement"]["seller_micros"], 160000)
        self.assertNotIn("rebasing", str(signed))
        self.run_cli(*args, stdin=b"Another note", code=2)
        private.write_bytes(trials.encode(study("urgent", immediate=True)))
        lost = self.run_cli(*args, stdin=b"Immediate notification needed")["results"][0]
        self.assertEqual(
            lost["signed"]["payload"]["trial"]["result"]["gain_bps"], -10000
        )
        self.assertEqual((lost["status"], lost["amount_micros"]), ("evicted", 0))
        self.run_cli(
            "intent",
            "--pin",
            pin,
            stdin=trials.encode(dict(envelope=lost["signed"], **refs)),
            code=2,
        )

    def test_wrong_pin_altered_receipt_or_authority_rejected(self):
        envelope = self.project.run("onboard", dict(text="too many interruptions"))[
            "results"
        ][0]["signed"]
        pin = receipts.identity(self.state)["signer_sha256"]
        self.assertEqual((self.state / "replay_ed25519").stat().st_mode & 0o077, 0)
        with self.assertRaises(ValueError):
            receipts.verify(envelope, "0" * 64)
        for group, field, value in (
            ("settlement", "amount_micros", 100001),
            ("settlement", "authorized", True),
            ("order", "paid_micros", 100000),
            ("install", "active", True),
            ("trial", "baseline_revision", "0" * 64),
        ):
            changed = deepcopy(envelope)
            changed["payload"][group][field] = value
            with self.assertRaises((subprocess.CalledProcessError, ValueError)):
                receipts.verify(changed, pin)
        altered = deepcopy(envelope)
        altered["signature"] = "invalid"
        with self.assertRaises(ValueError):
            receipts.verify(altered, pin)
        # A file chosen by the buyer cannot add hidden commands to a shadow arm.
        with self.assertRaises(ValueError):
            shadow.validate_input("flow", dict(args=dict(action="watch")))

    def test_rails_never_infer_enrollment_or_cash(self):
        self.assertFalse(self.run_cli("rails")["issuersConfigured"])
        pins = {role: checksum(role) for role in receipts.ROLES}
        bad = [
            dict(pins, admin=pins["acceptance"]),
            dict(pins, admin="0" * 64),
            {"admin": pins["admin"]},
        ]
        for malformed in bad:
            self.assertFalse(receipts.rails(malformed)["issuersConfigured"])
        path = self.root / "public.json"
        path.write_bytes(trials.encode(pins))
        result = self.run_cli("rails", "--issuers", path)
        self.assertTrue(result["issuersConfigured"])
        for flag in (
            "checkout_enabled",
            "payment_configured",
            "issuer_identity_verified",
            "authorized",
        ):
            self.assertFalse(result[flag])

    def test_hanging_control_fails_closed_in_budget(self):
        slow = self.root / "wait.py"
        slow.write_text("import time\ntime.sleep(90)\n")
        start = time.monotonic()
        report = self.run_cli(
            "onboard",
            "--text",
            "my commit stalls",
            "--baseline",
            slow,
            "--seconds",
            "0.5",
            code=3,
        )
        self.assertLess(time.monotonic() - start, 4)
        (outcome,) = report["results"]
        self.assertEqual(
            (outcome["status"], outcome["paid_micros"], outcome["signed"]),
            ("timeout", 0, None),
        )
        self.assertFalse(list(self.state.glob("*.lift.json")))

    def test_real_impact_counts_gains_and_regressions(self):
        spec = dict(
            run=[
                sys.executable,
                "-c",
                "from pathlib import Path; Path('built').touch()",
            ],
            checks={
                "built": ["test", "-f", "built"],
                "prior": ["test", "!", "-f", "built"],
            },
            stall_seconds=2,
            max_seconds=4,
        )
        path = self.root / "plan.json"
        path.write_bytes(trials.encode(spec))
        result = self.run_cli("watch", "--watch-plan", path)
        self.assertEqual(
            (result["status"], result["gained"], result["lost"]),
            ("completed", ["built"], ["prior"]),
        )
        self.assertEqual(result["structural_impact"], 0)
        spec["checks"] = {"done": ["test", "-f", "finished"]}
        spec["run"] = [
            sys.executable,
            "-c",
            "from pathlib import Path; Path('finished').touch()",
        ]
        path.write_bytes(trials.encode(spec))
        measured = self.run_cli("watch", "--watch-plan", path)
        self.assertEqual(measured["structural_impact"], 1)
        self.assertAlmostEqual(
            measured["impact_per_second"], 1 / measured["wall_seconds"]
        )
        self.assertEqual(
            self.project.run("flow", dict(action="status"))["last_run"], measured
        )
        spec["checks"]["repeat"] = spec["checks"]["done"]
        with self.assertRaises(ValueError):
            watch.plan(spec)

    def test_mcp_capture_during_stalled_job_and_checkpoint_recovery(self):
        spec = dict(
            run=[
                sys.executable,
                "-c",
                "from pathlib import Path; import time; Path('running').touch(); time.sleep(60)",
            ],
            checks={"done": ["test", "-f", "completed"]},
            stall_seconds=2,
            max_seconds=4,
        )
        plan = self.root / "plan.json"
        plan.write_bytes(trials.encode(spec))
        with subprocess.Popen(
            [CLI, "mcp", "--watch-plan", plan],
            cwd=self.root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        ) as proc:

            def call(seq, **args):
                msg = dict(
                    jsonrpc="2.0",
                    id=seq,
                    method="tools/call",
                    params=dict(name="flow", arguments=args),
                )
                proc.stdin.write(trials.encode(msg) + b"\n")

            def read(seq):
                self.assertTrue(select.select([proc.stdout], [], [], 6)[0])
                answer = json.loads(proc.stdout.readline())
                self.assertEqual(answer["id"], seq)
                return json.loads(answer["result"]["content"][0]["text"])

            try:
                call(1, action="watch")
                until = time.monotonic() + 3
                while not (self.root / "running").exists() and time.monotonic() < until:
                    time.sleep(0.01)
                self.assertTrue((self.root / "running").exists())
                call(2, text="do not interrupt the build")
                self.assertEqual(read(2)["status"], "buffered")
                call(3, action="fold", phase="checkpoint")
                self.assertEqual(read(3)["status"], "deferred")
                call(5, action="status")
                live = read(5)
                self.assertTrue(live["running"])
                self.assertIn(live["progress"]["status"], {"checking", "running"})
                report = read(1)
                self.assertTrue(report["stopped"])
                self.assertEqual(report["status"], "stalled")
                self.assertLess(report["wall_seconds"], 4)
                call(4, action="fold", phase="checkpoint")
                self.assertEqual(read(4)["deliver"], ["do not interrupt the build"])
            finally:
                proc.stdin.close()
                proc.wait(timeout=8)

    def test_mcp_raw_intake_and_no_client_paths(self):
        for name, args in (
            ("flow", dict(action="watch", command=["touch", "bad"])),
            ("flow", dict(action="watch", pid=1)),
            ("onboard", dict(text="raw", baseline="bad.py")),
            ("adopt", {}),
            ("intent", {}),
            ("verify", {}),
        ):
            self.assertIn(
                "error",
                rpc(
                    self.project,
                    dict(
                        id=1,
                        method="tools/call",
                        params=dict(name=name, arguments=args),
                    ),
                ),
            )
        msg = dict(
            jsonrpc="2.0",
            id=5,
            method="tools/call",
            params=dict(
                name="onboard", arguments=dict(text="keeps interrupting my thoughts")
            ),
        )
        reply = self.run_cli("mcp", stdin=trials.encode(msg) + b"\n")
        report = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(report["compared"], ["flow"])
        self.assertTrue(report["results"][0]["signed"]["payload"]["replayed"])
        self.assertFalse((self.root / "bad").exists())


if __name__ == "__main__":
    unittest.main()
