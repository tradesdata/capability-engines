"""Run portable capability engines from a terminal or a local MCP client."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import harness, memory, trials
from .business import public_brief, require, roadmap, token, verify_offer
from .ensemble import Endpoint, isolated, propose, review
from .research import Document, Topics, hash_text, select_passage

VERSION = "0.7.0"
DESCRIPTIONS = {
    "discover": "List the installed operations and protocol version",
    **trials.OPERATIONS,
    "credits": "Return one human link for prepaid, non-expiring credits. No spend or sending.",
    "benchmark": "Run a local frontier benchmark by engine name",
    "desk": "Serve a single private trial on a one-use loopback page",
    "onboard": "Paste a raw problem or log to select and replay a local blinded comparison",
    "capture": "Buffer raw text immediately for the agent's next safe checkpoint",
    "watch": "Run a launch-pinned interruptible job with independent progress checks",
    "identity": "Show the local replay signer to pin independently",
    "verify": "Check a signed lift receipt against a trusted Ed25519 key fingerprint",
    "intent": "Prepare an unsigned operator order request from a verified buyer holdout",
    "adopt": "Explicitly enable a verified local winner without purchasing",
    "use": "Run an explicitly adopted engine with its verified release pin",
    "rails": "Inspect public issuer configuration without making a payment",
    "brief": "Rank counterparty passages and verify same-host source hashes without inferring demand",
    "prepare": "Commit a private buyer test against a pinned control before either arm runs",
    "shadow": "Run the installed product and buyer control in separate local processes",
    "confirm": "Independently rerun both arms and reproduce a completed trial",
    "settlement": "Recompute the net offer and fee from a trial, without payment authority",
    "reserve": "Check the buyer cap against the seller's net minimum",
    "freeze": "Buyer only. Freeze an evaluation and return a separate builder request",
    "evaluate": "Buyer only. Grade blinded responses and compute a local settlement offer",
    "replay": "Reproduce a paired decision and compare all fields",
}
# An agent cannot open a file by supplying a path in a tool message. Both
# the workspace and local model endpoints must be selected at server launch.
MCP_TOOLS = {
    "credits": ({}, []),
    **{
        k: (
            m.PACK["inputSchema"]["properties"],
            m.PACK["inputSchema"].get("required", []),
        )
        for k, m in trials.PACKS.items()
    },
    "discover": ({}, []),
    "onboard": ({"text": "string"}, ["text"]),
    "flow": (
        {
            "action": "string",
            "text": "string",
            "phase": "string",
            "batch": "string",
            "notes": "array",
        },
        [],
    ),
    "research": (
        {
            "documents": "array",
            "goals": "object",
            "width": "integer",
            "limit": "integer",
            "verify": "boolean",
        },
        ["goals"],
    ),
    "harness": (
        {"query": "string", "refresh": "boolean", "limit": "integer"},
        ["query"],
    ),
    "brief": (
        {
            "website": "string",
            "documents": "array",
            "objectives": "object",
            "limit": "integer",
        },
        ["website", "documents", "objectives"],
    ),
    "craft": (
        {
            "brief": "object",
            "facts": "array",
            "draft": "string",
            "schedule": "array",
            "as_of": "string",
        },
        ["brief", "facts"],
    ),
    "memory": ({"context": "object"}, ["context"]),
    "business": (
        {
            "events": "array",
            "checks": "array",
            "schedule": "array",
            "currency": "string",
            "as_of": "string",
        },
        ["events"],
    ),
    "reserve": (
        {
            "operation": "string",
            "seller": "string",
            "buyer": "string",
            "revision": "string",
            "floor_micros": "integer",
            "bid_micros": "integer",
            "cap_micros": "integer",
            "minimum_gain_bps": "integer",
            "reservation_bps": "integer",
            "commission_bps": "integer",
            "family_size": "integer",
        },
        [
            "operation",
            "seller",
            "buyer",
            "revision",
            "floor_micros",
            "bid_micros",
            "cap_micros",
        ],
    ),
}


def count(n, limit):
    require(type(n) is int and 1 <= n <= limit, "out of range")
    return n


def documents(state, items):
    folder = state / "sources"
    if items is None:
        paths = sorted(folder.glob("*.json"))
        items = [
            json.loads(p.read_bytes())
            for p in paths
            if p.is_file() and not p.is_symlink()
        ]
    require(isinstance(items, list) and items, "source documents required")
    seen = set()
    for item in items:
        key = token(item["id"])
        require(key not in seen, "duplicate source identifier")
        seen.add(key)
        body = item["text"]
        locator = item.get("locator", "")
        require(
            isinstance(body, str) and body.strip() and isinstance(locator, str),
            "invalid document",
        )
        path = folder / (hash_text(key) + ".json")
        require(not path.is_symlink(), "unsafe source")
        content = trials.encode(dict(id=key, text=body, locator=locator))
        if path.is_file():
            require(path.read_bytes() == content, "changed source, use a versioned id")
        else:
            harness.atomic(path, content)
        yield Document(key, body, locator)


def research(state, request, builders=(), judge=None, parquet=None):
    """Select once, retain originals and keep independent review separate."""
    goals = request["goals"]
    require(
        isinstance(goals, dict)
        and goals
        and all(
            token(k) and isinstance(v, str) and v.strip() for k, v in goals.items()
        ),
        "specify goals and their objective text",
    )
    width = count(request.get("width", 6), 32)
    limit = count(request.get("limit", 100), 10000)
    if parquet is not None:
        from .research import parquet_search

        require(
            "documents" not in request,
            "use either supplied text or the selected corpus",
        )
        hits = parquet_search(
            parquet, state / "publications.index", list(goals.values()), limit=width
        )
        selected = {token(d.key): d for group in hits for d, _ in group}
        index = Topics(selected.values())
    else:
        index = Topics(documents(state, request.get("documents")))
    groups = []
    for g in index.groups(goals, width):
        if len(groups) >= limit:
            break
        objective = goals.get(g["goal"], "")
        query = objective + " " + " ".join(g["terms"])
        witnesses = [select_passage(index.docs[k], query, 560) for k in g["members"]]
        require(
            all(index.docs[w["id"]].verify(w) for w in witnesses), "missing raw support"
        )
        group = {
            **g,
            "witnesses": witnesses,
            "stage": "routed" if objective else "unassigned",
        }
        groups.append(group)
    if request.get("verify") is True:
        require(builders and judge, "explicit builder and judge endpoints required")
        for b in builders:
            isolated(b, judge)

        def build(item):
            i, g = item
            b = builders[i % len(builders)]
            return g, b, propose(b, goals[g["goal"]], g["witnesses"])

        items = [(i, g) for i, g in enumerate(groups) if g["stage"] == "routed"]
        with ThreadPoolExecutor(max_workers=len(builders)) as pool:
            for group, b, candidate in pool.map(build, items):
                challenge = None
                if candidate["status"] == "proposed":
                    witness = group["witnesses"][candidate["idea"]["source"]]
                    challenge = next(
                        (
                            w
                            for w in group["witnesses"]
                            if w["sha256"] != witness["sha256"]
                            and w["source_sha256"] != witness["source_sha256"]
                            and (not w["locator"] or w["locator"] != witness["locator"])
                        ),
                        None,
                    )
                result = review(
                    b,
                    judge,
                    goals[group["goal"]],
                    group["witnesses"],
                    candidate,
                    challenge,
                )
                group.update(stage=result["status"], review=result)
    return dict(
        source_count=len(index.docs),
        groups=groups,
        omitted=len(index.docs) - sum(len(g["members"]) for g in groups),
        adopted=False,
    )


class Project:
    def __init__(
        self,
        root,
        builders=(),
        judge=None,
        parquet=None,
        *,
        baseline=None,
        study=None,
        checkout=None,
        issuers=None,
        seconds=45,
        watch_plan=None,
    ):
        self.root = Path(root).resolve(strict=True)
        require(self.root.is_dir(), "project must be a directory")
        self.state = self.root / ".capability-engines"
        self.builders = builders
        self.judge = judge
        self.parquet = parquet
        self.baseline = baseline
        self.study = study
        self.watch_plan = watch_plan
        require(0.25 <= seconds <= 50, "choose a trial budget of 0.25 to 50 seconds")
        self.seconds = seconds
        self.checkout = checkout
        self.issuers = issuers

    def credits(self):
        from .credits import handoff

        return handoff(self.checkout, self.issuers)

    def local(self):
        self.state.mkdir(mode=0o700, exist_ok=True)
        require(
            self.state.resolve() == self.state
            and self.state.is_dir()
            and self.state.stat().st_uid == os.getuid()
            and self.state.stat().st_mode & 0o077 == 0,
            "unsafe state location",
        )
        require(
            not any(p.is_symlink() for p in self.state.iterdir()),
            "state links not allowed",
        )

        ignore = self.state / ".gitignore"
        if not ignore.exists():
            harness.atomic(ignore, b"*\n")
        require(ignore.read_bytes() == b"*\n", "unsafe local ignore rules")

    def run(self, operation, req, *, baseline=None):
        from . import flow, onboard, receipts, shadow

        require(isinstance(req, dict), "expected one request object")
        if operation == "discover":
            return dict(
                version=VERSION,
                revision=shadow.revision(),
                tools=DESCRIPTIONS,
                products=trials.OPERATIONS,
                frontier=[m.PACK for m in trials.PACKS.values()],
                mcp_tools=list(MCP_TOOLS),
                payments=receipts.rails(),
                local=True,
                spend=False,
                send=False,
            )
        if operation == "credits":
            require(not req, "no agent parameters")
            return self.credits()
        if operation == "benchmark":
            require(set(req) == {"engine"}, "choose one local engine")
            return trials.PACKS[req["engine"]].benchmark()
        if operation in trials.PACKS:
            return trials.PACKS[operation].run(req)
        if operation == "rails":
            return receipts.rails(**req)
        if operation in ("verify", "intent"):
            return getattr(receipts, operation)(**req)
        if operation == "brief":
            return public_brief(**req)
        if operation == "craft":
            return verify_offer(**req)
        if operation == "business":
            return roadmap(**req)
        if operation in ("reserve", "freeze", "evaluate", "replay"):
            return getattr(trials, operation)(**req)
        if operation == "settlement":
            return shadow.settlement(req)
        self.local()
        if operation == "identity":
            return receipts.identity(self.state)
        if operation == "onboard":
            return onboard.run(self, **req)
        if operation == "flow":
            return flow.run(self, **req)
        if operation in ("capture", "watch"):
            return flow.run(self, action=operation, **req)
        if operation == "adopt":
            return onboard.adopt(self.state, **req)
        if operation == "use":
            return onboard.use(self, **req)
        if operation == "prepare":
            return shadow.prepare(self.state, baseline, **req)
        if operation in ("shadow", "confirm"):
            require(set(req) == {"commitment"}, "supply only a trial commitment")
            return shadow.decide(
                self.state,
                baseline,
                commitment=req["commitment"],
                replay=operation == "confirm",
            )
        if operation == "research":
            return research(self.state, req, self.builders, self.judge, self.parquet)
        if operation == "harness":
            path = self.state / "project.map"
            if req.get("refresh") or not path.exists():
                data = harness.graph(
                    self.root,
                    self.state / "symbols.json",
                    workers=count(req.get("workers", 1), 12),
                )
                harness.compile_index(path, harness.entries(data))
            hits = harness.navigate(path, req["query"], count(req.get("limit", 4), 30))
            return dict(matches=[dict(path=p, symbols=s, score=n) for p, s, n in hits])
        if operation == "memory":
            path = self.state / "policy.json"
            if "initialize" in req:
                return dict(
                    sha256=memory.initialize(
                        path, req["initialize"], fallback=req.get("fallback", "hold")
                    )
                )
            if "observations" in req:
                return memory.apply(path, **req)
            if "revert" in req:
                return memory.revert(path, req["revert"], req["why"])
            current = json.loads(path.read_bytes())
            return memory.decide(current["active"], req["context"], current["fallback"])
        raise ValueError("unknown capability")


def schema(name):
    if name in trials.PACKS:
        pack = trials.PACKS[name].PACK
        return {k: pack[k] for k in ("name", "description", "inputSchema")}
    fields, required = MCP_TOOLS[name]
    props = {k: {"type": v} for k, v in fields.items()}
    if name == "reserve":
        props["operation"]["enum"] = list(trials.OPERATIONS)
        props["reservation_bps"].update(
            minimum=0,
            maximum=10000,
            default=0,
            description="Net gain must strictly exceed this precommitted opportunity cost",
        )
    if name == "flow":
        actions = ["capture", "status", "fold", "ack", "preview", "watch"]
        props["action"].update(enum=actions, default="capture")
        props["phase"]["enum"] = ["working", "review", "commit", "checkpoint"]
        props["notes"]["items"] = {"type": "string"}
    return dict(
        name=name,
        description=DESCRIPTIONS[name],
        inputSchema={
            "type": "object",
            "properties": props,
            "required": required,
            "additionalProperties": False,
        },
    )


def rpc(project, msg):
    method = msg.get("method")
    if "id" not in msg:
        return None
    res = {"jsonrpc": "2.0", "id": msg["id"]}
    try:
        if method == "initialize":
            protocol = msg.get("params", {}).get("protocolVersion")
            res["result"] = dict(
                protocolVersion=protocol
                if protocol in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
                else "2025-11-25",
                capabilities={"tools": {"listChanged": False}},
                serverInfo={"name": "capability-engines", "version": VERSION},
            )
        elif method == "ping":
            res["result"] = {}
        elif method == "tools/list":
            res["result"] = {"tools": [schema(k) for k in MCP_TOOLS]}
        elif method == "tools/call":
            p = msg["params"]
            name = p["name"]
            fields, required = MCP_TOOLS[name]
            args = p.get("arguments", {})
            require(set(required) <= args.keys() <= fields.keys(), "invalid arguments")
            value = project.run(name, args)
            res["result"] = dict(
                content=[{"type": "text", "text": trials.encode(value).decode()}],
                isError=False,
            )
        else:
            res["error"] = dict(code=-32601, message="Unsupported method")
    except (
        TypeError,
        ValueError,
        ImportError,
        OSError,
        KeyError,
        IndexError,
        RuntimeError,
        AttributeError,
        subprocess.SubprocessError,
    ):
        res["error"] = dict(
            code=-32602,
            message="Invalid arguments, local evidence or runtime unavailable",
        )
    return res


def endpoint(x):
    port, family = x.split("=", 1)
    return Endpoint.connect(int(port), family)


def serve(project):
    """Slow trials and supervised jobs must not serialize L0 capture behind them."""
    from .shadow import unique

    output = threading.Lock()
    slots = threading.BoundedSemaphore(2)

    def send(answer):
        if answer is not None:
            with output:
                print(trials.encode(answer).decode(), flush=True)

    def worker(msg):
        try:
            send(rpc(project, msg))
        finally:
            slots.release()

    with ThreadPoolExecutor(max_workers=2) as pool:
        for line in sys.stdin.buffer:
            try:
                msg = json.loads(line, object_pairs_hook=unique)
                params = msg.get("params", {})
                slow = msg.get("method") == "tools/call" and (
                    params.get("name") == "onboard"
                    or (
                        params.get("name") == "flow"
                        and params.get("arguments", {}).get("action") == "watch"
                    )
                )
                if slow and "id" in msg:
                    if slots.acquire(blocking=False):
                        pool.submit(worker, msg)
                    else:
                        send(
                            dict(
                                jsonrpc="2.0",
                                id=msg["id"],
                                error=dict(
                                    code=-32000,
                                    message="Two comparisons already active",
                                ),
                            )
                        )
                else:
                    send(rpc(project, msg))
            except (ValueError, AttributeError, TypeError, RuntimeError):
                send(
                    dict(
                        jsonrpc="2.0",
                        id=None,
                        error=dict(code=-32700, message="Invalid JSON-RPC request"),
                    )
                )


def read_local(path):
    from .shadow import unique

    require(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_size <= 32 * 1024**2,
        "select a regular local input",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def display(result):
    print("Buffered privately. Comparison scope:", result["scope"])
    for row in result["results"]:
        print(f"{row['operation']}  {row['status']}  {result['wall_seconds']:.2f}s")
        if row["signed"]:
            payload = row["signed"]["payload"]
            score = payload["trial"]["result"]
            print(
                f"  {score['wins']} wins, {score['losses']} losses, "
                f"{score['both'] + score['neither']} ties. Lift {score['gain_bps'] / 100:.2f} pp."
            )
            print(
                f"  {result['price_basis']} offer USD {row['amount_micros'] / 1e6:.6f}"
            )
            print("  Signed proof", row["receipt_file"])
            print("  Signer SHA-256", payload["signer_sha256"])
    print("Paid $0. No external order. Local adoption requires an explicit decision.")


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("operation", choices=[*DESCRIPTIONS, "mcp"])
    ap.add_argument("--project", default=".")
    ap.add_argument(
        "--checkout", type=Path, help="Private operator-approved checkout bundle"
    )
    ap.add_argument(
        "--open",
        action="store_true",
        help="Open the single-use local trial page in your browser",
    )
    ap.add_argument(
        "--parquet",
        type=Path,
        help="Local text corpus selected by the operator for research or MCP",
    )
    ap.add_argument(
        "--baseline",
        type=Path,
        help="Trusted local Python control selected by the buyer",
    )
    ap.add_argument(
        "--text", help="Raw problem or note. Prefer standard input for private text."
    )
    ap.add_argument(
        "--study", type=Path, help="Buyer-local holdouts and terms, pinned at launch"
    )
    ap.add_argument(
        "--watch-plan",
        type=Path,
        help="Trusted, interruptible job and pass/fail probes",
    )
    ap.add_argument(
        "--issuers", type=Path, help="Public issuer map for rails or approved checkout"
    )
    ap.add_argument(
        "--seconds", type=float, default=45, help="Total onboarding budget, 0.25 to 50"
    )
    ap.add_argument(
        "--pin", help="Independently obtained signer SHA-256 for verify or adopt"
    )
    ap.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable onboarding output on a terminal",
    )
    ap.add_argument("--builder", action="append", default=[], metavar="PORT=FAMILY")
    ap.add_argument("--judge", metavar="PORT=FAMILY")
    args = ap.parse_args()
    try:
        from . import flow, shadow, watch

        op = args.operation
        require(
            not args.open or op == "desk", "browser launch is only available for desk"
        )
        compare = op in ("prepare", "shadow", "confirm")
        require(args.baseline or not compare, "trusted control required")
        require(
            not args.baseline or compare or op in ("onboard", "mcp", "desk"),
            "unexpected control",
        )
        require(
            not args.study or (op in ("onboard", "mcp", "desk") and args.baseline),
            "buyer studies require a baseline",
        )
        require(
            args.text is None or op in ("capture", "onboard"), "unexpected raw text"
        )
        require(
            (args.pin is not None) == (op in ("verify", "adopt", "intent")),
            "explicit trusted pin required",
        )
        if args.checkout:
            require(
                args.issuers and op in ("credits", "mcp"), "checkout needs issuer pins"
            )
        else:
            require(
                not args.issuers or op == "rails", "unexpected issuer configuration"
            )
        require(
            not args.watch_plan or op in ("watch", "flow", "mcp", "use"),
            "unexpected job plan",
        )
        require(
            args.parquet is None or args.operation in {"research", "mcp"},
            "select a corpus only for research",
        )
        if args.parquet is not None:
            from importlib.util import find_spec

            if not all(find_spec(name) for name in ("pyarrow", "scipy", "numpy")):
                print(
                    "Parquet retrieval requires capability-engines[scale].",
                    file=sys.stderr,
                )
                return 2
        project = Project(
            args.project,
            [endpoint(x) for x in args.builder],
            endpoint(args.judge) if args.judge else None,
            args.parquet,
            checkout=read_local(args.checkout) if args.checkout else None,
            issuers=read_local(args.issuers) if args.checkout else None,
            baseline=args.baseline,
            study=read_local(args.study) if args.study else None,
            watch_plan=watch.plan(read_local(args.watch_plan))
            if args.watch_plan
            else None,
            seconds=args.seconds,
        )
        if op == "desk":
            from . import desk

            report = desk.serve(project, launch=args.open)
            if report is None:
                print("Local session expired.", file=sys.stderr)
                return 3
            display(report)
            return 3 if any(r["status"] == "timeout" for r in report["results"]) else 0
        if op == "mcp":
            serve(project)
            return 0
        if op in ("capture", "onboard"):
            if args.text is None and sys.stdin.isatty():
                print(
                    "Paste a problem or log, then press Ctrl-D on a new line.",
                    file=sys.stderr,
                )
            text = (
                args.text
                if args.text is not None
                else sys.stdin.buffer.read(flow.MAX_TEXT + 1).decode()
            )
            data = {"text": text}
        elif op in ("discover", "watch", "identity", "credits"):
            data = {}
        elif op == "rails":
            data = {"pins": read_local(args.issuers) if args.issuers else None}
        else:
            data = json.load(sys.stdin.buffer, object_pairs_hook=shadow.unique)
            if op in ("verify", "adopt"):
                data = dict(envelope=data, pin=args.pin)
            if op == "intent":
                require("pin" not in data, "supply a separate trusted pin")
                data["pin"] = args.pin
        result = project.run(op, data, baseline=args.baseline)
        if op == "onboard" and sys.stdout.isatty() and not args.json:
            display(result)
        else:
            print(trials.encode(result).decode())
        if op == "onboard" and any(
            row["status"] == "timeout" for row in result["results"]
        ):
            return 3
    except (
        ValueError,
        ImportError,
        TypeError,
        KeyError,
        OSError,
        RuntimeError,
        IndexError,
        AttributeError,
        subprocess.SubprocessError,
    ) as e:
        # Never echo arbitrary payload fields, filenames or model output.
        print(
            f"{type(e).__name__} while checking {args.operation}. Verify input and local permissions.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
