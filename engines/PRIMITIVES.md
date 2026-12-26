# Offline agent primitives

After installing the wheel, run the comparisons locally with Python 3.11 or later.

```sh
python -B -c 'from capability_engines import vault, scheduler, velocity
for module in (vault, scheduler, velocity):
    print(module.PACK["name"], module.benchmark())'
python -B tests/test_primitives.py
```

Each module exposes its JSON Schema as `PACK["inputSchema"]` and takes one object in `run(payload)`. These comparisons use public fixtures. They authorize no charge, settlement or external action.

## Retrieve context across compaction

`context-vault-o1` accepts `{"records":{"k":"pinned context"},"keys":["k","absent"]}`. Its temporary map returns the original value for `k` and null for an absent key. To reuse a private snapshot across turns, build once and retain its digest separately.

```python
from capability_engines.vault import build, Vault

path = ".capability-engines/context.bin"
manifest = build(path, {"release": "check the signed receipt"})
with Vault(path, manifest["sha256"]) as snapshot:
    assert snapshot.lookup("release") == "check the signed receipt"
```

The builder sorts UTF-8 keys and solves 64-column Ribbon rows over GF(2) for exact record ordinals. Opening an immutable snapshot verifies the entire memory map against the trusted SHA-256 pin. A lookup reads a fixed band of 64 words and at most one directory entry, then checks the full key and decodes the value. Index work is O(1) in the record count. Hashing and copying scale with key and result lengths. The 1,024-record example uses 5,376 index bytes and recovers 64/64 requested values. Keeping the last 64 records gives 4/64 hits.

Use `build` for atomic replacement and reopen with the new pin. Mapped files must never be edited or truncated in place. Size and timestamp checks reject changed files during lookup. The limit is 100,000 records and 64 MiB of UTF-8 key and value data.

## Give a backlogged tail a service floor

`softwarp-scheduler` takes `{"priority":[1,2],"tail":[3],"steps":20,"seed":7}`. IDs are distinct unsigned 32-bit integers across both tiers. These jobs recur. Each tier uses a seeded Feistel permutation with cycle walking to visit every member once per epoch.

```python
from capability_engines.scheduler import Scheduler

queue = Scheduler([1, 2], [3], seed=7)
assert queue.dispatch() == (3, True)
checkpoint = queue.snapshot()
queue = Scheduler.resume(checkpoint)
```

The first slot and every twentieth slot thereafter go to a nonempty tail. This provides at least 5% of each prefix and one visit per contiguous 20 slots while both tiers have backlog. A single nonempty tier receives every slot. Preserve the checkpoint between batches for fairness across restarts. The packed state has 24 header bytes, 2,328 slots of four bytes each and a four-byte CRC32 for accidental corruption. Total size is 9,340 bytes (9.12 KiB), excluding Python runtime overhead. The 1,000-dispatch exercise reaches 50 distinct tail jobs versus zero under strict priority.

## Calibrate latency and tokens with PostToolUse

`prospective-velocity-mpc` uses the last 512 measurements. Select a private JSON file at launch. Connect the following command to an agent's PostToolUse event stream, one JSON object per invocation. Supply tool name, elapsed milliseconds and token counts from the host. Adapt the host event if its field names differ.

```sh
state=.capability-engines/velocity.json
echo '{"hook_event_name":"PostToolUse","tool_name":"lookup","duration_ms":100,"input_tokens":20,"output_tokens":4,"ok":true,"projected_gain":2,"verified_gain":1}' |
  python -m capability_engines.velocity --state "$state" pulse
python -m capability_engines.velocity --state "$state" menu
echo '{"actions":[{"tool_name":"lookup","gain":2}],"rates":{"input":500000,"output":2000000},"max_tokens":32}' |
  python -m capability_engines.velocity --state "$state" project
```

The pulse keeps only measurements under an exclusive lock. It drops tool arguments and results. Provide both gain fields when an independent check exists and omit both otherwise. Use comparable gain units, such as newly passing checks. Mark failures with `ok=false`.

Read `menu` at turn zero and call `project` before each action. The menu reports sample count, mean and p95 latency, mean tokens and optional pricing at caller-supplied micros per million tokens. The one-step projection multiplies proposed gain by empirical success probability and the ratio of total verified to projected gain on graded successes, defaulting to 1 for the ratio. It ranks by expected gain divided by mean wall seconds. Unknown tools, zero expected gain and over-budget estimates are withheld. A cost cap requires explicit rates. These are planning estimates only. Replan after each pulse. The two-case fixture selects the higher realized gain per second twice, versus once for largest raw gain.
