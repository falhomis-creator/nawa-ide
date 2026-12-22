// الحسابات والنماذج — نافذة إدارة موحّدة لكل المزوّدين (يخدمها providers/routes.py على /providers-ui.js).
// تعتمد على أدوات الصفحة: api و esc و toast. المفاتيح تُرسل ولا تعود أبداً: يُعرض آخر أربعة أحرف فقط.
(function () {
  'use strict';
  const S = { data: null, edit: null, busy: {}, onChange: null, preset: 'openrouter' };
  const e = v => esc(v == null ? '' : v);
  const ref = a => '/api/providers/accounts/' + encodeURIComponent(a);
  const GROUPS = [['cli', 'Claude CLI'], ['api', 'Anthropic API'], ['openai', 'متوافق مع OpenAI'], ['gemini', 'Google Gemini']];

  const style = document.createElement('style');
  style.textContent = '#provView .pvRow{display:flex;align-items:center;gap:10px;padding:9px 12px;border-top:1px solid var(--border)}#provView .pvRow:first-child{border-top:0}' +
    '#provView .pvDot{width:8px;height:8px;border-radius:99px;flex:none;background:var(--text-3)}#provView .pvDot.ok{background:var(--ok)}#provView .pvDot.bad{background:var(--err)}#provView .pvDot.off{background:transparent;border:1px solid var(--text-3)}' +
    '#provView .pvAct{font-size:12px;color:var(--text-2);padding:3px 8px;border-radius:6px}#provView .pvAct:hover,#provView .pvAct:focus-visible{background:var(--surface);color:var(--text)}#provView .pvAct[disabled]{opacity:.5}' +
    '#provView .pvBox{border:1px solid var(--border);border-radius:10px;overflow:hidden;background:var(--card)}#provView label>span{display:block;font-size:12px;color:var(--text-2);margin-bottom:4px}' +
    '#provView .pvGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}';
  document.head.appendChild(style);
  const root = document.createElement('div');
  root.id = 'provView';
  root.className = 'hidden fixed inset-0 flex items-center justify-center p-4 text-slate-200';
  root.style.cssText = 'z-index:60;background:var(--overlay)';
  root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-label', 'الحسابات والنماذج');
  document.body.appendChild(root);

  const presetOf = id => S.data.presets.find(p => p.id === id) || {};
  function status(a) {
    const k = a.last_check;
    if (!a.enabled && a.provider !== 'cli') return ['off', 'معطّل'];
    if (!a.ready) return ['off', 'بلا مفتاح'];
    if (!k) return ['', a.provider === 'cli' ? 'يُفحص من صفحة «الحسابات (المحركات)»' : 'لم يُفحص بعد'];
    if (!k.ok) return ['bad', k.error || 'فشل الفحص'];
    return ['ok', a.provider === 'cli' ? 'يعمل' : (k.models || 0) + ' موديل' + (k.key_verified ? '' : a.key_set ? ' · المفتاح لم يُتحقَّق منه' : '')];
  }
  function rowHtml(a) {
    const [dot, text] = status(a), mine = a.managed_by === 'providers', busy = S.busy[a.ref];
    let host = ''; try { host = a.base_url ? new URL(a.base_url).host : ''; } catch (err) { /* */ }
    return '<div class="pvRow"><span class="pvDot ' + dot + '"></span><div class="min-w-0 flex-1"><div class="text-sm text-slate-100 truncate"><bdi>' + e(a.label) + '</bdi></div>' +
      '<div class="text-xs truncate" style="color:' + (dot === 'bad' ? 'var(--err)' : 'var(--text-3)') + '" title="' + e(text) + '">' + (host ? '<span class="mono" dir="ltr">' + e(host) + '</span> · ' : '') +
      (a.key_hint ? '<span class="mono" dir="ltr">' + e(a.key_hint) + '</span> · ' : '') + '<span dir="auto">' + e(busy ? 'جارٍ الفحص…' : text) + '</span></div></div>' +
      (a.provider !== 'cli' && a.ready ? '<button class="pvAct" data-act="check" data-ref="' + e(a.ref) + '"' + (busy ? ' disabled' : '') + '>فحص</button>' : '') +
      (mine ? '<button class="pvAct" data-act="edit" data-ref="' + e(a.ref) + '">تعديل</button><button class="pvAct" data-act="del" data-ref="' + e(a.ref) + '">حذف</button>' : '') +
      '</div>' + (S.edit === a.ref ? editHtml(a) : '');
  }
  function editHtml(a) {
    const p = presetOf(a.preset);
    return '<form id="pvEdit" class="p-3 space-y-3" style="border-top:1px solid var(--border);background:var(--sunken)"><div class="pvGrid">' +
      '<label><span>الاسم</span><input name="label" class="field text-sm" dir="auto" maxlength="60" value="' + e(a.label) + '"></label>' +
      '<label><span>الموديل الافتراضي</span><input name="default_model" class="field text-sm mono" dir="ltr" list="pvModels" autocomplete="off" value="' + e(a.default_model) + '"></label>' +
      (p.editable_url ? '<label><span>Base URL</span><input name="base_url" class="field text-sm mono" dir="ltr" value="' + e(a.base_url) + '"></label>' : '') +
      '<label><span>مفتاح جديد (اتركه فارغاً لإبقاء الحالي)</span><input name="key" type="password" autocomplete="off" class="field text-sm mono" dir="ltr" placeholder="' + e(a.key_hint || '') + '"></label>' +
      '<label><span>الأولوية عند التبديل التلقائي (الأصغر أولاً)</span><input name="priority" type="number" lang="en" min="0" max="999" class="field text-sm mono" dir="ltr" value="' + a.priority + '"></label>' +
      // 003 T6: واجهة OpenAI لكل حساب — Responses تجمع التفكير والأدوات في نماذج التفكير الحديثة؛ Chat Completions لكل المتوافقين
      (a.provider === 'openai' ? '<label title="تلقائي: Responses لحساب OpenAI نفسها، و Chat Completions لكل مزوّد متوافق آخر"><span>واجهة الطلب</span><select name="api" class="field text-sm">' +
        [['auto', 'تلقائي (' + (p.api === 'responses' ? 'Responses' : 'Chat Completions') + ')'], ['chat', 'Chat Completions'], ['responses', 'Responses']]
          .map(o => '<option value="' + o[0] + '"' + ((a.api || 'auto') === o[0] ? ' selected' : '') + '>' + o[1] + '</option>').join('') + '</select></label>' : '') +
      '</div><datalist id="pvModels"></datalist>' +
      '<div class="flex items-center gap-4 flex-wrap"><label class="flex items-center gap-2 text-sm"><input name="enabled" type="checkbox"' + (a.enabled ? ' checked' : '') + '> مفعّل</label>' +
      // B-5: نماذج تكتب تفكيرها داخل <think> في بداية النص (DeepSeek، Qwen، محلية…) — يُفصل إلى كتلة تفكير مطويّة
      (a.provider === 'openai' ? '<label class="flex items-center gap-2 text-sm" title="auto: وسم <think> في بداية الرد يُعرض ككتلة تفكير مطويّة ولا يُعاد إرساله للنموذج. أطفئه إن كان النموذج يكتب الوسم كنص عادي">' +
        '<input name="think_tags" type="checkbox"' + (a.think_tags === 'off' ? '' : ' checked') + '> فصل <span class="mono" dir="ltr">&lt;think&gt;</span> ككتلة تفكير</label>' : '') +
      '<button type="submit" class="btn text-slate-950 text-xs ms-auto" style="background:var(--accent);color:var(--accent-ink)">حفظ</button><button type="button" class="pvAct" data-act="cancel">إلغاء</button></div></form>';
  }
  function addHtml() {
    const p = presetOf(S.preset);
    return '<form id="pvAdd" class="pvBox p-3 space-y-3"><div class="text-sm font-semibold text-slate-100">إضافة حساب</div><div class="pvGrid">' +
      '<label><span>المزوّد</span><select name="preset" class="field text-sm">' + S.data.presets.map(x => '<option value="' + x.id + '"' + (x.id === S.preset ? ' selected' : '') + '>' + e(x.label) + '</option>').join('') + '</select></label>' +
      '<label><span>الاسم (اختياري)</span><input name="label" class="field text-sm" dir="auto" maxlength="60" placeholder="' + e(p.label) + '"></label>' +
      (p.editable_url ? '<label><span>Base URL</span><input name="base_url" class="field text-sm mono" dir="ltr" placeholder="https://host/v1" value="' + e(p.base_url) + '"></label>' : '') +
      '<label><span>' + (p.key_optional ? 'المفتاح (إن لزم)' : 'المفتاح') + '</span><input name="key" type="password" autocomplete="off" class="field text-sm mono" dir="ltr"></label></div>' +
      '<div class="flex items-center gap-3"><span class="text-xs text-slate-500 flex-1" dir="auto">' + e(p.hint || '') + '</span>' +
      '<button type="submit" class="btn text-slate-950 text-xs" style="background:var(--accent);color:var(--accent-ink)">إضافة وفحص</button></div></form>';
  }
  function paint() {
    const accs = S.data.accounts, keep = root.querySelector('.pvScroll'), top = keep ? keep.scrollTop : 0;
    root.innerHTML = '<div class="rounded-xl border border-slate-700 bg-slate-900 w-full flex flex-col" style="max-width:760px;max-height:90vh">' +
      '<div class="px-4 py-3 border-b border-slate-800 flex items-center gap-2"><div class="font-bold text-slate-50">الحسابات والنماذج</div>' +
      '<button class="btn bg-slate-800 hover:bg-slate-700 text-xs ms-auto" data-act="close" aria-label="إغلاق">✕</button></div>' +
      '<div class="pvScroll p-4 overflow-y-auto flex-1 min-h-0 space-y-4">' +
      GROUPS.map(([pv, name]) => { const rows = accs.filter(a => a.provider === pv); return rows.length ? '<section><h3 class="text-xs text-slate-500 mb-1 px-1">' + e(name) + '</h3><div class="pvBox">' + rows.map(rowHtml).join('') + '</div></section>' : ''; }).join('') +
      addHtml() +
      '<p class="text-xs text-slate-500">حسابات Claude CLI تُضاف من صفحة «الحسابات (المحركات)»، ومفتاح Anthropic الأساسي من إعدادات المحادثة. الفحص مجاني: يطلب قائمة النماذج فقط. المفاتيح في <span class="mono" dir="ltr">data/secrets.json</span> على جهازك.</p>' +
      '</div></div>';
    root.querySelector('.pvScroll').scrollTop = top;
    bind();
  }
  async function load() { S.data = await api('GET', '/api/providers'); paint(); }
  async function changed() { await load(); if (S.onChange) S.onChange(); }
  async function check(r) {
    S.busy[r] = true; paint();
    try { const d = await api('POST', ref(r) + '/check'); toast(d.check.ok ? 'الحساب يعمل · ' + d.check.models + ' موديل' : d.check.error, d.check.ok ? 'ok' : 'err'); }
    catch (err) { toast(err.message, 'err'); }
    delete S.busy[r];
    await changed();
  }
  const ACT = {
    close, check,
    cancel: () => { S.edit = null; paint(); },
    edit: async r => {
      S.edit = S.edit === r ? null : r; paint();
      if (!S.edit) return;
      try { const d = await api('GET', ref(r) + '/models'), l = root.querySelector('#pvModels'); if (l) l.innerHTML = d.models.map(m => '<option value="' + e(m.id) + '">').join(''); } catch (err) { /* يُكتب يدوياً */ }
    },
    del: async r => {
      const a = S.data.accounts.find(x => x.ref === r);
      if (!confirm('حذف الحساب «' + a.label + '» ومفتاحه المحفوظ؟ (المحادثات تبقى)')) return;
      try { await api('DELETE', ref(r)); toast('حُذف الحساب', 'ok'); await changed(); } catch (err) { toast(err.message, 'err'); }
    },
  };
  function bind() {
    root.querySelectorAll('[data-act]').forEach(b => b.onclick = () => ACT[b.dataset.act](b.dataset.ref));
    const add = root.querySelector('#pvAdd');
    add.elements.preset.onchange = () => { S.preset = add.elements.preset.value; paint(); root.querySelector('#pvAdd').scrollIntoView({ block: 'nearest' }); };
    add.onsubmit = async ev => {
      ev.preventDefault();
      const body = { preset: S.preset, label: add.elements.label.value.trim(), key: add.elements.key.value.trim() };
      if (add.elements.base_url) body.base_url = add.elements.base_url.value.trim();
      const btn = add.querySelector('[type=submit]'); btn.disabled = true;
      try { const a = await api('POST', '/api/providers/accounts', body); await load(); await check(a.ref); }
      catch (err) { toast(err.message, 'err'); btn.disabled = false; }
    };
    const ed = root.querySelector('#pvEdit');
    if (ed) ed.onsubmit = async ev => {
      ev.preventDefault();
      const f = ed.elements, r = S.edit, body = { label: f.label.value.trim(), default_model: f.default_model.value.trim(), priority: +f.priority.value || 0, enabled: f.enabled.checked };
      if (f.base_url) body.base_url = f.base_url.value.trim();
      if (f.key.value.trim()) body.key = f.key.value.trim();
      if (f.think_tags) body.think_tags = f.think_tags.checked ? 'auto' : 'off';
      if (f.api) body.api = f.api.value;
      try { await api('PATCH', ref(r), body); toast('حُفظ', 'ok'); S.edit = null; await changed(); } catch (err) { toast(err.message, 'err'); }
    };
  }
  async function open(onChange) {
    S.onChange = onChange || null; S.edit = null;
    try { await load(); } catch (err) { toast(err.message, 'err'); return; }
    root.classList.remove('hidden');
  }
  function close() { root.classList.add('hidden'); root.innerHTML = ''; }
  root.addEventListener('mousedown', ev => { if (ev.target === root) close(); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !root.classList.contains('hidden')) { ev.stopPropagation(); close(); } }, true);
  const btn = document.getElementById('btnProviders');
  if (btn) btn.onclick = () => open();
  window.HubProviders = { open };
})();
