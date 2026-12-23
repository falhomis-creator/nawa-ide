// Nawa Claude Sync — عامل الخدمة. لا يعمل من تلقاء نفسه: لا منبّهات ولا استطلاع ولا مستمع تنقّل.
// يستيقظ لرسالة واحدة من نافذة الإضافة (بعد ضغطة المالك) ويرسل الحمولة إلى لوحة Nawa على العنوان المحلي وحده.
'use strict';
const LOCAL = 'http://127.0.0.1:';            // العنوان الوحيد الذي تتصل به الإضافة؛ المنفذ من صفحة الخيارات
const SYNC_PATH = '/api/sync/claude';
const DEFAULTS = { port: 4321, token: '' };

async function send(payload) {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  const port = Number(cfg.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) return { ok: false, error: 'bad-port' };
  if (!cfg.token) return { ok: false, error: 'no-token' };
  let resp;
  try {
    resp = await fetch(LOCAL + port + SYNC_PATH, {
      method: 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer',
      headers: { 'Content-Type': 'application/json', 'X-Nawa-Sync-Token': cfg.token }, body: JSON.stringify(payload) });
  } catch (err) {
    return { ok: false, error: 'unreachable' };
  }
  let body = {};
  try { body = await resp.json(); } catch (err) { body = {}; }
  return { ok: resp.ok, status: resp.status, body };
}

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (!msg || msg.type !== 'nawa-sync' || sender.id !== chrome.runtime.id) return false;
  send(msg.payload).then(respond, () => respond({ ok: false, error: 'unreachable' }));
  return true;                                // الرد غير متزامن
});
