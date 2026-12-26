"""Run the optional scale and syntax checks in the buyer's installed environment."""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq
from capability_engines import harness, research
from capability_engines.cli import Project, rpc
from capability_engines.research import Document, hash_text


class InstalledCorpus(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.file = self.root / "manual.parquet"
        self.cache = self.root / "archive.idx"
        # Real documentation from this interpreter. No repository, HTTP service or provider.
        import collections
        import csv
        import functools
        import itertools
        import pathlib
        import sqlite3
        import statistics
        import tempfile

        self.docs = []
        for module in (
            csv,
            collections,
            functools,
            itertools,
            pathlib,
            statistics,
            tempfile,
            sqlite3,
        ):
            for name, value in inspect.getmembers(module):
                text = inspect.getdoc(value)
                if (
                    not name.startswith("_")
                    and callable(value)
                    and text
                    and len(text) > 45
                ):
                    key = module.__name__ + "." + name
                    self.docs.append(Document(key, text, "python:" + key))
        self.assertGreater(len(self.docs), 32)
        pq.write_table(
            pa.table(
                {
                    "id": [d.key for d in self.docs],
                    "text": [d.text for d in self.docs],
                    "locator": [d.locator for d in self.docs],
                }
            ),
            self.file,
            row_group_size=5,
        )
        self.revision = hash_text("".join(d.key + d.text for d in self.docs))
        self.queries = [
            "arithmetic mean values",
            "atomic temporary file",
            "csv dialect and columns",
            "thread worker",
            "unknownxyz",
            "",
        ]

    def test_full_scan_and_index_agree_even_for_ties_and_empty_queries(self):
        ref = research.batch_search(self.queries, self.docs, limit=6, batch_size=5)
        self.assertTrue(ref[0] and ref[1] and ref[2])
        self.assertFalse(ref[-1] or ref[-2])
        r = research.parquet_search(self.file, self.cache, self.queries, limit=6)
        self.assertEqual(r, ref)
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o600)
        single = research.batch_search(
            self.queries, iter(self.docs), limit=6, batch_size=10000
        )
        self.assertEqual(single, r)
        ties = [
            Document(str(i), "Repeatable measurements in a temporary file.")
            for i in range(17)
        ]
        research.build_index(self.cache, ties, revision=self.revision)
        for width in (1, 4, 17, 32):
            actual = research.indexed_search(
                self.cache, ["temporary"], revision=self.revision, batch_size=width
            )
            self.assertEqual(
                [d.key for d, score in actual[0]], ["16", "15", "14", "13"]
            )

    def test_changed_inputs_and_corruption_are_not_evidence(self):
        research.build_index(self.cache, self.docs, revision=self.revision)
        old = self.cache.read_bytes()
        with self.assertRaises(ValueError):
            research.indexed_search(
                self.cache, self.queries, revision=hash_text("replacement")
            )
        with self.assertRaises(ValueError):
            research.build_index(
                self.cache, self.docs + [self.docs[0]], revision=self.revision
            )
        self.assertEqual(self.cache.read_bytes(), old)
        self.cache.write_bytes(old[:-1] + bytes([old[-1] ^ 1]))
        with self.assertRaises(ValueError):
            research.indexed_search(self.cache, self.queries, revision=self.revision)
        before = research.parquet_search(self.file, self.cache, self.queries)
        self.assertTrue(before[0])
        pq.write_table(
            pa.table(
                {
                    "id": ["revision-2"],
                    "text": ["Revision two discusses entropy and variance."],
                }
            ),
            self.file,
        )
        self.assertFalse(
            any(research.parquet_search(self.file, self.cache, self.queries))
        )
        self.assertEqual(
            research.parquet_search(self.file, self.cache, ["entropy"])[0][0][0].key,
            "revision-2",
        )
        unsafe = self.root / "alias"
        unsafe.symlink_to(self.file)
        with self.assertRaises(ValueError):
            research.parquet_search(unsafe, self.cache, self.queries)
        with self.assertRaises(ValueError):
            research.parquet_search(self.file, self.file, self.queries)

    def test_project_and_stdio_use_only_the_selected_source(self):
        questions = {"statistics": self.queries[0], "storage": self.queries[1]}
        cfg = {"goals": questions, "width": 5}
        client = Project(self.root, parquet=self.file)
        expected = client.run("research", cfg)
        self.assertGreater(expected["source_count"], 2)
        self.assertFalse(expected["adopted"])
        found = {d.key: d for d in self.docs}
        for group in expected["groups"]:
            self.assertTrue(all(found[w["id"]].verify(w) for w in group["witnesses"]))
        with self.assertRaises(ValueError):
            client.run("research", dict(cfg, documents=[]))

        def request(payload):
            return {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "research", "arguments": payload},
            }

        self.assertIn("error", rpc(client, request(dict(cfg, parquet=str(self.file)))))
        output = subprocess.run(
            [
                sys.executable,
                "-IB",
                "-m",
                "capability_engines.cli",
                "mcp",
                "--parquet",
                self.file.name,
            ],
            input=json.dumps(request(cfg)) + "\n",
            text=True,
            capture_output=True,
            check=True,
            cwd=self.root,
            timeout=30,
        )
        self.assertEqual(
            json.loads(json.loads(output.stdout)["result"]["content"][0]["text"]),
            expected,
        )
        self.assertNotIn(str(self.root), output.stdout)
        self.assertFalse((self.root / ".capability-engines" / "sources").exists())

    def test_multilingual_symbols_and_import_links(self):
        for file, source in {
            "scale.ts": "export function distance(a:number,b:number){return Math.abs(a-b)}",
            "table.js": "export function sample(row){return distance(row.low,row.high)}",
            "counter.rs": "pub fn running_total(x: u64) -> u64 {x.saturating_add(1)}",
            "totals.py": "def running_sum(values):\n    return sum(values)\n",
        }.items():
            p = self.root / file
            p.write_text(source)
            defs, refs, mode = harness.symbols(p)
            self.assertTrue(defs)
            self.assertEqual(mode, "ast" if file.endswith(".py") else "tree_sitter")
            if file == "table.js":
                self.assertIn("distance", refs)
        found = Project(self.root).run(
            "harness", dict(query="running_total", refresh=True)
        )
        self.assertIn("counter.rs", [m["path"] for m in found["matches"]])


if __name__ == "__main__":
    unittest.main()
