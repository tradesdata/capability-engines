'use strict';
/** @param {string} id */
function element(id) {
  const node = document.getElementById(id);
  if (!node) throw Error('Missing element ' + id);
  return node;
}
const copy = element('copy');
const command = element('cmd');
copy.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(command.textContent ?? '');
    copy.textContent = 'Copied ✓';
  } catch {
    const range = document.createRange();
    range.selectNodeContents(command);
    const selection = window.getSelection();
    if (!selection) return;
    selection.removeAllRanges();
    selection.addRange(range);
    copy.textContent = 'Ctrl/Cmd + C';
  }
});
// Keep the build-time evidence visible if offline or while the CDN switches releases.
fetch('benchmarks.json', {cache: 'no-cache'}).then(response => response.json()).then(data => {
  if (data.revision !== '3946e2c20919e8c1853b871e9b664a026abe88384fbd4377b6379ccee3a3fefc') return;
  const count = Object.values(data.engines).filter(record => record.status === 'verified_lift').length;
  element('proof').textContent = count + ' public wins / ' + Object.keys(data.engines).length + ' engines ↗';
}).catch(() => {});
