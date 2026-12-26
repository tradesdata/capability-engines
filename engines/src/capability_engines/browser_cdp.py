"""Run a local browser over private CDP pipes. No debugging port or saved cookies."""

from __future__ import annotations

import base64
import fcntl
import json
import os
import re
import select
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from .business import require

FAST = "blood-browser"
FULL = "chromium"
PACK = {
    "name": "resilient-fast-browser-cdp",
    "description": (
        "Read the operator-pinned loopback page over CDP. Use blood-browser for "
        "static HTML and Chromium for JS, TLS or a failed readiness check."
    ),
    "errors": ["Chromium OOM", "Target closed", "CDP timeout", "hydration timeout"],
    "inputSchema": {
        "type": "object",
        "required": ["url"],
        "properties": {
            "url": {
                "type": "string",
                "pattern": r"^https?://127\.0\.0\.1:[0-9]+/",
                "maxLength": 2048,
            },
            "requires_js": {"type": "boolean"},
            "contains": {"type": "string", "minLength": 1, "maxLength": 512},
        },
        "additionalProperties": False,
    },
}


def route(args: dict) -> str:
    """Classify an engine requirement without visiting the URL."""
    require(type(args) is dict and type(args.get("url")) is str, "url required")
    require(type(args.get("requires_js", False)) is bool, "invalid requires_js")
    scheme = urlsplit(args["url"]).scheme
    require(scheme in ("https", "http"), "invalid browser scheme")
    return FULL if scheme == "https" or args.get("requires_js") else FAST


def _binary(engine):
    if engine == FAST:
        path = (
            os.environ.get("BLOOD_BROWSER") or Path.home() / ".local/bin/blood-browser"
        )
    else:
        path = (
            os.environ.get("CHROMIUM_BINARY")
            or shutil.which("chromium")
            or shutil.which("google-chrome")
            or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        )
    if not Path(path).is_absolute() or not os.access(path, os.X_OK):
        raise FileNotFoundError(engine + " executable unavailable")
    return str(path)


def _argv(engine, profile):
    argv = [_binary(engine)]
    if engine == FAST:
        argv += ["serve", "--cdp"]
    else:
        argv += [
            "--headless",
            "--user-data-dir=" + profile,
            "--no-first-run",
            "--disable-background-networking",
            "--disable-default-apps",
            "--disable-sync",
            "--disable-component-update",
            "--disable-extensions",
            "--no-default-browser-check",
            "--disable-client-side-phishing-detection",
            "--disable-domain-reliability",
            "--disable-breakpad",
            "--disable-crash-reporter",
            "--metrics-recording-only",
            "--disable-features=OptimizationHints,AutofillServerCommunication,MediaRouter",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--disable-quic",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        ]
    # A dead proxy with no loopback bypass. Only Python fetches the pinned URL.
    return argv + [
        "--remote-debugging-pipe",
        "--proxy-server=http://127.0.0.1:1",
        "--proxy-bypass-list=<-loopback>",
    ]


@contextmanager
def _launch(engine):
    with tempfile.TemporaryDirectory(prefix="cdp-") as home:
        argv = _argv(engine, home + "/profile")
        env = {
            "HOME": home,
            "TMPDIR": home,
            "PATH": "/usr/bin:/bin",
            "LANG": "en_US.UTF-8",
        }
        read, send = os.pipe()
        recv, write = os.pipe()
        try:
            # POSIX spawn avoids unsafe post-fork Python in threaded MCP hosts.
            # Source descriptors above 4 cannot be clobbered by remapping 3/4.
            inputs = [fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 5) for fd in (read, write)]
            try:
                actions = [
                    (os.POSIX_SPAWN_DUP2, fd, target)
                    for fd, target in zip(inputs, (3, 4))
                ]
                actions += [
                    (os.POSIX_SPAWN_OPEN, fd, os.devnull, os.O_RDWR, 0)
                    for fd in (0, 1, 2)
                ]
                pid = os.posix_spawn(
                    argv[0], argv, env, file_actions=actions, setpgroup=0
                )
            finally:
                for fd in inputs:
                    os.close(fd)
        except BaseException:
            os.close(send)
            os.close(recv)
            raise
        finally:
            os.close(read)
            os.close(write)
        try:
            yield pid, send, recv
        finally:
            with suppress(OSError):
                os.write(send, b'{"id":999999,"method":"Browser.close"}\x00')
            os.close(send)
            os.close(recv)
            # Both browsers normally exit on CDP EOF. Bound cleanup of wedged jobs.
            deadline = time.monotonic() + 1.5
            while not os.waitpid(pid, os.WNOHANG)[0]:
                if time.monotonic() >= deadline:
                    os.killpg(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                    break
                time.sleep(0.01)


def _tree_rss(pid):
    # A point-in-time aggregate; shared pages may be counted more than once.
    rows = subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,rss="],
        text=True,
        timeout=2,
    ).splitlines()
    processes = [tuple(map(int, line.split())) for line in rows]
    tree = {pid}
    while more := {child for child, parent, _ in processes if parent in tree} - tree:
        tree.update(more)
    rss = sum(kib for child, _, kib in processes if child in tree)
    require(rss > 0, "browser RSS measurement unavailable")
    return rss


