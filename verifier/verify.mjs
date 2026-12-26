// Build all three references from source. A missing tool or mismatched result fails the run.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {env as host} from 'node:process';
import {createHash} from 'node:crypto';
import {existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const dir = fileURLToPath(new URL('.', import.meta.url));
const root = join(dir, '..');
const state = join(root, '.local', 'blood');
mkdirSync(state, {recursive: true});
const work = mkdtempSync(join(state, 'parity-'));
const options = {cwd: dir, env: {PATH: host.PATH, HOME: host.HOME, TMPDIR: work}, encoding: 'utf8'};
const localTsc = join(root, 'host/connector/node_modules/.bin/tsc');
const bytes = readFileSync(join(dir, 'lift.wasm'));
const wasm = new WebAssembly.Module(bytes);
assert.deepEqual(WebAssembly.Module.imports(wasm), []);
const api = new WebAssembly.Instance(wasm).exports;
api.__wasm_call_ctors?.();

function* cases() {
  for (const base of [0, 1, 999_999_999])
    for (const score of [0, 1, 2, 3, 1_000_000_000])
      for (const floor of [-1, 0, 1, 1_000_000_000])
        for (const price of [-1, 0, 1, 2, 1_000_000_000])
          for (const banked of [0, 1, 2, 1_000_000_000])
            for (const verified of [0, 1])
              for (const shadow of [0, 1])
                yield [base, score, floor, price, banked, verified, shadow];

  for (const edge of [-2_147_483_648, -1, 2, 1_000_000_001, 2_147_483_647]) {
    for (let i = 0; i < 7; i++) {
      const row = [1, 4, 1, 2, 3, 1, 0];
      row[i] = edge;
      yield row;
    }
  }
}

try {
  execFileSync(host.TSC || (existsSync(localTsc) ? localTsc : 'tsc'),
    ['--strict', '--target', 'es2022', '--module', 'nodenext', '--outDir', work, 'reference.mts'], options);
  const {decision} = await import(pathToFileURL(join(work, 'reference.mjs')));
  const binary = join(work, 'reference');
  execFileSync('rustc', ['--edition=2021', '-Dwarnings', 'reference.rs', '-o', binary], options);

  const rows = [...cases()];
  const input = rows.map(row => row.join(' ')).join('\n') + '\n';
  function results(tool, args) {
    const lines = execFileSync(tool, args, {...options, input}).trimEnd().split('\n');
    assert.equal(lines.length, rows.length);
    return lines;
  }
  const rust = results(binary, []);
  const python = results(host.PYTHON || 'python3', ['-IB', 'reference.py']);
  for (const [i, row] of rows.entries()) {
    const [base, score, floor, , , verified] = row;
    const actual = [api.eligible(base, score, floor, verified), api.evaluate(...row)].join(' ');
    assert.equal(actual, rust[i], 'Rust at ' + row);
    assert.equal(actual, python[i], 'Python at ' + row);
    assert.equal(actual, decision(row).join(' '), 'TypeScript at ' + row);
  }
  console.log(JSON.stringify({
    wasmBytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex'),
    imports: 0, parityCases: rows.length, references: ['Rust', 'Python', 'TypeScript']
  }));
} finally {
  rmSync(work, {recursive: true, force: true});
}
