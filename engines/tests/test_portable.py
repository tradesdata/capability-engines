"""Exercise the installed package on public standard-library sources and local records."""

import ast
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest

from capability_engines import business, memory, optimize, research, trials
from capability_engines.cli import Project
from capability_engines.ensemble import Endpoint, isolated, parse_object

AS_OF = "2026-10-20T12:00:00Z"
EARLIER = "2026-10-19T12:00:00Z"
LATER = "2026-10-21T12:00:00Z"


def proof(x):
    return sha256(x.encode()).hexdigest()


def record(key, kind, amount=0, **kwargs):
    return dict(
        id=key,
        kind=kind,
        at=EARLIER,
        amount_cents=amount,
        live=True,
        external=True,
        receipt_sha256=proof(key),
        party="library",
        currency="USD",
        **kwargs,
    )


def claim(key, kind, text, **kwargs):
    return dict(
        id=key,
        kind=kind,
        text=text,
        verified=True,
        text_sha256=proof(text),
        proof_sha256=proof(key),
        covers=[key],
        scope="edition",
        audience="library",
        verified_at=EARLIER,
        expires=LATER,
        **kwargs,
    )


def request():
    brief = dict(
        party="library",
        scope="edition",
        objective="Check the text index before importing records.",
        needs=["proof", "next"],
    )
    facts = [
        claim("proof", "method", "The index preserves character offsets."),
        claim("next", "question", "Which edition do you want to test?"),
    ]
    return brief, facts


def public_project(root):
    """Read genuine code installed with this independent Python interpreter."""
    src = Path(sysconfig.get_path("stdlib"))
    paths = []
    for name in (
        "calendar",
        "statistics",
        "fractions",
        "textwrap",
        "heapq",
        "difflib",
        "bisect",
        "argparse",
    ):
        path = root / (name + ".py")
        shutil.copyfile(src / path.name, path)
        paths.append(path)
    return paths


