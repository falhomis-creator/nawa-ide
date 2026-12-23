// مرآة Claude والذاكرة بمصادرها — window.HubSync (يخدمها sync/routes.py على /sync-ui.js). المواصفة 003، الركيزة 4.
// يُحمَّل قبل chat.js، و chat.js يناديه عبر الجسر: init(bridge) · conversation(conv).
// ثلاثة أشياء في «Used in this session»:
//   (1) Memory بمصادره (محلي · تصدير Claude · إضافة المتصفح): حجم كل مصدر ومفتاح «يُحقن في بداية المحادثات؟»،
//   (2) زر «مزامنة»: يمسح جلسات Claude Code المحلية ومجلد التصدير ‎data/imports/‎ (‎POST /api/sync/scan‎)، ويعمل مرة عند فتح اللوحة،
//   (3) سحب وإفلات ZIP التصدير الرسمي على القسم (‎POST /api/sync/imports/upload‎)، ونافذة الإعداد والحالة.
//   ومعها (T10) إقران إضافة المتصفح: توليد رمز المزامنة وعرضه بطلب صريح (‎POST /api/sync/token‎).
// لا شيء هنا يتصل بغير اللوحة المحلية. الألوان كلها من متغيرات السمة في index.html.
(function () {
  'use strict';
  let B = null;
  const S = { mem: null, status: null, busy: false, note: '', opened: false };
  const e = v => B.e(v == null ? '' : v);
  const api = (m, p, b) => B.api(m, p, b);
  const size = n => (n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + 'k' : String(n || 0));

  function paint() {
    const host = B.el('syBox');
    if (!host) return;
    const src = (S.mem && S.mem.sources) || [];
    host.innerHTML = src.map(s => '<div class="syLine" title="' + e(s.items.slice(0, 12).map(i => i.label).join('\n') || 'لا ذاكرة من هذا المصدر') + '">' +
        '<span class="chDotS' + (s.files && s.inject ? ' ok' : '') + '"></span><span class="truncate" dir="auto">' + e(s.label) + '</span>' +
        '<span class="syDim" dir="ltr">' + (s.files ? s.files + ' · ' + size(s.chars) : '—') + '</span>' +
        '<label class="sw sm" title="هل تُحقن ذاكرة هذا المصدر في بداية المحادثات؟ يسري على المحادثات الجديدة، وعلى القائمة بعد «تحديث السياق»">' +
          '<input type="checkbox" data-src="' + e(s.id) + '" aria-label="حقن ذاكرة ' + e(s.label) + '"' + (s.inject ? ' checked' : '') + '><span></span></label></div>').join('') +
      '<div class="nwRow"><span class="nwK">Mirror</span><span id="syNote" class="syDim truncate" dir="auto">' + e(S.note) + '</span>' +
        '<button id="syScan" class="chQuiet ms-auto" title="يمسح جلسات Claude Code المحلية ومجلد التصدير data/imports — أو أفلت ZIP التصدير هنا"' + (S.busy ? ' disabled' : '') + '>' +
          (S.busy ? 'يزامن…' : 'مزامنة') + '</button><button id="syMore" class="chQuiet" title="مصادر المرآة وإعدادها" aria-label="إعداد المرآة">⋯</button></div>';
    host.querySelectorAll('[data-src]').forEach(c => c.onchange = async () => {
      try { await api('PUT', '/api/sync/memory/sources/' + encodeURIComponent(c.dataset.src), { inject: c.checked }); }
      catch (err) { B.toast(err.message, 'err'); }
      loadMemory();
    });
    host.querySelector('#syScan').onclick = () => scan('all');
    host.querySelector('#syMore').onclick = openPanel;
  }
  async function loadMemory() {
    try { S.mem = await api('GET', '/api/sync/memory'); } catch (err) { S.mem = S.mem || null; }
    paint();
  }
  function summary(r) {
    const out = [];
    if (r.code && !r.code.busy) out.push('Code: +' + r.code.messages + ' رسالة' + (r.code.conversations_new ? ' في ' + r.code.conversations_new + ' جلسة جديدة' : ''));
    if (r.imports && !r.imports.busy && r.imports.files) out.push('تصدير: ' + r.imports.imported + ' مستورد' + (r.imports.duplicates ? ' · ' + r.imports.duplicates + ' مكرر' : '') +
      (r.imports.failed ? ' · ' + r.imports.failed + ' فشل' : ''));
    if ((r.code && r.code.busy) || (r.imports && r.imports.busy)) out.push('مسح آخر يعمل');
    return out.join(' · ') || 'لا جديد';
  }
  async function scan(what, quiet) {
    if (S.busy) return;
    S.busy = true; paint();
    try {
      const r = await api('POST', '/api/sync/scan', { what });
      S.note = summary(r);
      if (!quiet) B.toast('المزامنة: ' + S.note, 'ok');
      const failed = ((r.imports || {}).results || []).filter(x => x.status === 'failed');
      if (failed.length) B.toast('تعذّر استيراد: ' + failed.map(x => x.file + ' (' + x.error + ')').join('، '), 'err');
    } catch (err) { S.note = ''; if (!quiet) B.toast(err.message, 'err'); }
    S.busy = false;
    loadMemory();
  }
  async function upload(files) {
    const zips = Array.from(files || []).filter(f => /\.zip$/i.test(f.name));
    if (!zips.length) { B.toast('أفلت ملف ZIP من تصدير Claude الرسمي', 'info'); return; }
    S.busy = true; paint();
    for (const f of zips) {
      try {
        const resp = await fetch('/api/sync/imports/upload?filename=' + encodeURIComponent(f.name), { method: 'POST', headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/octet-stream' }, body: f });
        const d = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(d.detail || ('HTTP ' + resp.status));
        S.note = summary(d);
        B.toast(f.name + ': ' + S.note, 'ok');
        ((d.imports || {}).results || []).filter(x => x.status === 'failed').forEach(x => B.toast(x.file + ': ' + x.error, 'err'));
      } catch (err) { B.toast(f.name + ': ' + err.message, 'err'); }
    }
    S.busy = false;
    loadMemory();
  }

  // ── نافذة الحالة والإعداد ─────────────────────────────────────────────────────────────────────────
  async function openPanel() {
    let st;
    try { st = await api('GET', '/api/sync/status'); } catch (err) { B.toast(err.message, 'err'); return; }
    S.status = st;
    const c = st.config, code = st.code, imp = st.imports;
    const chk = (id, on, label) => '<label class="syOpt"><span class="sw sm"><input type="checkbox" id="' + id + '"' + (on ? ' checked' : '') + '><span></span></span><span>' + label + '</span></label>';
    B.modal('مرآة Claude',
      '<div class="syGrid">' +
      '<section><div class="nwH">جلسات Claude Code المحلية</div>' +
        '<div class="syDim">تُقرأ ملفات الجلسات ولا تُعدَّل أبداً. ' + code.conversations + ' جلسة في الأرشيف من ' + code.files + ' ملفاً.</div>' +
        code.roots.map(r => '<div class="syLine"><span class="chDotS' + (r.exists ? ' ok' : '') + '"></span><span dir="auto">' + e(r.label) + '</span>' +
          '<span class="mono syDim truncate" dir="ltr">' + e(r.path) + '</span></div>').join('') +
        chk('syWin', c.code_windows, 'مسح مجلدات مستخدمي ويندوز أيضاً (‎/mnt/&lt;قرص&gt;/Users/*/.claude/projects‎)') +
        '<label class="syField">مجلدات إضافية (مسار مطلق لكل سطر)<textarea id="syDirs" class="field mono" dir="ltr" rows="2">' + e((c.code_dirs || []).join('\n')) + '</textarea></label>' +
      '</section>' +
      '<section><div class="nwH">مجلد التصدير المراقَب</div>' +
        '<div class="syDim">ضع ZIP التصدير الرسمي (Settings ← Privacy ← Export data) في المجلد أو ارفعه هنا. يُستورد مرة واحدة تفاضلياً (محادثات، مشاريع وتعليماتها، ذاكرة) ثم يُنقل إلى ‎done/‎.</div>' +
        '<div class="mono syDim" dir="ltr">' + e(imp.dir) + '</div>' +
        '<div class="syDim">' + (imp.pending.length ? 'بانتظار الاستيراد: ' + e(imp.pending.join('، ')) : 'لا ملفات بانتظار الاستيراد') + ' · استُورد ' + imp.imported_files + ' ملفاً من قبل.</div>' +
        '<div><input id="syFile" type="file" accept=".zip" multiple class="hidden"><button id="syPick" class="btn bg-slate-800 hover:bg-slate-700 text-xs">رفع ZIP…</button></div>' +
      '</section>' +
      '<section><div class="nwH">متى تُمسح المصادر</div>' +
        chk('syOpen', c.sync_on_open, 'عند فتح اللوحة') +
        '<label class="syField">استطلاع جلسات Code كل (ثانية، 0 = معطّل)<input id="syCodeEvery" class="field" type="number" min="0" dir="ltr" value="' + e(c.sync_code_interval_s) + '"></label>' +
        '<label class="syField">استطلاع مجلد التصدير كل (ثانية، 0 = معطّل)<input id="syImpEvery" class="field" type="number" min="0" dir="ltr" value="' + e(c.sync_imports_interval_s) + '"></label>' +
      '</section>' +
      '<section id="syPair"></section></div>',
      '<button id="sySave" class="btn bg-sky-700 hover:bg-sky-600 text-xs">حفظ الإعداد</button><button id="syRun" class="btn bg-slate-800 hover:bg-slate-700 text-xs">مزامنة الآن</button>',
      m => {
        const q = id => m.querySelector('#' + id);
        q('syPick').onclick = () => q('syFile').click();
        q('syFile').onchange = async ev => { await upload(ev.target.files); B.closeModal(); openPanel(); };
        q('syRun').onclick = async () => { await scan('all'); B.closeModal(); openPanel(); };
        q('sySave').onclick = async () => {
          try {
            await api('PUT', '/api/sync/config', { sync_on_open: q('syOpen').checked, code_windows: q('syWin').checked,
              sync_code_interval_s: Number(q('syCodeEvery').value || 0), sync_imports_interval_s: Number(q('syImpEvery').value || 0),
              code_dirs: q('syDirs').value.split('\n').map(l => l.trim()).filter(Boolean) });
            B.toast('حُفظ إعداد المرآة', 'ok'); B.closeModal(); openPanel();
          } catch (err) { B.toast(err.message, 'err'); }
        };
        if (window.HubSync.pair) window.HubSync.pair(q('syPair'), st);
      }, true);
  }

  // ── إقران إضافة المتصفح (الطبقة 3): الرمز يُعرض هنا فقط، بطلب صريح، ولا يُحفظ في المتصفح ─────────────────────────
  function pair(host, st) {
    const ep = st.endpoint || {}, tok = ep.token || {};
    const url = 'http://127.0.0.1:' + (ep.port || location.port || 4321) + (ep.path || '/api/sync/claude');
    host.innerHTML = '<div class="nwH">إضافة المتصفح (Sync to Nawa)</div>' +
      '<div class="syDim">ثبّت الإضافة من المجلد ‎extensions/nawa-claude-sync/‎ (Chrome أو Edge ← Extensions ← Developer mode ← Load unpacked)، ثم ضع في خياراتها المنفذ والرمز. ' +
        'ترسل الصفحة المفتوحة في claude.ai بضغطة منك فقط؛ بلا كوكيز وبلا عمل في الخلفية.</div>' +
      '<div class="syLine"><span class="syK">العنوان</span><span class="mono syDim" dir="ltr">' + e(url) + '</span></div>' +
      '<div class="syLine"><span class="syK">المنفذ</span><span class="mono syDim" dir="ltr">' + e(ep.port || '') + '</span></div>' +
      '<div class="syLine"><span class="chDotS' + (tok.set ? ' ok' : '') + '"></span><span>' + (tok.set ? 'رمز المزامنة مولَّد' + (tok.created ? ' · ' + e(tok.created) : '') : 'لا رمز بعد: النقطة ترفض كل طلب') + '</span></div>' +
      '<div class="flex gap-2 flex-wrap">' +
        (tok.set ? '<button id="syReveal" class="btn bg-slate-800 hover:bg-slate-700 text-xs">عرض الرمز</button>' : '') +
        '<button id="syRotate" class="btn bg-slate-800 hover:bg-slate-700 text-xs">' + (tok.set ? 'تدوير الرمز' : 'توليد رمز') + '</button>' +
        (tok.set ? '<button id="syRevoke" class="btn bg-slate-800 hover:bg-slate-700 text-xs">إلغاء الرمز</button>' : '') + '</div>' +
      '<input id="syToken" class="field mono hidden" dir="ltr" readonly aria-label="رمز المزامنة" autocomplete="off">';
    const q = id => host.querySelector('#' + id);
    const show = async action => {
      if (action === 'rotate' && tok.set && !confirm('تدوير الرمز يقطع الإضافة حتى تضع الرمز الجديد في خياراتها. متابعة؟')) return;
      try {
        const r = await api('POST', '/api/sync/token', { action });
        st.endpoint = Object.assign({}, ep, { token: { set: r.set, created: r.created } });
        pair(host, st);
        const box = host.querySelector('#syToken');
        box.value = r.token; box.classList.remove('hidden'); box.focus(); box.select();
        B.toast(action === 'rotate' ? 'وُلّد رمز جديد: انسخه إلى خيارات الإضافة' : 'انسخ الرمز إلى خيارات الإضافة', 'ok');
      } catch (err) { B.toast(err.message, 'err'); }
    };
    q('syRotate').onclick = () => show('rotate');
    if (q('syReveal')) q('syReveal').onclick = () => show('reveal');
    if (q('syRevoke')) q('syRevoke').onclick = async () => {
      if (!confirm('إلغاء الرمز يعطّل نقطة المزامنة حتى تولّد رمزاً جديداً. متابعة؟')) return;
      try { await api('DELETE', '/api/sync/token'); st.endpoint = Object.assign({}, ep, { token: { set: false } }); pair(host, st); B.toast('أُلغي الرمز', 'ok'); }
      catch (err) { B.toast(err.message, 'err'); }
    };
  }

  // ── الجسر ─────────────────────────────────────────────────────────────────────────────────────────
  function conversation() {
    loadMemory();
    if (S.opened) return;
    S.opened = true;                       // أول فتح للّوحة: مسح هادئ إن كان الإعداد يسمح (FR-402)
    api('GET', '/api/sync/status').then(st => { S.status = st; if (st.config.sync_on_open) scan('all', true); }).catch(() => {});
  }
  function init(bridge) {
    B = bridge;
    const style = document.createElement('style');
    style.textContent = [
      '#chatView .syLine{display:flex;align-items:center;gap:8px;min-height:24px;font-size:12.5px;padding-inline-start:2px;min-width:0}',
      '#chatView .syLine .sw{margin-inline-start:auto}',
      '#chatView .syLine .syDim{margin-inline-start:auto}',
      '#chatView .syLine .syDim + .sw{margin-inline-start:0}',
      '#chatView .syDim{font-size:11.5px;color:var(--text-3);min-width:0}',
      '#chatView #syBox.syDrop{outline:1px dashed var(--accent);outline-offset:4px;border-radius:8px}',
      '#chatView .syGrid{display:flex;flex-direction:column;gap:16px;font-size:13px}',
      '#chatView .syGrid section{display:flex;flex-direction:column;gap:6px}',
      '#chatView .syK{color:var(--text-2);flex:none}',
      '#chatView .syOpt{display:inline-flex;align-items:center;gap:8px;font-size:12.5px;color:var(--text-2);cursor:pointer}',
      '#chatView .syField{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--text-2)}',
    ].join('\n');
    document.head.appendChild(style);
    const host = B.el('syBox');
    if (host) {
      host.addEventListener('dragover', ev => { ev.preventDefault(); host.classList.add('syDrop'); });
      host.addEventListener('dragleave', () => host.classList.remove('syDrop'));
      host.addEventListener('drop', ev => { ev.preventDefault(); ev.stopPropagation(); host.classList.remove('syDrop'); upload(ev.dataTransfer && ev.dataTransfer.files); });
    }
    paint();
  }

  window.HubSync = { init, conversation, scan, upload, pair, refresh: loadMemory };
})();