def _read_page(send, recv, url, contains, deadline):
    session = None
    request = 0
    buffer = b""
    os.set_blocking(send, False)

    def call(method, **params):
        nonlocal request, buffer
        request += 1
        msg = {"id": request, "method": method, "params": params}
        if session:
            msg["sessionId"] = session
        data = memoryview(json.dumps(msg).encode() + b"\x00")
        while data:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([], [send], [], left)[1]:
                raise TimeoutError("CDP write timeout")
            data = data[os.write(send, data) :]
        while True:
            while b"\x00" not in buffer:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([recv], [], [], left)[0]:
                    raise TimeoutError("CDP read timeout")
                chunk = os.read(recv, 65536)
                if not chunk or len(buffer) > 2_000_000:
                    raise OSError("CDP pipe closed or oversized frame")
                buffer += chunk
            raw, _, buffer = buffer.partition(b"\x00")
            event = json.loads(raw)
            if event.get("id") == request:
                if "error" in event:
                    raise OSError("CDP rejected " + method)
                return event["result"]

    target = call("Target.createTarget", url="about:blank")
    session = call("Target.attachToTarget", targetId=target["targetId"], flatten=True)[
        "sessionId"
    ]
    call("Page.enable")
    navigation = call("Page.navigate", url=url)
    if navigation.get("errorText"):
        raise OSError("CDP navigation failed")
    # Fixed code, never interpolate agent-provided strings into a script.
    expression = (
        "location.href !== 'about:blank' && document.readyState === 'complete' "
        "&& document.body && document.body.innerText.slice(0,65536)"
    )
    while time.monotonic() < deadline:
        value = call("Runtime.evaluate", expression=expression, returnByValue=True)
        text = value["result"].get("value")
        if isinstance(text, str) and text.strip() and contains in text:
            return text.strip()
        time.sleep(0.015)
    raise TimeoutError("browser readiness condition failed")


def _render(engine, url, contains="", *, measure=False):
    started = time.monotonic()
    with _launch(engine) as (pid, send, recv):
        text = _read_page(
            send, recv, url, contains, started + (3 if engine == FAST else 8)
        )
        row = {
            "engine": engine,
            "text": text,
            "latency_ms": round(1000 * (time.monotonic() - started), 3),
        }
        if measure:
            row["rss_kib"] = _tree_rss(pid)
        return row


def _offline(html, scripts=False):
    policy = b"default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'"
    if scripts:
        policy += b"; script-src 'unsafe-inline'"
    policy = b'<meta http-equiv="Content-Security-Policy" content="' + policy + b'">'
    return (
        "data:text/html;charset=utf-8;base64,"
        + base64.b64encode(policy + html).decode()
    )


def _snapshot(url):
    # Supply only an offline HTML snapshot to the fast browser. No TLS, cookies,
    # redirects, arbitrary JS, or credential-bearing request headers.
    parts = urlsplit(url)
    transport = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    connection = transport("127.0.0.1", parts.port, timeout=3)
    try:
        connection.request(
            "GET", parts.path + ("?" + parts.query if parts.query else "")
        )
        with connection.getresponse() as response:
            require(response.status == 200, "expected 200 on pinned browser URL")
            require(response.headers.get_content_type() == "text/html", "expected HTML")
            html = response.read(262145)
    finally:
        connection.close()
    require(len(html) <= 262144, "page larger than 256 KiB")
    return html


def run(payload: dict) -> dict:
    engine = route(payload)
    require(
        set(payload) <= PACK["inputSchema"]["properties"].keys(),
        "unknown browser argument",
    )
    url, contains = payload["url"], payload.get("contains", "")
    require(
        type(contains) is str
        and len(contains) <= 512
        and ("contains" not in payload or contains),
        "invalid readiness condition",
    )
    require(
        len(url) <= 2048
        and re.fullmatch(r"https?://127\.0\.0\.1:[1-9][0-9]{0,4}/[!-~]*", url)
        and urlsplit(url).port
        and "#" not in url
        and "\\" not in url,
        "loopback URL required",
    )
    require(
        url == os.environ.get("CAPABILITY_BROWSER_URL"), "operator URL pin required"
    )
    reason = "tls" if url.startswith("https:") else "requires_js"
    html = _snapshot(url)
    if engine == FAST:
        if not re.search(
            rb"<(?:script|iframe|frame|object|embed|link|style|svg)\b|\bon\w+\s*=|http-equiv",
            html,
            re.IGNORECASE,
        ):
            try:
                return _render(FAST, _offline(html), contains)
            except (OSError, ValueError):
                reason = "fast_path_unavailable_or_unready"
        else:
            reason = "complex_html"
    return dict(_render(FULL, _offline(html, scripts=True), contains), fallback=reason)


def benchmark() -> dict:
    """Cold launch to verified text, fresh profiles, alternating engine order."""
    expected = " ".join(f"engine-{i:03d}" for i in range(256))
    url = _offline(f"<main>{expected}</main>".encode())
    rows = {FAST: [], FULL: []}
    for pair in ((FAST, FULL), (FULL, FAST), (FAST, FULL)):
        for engine in pair:
            row = _render(engine, url, measure=True)
            require(row.pop("text") == expected, "rendered text drift")
            rows[engine].append(row)
    metrics = {
        engine: {
            key: median(r[key] for r in samples) for key in ("latency_ms", "rss_kib")
        }
        for engine, samples in rows.items()
    }
    saved = {
        key: round(metrics[FULL][key] - metrics[FAST][key], 3) for key in metrics[FAST]
    }
    # A reproducible quality comparison separate from machine-specific timings.
    cases = [
        ({"url": "http://127.0.0.1:8000/"}, FAST),
        ({"url": "http://127.0.0.1:8000/", "requires_js": True}, FULL),
        ({"url": "https://127.0.0.1:8000/"}, FULL),
    ]
    return {
        "baseline": sum(want == FAST for _, want in cases),
        "candidate": sum(route(args) == want for args, want in cases),
        "metric": "correct engine routes vs fast path alone",
        "cases": len(cases),
        "verified_render_count": 6,
        "medians": metrics,
        "saved": saved,
    }