class Portable(unittest.TestCase):
    def test_repair_cannot_retry_a_verdict_or_share_training_documents(self):
        from capability_engines.ensemble import constrained_prompt, unsupported_numbers

        for state in [
            "hypothesis",
            "rejected",
            "no_transfer",
            "unsafe_text",
            "no_verified_text",
        ]:
            with self.assertRaises(ValueError):
                constrained_prompt(state)
        text = "Measure elapsed time against the same workload."
        issue = {
            "mechanism": "Parallel batches allow new work.",
            "action": "Try a 10% smaller batch.",
            "falsifier": "The elapsed time increases.",
        }
        self.assertTrue(unsupported_numbers(issue, text))
        self.assertFalse(unsupported_numbers(issue, text + " The change is 10%."))

        # The source of each observation is real stdlib text, partitioned by complete document.
        observations = []
        for module in sorted(Path(sysconfig.get_path("stdlib")).glob("*.py")):
            doc = module.read_bytes()
            if doc:
                fingerprint = sha256(doc).hexdigest()
                observations.append(
                    dict(
                        id="stdlib:" + module.stem,
                        failure="unsupported_number",
                        source_sha256=fingerprint,
                        witness=sha256(doc[:512]).hexdigest(),
                    )
                )
            if len(observations) >= 40:
                break
        training = [r for r in observations if optimize.partition(r["source_sha256"])]
        held = [r for r in observations if not optimize.partition(r["source_sha256"])]
        policy = optimize.compile_rule(observations)
        self.assertGreaterEqual(len(training), 2)
        self.assertGreaterEqual(len(held), 2)
        self.assertEqual(policy, optimize.compile_rule(training))
        self.assertIsNone(
            optimize.compile_rule(observations, exclude={"unsupported_number"})
        )
        self.assertEqual(policy["when"], {"failure": "unsupported_number"})
        self.assertFalse(any(s["id"] in policy["evidence"] for s in held))
        self.assertEqual(len(optimize.prepare(policy, held[:2])["split"]["request"]), 2)
        for bad in [
            training[:1],
            [held[0], held[0]],
            [dict(held[1], failure="rejected")],
            [dict(held[0], id=training[0]["id"])],
        ]:
            with self.assertRaises(ValueError):
                optimize.prepare(policy, bad)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = Project(self.root)

    def baseline(self):
        file = Path(__file__).with_name("baseline.py")
        if not file.is_file():
            file = file.parent.parent / "examples" / "baseline.py"
        self.assertTrue(file.is_file())
        return file

    def study(self, op, cases, selector):
        from capability_engines import shadow

        rev = self.project.run("discover", {})["revision"]
        quote = trials.reserve(
            op,
            proof("seller"),
            proof("buyer"),
            rev,
            80,
            100,
            150,
            commission_bps=2000,
            family_size=5,
        )
        control = self.baseline()
        source = dict(quote=quote, cases=cases, selector=selector)
        prepared = self.project.run("prepare", source, baseline=control)
        self.assertEqual(prepared["revision"], rev)
        with self.assertRaises(ValueError):
            self.project.run("prepare", source, baseline=control)
        bind = {"commitment": prepared["commitment"]}
        changed = self.root / "revised.py"
        changed.write_bytes(control.read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            self.project.run("shadow", bind, baseline=changed)
        received = self.project.run("shadow", bind, baseline=control)
        self.assertEqual(received, self.project.run("shadow", bind, baseline=control))
        replay = self.project.run("confirm", bind, baseline=control)
        self.assertEqual(replay, received)
        decision = shadow.settlement(received)
        self.assertEqual(decision["paid_micros"], 0)
        self.assertFalse(decision["authorized"])
        self.assertEqual(
            decision["seller_micros"] + decision["fee_micros"],
            decision["amount_micros"],
        )
        self.assertNotIn("expected", json.dumps(received))
        self.assertNotIn("requests", json.dumps(received))
        tampered = dict(received)
        tampered["result"] = dict(tampered["result"], wins=len(cases) + 1)
        with self.assertRaises(ValueError):
            shadow.settlement(tampered)
        return received["result"], decision

    def test_paired_installed_products(self):
        # Challenge actual installed methods. A tie has no entitlement.
        paths = public_project(self.root)
        lookups = [
            "HTMLCalendar",
            "NormalDist",
            "Fraction",
            "TextWrapper",
            "nlargest",
            "SequenceMatcher",
            "bisect_left",
            "ArgumentParser",
        ]
        search, symbols, routing, copy, cash = [], [], [], [], []
        for i, (p, lookup) in enumerate(zip(paths, lookups, strict=True)):
            text = p.read_text()
            doc = ast.get_docstring(ast.parse(text)) or text[:700]
            article = dict(id=p.stem, text=doc)
            query = " ".join(list(research.terms(doc))[:10])
            search.append(
                dict(
                    input=dict(
                        args=dict(
                            documents=[
                                article,
                                dict(
                                    id="other",
                                    text="A short unrelated shipping receipt.",
                                ),
                            ],
                            goals={"article": query},
                        )
                    ),
                    expected=p.stem,
                )
            )
            files = {
                p.name: text,
                "caller.py": ("from " + p.stem + " import " + lookup + "\n")
                + ("print(" + lookup + ")\n") * (text.count(lookup) + 1),
            }
            symbols.append(
                dict(input=dict(args={"query": lookup}, files=files), expected=p.name)
            )
            rule = memory.rule(
                "type-" + str(i),
                {"approved": True},
                "accept",
                why="A recorded decision is needed.",
                original_premise="This project requires approval.",
                invalidated_when="The owner withdraws the permission.",
                evidence=[p.stem],
            )
            routing.append(
                dict(
                    input=dict(
                        args={"context": {"name": p.stem, "approved": 1}}, rules=[rule]
                    ),
                    expected="hold",
                )
            )
            brief, facts = request()
            brief["party"] = p.stem
            facts[1]["audience"] = p.stem
            # Alternate a missing right, obsolete evidence, a rail and a scope mismatch.
            change = [
                dict(kind="inventory"),
                dict(expires=EARLIER),
                dict(kind="payment"),
                dict(scope="other"),
            ][i % 4]
            facts[0] = dict(facts[0], audience=p.stem, **change)
            copy.append(
                dict(
                    input=dict(args=dict(brief=brief, facts=facts, as_of=AS_OF)),
                    expected=False,
                )
            )
            events = [
                record("received-" + p.stem, "collected", 100 + i, cleared=True),
                dict(
                    record("test-" + p.stem, "collected", 1000 + i, cleared=True),
                    live=False,
                ),
            ]
            cash.append(
                dict(
                    input=dict(args=dict(events=events, as_of=AS_OF)), expected=100 + i
                )
            )
        for op, cases, selector in [
            ("research", search, ["groups", 0, "witnesses", 0, "id"]),
            ("harness", symbols, ["matches", 0, "path"]),
            ("memory", routing, ["action"]),
            ("craft", copy, ["ready_for_review"]),
            ("business", cash, ["outcomes", "net_collected_cents"]),
        ]:
            with self.subTest(op=op):
                result, decision = self.study(op, cases, selector)
                self.assertEqual(
                    (result["cases"], result["losses"], result["neither"]), (8, 0, 0)
                )
                if op == "research":
                    self.assertEqual(
                        (result["both"], result["status"], decision["amount_micros"]),
                        (8, "evicted", 0),
                    )
                else:
                    self.assertEqual(
                        (result["wins"], result["status"], decision["seller_micros"]),
                        (8, "verified_lift", 80),
                    )

    def test_fee_floor_multiplicity_and_private_controls(self):
        from capability_engines import shadow

        with self.assertRaises(ValueError):
            trials.reserve(
                "memory", "shop", "buyer", "r1", 81, 100, 100, commission_bps=2000
            )
        q = trials.reserve(
            "memory",
            "shop",
            "buyer",
            "r1",
            80,
            100,
            100,
            commission_bps=2000,
            family_size=5,
        )
        self.assertEqual(
            trials.outcome(q["terms"], 5, 0, 0, 0)[2], "insufficient_evidence"
        )
        self.assertEqual(trials.outcome(q["terms"], 8, 0, 0, 0)[2], "verified_lift")
        for path in (
            "../orphan.py",
            "project/../../escape.py",
            ".git/config",
            "/outside.py",
        ):
            with self.assertRaises(ValueError):
                shadow.validate_input(
                    "harness", dict(files={path: "pass"}, args={"query": "test"})
                )
        for operation in ("prepare", "shadow", "confirm", "settlement"):
            from capability_engines.cli import rpc

            result = rpc(
                self.project,
                dict(
                    id=1, method="tools/call", params=dict(name=operation, arguments={})
                ),
            )
            self.assertIn("error", result)

    def test_discovery_and_stdio(self):
        lines = [
            dict(jsonrpc="2.0", id=1, method="initialize", params={}),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"),
            dict(
                jsonrpc="2.0", id=3, method="tools/call", params=dict(name="discover")
            ),
            dict(
                jsonrpc="2.0",
                id=4,
                method="tools/call",
                params=dict(name="memory", arguments={"initialize": []}),
            ),
        ]
        p = subprocess.run(
            [sys.executable, "-IB", "-m", "capability_engines.cli", "mcp"],
            input="\n".join(map(json.dumps, lines)) + "\n",
            text=True,
            capture_output=True,
            check=True,
            cwd=self.root,
        )
        replies = [json.loads(s) for s in p.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4])
        self.assertLessEqual(
            set(trials.OPERATIONS), {t["name"] for t in replies[1]["result"]["tools"]}
        )
        self.assertFalse(json.loads(replies[2]["result"]["content"][0]["text"])["send"])
        self.assertIn("error", replies[3])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_real_definitions_and_change(self):
        paths = public_project(self.root)
        root = self.project
        for name, expected in [
            ("SequenceMatcher", "difflib.py"),
            ("TextWrapper", "textwrap.py"),
            ("ArgumentParser", "argparse.py"),
            ("NormalDist", "statistics.py"),
        ]:
            a = root.run("harness", dict(query=name))
            self.assertEqual(a["matches"][0]["path"], expected)
            self.assertIn(name, a["matches"][0]["symbols"])
        paths[0].rename(self.root / "day_index.py")
        r = root.run("harness", dict(query="HTMLCalendar", refresh=True))
        self.assertEqual(r["matches"][0]["path"], "day_index.py")
        self.assertFalse(any(row["path"] == "calendar.py" for row in r["matches"]))

    def test_evidence_and_groups(self):
        items = [
            dict(
                id=p.stem,
                text=ast.get_docstring(ast.parse(p.read_text())) or p.read_text()[:640],
            )
            for p in public_project(self.root)
        ]
        goals = {
            "difference": "Compare sequences and text differences",
            "time": "Determine calendar dates and times",
            "data": "Statistical data distribution",
        }
        report = self.project.run(
            "research", dict(documents=items, goals=goals, width=4)
        )
        self.assertEqual(
            report, self.project.run("research", dict(goals=goals, width=4))
        )
        self.assertEqual(
            sorted(k for g in report["groups"] for k in g["members"]),
            sorted(i["id"] for i in items),
        )
        for g in report["groups"]:
            for span in g["witnesses"]:
                text = next(i["text"] for i in items if i["id"] == span["id"])
                self.assertTrue(research.Document(span["id"], text).verify(span))
        with self.assertRaises(ValueError):
            self.project.run(
                "research",
                dict(documents=[dict(id=items[0]["id"], text="revision")], goals=goals),
            )
        d = research.Document("unicode", "çört " * 500 + "hypothesis verification. Ω")
        span = research.select_passage(d, "verification", 110)
        self.assertIn("verification", span["text"])
        self.assertFalse(d.verify(dict(span, text="replacement")))
        self.assertFalse(report["adopted"])

    def test_no_self_review(self):
        first = Endpoint(8080, "model-a", "family")
        for other in [
            first,
            Endpoint(8080, "model-b", "other"),
            Endpoint(8081, "model-a", "other"),
            Endpoint(8082, "model-b", "family"),
        ]:
            with self.assertRaises(ValueError):
                isolated(first, other)
        with self.assertRaises(ValueError):
            parse_object('{"ok":true} not part of the decision')

    def test_receipts_and_typed_scoring(self):
        q = trials.reserve("harness", "supplier", "library", "rev-2", 300, 400, 600)
        cases = [
            dict(input=dict(module=p.name), expected=proof(p.read_text()))
            for p in public_project(self.root)
        ]
        a = trials.freeze(q, cases)
        b = {
            k: proof((self.root / v["module"]).read_text())
            for k, v in a["request"].items()
        }
        prev = {
            k: proof((self.root / v["module"]).read_text().strip())
            for k, v in a["request"].items()
        }
        ballot, _ = trials.present(a, prev, b)
        self.assertNotIn("supplier", json.dumps(ballot))
        self.assertNotIn("expected", json.dumps(a["request"]))
        receipt = trials.evaluate(a, prev, b)
        self.assertEqual(receipt["status"], "verified_lift")
        self.assertEqual(receipt["paid_micros"], 0)
        self.assertEqual(receipt["settlement_offer_micros"], 400)
        self.assertTrue(trials.replay(a, prev, b, receipt))
        self.assertFalse(trials.replay(a, prev, b, dict(receipt, authorized=True)))
        for old, new in [(b, b), (b, prev)]:
            loss = trials.evaluate(a, old, new)
            self.assertEqual(loss["status"], "evicted")
            self.assertEqual(loss["settlement_offer_micros"], 0)
        with self.assertRaises(ValueError):
            trials.evaluate(a, {}, b)
        with self.assertRaises(ValueError):
            trials.reserve("craft", "supplier", "library", "rev-2", 301, 300, 600)
        with self.assertRaises(ValueError):
            trials.reserve("craft", "supplier", "library", "rev-2", 1, 701, 600)
        with self.assertRaises(ValueError):
            trials.freeze(q, cases, training_inputs=[cases[0]["input"]])
        with self.assertRaises(ValueError):
            trials.freeze(q, cases + [cases[0]])
        self.assertFalse(
            trials.mark({"x": {"target": True, "answers": {"a": 1, "b": True}}})["x"][
                "a"
            ]
        )
        a["private"]["expected"].clear()
        with self.assertRaises(ValueError):
            trials.evaluate(a, prev, b)

    def test_underpowered_gain(self):
        q = trials.reserve("memory", "supplier", "library", "r1", 1, 1, 1)
        a = trials.freeze(q, [dict(input="science", expected="index")])
        key = next(iter(a["request"]))
        result = trials.evaluate(a, {key: "hold"}, {key: "index"})
        self.assertEqual(
            (result["status"], result["settlement_offer_micros"]),
            ("insufficient_evidence", 0),
        )

    def test_measured_replacement_and_rollback(self):
        records = public_project(self.root)
        old = memory.rule(
            "legacy",
            {"format": "py"},
            "skip",
            why="Plain text indexing was the only supported route.",
            original_premise="The parser cannot ingest this source type.",
            invalidated_when="The installed grammar parses independent modules.",
            evidence=["legacy-route"],
        )
        self.project.run("memory", {"initialize": [old]})
        examples = []
        for p in records:
            expected = (
                "index" if isinstance(ast.parse(p.read_text()), ast.Module) else "skip"
            )
            examples.append(
                dict(input={"format": "py", "file": p.name}, expected=expected)
            )
        train = [dict(id=e["input"]["file"], **e) for e in examples[:2]]
        res = self.project.run("memory", dict(observations=train, holdout=examples[2:]))
        self.assertTrue(res["prior_removed"])
        self.assertEqual(res["receipt"]["status"], "verified_lift")
        self.assertEqual(
            self.project.run("memory", dict(context=examples[-1]["input"]))["action"],
            "index",
        )
        with self.assertRaises(ValueError):
            self.project.run("memory", dict(observations=train, holdout=examples[2:]))
        file = self.project.state / "policy.json"
        current = json.loads(file.read_bytes())
        self.assertNotIn(old, current["active"])
        self.project.run(
            "memory",
            {
                "revert": trials.digest(current["active"]),
                "why": "Checking rollback after a parser upgrade.",
            },
        )
        self.assertEqual(
            self.project.run("memory", dict(context=examples[-1]["input"]))["action"],
            "skip",
        )

    def test_actual_source_brief_replays_unicode_and_refuses_host_and_content_substitution(
        self,
    ):
        text = Path(sysconfig.get_path("stdlib"), "textwrap.py").read_text(
            encoding="utf8"
        )
        prefix = "Résumé · 試験\n"
        website = "https://www.python.org/"
        source = dict(
            id="stdlib",
            url=website + "textwrap.py",
            text=prefix + text,
            sha256=proof(prefix + text),
        )
        docs = [
            source,
            dict(source, id="typo", url="https://www.python.org.example.com/x"),
            dict(source, id="user", url="https://@python.org/x"),
            dict(source, id="corrupt", text=text),
        ]
        ask = dict(
            website="https://python.org/",
            documents=docs,
            objectives={"wrap": "lines paragraph text whitespace"},
        )
        result = Project(self.root).run("brief", ask)
        self.assertEqual(
            {
                "typo": "domain_mismatch",
                "user": "domain_mismatch",
                "corrupt": "source_changed",
            },
            result["rejected"],
        )
        self.assertFalse(result["authorized"] or result["buyer_requested"])
        self.assertGreater(len(result["passages"]), 0)
        primary = research.Document("stdlib", prefix + text, source["url"])
        for row in result["passages"]:
            self.assertTrue(primary.verify(row["witness"]))
            self.assertFalse(
                research.Document("stdlib", text, source["url"]).verify(row["witness"])
            )
        self.assertEqual(list(self.root.iterdir()), [])

    def test_claims_and_expiry(self):
        brief, facts = request()
        valid = business.verify_offer(brief, facts, as_of=AS_OF)
        self.assertTrue(valid["ready_for_review"])
        self.assertFalse(valid["authorized"])
        for sentence in [
            "All rights cleared.",
            "Credit cards accepted.",
            "We have 200 examples.",
            "The index preserves 5 character offsets.",
        ]:
            invalid = business.verify_offer(
                brief, facts, draft=valid["text"] + "\n" + sentence, as_of=AS_OF
            )
            self.assertIn("unsupported_copy", invalid["blockers"])
        for change in [
            dict(expires=EARLIER),
            dict(kind="inventory"),
            dict(kind="payment"),
            dict(audience="clinic"),
            dict(verified=False),
            dict(text="An altered statement."),
            dict(proof_sha256=""),
        ]:
            reject = business.verify_offer(
                brief, [dict(facts[0], **change), facts[1]], as_of=AS_OF
            )
            self.assertFalse(reject["ready_for_review"])

    def test_readiness_and_money(self):
        tests = [
            dict(
                id="ingest",
                passed=True,
                at=EARLIER,
                expires=LATER,
                receipt_sha256=proof("ingest"),
            )
        ]
        events = [
            record("a", "draft", 50000),
            record("b", "signed_minimum", 15000, noncancellable=True),
            record("c", "collected", 2700, cleared=True),
            record("d", "collected", 15000, cleared=False),
            record("e", "refunded", 600, reverses="c", cleared=True),
        ]
        result = business.roadmap(events, tests, as_of=AS_OF)
        self.assertTrue(result["readiness"]["complete"])
        self.assertEqual(result["outcomes"]["net_collected_cents"], 2100)
        self.assertEqual(result["outcomes"]["noncancellable_minimum_cents"], 15000)
        self.assertEqual(result["outcomes"]["earned_cents"], 0)
        self.assertFalse(result["authorized"])
        self.assertFalse(business.roadmap([], [], as_of=AS_OF)["readiness"]["complete"])
        with self.assertRaises(ValueError):
            business.roadmap(events + [dict(events[-1], id="f")])
        with self.assertRaises(ValueError):
            business.roadmap(
                [events[2], dict(events[-1], amount_cents=3500)], as_of=AS_OF
            )

    def test_deal_level_cash_timing(self):
        incoming = dict(
            id="a",
            at=EARLIER,
            deal="one",
            direction="in",
            amount_cents=200,
            cleared=True,
            receipt_sha256=proof("a"),
        )
        outgoing = dict(id="b", at=AS_OF, deal="one", direction="out", amount_cents=200)
        self.assertTrue(business.cash_schedule([outgoing, incoming])["covered"])
        for edit in [
            dict(at=AS_OF),
            dict(at=LATER),
            dict(deal="two"),
            dict(cleared=False),
            dict(amount_cents=199),
        ]:
            self.assertFalse(
                business.cash_schedule([outgoing, dict(incoming, **edit)])["covered"]
            )


if __name__ == "__main__":
    unittest.main()
