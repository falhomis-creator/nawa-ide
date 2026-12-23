// Nawa Claude Sync — نافذة الإضافة. زر واحد: يقرأ التبويب النشط (activeTab) ثم يسلّم الحمولة لعامل الخدمة ليرسلها محلياً.
'use strict';
const $ = id => document.getElementById(id);
const ERRORS = {
  'not-claude': 'افتح محادثة في claude.ai ثم اضغط الزر.',
  'no-messages': 'لم أجد رسائل في هذه الصفحة. انتظر اكتمال تحميل المحادثة، أو استعمل التصدير الرسمي.',
  'nothing-found': 'لم أجد محادثة ولا صفحة ذاكرة هنا. افتح محادثة (claude.ai/chat/…) أو نافذة الذاكرة.',
  'no-token': 'لا رمز مزامنة. افتح الخيارات وضع الرمز من Nawa (Mirror ← ⋯ ← إضافة المتصفح).',
  'bad-port': 'المنفذ في الخيارات غير صالح.',
  'unreachable': 'تعذّر الوصول إلى Nawa على 127.0.0.1. هل اللوحة تعمل وهل المنفذ صحيح؟',
};
const HTTP = { 401: 'الرمز مرفوض. انسخ الرمز الحالي من Nawa إلى الخيارات.', 403: 'رفضت Nawa الطلب (المصدر غير مسموح).', 413: 'الصفحة أكبر من حد الحمولة.' };
const say = t => { $('status').textContent = t; };

function done(r) {
  if (!r) return say(ERRORS.unreachable);
  if (r.error) return say(ERRORS[r.error] || r.error);
  if (!r.ok) return say(HTTP[r.status] || ((r.body && r.body.detail) || ('HTTP ' + r.status)));
  const b = r.body || {};
  const what = b.kind === 'memory' ? 'الذاكرة' : b.kind === 'project' ? 'المشروع' : 'المحادثة';
  const how = { new: 'أُضيفت', updated: 'حُدّثت', unchanged: 'لا جديد', skipped: 'تُركت' }[b.status] || b.status || 'تم';
  say(what + ': ' + how + (b.messages ? ' (' + b.messages + ' رسالة)' : '') + (b.reason ? ' — ' + b.reason : ''));
}

$('options').addEventListener('click', ev => { ev.preventDefault(); chrome.runtime.openOptionsPage(); });
$('sync').addEventListener('click', async () => {
  $('sync').disabled = true;
  say('يقرأ الصفحة…');
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    let host = '';
    try { host = new URL(tab.url || '').hostname; } catch (err) { host = ''; }
    if (host !== 'claude.ai') { done({ error: 'not-claude' }); return; }
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['content.js'] });
    const payload = res && res.result;
    if (!payload || payload.error) { done({ error: (payload && payload.error) || 'nothing-found' }); return; }
    say('يرسل إلى Nawa…');
    done(await chrome.runtime.sendMessage({ type: 'nawa-sync', payload }));
  } catch (err) {
    say('تعذّرت قراءة الصفحة: ' + (err && err.message ? err.message : err));
  } finally {
    $('sync').disabled = false;
  }
});
