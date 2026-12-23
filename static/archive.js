// أرشيف كلود — واجهة التبويب (يخدمها archive_module.py على /archive-ui.js).
// تعتمد على أدوات الصفحة: $ و api و esc و toast و mdRender، ولا تغيّر شيئاً من حالة اللوحة S.
(function () {
  'use strict';
  const A = { open: false, projects: [], project: '', starred: false, q: '', convs: [], total: 0, conv: null, proj: null, timer: null, seq: 0,
              memQ: '', memTimer: null, privReveal: false, shown: 0 };
  // محتوى المربعات المطويّة كسول ومشترك مع واجهة المحادثة (chat.js): معرّف متزايد لا يُعاد تصفيره
  const LAZY = window.__hubLazy = window.__hubLazy || { map: new Map(), next: 0 };
  const fmt = t => (t ? String(t).replace('T', ' ').slice(0, 16) : '—');
  const size = n => (n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : n >= 1024 ? Math.round(n / 1024) + ' KB' : n + ' B');
  const who = s => (s === 'human' || s === 'user' ? 'أنا' : s === 'assistant' ? 'Claude' : (s || '؟'));
  const md = t => (typeof mdRender === 'function' ? mdRender(t) : '<pre>' + esc(t) + '</pre>');
  const e = v => esc(v == null ? '' : v);
  const box = (title, body, extra) =>
    '<div class="rounded-xl border border-slate-800 bg-slate-900"><div class="px-4 py-2 border-b border-slate-800 flex items-center gap-2">' +
    '<span class="font-semibold">' + title + '</span>' + (extra || '') + '</div>' + body + '</div>';
  const CAT_LABEL = { projects: 'المشاريع', conversations: 'المحادثات', memories: 'الذاكرة', claude_code_cloud: 'كلود كود السحابي',
                      frames: 'الإطارات', feedback: 'التقييمات', light_metadata: 'سجل الدخول', project_mapping: 'ربط المشاريع' };

  async function raw(method, url, body) {          // جسم خام (ZIP أو ملف معرفة) بالترويسة التي يطلبها حارس اللوحة
    const r = await fetch(url, { method, headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/octet-stream' }, body });
    let data = null;
    try { data = await r.json(); } catch (err) { /* لا جسم */ }
    if (!r.ok) throw new Error(data && data.detail ? data.detail : 'HTTP ' + r.status);
    return data;
  }
  async function copy(text, what) {
    try { await navigator.clipboard.writeText(text); } catch (err) {
      const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
      document.execCommand('copy'); ta.remove();
    }
    toast('نُسخ: ' + what, 'ok');
  }

  const root = document.createElement('div');
  root.id = 'archiveView';
  root.className = 'hidden fixed inset-0 z-40 bg-slate-950 text-slate-200 flex flex-col';
  root.innerHTML =
    '<div class="px-5 py-3 border-b border-slate-800 flex items-center gap-3 flex-wrap">' +
      '<div class="seg" role="tablist" aria-label="اللوحات" style="width:230px"><button id="arcNavChat" role="tab">محادثة</button><button class="on" role="tab" aria-selected="true">الأرشيف</button>' +
        '<button id="arcNavProjects" role="tab">المشاريع</button></div>' +
      '<div class="font-bold text-slate-50 text-lg">أرشيف كلود</div>' +
      '<div id="arcCounts" class="text-xs text-slate-500"></div>' +
      '<div class="mr-auto flex items-center gap-2">' +
        '<span id="arcProgress" class="text-xs text-slate-400"></span>' +
        '<input id="arcZip" type="file" multiple accept=".zip,.json" class="hidden">' +
        '<button id="arcBtnZip" class="btn text-slate-950" style="background:#d97757" title="اختر كل ملفات ZIP للتصدير ومعها manifest.json وملف claude-project-mapping.json إن وُجد">استيراد ملفات التصدير</button>' +
        '<button id="arcBtnFolder" class="btn bg-slate-800 hover:bg-slate-700" title="">استيراد من مجلد imports</button>' +
        '<button id="arcBtnClose" class="btn bg-slate-800 hover:bg-slate-700">إغلاق ✕</button>' +
      '</div>' +
    '</div>' +
    '<div id="arcCards" class="px-5 py-2 border-b border-slate-800 flex gap-2 overflow-x-auto"></div>' +
    '<div class="flex-1 min-h-0 flex">' +
      '<aside class="w-64 shrink-0 border-l border-slate-800 flex flex-col">' +
        '<div class="px-3 pt-3 pb-1 text-xs font-semibold text-slate-500">المشاريع</div>' +
        '<nav id="arcProjects" class="flex-1 overflow-y-auto px-2 pb-2 space-y-1"></nav>' +
        '<div class="px-3 pt-2 pb-1 text-xs font-semibold text-slate-500 border-t border-slate-800">أقسام أخرى</div>' +
        '<nav class="px-2 pb-3 space-y-1">' +
          '<button data-s="memory" class="arcS w-full text-right px-3 py-1.5 rounded-lg hover:bg-slate-800 text-sm">🧠 الذاكرة</button>' +
          '<button data-s="code" class="arcS w-full text-right px-3 py-1.5 rounded-lg hover:bg-slate-800 text-sm">☁️ كلود كود السحابي</button>' +
          '<button data-s="artifacts" class="arcS w-full text-right px-3 py-1.5 rounded-lg hover:bg-slate-800 text-sm">🖼 الإطارات (Artifacts)</button>' +
          '<button data-s="reflections" class="arcS w-full text-right px-3 py-1.5 rounded-lg hover:bg-slate-800 text-sm">📊 التقييمات والتأملات</button>' +
          '<button data-s="private" class="arcS w-full text-right px-3 py-1.5 rounded-lg hover:bg-slate-800 text-sm text-slate-400">🔒 بيانات الحساب الخاصة</button>' +
          '<button data-s="runs" class="arcS w-full text-right px-3 py-1.5 rounded-lg hover:bg-slate-800 text-sm text-slate-400">🧾 سجل عمليات الاستيراد</button>' +
        '</nav>' +
      '</aside>' +
      '<section class="w-96 shrink-0 border-l border-slate-800 flex flex-col">' +
        '<div class="p-3 space-y-2 border-b border-slate-800">' +
          '<input id="arcSearch" class="field text-sm" dir="auto" placeholder="ابحث في نص المحادثات…" autocomplete="off">' +
          '<div class="flex items-center gap-2 text-xs">' +
            '<button id="arcStarFilter" class="btn bg-slate-800 hover:bg-slate-700 text-xs">المفضلة ★</button>' +
            '<select id="arcProjectSel" class="field text-xs flex-1"></select>' +
          '</div>' +
          '<div id="arcListInfo" class="text-xs text-slate-500"></div>' +
        '</div>' +
        '<div id="arcConvs" class="flex-1 overflow-y-auto"></div>' +
      '</section>' +
      '<main id="arcMain" class="flex-1 min-w-0 overflow-y-auto"></main>' +
    '</div>' +
    '<input id="arcFile" type="file" accept=".md,.txt,.pdf,.json,.py,.ts" class="hidden">';
  document.body.appendChild(root);
  const el = id => root.querySelector('#' + id);

  // ── شريط البطاقات ──────────────────────────────────────────────────────────
  function paintCards(s) {
    const st = (s.last_import && s.last_import.stats) || {};
    const cards = [
      ['المحادثات', s.conversations, 'conversations', null], ['الرسائل', s.messages, 'conversations', null],
      ['المشاريع', s.projects, 'projects', null], ['ملفات المعرفة', s.files, 'projects', null],
      ['الذاكرة', s.memory_files + s.project_memories, 'memories', 'memory'],
      ['كلود كود السحابي', s.code_agents + s.code_routines + s.code_routine_runs, 'claude_code_cloud', 'code'],
      ['الإطارات', s.artifacts, 'frames', 'artifacts'], ['التقييمات', s.reflections + s.feedback_items, 'feedback', 'reflections'],
      ['سجل الدخول', s.login_events, 'light_metadata', 'private']];
    el('arcCards').innerHTML = cards.map(([label, n, cat, sec]) => {
      const x = st[cat];
      const sub = x ? 'آخر استيراد: +' + x.new + ' جديد · ' + x.updated + ' محدَّث · ' + x.unchanged + ' بلا تغيير' : (s.last_import ? 'آخر استيراد: —' : 'لم يُستورد بعد');
      return '<button ' + (sec ? 'data-s="' + sec + '" ' : '') + 'class="arcCard shrink-0 text-right rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 hover:border-slate-600" style="min-width:150px">' +
        '<div class="text-xs text-slate-400">' + label + '</div><div class="text-lg font-bold text-slate-50">' + (n || 0) + (cat === 'light_metadata' ? ' <span class="text-xs font-normal text-slate-500">حدثاً</span>' : '') + '</div>' +
        '<div class="text-[11px] text-slate-500 whitespace-nowrap">' + sub + '</div></button>';
    }).join('');
    root.querySelectorAll('.arcCard[data-s]').forEach(b => b.onclick = () => showSection(b.dataset.s));
  }

  // ── التحميل ────────────────────────────────────────────────────────────────
  async function loadProjects() {
    const [sum, projects] = await Promise.all([api('GET', '/api/archive/summary'), api('GET', '/api/archive/projects')]);
    A.projects = projects;
    el('arcCounts').textContent = sum.projects + ' مشروعاً · ' + sum.conversations + ' محادثة · ' + sum.messages + ' رسالة · ' + sum.files + ' ملف معرفة';
    el('arcBtnFolder').title = sum.imports_dir;
    paintCards(sum);
    el('arcProjects').innerHTML =
      '<button data-p="" class="arcP w-full text-right px-3 py-2 rounded-lg hover:bg-slate-800 flex items-center gap-2">' +
        '<span class="font-semibold">كل المحادثات</span><span class="mr-auto text-xs text-slate-500">' + sum.conversations + '</span></button>' +
      projects.map(p =>
        '<button data-p="' + esc(p.uuid) + '" class="arcP w-full text-right px-3 py-2 rounded-lg hover:bg-slate-800 flex items-center gap-2">' +
          '<span class="truncate ' + (p.virtual ? 'text-slate-400' : 'font-semibold') + '" dir="auto">' + esc(p.name || '(بلا اسم)') + '</span>' +
          '<span class="mr-auto text-xs text-slate-500 shrink-0">' + p.conversations + (p.files ? ' · ' + p.files + '📄' : '') + '</span></button>').join('');
    el('arcProjectSel').innerHTML = '<option value="">كل المشاريع</option>' +
      projects.map(p => '<option value="' + esc(p.uuid) + '">' + esc(p.name || '(بلا اسم)') + '</option>').join('');
    root.querySelectorAll('.arcP').forEach(b => b.onclick = () => pickProject(b.dataset.p, true));
    markProject();
  }
  function markProject() {
    root.querySelectorAll('.arcP').forEach(b => b.classList.toggle('bg-slate-800', b.dataset.p === A.project));
    el('arcProjectSel').value = A.project;
  }
  function markSection(name) { root.querySelectorAll('.arcS').forEach(b => b.classList.toggle('bg-slate-800', b.dataset.s === name)); }
  async function pickProject(uuid, show) {
    A.project = uuid; markProject();
    loadConvs();
    if (show && uuid && uuid !== 'general') showProject(uuid).catch(err => toast(err.message, 'err'));
  }
  async function loadConvs() {
    const seq = ++A.seq;
    const url = '/api/archive/conversations?limit=300&q=' + encodeURIComponent(A.q) + '&project=' + encodeURIComponent(A.project) + '&starred=' + (A.starred ? 1 : 0);
    let r;
    try { r = await api('GET', url); } catch (err) { toast(err.message, 'err'); return; }
    if (seq !== A.seq) return;                      // وصل ردّ أقدم من آخر ضغطة مفتاح
    A.convs = r.items; A.total = r.total;
    el('arcListInfo').textContent = r.total + ' محادثة' + (r.total > r.items.length ? ' (المعروض ' + r.items.length + ')' : '') + (A.q ? ' — نتائج «' + A.q + '»' : '');
    el('arcConvs').innerHTML = r.items.length ? r.items.map(c =>
      '<button data-c="' + esc(c.uuid) + '" class="arcC block w-full text-right px-3 py-2 border-b border-slate-900 hover:bg-slate-900">' +
        '<div class="flex items-center gap-2"><span class="font-semibold text-slate-100 truncate" dir="auto">' + (c.starred ? '<span style="color:var(--busy)">★</span> ' : '') + ({ hub: '💬 ', code: '⌨ ', sync: '⇄ ' }[c.origin] || '') + esc(c.name || '(بلا عنوان)') + '</span></div>' +
        '<div class="text-xs text-slate-500 flex gap-2"><span class="truncate" dir="auto">' + esc(c.project_name) + '</span><span class="mr-auto shrink-0" dir="ltr">' + esc(fmt(c.updated_at)) + ' · ' + c.messages + '</span></div>' +
        (c.snippet ? '<div class="text-xs text-slate-400 mt-1" dir="auto" style="word-break:break-word">' + esc(c.snippet) + '</div>' : '') +
      '</button>').join('') : '<div class="p-6 text-center text-slate-500 text-sm">' + (A.total === 0 && !A.q && !A.starred && !A.project ? 'الأرشيف فارغ. استورد ملفات تصدير Claude من الأعلى.' : 'لا نتائج.') + '</div>';
    root.querySelectorAll('.arcC').forEach(b => b.onclick = () => showConv(b.dataset.c).catch(err => toast(err.message, 'err')));
    markConv();
  }
  function markConv() { root.querySelectorAll('.arcC').forEach(b => b.classList.toggle('bg-slate-900', !!A.conv && b.dataset.c === A.conv.uuid)); }

  // ── المشروع: التعليمات وملفات المعرفة والذاكرة ──────────────────────────────
  async function showProject(uuid) {
    const p = await api('GET', '/api/archive/projects/' + encodeURIComponent(uuid));
    A.proj = p; A.conv = null; markConv(); markSection('');
    const memory = (p.memory || (p.memory_files && p.memory_files.length)) ? box('ذاكرة المشروع',
      (p.memory ? '<div class="md p-4" dir="auto" style="max-height:340px;overflow:auto">' + md(p.memory) + '</div>' : '') +
      (p.memory_files || []).map(m => '<div class="px-4 py-2 border-t border-slate-800 flex items-center gap-2 text-sm"><span class="mono truncate" dir="ltr">' + e(m.path) + '</span>' +
        '<button data-m="' + e(m.path) + '" class="arcMemOpen btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">عرض</button></div>').join('')) : '';
    el('arcMain').innerHTML =
      '<div class="p-5 space-y-4">' +
        '<div><div class="text-xl font-bold text-slate-50" dir="auto">' + esc(p.name || '(بلا اسم)') + '</div>' +
          '<div class="text-sm text-slate-400" dir="auto">' + esc(p.description || '') + '</div>' +
          '<div class="text-xs text-slate-500 mt-1">' + p.conversations + ' محادثة · آخر تحديث ' + esc(fmt(p.updated_at)) + (p.stub ? ' · لم يرد في projects.json' : '') +
            (p.is_private === 1 ? ' · خاص' : p.is_private === 0 ? ' · مشترك' : '') + (p.is_starter_project ? ' · مشروع بداية' : '') +
            (p.creator_name ? ' · المنشئ: ' + e(p.creator_name) : '') + '</div></div>' +
        '<div class="rounded-xl border border-slate-800 bg-slate-900">' +
          '<div class="px-4 py-2 border-b border-slate-800 flex items-center gap-2"><span class="font-semibold">تعليمات المشروع</span><span class="text-xs text-slate-500 mono" dir="ltr">prompt_template</span>' +
            '<button id="arcCopyPrompt" class="btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">نسخ</button></div>' +
          '<pre class="p-4 text-sm whitespace-pre-wrap" dir="auto" style="max-height:340px;overflow:auto;word-break:break-word">' + esc(p.prompt_template || '(لا تعليمات)') + '</pre></div>' +
        memory +
        '<div class="rounded-xl border border-slate-800 bg-slate-900">' +
          '<div class="px-4 py-2 border-b border-slate-800 flex items-center gap-2"><span class="font-semibold">ملفات المعرفة</span><span class="text-xs text-slate-500">' + p.files.length + '</span>' +
            '<button id="arcAddFile" class="btn text-slate-950 text-xs mr-auto" style="background:#d97757">+ إضافة ملف</button></div>' +
          '<div>' + (p.files.length ? p.files.map(f =>
            '<div class="px-4 py-2 border-b border-slate-800 flex items-center gap-2 text-sm">' +
              '<span class="mono truncate" dir="ltr">' + esc(f.filename) + '</span>' +
              '<span class="text-xs text-slate-500 shrink-0">' + size(f.size) + ' · ' + (f.source === 'upload' ? 'مرفوع' : 'من التصدير') + '</span>' +
              '<button data-f="' + f.id + '" class="arcView btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">عرض</button>' +
              '<button data-f="' + f.id + '" data-n="' + esc(f.filename) + '" class="arcDel btn bg-red-950 hover:bg-red-900 text-red-200 text-xs">حذف</button>' +
            '</div>').join('') : '<div class="p-4 text-sm text-slate-500">لا ملفات. الأنواع المقبولة: md · txt · pdf · json · py · ts</div>') + '</div>' +
          '<div class="px-4 py-2 text-xs text-slate-500 mono" dir="ltr">' + esc(p.files_dir) + '</div></div>' +
        '<div id="arcFileView"></div>' +
      '</div>';
    el('arcCopyPrompt').onclick = () => copy(p.prompt_template || '', 'تعليمات المشروع');
    el('arcAddFile').onclick = () => { el('arcFile').value = ''; el('arcFile').click(); };
    root.querySelectorAll('.arcMemOpen').forEach(b => b.onclick = () => showMemoryFile(b.dataset.m, el('arcFileView')));
    root.querySelectorAll('.arcView').forEach(b => b.onclick = async () => {
      try {
        const f = await api('GET', '/api/archive/projects/' + encodeURIComponent(uuid) + '/files/' + b.dataset.f);
        const body = f.content_text ? (/\.md$/i.test(f.filename) ? '<div class="md p-4" dir="auto">' + md(f.content_text) + '</div>'
          : '<pre class="p-4 text-sm whitespace-pre-wrap mono" dir="auto" style="word-break:break-word">' + esc(f.content_text) + '</pre>')
          : '<div class="p-4 text-sm text-slate-500">لا نص مستخرج لهذا الملف (PDF بلا pdftotext على الجهاز). الملف محفوظ في المسار أدناه.</div>';
        el('arcFileView').innerHTML = '<div class="rounded-xl border border-slate-800 bg-slate-900"><div class="px-4 py-2 border-b border-slate-800 flex items-center gap-2">' +
          '<span class="font-semibold mono" dir="ltr">' + esc(f.filename) + '</span><span class="text-xs text-slate-500 mono truncate" dir="ltr">' + esc(f.file_path) + '</span></div>' +
          '<div style="max-height:60vh;overflow:auto">' + body + '</div></div>';
        el('arcFileView').scrollIntoView({ behavior: 'smooth' });
      } catch (err) { toast(err.message, 'err'); }
    });
    root.querySelectorAll('.arcDel').forEach(b => b.onclick = async () => {
      if (!confirm('حذف «' + b.dataset.n + '» من ملفات المعرفة؟ (يُنقل إلى data/trash)')) return;
      try { await api('DELETE', '/api/archive/projects/' + encodeURIComponent(uuid) + '/files/' + b.dataset.f); toast('حُذف الملف', 'ok'); await showProject(uuid); loadProjects(); }
      catch (err) { toast(err.message, 'err'); }
    });
  }
  el('arcFile').onchange = async ev => {
    const f = ev.target.files[0];
    if (!f || !A.proj) return;
    try {
      await raw('POST', '/api/archive/projects/' + encodeURIComponent(A.proj.uuid) + '/files?filename=' + encodeURIComponent(f.name), f);
      toast('أُضيف الملف: ' + f.name, 'ok'); await showProject(A.proj.uuid); loadProjects();
    } catch (err) { toast(err.message, 'err'); }
  };

  // ── كتل الرسالة (content_json): النص ظاهر، والتفكير والأدوات في مربعات مطويّة ─────────────
  const CLIP_NOTE = '<div class="text-xs text-slate-500 mt-1">… اختُصر المحتوى للعرض</div>';
  const pre = (t, color) => '<pre class="mono text-xs p-3 overflow-auto" dir="ltr" style="max-height:420px;white-space:pre-wrap;word-break:break-word;' +
    'background:var(--sunken);border-radius:6px;color:' + (color || 'var(--text)') + '">' + e(t) + '</pre>';
  // المربعات مطويّة ومحتواها كسول: تُحفظ دالة المحتوى في LAZY ولا يُبنى HTML إلا عند أول فتح (مستمع toggle على document)
  const fold = (icon, title, bodyFn, tone) =>
    '<details data-lz="' + (LAZY.map.set(++LAZY.next, bodyFn), LAZY.next) + '" class="rounded-lg border my-2 text-sm" style="border-color:' + (tone || 'var(--border)') + ';background:var(--sunken)">' +
      '<summary class="cursor-pointer select-none px-3 py-1.5 text-slate-400 flex gap-2 items-center"><span>' + icon + '</span>' +
      '<span class="truncate" dir="auto">' + title + '</span></summary><div class="px-3 pb-3 lzBody"></div></details>';
  document.addEventListener('toggle', ev => {
    const d = ev.target;
    if (!d || d.tagName !== 'DETAILS' || !d.open || d.dataset.lz == null) return;
    const i = +d.dataset.lz, fn = LAZY.map.get(i);
    delete d.dataset.lz; LAZY.map.delete(i);
    const body = d.querySelector(':scope > .lzBody');
    if (fn && body) { try { body.innerHTML = fn(); } catch (err) { body.textContent = err.message; } }
  }, true);
  function resultBody(r) {
    return '<div class="text-xs text-slate-500 mt-2 mb-1">' + (r.is_error ? '<span style="color:var(--err)">⚠️ خطأ في النتيجة</span>' : '📤 النتيجة') + '</div>' +
      (r.text ? pre(r.text, r.is_error ? 'var(--err)' : null) : '<div class="text-xs text-slate-500">(فارغة)</div>') + (r.clipped ? CLIP_NOTE : '');
  }
  function renderBlocks(blocks, attachments) {
    const results = {}, used = new Set();
    blocks.forEach(b => { if (b.type === 'tool_result' && b.tool_use_id) results[b.tool_use_id] = b; });
    const ids = new Set(blocks.filter(b => b.type === 'tool_use').map(b => b.id));
    const out = blocks.map(b => {
      if (b.type === 'text') return '<div class="md" dir="auto" style="word-break:break-word">' + md(b.text) + '</div>';
      if (b.type === 'thinking')
        return fold('💭', 'تفكير' + (b.summary ? ' — ' + e(b.summary) : ''), () =>
          b.text ? '<div class="md text-slate-400" dir="auto" style="font-size:13px">' + md(b.text) + '</div>' + (b.clipped ? CLIP_NOTE : '')
                 : '<div class="text-xs text-slate-500">(نص التفكير غير محفوظ في التصدير)</div>');
      if (b.type === 'tool_use') {
        const r = b.id && results[b.id];
        if (r) used.add(r);
        const title = '<span class="mono" dir="ltr">' + e(b.name) + '</span>' + (b.integration ? ' · ' + e(b.integration) : '') +
          (b.message ? ' — ' + e(b.message) : '') + (r && r.is_error ? ' <span style="color:var(--err)">⚠️</span>' : '');
        return fold('🔧', title, () =>
          '<div class="text-xs text-slate-500 mb-1">📥 المدخلات</div>' + (b.input ? pre(b.input) : '<div class="text-xs text-slate-500">(بلا مدخلات)</div>') +
          (b.clipped ? CLIP_NOTE : '') + (r ? resultBody(r) : ''), r && r.is_error ? 'var(--err-line)' : null);
      }
      if (b.type === 'tool_result') {
        if (used.has(b) || (b.tool_use_id && ids.has(b.tool_use_id))) return '';
        return fold('📤', 'نتيجة أداة' + (b.name ? ' <span class="mono" dir="ltr">' + e(b.name) + '</span>' : '') +
          (b.is_error ? ' <span style="color:var(--err)">⚠️</span>' : ''), () => resultBody(b), b.is_error ? 'var(--err-line)' : null);
      }
      if (b.type === 'file' && b.attachment_id && b.kind === 'image')
        return '<a href="/api/chat/attachments/' + e(b.attachment_id) + '" target="_blank" rel="noopener" class="inline-block my-1 ml-2">' +
          '<img src="/api/chat/attachments/' + e(b.attachment_id) + '" alt="' + e(b.title) + '" style="max-height:180px;max-width:280px;border-radius:8px;border:1px solid var(--border)"></a>';
      if (b.type === 'file')
        return '<div class="text-xs text-slate-400 my-1">' + (b.kind === 'image' ? '🖼 ' : '📄 ') + (b.attachment_id
          ? '<a class="underline" dir="auto" target="_blank" rel="noopener" href="/api/chat/attachments/' + e(b.attachment_id) + '">' + e(b.title) + '</a>'
          : '<span dir="auto">' + e(b.title) + '</span>') + '</div>';
      return '';
    }).join('');
    return out + (attachments ? '<div class="md mt-2" dir="auto" style="word-break:break-word">' + md(attachments) + '</div>' : '');
  }

  // ── عارض المحادثة: تُرسم الرسائل دفعات (PAGE) بزر «عرض المزيد» حتى لا يتجمد المتصفح ─────────
  const PAGE = 30;
  function msgHtml(m) {
    const me = m.sender === 'human' || m.sender === 'user';
    return '<div class="rounded-xl border ' + (me ? 'border-slate-700 bg-slate-900' : 'border-slate-800') + ' p-4">' +
      '<div class="text-xs mb-2 flex gap-2"><span class="font-bold" style="color:' + (me ? 'var(--text-2)' : 'var(--accent)') + '">' + esc(who(m.sender)) + '</span>' +
      '<span class="text-slate-500" dir="ltr">' + esc(fmt(m.created_at)) + '</span></div>' +
      (m.blocks ? renderBlocks(m.blocks, m.attachments) : '<div class="md" dir="auto" style="word-break:break-word">' + md(m.text || '') + '</div>') +
      '</div>';
  }
  function moreMsgs() {
    const msgs = A.conv ? A.conv.messages : [], box = el('arcMsgs'), btn = el('arcMore');
    if (!box) return;
    const next = msgs.slice(A.shown, A.shown + PAGE);
    box.insertAdjacentHTML('beforeend', next.map(msgHtml).join(''));
    A.shown += next.length;
    const left = msgs.length - A.shown;
    btn.classList.toggle('hidden', left <= 0);
    btn.textContent = 'عرض المزيد (' + Math.min(PAGE, left) + ' من ' + left + ' متبقية) · المعروض ' + A.shown + ' من ' + msgs.length;
  }

  async function showConv(uuid) {
    const c = await api('GET', '/api/archive/conversations/' + encodeURIComponent(uuid));
    A.conv = c; A.proj = null; markConv(); markSection('');
    el('arcMain').innerHTML =
      '<div class="sticky top-0 z-10 bg-slate-950 border-b border-slate-800 px-5 py-3">' +
        '<div class="text-lg font-bold text-slate-50" dir="auto">' + esc(c.name || '(بلا عنوان)') + '</div>' +
        '<div class="text-xs text-slate-500 mb-2"><span dir="auto">' + esc(c.project_name) + '</span> · ' + c.messages.length + ' رسالة · <span dir="ltr">' + esc(fmt(c.created_at)) + ' → ' + esc(fmt(c.updated_at)) + '</span></div>' +
        (c.summary ? '<details class="text-xs text-slate-400 mb-2"><summary class="cursor-pointer">ملخص المحادثة</summary><div class="md mt-1" dir="auto">' + md(c.summary) + '</div></details>' : '') +
        '<div class="flex items-center gap-2 flex-wrap">' +
          '<button id="arcStar" class="btn bg-slate-800 hover:bg-slate-700 text-sm"></button>' +
          '<button id="arcCopyMd" class="btn bg-slate-800 hover:bg-slate-700 text-sm">نسخ كـ Markdown</button>' +
          '<button id="arcChat" class="btn text-slate-950 text-sm" style="background:#d97757" title="افتح المحادثة في «المحادثة» وأكملها من صندوق الإدخال بسياقها الكامل">💬 تابع هنا</button>' +
          '<button id="arcCli" class="btn bg-slate-800 hover:bg-slate-700 text-sm">أمر Claude CLI</button>' +
        '</div>' +
        '<div id="arcCliBox" class="hidden mt-3 rounded-lg border border-slate-700 bg-slate-900 p-3 text-sm"></div>' +
      '</div>' +
      '<div class="p-5 space-y-3"><div id="arcMsgs" class="space-y-3"></div>' +
        '<div class="text-center pt-2"><button id="arcMore" class="btn bg-slate-800 hover:bg-slate-700 text-sm hidden"></button></div></div>';
    A.shown = 0;
    moreMsgs();
    el('arcMore').onclick = moreMsgs;
    const paintStar = () => { el('arcStar').innerHTML = A.conv.starred ? '<span style="color:var(--busy)">★</span> مهمة — إلغاء التمييز' : 'تمييز كمهم ★'; };
    paintStar();
    el('arcStar').onclick = async () => {
      try {
        const r = await api('POST', '/api/archive/conversations/' + encodeURIComponent(uuid) + '/star', { starred: !A.conv.starred });
        A.conv.starred = r.starred; paintStar(); loadConvs();
      } catch (err) { toast(err.message, 'err'); }
    };
    el('arcCopyMd').onclick = async () => {
      try {
        const r = await fetch('/api/archive/conversations/' + encodeURIComponent(uuid) + '/markdown', { headers: { 'X-Claude-Hub': '1' } });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        await copy(await r.text(), 'المحادثة كـ Markdown');
      } catch (err) { toast(err.message, 'err'); }
    };
    el('arcChat').onclick = () => { if (window.HubChat) { close(); window.HubChat.open(uuid); } else toast('واجهة المحادثة غير محمّلة', 'err'); };
    el('arcCli').onclick = async () => {
      try {
        const r = await api('POST', '/api/archive/conversations/' + encodeURIComponent(uuid) + '/cli-context');
        const b = el('arcCliBox');
        b.classList.remove('hidden');
        b.innerHTML =
          '<div class="mb-2">جُهّز ملف السياق (' + r.messages_included + ' من ' + r.messages_total + ' رسالة · ' + r.knowledge_files.length + ' ملف معرفة · ' + size(r.bytes) + '):</div>' +
          '<div class="mono text-xs text-slate-400 mb-2" dir="ltr" style="word-break:break-all">' + esc(r.context_file) + '</div>' +
          '<div class="mb-1">شغّل هذا الأمر في طرفية WSL:</div>' +
          '<pre class="mono text-xs bg-slate-950 border border-slate-800 rounded p-2 whitespace-pre-wrap" dir="ltr" style="word-break:break-all">' + esc(r.command) + '</pre>' +
          '<div class="flex items-center gap-2 mt-2"><button id="arcCopyCmd" class="btn text-slate-950 text-xs" style="background:#d97757">نسخ الأمر</button>' +
          '<span class="text-xs text-slate-500" dir="auto">' + esc(r.note) + '</span></div>';
        el('arcCopyCmd').onclick = () => copy(r.command, 'أمر Claude CLI');
      } catch (err) { toast(err.message, 'err'); }
    };
    el('arcMain').scrollTop = 0;
  }

  // ── الأقسام الجديدة ─────────────────────────────────────────────────────────
  function showSection(name) {
    A.conv = null; A.proj = null; markConv(); markSection(name);
    const fn = { memory: showMemory, code: showCode, artifacts: showArtifacts, reflections: showReflections, private: showPrivate, runs: showRuns }[name];
    if (fn) fn().catch(err => toast(err.message, 'err'));
  }
  root.querySelectorAll('.arcS').forEach(b => b.onclick = () => showSection(b.dataset.s));

  async function showMemoryFile(path, target) {
    try {
      const m = await api('GET', '/api/archive/memory/file?path=' + encodeURIComponent(path));
      target.innerHTML = box('<span class="mono" dir="ltr">' + e(m.path) + '</span>',
        '<div class="md p-4" dir="auto" style="max-height:65vh;overflow:auto">' + md(m.content || '') + '</div>',
        '<span class="text-xs text-slate-500 mr-auto" dir="ltr">' + e(fmt(m.updated_at)) + '</span><button id="arcMemCopy" class="btn bg-slate-800 hover:bg-slate-700 text-xs">نسخ</button>');
      target.querySelector('#arcMemCopy').onclick = () => copy(m.content || '', m.path);
      target.scrollIntoView({ behavior: 'smooth' });
    } catch (err) { toast(err.message, 'err'); }
  }
  async function showMemory() {
    el('arcMain').innerHTML = '<div class="p-5 space-y-4"><div class="flex items-center gap-2"><div class="text-xl font-bold text-slate-50">🧠 الذاكرة</div>' +
      '<input id="arcMemSearch" class="field text-sm mr-auto" style="max-width:280px" dir="auto" placeholder="بحث في المسار والمحتوى…" autocomplete="off"></div>' +
      '<div id="arcMemList"></div><div id="arcMemView"></div></div>';
    el('arcMemSearch').value = A.memQ;
    el('arcMemSearch').oninput = ev => { clearTimeout(A.memTimer); A.memTimer = setTimeout(() => { A.memQ = ev.target.value.trim(); paintMemory(); }, 220); };
    await paintMemory();
  }
  async function paintMemory() {
    const r = await api('GET', '/api/archive/memory?q=' + encodeURIComponent(A.memQ));
    const groups = {};
    r.files.forEach(f => {
      const dir = f.project_uuid ? 'المشروع: ' + (f.project_name || f.project_uuid.slice(0, 8)) : (f.path.lastIndexOf('/') > 0 ? f.path.slice(0, f.path.lastIndexOf('/')) : '/');
      (groups[dir] = groups[dir] || []).push(f);
    });
    el('arcMemList').innerHTML =
      (r.project_memories.length && !A.memQ ? box('ذاكرة المشاريع', r.project_memories.map(p =>
        '<div class="px-4 py-2 border-t border-slate-800 flex items-center gap-2 text-sm"><span dir="auto">' + e(p.project_name || p.project_uuid) + '</span>' +
        '<span class="text-xs text-slate-500">' + size(p.chars) + '</span>' +
        '<button data-pm="' + e(p.project_uuid) + '" class="arcPm btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">عرض</button></div>').join('')) + '<div class="h-3"></div>' : '') +
      box('ملفات الذاكرة <span class="text-xs text-slate-500">' + r.files.length + '</span>', Object.keys(groups).sort().map(g =>
        '<div class="px-4 pt-2 text-xs font-semibold text-slate-400" dir="auto">📁 ' + e(g) + '</div>' + groups[g].map(f =>
          '<div class="px-6 py-1.5 flex items-center gap-2 text-sm"><span class="mono truncate" dir="ltr">' + e(f.path.split('/').pop()) + '</span>' +
          '<span class="text-xs text-slate-500 shrink-0">' + size(f.chars) + ' · <span dir="ltr">' + e(fmt(f.updated_at)) + '</span></span>' +
          '<button data-m="' + e(f.path) + '" class="arcMemOpen btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">عرض</button></div>').join('')).join('') ||
        '<div class="p-4 text-sm text-slate-500">' + (A.memQ ? 'لا نتائج.' : 'لا ذاكرة مستوردة بعد.') + '</div>');
    root.querySelectorAll('.arcMemOpen').forEach(b => b.onclick = () => showMemoryFile(b.dataset.m, el('arcMemView')));
    root.querySelectorAll('.arcPm').forEach(b => b.onclick = async () => {
      try {
        const m = await api('GET', '/api/archive/memory/project/' + encodeURIComponent(b.dataset.pm));
        el('arcMemView').innerHTML = box('ذاكرة: ' + e(m.project_name || m.project_uuid), '<div class="md p-4" dir="auto" style="max-height:65vh;overflow:auto">' + md(m.content || '') + '</div>');
      } catch (err) { toast(err.message, 'err'); }
    });
  }

  async function showCode() {
    const r = await api('GET', '/api/archive/code');
    const yes = v => (v === 1 ? 'نعم' : v === 0 ? 'لا' : '—');
    const runs = list => list.length ? '<div class="mt-2 space-y-1">' + list.map(x =>
      '<div class="text-xs flex gap-2 text-slate-400"><span class="' + (x.status === 'succeeded' || x.status === 'success' ? 'text-emerald-400' : 'text-amber-400') + '">' + e(x.status || '—') + '</span>' +
      '<span dir="ltr">' + e(fmt(x.started_at || x.scheduled_for)) + ' → ' + e(fmt(x.finished_at)) + '</span><span class="mono mr-auto" dir="ltr">' + e(x.session_id || '') + '</span></div>').join('') + '</div>'
      : '<div class="text-xs text-slate-500 mt-1">لا تشغيلات.</div>';
    el('arcMain').innerHTML = '<div class="p-5 space-y-4"><div class="text-xl font-bold text-slate-50">☁️ كلود كود السحابي</div>' +
      box('الوكلاء <span class="text-xs text-slate-500">' + r.agents.length + '</span>', r.agents.map(a =>
        '<div class="px-4 py-2 border-t border-slate-800 text-sm"><div class="font-semibold" dir="auto">' + e(a.name || a.agent_id) + '</div>' +
        '<div class="text-xs text-slate-500">' + e(a.description || '') + ' · أُنشئ <span dir="ltr">' + e(fmt(a.created_at)) + '</span>' + (a.deleted_at ? ' · محذوف' : '') +
        (a.instructions_withheld ? ' · التعليمات محجوبة في التصدير' : '') + '</div>' +
        (a.instructions ? '<pre class="text-xs whitespace-pre-wrap mt-1" dir="auto">' + e(a.instructions) + '</pre>' : '') + '</div>').join('') || '<div class="p-4 text-sm text-slate-500">لا وكلاء.</div>') +
      box('الروتينات <span class="text-xs text-slate-500">' + r.routines.length + '</span>', r.routines.map(x =>
        '<div class="px-4 py-3 border-t border-slate-800 text-sm"><div class="flex items-center gap-2"><span class="font-semibold" dir="auto">' + e(x.name || x.routine_id) + '</span>' +
        '<span class="text-xs ' + (x.enabled ? 'text-emerald-400' : 'text-slate-500') + '">' + (x.enabled ? 'مفعَّل' : 'متوقف') + '</span>' +
        '<span class="text-xs text-slate-500 mr-auto" dir="ltr">' + e(x.cron ? 'cron: ' + x.cron : x.run_once_at ? 'مرة واحدة: ' + fmt(x.run_once_at) : '—') + '</span></div>' +
        '<div class="text-xs text-slate-500">انتهى: <span dir="ltr">' + e(fmt(x.ended_at)) + '</span> · الموجّه محجوب: ' + yes(x.prompt_withheld) + '</div>' +
        (x.prompt ? '<pre class="text-xs whitespace-pre-wrap mt-1 bg-slate-950 border border-slate-800 rounded p-2" dir="auto" style="max-height:200px;overflow:auto">' + e(x.prompt) + '</pre>' : '') +
        runs(x.runs) + '</div>').join('') || '<div class="p-4 text-sm text-slate-500">لا روتينات.</div>') +
      (r.orphan_runs.length ? box('تشغيلات بلا روتين معروف', '<div class="px-4 pb-3">' + runs(r.orphan_runs) + '</div>') : '') + '</div>';
  }

  async function showArtifacts() {
    const r = await api('GET', '/api/archive/artifacts');
    el('arcMain').innerHTML = '<div class="p-5 space-y-4"><div class="text-xl font-bold text-slate-50">🖼 الإطارات (Artifacts) <span class="text-sm text-slate-500">' + r.length + '</span></div>' +
      box('القائمة', r.map(a =>
        '<div class="px-4 py-2 border-t border-slate-800 text-sm flex items-center gap-3"><div class="min-w-0"><div class="font-semibold truncate" dir="auto">' + e(a.title || a.id) + '</div>' +
        '<div class="text-xs text-slate-500" dir="auto">' + e([a.kind, a.type, a.visibility].filter(Boolean).join(' · ')) + ' · مشاهدات ' + (a.view_count || 0) +
        ' (' + (a.unique_viewer_count || 0) + ' فريد، ' + (a.public_view_count || 0) + ' عام) · <span dir="ltr">' + e(fmt(a.updated_at)) + '</span></div>' +
        (a.description ? '<div class="text-xs text-slate-400 truncate" dir="auto">' + e(a.description) + '</div>' : '') + '</div>' +
        (/^https?:\/\//i.test(a.link || '') ? '<a href="' + e(a.link) + '" target="_blank" rel="noopener noreferrer" class="btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto shrink-0">فتح ↗</a>' : '') +
        '</div>').join('') || '<div class="p-4 text-sm text-slate-500">لا إطارات.</div>') + '</div>';
  }

  function anyItem(v) {                 // عنصر من محتوى التأمل: نص، أو كائن عنوان/نص، أو JSON مقروء
    if (v == null) return '';
    if (typeof v !== 'object') return '<div dir="auto">' + e(v) + '</div>';
    const title = v.title || v.label || v.name || v.heading, body = v.body || v.text || v.description || v.value;
    if (title || body) return '<div dir="auto"><span class="font-semibold">' + e(title || '') + '</span>' + (body != null ? (title ? ': ' : '') + e(body) : '') + '</div>';
    return '<pre class="text-xs whitespace-pre-wrap" dir="auto">' + e(JSON.stringify(v, null, 1)) + '</pre>';
  }
  async function showReflections() {
    const r = await api('GET', '/api/archive/reflections');
    const known = ['hero_title', 'hero_body', 'stats', 'topics', 'period'];
    const label = { about_your_time: 'عن وقتك', expanding_your_skills: 'توسيع مهاراتك', worth_thinking_about: 'يستحق التفكير' };
    el('arcMain').innerHTML = '<div class="p-5 space-y-4"><div class="text-xl font-bold text-slate-50">📊 التقييمات والتأملات</div>' +
      (r.reflections.map(x => {
        const c = x.content || {};
        return '<div class="rounded-xl border border-slate-800 bg-slate-900 p-4 space-y-3"><div class="text-xs text-slate-500">الفترة: ' + e(x.period) + '</div>' +
          (c.hero_title ? '<div class="text-lg font-bold text-slate-50" dir="auto">' + e(c.hero_title) + '</div>' : '') +
          (c.hero_body ? '<div class="text-sm text-slate-300 md" dir="auto">' + md(String(c.hero_body)) + '</div>' : '') +
          (Array.isArray(c.stats) && c.stats.length ? '<div class="flex gap-2 flex-wrap">' + c.stats.map(s => '<div class="rounded-lg border border-slate-700 px-3 py-1 text-sm">' + anyItem(s) + '</div>').join('') + '</div>' : '') +
          (Array.isArray(c.topics) && c.topics.length ? '<div class="text-sm"><span class="text-slate-500">المواضيع: </span>' + c.topics.map(anyItem).join('') + '</div>' : '') +
          Object.keys(c).filter(k => !known.includes(k)).map(k => '<div class="text-sm"><div class="text-xs font-semibold text-slate-400 mb-1">' + e(label[k] || k) + '</div>' +
            (Array.isArray(c[k]) ? c[k].map(anyItem).join('') : anyItem(c[k])) + '</div>').join('') + '</div>';
      }).join('') || '<div class="text-sm text-slate-500">لا تأملات مستوردة.</div>') +
      (r.feedback.length ? box('التقييمات <span class="text-xs text-slate-500">' + r.feedback.length + '</span>', r.feedback.map(f => '<div class="px-4 py-2 border-t border-slate-800 text-sm">' + anyItem(f.data) + '</div>').join('')) : '') +
      '</div>';
  }

  async function showPrivate() {         // مطويّ: لا يُجلب شيء قبل نقرة صريحة، والقيم مقنَّعة حتى «إظهار»
    el('arcMain').innerHTML = '<div class="p-5 space-y-4"><div class="text-xl font-bold text-slate-50">🔒 بيانات الحساب الخاصة</div>' +
      '<div class="text-sm text-slate-400">ملف الحساب وسجل الدخول (light_metadata). معزولة عن البحث والإحصاءات العامة.</div>' +
      '<button id="arcPrivOpen" class="btn bg-slate-800 hover:bg-slate-700">فتح القسم</button><div id="arcPrivBody"></div></div>';
    el('arcPrivOpen').onclick = () => { el('arcPrivOpen').remove(); paintPrivate().catch(err => toast(err.message, 'err')); };
  }
  async function paintPrivate() {
    const rv = A.privReveal ? 1 : 0;
    const [acc, logins] = await Promise.all([api('GET', '/api/archive/private/account?reveal=' + rv), api('GET', '/api/archive/private/logins?reveal=' + rv)]);
    el('arcPrivBody').innerHTML =
      '<div class="flex items-center gap-2 mb-3"><button id="arcPrivReveal" class="btn ' + (A.privReveal ? 'text-slate-950' : 'bg-slate-800 hover:bg-slate-700') + ' text-xs"' +
        (A.privReveal ? ' style="background:#d97757"' : '') + '>' + (A.privReveal ? 'إخفاء' : 'إظهار') + '</button>' +
        '<span class="text-xs text-slate-500">' + (A.privReveal ? 'القيم ظاهرة كاملة' : 'البريد والـ IP مقنَّعان') + '</span></div>' +
      box('الحساب', acc.map(a => '<div class="px-4 py-2 border-t border-slate-800 text-sm"><div dir="auto">' + e(a.full_name) + '</div>' +
        '<div class="text-xs text-slate-400 mono" dir="ltr">' + e(a.email_address || '—') + (a.verified_phone_number ? ' · ' + e(a.verified_phone_number) : '') + '</div></div>').join('') ||
        '<div class="p-4 text-sm text-slate-500">لا بيانات.</div>') + '<div class="h-3"></div>' +
      box('سجل الدخول <span class="text-xs text-slate-500">' + logins.total + ' حدثاً</span>', '<div class="overflow-x-auto"><table class="w-full text-xs"><thead class="text-slate-500"><tr>' +
        '<th class="text-right px-3 py-1">الوقت</th><th class="text-right px-3 py-1">IP</th><th class="text-right px-3 py-1">الطريقة</th><th class="text-right px-3 py-1">الموقع</th><th class="text-right px-3 py-1">الجهاز</th></tr></thead><tbody>' +
        logins.items.map(l => { const ua = l.user_agent || {};
          return '<tr class="border-t border-slate-800"><td class="px-3 py-1" dir="ltr">' + e(fmt(l.timestamp)) + '</td><td class="px-3 py-1 mono" dir="ltr">' + e(l.ip_address) + '</td>' +
            '<td class="px-3 py-1">' + e(l.method) + '</td><td class="px-3 py-1">' + e([l.country, l.region, l.city].filter(Boolean).join(' / ')) + '</td>' +
            '<td class="px-3 py-1" dir="ltr">' + e([ua.browser_family, ua.os_family, ua.device_family].filter(Boolean).join(' · ')) + '</td></tr>'; }).join('') +
        '</tbody></table></div>');
    el('arcPrivReveal').onclick = () => { A.privReveal = !A.privReveal; paintPrivate().catch(err => toast(err.message, 'err')); };
  }

  async function showRuns() {
    const r = await api('GET', '/api/archive/import-runs?limit=20');
    el('arcMain').innerHTML = '<div class="p-5 space-y-4"><div class="text-xl font-bold text-slate-50">🧾 سجل عمليات الاستيراد</div>' +
      (r.map(x => '<div class="rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm space-y-2">' +
        '<div class="flex gap-2 text-xs text-slate-500"><span>#' + x.id + '</span><span dir="ltr">' + e(fmt(x.started_at)) + ' → ' + e(fmt(x.finished_at)) + '</span>' +
        '<span class="mono truncate mr-auto" dir="ltr">' + e(x.source) + '</span></div>' +
        '<table class="w-full text-xs"><thead class="text-slate-500"><tr><th class="text-right">الفئة</th><th>سجلات</th><th>جديد</th><th>محدَّث</th><th>بلا تغيير</th><th>أقدم</th><th>أجزاء</th><th>أخطاء</th></tr></thead><tbody>' +
        Object.entries(x.stats || {}).map(([c, s]) => '<tr class="border-t border-slate-800 text-center"><td class="text-right">' + e(CAT_LABEL[c] || c) + '</td><td>' + s.records + '</td><td>' + s.new +
          '</td><td>' + s.updated + '</td><td>' + s.unchanged + '</td><td>' + (s.skipped_older ?? '–') + '</td><td>' + (s.parts ?? s.files ?? '–') + '</td><td class="' + ((s.errors || s.invalid) ? 'text-red-400' : '') + '">' + (s.errors ?? s.invalid ?? 0) + '</td></tr>').join('') +
        '</tbody></table>' + ((x.warnings || []).length ? '<details class="text-xs text-amber-300"><summary class="cursor-pointer">' + x.warnings.length + ' تحذير</summary>' +
          x.warnings.map(w => '<div dir="auto">' + e(w) + '</div>').join('') + '</details>' : '') + '</div>').join('') || '<div class="text-sm text-slate-500">لا عمليات بعد.</div>') + '</div>';
  }

  // ── الاستيراد ──────────────────────────────────────────────────────────────
  function mapNote(m) {                         // ملف ربط المحادثات بالمشاريع (claude-project-mapping.json)
    if (!m || !(m.files || m.linked || m.relinked || m.pending)) return '';
    return ' · ربط المشاريع: ' + (m.linked + m.relinked) + ' محادثة مربوطة' + (m.relinked ? ' (' + m.relinked + ' رُبطت الآن)' : '') +
      (m.pending ? '، ' + m.pending + ' بانتظار استيرادها' : '') + (m.files ? '' : ' (من الربط المحفوظ)');
  }
  function importDone(r) {
    const others = Object.entries(r.categories || {}).filter(([c]) => c !== 'projects' && c !== 'conversations' && c !== 'project_mapping')
      .map(([c, s]) => (CAT_LABEL[c] || c) + ' +' + s.new + (s.updated ? '/' + s.updated + '↻' : '')).join(' · ');
    toast('استيراد: ' + r.projects + ' مشروعاً (' + r.projects_new + ' جديد) · ' + r.conversations + ' محادثة (' + r.conversations_new + ' جديدة' +
      (r.conversations_skipped_older ? '، ' + r.conversations_skipped_older + ' أقدم تُركت' : '') + ') · ' + r.messages + ' رسالة · ' + r.files + ' ملف معرفة · عامة: ' + r.general +
      (others ? ' · ' + others : '') + mapNote(r.project_mapping), 'ok');
    (r.warnings || []).slice(0, 3).forEach(w => toast(w, 'warn'));
    if ((r.warnings_total || 0) > 3) toast('و' + (r.warnings_total - 3) + ' تحذيراً آخر — انظر «سجل عمليات الاستيراد»', 'warn');
    loadProjects().catch(err => toast(err.message, 'err')); loadConvs();
  }
  async function busy(btn, fn) {
    const label = btn.textContent; btn.disabled = true; btn.textContent = 'جارٍ الاستيراد…';
    try { importDone(await fn(t => { btn.textContent = t; })); } catch (err) { toast(err.message, 'err'); }
    finally { btn.disabled = false; btn.textContent = label; el('arcProgress').textContent = ''; }
  }
  function batchId() {
    const id = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
    return id.replace(/[^A-Za-z0-9-]/g, '').slice(0, 64);
  }
  async function uploadSet(files, say) {        // ملفاً ملفاً بجسم خام إلى stage، ثم commit يستورد المجموعة
    const batch = batchId();
    for (let i = 0; i < files.length; i++) {
      say('الملف ' + (i + 1) + ' من ' + files.length + ' …');
      el('arcProgress').textContent = files[i].name + ' · ' + size(files[i].size);
      await raw('POST', '/api/archive/import/stage?batch=' + encodeURIComponent(batch) + '&filename=' + encodeURIComponent(files[i].name), files[i]);
    }
    say('جارٍ الاستيراد…');
    el('arcProgress').textContent = files.length + ' ملف';
    return raw('POST', '/api/archive/import/commit?batch=' + encodeURIComponent(batch));
  }
  el('arcBtnZip').onclick = () => { el('arcZip').value = ''; el('arcZip').click(); };
  el('arcZip').onchange = ev => {
    const files = Array.from(ev.target.files || []);
    if (files.length) busy(el('arcBtnZip'), say => uploadSet(files, say));
  };
  el('arcBtnFolder').onclick = () => busy(el('arcBtnFolder'), () => api('POST', '/api/archive/import/folder'));

  // ── الفلاتر والفتح والإغلاق ────────────────────────────────────────────────
  el('arcSearch').oninput = ev => { clearTimeout(A.timer); A.timer = setTimeout(() => { A.q = ev.target.value.trim(); loadConvs(); }, 220); };
  el('arcStarFilter').onclick = () => {
    A.starred = !A.starred;
    el('arcStarFilter').style.background = A.starred ? 'var(--accent)' : ''; el('arcStarFilter').style.color = A.starred ? 'var(--accent-ink)' : '';
    loadConvs();
  };
  el('arcProjectSel').onchange = ev => pickProject(ev.target.value, false);
  function close() { A.open = false; root.classList.add('hidden'); }
  el('arcBtnClose').onclick = close;
  // المبدّل العلوي نفسه في كل اللوحات (NawaNav في index.html)
  const nav = v => { if (window.NawaNav) window.NawaNav.go(v); else { close(); if (v === 'chat' && window.HubChat) window.HubChat.open(); } };
  el('arcNavChat').onclick = () => nav('chat');
  el('arcNavProjects').onclick = () => nav('projects');
  document.addEventListener('keydown', ev => { if (A.open && ev.key === 'Escape') close(); });
  async function open() {
    A.open = true; root.classList.remove('hidden');
    if (!el('arcMain').innerHTML) el('arcMain').innerHTML = '<div class="h-full flex items-center justify-center text-slate-500 p-10 text-center">اختر مشروعاً لعرض تعليماته وملفاته، أو محادثة لعرضها، أو قسماً من «أقسام أخرى».</div>';
    try { await loadProjects(); await loadConvs(); }
    catch (err) { toast('أرشيف كلود غير متاح (' + err.message + '). إن كانت اللوحة تعمل منذ قبل التثبيت فأعد تشغيلها.', 'err'); }
  }
  const btn = document.getElementById('btnArchive');
  if (btn) btn.onclick = open;
  window.HubBlocks = { renderBlocks, md, copy, fmt, size };
  window.HubArchive = { open: async uuid => { await open(); if (uuid) showConv(uuid).catch(err => toast(err.message, 'err')); }, close };
})();
