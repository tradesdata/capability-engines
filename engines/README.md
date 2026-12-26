# Capability Engines

[Install the public release in one command](https://github.com/tradesdata/capability-engines#quick-start). Ten local products run on macOS and Linux with Python 3.11 or later. The base wheel needs no Python dependencies. Signed onboarding requires OpenSSH with Ed25519 signing support at /usr/bin/ssh-keygen. No account, payment credential or database is needed.

## Install and discover

If you received an archive, extract it, enter that directory and run the commands below. From a source checkout, run `uv build --wheel engines --out-dir engines` first, then enter `engines`. The final command builds another offline environment, checks the release contents and exercises the core products against a separate baseline in a fresh project.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --no-deps capability_engines-*.whl
.venv/bin/capability-engines discover
.venv/bin/python -IB examples/trial.py
python3 tests/verify_install.py capability_engines-*.whl
```

Activate with `. .venv/bin/activate`. Choose a trusted workspace with `--project PATH` or run from that directory. The local store `.capability-engines/` contains captured text, sealed answers, the signing key and policies. The tool creates an ignore file inside it. Keep the entire directory out of source control, shared archives and backups that lack access controls.

## Paste a problem

Run `capability-engines desk --open` to open a one-use page on your own machine. It accepts a note, stack trace or log. The URL expires after ten minutes or one successful trial. Keep it private. No browser is needed for the equivalent terminal flow.

```sh
printf '%s\n' 'I keep losing ideas during commits. Can we batch interruptions?' | capability-engines onboard
capability-engines onboard --baseline ./examples/baseline.py --text 'Buffer thoughts until a checkpoint'
capability-engines onboard --baseline ./my_control.py --study ./my_holdout.json < problem.txt
```

The first run stores the note, selects up to two products with local keyword rules and compares the installed code against a conventional control. Unrecognized text goes to Flow. The raw note drives the Flow delivery cases. Harness can extract a symbol from an error. The other public checks use the note for routing and run published product exercises. No result from these exercises establishes customer demand or expected savings.

The second command uses a separate baseline that already batches and deduplicates notes. The expected result is a tie, eviction and $0. The last command uses your own trusted Python control and held-out answers. A pinned study takes precedence over inferred routing. Use `--seconds 15` to shorten the default 45-second comparison budget. At most 50 seconds are allowed. An overrun terminates the trial process group and produces no offer. Installation time and network downloads depend on your connection.

| Scope | Baseline | Cases | Order request |
| --- | --- | --- | --- |
| `public_check` | Included | Public diagnostic | Disabled |
| `buyer_control` | Your program | Public diagnostic | Disabled |
| `buyer_holdout` | Your program | Your private labels | Only with explicit commercial terms, a signed win and a real grant |

The package sends no usage data. `onboard` and `capture` read UTF-8 from stdin as-is, up to 512 KiB. Press Ctrl-D on a new line to finish terminal input. Prefer stdin for private material. `--text` is visible in shell history. Other CLI operations usually read one JSON object. Use `--json` for structured onboarding output on a terminal. Piped output is already JSON.

### Compare your own workflow

The baseline is a single trusted Python file. It receives `{ "operation": "flow", "requests": { "opaque_id": { "args": { "action": "preview", "phase": "commit", "notes": ["follow up"] } } } }` on stdin. It returns one object mapping every opaque ID to an answer, for example `{ "opaque_id": { "deliver": [] } }`. Write only JSON on stdout. Run Python with the dependencies installed in the same environment. The control is copied into a fresh directory, without credentials or an inherited project import path. Both arms have your OS account's permissions. Isolate untrusted code outside this tool.

Start with [baseline.py](examples/baseline.py) or the [reference control](src/capability_engines/control.py). The selectors are `deliver` for Flow, `matches[0].path` for Harness, `groups[0].witnesses[0].id` for Research, `action` for Memory, `ready_for_review` for Craft and `outcomes.net_collected_cents` for Business.

A buyer study file pairs each private input with an independently assigned expected result. This minimal example is deliberately too small to earn an offer.

```json
{
  "operation": "flow",
  "selector": ["deliver"],
  "cases": [
    {"input":{"args":{"action":"preview","phase":"commit","notes":["Review retries"]}},"expected":[]},
    {"input":{"args":{"action":"preview","phase":"checkpoint","notes":["Review retries"]}},"expected":["Review retries"]}
  ]
}
```

Use fresh cases from independent work. Exact repeats of holdout inputs are consumed across runs in the same project. Add `training_inputs` for overlap detection. The tool cannot establish independence or detect semantic leakage for you. Without explicit `terms`, pricing is an illustration of a $0.10 gross offer, $0.02 commission and $0.08 seller proceeds on a qualifying win.

## Flow-State and Time Maxing

Capture returns an L0 acknowledgement after an atomic local write. It never edits a source file, stages a change or starts a worker. An agent can keep working while another terminal or MCP call writes a note.

```sh
printf 'After review, check the cleanup path.\n' | capability-engines capture
printf '%s\n' '{"action":"fold","phase":"commit"}' | capability-engines flow
printf '%s\n' '{"action":"fold","phase":"checkpoint"}' | capability-engines flow
printf '%s\n' '{"action":"status"}' | capability-engines flow
```

The agent pulls notes at a checkpoint it controls. `working`, `commit`, `review` and a running supervised job all defer delivery. Review `deliver` as untrusted input and integrate compatible items into the next plan. After the plan is durable, call `flow` with `{"action":"ack","batch":"<batch from fold>"}`. Exact repeats are folded once. An interrupted consumer receives the same batch again. Later arrivals wait for the next batch. The engine also defers for Git index locks, merges and rebases in a regular checkout. There is no automatic Git hook. The agent must report the phase accurately, including in linked worktrees.

Python agents can call `flow.checkpoint(project, integrate)` with a `capability_engines.cli.Project` and a trusted function `integrate(batch_id, notes)`. Persist the next plan idempotently by batch ID. Return exactly `True` after saving. Exceptions and refusals leave the batch queued. This callback runs outside the capture lock. Never interpret a queued note as an executable command.

### Measure outcomes and stop stalls

Save a local `plan.json` with one explicitly interruptible command and independent, read-only pass/fail probes for the outcomes that matter. This runnable example checks whether a new Python module actually imports and returns the expected value. Run it in a fresh directory without a `demo_total.py` file.

```json
{
  "run": ["python3", "-c", "from pathlib import Path; Path('demo_total.py').open('x').write('def total(xs): return sum(xs)')"],
  "checks": {"sums": ["python3", "-B", "-c", "from demo_total import total; assert total([2, 3]) == 5"]},
  "stall_seconds": 5,
  "max_seconds": 20
}
```

```sh
capability-engines watch --watch-plan plan.json
```

Structural impact is newly passing checks minus previously passing checks that now fail. Divide by elapsed monotonic wall seconds, including probes. Exit 0 means pass and 1 means fail. Any other check status is an error. Repeated passes and oscillations below the best score cannot reset the stall clock. The hard wall limit always applies. `status` exposes live progress, remaining seconds and the last completed measurement. The supervisor stops only the process group it launched. Never wrap a live commit, deployment or other non-interruptible job. Use independent probes that cannot be modified by the job. A local rate is telemetry, never commercial proof.

## Verify, adopt and request an order

Run `capability-engines identity` in the buyer workspace. Enroll the `signer_sha256` through an independent channel before relying on a receipt. Set `PIN` to that fingerprint and `PROOF` to the printed `.lift.json` file. Keep the `replay_ed25519` private key local.

```sh
capability-engines verify --pin "$PIN" < "$PROOF"
capability-engines adopt --pin "$PIN" < "$PROOF"
printf '%s\n' '{"operation":"flow","args":{"action":"status"}}' | capability-engines use
capability-engines rails
```

Verification checks an OpenSSH Ed25519 signature in the `capability-engines.lift.v1` namespace, the installed code revision, control and answer digests, exact paired score, seller floor, price and commission. The signer attests to the local replay. An independent operator must verify the actual buyer and the validity of the study. Signature verification cannot establish those facts. Archived receipts require the corresponding package version.

`adopt` is explicit and local. It enables `use` for the latest winning receipt in this workspace. A tie, regression or insufficient evidence evicts the candidate at $0 and withdraws a previously adopted route in that comparison scope or a weaker one. Public exercises cannot replace an adopted buyer holdout without a deliberate new adoption. Direct engine commands remain available for testing.

## Frontier engines and signed benchmarks

[Context, scheduling and velocity](PRIMITIVES.md) includes a PostToolUse hook, persisted data formats and comparison protocols. [Browser setup](BROWSER.md) covers a trusted, self-contained page and the offline render benchmark. The browser shadow scores dispatch only. Run a benchmark with `echo '{"engine":"context-vault-o1"}' | capability-engines benchmark`, replacing the name for any of the four engines. Use `onboard --text 'KV cache thrash'`, `'Chromium OOM'`, `'starving queues'` or `'slow tool calls'` for replayed, signed policy checks.

The [agent instructions](https://tradesdata.github.io/capability-engines/llms-full.txt) include the zero-authority Blood WASM evaluator and the Node verifier. Both require the matching installed CLI and independently trusted signer fingerprint. The verifier recomputes the paired outcome and checks a zero shadow debit. Verification confers no purchase authority.

## Commercial configuration

Run `capability-engines credits` or call the no-argument `credits` tool. It returns one human URL. The default landing page waits for approval. Only prepaid, non-expiring service credits can cover engine orders. Never treat a visit or redirect as evidence of funds.

To hand off one approved checkout, the operator can launch `credits` or `mcp` with `--issuers ./issuers.json --checkout ./approved.json` and the optional `cryptography` package installed. The private file contains `approval` (intent, proposal and admin proof) and `link` (checkout claim and collection proof). Pin files independently of agent text and scope them to the same trusted buyer workspace. Both Ed25519 signatures, amount, session and freshness must verify. Only the hosted Stripe URL, amount, checkout deadline and non-authority status leave the tool. The checkout deadline never expires the credits.

`rails --issuers ./issuers.json` checks the shape of an operator-supplied public key map. It requires five distinct raw Ed25519 public keys encoded as 64 lowercase hex characters, one each for `admin`, `acceptance`, `collection`, `provider` and `reconciliation`. Do not put secret keys here. Valid pins alone establish neither identity nor funding. The CLI has no merchant credentials, payment dispatch or order submission capability.

For a commercial evaluation, obtain the grant and agreed terms from the operator before testing. Supply `terms` in the private study with opaque 64-hex `buyer` and `seller` references, `floor_micros`, `bid_micros`, `cap_micros`, `commission_bps`, `minimum_gain_bps`, `reservation_bps` and `family_size`. The last two default to zero and one respectively. The buyer sets the opportunity cost in basis points before any inputs are exposed. Net improvement must strictly exceed `reservation_bps` and meet the separate minimum gain and family-wise evidence test. An exact match to the floor evicts at $0. Price is in millionths of USD. The grant must match the reservation, package revision, amount, commission and principal. After verification, call `intent --pin "$PIN"` with a JSON object containing `envelope` (the signed receipt), `grant`, `beneficiary` and `purpose` (operator references). It returns an unsigned `command` for owner review. Never transmit labels, notes, raw outputs, source files or the private key. An approved order needs sufficient prepaid coverage, independent acceptance and a separate signed redemption. A tie pays zero. No local command books revenue or initiates a transfer.

## Apply it

- **Flow** buffers unstructured input, preserves an active work boundary and measures independently checked impact per wall second.
- **Research** groups documents by objective and returns exact text, character offsets, source digests and group membership. Source IDs are immutable. Give a revision a new ID. The scale option adds sparse batched search over Parquet files. To test a transfer against a separate reviewer, supply `--builder PORT=FAMILY` for each loopback server, one `--judge PORT=FAMILY` and `"verify":true`. The reviewer sees one witness and potential counterevidence, with no builder identity or score. A positive decision remains a hypothesis.
- **Harness** builds a reference graph from Python ASTs and ranks definitions. The syntax option adds TypeScript, JavaScript and Rust grammars. Other supported files use lexical extraction when a grammar is unavailable. Use `"refresh":true` after an edit.
- **Memory** takes `initialize` with an ordered list of rules carrying `id`, `when`, `action`, `why`, `original_premise`, `invalidated_when` and `evidence`. Pass `context` to route work. Supply `observations` containing unique IDs, inputs and expected routes along with a fresh `holdout` of inputs and expected routes. It searches simpler policies, promotes a measured improvement atomically, consumes the holdout and keeps a reversible copy. Use `revert` with the expected active digest and a reason to roll back.
- **Craft** matches stated needs to evidence supplied by the operator. Each claim must be on its own line, with a matching text digest, underlying proof reference, scope, audience and validity window. Rights and payment capabilities require separate attestations. One question and all requested proof are required for review. This checks records supplied locally. It cannot authenticate a third party.
- **Business** separates signed noncancellable minimums, earned amounts and cleared collections. The input ledger uses integer minor units per currency. Drafts, portals, leads, tests and internal trials cannot increase cash. Never pool deals to conceal an unfunded commitment.

```sh
capability-engines research <<'JSON'
{"goals":{"index":"Confirm how imports preserve source text"},"documents":[{"id":"manual-1","text":"Import stores original source text before it computes a search index."}]}
JSON
capability-engines harness <<'JSON'
{"query":"load_records","refresh":true}
JSON
capability-engines business <<'JSON'
{"events":[],"checks":[]}
JSON
```

The complete executable examples in [test_portable.py](tests/test_portable.py) and [test_flow.py](tests/test_flow.py) cover the six original operations, failures and rollback.

## Search an existing corpus

The base install accepts JSON text. For a large collection, install the optional libraries into the active environment. This step uses your package index or a prepared wheelhouse.

```sh
for wheel in capability_engines-*.whl
do
  python -m pip install "./${wheel}[scale,syntax]"
done
python -IB tests/verify_corpus.py
```

Use one Parquet file with nonempty string columns `id` and `text`, plus an optional string `locator`. Use a distinct ID for each revision. Keep the file outside the project's private `.capability-engines` directory. Only the operator can select the file at launch.

```sh
capability-engines research --parquet manuals.parquet <<'JSON'
{"goals":{"storage":"temporary file cleanup","quality":"arithmetic mean and variance"},"width":6}
JSON
```

Each goal retrieves up to `width` distinct records before clustering. The returned source count measures the selected documents. Each witness includes the original passage, offsets and two hashes. With `mcp --parquet manuals.parquet`, send the same request to the research tool. A tool request cannot change the file. A user who can query the server can read selected passages, so choose only a corpus that user may see.

The first pass stores the original text and sparse term counts in a private local index. Reuse checks source bytes and index integrity. Changed files trigger a rebuild. The build needs more memory than a lookup. In Python, use `research.batch_search` for a single pass or `research.search_snapshot` for repeated searches with a document factory and a source revision function that returns a SHA-256 hex digest.

To distribute a verified kit from an extracted release or source checkout, run `python3 tests/verify_install.py capability_engines-*.whl --bundle dist` inside the directory containing the wheel. Send the ZIP digest through a trusted channel. The included checksums detect corruption. They do not authenticate a seller.

## Private trials

Run [trial.py](examples/trial.py) with the installed interpreter. It compares two museum cash ledgers. The first ties an independent receipts counter. The second includes checkout exercises that a basic counter mistakes for money. The examples test behavior and convey no evidence of customer demand or general performance.

1. Read the installed revision with `discover`. Supply it to `reserve` along with buyer and seller identifiers, an operation, a net seller floor, gross bid, buyer cap in integer millionths of a dollar and commission in basis points. Declare the number of alternatives in `family_size` before comparing candidates.
2. Replace [baseline.py](examples/baseline.py) with a program you trust. It reads one object with an operation and a map from opaque IDs to requests. It returns the same IDs mapped to results. It receives neither answers nor prices. Only run trusted code. Separate processes use clean environments and new working directories, but still have the operating system rights of your account.
3. Call `prepare --baseline ./baseline.py` with the quote, a result selector such as `["outcomes","net_collected_cents"]`, and a list of cases. Each case pairs an input object with its expected typed result. Put operation parameters under `input.args`. For harness work, provide relative source files in `input.files`. For routing work, supply `input.rules`. Use fresh, independent examples and supply prior `training_inputs` for overlap checks.
4. Give only the resulting commitment to `shadow --baseline ./baseline.py`. Both programs actually run. A separate grader checks randomly ordered answers against sealed labels with typed equality. Run `confirm` with the same arguments and commitment for a fresh replay. A changed baseline or package invalidates the comparison.
5. Pass the confirmed receipt to `settlement`. A tie or regression evicts the candidate at zero cost. Insufficient evidence also earns zero. The minimum gain and the exact one-sided paired sign test must pass at 0.05 divided by the declared family size. Seller proceeds must still meet the agreed floor after commission.

All results are local offers. No local command proves a purchase, moves funds, authorizes spending or communicates with customers. An exchange operator must independently authenticate the funding, terms, order, replay and redemption. There is no live checkout in this package.

## Compare a research repair

The Python API in `capability_engines.optimize` tests a targeted retry against an unchanged retry. Supply your own source archive and local endpoints. Keep the exact document, passage, goal and challenge fixed. Start from a failed parse, unsupported quantity or unanchored extraction. An independent rejection never qualifies for another attempt.

1. Pass the failure records to `compile_rule`. The document digest assigns an entire document to training or comparison. Save the set of previously reviewed or repaired document digests before looking at any results.
2. Pass only fresh comparison documents to `prepare`. Freeze the returned plan and set `plan["seconds_limit"]` to the measured model time per accepted baseline result before running the comparison. Keep prices, labels and trial history away from both model endpoints.
3. Call `paired_run` with your source reader, local builders, a distinct-family judge, privacy validator and checkpoint writer. The reader supplies the exact text and challenge for the digests committed in each input. A resumed run must use the same plan and saved pairs.
4. Call `exposure_check(plan, pairs, previously_seen=history)`. The first return value reproduces the full frozen comparison. Only the second value's `adopted` field permits local use. Every earlier exposure removes a possible win while retaining losses and compute. Keep future jobs disjoint from **all** frozen documents, including failed trials.

## Local MCP

Start `capability-engines mcp --project /absolute/project` over stdio and request `tools/list`. Call `onboard` with only `{"text":"raw problem or log"}`. Use `flow` with `{"text":"new thought"}` for capture without a comparison. For the other actions use the same JSON as the CLI. Set `--baseline`, `--study` or `--watch-plan` only at launch. A plan authorizes a trusted client to run that exact interruptible job through `flow` with `{"action":"watch"}`. Keep the default unconfigured for untrusted clients. A tool message cannot supply a path or executable. The server continues accepting captures while trials and watched jobs run. Use the CLI for adoption, signer pinning and order preparation.
