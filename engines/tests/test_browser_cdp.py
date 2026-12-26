"""Exercise both installed browsers through fresh CDP pipes and a real local site."""

import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from capability_engines import browser_cdp as browser


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        html = {
            "/static": b"<main>cold launch</main>",
            "/app": b"""<main>pending</main>
                <script>setTimeout(()=>document.querySelector('main').textContent='hydrated',40)</script>""",
        }.get(self.path)
        if html is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def log_message(self, *args):
        pass


class CDPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join)
        cls.addClassCleanup(cls.server.shutdown)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    def invoke(self, path, *, missing=False, transport="cli", tls=None, **options):
        url = self.origin + path if tls is None else tls[0] + path
        request = dict(url=url, **options)
        op = browser.PACK["name"]
        if transport == "mcp":
            request = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": op, "arguments": request},
            }
            op = "mcp"
        with tempfile.TemporaryDirectory() as td:
            env = dict(
                os.environ,
                CAPABILITY_BROWSER_URL=url,
                PYTHONPATH=str(Path(browser.__file__).resolve().parents[1]),
            )
            if missing:
                env["BLOOD_BROWSER"] = str(Path(td) / "uninstalled")
            if tls is not None:
                env["SSL_CERT_FILE"] = str(tls[1])
            result = subprocess.run(
                [sys.executable, "-B", "-m", "capability_engines.cli", op],
                input=json.dumps(request) + "\n",
                cwd=td,
                env=env,
                text=True,
                capture_output=True,
                timeout=20,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        if transport == "mcp":
            self.assertFalse(report["result"]["isError"])
            return json.loads(report["result"]["content"][0]["text"])
        return report

    def test_static_mcp_and_js_hydration(self):
        fast = self.invoke("/static", transport="mcp", contains="cold launch")
        self.assertEqual(
            (fast["engine"], fast["text"]), ("blood-browser", "cold launch")
        )
        dynamic = self.invoke("/app", contains="hydrated")
        self.assertEqual((dynamic["engine"], dynamic["text"]), ("chromium", "hydrated"))
        self.assertEqual(dynamic["fallback"], "complex_html")

    def test_missing_binary_falls_back_to_live_chromium(self):
        row = self.invoke("/static", missing=True)
        self.assertEqual((row["engine"], row["text"]), ("chromium", "cold launch"))
        self.assertEqual(row["fallback"], "fast_path_unavailable_or_unready")

    def test_tls_certificate_trust_and_routing(self):
        with tempfile.TemporaryDirectory() as td:
            cert, key, config = (
                Path(td) / f for f in ("cert.pem", "key.pem", "tls.cnf")
            )
            config.write_text(
                "[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n"
                "[dn]\nCN=127.0.0.1\n[ext]\nsubjectAltName=IP:127.0.0.1\n"
                "basicConstraints=critical,CA:TRUE\n"
            )
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-config",
                    config,
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-days",
                    "1",
                    "-keyout",
                    key,
                    "-out",
                    cert,
                ],
                check=True,
                capture_output=True,
                timeout=10,
            )
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            with ThreadingHTTPServer(("127.0.0.1", 0), Page) as site:
                site.socket = context.wrap_socket(site.socket, server_side=True)
                thread = threading.Thread(target=site.serve_forever, daemon=True)
                thread.start()
                try:
                    origin = f"https://127.0.0.1:{site.server_port}"
                    with self.assertRaises(ssl.SSLCertVerificationError):
                        browser._snapshot(origin + "/static")
                    row = self.invoke("/static", tls=(origin, cert))
                    self.assertEqual(
                        (row["engine"], row["text"]), ("chromium", "cold launch")
                    )
                    self.assertEqual(row["fallback"], "tls")
                finally:
                    site.shutdown()
                    thread.join()

    def test_route_and_reject_unauthorized_destinations(self):
        self.assertEqual(browser.route({"url": self.origin}), "blood-browser")
        self.assertEqual(
            browser.route({"url": self.origin, "requires_js": True}), "chromium"
        )
        self.assertEqual(browser.route({"url": "https://example.org/"}), "chromium")
        for payload in [
            {"url": "https://example.org/"},
            {"url": self.origin + "/unpinned"},
            {"url": self.origin + "/app", "requires_js": 1},
            {"url": self.origin + "/app", "script": "location"},
            {"url": self.origin + "@example.org/"},
            {"url": self.origin + "/app", "contains": ""},
        ]:
            with self.assertRaises(ValueError):
                browser.run(payload)

    def test_benchmark_counts_only_identical_pages(self):
        report = browser.benchmark()
        self.assertEqual(report["verified_render_count"], 6)
        self.assertEqual((report["baseline"], report["candidate"]), (1, 3))
        timing = report["medians"]
        for k in ["rss_kib", "latency_ms"]:
            self.assertGreater(timing["blood-browser"][k], 0)
            self.assertGreater(timing["chromium"][k], 0)
            self.assertAlmostEqual(
                report["saved"][k],
                timing["chromium"][k] - timing["blood-browser"][k],
                places=3,
            )
