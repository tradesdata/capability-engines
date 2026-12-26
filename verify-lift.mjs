// Usage: node verify-lift.mjs <installed CLI> <independent signer SHA-256> <signed receipt>
// The installed CLI authenticates the original bytes. WASM handles bounded integer policy only.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const [cli, pin, path] = process.argv.slice(2);
assert.match(pin, /^[0-9a-f]{64}$/);
const input = readFileSync(path);
assert.ok(input.length <= 65536);
const verdict = JSON.parse(execFileSync(cli, ['verify', '--pin', pin], {
  input, timeout: 10000, encoding: 'utf8'
}));
assert.equal(verdict.signature_verified, true);
assert.equal(verdict.signer_sha256, pin);
const { trial, install, order } = JSON.parse(input).payload;
const { result: score, quote: { terms } } = trial;
const bytes = readFileSync(new URL('./lift.wasm', import.meta.url));
const sha256 = createHash('sha256').update(bytes).digest('hex');
assert.equal(sha256, '3b5d76cb75185dd1849e49a0d066e114cd020bfd067232ae4c964dc8a977242e');
const mod = new WebAssembly.Module(bytes);
assert.deepEqual(WebAssembly.Module.imports(mod), []);
const policy = new WebAssembly.Instance(mod).exports;
policy.__wasm_call_ctors?.();
// Compare integer basis points using one common denominator. The threshold encodes
// floor(net * 10000 / cases) > reservation. One credit unit is the exact quoted lot.
const baseline = score.losses * 10000;
const candidate = score.wins * 10000;
const floor = ((terms.reservation_bps ?? 0) + 1) * score.cases - 1;
const sufficient = Number(score.gain_bps >= terms.minimum_gain_bps &&
  score.sign_test_p * (terms.family_size ?? 1) <= 0.05);
for (const n of [baseline, candidate, floor]) {
  assert.ok(Number.isSafeInteger(n) && n >= 0 && n <= 1_000_000_000);
}
const eligible = policy.eligible(baseline, candidate, floor, sufficient);
const paid = policy.evaluate(baseline, candidate, floor, 1, 0, sufficient, 1);
assert.equal(Boolean(eligible), verdict.status === 'verified_lift');
assert.equal(install.decision, eligible ? 'eligible' : 'evicted');
assert.equal(verdict.amount_micros, eligible ? terms.bid_micros : 0);
assert.equal(paid, 0);
assert.equal(order.paid_micros, paid);
assert.equal(verdict.paid_micros, paid);
assert.equal(verdict.authorized, false);
console.log(JSON.stringify({ ...verdict, wasm_sha256: sha256, wasm_verified: true, decision: install.decision }));
