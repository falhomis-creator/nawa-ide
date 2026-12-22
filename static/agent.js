// وضع الوكيل ونقاط الاسترجاع — window.HubAgent (يخدمها agent/routes.py على /agent-ui.js).
// يُحمَّل قبل chat.js، و chat.js يناديه عبر جسر صغير:
//   init(bridge) · modes(host, ws) · conversation(conv) · event(ev, live) · badges(message)
// لا يحفظ شيئاً بنفسه: تغيير الوضع يمر على bridge.pick (فيُحفظ في مساحة عمل المحادثة)، والنقاط تُقرأ وتُسترجع عبر ‎/api/agent/*‎.
// الألوان كلها من متغيرات السمة في index.html.
(function () {
  'use strict';
  let B = null;
  const S = { cfg: null, conv: null, cps: [], live: {}, undo: null, seq: 0 };       // live: أدوات الرد الجاري {id: الاسم}
  // تُستعمل حتى يصل GET /api/agent/config (أو إن تعذّر): الأسماء نفسها، والوصف من الخادم حين يتوفر
  const FALLBACK = [
    { id: 'ask', label: 'Ask', description: 'سؤال وشرح بقراءة المشروع — بلا تعديل ولا أوامر', permission: { ceiling: 'read' } },
    { id: 'plan', label: 'Plan', description: 'خطة مرقّمة قبل أي تنفيذ — قراءة فقط', permission: { ceiling: 'read' } },
    { id: 'agent', label: 'Agent', description: 'تنفيذ: قراءة وتعديل ملفات وأوامر، بموافقتك أو تلقائياً', permission: { ceiling: 'auto' } },
    { id: 'debug', label: 'Debug', description: 'تشخيص خلل: إعادة إنتاج ثم دليل ثم أصغر إصلاح', permission: { ceiling: 'auto' } },
  ];
  const CHAT = { id: '', label: 'محادثة', description: 'محادثة عادية بلا أدوات مشروع' };
  const e = v => B.e(v == null ? '' : v);
  const profiles = () => (S.cfg && S.cfg.modes && S.cfg.modes.length ? S.cfg.modes : FALLBACK);
  const canAuto = id => { const p = profiles().find(m => m.id === id); return !!(p && p.permission && p.permission.ceiling === 'auto'); };

  // ── منتقي الوضع الواحد: محادثة · Ask · Plan · Agent · Debug + مفتاح Auto ──────────────────────────
  // المحادثات القديمة (بلا agent_mode) تُعرض بالتحويل: off ← محادثة · read ← Ask · ask ← Agent · auto ← Agent + Auto،
  // ولا يُكتب لها وضع حتى يختار المالك واحداً.
  function shown(ws) {
    if (ws.agent_mode) return ws.agent_mode;
    return ws.permission === 'off' ? '' : ws.permission === 'read' ? 'ask' : 'agent';
  }
  function patchFor(mode, ws) {
    if (!mode) return { agent_mode: '', permission: 'off' };
    return { agent_mode: mode, permission: canAuto(mode) ? (ws.permission === 'auto' ? 'auto' : 'ask') : 'read' };
  }
  function modes(host, ws) {
    if (!B || !host) return;
    ws = ws || {};
    const cur = shown(ws), can = canAuto(cur), auto = can && ws.permission === 'auto';
    host.innerHTML = '<div class="seg agSeg" role="radiogroup" aria-label="وضع الوكيل">' + [CHAT].concat(profiles()).map(m =>
        '<button type="button" role="radio" data-m="' + e(m.id) + '" aria-checked="' + (m.id === cur) + '"' + (m.id === cur ? ' class="on"' : '') +
        ' title="' + e(m.description) + '"' + (m.id ? ' dir="ltr"' : '') + '>' + e(m.label) + '</button>').join('') + '</div>' +
      '<label class="agAuto' + (can ? '' : ' off') + '" title="' + (can ? 'Auto: ينفّذ التعديلات والأوامر داخل المجلد دون سؤال (git push والملفات الحساسة يطلبان موافقتك دائماً). مطفأ = موافقة قبل كل تنفيذ'
          : 'Auto متاح في Agent و Debug فقط') + '">' +
        '<span class="sw sm"><input type="checkbox" id="agAuto" aria-label="Auto"' + (auto ? ' checked' : '') + (can ? '' : ' disabled') + '><span></span></span><span dir="ltr">Auto</span></label>';
    host.querySelectorAll('[data-m]').forEach(b => b.onclick = () => { if (ws.agent_mode !== b.dataset.m || b.dataset.m !== cur) B.pick(patchFor(b.dataset.m, ws)); });
    host.querySelector('#agAuto').onchange = ev => B.pick({ permission: ev.target.checked ? 'auto' : 'ask' });
  }

  // ── «Used in this session»: الأدوات ونقاط الاسترجاع ──────────────────────────────────────────────
  const fmt = t => { try { return (window.HubBlocks ? window.HubBlocks.fmt(t) : t) || ''; } catch (err) { return t || ''; } };
  const KIND = { auto: 'قبل تعديلات الرد', manual: 'نقطة يدوية', 'pre-restore': 'نقطة أمان قبل الاسترجاع' };
  function paintTools() {
    const n = {};
    Object.values(S.live).forEach(name => { n[name] = (n[name] || 0) + 1; });
    ((S.conv && S.conv.messages) || []).forEach(m => ((m.meta && m.meta.tool_calls) || []).forEach(c => { n[c.name] = (n[c.name] || 0) + 1; }));
    const rows = Object.entries(n).sort((a, b) => b[1] - a[1]), total = rows.reduce((t, r) => t + r[1], 0);
    const host = B.el('agTools');
    host.dir = 'ltr'; host.className = 'nwV mono';
    host.textContent = total ? rows.slice(0, 3).map(r => r[0] + (r[1] > 1 ? ' ×' + r[1] : '')).join(' · ') + (rows.length > 3 ? ' +' + (rows.length - 3) : '') : '—';
    host.title = total ? rows.map(r => r[0] + ' ×' + r[1]).join('\n') : 'لم تُستعمل أدوات في هذه المحادثة بعد';
  }
  function paintCps() {
    B.el('agCpBadge').textContent = S.cps.length;
    const undo = S.undo ? '<div class="agUndo" role="status"><span dir="auto">' + e(S.undo.text) + '</span>' +
      '<button class="chQuiet" data-undo="' + e(S.undo.id) + '">تراجع عن الاسترجاع</button></div>' : '';
    B.el('agCps').innerHTML = undo + (S.cps.length ? S.cps.map(c =>
      '<div class="agCp"><span class="agCpDot ' + e(c.kind) + '"></span>' +
        '<div class="min-w-0 flex-1"><div class="truncate" dir="auto" title="' + e(c.label || KIND[c.kind] || c.kind) + '">' + e(c.label || KIND[c.kind] || c.kind) + '</div>' +
          '<div class="agCpS"><span dir="ltr">' + e(fmt(c.created_at)) + '</span> · ' + (c.files || 0) + ' ملف' + (c.commands ? ' · ' + c.commands + ' أمر' : '') + '</div></div>' +
        '<button class="chQuiet" data-diff="' + e(c.id) + '" title="ما تغيّر منذ هذه النقطة" dir="ltr">Diff</button>' +
        '<button class="chQuiet" data-restore="' + e(c.id) + '" title="إعادة الملفات إلى حالتها عند هذه النقطة (قابل للتراجع)">استرجاع</button></div>').join('')
      : '<div class="nwNote">' + (S.conv ? 'لا نقاط بعد.' : '') + ' تُلتقط نقطة تلقائياً قبل أول تعديل ملف في كل رد.</div>');
  }
  async function refresh() {
    const conv = S.conv, seq = ++S.seq;
    if (!conv || !conv.uuid) { S.cps = []; paintCps(); return; }
    try {
      const r = await B.api('GET', '/api/agent/checkpoints?limit=30&conversation=' + encodeURIComponent(conv.uuid));
      if (seq !== S.seq) return;
      S.cps = r.items || [];
    } catch (err) { if (seq !== S.seq) return; S.cps = []; }
    paintCps();
  }
  function conversation(conv) {
    if (!B) return;
    if (!conv || !S.conv || conv.uuid !== S.conv.uuid) { S.undo = null; S.live = {}; }
    S.conv = conv || null;
    paintTools(); refresh();
  }

  // ── الفرق والاسترجاع ─────────────────────────────────────────────────────────────────────────────
  const STATUS = { modified: 'تغيّر', deleted: 'حُذف بعد النقطة', created: 'أُنشئ بعد النقطة', unchanged: 'بلا تغيير', missing: 'غير موجود' };
  async function openDiff(id) {
    let d;
    try { d = await B.api('GET', '/api/agent/checkpoints/' + encodeURIComponent(id) + '/diff'); } catch (err) { B.toast(err.message, 'err'); return; }
    const changed = d.files.filter(f => f.status !== 'unchanged').length;
    B.modal('نقطة الاسترجاع — ما تغيّر منذها',
      '<div class="text-xs mb-3" style="color:var(--text-2)">' + d.files.length + ' ملف في النقطة · ' + changed + ' تغيّر منذها. الأخضر ما أُضيف بعد النقطة، والأحمر ما كان فيها؛ الاسترجاع يعيد الأحمر.</div>' +
      (d.files.length ? d.files.map(f =>
        '<details class="chFold"' + (f.status !== 'unchanged' && d.files.length <= 6 ? ' open' : '') + '><summary class="flex items-center gap-2 px-3 py-2 cursor-pointer">' +
          '<span class="chChev"></span><span class="mono truncate" dir="ltr">' + e(f.path) + '</span>' +
          '<span class="ms-auto flex-none" style="color:var(--text-3)">' + e(STATUS[f.status] || f.status) +
          (f.plus || f.minus ? ' · <span dir="ltr"><span style="color:var(--ok)">+' + f.plus + '</span> <span style="color:var(--err)">−' + f.minus + '</span></span>' : '') + '</span></summary>' +
          '<div class="px-3 pb-3">' + (f.reason ? '<div class="text-xs" style="color:var(--warn)" dir="auto">' + e(f.reason) + '</div>'
            : f.binary ? '<div class="text-xs" style="color:var(--text-3)">ملف ثنائي — لا فرق نصي.</div>'
            : f.diff ? B.udiff(f.diff) + (f.truncated ? '<div class="text-xs" style="color:var(--text-3)">قُصّ الفرق لطوله.</div>' : '')
            : '<div class="text-xs" style="color:var(--text-3)">مطابق للنقطة.</div>') + '</div></details>').join('')
        : '<div class="nwNote">لا ملفات في هذه النقطة.</div>'),
      '<button id="agDoRestore" class="btn" style="background:var(--accent);color:var(--accent-ink)"' + (changed ? '' : ' disabled') + '>استرجاع هذه النقطة…</button>' +
      '<span class="text-xs" style="color:var(--text-3)">تُحفظ نقطة أمان قبل الاسترجاع، فيمكن التراجع عنه.</span>',
      m => { m.querySelector('#agDoRestore').onclick = () => restore(id); }, true);
  }
  // معاينة أولاً (dry_run) ثم تأكيد صريح ثم الاسترجاع؛ وبعده إشعار «تراجع» بنقطة الأمان
  async function restore(id) {
    const url = '/api/agent/checkpoints/' + encodeURIComponent(id) + '/restore';
    let plan;
    try { plan = await B.api('POST', url, { dry_run: true }); } catch (err) { B.toast(err.message, 'err'); return; }
    const todo = plan.restored.length + plan.deleted.length + plan.recreated.length;
    const list = (title, rows, color) => rows.length ? '<div class="mb-2"><div class="text-xs mb-1" style="color:' + color + '">' + title + ' (' + rows.length + ')</div>' +
      rows.map(p => '<div class="mono text-xs truncate" dir="ltr">' + e(typeof p === 'string' ? p : p.path + ' — ' + p.reason) + '</div>').join('') + '</div>' : '';
    B.modal('تأكيد الاسترجاع',
      (todo ? '' : '<div class="nwNote mb-2">الملفات مطابقة للنقطة؛ لا شيء يُسترجع.</div>') +
      list('تُعاد إلى محتوى النقطة', plan.restored, 'var(--text-2)') + list('يُعاد إنشاؤها (حُذفت بعد النقطة)', plan.recreated, 'var(--text-2)') +
      list('تُحذف (أُنشئت بعد النقطة)', plan.deleted, 'var(--err)') + list('تُتخطى', plan.skipped, 'var(--warn)') +
      (plan.includes && plan.includes.length ? '<div class="text-xs" style="color:var(--text-3)">يشمل الاسترجاع ما عدّلته ' + plan.includes.length + ' ردود لاحقة على المجلد نفسه.</div>' : ''),
      '<button id="agGo" class="btn" style="background:var(--accent);color:var(--accent-ink)"' + (todo ? '' : ' disabled') + '>استرجع ' + todo + ' ملف</button>' +
      '<button id="agNo" class="btn bg-slate-800 hover:bg-slate-700">إلغاء</button>',
      m => {
        m.querySelector('#agNo').onclick = B.closeModal;
        m.querySelector('#agGo').onclick = async ev => {
          ev.target.disabled = true;
          try {
            const r = await B.api('POST', url, {});
            const n = r.restored.length + r.deleted.length + r.recreated.length;
            S.undo = r.safety_checkpoint ? { id: r.safety_checkpoint, text: 'استُرجع ' + n + ' ملف' + (r.skipped.length ? ' · تُخطّي ' + r.skipped.length : '') } : null;
            B.toast('استُرجع ' + n + ' ملف' + (r.skipped.length ? ' · تُخطّي ' + r.skipped.length : ''), r.skipped.length ? 'warn' : 'ok');
            B.closeModal(); refresh();
          } catch (err) { B.toast(err.message, 'err'); ev.target.disabled = false; }
        };
      });
  }
  async function undo(id) {
    try {
      const r = await B.api('POST', '/api/agent/checkpoints/' + encodeURIComponent(id) + '/restore', {});
      S.undo = null;
      B.toast('تُرُوجع عن الاسترجاع: ' + (r.restored.length + r.deleted.length + r.recreated.length) + ' ملف عاد كما كان', 'ok');
      refresh();
    } catch (err) { B.toast(err.message, 'err'); }
  }

  // ── شارة النقطة على الرد (أثناء البث وبعد الحفظ) ─────────────────────────────────────────────────
  const chip = (id, text) => '<button class="agChip" data-cp="' + e(id) + '" title="نقطة استرجاع قبل تعديلات هذا الرد — انقر للفرق والاسترجاع">◈ ' + e(text) + '</button>';
  function badges(m) {
    const x = (m && m.meta) || {};
    if (!B || m.sender !== 'assistant') return '';
    return (x.agent_mode ? '<span dir="ltr">' + e((profiles().find(p => p.id === x.agent_mode) || {}).label || x.agent_mode) + '</span>' : '') +
      (x.checkpoint && x.checkpoint.id ? chip(x.checkpoint.id, (x.checkpoint.files || 0) + ' ملف') : '');
  }
  function event(ev, L) {
    if (!B) return;
    if (ev.type === 'checkpoint_created' && L && L.wrap) {
      const meta = L.wrap.querySelector('.chMeta');
      if (meta && !meta.querySelector('[data-cp]')) meta.insertAdjacentHTML('beforeend', chip(ev.checkpoint_id, 'Checkpoint'));
      B.el('agCpBadge').textContent = S.cps.length + 1;
    } else if (ev.type === 'tool_start' && ev.name) {
      S.live[ev.id || 'n' + Object.keys(S.live).length] = ev.name; paintTools();
    } else if (ev.type === 'done') {
      S.live = {};
      setTimeout(() => { S.conv = B.state().conv || S.conv; paintTools(); refresh(); }, 0);       // بعد أن يضيف chat.js الرد المحفوظ
    }
  }

  function init(bridge) {
    B = bridge;
    const style = document.createElement('style');
    style.textContent = [
      '#chatView .agSeg{padding:2px;border-radius:9px}',
      '#chatView .agSeg>button{font-size:12px;padding:.2rem .5rem;border-radius:7px;font-weight:500}',
      '#chatView .agSeg>button.on{font-weight:600}',
      '#chatView .agAuto{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--text-2);cursor:pointer}',
      '#chatView .agAuto.off{opacity:.5;cursor:not-allowed}',
      '#chatView .agChip{display:inline-flex;align-items:center;gap:4px;padding:1px 8px;border-radius:99px;background:var(--surface);color:var(--text-2);font-size:11px}',
      '#chatView .agChip:hover{color:var(--text)}',
      '#chatView .agCp{display:flex;align-items:center;gap:8px;padding:6px 0;font-size:12.5px;border-top:1px solid var(--border)}',
      '#chatView .agCp:first-child{border-top:0}',
      '#chatView .agCpS{font-size:11px;color:var(--text-3)}',
      '#chatView .agCpDot{width:7px;height:7px;border-radius:99px;flex:none;background:var(--accent)}',
      '#chatView .agCpDot.manual{background:var(--text-3)}#chatView .agCpDot.pre-restore{background:var(--busy)}',
      '#chatView .agUndo{display:flex;align-items:center;gap:6px;padding:6px 8px;margin:4px 0;border-radius:10px;background:var(--ok-bg);color:var(--ok);font-size:12px}',
      '#chatView .agUndo>span{flex:1;min-width:0}',
    ].join('');
    document.head.appendChild(style);
    // نقرات النقاط مفوَّضة: الشارة على الرد، وأزرار Diff / استرجاع / تراجع في اللوحة
    B.root.addEventListener('click', ev => {
      const t = ev.target.closest ? ev.target.closest('[data-cp],[data-diff],[data-restore],[data-undo]') : null;
      if (!t) return;
      if (t.dataset.cp || t.dataset.diff) openDiff(t.dataset.cp || t.dataset.diff);
      else if (t.dataset.restore) restore(t.dataset.restore);
      else if (t.dataset.undo) undo(t.dataset.undo);
    });
    paintTools(); paintCps();
    B.api('GET', '/api/agent/config').then(c => { S.cfg = c; B.paintTools(); }).catch(() => { /* تبقى الأسماء الاحتياطية */ });
  }

  window.HubAgent = { init, modes, conversation, event, badges, shown, patchFor };
})();
