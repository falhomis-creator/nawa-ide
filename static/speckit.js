// بطاقة Progress (Spec-Kit) — window.HubSpecKit (يخدمها agent/routes.py على /speckit-ui.js).
// تُرسم داخل ‎#skPanel‎ في عمود المحادثة الأوسط، و chat.js يناديها عبر الجسر: init(bridge) · conversation(conv) · event(ev).
// اللوحة تقرأ المواصفات من ‎/api/speckit/*‎ ولا تكتب إلا بتأكيد المالك: تشغيل مهمة بنقرة (الحساب والموديل الحاليان)،
// تعليم البنود (OD-002.9: النموذج يقترح والمالك يؤكد) والتحقق (OD-002.10: الأمر من tasks.md وحده، عبر بوابات الأوامر).
(function () {
  'use strict';
  let B = null;
  const K = { loaded: false, loading: false, roots: [], root: '', specs: [], spec: '', data: null, task: '', sel: {}, verify: {}, vbusy: null,
              busy: false, note: null, proposal: null, undo: null, running: '', seq: 0 };
  const e = v => B.e(v == null ? '' : v);
  const LS = { get: () => { try { return JSON.parse(localStorage.getItem('nawa.sk') || '{}') || {}; } catch (err) { return {}; } },
               set: () => { try { localStorage.setItem('nawa.sk', JSON.stringify({ root: K.root, spec: K.spec, task: K.task })); } catch (err) { /* */ } } };
  const host = () => B.el('skPanel');
  const q = id => host().querySelector('#' + id);

  // نداء يحتفظ بجسم الخطأ: ‎/api/speckit/verify‎ يعيد 409 مع ‎{needs_confirm, reason, command}‎
  async function call(method, url, body) {
    let r, data = null;
    try {
      r = await fetch(url, { method, headers: Object.assign({ 'X-Claude-Hub': '1' }, body ? { 'Content-Type': 'application/json' } : {}), body: body ? JSON.stringify(body) : undefined });
    } catch (err) { return { ok: false, status: 0, data: null, error: 'تعذّر الاتصال' }; }
    try { data = await r.json(); } catch (err) { /* لا جسم */ }
    const d = data && data.detail;
    return { ok: r.ok, status: r.status, data, error: r.ok ? '' : (typeof d === 'string' ? d : d && d.reason ? d.reason : 'HTTP ' + r.status) };
  }
  const qs = o => Object.keys(o).map(k => k + '=' + encodeURIComponent(o[k])).join('&');
  const norm = p => String(p || '').replace(/[\\/]+$/, '');
  const curTask = () => (K.data ? K.data.tasks.find(t => taskRef(t) === K.task) : null) || null;
  const taskRef = t => (t.duplicate ? t.key + '@' + t.line : t.key);
  const taskLabel = t => (t.kind === 'section' ? t.title : (t.lang === 'ar' ? 'المهمة ' + t.key.replace(/^task-|^phase-/, '') : t.kind[0].toUpperCase() + t.kind.slice(1) + ' ' + t.key.replace(/^task-|^phase-/, '')) + ' — ' + t.title);
  const runnable = t => !!t && t.kind !== 'section' && t.items.some(i => !i.done);
  const readOnly = () => !!(K.data && K.data.handoff_running);
  // المجلد يجب أن يكون في «المجلدات المحفوظة» ليعمل عليه الوكيل (B-9)
  function folderSaved() {
    const folders = ((B.state().cfg || {}).api_tools || {}).folders || [], r = norm(K.root);
    return folders.some(f => norm(f.path) === r || norm(f.local) === r);
  }

  // ── التحميل ──────────────────────────────────────────────────────────────────────────────────────
  async function loadRoots() {
    if (K.loading) return;
    K.loading = true; paint();
    const r = await call('GET', '/api/speckit/roots');
    K.loading = false; K.loaded = true;
    if (!r.ok) { K.roots = []; K.note = { kind: 'err', text: r.error }; paint(); return; }
    K.roots = (r.data.roots || []).filter(x => x.exists);
    const saved = LS.get(), withSpecs = K.roots.filter(x => x.has_specs);
    const want = K.root || saved.root;
    K.root = (K.roots.find(x => x.root === want) || withSpecs[0] || K.roots[0] || {}).root || '';
    if (!K.spec) K.spec = saved.spec || '';
    if (!K.task) K.task = saved.task || '';
    await loadSpecs();
    const info = lastInfo(B.state().conv);          // المحادثة المفتوحة شُغّلت من اللوحة؟ انتقل إلى مهمتها
    if (info) adopt(info);
  }
  async function loadSpecs() {
    K.specs = []; K.data = null; K.note = null;
    if (!K.root) { paint(); return; }
    const seq = ++K.seq;
    K.loading = true; paint();
    const r = await call('GET', '/api/speckit/specs?' + qs({ root: K.root }));
    if (seq !== K.seq) return;
    K.loading = false;
    if (!r.ok) { K.note = { kind: 'err', text: r.error }; paint(); return; }
    K.specs = r.data.specs || [];
    // الافتراضي: المحفوظة، وإلا أول مواصفة فيها بند غير منجز، وإلا الأخيرة
    const open = K.specs.filter(s => s.progress && s.progress.done < s.progress.total);
    K.spec = (K.specs.find(s => s.dir === K.spec) || open[0] || K.specs[K.specs.length - 1] || {}).dir || '';
    await loadSpec();
  }
  async function loadSpec(keepSel) {
    K.data = null; K.verify = {}; if (!keepSel) { K.sel = {}; K.proposal = null; }
    if (!K.spec) { paint(); return; }
    const seq = ++K.seq;
    const r = await call('GET', '/api/speckit/spec?' + qs({ root: K.root, spec: K.spec }));
    if (seq !== K.seq) return;
    if (!r.ok) { K.note = { kind: r.status === 404 ? 'info' : 'err', text: r.error }; paint(); return; }
    K.data = r.data; K.note = null;
    const tasks = K.data.tasks || [];
    if (!tasks.some(t => taskRef(t) === K.task)) {
      const nx = K.data.next && tasks.find(t => t.key === K.data.next.key && t.line === K.data.next.line);
      K.task = nx ? taskRef(nx) : tasks.length ? taskRef(tasks[0]) : '';
    }
    LS.set(); paint();
  }

  // ── الرسم ────────────────────────────────────────────────────────────────────────────────────────
  function paint() {
    if (!B) return;
    const h = host(), d = K.data, t = curTask(), ro = readOnly();
    const head = '<div class="nwH flex items-center"><span>Progress</span><span class="skSub">Spec-Kit</span>' +
      '<button id="skReload" class="chQuiet ms-auto" title="تحديث من القرص" aria-label="تحديث">↻</button></div>';
    if (!K.loaded) { h.innerHTML = head + '<div class="nwNote">' + (K.loading ? 'يُحمَّل…' : 'افتح البطاقة لعرض المواصفات والمهام.') + '</div>'; bind(); return; }
    const opt = (v, cur, label) => '<option value="' + e(v) + '"' + (v === cur ? ' selected' : '') + '>' + e(label) + '</option>';
    const rootSel = '<select id="skRoot" class="skSel" aria-label="المشروع" title="' + e(K.root) + '">' + (K.roots.length ? K.roots.map(r =>
      opt(r.root, K.root, (r.label || r.root.split(/[\\/]/).filter(Boolean).pop() || r.root) + (r.has_specs ? '' : ' — بلا specs') + (r.handoff_running ? ' · handoff' : ''))).join('')
      : '<option value="">لا مشاريع ولا مجلدات محفوظة</option>') + '</select>';
    const specSel = K.specs.length ? '<select id="skSpec" class="skSel" aria-label="المواصفة">' + K.specs.map(s =>
      opt(s.dir, K.spec, s.id + (s.progress ? ' · ' + s.progress.done + '/' + s.progress.total : ''))).join('') + '</select>' : '';
    const note = K.note ? '<div class="skNote ' + K.note.kind + '" dir="auto">' + e(K.note.text) + '</div>' : '';
    let body = '';
    if (K.loading && !d) body = '<div class="nwNote">يُحمَّل…</div>';
    else if (!K.specs.length) body = K.root ? '<div class="nwNote">لا مواصفات Spec-Kit في هذا المجلد (‎specs/NNN-slug/‎ حتى ثلاثة مستويات).</div>' : '';
    else if (d) {
      const p = d.progress || { done: 0, total: 0 }, pct = p.total ? Math.round(100 * p.done / p.total) : 0;
      const first = t && t.items.find(i => !i.done), nsel = Object.keys(K.sel).length;
      body = '<div class="skProg" title="' + e(d.dir) + '"><div class="skBar"><i style="width:' + pct + '%"></i></div><span dir="ltr">' + p.done + ' / ' + p.total + '</span></div>' +
        '<div class="skDocs" dir="ltr">' + ['spec', 'plan', 'tasks'].map(n => '<button class="skDoc" data-doc="' + n + '">' + n + '.md</button>').join('') + '</div>' +
        (d.tasks.length ? '<select id="skTask" class="skSel" aria-label="المهمة">' + d.tasks.map(x => opt(taskRef(x), K.task, (x.done === x.total && x.total ? '✓ ' : '') + taskLabel(x) + ' (' + x.done + '/' + x.total + ')')).join('') + '</select>'
          : '<div class="nwNote">لا مهام قابلة للقراءة في tasks.md.</div>') +
        (ro ? '<div class="skNote warn" dir="auto">حلقة handoff تعمل على هذا المشروع الآن: اللوحة للقراءة فقط حتى تتوقف.</div>' : '') +
        (K.proposal ? '<div class="skNote info" dir="auto">اقترح النموذج إنجاز: <span class="mono" dir="ltr">' + e(K.proposal.join(' ')) + '</span> — راجعها ثم أكّد التعليم.</div>' : '') +
        (t ? '<ol class="skTl">' + t.items.map(i => {
            const want = Object.prototype.hasOwnProperty.call(K.sel, i.line) ? K.sel[i.line] : null, active = first && i.line === first.line;
            return '<li class="skIt' + (i.done ? ' done' : '') + (active ? ' active' : '') + (want != null ? ' sel' : '') + (active && K.running === K.task ? ' run' : '') + '">' +
              '<button class="skDot" data-line="' + i.line + '" aria-pressed="' + (want != null) + '"' + (ro ? ' disabled' : '') +
                ' title="' + (want != null ? 'إلغاء الاختيار' : i.done ? 'اختر لإلغاء تعليمه' : 'اختر لتعليمه منجزاً') + '" aria-label="' + e(i.ref || i.id || 'بند') + '"></button>' +
              '<div class="min-w-0"><span class="skId mono" dir="ltr">' + e(i.ref || i.id || '') + '</span>' + (want != null ? '<span class="skWant">' + (want ? 'يُعلَّم ✓' : 'يُلغى تعليمه') + '</span>' : '') +
              '<div class="skTx" dir="auto" title="' + e(i.text) + '">' + e(i.text) + '</div></div></li>';
          }).join('') + '</ol>' : '') +
        (nsel ? '<div class="skActs"><button id="skMark" class="skPrimary"' + (K.busy || ro ? ' disabled' : '') + '>تأكيد تعليم ' + nsel + ' بند</button><button id="skUnsel" class="chQuiet">إلغاء</button></div>' : '') +
        (K.undo ? '<div class="skNote ok" dir="auto">' + e(K.undo.text) + ' <button id="skUndo" class="chQuiet">تراجع</button></div>' : '') +
        (t && !nsel ? '<div class="skActs"><button id="skRun" class="skPrimary"' + (K.busy || ro || !runnable(t) ? ' disabled' : '') +
            ' title="' + (runnable(t) ? 'دور Agent جديد بالحساب والموديل الحاليين؛ نقطة استرجاع قبل أول تعديل، و tasks.md محمي من النموذج' : t.kind === 'section' ? 'قسم عام لا يُشغَّل كمهمة' : 'كل بنود المهمة منجزة') + '">▶ تشغيل المهمة</button>' +
            '<button id="skCtx" class="chQuiet" title="السياق الذي يُرسل للنموذج مع هذه المهمة">معاينة السياق</button></div>' : '') +
        (!folderSaved() && K.root ? '<div class="skNote info" dir="auto">مجلد هذا المشروع ليس في المجلدات المحفوظة، والوكيل لا يعمل إلا في مجلد محفوظ. <button id="skAddFolder" class="chQuiet">إضافة المجلد</button></div>' : '') +
        (t && t.verify && t.verify.length ? '<div class="skVf"><div class="skVfH">التحقق</div>' + t.verify.map((cmd, i) => {
            const r = K.verify[K.task + ':' + i], busy = K.vbusy === K.task + ':' + i;
            return '<div class="skVfRow"><button class="chQuiet" data-v="' + i + '"' + (K.vbusy || ro ? ' disabled' : '') + '>' + (busy ? 'يعمل…' : 'تحقق') + '</button>' +
              '<code class="mono truncate" dir="ltr" title="' + e(cmd) + '">' + e(cmd) + '</code>' +
              (r ? '<button class="skRes ' + (r.ok ? 'ok' : 'bad') + '" data-out="' + i + '" title="عرض المخرج">' + (r.ok ? '✓' : '✗') + (r.exit_code != null ? ' ' + r.exit_code : '') + '</button>' : '') + '</div>';
          }).join('') + '</div>' : '') +
        (d.warnings && d.warnings.length ? '<details class="skWarn"><summary>' + d.warnings.length + ' تنبيه في tasks.md</summary>' +
          d.warnings.slice(0, 20).map(w => '<div dir="auto">' + e(typeof w === 'string' ? w : (w.message || '') + (w.line ? ' (سطر ' + w.line + ')' : '')) + '</div>').join('') + '</details>' : '');
    }
    h.innerHTML = head + rootSel + specSel + note + body;
    bind();
  }
  function bind() {
    const on = (id, ev, fn) => { const n = q(id); if (n) n[ev] = fn; };
    on('skReload', 'onclick', () => { K.loaded ? loadSpecs() : loadRoots(); });
    on('skRoot', 'onchange', ev => { K.root = ev.target.value; K.spec = ''; K.task = ''; loadSpecs(); });
    on('skSpec', 'onchange', ev => { K.spec = ev.target.value; K.task = ''; loadSpec(); });
    on('skTask', 'onchange', ev => { K.task = ev.target.value; K.sel = {}; K.proposal = null; LS.set(); paint(); });
    on('skRun', 'onclick', run); on('skCtx', 'onclick', preview); on('skMark', 'onclick', mark); on('skUndo', 'onclick', undo);
    on('skUnsel', 'onclick', () => { K.sel = {}; K.proposal = null; paint(); });
    on('skAddFolder', 'onclick', addFolder);
    host().querySelectorAll('.skDot').forEach(b => b.onclick = () => {
      const line = +b.dataset.line, it = curTask().items.find(i => i.line === line);
      if (Object.prototype.hasOwnProperty.call(K.sel, line)) delete K.sel[line]; else K.sel[line] = !it.done;
      paint();
    });
    host().querySelectorAll('[data-doc]').forEach(b => b.onclick = () => doc(b.dataset.doc));
    host().querySelectorAll('[data-v]').forEach(b => b.onclick = () => verify(+b.dataset.v, false));
    host().querySelectorAll('[data-out]').forEach(b => b.onclick = () => output(+b.dataset.out));
  }

  // ── الأفعال ──────────────────────────────────────────────────────────────────────────────────────
  const ref = () => ({ root: K.root, spec: K.spec, task: K.task });
  async function doc(name) {
    const r = await call('GET', '/api/speckit/doc?' + qs({ root: K.root, spec: K.spec, name }));
    if (!r.ok) { B.toast(r.error, r.status === 404 ? 'info' : 'err'); return; }
    const md = window.HubBlocks ? window.HubBlocks.md(r.data.text) : '<pre>' + e(r.data.text) + '</pre>';
    B.modal('<span class="mono" dir="ltr">' + e(r.data.path) + '</span>', '<div class="md" dir="auto">' + md + '</div>' +
      (r.data.truncated ? '<div class="nwNote">قُصّ الملف لطوله.</div>' : ''), '', null, true);
  }
  async function preview() {
    const r = await call('POST', '/api/speckit/context', ref());
    if (!r.ok) { B.toast(r.error, 'err'); return; }
    const c = r.data;
    B.modal('سياق المهمة ' + e(c.task.key), '<div class="text-xs mb-2" style="color:var(--text-2)">' + c.chars.toLocaleString() + ' محرفاً من ميزانية ' + c.budget.toLocaleString() +
      (c.truncated ? ' · <span style="color:var(--warn)">قُصّ: ' + e((c.cuts || []).join('، ')) + '</span>' : '') + ' · البنود: <span class="mono" dir="ltr">' + e((c.items || []).join(' ')) + '</span></div>' +
      '<pre class="mono text-xs whitespace-pre-wrap rounded p-3" dir="auto" style="max-height:62vh;overflow:auto;background:var(--sunken);border:1px solid var(--border)">' + e(c.text) + '</pre>', '', null, true);
  }
  // تشغيل المهمة: دور Agent جديد بالحساب والموديل والجهد الحالية؛ Auto من مفتاح سطر الإدخال، وإلا موافقة قبل كل تنفيذ
  async function run() {
    const t = curTask(), turn = B.turn();
    if (!t || K.busy) return;
    if (!turn.model) { B.toast('اختر الموديل أو اكتب اسمه', 'warn'); return; }
    if (B.state().streaming) { B.toast('أوقف التوليد الجاري أو انتظره أولاً', 'warn'); return; }
    K.busy = true; paint();
    const auto = (B.state().ws || {}).permission === 'auto';
    const r = await call('POST', '/api/speckit/run', Object.assign(ref(), { permission: auto ? 'auto' : 'ask', provider: turn.provider, account: turn.account,
      model: turn.model, effort: turn.effort, env: turn.env, project: turn.project }));
    K.busy = false;
    if (!r.ok) { K.note = { kind: 'err', text: r.error }; paint(); return; }
    K.note = null; K.running = K.task; paint();
    await B.openConv(r.data.conversation_uuid);
  }
  async function mark() {
    const t = curTask(), items = Object.keys(K.sel).map(line => { const it = t.items.find(i => i.line === +line); return { line: +line, id: it.id || undefined, done: K.sel[line] }; });
    if (!items.length || K.busy) return;
    K.busy = true; paint();
    const r = await call('POST', '/api/speckit/mark', { root: K.root, spec: K.spec, items, expect_sha: K.data.sha });
    K.busy = false;
    if (!r.ok) { B.toast(r.error, 'err'); if (r.status === 409) await loadSpec(true); else paint(); return; }
    const n = r.data.changed.length;
    K.undo = r.data.checkpoint_id ? { id: r.data.checkpoint_id, text: 'عُلّم ' + n + ' بند في tasks.md.' } : null;
    B.toast(n ? 'عُلّم ' + n + ' بند' : 'لا تغيير: البنود على حالتها', 'ok');
    K.sel = {}; K.proposal = null;
    await loadSpec();
  }
  async function undo() {
    if (!K.undo) return;
    const r = await call('POST', '/api/agent/checkpoints/' + encodeURIComponent(K.undo.id) + '/restore', {});
    if (!r.ok) { B.toast(r.error, 'err'); return; }
    K.undo = null; B.toast('أُعيد tasks.md كما كان قبل التعليم', 'ok');
    await loadSpec();
  }
  async function verify(i, confirmed) {
    const t = curTask(), key = K.task + ':' + i;
    if (!t || K.vbusy) return;
    K.vbusy = key; paint();
    const r = await call('POST', '/api/speckit/verify', Object.assign(ref(), { index: i, command: t.verify[i], env: B.turn().env }, confirmed ? { confirm: true } : {}));
    K.vbusy = null;
    const d = r.data && r.data.detail;
    if (r.status === 409 && d && d.needs_confirm) {
      paint();
      if (confirm('أمر التحقق يحتاج تأكيداً صريحاً (' + d.reason + '):\n\n' + d.command + '\n\nتشغيله؟')) return verify(i, true);
      return;
    }
    if (!r.ok) { B.toast(r.error, 'err'); paint(); return; }
    K.verify[key] = r.data; paint();
    B.toast(r.data.ok ? 'نجح التحقق' : 'فشل التحقق' + (r.data.exit_code != null ? ' (خروج ' + r.data.exit_code + ')' : ''), r.data.ok ? 'ok' : 'err');
    if (!r.data.ok) output(i);
  }
  function output(i) {
    const r = K.verify[K.task + ':' + i]; if (!r) return;
    B.modal((r.ok ? '✓ ' : '✗ ') + 'التحقق', '<div class="mono text-xs mb-2" dir="ltr">$ ' + e(r.command) + '</div>' +
      '<div class="text-xs mb-2" style="color:var(--text-2)" dir="auto">' + e(r.info || '') + (r.clipped ? ' · قُصّ المخرج' : '') + '</div>' +
      '<pre class="mono text-xs whitespace-pre-wrap rounded p-3" dir="ltr" style="max-height:60vh;overflow:auto;background:var(--sunken);border:1px solid var(--border)">' + e(r.output || '(بلا مخرج)') + '</pre>', '', null, true);
  }
  async function addFolder() {
    const folders = (((B.state().cfg || {}).api_tools || {}).folders || []).map(f => f.path);
    try {
      await B.api('PUT', '/api/chat/settings', { api_folders: folders.concat([K.root]) });
      await B.refreshCfg(); B.paintTools(); B.toast('أُضيف المجلد إلى المجلدات المحفوظة', 'ok');
      K.note = null; paint();
    } catch (err) { B.toast(err.message, 'err'); }
  }

  // ── الربط بالمحادثة ──────────────────────────────────────────────────────────────────────────────
  // رد يحمل ‎meta.speckit‎ (دور شُغّل من اللوحة): تنتقل اللوحة إلى مهمته، وتُختار البنود التي اقترح النموذج إنجازها
  function adopt(info) {
    if (!info || !K.loaded || !K.roots.some(r => r.root === info.root)) return;
    const same = K.root === info.root && K.spec === info.spec;
    K.root = info.root; K.spec = info.spec;
    const res = info.result, after = () => {
      const t = K.data && K.data.tasks.find(x => x.key === info.task && (!info.task_line || x.line === info.task_line)) || (K.data && K.data.tasks.find(x => x.key === info.task));
      if (!t) return;
      K.task = taskRef(t); K.sel = {}; K.proposal = null;
      const done = (res && res.done) || [];
      t.items.forEach(i => { if (!i.done && done.indexOf(i.ref || i.id) >= 0) K.sel[i.line] = true; });
      if (Object.keys(K.sel).length) K.proposal = done;
      LS.set(); paint();
    };
    (same && K.data ? loadSpec() : loadSpecs()).then(after);
  }
  const lastInfo = conv => { const ms = (conv && conv.messages) || []; for (let i = ms.length - 1; i >= 0; i--) { const x = ms[i].meta; if (x && x.speckit) return x.speckit; } return null; };
  function conversation(conv) { if (B && conv) { const info = lastInfo(conv); if (info) adopt(info); } }
  function event(ev) {
    if (!B) return;
    if (ev.type === 'start' && ev.speckit) { K.running = ev.speckit.task; paint(); }
    else if (ev.type === 'done') {
      const was = K.running; K.running = '';
      const info = ev.message && ev.message.meta && ev.message.meta.speckit;
      if (info) adopt(info); else if (was) paint();
    }
  }
  function ensure() { if (B && !K.loaded && !B.root.classList.contains('noSide2')) loadRoots(); }

  function init(bridge) {
    B = bridge;
    const style = document.createElement('style');
    style.textContent = [
      '#chatView .skSub{font-weight:400;color:var(--text-3);margin-inline-start:6px}',
      '#chatView .skSel{display:block;width:100%;background:transparent;border:1px solid var(--border);border-radius:9px;padding:5px 8px;font-size:12.5px;color:var(--text);outline:none;margin-bottom:6px;text-overflow:ellipsis}',
      '#chatView .skSel:focus{border-color:var(--accent)}',
      '#chatView .skProg{display:flex;align-items:center;gap:8px;font-size:11.5px;color:var(--text-2);margin:4px 0 6px;font-variant-numeric:tabular-nums}',
      '#chatView .skBar{flex:1;height:4px;border-radius:99px;background:var(--surface);overflow:hidden}',
      '#chatView .skBar>i{display:block;height:100%;border-radius:99px;background:var(--accent)}',
      '#chatView .skDocs{display:flex;gap:10px;margin-bottom:8px}',
      '#chatView .skDoc{font-size:11.5px;color:var(--text-3);text-decoration:underline;text-underline-offset:3px}',
      '#chatView .skDoc:hover{color:var(--text)}',
      // الخط الزمني العمودي: نقطة لكل بند؛ النشط بلون التأكيد
      '#chatView .skTl{list-style:none;margin:8px 0;padding:0}',
      '#chatView .skIt{position:relative;display:flex;gap:10px;padding:5px 0;font-size:12.5px;line-height:1.55}',
      '#chatView .skIt::before{content:"";position:absolute;inset-inline-start:6px;top:0;bottom:0;width:1px;background:var(--border)}',
      '#chatView .skIt:first-child::before{top:12px}#chatView .skIt:last-child::before{bottom:auto;height:12px}',
      '#chatView .skIt:only-child::before{display:none}',
      '#chatView .skDot{position:relative;z-index:1;width:13px;height:13px;border-radius:99px;flex:none;margin-top:5px;background:var(--card);border:1.5px solid var(--border-2);cursor:pointer}',
      '#chatView .skDot:disabled{cursor:default}',
      '#chatView .skIt.done .skDot{background:var(--text-3);border-color:var(--text-3)}',
      '#chatView .skIt.active .skDot{background:var(--accent);border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}',
      '#chatView .skIt.run .skDot{animation:chPulse 1.2s ease-in-out infinite}',
      '#chatView .skIt.sel .skDot{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}',
      '#chatView .skId{font-size:11px;color:var(--text-3)}',
      '#chatView .skIt.active .skId{color:var(--accent);font-weight:600}',
      '#chatView .skWant{font-size:10.5px;color:var(--accent);margin-inline-start:6px}',
      '#chatView .skTx{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}',
      '#chatView .skIt.done .skTx{color:var(--text-3)}',
      '#chatView .skActs{display:flex;align-items:center;gap:6px;margin:8px 0}',
      '#chatView .skPrimary{background:var(--accent);color:var(--accent-ink);border-radius:9px;padding:6px 12px;font-size:12.5px;font-weight:600}',
      '#chatView .skPrimary:hover{background:var(--accent-2)}#chatView .skPrimary:disabled{opacity:.45;cursor:not-allowed}',
      '#chatView .skNote{font-size:12px;line-height:1.6;padding:6px 8px;border-radius:9px;margin:6px 0;background:var(--surface);color:var(--text-2)}',
      '#chatView .skNote.err{background:var(--err-bg);color:var(--err)}#chatView .skNote.warn{background:var(--warn-bg);color:var(--warn)}',
      '#chatView .skNote.ok{background:var(--ok-bg);color:var(--ok)}#chatView .skNote.info{background:var(--surface);color:var(--text-2)}',
      '#chatView .skVf{margin-top:10px}#chatView .skVfH{font-size:11.5px;color:var(--text-3);margin-bottom:2px}',
      '#chatView .skVfRow{display:flex;align-items:center;gap:6px;min-height:26px}',
      '#chatView .skVfRow code{flex:1;min-width:0;font-size:11px;color:var(--text-2)}',
      '#chatView .skRes{font-size:11px;padding:1px 7px;border-radius:99px;flex:none}',
      '#chatView .skRes.ok{background:var(--ok-bg);color:var(--ok)}#chatView .skRes.bad{background:var(--err-bg);color:var(--err)}',
      '#chatView .skWarn{font-size:11.5px;color:var(--text-3);margin-top:8px}#chatView .skWarn summary{cursor:pointer}',
    ].join('');
    document.head.appendChild(style);
    paint();
    // المسح الأول عند ظهور البطاقة (اكتشاف specs/ على أقراص ويندوز قد يأخذ ثواني)
    const btn = B.el('chSide2Btn'); if (btn) btn.addEventListener('click', () => setTimeout(ensure, 0));
  }

  window.HubSpecKit = { init, conversation: conv => { ensure(); conversation(conv); }, event, reload: () => (K.loaded ? loadSpecs() : loadRoots()) };
})();
