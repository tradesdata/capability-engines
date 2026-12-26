// Blood enforces that its package cache be outside the package checkout.
// Use an isolated, disposable package so the cache can still stay in .local.
import {execFileSync} from 'node:child_process';
import {env as host} from 'node:process';
import {copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';

const dir = fileURLToPath(new URL('.', import.meta.url));
const state = join(dir, '..', '.local', 'blood');
mkdirSync(state, {recursive: true});
const work = mkdtempSync(join(state, 'package-'));
const env = {
  PATH: host.PATH, HOME: host.HOME,
  BLOOD_WASM_LD: host.BLOOD_WASM_LD,
  TMPDIR: state,
  XDG_CACHE_HOME: join(state, 'cache'),
  CLANG_MODULE_CACHE_PATH: join(state, 'clang'),
  BLOOD_PKG_CACHE: join(state, 'pkgs'),
  BLOOD_NO_VERDICT_CACHE: '1',
  BLOOD_TOOLCHAIN_AUTO: '0'
};
mkdirSync(env.XDG_CACHE_HOME, {recursive: true});
const options = {cwd: work, env, stdio: 'inherit'};
const blood = (...args) => execFileSync('blood', args, options);
try {
  execFileSync('git', ['init', '--quiet'], options);
  for (const name of ['package.blood', 'package.lock', 'lift.blood', 'lift_tests.blood']) {
    copyFileSync(join(dir, name), join(work, name));
  }
  if (process.argv.includes('--fetch')) blood('pkg', 'fetch');
  env.BLOOD_OFFLINE = '1';
  blood('check');
  if (!readFileSync(join(dir, 'package.lock')).equals(readFileSync(join(work, 'package.lock')))) {
    throw Error('Blood dependency lock changed during the build.');
  }
  blood('lint', '--frozen');
  blood('test', '--frozen', '--engine', 'native', '--release');
  blood('build', 'lift', '--frozen', '--target', 'wasm32-unknown-unknown',
    '--emit', 'cdylib', '--release', '--opt', 'z', '-o', 'lift.wasm');
  if (!readFileSync(join(dir, 'lift.wasm')).equals(readFileSync(join(work, 'lift.wasm')))) {
    throw Error('Release differs from lift.wasm. Compare the toolchains and inspect the output before updating.');
  }
  console.log('Blood release matches lift.wasm byte for byte.');
} finally {
  rmSync(work, {recursive: true, force: true});
}
