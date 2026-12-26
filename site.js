'use strict';
const release = {"commands":{"cli":"python3 -m venv .ce-0.6.0 && .ce-0.6.0/bin/python -Im pip install -q --disable-pip-version-check --no-index --no-deps --require-hashes 'https://github.com/tradesdata/capability-engines/releases/download/v0.6.0/capability_engines-0.6.0-py3-none-any.whl#sha256=c0e861ad745fe89ddcaa0dedfc1ba54370e35ae90542b5aa96b41ffa1ece4b14' && .ce-0.6.0/bin/capability-engines onboard","desk":"python3 -m venv .ce-0.6.0 && .ce-0.6.0/bin/python -Im pip install -q --disable-pip-version-check --no-index --no-deps --require-hashes 'https://github.com/tradesdata/capability-engines/releases/download/v0.6.0/capability_engines-0.6.0-py3-none-any.whl#sha256=c0e861ad745fe89ddcaa0dedfc1ba54370e35ae90542b5aa96b41ffa1ece4b14' && .ce-0.6.0/bin/capability-engines desk --open","mcp":"python3 -m venv .ce-0.6.0 && .ce-0.6.0/bin/python -Im pip install -q --disable-pip-version-check --no-index --no-deps --require-hashes 'https://github.com/tradesdata/capability-engines/releases/download/v0.6.0/capability_engines-0.6.0-py3-none-any.whl#sha256=c0e861ad745fe89ddcaa0dedfc1ba54370e35ae90542b5aa96b41ffa1ece4b14' && .ce-0.6.0/bin/capability-engines mcp --project ."},"examples":{"tie":{"baseline":10,"candidate":10,"cases":10,"lift_bps":0,"offer_micros":0,"paid_micros":0,"status":"evicted"},"win":{"baseline":2,"candidate":10,"cases":10,"lift_bps":8000,"offer_micros":100000,"paid_micros":0,"status":"verified_lift"}}};
const el = id => document.getElementById(id);
let launch = 'desk';
const help = {
  desk: 'Run this in a fresh directory. A single-use page opens on loopback. Paste any note or log there for a private comparison.',
  cli: 'Run this in a fresh directory. Paste a note or log in your terminal, then press Ctrl-D on a new line. You can also pipe in a file.',
  mcp: 'Install and start a stdio server for this directory. In your agent, use the installed executable with the same arguments. Call onboard with one text field.'
};
function choose(attribute, value) {
  document.querySelectorAll('[data-' + attribute + ']').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset[attribute] === value));
  });
}
function command() {
  choose('launch', launch);
  el('cmd').textContent = release.commands[launch] + (el('control').checked ? ' --baseline ./baseline.py' : '');
  el('explain').textContent = help[launch] + (el('control').checked ? ' Put a trusted Python control named baseline.py in this directory first.' : '');
  el('feedback').textContent = '';
  el('configs').hidden = launch !== 'mcp';
  el('copy').textContent = 'Copy command';
}
function demo(mode) {
  choose('demo', mode);
  const result = release.examples[mode];
  el('old').textContent = result.baseline + ' / ' + result.cases;
  el('new').textContent = result.candidate + ' / ' + result.cases;
  el('oldbar').style.width = 100 * result.baseline / result.cases + '%';
  el('delta').textContent = (result.lift_bps > 0 ? '+' : '') + result.lift_bps / 100 + ' pp lift';
  el('outcome').textContent = result.status === 'evicted' ? 'Tie · Evicted' : 'Verified lift';
  el('offer').textContent = '$' + (result.offer_micros / 1e6).toFixed(2);
}
document.querySelectorAll('[data-demo]').forEach(button => button.addEventListener('click', () => demo(button.dataset.demo)));
document.querySelectorAll('[data-launch]').forEach(button => button.addEventListener('click', () => {
  launch = button.dataset.launch;
  command();
}));
el('control').addEventListener('change', command);
el('copy').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(el('cmd').textContent);
    el('copy').textContent = 'Copied ✓';
    el('feedback').textContent = 'Paste into a terminal in a fresh directory.';
  } catch {
    const range = document.createRange();
    range.selectNodeContents(el('cmd'));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    el('feedback').textContent = 'Command selected. Press Ctrl-C or Cmd-C to copy.';
  }
});
command();
demo('tie');
