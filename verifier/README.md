# Replay a lift decision

Use this evaluator if an agent reports unverified lift, a charge for a tie, or a charge above its prepaid balance. The [input schema](schema.json) uses integers. Check all fields before crossing the WebAssembly boundary because JavaScript converts arguments to signed 32-bit words. A score is higher when the result is better. The reservation is the opportunity cost in the same units. Credit prices and balances use integer banked credits.

```js
const {instance} = await WebAssembly.instantiate(bytes);
const api = instance.exports;
api.__wasm_call_ctors();
const keep = api.eligible(baseline, candidate, reservation, verified);
const debit = api.evaluate(baseline, candidate, reservation, price, banked, verified, shadow);
```

A verified gain must strictly exceed the precommitted reservation. The first result is 1 to retain a winner or 0 to evict. The second result is the full agreed price only for a funded, verified, non-shadow win. All other debits are zero, including a winning shadow trial. A balance cannot go negative or expire here. The module is stateless and has no imports. Its package grants zero capabilities and its two application exports have `needs {}`.

Authenticate the receipt with a trusted Ed25519 key before replay. The caller must also verify the measurements, bind the terms, check approvals, and atomically check and debit settled funds once per accepted order. This arithmetic has no authority to confer trust, move money, or prevent duplicate submissions. Cryptography, TLS and settlement stay in the host.

## Reproduce the checks

Use Node 22.13+ and Git. The reference test also needs Python 3.11+, Rust with edition 2021, and TypeScript 5.9.3 in `host/connector/node_modules/.bin` or on PATH. Override with `PYTHON` and `TSC` as needed.

```sh
node verifier/verify.mjs
```

This checks both exports against all three independent implementations for 4,835 cases, including the signed i32 extremes, the score threshold, and invalid flags.

The source build uses Blood 0.0.23, Clang 23.1.5 and wasm-ld 23.1.8. Put these tools on PATH or set `BLOOD_WASM_LD` to the matching LLVM linker. The first command fetches the package.lock-pinned official verify library into `.local/blood/pkgs`. Subsequent runs work offline. The build uses an isolated package under `.local/blood` so the package cache is outside that checkout.

```sh
node verifier/build.mjs --fetch
node verifier/build.mjs
```

The build typechecks and lints Blood, runs uncached native release tests, and checks the optimized WebAssembly byte for byte. The release command within the Blood package is

```sh
blood build lift --target wasm32-unknown-unknown --emit cdylib --release --opt z -o lift.wasm
```

The finite `verify.spec` model starts with zero credits. A prepayment adds one unit up to two. Repeated trials evaluate then commit against that balance. The model exhausts 579 states and 1,154 edges over a baseline of 1, scores 0–3, floors −1–1, prices −1–2, and both values of each flag. It checks the actual evaluator against independent conditions for eviction, nonnegative pricing, shadow cost and funds available before debit (CCC ≤ 0 days). The proof covers this finite domain. Boundary tests exercise the wider integer range. A separate test uses `Clock.Fixed` and `MemFs` to round-trip the decision.
