// الإشارات (@mentions) في مربّع الإدخال — window.HubContext (يخدمها agent/routes.py على /context-ui.js). المواصفة 003، الركيزة 1.
// يُحمَّل قبل chat.js، و chat.js يناديه عبر الجسر:
//   init(bridge) · compose(body) قبل الإرسال · sent() بعد قبوله · conversation(conv) · event(ev) · badges(message)
// ثلاثة أشياء: (1) إكمال تلقائي عند كتابة ‎@‎ (الأنواع ثم القيم من ‎/api/agent/mentions/suggest‎)، (2) قائمة على زر ‎+‎ تضيف
// شرائح إشارة منظّمة (تُرسل في الحقل ‎mentions‎)، (3) معاينة حجم كل إشارة أو سبب تعذّرها من ‎/api/agent/mentions/resolve‎.
// الحل الفعلي على الخادم وقت الإرسال (agent/mentions.py)؛ لا شيء هنا يقرأ ملفاً. الألوان كلها من متغيرات السمة في index.html.
(function () {
  'use strict';
  let B = null;
  // open: القائمة ظاهرة · src: text (رمز ‎@‎ عند المؤشر) أو chip (زر ‎+‎) · stage: plus | kind | value
  const S = { open: false, src: 'text', stage: 'kind', kind: '', items: [], sel: 0, tok: null, chips: [], prev: null, seq: 0, timer: null, pseq: 0, uuid: null, sig: '', asking: null };
  const KINDS = [
    { kind: 'file', label: 'ملف', hint: 'ملف من المشروع — نطاق أسطر اختياري ‎:10-40‎', needs: true },
    { kind: 'folder', label: 'مجلد', hint: 'شجرة المجلد وملفاته المفتاحية ورموزه', needs: true },
    { kind: 'git', label: 'Git', hint: 'الحالة والفرق وآخر الالتزامات (قراءة فقط)', needs: false },
    { kind: 'archive', label: 'الأرشيف', hint: 'محادثة سابقة، أو بحث في الأرشيف والذاكرة', needs: true },
    { kind: 'spec', label: 'مواصفة', hint: 'مواصفة Spec-Kit أو مهمة منها ‎#رقم‎', needs: true },
    { kind: 'map', label: 'خريطة المستودع', hint: 'ملفات المشروع ورموزها ضمن ميزانية', needs: false },
  ];
  const UPLOAD = { upload: true, label: 'رفع ملف…', hint: 'نص أو كود أو PDF أو صورة من جهازك' };
  const e = v => B.e(v == null ? '' : v);
  const kindOf = k => KINDS.find(x => x.kind === k);
  const input = () => B.el('chInput');
  const refOf = (kind, value) => '@' + kind + (value ? ':' + (/\s/.test(value) ? '"' + value + '"' : value) : '');
  const size = n => (n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + 'k' : String(n || 0));
  const root = () => ((B.state().ws || {}).root || '');

  // ── رمز ‎@‎ عند المؤشر ───────────────────────────────────────────────────────────────────────────
  function tokenAt() {
    const inp = input(), pos = inp.selectionStart;
    if (pos !== inp.selectionEnd) return null;
    const m = /(^|[\s(،])@([A-Za-z]*)(?::("[^"\n]*|[^\s"]*))?$/.exec(inp.value.slice(0, pos));
    if (!m) return null;
    return { start: m.index + m[1].length, end: pos, kind: m[2].toLowerCase(), hasValue: m[3] !== undefined, q: (m[3] || '').replace(/^"/, '') };
  }
  function replaceToken(text) {
    const inp = input(), t = S.tok;
    if (!t) return;
    inp.value = inp.value.slice(0, t.start) + text + inp.value.slice(t.end);
    inp.selectionStart = inp.selectionEnd = t.start + text.length;
    inp.focus();
    inp.dispatchEvent(new Event('input', { bubbles: true }));       // تعديل الارتفاع في chat.js، ثم onText هنا
  }

  // ── القائمة ─────────────────────────────────────────────────────────────────────────────────────
  function menu() {
    let m = B.el('cxMenu');
    if (!m) {
      m = document.createElement('div');
      m.id = 'cxMenu'; m.className = 'cxMenu hidden';
      m.innerHTML = '<input id="cxQ" class="cxQ hidden" dir="auto" autocomplete="off" spellcheck="false" aria-label="بحث">' +
        '<div id="cxList" class="cxList" role="listbox" aria-label="الإشارات"></div>';
      B.el('chBox').appendChild(m);
      m.addEventListener('mousedown', ev => { if (ev.target.id !== 'cxQ') ev.preventDefault(); });       // لا يفقد الحقل تركيزه بالنقر
      m.addEventListener('click', ev => { const b = ev.target.closest('[data-i]'); if (b) pick(S.items[+b.dataset.i]); });
      const q = m.querySelector('#cxQ');
      q.addEventListener('input', () => suggest(S.kind, q.value));
      q.addEventListener('keydown', keys);
    }
    return m;
  }
  function paint() {
    const m = menu(), q = m.querySelector('#cxQ'), search = S.src === 'chip' && S.stage === 'value';
    m.classList.toggle('hidden', !S.open);
    q.classList.toggle('hidden', !search);
    B.el('chAttach').setAttribute('aria-expanded', String(S.open && S.src === 'chip'));
    if (!S.open) return;
    m.querySelector('#cxList').innerHTML = S.items.map((it, i) =>
      '<button type="button" role="option" class="cxIt' + (i === S.sel ? ' on' : '') + '" data-i="' + i + '" aria-selected="' + (i === S.sel) + '">' +
        '<span class="cxL" dir="auto">' + e(it.label) + '</span><span class="cxH" dir="auto">' + e(it.hint || '') + '</span></button>').join('') ||
      '<div class="cxEmpty">لا نتائج</div>';
    const on = m.querySelector('.cxIt.on');
    if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest' });
  }
  function show(src, stage, items, kind) { Object.assign(S, { open: true, src, stage, items, kind: kind || '', sel: 0 }); paint(); }
  function close() { if (S.open) { S.open = false; S.seq++; paint(); } }
  async function suggest(kind, q) {
    const seq = ++S.seq;
    let items = [];
    try {
      items = (await B.api('GET', '/api/agent/mentions/suggest?kind=' + encodeURIComponent(kind) + '&q=' + encodeURIComponent(q || '') +
        '&root=' + encodeURIComponent(root()))).items || [];
    } catch (err) { items = []; }
    if (seq !== S.seq) return;          // وصل رد أقدم بعد كتابة أحدث
    show(S.src, 'value', items, kind);
  }
  function onText() {
    schedule();
    if (S.open && S.src === 'chip') return;
    const t = S.tok = tokenAt();
    if (!t) return close();
    if (!t.hasValue) {
      const items = KINDS.filter(k => k.kind.startsWith(t.kind));
      return items.length ? show('text', 'kind', items) : close();
    }
    if (!kindOf(t.kind) || /:\d/.test(t.q)) return close();       // نوع مجهول، أو يكتب نطاق الأسطر
    S.src = 'text';
    suggest(t.kind, t.q);
  }
  function pick(it) {
    if (!it) return;
    if (it.upload) { close(); B.el('chFile').value = ''; B.el('chFile').click(); return; }
    if (S.src === 'text') {
      if (S.stage === 'kind') return replaceToken('@' + it.kind + (it.needs ? ':' : ' '));
      close();
      return replaceToken(refOf(it.kind, it.value) + ' ');
    }
    if (S.stage !== 'value' && it.needs) {       // من زر ‎+‎: نوع يحتاج قيمة ⇒ حقل بحث داخل القائمة
      show('chip', 'value', [], it.kind);
      const q = B.el('cxQ');
      q.value = ''; q.placeholder = it.label + '…'; q.focus();
      return suggest(it.kind, '');
    }
    addChip(it.kind, it.value || '');
    close(); input().focus();
  }
  function keys(ev) {
    if (!S.open) return;
    const n = S.items.length;
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { if (n) { S.sel = (S.sel + (ev.key === 'ArrowDown' ? 1 : n - 1)) % n; paint(); } }
    else if (ev.key === 'Enter' || ev.key === 'Tab') { if (!n) return close(); pick(S.items[S.sel]); }
    else if (ev.key === 'Escape') { close(); input().focus(); }
    else return;
    ev.preventDefault(); ev.stopImmediatePropagation();       // Enter لا يرسل الرسالة والقائمة مفتوحة
  }

  // ── الشرائح والمعاينة ───────────────────────────────────────────────────────────────────────────
  function addChip(kind, value) {
    if (!S.chips.some(c => c.kind === kind && c.value === value)) S.chips.push({ kind, value });
    paintChips(); schedule(0);
  }
  function schedule(ms) { clearTimeout(S.timer); S.timer = setTimeout(preview, ms == null ? 350 : ms); }
  // بصمة ما يغيّر نتيجة الحل: الإشارات المكتوبة والشرائح والجذر — لا بقية النص. كتابة كلام عادي لا تعيد الحل
  const REF_RX = /(^|[^\w@\/.\\:-])@(file|folder|git|archive|spec|map)\b(?::(?:"[^"\n]*"|[^\s"<>]+))?/gi;
  function signature(text, chips, rootDir) {
    const typed = (String(text || '').match(REF_RX) || []).map(m => m.slice(m.indexOf('@')));
    return typed.length || (chips || []).length ? JSON.stringify([rootDir || '', typed, (chips || []).map(c => [c.kind, c.value])]) : '';
  }
  async function preview() {
    const text = input().value, sig = signature(text, S.chips, root());
    if (sig === S.sig) { S.pseq++; S.asking = null; return; }       // لم تتغير الإشارات: لا طلب، وأي رد أقدم لبصمة أخرى يُهمل
    if (sig === S.asking) return;                                    // الطلب الجاري لهذه البصمة نفسها
    const seq = ++S.pseq;
    if (!sig) { S.sig = ''; S.asking = null; S.prev = null; return paintChips(); }
    S.asking = sig;
    let d = null;
    try { d = await B.api('POST', '/api/agent/mentions/resolve', { text, mentions: S.chips, root: root() }); } catch (err) { d = null; }
    if (seq !== S.pseq) return;
    S.asking = null; S.sig = d ? sig : null;                         // فشل الطلب: يُعاد عند الكتابة التالية
    S.prev = d; paintChips();
  }
  function chipHtml(it, del) {
    const err = it.error, note = err || (it.chars ? size(it.chars) + (it.truncated ? ' ✂' : '') : '');
    return '<span class="cxChip' + (err ? ' err' : '') + '" title="' + e(err || (it.truncated ? 'اقتُطع ليسع ميزانية الدور' : (it.label || ''))) + '">' +
      '<span class="cxRef mono" dir="ltr">' + e(it.ref) + '</span>' + (note ? '<span class="cxSz" dir="auto">' + e(err ? '⚠ ' + err : note) + '</span>' : '') +
      (del ? '<button type="button" class="cxDel" data-ref="' + e(it.ref) + '" aria-label="إزالة الإشارة">✕</button>' : '') + '</span>';
  }
  function paintChips() {
    const host = B.el('cxChips');
    if (!host) return;
    const mine = S.chips.map(c => ({ kind: c.kind, value: c.value, ref: refOf(c.kind, c.value) }));
    const items = S.prev && S.prev.items ? S.prev.items.concat(mine.filter(c => !S.prev.items.some(i => i.ref === c.ref))) : mine;
    const total = S.prev && S.prev.chars && items.length ? '<span class="cxSz" dir="ltr" title="حجم سياق الإشارات من ميزانية الدور">≈ ' +
      size(S.prev.chars) + ' / ' + size(S.prev.budget) + '</span>' : '';
    host.innerHTML = items.map(it => chipHtml(it, true)).join('') + total;
    host.querySelectorAll('.cxDel').forEach(b => b.onclick = () => drop(b.dataset.ref));
  }
  function drop(ref) {
    const i = S.chips.findIndex(c => refOf(c.kind, c.value) === ref);
    if (i >= 0) S.chips.splice(i, 1);
    else {          // إشارة مكتوبة في النص: تُحذف منه
      const inp = input(), at = inp.value.indexOf(ref);
      if (at >= 0) { inp.value = (inp.value.slice(0, at) + inp.value.slice(at + ref.length)).replace(/ {2,}/g, ' '); inp.dispatchEvent(new Event('input', { bubbles: true })); }
    }
    if (S.prev) S.prev.items = S.prev.items.filter(x => x.ref !== ref);
    paintChips(); schedule(0);
  }

  // ── الجسر ───────────────────────────────────────────────────────────────────────────────────────
  function compose(body) { if (S.chips.length) body.mentions = S.chips.map(c => ({ kind: c.kind, value: c.value })); }
  function sent() { S.chips = []; S.prev = null; S.sig = ''; S.asking = null; S.pseq++; clearTimeout(S.timer); close(); paintChips(); }
  function conversation(conv) {          // تبديل المحادثة يفرغ الشرائح؛ إنشاء محادثة المسودة عند أول إرسال لا يفرغها
    const id = conv ? conv.uuid : null, was = S.uuid;
    if (!B || id === was) return;
    S.uuid = id;
    if (was != null || id == null) sent();
  }
  function mentionsOf(m) { const tc = m && m.meta && m.meta.turn_context; return (tc && tc.mentions) || []; }
  function badges(m) {
    const ms = B ? mentionsOf(m) : [];
    return ms.length ? '<div class="cxSent">' + ms.map(it => chipHtml(it, false)).join('') + '</div>' : '';
  }
  function event(ev) {
    if (!B || ev.type !== 'start' || !ev.mentions || !ev.user_message_id) return;
    const conv = B.state().conv, m = conv && (conv.messages || []).find(x => x.id === ev.user_message_id);
    if (m) m.meta = Object.assign({}, m.meta, { turn_context: { mentions: ev.mentions } });
    const node = Array.from(B.root.querySelectorAll('.chMsg')).find(n => n.dataset.id === ev.user_message_id);
    const meta = node && node.querySelector('.chMeta');
    if (meta && !node.querySelector('.cxSent')) meta.insertAdjacentHTML('beforebegin', badges({ meta: { turn_context: { mentions: ev.mentions } } }));
  }
  function init(bridge) {
    B = bridge;
    const style = document.createElement('style');
    style.textContent = [
      '#chatView .chBox{position:relative}',
      '#chatView .cxMenu{position:absolute;inset-inline-start:8px;bottom:calc(100% + 6px);z-index:30;width:min(440px,calc(100% - 16px));max-height:300px;display:flex;flex-direction:column;background:var(--card);border:1px solid var(--border);border-radius:var(--r-card);box-shadow:var(--shadow);overflow:hidden}',
      '#chatView .cxMenu.hidden{display:none}',
      '#chatView .cxList{overflow-y:auto;padding:4px}',
      '#chatView .cxIt{display:flex;align-items:baseline;gap:10px;width:100%;text-align:start;padding:6px 10px;border-radius:8px;font-size:13px;color:var(--text)}',
      '#chatView .cxIt.on,#chatView .cxIt:hover{background:var(--surface)}',
      '#chatView .cxL{flex:none;max-width:55%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
      '#chatView .cxH{margin-inline-start:auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-3);font-size:11.5px}',
      '#chatView .cxQ{border:0;border-bottom:1px solid var(--border);background:transparent;padding:8px 12px;font-size:13px;outline:none;color:var(--text)}',
      '#chatView .cxEmpty{padding:8px 12px;font-size:12px;color:var(--text-3)}',
      '#chatView .cxChips{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 12px 0}',
      '#chatView .cxChips:empty{display:none}',
      '#chatView .cxChip{display:inline-flex;align-items:center;gap:6px;max-width:100%;border:1px solid var(--border);background:var(--surface);color:var(--text-2);border-radius:999px;padding:2px 9px;font-size:12px}',
      '#chatView .cxChip.err{background:var(--err-bg);border-color:var(--err-line);color:var(--err)}',
      '#chatView .cxRef{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:280px}',
      '#chatView .cxSz{color:var(--text-3);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:240px}',
      '#chatView .cxChip.err .cxSz{color:var(--err)}',
      '#chatView .cxDel{color:var(--text-3);line-height:1}',
      '#chatView .cxDel:hover{color:var(--text)}',
      '#chatView .cxSent{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px}',
    ].join('\n');
    document.head.appendChild(style);
    const chips = document.createElement('div');
    chips.id = 'cxChips'; chips.className = 'cxChips';
    B.el('chAtts').insertAdjacentElement('afterend', chips);
    const inp = input(), plus = B.el('chAttach');
    inp.addEventListener('input', onText);
    inp.addEventListener('click', onText);
    inp.addEventListener('keyup', ev => { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(ev.key)) onText(); });
    inp.addEventListener('keydown', ev => { if (S.src === 'text') keys(ev); }, true);       // capture: قبل Enter الإرسال في chat.js
    // زر ‎+‎: «رفع ملف…» (السلوك القائم) ثم أنواع الإشارات. اللصق والسحب والإفلات في chat.js كما هي
    plus.title = 'إرفاق ملف، أو إشارة إلى ملف / مجلد / Git / الأرشيف / مواصفة / خريطة المستودع';
    plus.setAttribute('aria-haspopup', 'listbox');
    plus.onclick = () => (S.open && S.src === 'chip' ? close() : show('chip', 'plus', [UPLOAD].concat(KINDS)));
    plus.addEventListener('keydown', ev => { if (S.src === 'chip') keys(ev); });
    document.addEventListener('mousedown', ev => { if (S.open && !ev.target.closest('#cxMenu') && ev.target !== plus && ev.target !== inp) close(); });
  }

  window.HubContext = { init, compose, sent, conversation, event, badges, kinds: () => KINDS.map(k => k.kind), ref: refOf, signature };
})();
