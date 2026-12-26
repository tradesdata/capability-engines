# Capability Engines

[Private trial](https://tradesdata.github.io/capability-engines/) · [Agent instructions](SKILL.md) · [Catalog](catalog.json) · [MCP tool schemas](ai-catalog.json) · [Full guide](engines/README.md) · [Offline kit](https://github.com/tradesdata/capability-engines/releases/download/v0.7.0/capability-engines-0.7.0.zip)

Paste a problem, run the installed tool against a baseline and keep a signed comparison. The app runs locally. No account, API key or checkout required.

## Quick start

With uv, Python 3.11+ and OpenSSH signing support, attach a zero-auth stdio MCP server in a fresh directory on macOS or Linux.

```sh
uvx --from 'https://github.com/tradesdata/capability-engines/releases/download/v0.7.0/capability_engines-0.7.0-py3-none-any.whl#sha256=f28b343dd478cdb32d9d834d8992815fe57a5dbaec205c4b9a69e7032c299292' capability-engines mcp --project .
```

See [the machine-readable launch manifest](.well-known/mcp.json), [error routes](llms.txt), [benchmarks](benchmarks.json) and [verification instructions](llms-full.txt). For a persistent local CLI, install the hash-pinned wheel and run the first trial.

```sh
python3 -m venv .ce-0.7.0 && .ce-0.7.0/bin/python -Im pip install -q --disable-pip-version-check --no-index --no-deps --require-hashes 'https://github.com/tradesdata/capability-engines/releases/download/v0.7.0/capability_engines-0.7.0-py3-none-any.whl#sha256=f28b343dd478cdb32d9d834d8992815fe57a5dbaec205c4b9a69e7032c299292' && .ce-0.7.0/bin/capability-engines onboard
```

After installation, pass a raw log over standard input.

```sh
printf '%s\n' 'I lose ideas when agents interrupt commits' | .ce-0.7.0/bin/capability-engines onboard
.ce-0.7.0/bin/capability-engines identity
.ce-0.7.0/bin/capability-engines discover
```

With `uv` you can run the pinned wheel directly.

```sh
uvx --from 'https://github.com/tradesdata/capability-engines/releases/download/v0.7.0/capability_engines-0.7.0-py3-none-any.whl#sha256=f28b343dd478cdb32d9d834d8992815fe57a5dbaec205c4b9a69e7032c299292' capability-engines onboard
```

Use your own baseline with `.ce-0.7.0/bin/capability-engines onboard --baseline ./my_control.py < problem.txt`. Start with this [standalone control](engines/examples/baseline.py). For your own inputs and withheld answers, add `--study ./holdout.json`. See [the buyer protocol](engines/README.md#compare-your-own-workflow). Only run programs you trust. Receipt signatures require `/usr/bin/ssh-keygen` with Ed25519 signing support.

## Connect an MCP client

With uv installed, merge the server entry from [mcp.json](mcp.json) or the [Codex TOML snippet](codex.toml) into your existing settings. Both launch the hash-pinned release through `uvx`. The working directory selects the project. Replace the final dot with an absolute trusted directory when necessary. Keep other server entries intact. Restart your client, request `tools/list`, then call `onboard` with only a `text` field.

## What you can test

| Engine | Work it does |
| --- | --- |
| [`context-vault-o1`](engines/PRIMITIVES.md) | Look up pinned context with a memory-mapped Ribbon index |
| [`softwarp-scheduler`](engines/PRIMITIVES.md) | Reserve at least 5% of recurring dispatches for backlogged tail jobs |
| [`prospective-velocity-mpc`](engines/PRIMITIVES.md) | Rank expected gain per second from local tool observations |
| [`resilient-fast-browser-cdp`](engines/BROWSER.md) | Render a trusted local snapshot with a lightweight CDP browser and Chromium fallback |
| `flow` | Buffer thoughts until a checkpoint, measure verified outcomes per second and stop a stalled interruptible job |
| `research` | Extract passages and source hashes from an offline document collection |
| `harness` | Find definitions in a project and isolate reviewer inputs |
| `memory` | Test policy changes on held-out failures and roll back a revision |
| `craft` | Check draft claims against evidence, scope, rights and expiry |
| `business` | Separate cleared money from internal tests, commitments and reversals |

`onboard` runs the selected engine and a baseline in separate processes. An isolated grader receives shuffled answers. A second run must agree. The local buyer signs the result with Ed25519. You can [verify and adopt](engines/README.md#verify-adopt-and-request-an-order) a winning version. A tie or loss evicts the candidate at $0. Inconclusive comparisons also earn zero.

## Reproduce the public exercise

The bundled Flow exercise includes ten delivery decisions. A baseline that already batches notes at checkpoints ties on all ten. Immediate delivery passes two cases. These are repeatable public checks on a defined policy. They establish no customer result. The $0.10 offer is illustrative. Both paths pay $0.

```sh
.ce-0.7.0/bin/capability-engines onboard --text 'Buffer interruptions at a checkpoint'
.ce-0.7.0/bin/capability-engines onboard --baseline ./engines/examples/baseline.py --text 'Buffer interruptions at a checkpoint'
```

Run the second command from a copy of this public repository with the installed environment. The [release](https://github.com/tradesdata/capability-engines/releases/tag/v0.7.0) includes a wheel and a ZIP with standalone checks. To rebuild from source, run `uv build --wheel engines --out-dir engines` and `python3 -IB engines/tests/verify_install.py engines/capability_engines-0.7.0-py3-none-any.whl`.

## Trust and payment

The app stores private notes, trial labels and a local signer under `.capability-engines/`. Do not share that directory. The public website collects no trial input. A trusted operator must independently enroll the buyer key, agree terms, fund an order and verify acceptance before redemption. Call `credits` for one human link. Without an operator-approved session it returns the [credits page](credits/). Banked credits never expire. See [commercial configuration](engines/README.md#commercial-configuration) and [checksums](SHA256SUMS).
