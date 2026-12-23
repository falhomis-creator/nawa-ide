// Nawa Claude Sync — صفحة الخيارات: المنفذ والرمز في تخزين الإضافة المحلي (chrome.storage.local)، ولا يغادران الجهاز.
'use strict';
const $ = id => document.getElementById(id);
const DEFAULTS = { port: 4321, token: '' };
const say = t => { $('status').textContent = t; };

function read() {
  const port = Number($('port').value || DEFAULTS.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) { say('المنفذ: رقم بين 1 و 65535.'); return null; }
  return { port, token: $('token').value.trim() };
}
async function save() {
  const cfg = read();
  if (!cfg) return false;
  await chrome.storage.local.set(cfg);
  say('حُفظت الخيارات.');
  return true;
}

chrome.storage.local.get(DEFAULTS).then(cfg => { $('port').value = cfg.port; $('token').value = cfg.token; });
$('save').addEventListener('click', save);
$('test').addEventListener('click', async () => {
  if (!(await save())) return;
  say('يختبر…');
  const r = await chrome.runtime.sendMessage({ type: 'nawa-sync', payload: { kind: 'ping' } });
  if (r && r.ok && r.body && r.body.app === 'nawa') say('الاتصال يعمل: Nawa قبلت الرمز.');
  else if (r && r.status === 401) say('Nawa تعمل لكنها رفضت الرمز. انسخ الرمز الحالي من اللوحة.');
  else if (r && r.error === 'no-token') say('ضع رمز المزامنة أولاً.');
  else say('تعذّر الوصول إلى Nawa على هذا المنفذ. هل اللوحة تعمل؟');
});
