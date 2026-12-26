"""Exercise map storage, scheduling and the local calibration hook without a service."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from capability_engines import scheduler, vault, velocity


class Ribbon(unittest.TestCase):
    def test_exact_retrieval_and_deterministic_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "map"
            records = {f"obs-{i}": f"test {i**2}" for i in range(4096)}
            records.update({"空": "", "é": "a\nb", "e\u0301": "distinct key"})
            first = vault.build(path, records)
            self.assertEqual(first["sha256"], sha256(path.read_bytes()).hexdigest())
            self.assertEqual(first, vault.build(path, dict(reversed(records.items()))))
            with vault.Vault(path, first["sha256"]) as mapped:
                for key, value in records.items():
                    self.assertEqual(mapped.lookup(key), value)
                for i in range(1024):
                    self.assertIsNone(mapped.lookup(f"absent-{i}"))
        self.assertEqual(
            vault.run({"records": {"a": ""}, "keys": ["z", "a"]})["values"], {"z": None, "a": ""}
        )

    def test_pin_and_mapped_drift(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "map"
            old = vault.build(path, {"x": "a"})
            current = vault.build(path, {"x": "b"})
            with self.assertRaisesRegex(ValueError, "digest"):
                vault.Vault(path, old["sha256"])
            with vault.Vault(path, current["sha256"]) as mapped:
                self.assertEqual(mapped.lookup("x"), "b")
                with path.open("ab") as stream:
                    stream.write(b"!")
                with self.assertRaisesRegex(ValueError, "changed"):
                    mapped.lookup("x")
            with self.assertRaisesRegex(ValueError, "digest"):
                vault.Vault(path, current["sha256"])

    def test_bad_record_and_path_injection(self):
        for payload in [
            {"records": {}, "keys": ["a"]},
            {"records": {"a": None}, "keys": ["a"]},
            {"records": {"a": "a"}, "keys": ["x", "x"]},
            {"records": {"a": "a"}, "keys": ["a"], "path": "file"},
        ]:
            with self.assertRaises(ValueError):
                vault.run(payload)


class Softwarp(unittest.TestCase):
    def test_tiers_each_cycle_and_every_window(self):
        high, tail = list(range(37)), list(range(90, 101))
        result = scheduler.run({"priority": high, "tail": tail, "steps": 2200, "seed": 13})
        self.assertEqual(result["state_bytes"], 9340)
        self.assertEqual(result["tail_served"], 110)
        jobs = result["jobs"]
        prefix = 0
        for i, job in enumerate(jobs, 1):
            prefix += job in tail
            self.assertGreaterEqual(prefix * 20, i)
            if i >= 20:
                self.assertEqual(sum(j in tail for j in jobs[i - 20 : i]), 1)
        for tier in (high, tail):
            stream = [job for job in jobs if job in tier]
            n = len(tier)
            for i in range(0, len(stream) - n + 1, n):
                self.assertCountEqual(stream[i : i + n], tier)
            self.assertNotEqual(stream[:n], tier)

    def test_full_size_and_single_tier(self):
        jobs = list(range(scheduler.MAX_JOBS))
        for high, low in ((jobs, []), ([], jobs)):
            result = scheduler.run({"priority": high, "tail": low, "steps": len(jobs)})
            self.assertCountEqual(result["jobs"], jobs)
            self.assertEqual(result["tail_served"], len(low))
        self.assertEqual(
            scheduler.run({"priority": [1], "tail": [2], "steps": 20})["jobs"], [2] + [1] * 19
        )

    def test_resume_is_exact_across_tail_boundary(self):
        current = scheduler.Scheduler([1, 2, 3, 4, 5], [6, 7, 8], seed=42)
        for _ in range(19):
            current.dispatch()
        checkpoint = current.snapshot()
        self.assertEqual(len(checkpoint), 9340)
        saved = scheduler.Scheduler.resume(checkpoint)
        self.assertEqual(
            [saved.dispatch() for _ in range(500)], [current.dispatch() for _ in range(500)]
        )
        self.assertEqual(saved.snapshot(), current.snapshot())
        broken = bytearray(checkpoint)
        broken[30] ^= 1
        with self.assertRaises(ValueError):
            scheduler.Scheduler.resume(bytes(broken))

    def test_validation(self):
        for high, low in [
            ([], []),
            ([1], [1]),
            ([True], []),
            ([-1], []),
            ([], [2**32]),
            (list(range(scheduler.MAX_JOBS)), [2**32 - 1]),
        ]:
            with self.assertRaises(ValueError):
                scheduler.Scheduler(high, low)
        with self.assertRaises(ValueError):
            scheduler.run({"priority": [1], "tail": [2], "steps": 0})


def event(name, ms, **extra):
    return dict(tool_name=name, duration_ms=ms, input_tokens=20, output_tokens=4, **extra)


class Velocity(unittest.TestCase):
    def test_pre_action_and_calibration(self):
        actions = [{"tool_name": "fast", "gain": 2}, {"tool_name": "slow", "gain": 5}]
        observations = [event("fast", 100), event("slow", 1000)]
        req = {"observations": observations, "actions": actions}
        plan = velocity.run(req)
        self.assertEqual(plan["selected"], "fast")
        self.assertEqual(plan["projections"][0]["gain_per_second"], 20)
        self.assertFalse(plan["authorized"])
        observations.append(event("fast", 300, projected_gain=2, verified_gain=1))
        observations.append(event("fast", 200, ok=False))
        updated = velocity.run(req)
        self.assertEqual(updated["selected"], "slow")
        self.assertAlmostEqual(updated["projections"][1]["gain_per_second"], 10 / 3)
        self.assertEqual(updated["menu"]["fast"]["p95_ms"], 300)
        self.assertEqual(updated["menu"]["fast"]["mean_ms"], 200)
        self.assertEqual(updated["menu"]["fast"]["calibration"], 0.5)

    def test_unknown_and_over_budget_actions(self):
        req = {"observations": [], "actions": [{"tool_name": "a", "gain": 10}]}
        self.assertIsNone(velocity.run(req)["selected"])
        req.update(observations=[event("a", 10)], max_cost_micros=100)
        self.assertIsNone(velocity.run(req)["selected"])
        req.update(rates={"input": 500_000, "output": 2_000_001})
        self.assertEqual(velocity.run(req)["menu"]["a"]["estimated_cost_micros"], 19)
        self.assertEqual(velocity.run(req)["selected"], "a")
        for cap in [{"max_tokens": 23}, {"max_cost_micros": 18}]:
            self.assertIsNone(velocity.run({**req, **cap})["selected"])

    def test_invalid_telemetry_fails_closed(self):
        for row in [
            event("a", 0),
            event("a", float("nan")),
            event("a", False),
            event("a", 1, ok=False, projected_gain=1, verified_gain=2),
            event("a", 1, verified_gain=1),
            event("a", 1, input="sensitive"),
        ]:
            with self.assertRaises(ValueError):
                velocity.run({"observations": [row]})

    def test_concurrent_pulses(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            with ThreadPoolExecutor(6) as pool:
                events = [event("a", i, hook_event_name="PostToolUse") for i in range(1, 21)]
                list(pool.map(lambda e: velocity.pulse(path, e), events))
            self.assertEqual(
                sorted(e["duration_ms"] for e in json.loads(path.read_bytes())["observations"]),
                list(range(1, 21)),
            )

    def test_hook_process_roundtrip_and_redaction(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            cmd = [sys.executable, "-B", "-m", "capability_engines.velocity", "--state", str(path)]

            def execute(op, payload=None):
                raw = subprocess.check_output(
                    [*cmd, op], timeout=10, input=json.dumps(payload).encode()
                )
                return json.loads(raw)

            self.assertEqual(execute("menu")["menu"], {})
            observed = event(
                "read",
                200,
                hook_event_name="PostToolUse",
                tool_input="private argument",
                tool_response="private result",
            )
            self.assertEqual(execute("pulse", observed)["samples"], 1)
            self.assertNotIn("private", path.read_text())
            self.assertEqual(execute("menu")["menu"]["read"]["mean_ms"], 200)
            plan = execute("project", {"actions": [{"tool_name": "read", "gain": 5}]})
            self.assertEqual(plan["selected"], "read")


class Benchmarks(unittest.TestCase):
    def test_real_repeatable_comparisons(self):
        for module, baseline, cases in [(vault, 4, 64), (scheduler, 0, 50), (velocity, 1, 2)]:
            result = module.benchmark()
            self.assertEqual(result, module.benchmark())
            self.assertEqual(
                (result["baseline"], result["candidate"], result["cases"]), (baseline, cases, cases)
            )


if __name__ == "__main__":
    unittest.main()
