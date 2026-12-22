// المحادثة — واجهة شبيهة بـ Claude Desktop (يخدمها chat_module.py على /chat-ui.js).
// تعتمد على أدوات الصفحة: api و esc و toast و mdRender، وعلى window.HubBlocks من archive.js (عرض الكتل المطويّة).
(function () {
  'use strict';
  const C = { open: false, cfg: null, list: [], q: '', project: '', scope: 'hub', conv: null, draftProject: '', atts: [], streaming: false,
              lastI: 0, live: null, timer: null, shownFrom: 0, proposals: [], seq: 0 };
  const e = v => esc(v == null ? '' : v);
  const H = () => window.HubBlocks || { renderBlocks: () => '', md: t => '<pre>' + e(t) + '</pre>', copy: async t => navigator.clipboard.writeText(t), fmt: t => t || '—', size: n => n + ' B' };
  const md = t => H().md(t || '');
  const ORANGE = '#d97757';
  const PAGE = 40;

  async function raw(method, url, body) {
    const r = await fetch(url, { method, headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/octet-stream' }, body });
    let d = null; try { d = await r.json(); } catch (err) { /* */ }
    if (!r.ok) throw new Error(d && d.detail ? d.detail : 'HTTP ' + r.status);
    return d;
  }

  // ── الهيكل ──────────────────────────────────────────────────────────────────
  const root = document.createElement('div');
  root.id = 'chatView';
  root.className = 'hidden fixed inset-0 z-40 bg-slate-950 text-slate-200 flex';
  root.innerHTML =
    '<aside class="w-72 shrink-0 border-l border-slate-800 flex flex-col">' +
      '<div class="px-3 py-3 border-b border-slate-800 flex items-center gap-2">' +
        '<div class="font-bold text-slate-50 text-lg">💬 المحادثة</div>' +
        '<button id="chClose" class="btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto" title="إغلاق">✕</button></div>' +
      '<div class="p-3 space-y-2 border-b border-slate-800">' +
        '<button id="chNew" class="btn w-full text-slate-950 font-semibold" style="background:' + ORANGE + '">+ محادثة جديدة</button>' +
        '<input id="chSearch" class="field text-sm" dir="auto" placeholder="ابحث في المحادثات…" autocomplete="off">' +
        '<select id="chFilterProject" class="field text-xs"></select>' +
        '<div class="flex gap-1 text-xs"><button data-sc="hub" class="chSc btn flex-1 bg-slate-800">محادثات اللوحة</button>' +
          '<button data-sc="" class="chSc btn flex-1 bg-slate-800">الكل مع الأرشيف</button></div>' +
      '</div>' +
      '<div id="chList" class="flex-1 overflow-y-auto"></div>' +
      '<div class="p-2 border-t border-slate-800 flex gap-1">' +
        '<button id="chMemBtn" class="btn flex-1 bg-slate-800 hover:bg-slate-700 text-xs">🗂 الذاكرة <span id="chMemBadge" class="hidden chip yellow"></span></button>' +
        '<button id="chSettingsBtn" class="btn flex-1 bg-slate-800 hover:bg-slate-700 text-xs">⚙ الإعدادات</button></div>' +
    '</aside>' +
    '<main id="chMain" class="flex-1 min-w-0 flex flex-col relative">' +
      '<div class="px-5 py-2 border-b border-slate-800 flex items-center gap-2 flex-wrap min-h-[52px]">' +
        '<div id="chTitle" class="font-bold text-slate-50 truncate cursor-pointer" dir="auto" title="انقر لإعادة التسمية">محادثة جديدة</div>' +
        '<span id="chProjChip" class="chip"></span>' +
        '<button id="chCtx" class="chip cursor-pointer hover:opacity-80" title="ما يُحقن في بداية المحادثة"></button>' +
        '<div class="mr-auto flex items-center gap-2">' +
          '<button id="chUsage" class="chip cursor-pointer hover:opacity-80 hidden" title="تفاصيل الاستهلاك والرصيد"></button>' +
          '<button id="chExtract" class="btn bg-slate-800 hover:bg-slate-700 text-xs" title="يقترح تحديثاً للذاكرة العامة وذاكرة المشروع من هذه المحادثة">🧠 تحديث الذاكرة من هذه المحادثة</button>' +
          '<button id="chDelete" class="btn bg-red-950 hover:bg-red-900 text-red-200 text-xs hidden" title="حذف المحادثة">🗑</button>' +
        '</div></div>' +
      '<div id="chBanner" class="hidden"></div>' +
      '<div id="chScroll" class="flex-1 overflow-y-auto"><div id="chMsgs" class="max-w-4xl mx-auto px-5 py-5 space-y-4"></div></div>' +
      '<div class="max-w-4xl mx-auto w-full px-4 pb-4">' +
        '<div id="chBox" class="rounded-2xl border border-slate-700 bg-slate-900">' +
          '<div id="chAtts" class="flex flex-wrap gap-2 px-3 pt-2 empty:hidden"></div>' +
          '<textarea id="chInput" rows="2" dir="auto" class="w-full bg-transparent resize-none outline-none px-4 py-3 text-sm text-slate-100" style="max-height:40vh" ' +
            'placeholder="اكتب رسالتك… (Enter للإرسال · Shift+Enter سطر جديد · Ctrl+V للصق صورة أو ملف)"></textarea>' +
          '<div class="flex items-center gap-2 px-2 pb-2 flex-wrap text-xs">' +
            '<button id="chAttach" class="btn bg-slate-800 hover:bg-slate-700" title="إرفاق ملفات نصية/كود/PDF أو صور">📎</button>' +
            '<input id="chFile" type="file" multiple class="hidden">' +
            '<select id="chProject" class="field text-xs" style="width:auto;max-width:180px" title="المشروع"></select>' +
            '<select id="chAccount" class="field text-xs" style="width:auto;max-width:230px" title="الحساب الذي يجيب"></select>' +
            '<span id="chStatus" class="text-slate-500"></span>' +
            '<button id="chSend" class="btn text-slate-950 font-semibold mr-auto" style="background:' + ORANGE + '">إرسال ↵</button>' +
          '</div>' +
          // الشريط السفلي: البيئة والمجلد في جهة، والموديل والصلاحية في الجهة الأخرى
          '<div id="chBar" class="flex items-center gap-2 px-2 py-1.5 flex-wrap text-xs border-t border-slate-800">' +
            '<div id="chWsSide" class="flex items-center gap-2 flex-wrap">' +
              '<select id="chEnv" class="field text-xs" style="width:auto" title="البيئة: أين تُشغَّل أوامر run_command"></select>' +
              '<select id="chFolder" class="field text-xs mono" dir="ltr" style="width:auto;max-width:260px" title="مجلد المشروع (الجذر الذي لا تخرج عنه الأدوات)"></select>' +
              '<span id="chFolderWarn" class="text-red-300 hidden"></span>' +
            '</div>' +
            '<button id="chTools" class="btn bg-slate-800 hover:bg-slate-700"></button>' +
            '<div class="mr-auto flex items-center gap-2 flex-wrap">' +
              '<select id="chModel" class="field text-xs" style="width:auto" title="الموديل"></select>' +
              '<input id="chModelCustom" class="field text-xs hidden mono" dir="ltr" style="width:230px" list="chModelList" placeholder="اسم الموديل" title="الموديل" autocomplete="off" spellcheck="false">' +
              '<datalist id="chModelList"></datalist>' +
              '<select id="chEffort" class="field text-xs" style="width:auto" title="مستوى التفكير (Effort)"></select>' +
              '<select id="chPerm" class="field text-xs" style="width:auto" title="مستوى صلاحية أدوات المشروع (API و Claude CLI)"></select>' +
            '</div>' +
          '</div></div></div>' +
      '<div id="chDrop" class="hidden absolute inset-0 z-20 flex items-center justify-center text-lg font-semibold" style="background:rgba(2,6,23,.85);border:3px dashed ' + ORANGE + '">أفلت الملفات أو الصور هنا</div>' +
    '</main>' +
    '<div id="chModal" class="hidden fixed inset-0 z-50 flex items-center justify-center p-4" style="background:rgba(2,6,23,.75)"></div>';
  document.body.appendChild(root);
  const el = id => root.querySelector('#' + id);
  const style = document.createElement('style');
  style.textContent = '#chatView .chSc.on{background:#334155;color:#f8fafc}' +
    '#chatView .md pre{position:relative}#chatView .cpy{position:absolute;top:6px;left:6px;font-size:11px;padding:2px 8px;border-radius:6px;background:#1e293b;color:#cbd5e1;border:1px solid #334155;opacity:.85}' +
    '#chatView .cpy:hover{opacity:1;background:#334155}#chatView .dIns{background:rgba(16,185,129,.15);color:#a7f3d0}#chatView .dDel{background:rgba(239,68,68,.15);color:#fecaca;text-decoration:line-through}' +
    '#chatView .chTl summary{list-style:none}#chatView .chTl summary::-webkit-details-marker{display:none}' +
    '#chatView .chTlRow{display:flex;gap:6px;align-items:baseline;padding:2px 0}#chatView .chTlRow .tg{color:#cbd5e1}#chatView .chTlRow .inf{color:#64748b;margin-right:auto}' +
    '#chatView .chDiff div{white-space:pre;padding:0 6px}#chatView .chDiff .a{background:rgba(16,185,129,.14);color:#a7f3d0}#chatView .chDiff .d{background:rgba(239,68,68,.14);color:#fecaca}' +
    '#chatView .chDiff .h{color:#93c5fd}#chatView .chDiff .f{color:#64748b}#chatView .chTlRow details summary{cursor:pointer}' +
    '#chatView .caret::after{content:"▍";animation:chBlink 1s steps(2) infinite;color:' + ORANGE + '}@keyframes chBlink{50%{opacity:0}}';
  document.head.appendChild(style);

  // ── أدوات العرض ─────────────────────────────────────────────────────────────
  function addCopyButtons(scope) {
    scope.querySelectorAll('.md pre').forEach(pre => {
      if (pre.querySelector(':scope > .cpy')) return;
      const b = document.createElement('button');
      b.className = 'cpy'; b.textContent = 'نسخ'; b.type = 'button';
      b.onclick = ev => { ev.stopPropagation(); const code = pre.querySelector('code'); H().copy((code || pre).textContent.replace(/نسخ$/, ''), 'الكود'); };
      pre.appendChild(b);
    });
  }
  const nearBottom = () => { const s = el('chScroll'); return s.scrollHeight - s.scrollTop - s.clientHeight < 160; };
  const toBottom = () => { const s = el('chScroll'); s.scrollTop = s.scrollHeight; };
  const PROVIDER_LABEL = { cli: 'Claude CLI', api: 'Anthropic API', openai: 'OpenAI-compatible', gemini: 'Gemini' };
  const isClaude = pv => !pv || pv === 'cli' || pv === 'api';
  const modelName = id => String(id || '').split('/').pop() || 'النموذج';
  function metaLine(m) {
    const x = m.meta || {};
    if (m.sender !== 'assistant' || !x.provider) return '';
    const u = x.usage || {}, tok = (u.input_tokens || 0) + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0);
    const st = { stopped: '<span style="color:#fbbf24">⏹ أُوقف</span>', error: '<span style="color:#f87171">⚠️ خطأ</span>',
                 interrupted: '<span style="color:#fbbf24">انقطع</span>', streaming: '…' }[x.status] || '';
    return '<span class="text-slate-500 mono" dir="ltr">' + e(x.account && !['cli:default', 'api:anthropic'].includes(x.account) ? x.account_label || x.account : PROVIDER_LABEL[x.provider] || x.provider) + ' · ' + e(x.real_model || x.model || '') +
      (x.effort ? ' · ' + e(x.effort) : '') + (tok ? ' · ' + tok.toLocaleString() + '↓ ' + (u.output_tokens || 0).toLocaleString() + '↑' : '') +
      (x.duration_s ? ' · ' + x.duration_s + 's' : '') + '</span> ' + st;
  }
  const TOOL_ICON = { read_file: '📄', list_dir: '📁', grep_search: '🔍', git_readonly: '🌿', write_file: '📝', edit_file: '✏️', run_command: '⌨️',
    Read: '📄', Glob: '📁', Grep: '🔍', Write: '📝', Edit: '✏️', NotebookEdit: '📓', Bash: '⌨️', WebSearch: '🌐', WebFetch: '🌐' };
  // أدوات Claude Code (وضع CLI) تُعدّ في الملخص مع نظيراتها في وضع API
  const TOOL_KIND = { Read: 'read_file', Glob: 'list_dir', Grep: 'grep_search', Write: 'write_file', Edit: 'edit_file', NotebookEdit: 'edit_file', Bash: 'run_command' };
  const APPROVAL_LABEL = { approved: '✓ بموافقتك', rejected: '✕ رفضتَه', timeout: '⌛ انتهت المهلة', cancelled: '⏹ أُلغي', auto: '⚡ تلقائي' };
  function udiffHtml(d) {
    return '<div class="chDiff mono text-xs rounded border border-slate-800 my-1" dir="ltr" style="max-height:320px;overflow:auto;background:#020617">' +
      String(d || '').replace(/\n$/, '').split('\n').map(l => '<div class="' + (l.startsWith('+++') || l.startsWith('---') ? 'f' : l.startsWith('@@') ? 'h' :
        l.startsWith('+') ? 'a' : l.startsWith('-') ? 'd' : '') + '">' + (e(l) || ' ') + '</div>').join('') + '</div>';
  }
  function cmdHtml(c) {
    return '<div class="mono text-xs rounded border border-slate-800 my-1 p-2" dir="ltr" style="background:#020617;white-space:pre-wrap;word-break:break-all">$ ' + e(c.command || '') +
      '</div><div class="text-slate-500 text-xs" dir="auto">' + e(envLabel(c.env)) + ' · <span class="mono" dir="ltr">' + e(c.cwd || c.root || '') + '</span>' +
      (c.timeout_s ? ' · مهلة ' + c.timeout_s + 'ث' : '') + '</div>';
  }
  function toolRow(c) {
    const st = c.pending ? (c.awaiting ? '⏸' : '⏳') : (c.ok === false ? '⚠️' : '✓');
    const row = '<span>' + st + '</span><span>' + (TOOL_ICON[c.name] || '🔧') + '</span>' +
      '<span class="mono text-slate-400" dir="ltr">' + e(c.name) + '</span><span class="tg mono truncate" dir="ltr" style="max-width:420px">' + e(c.target || '') + '</span>' +
      (c.approval && c.approval !== 'auto' ? '<span class="text-slate-500">' + e(APPROVAL_LABEL[c.approval] || c.approval) + '</span>' : '') +
      '<span class="inf" dir="auto"' + (c.ok === false ? ' style="color:#fca5a5"' : '') + '>' + e(c.info || '') + '</span>';
    if (c.diff || c.command) return '<details data-tid="' + e(c.id || '') + '"><summary class="chTlRow">' + row + ' <span class="text-slate-500">▾</span></summary>' +
      (c.diff ? udiffHtml(c.diff) : cmdHtml(c)) + '</details>';
    return '<div class="chTlRow" data-tid="' + e(c.id || '') + '">' + row + '</div>';
  }
  function toolSummary(calls) {
    const n = {}; calls.forEach(c => { const k = TOOL_KIND[c.name] || c.name; n[k] = (n[k] || 0) + 1; });
    const bits = [];
    if (n.read_file) bits.push('📄 قرأ ' + n.read_file + (n.read_file === 1 ? ' ملفاً' : ' ملفات'));
    if (n.list_dir) bits.push('📁 ' + n.list_dir + ' استعراض');
    if (n.grep_search) bits.push('🔍 ' + n.grep_search + ' بحث');
    if (n.git_readonly) bits.push('🌿 git ×' + n.git_readonly);
    const ed = (n.write_file || 0) + (n.edit_file || 0);
    if (ed) bits.push('✏️ ' + ed + ' تعديل');
    if (n.run_command) bits.push('⌨️ ' + n.run_command + (n.run_command === 1 ? ' أمر' : ' أوامر'));
    const web = (n.WebSearch || 0) + (n.WebFetch || 0);
    if (web) bits.push('🌐 ' + web + ' ويب');
    const bad = calls.filter(c => c.ok === false).length;
    return '🔧 ' + (bits.join(' · ') || 'أدوات') + (bad ? ' · ⚠️ ' + bad + ' رُفض/فشل' : '');
  }
  function toolsHtml(calls, limit, open) {
    if (!calls || !calls.length) return limit ? '<div class="text-xs text-amber-300 my-1">⚠️ بلغ سقف جولات الأدوات؛ الرد مبني على ما جُمع حتى السقف.</div>' : '';
    return '<details class="chTl rounded-lg border my-2 text-xs" style="border-color:#334155;background:#0b1220"' + (open ? ' open' : '') + '>' +
      '<summary class="cursor-pointer px-3 py-1.5 text-slate-300">' + toolSummary(calls) + ' <span class="text-slate-500">▾</span></summary>' +
      '<div class="chTlList px-3 pb-2">' + calls.map(toolRow).join('') + '</div></details>' +
      (limit ? '<div class="text-xs text-amber-300 my-1">⚠️ بلغ سقف جولات الأدوات؛ الرد مبني على ما جُمع حتى السقف.</div>' : '');
  }
  function msgHtml(m) {
    const me = m.sender === 'human' || m.sender === 'user';
    const x = m.meta || {}, apiTools = !me && (x.tool_calls || []).length;
    const blocks = m.blocks && apiTools ? m.blocks.filter(b => b.type !== 'tool_use' && b.type !== 'tool_result') : m.blocks;
    const body = (apiTools || x.tool_limit ? toolsHtml(x.tool_calls, x.tool_limit) : '') +
      (blocks ? H().renderBlocks(blocks, m.attachments) : '<div class="md" dir="auto" style="word-break:break-word">' + md(m.text || '') + '</div>');
    const err = m.meta && m.meta.error ? '<div class="text-xs mt-2 rounded border border-red-900 bg-red-950 text-red-200 p-2" dir="auto">' + e(m.meta.error) + '</div>' : '';
    return '<div class="chMsg group ' + (me ? 'rounded-2xl bg-slate-900 border border-slate-800 px-4 py-3' : 'px-1') + '" data-id="' + e(m.id) + '">' +
      '<div class="text-xs mb-1 flex items-center gap-2 flex-wrap"><span class="font-bold" style="color:' + (me ? '#93c5fd' : ORANGE) + '">' + (me ? 'أنا' : isClaude(x.provider) ? 'Claude' : '<span dir="ltr">' + e(modelName(x.real_model || x.model)) + '</span>') + '</span>' +
      '<span class="text-slate-600" dir="ltr">' + e(H().fmt(m.created_at)) + '</span>' + metaLine(m) +
      '<button class="chCopyMsg opacity-0 group-hover:opacity-100 mr-auto text-slate-500 hover:text-slate-200" title="نسخ الرسالة">⧉</button></div>' +
      body + err + '</div>';
  }
  const RETRYABLE = ['stopped', 'error', 'interrupted'], CONTINUABLE = ['stopped', 'interrupted'];
  function paintActions() {
    root.querySelectorAll('.chActs').forEach(x => x.remove());
    if (!C.conv || C.streaming) return;
    const m = C.conv.messages[C.conv.messages.length - 1], x = m && m.meta;
    if (!m || m.sender !== 'assistant' || !x || x.origin !== 'hub' || !RETRYABLE.includes(x.status)) return;
    const node = el('chMsgs').querySelector('.chMsg[data-id="' + CSS.escape(m.id) + '"]');
    if (!node) return;
    const canCont = CONTINUABLE.includes(x.status) && (m.text || '').trim() && (x.provider !== 'cli' || x.session_id);
    const d = document.createElement('div');
    d.className = 'chActs flex gap-2 mt-2 text-xs';
    d.innerHTML = '<button class="chRetry btn bg-slate-800 hover:bg-slate-700" title="رد جديد لرسالتك نفسها (يحل محل هذا الرد)">↻ إعادة المحاولة</button>' +
      (canCont ? '<button class="chCont btn text-slate-950" style="background:' + ORANGE + '" title="يكمل الرد من حيث توقف داخل الفقاعة نفسها">▶ استئناف</button>' : '') +
      '<span class="text-slate-500 self-center">' + ({ stopped: 'أُوقف هذا الرد', error: 'فشل هذا الرد', interrupted: 'انقطع هذا الرد (أُعيد تشغيل اللوحة)' }[x.status]) + '</span>';
    node.appendChild(d);
    d.querySelector('.chRetry').onclick = () => streamAction('retry');
    const c = d.querySelector('.chCont'); if (c) c.onclick = () => streamAction('continue');
  }
  function bindMsgs(scope) {
    addCopyButtons(scope);
    scope.querySelectorAll('.chCopyMsg').forEach(b => b.onclick = () => {
      const id = b.closest('.chMsg').dataset.id, m = C.conv && C.conv.messages.find(x => x.id === id);
      if (m) H().copy(m.text || '', 'الرسالة');
    });
  }

  // ── القائمة ─────────────────────────────────────────────────────────────────
  async function loadList() {
    const seq = ++C.seq;
    const url = '/api/archive/conversations?limit=200&q=' + encodeURIComponent(C.q) + '&project=' + encodeURIComponent(C.project) + '&origin=' + C.scope;
    let r; try { r = await api('GET', url); } catch (err) { toast(err.message, 'err'); return; }
    if (seq !== C.seq) return;
    C.list = r.items;
    const running = new Set((C.cfg && C.cfg.running) || []);
    const pend = new Set(C.proposals.map(p => p.conversation_uuid));
    el('chList').innerHTML = r.items.length ? r.items.map(c =>
      '<button data-c="' + e(c.uuid) + '" class="chItem block w-full text-right px-3 py-2 border-b border-slate-900 hover:bg-slate-900' + (C.conv && C.conv.uuid === c.uuid ? ' bg-slate-900' : '') + '">' +
        '<div class="text-sm text-slate-100 truncate" dir="auto">' + (running.has(c.uuid) ? '⏳ ' : '') + (pend.has(c.uuid) ? '🧠 ' : '') + (c.origin === 'hub' ? '' : '🗄 ') + e(c.name || '(بلا عنوان)') + '</div>' +
        '<div class="text-[11px] text-slate-500 flex gap-2"><span class="truncate" dir="auto">' + e(c.project_name) + '</span><span class="mr-auto shrink-0" dir="ltr">' + e(H().fmt(c.updated_at)) + '</span></div>' +
        (c.snippet ? '<div class="text-[11px] text-slate-400 truncate" dir="auto">' + e(c.snippet) + '</div>' : '') + '</button>').join('')
      : '<div class="p-6 text-center text-slate-500 text-sm">' + (C.q ? 'لا نتائج.' : 'لا محادثات بعد. ابدأ واحدة جديدة.') + '</div>';
    root.querySelectorAll('.chItem').forEach(b => b.onclick = () => openConv(b.dataset.c));
  }
  async function loadProjects() {
    const ps = await api('GET', '/api/archive/projects');
    const real = ps.filter(p => !p.virtual);
    const opts = '<option value="">محادثة عامة (بلا مشروع)</option>' + real.map(p => '<option value="' + e(p.uuid) + '">' + e(p.name || '(بلا اسم)') + '</option>').join('');
    el('chProject').innerHTML = opts;
    el('chFilterProject').innerHTML = '<option value="">كل المشاريع</option><option value="general">محادثات عامة</option>' +
      real.map(p => '<option value="' + e(p.uuid) + '">' + e(p.name || '(بلا اسم)') + '</option>').join('');
    el('chFilterProject').value = C.project;
    C.projects = real;
  }
  const projName = uid => { const p = (C.projects || []).find(x => x.uuid === uid); return p ? p.name : 'محادثة عامة'; };

  // ── المزوّد والموديل ────────────────────────────────────────────────────────
  function paintControls(src) {
    const cfg = C.cfg, st = cfg.settings;
    const provider = (src && src.provider) || st.provider, model = (src && src.model) || st.model, effort = (src && src.effort) || st.effort;
    const accs = cfg.accounts || [], want = (src && src.account) || (provider === st.provider ? st.account : '') || { cli: 'cli:default', api: 'api:anthropic' }[provider];
    const acc = accs.find(a => a.ref === want) || accs.find(a => a.provider === provider && a.ready) || accs.find(a => a.ref === 'cli:default') || { ref: 'cli:default', provider: 'cli' };
    C.provider = acc.provider; C.account = acc.ref; C.tools = src && src.tools != null ? src.tools : defaultTools(C.provider);
    paintAccounts();
    paintModels(acc.provider === provider ? model : null);
    el('chEffort').innerHTML = cfg.efforts.map(x => '<option value="' + x + '">تفكير: ' + x + '</option>').join('');
    el('chEffort').value = effort;
    const draft = C.wsDraft || {};
    const ws = (src && src.ws) || { env: draft.env, root: draft.root, permission: src ? null : draft.permission };
    C.ws = { env: ws.env || st.api_env || 'wsl', root: ws.root || st.api_tools_root, permission: ws.permission || st.api_permission || 'read' };
    if (src && src.ws == null && src.tools != null && provider !== 'cli') C.ws.permission = src.tools ? 'read' : 'off';
    paintTools(); paintUsage();
  }
  const curAccount = () => ((C.cfg && C.cfg.accounts) || []).find(a => a.ref === C.account);
  function paintAccounts() {
    const accs = (C.cfg.accounts || []).filter(a => a.ready || a.ref === C.account), s = el('chAccount');
    s.innerHTML = ['cli', 'api', 'openai', 'gemini'].map(pv => {
      const rows = accs.filter(a => a.provider === pv);
      return rows.length ? '<optgroup label="' + e(PROVIDER_LABEL[pv]) + '">' + rows.map(a => '<option value="' + e(a.ref) + '">' + e(a.label) + (a.ready ? '' : ' (غير جاهز)') + '</option>').join('') + '</optgroup>' : '';
    }).join('') + '<option value="__manage">＋ إضافة وإدارة الحسابات…</option>';
    s.value = C.account;
  }
  // نماذج Claude قائمة قصيرة + اسم مخصص؛ وغيرها خانة بحث تكمل من قائمة الحساب (قد تبلغ المئات)
  function paintModels(model) {
    const acc = curAccount() || {}, st = C.cfg.settings, claude = isClaude(C.provider);
    if (!model) model = acc.default_model || (claude ? (isClaude(st.provider) ? st.model : C.cfg.models[0].id) : acc.ref === st.account ? st.model : '');
    const known = C.cfg.models.map(m => m.id), custom = !claude || !known.includes(model);
    el('chModel').innerHTML = C.cfg.models.map(m => '<option value="' + m.id + '">' + e(m.label) + '</option>').join('') + '<option value="__custom">اسم مخصص…</option>';
    el('chModel').value = custom ? '__custom' : model;
    el('chModel').classList.toggle('hidden', !claude);
    el('chModelCustom').classList.toggle('hidden', !custom);
    el('chModelCustom').value = custom ? model : '';
    loadModelList(acc);
  }
  C.modelLists = {};
  async function loadModelList(acc) {
    const put = rows => { if (C.account === acc.ref) el('chModelList').innerHTML = (rows || []).map(m => '<option value="' + e(m.id) + '">' + (m.label !== m.id ? e(m.label) : '') + '</option>').join(''); };
    put(C.modelLists[acc.ref]);
    if (!acc.ref || acc.provider === 'cli' || !acc.ready || C.modelLists[acc.ref]) return;
    try { C.modelLists[acc.ref] = (await api('GET', '/api/providers/accounts/' + encodeURIComponent(acc.ref) + '/models')).models; put(C.modelLists[acc.ref]); }
    catch (err) { /* الاسم يُكتب يدوياً؛ وسبب الفشل يظهر في فحص الحساب */ }
  }
  const PERM_LABEL = { off: '🚫 بدون أدوات', read: '👁 قراءة فقط', ask: '✋ اسأل قبل التنفيذ', auto: '⚡ تلقائي' };
  const PERM_TITLE = { off: 'محادثة عادية بلا أدوات مشروع',
    read: 'read_file · list_dir · grep_search · git_readonly فقط؛ لا تُعرَّف أي أداة كتابة أو تنفيذ',
    ask: 'يضيف write_file · edit_file · run_command؛ كل تنفيذ يتوقف حتى توافق أو ترفض',
    auto: 'ينفّذ التعديلات والأوامر تلقائياً داخل المجلد (git push وذكر الملفات الحساسة يطلبان موافقتك دائماً). للمشاريع الموثوقة فقط' };
  const PERM_TITLE_CLI = { off: 'Claude CLI بلا أدوات (‎--tools ""‎) — دردشة صافية',
    read: 'Read · Grep · Glob · WebSearch · WebFetch فقط؛ لا تعديل ملفات ولا Bash',
    ask: 'أدوات Claude Code الكاملة (Edit · Write · Bash…)؛ كل تعديل أو أمر يظهر في بطاقة موافقة وينتظر قرارك',
    auto: 'أدوات Claude Code الكاملة تُنفَّذ تلقائياً داخل المجلد: التخريبي (rm -rf / · git reset --hard · push --force) مرفوض، ' +
      'و git push وذكر الملفات الحساسة يطلبان موافقتك، والتعديل خارج المجلد مرفوض. شبكة أمان لا صندوق رمل: للمشاريع الموثوقة فقط' };
  const envLabel = id => { const x = ((C.cfg && C.cfg.api_tools && C.cfg.api_tools.envs) || []).find(v => v.id === id); return x ? x.label : (id || ''); };
  function paintTools() {
    const api = C.provider !== 'cli', info = (C.cfg && C.cfg.api_tools) || {}, ws = C.ws || {};
    // API و CLI: المجلد ومستوى الصلاحية (مساحة عمل واحدة للمحادثة) · البيئة WSL/Windows لـ API وحده
    el('chTools').classList.add('hidden'); el('chWsSide').classList.remove('hidden'); el('chPerm').classList.remove('hidden');
    el('chEnv').classList.toggle('hidden', !api);
    const perms = info.permissions || ['off', 'read', 'ask', 'auto'];
    const p = el('chPerm');
    p.innerHTML = perms.map(k => '<option value="' + k + '">' + PERM_LABEL[k] + '</option>').join('');
    p.value = ws.permission || 'read'; p.title = (api ? PERM_TITLE : PERM_TITLE_CLI)[p.value] || '';
    p.style.background = { auto: '#7f1d1d', ask: '#78350f', read: '#064e3b' }[p.value] || ''; p.style.color = p.value === 'off' ? '' : '#f8fafc';
    const envs = info.envs || [{ id: 'wsl', label: 'WSL (Linux)' }, { id: 'windows', label: 'Windows (This computer)' }];
    el('chEnv').innerHTML = envs.map(v => '<option value="' + v.id + '">' + (v.id === 'wsl' ? '🐧 ' : '🪟 ') + e(v.label) + '</option>').join('');
    el('chEnv').value = ws.env || 'wsl';
    const folders = info.folders || [];
    const list = folders.some(f => f.path === ws.root) || !ws.root ? folders : folders.concat([{ path: ws.root, exists: false, missing: true }]);
    el('chFolder').innerHTML = list.map(f => '<option value="' + e(f.path) + '">📁 ' + e(f.path) + (f.exists ? '' : ' ✗') + '</option>').join('') +
      '<option value="__add">＋ إضافة مجلد…</option>' + (list.length > 1 ? '<option value="__del">🗑 إزالة المجلد الحالي من القائمة</option>' : '');
    el('chFolder').value = ws.root || '';
    const cur = list.find(f => f.path === ws.root), off = ws.permission === 'off';
    const warn = !cur ? '' : cur.missing ? 'المجلد ليس في القائمة' : !cur.exists ? 'المجلد غير موجود' :
      (api && ws.env === 'windows' && !cur.windows_ok ? 'بيئة Windows تتطلب مجلداً على قرص ويندوز' : '');
    el('chFolderWarn').textContent = warn ? '⚠️ ' + warn : ''; el('chFolderWarn').classList.toggle('hidden', !warn || off);
    el('chFolder').style.borderColor = warn && !off ? '#b91c1c' : '';
    el('chWsSide').style.opacity = off ? '.55' : '';
  }
  const defaultTools = pv => { const st = C.cfg.settings; return pv !== 'cli' ? st.api_permission !== 'off' : !!st.tools; };
  // اختيارات الشريط تُحفظ: في المحادثة (workspace_json) إن وُجدت، وإلا مسودةً في الجلسة (تبقى بعد F5)
  async function saveWs(patch) {
    C.ws = Object.assign({}, C.ws, patch); paintTools();
    C.wsDraft = Object.assign({}, C.ws);
    try { sessionStorage.setItem('chWsDraft', JSON.stringify(C.wsDraft)); } catch (err) { /* */ }
    if (C.conv && C.conv.uuid) {
      try { const c = await api('PATCH', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid), { workspace: C.ws }); C.conv.workspace = c.workspace; }
      catch (err) { toast(err.message, 'err'); }
    }
  }
  try { C.wsDraft = JSON.parse(sessionStorage.getItem('chWsDraft') || 'null'); } catch (err) { C.wsDraft = null; }
  el('chPerm').onchange = () => {
    const v = el('chPerm').value;
    if (v === 'auto' && !confirm('⚠️ وضع «تلقائي» ينفّذ التعديلات والأوامر داخل المجلد دون أن يسألك (عدا git push وذكر الملفات الحساسة)' +
      (C.provider === 'cli' ? '،\nبأدوات Claude Code الكاملة (Bash · Edit · Write) وبصلاحيات مستخدمك في WSL — شبكة أمان لا صندوق رمل' : '') +
      '.\nاستعمله في المشاريع الموثوقة فقط. متابعة؟')) { paintTools(); return; }
    saveWs({ permission: v });
  };
  el('chEnv').onchange = () => saveWs({ env: el('chEnv').value });
  el('chFolder').onchange = async () => {
    const v = el('chFolder').value, cur = (C.ws || {}).root;
    if (v === '__add') {
      const p = (prompt('مسار المجلد (ويندوز مثل C:\\my-project أو لينكس مثل /home/me/app):', '') || '').trim();
      if (!p) { paintTools(); return; }
      const folders = ((C.cfg.api_tools || {}).folders || []).map(f => f.path);
      try { await api('PUT', '/api/chat/settings', { api_folders: folders.concat([p]) }); await refreshCfg(); toast('أُضيف المجلد', 'ok'); saveWs({ root: p }); }
      catch (err) { toast(err.message, 'err'); paintTools(); }
      return;
    }
    if (v === '__del') {
      if (!cur || !confirm('إزالة «' + cur + '» من قائمة المجلدات؟ (لا يُحذف شيء من القرص)')) { paintTools(); return; }
      const st = C.cfg.settings;
      if (cur === st.api_tools_root) { toast('هذا هو المجلد الافتراضي؛ غيّره من ⚙ الإعدادات أولاً', 'warn'); paintTools(); return; }
      const rest = ((C.cfg.api_tools || {}).folders || []).map(f => f.path).filter(f => f !== cur && f !== st.api_tools_root);
      try { await api('PUT', '/api/chat/settings', { api_folders: rest }); await refreshCfg(); toast('أُزيل من القائمة', 'ok'); saveWs({ root: st.api_tools_root }); }
      catch (err) { toast(err.message, 'err'); paintTools(); }
      return;
    }
    saveWs({ root: v });
  };
  const currentModel = () => el('chModel').value === '__custom' ? el('chModelCustom').value.trim() : el('chModel').value;
  function manageAccounts() {
    window.HubProviders.open(async () => { C.modelLists = {}; try { await refreshCfg(); } catch (err) { return; } if (!curAccount()) { C.account = 'cli:default'; C.provider = 'cli'; paintModels(null); } paintAccounts(); loadModelList(curAccount() || {}); paintTools(); });
  }
  el('chAccount').onchange = () => {
    const v = el('chAccount').value;
    if (v === '__manage') { el('chAccount').value = C.account; manageAccounts(); return; }
    const was = C.provider, model = currentModel();
    C.account = v; C.provider = v.split(':')[0]; C.tools = defaultTools(C.provider);
    paintModels(isClaude(was) && isClaude(C.provider) ? model : null); paintTools(); paintUsage();
    if (!currentModel()) el('chModelCustom').focus();
  };
  el('chModel').onchange = () => { el('chModelCustom').classList.toggle('hidden', el('chModel').value !== '__custom'); if (el('chModel').value === '__custom') el('chModelCustom').focus(); };

  // ── فتح محادثة ───────────────────────────────────────────────────────────────
  function newChat(project) {
    if (C.streaming) { toast('أوقف التوليد أو انتظره أولاً', 'warn'); return; }
    if (C.wsDraft) C.wsDraft.permission = null;          // محادثة جديدة ⇒ الصلاحية الافتراضية (قراءة فقط)
    C.conv = null; C.atts = []; C.draftProject = project != null ? project : (C.project && C.project !== 'general' ? C.project : C.draftProject || '');
    el('chMsgs').innerHTML = '<div class="text-center text-slate-500 py-16"><div class="text-4xl mb-3">💬</div><div class="text-lg text-slate-300 mb-1">بماذا نبدأ؟</div>' +
      '<div class="text-sm">يُحقن تلقائياً: الذاكرة العامة وذاكرة الحساب + تعليمات المشروع وذاكرته وملفات معرفته.</div></div>';
    el('chTitle').textContent = 'محادثة جديدة'; el('chDelete').classList.add('hidden'); el('chExtract').classList.add('hidden');
    el('chProject').value = C.draftProject; paintHeader(); paintControls(null); paintAtts(); paintBanner(); loadList();
    el('chInput').focus();
  }
  async function openConv(uuid) {
    if (C.streaming && (!C.conv || C.conv.uuid !== uuid)) { toast('الرد ما زال يُولَّد؛ يكمل في الخلفية', 'info'); }
    let c;
    try { c = await api('GET', '/api/archive/conversations/' + encodeURIComponent(uuid)); } catch (err) { toast(err.message, 'err'); return; }
    detachLive();
    C.conv = c; C.atts = [];
    const running = c.messages.find(m => m.meta && m.meta.status === 'streaming');
    c.messages = c.messages.filter(m => !(m.meta && m.meta.status === 'streaming' && !m.meta.continuing));
    el('chTitle').textContent = c.name || '(بلا عنوان)';
    el('chDelete').classList.toggle('hidden', c.origin !== 'hub'); el('chExtract').classList.remove('hidden');
    el('chProject').value = c.project_uuid || '';
    paintControls({ provider: c.provider, account: c.account, model: c.model, effort: c.effort, ws: c.workspace || null });
    C.shownFrom = Math.max(0, c.messages.length - PAGE);
    paintMessages(); toBottom(); paintHeader(); paintAtts(); loadList(); paintBanner();
    if (running) attachLive(uuid, 0);
  }
  function paintMessages() {
    const c = C.conv, box = el('chMsgs');
    const older = C.shownFrom > 0 ? '<div class="text-center"><button id="chOlder" class="btn bg-slate-800 hover:bg-slate-700 text-xs">عرض ' + Math.min(PAGE, C.shownFrom) + ' رسالة أقدم (' + C.shownFrom + ' مخفية)</button></div>' : '';
    const origin = c.origin !== 'hub' ? '<div class="text-xs text-slate-500 text-center">🗄 محادثة من أرشيف Claude Desktop — أكمِلها من الأسفل؛ تاريخها كله يُمرَّر للنموذج.</div>' : '';
    box.innerHTML = origin + older + c.messages.slice(C.shownFrom).map(msgHtml).join('') +
      (c.messages.length ? '' : '<div class="text-center text-slate-500 py-16">لا رسائل بعد.</div>');
    bindMsgs(box); paintActions();
    const o = el('chOlder');
    if (o) o.onclick = () => { const s = el('chScroll'), h = s.scrollHeight; C.shownFrom = Math.max(0, C.shownFrom - PAGE); paintMessages(); s.scrollTop = s.scrollHeight - h; };
  }
  async function paintHeader() {
    const puid = C.conv ? C.conv.project_uuid : el('chProject').value;
    el('chProjChip').textContent = '📁 ' + (C.conv ? (C.conv.project_name || 'محادثة عامة') : projName(puid));
    const b = el('chCtx');
    if (!C.conv || !C.conv.messages.length) { b.textContent = '🧩 السياق يُحقن عند أول رسالة'; b.dataset.ready = ''; return; }
    try {
      const ctx = await api('GET', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/context');
      const p = ctx.parts, bits = [];
      if (p.global_memory || p.account_memory_files) bits.push('ذاكرة عامة' + (p.account_memory_files ? ' +' + p.account_memory_files + ' ملف' : ''));
      if (p.project_instructions) bits.push('تعليمات');
      if (p.project_memory || p.project_memory_files) bits.push('ذاكرة المشروع');
      if (p.knowledge_files) bits.push(p.knowledge_files + ' ملف معرفة');
      if (p.knowledge_omitted.length) bits.push(p.knowledge_omitted.length + ' لم يُحقن');
      b.textContent = '🧩 ' + (bits.join(' · ') || 'بلا سياق') + ' · ' + Math.round(ctx.chars / 1000) + 'K';
      b.dataset.ready = '1';
    } catch (err) { b.textContent = '🧩 —'; }
  }
  el('chCtx').onclick = async () => {
    if (!C.conv || !el('chCtx').dataset.ready) { toast('يُبنى السياق عند أول رسالة في المحادثة', 'info'); return; }
    const show = ctx => modal('🧩 السياق المحقون', '<div class="text-xs text-slate-400 mb-2">بُني ' + e(H().fmt(ctx.built_at)) + ' · ' + ctx.chars.toLocaleString() + ' محرفاً. ' +
        'يبقى ثابتاً طوال المحادثة (لصالح الكاش) حتى تحدّثه.</div>' +
        (ctx.parts.knowledge_omitted.length ? '<div class="text-xs text-amber-300 mb-2">لم يُحقن نصاً لكبره: ' + ctx.parts.knowledge_omitted.map(x => e(x.filename)).join('، ') +
          ' — رفع حد «ملفات المعرفة» من الإعدادات أو فعّل أدوات القراءة.</div>' : '') +
        '<pre class="mono text-xs whitespace-pre-wrap bg-slate-950 border border-slate-800 rounded p-3" dir="auto" style="max-height:60vh;overflow:auto">' + e(ctx.text) + '</pre>',
      '<button id="mRefresh" class="btn text-slate-950" style="background:' + ORANGE + '">تحديث السياق الآن</button>', m => {
        m.querySelector('#mRefresh').onclick = async () => {
          try { const c2 = await api('POST', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/context/refresh'); toast('حُدّث السياق', 'ok'); closeModal(); show(c2); paintHeader(); }
          catch (err) { toast(err.message, 'err'); }
        };
      });
    try { show(await api('GET', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/context')); } catch (err) { toast(err.message, 'err'); }
  };
  el('chTitle').onclick = async () => {
    if (!C.conv) return;
    const name = prompt('اسم المحادثة:', C.conv.name || '');
    if (name == null) return;
    try { const c = await api('PATCH', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid), { name }); C.conv.name = c.name; el('chTitle').textContent = c.name || '(بلا عنوان)'; loadList(); }
    catch (err) { toast(err.message, 'err'); }
  };
  el('chProject').onchange = async () => {
    const v = el('chProject').value;
    if (!C.conv) { C.draftProject = v; paintHeader(); return; }
    if (C.conv.messages.length && !confirm('نقل المحادثة إلى «' + projName(v) + '»؟ سيُعاد بناء السياق المحقون عند الرسالة التالية.')) { el('chProject').value = C.conv.project_uuid || ''; return; }
    try {
      const c = await api('PATCH', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid), { project: v });
      C.conv.project_uuid = c.project_uuid; C.conv.project_name = c.project_name; paintHeader(); loadList();
    } catch (err) { toast(err.message, 'err'); el('chProject').value = C.conv.project_uuid || ''; }
  };
  el('chDelete').onclick = async () => {
    if (!C.conv || !confirm('حذف المحادثة «' + (C.conv.name || '') + '» نهائياً؟ (مرفقاتها تُنقل إلى data/trash)')) return;
    try { await api('DELETE', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid)); toast('حُذفت المحادثة', 'ok'); newChat(); }
    catch (err) { toast(err.message, 'err'); }
  };

  async function ensureConv() {
    if (C.conv) return C.conv;
    const c = await api('POST', '/api/chat/conversations', { project: el('chProject').value });
    C.conv = c; el('chDelete').classList.remove('hidden'); el('chExtract').classList.remove('hidden');
    return c;
  }

  // ── المرفقات ─────────────────────────────────────────────────────────────────
  function paintAtts() {
    el('chAtts').innerHTML = C.atts.map((a, i) =>
      '<span class="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-xs">' +
        (a.kind === 'image' && a.preview ? '<img src="' + a.preview + '" style="height:28px;border-radius:4px">' : '<span>' + (a.kind === 'image' ? '🖼' : '📄') + '</span>') +
        '<span dir="auto" class="truncate" style="max-width:160px">' + e(a.filename) + '</span>' +
        '<span class="text-slate-500">' + (a.uploading ? '…' : a.error ? '⚠️' : H().size(a.size)) + '</span>' +
        '<button data-i="' + i + '" class="chAttDel text-slate-400 hover:text-red-300">✕</button></span>').join('');
    root.querySelectorAll('.chAttDel').forEach(b => b.onclick = async () => {
      const a = C.atts[+b.dataset.i]; C.atts.splice(+b.dataset.i, 1); paintAtts();
      if (a && a.id) api('DELETE', '/api/chat/attachments/' + a.id).catch(() => {});
    });
  }
  async function addFiles(files) {
    files = Array.from(files || []);
    if (!files.length) return;
    try { await ensureConv(); } catch (err) { toast(err.message, 'err'); return; }
    await Promise.all(files.map(async f => {
      const name = f.name && f.name !== 'image.png' ? f.name : 'لصق-' + new Date().toISOString().slice(11, 19).replace(/:/g, '') + '.' + ((f.type.split('/')[1] || 'png').replace('jpeg', 'jpg'));
      const a = { filename: name, size: f.size, kind: /^image\//.test(f.type) ? 'image' : 'text', uploading: true,
                  preview: /^image\//.test(f.type) ? URL.createObjectURL(f) : null };
      C.atts.push(a); paintAtts();
      try {
        const r = await raw('POST', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/attachments?filename=' + encodeURIComponent(name), f);
        Object.assign(a, r, { uploading: false });
      } catch (err) { C.atts.splice(C.atts.indexOf(a), 1); toast(name + ': ' + err.message, 'err'); }
      paintAtts();
    }));
  }
  el('chAttach').onclick = () => { el('chFile').value = ''; el('chFile').click(); };
  el('chFile').onchange = ev => addFiles(ev.target.files);
  el('chInput').addEventListener('paste', ev => {
    const files = Array.from((ev.clipboardData && ev.clipboardData.files) || []);
    if (files.length) { ev.preventDefault(); addFiles(files); }
  });
  let dragDepth = 0;
  el('chMain').addEventListener('dragenter', ev => { if (ev.dataTransfer && Array.from(ev.dataTransfer.types).includes('Files')) { dragDepth++; el('chDrop').classList.remove('hidden'); } });
  el('chMain').addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; el('chDrop').classList.add('hidden'); } });
  el('chMain').addEventListener('dragover', ev => ev.preventDefault());
  el('chMain').addEventListener('drop', ev => { ev.preventDefault(); dragDepth = 0; el('chDrop').classList.add('hidden'); addFiles(ev.dataTransfer.files); });

  // ── الإرسال والبث ────────────────────────────────────────────────────────────
  const input = el('chInput');
  input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, window.innerHeight * 0.4) + 'px'; });
  input.addEventListener('keydown', ev => { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); send(); } });
  el('chSend').onclick = () => (C.streaming ? stop() : send());

  function setStreaming(on) {
    C.streaming = on;
    const b = el('chSend');
    b.textContent = on ? '⏹ إيقاف' : 'إرسال ↵';
    b.style.background = on ? '#7f1d1d' : ORANGE; b.style.color = on ? '#fecaca' : '#0f172a';
    clearInterval(C.timer);
    if (on) { const t0 = Date.now(); C.timer = setInterval(() => { el('chStatus').textContent = 'يُولِّد… ' + Math.round((Date.now() - t0) / 1000) + 'ث'; }, 500); }
    else { el('chStatus').textContent = ''; paintActions(); }
  }
  async function readSSE(resp, onEvent) {
    const reader = resp.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let k;
      while ((k = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
        const data = chunk.split('\n').filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join('\n');
        if (data) { try { onEvent(JSON.parse(data)); } catch (err) { console.error(err); } }
      }
    }
  }

  // رسالة قيد البث: كتل حيّة تُستبدل بالعرض النهائي عند done
  function liveStart(convUuid) {
    const wrap = document.createElement('div');
    wrap.className = 'chMsg px-1';
    wrap.innerHTML = '<div class="text-xs mb-1 flex gap-2"><span class="chWho font-bold" style="color:' + ORANGE + '">' + (isClaude(C.provider) ? 'Claude' : '<span dir="ltr">' + e(modelName(currentModel())) + '</span>') + '</span><span class="chLiveStatus text-slate-500"></span></div><div class="chLiveBody caret"></div>';
    el('chMsgs').appendChild(wrap);
    C.live = { conv: convUuid, wrap, body: wrap.querySelector('.chLiveBody'), blocks: [], raf: 0, closed: false };
    return C.live;
  }
  function liveBlockEl(L, ev) {
    const t = ev.block.type, d = document.createElement('div');
    if (t === 'text') { d.className = 'md'; d.dir = 'auto'; d.style.wordBreak = 'break-word'; }
    else if (t === 'thinking') d.innerHTML = '<details class="rounded-lg border my-2 text-sm" style="border-color:#334155;background:#0b1220"><summary class="cursor-pointer px-3 py-1.5 text-slate-400">💭 <span class="lt">يفكّر…</span></summary><div class="px-3 pb-3 text-slate-400 whitespace-pre-wrap" dir="auto" style="font-size:13px;max-height:300px;overflow:auto"></div></details>';
    else if (t === 'tool_use' && L.apiTools) return null;
    else if (t === 'tool_use') d.innerHTML = '<details class="rounded-lg border my-2 text-sm" style="border-color:#334155;background:#0b1220"><summary class="cursor-pointer px-3 py-1.5 text-slate-400">🔧 <span class="mono" dir="ltr">' + e(ev.block.name || 'أداة') + '</span> <span class="lt"></span></summary><pre class="mono text-xs p-3 whitespace-pre-wrap" dir="ltr" style="max-height:300px;overflow:auto"></pre></details>';
    else return null;
    L.body.appendChild(d);
    return d;
  }
  function paintLiveTools(L) {
    if (!L.tools) return;
    const d = L.toolsEl.querySelector('details.chTl'), open = d ? d.open : true;
    L.toolsEl.innerHTML = toolsHtml(L.tools, false, open);
    if (nearBottom()) toBottom();
  }
  // بطاقة الموافقة داخل فقاعة الرد (Ask، أو تصعيد في Auto): معاينة الـ diff أو الأمر + «موافقة» / «رفض»
  function approvalCard(L, ev) {
    const c = (L.tools || []).find(x => x.id === ev.tool_use_id); if (c) { c.awaiting = true; paintLiveTools(L); }
    const d = document.createElement('div');
    d.className = 'chAppr rounded-lg border my-2 text-xs'; d.dataset.aid = ev.approval_id;
    d.style.cssText = 'border-color:#b45309;background:#1c1206';
    const mins = Math.max(1, Math.round((ev.expires_at - Date.now()) / 60000));
    d.innerHTML = '<div class="px-3 pt-2 font-semibold text-amber-200" dir="auto">✋ يطلب النموذج موافقتك: ' + (TOOL_ICON[ev.name] || '🔧') +
        ' <span class="mono" dir="ltr">' + e(ev.name) + '</span> <span class="mono text-slate-300" dir="ltr">' + e(ev.name === 'run_command' || ev.name === 'Bash' ? '' : ev.target || '') + '</span>' +
        (ev.info ? ' <span class="text-slate-400">(' + e(ev.info) + ')</span>' : '') + '</div>' +
      (ev.escalate ? '<div class="px-3 text-amber-300" dir="auto">⚠️ يتطلب موافقة يدوية حتى في الوضع التلقائي: ' + e(ev.escalate) + '</div>' : '') +
      '<div class="px-3">' + (ev.diff != null ? udiffHtml(ev.diff) : cmdHtml(ev)) + '</div>' +
      '<div class="flex items-center gap-2 px-3 pb-2 pt-1 flex-wrap"><button class="chOk btn text-slate-950 font-semibold" style="background:#10b981">✓ موافقة</button>' +
        '<button class="chNo btn bg-red-950 hover:bg-red-900 text-red-200">✕ رفض</button>' +
        '<span class="text-slate-500">المجلد: <span class="mono" dir="ltr">' + e(ev.root || '') + '</span> · بلا رد خلال ' + mins + ' دقيقة يُعدّ رفضاً</span></div>';
    L.body.appendChild(d);
    const decide = async decision => {
      d.querySelectorAll('button').forEach(b => { b.disabled = true; b.style.opacity = '.5'; });
      try { await api('POST', '/api/chat/conversations/' + encodeURIComponent(L.conv) + '/tool-approval', { approval_id: ev.approval_id, decision }); }
      catch (err) { toast(err.message, 'err'); d.querySelectorAll('button').forEach(b => { b.disabled = false; b.style.opacity = ''; }); }
    };
    d.querySelector('.chOk').onclick = () => decide('approve');
    d.querySelector('.chNo').onclick = () => decide('reject');
    if (nearBottom()) toBottom();
  }
  function onEvent(ev) {
    const L = C.live;
    if (typeof ev.i === 'number') C.lastI = ev.i + 1;
    if (!L) return;
    if (ev.type === 'start') {
      if (C.conv && ev.name && !C.conv.name) { C.conv.name = ev.name; el('chTitle').textContent = ev.name; }
      L.apiTools = !!ev.tools; L.mode = ev.mode || 'new';          // API و CLI: الأدوات شاراتٌ (tool_start/tool_end) لا كتل
      L.replaceId = ev.replaces || (ev.mode === 'continue' ? ev.assistant_message_id : null);
      if (ev.mode === 'continue') L.wrap.querySelector('.chLiveStatus').textContent = '▶ يستأنف…';
      return;
    }
    if (ev.type === 'tool_start' || ev.type === 'tool_end') {
      if (!L.tools) { L.tools = []; const d = document.createElement('div'); L.body.prepend(d); L.toolsEl = d; }
      let c = L.tools.find(x => x.id === ev.id);
      if (!c) { c = { id: ev.id }; L.tools.push(c); }
      const { type, i, ...rest } = ev;
      Object.assign(c, rest, { info: ev.info || '', pending: ev.type === 'tool_start', awaiting: false });
      paintLiveTools(L);
      return;
    }
    if (ev.type === 'tool_approval_required') { approvalCard(L, ev); return; }
    if (ev.type === 'tool_approval_resolved') {
      const card = L.body.querySelector('.chAppr[data-aid="' + CSS.escape(ev.approval_id) + '"]');
      if (card) card.remove();
      const c = (L.tools || []).find(x => x.id === ev.tool_use_id); if (c) { c.awaiting = false; c.approval = ev.decision; paintLiveTools(L); }
      return;
    }
    if (ev.type === 'account') { C.account = ev.account; paintAccounts(); toast(ev.message, 'warn'); L.blocks.forEach(b => b && b.el && b.el.remove()); L.blocks = []; return; }
    if (ev.type === 'status') { L.wrap.querySelector('.chLiveStatus').textContent = ev.text; return; }
    if (ev.type === 'block_start') { L.blocks[ev.index] = { type: ev.block.type, text: '', el: liveBlockEl(L, ev) }; return; }
    const b = L.blocks[ev.index];
    const stick = nearBottom();
    if (ev.type === 'delta' && b && b.el) {
      b.text += ev.text;
      if (b.type === 'text') {
        if (!L.raf) L.raf = requestAnimationFrame(() => { L.raf = 0; L.blocks.forEach(x => { if (x && x.type === 'text' && x.dirty) { x.el.innerHTML = md(x.text); x.dirty = false; } }); if (nearBottom()) toBottom(); });
        b.dirty = true;
      } else if (b.type === 'thinking') { b.el.querySelector('div').textContent = b.text; }
      else if (b.type === 'tool_use') { b.el.querySelector('pre').textContent = b.text; }
    } else if (ev.type === 'block_stop' && b && b.el) {
      if (b.type === 'thinking') b.el.querySelector('.lt').textContent = b.text ? 'تفكير' : 'فكّر (النص غير معروض)';
    } else if (ev.type === 'tool_result' && L.apiTools) {
      /* أدوات المشروع تظهر شاراتٍ (tool_start/tool_end) لا كتلاً */
    } else if (ev.type === 'tool_result') {
      const d = document.createElement('div');
      d.innerHTML = '<details class="rounded-lg border my-2 text-sm" style="border-color:' + (ev.is_error ? '#7f1d1d' : '#334155') + ';background:#0b1220"><summary class="cursor-pointer px-3 py-1.5 text-slate-400">📤 نتيجة أداة' + (ev.is_error ? ' ⚠️' : '') + '</summary><pre class="mono text-xs p-3 whitespace-pre-wrap" dir="ltr" style="max-height:300px;overflow:auto"></pre></details>';
      d.querySelector('pre').textContent = ev.text || '(فارغة)';
      L.body.appendChild(d);
    } else if (ev.type === 'error') {
      toast(ev.message, 'err');
    } else if (ev.type === 'warning') {
      toast(ev.message, 'warn');
    } else if (ev.type === 'done') {
      L.closed = true;
      const m = ev.message;
      if (C.conv && C.conv.uuid === L.conv) {
        for (const id of [L.replaceId, m.id]) {        // إعادة المحاولة تحل محل الرد القديم؛ الاستئناف يحدّث الرد نفسه
          if (!id) continue;
          const k = C.conv.messages.findIndex(x => x.id === id); if (k >= 0) C.conv.messages.splice(k, 1);
          el('chMsgs').querySelectorAll('.chMsg[data-id="' + CSS.escape(id) + '"]').forEach(n => { if (n !== L.wrap) n.remove(); });
        }
        C.conv.messages.push(m);
        const tmp = document.createElement('div'); tmp.innerHTML = msgHtml(m);
        const node = tmp.firstChild; L.wrap.replaceWith(node); bindMsgs(node);
        const pending = C.conv.messages.find(x => x._pending); if (pending) delete pending._pending;
      }
      C.live = null;
      setTimeout(paintActions, 0);
      refreshUsage();
    }
    if (stick) toBottom();
  }
  function detachLive() { if (C.live && C.live.abort) C.live.abort.abort(); C.live = null; setStreaming(false); }

  async function attachLive(uuid, start) {
    const L = liveStart(uuid);
    L.abort = new AbortController();
    setStreaming(true); toBottom();
    try {
      const r = await fetch('/api/chat/conversations/' + encodeURIComponent(uuid) + '/live?start=' + (start || 0), { signal: L.abort.signal });
      if (r.ok) await readSSE(r, onEvent);
      else { L.wrap.remove(); if (C.live === L) C.live = null; }          // لا توليد جارٍ (أُعيد تشغيل اللوحة): لا إعادة محاولة
    } catch (err) { if (err.name !== 'AbortError') toast(err.message, 'err'); }
    if (C.live === L) { L.wrap.remove(); C.live = null; if (C.conv && C.conv.uuid === uuid) openConv(uuid); }
    if (!C.live) setStreaming(false);
  }

  const toolBody = () => ({ permission: C.ws.permission, env: C.ws.env, root: C.ws.root });     // API و CLI
  async function send() {
    if (C.streaming) return;
    const text = input.value.trim();
    if (C.atts.some(a => a.uploading)) { toast('انتظر اكتمال رفع المرفقات', 'warn'); return; }
    const atts = C.atts.filter(a => a.id);
    if (!text && !atts.length) return;
    const model = currentModel();
    if (!model) { toast('اختر الموديل أو اكتب اسمه', 'warn'); el('chModelCustom').focus(); return; }
    let conv;
    try { conv = await ensureConv(); } catch (err) { toast(err.message, 'err'); return; }
    const body = Object.assign({ text, attachment_ids: atts.map(a => a.id), provider: C.provider, account: C.account, model, effort: el('chEffort').value }, toolBody());
    const L0 = el('chMsgs').querySelector('.py-16'); if (L0 && !conv.messages.length) el('chMsgs').innerHTML = '';
    const um = { id: 'pending', sender: 'human', created_at: new Date().toISOString().slice(0, 19), text, _pending: true,
                 blocks: [{ type: 'text', text }].filter(b => b.text).concat(atts.map(a => ({ type: 'file', kind: a.kind, title: a.filename, attachment_id: a.id }))) };
    const tmp = document.createElement('div'); tmp.innerHTML = msgHtml(um); const unode = tmp.firstChild;
    el('chMsgs').appendChild(unode); bindMsgs(unode);
    input.value = ''; input.style.height = 'auto'; const keepAtts = C.atts; C.atts = []; paintAtts();
    const L = liveStart(conv.uuid);
    L.abort = new AbortController();
    setStreaming(true); toBottom(); C.lastI = 0;
    let resp;
    try {
      resp = await fetch('/api/chat/conversations/' + encodeURIComponent(conv.uuid) + '/messages', {
        method: 'POST', headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: L.abort.signal });
    } catch (err) { resp = null; toast(err.message, 'err'); }
    if (!resp || !resp.ok) {
      let msg = resp ? 'HTTP ' + resp.status : 'تعذّر الاتصال';
      try { const d = await resp.json(); msg = d.detail || msg; } catch (err) { /* */ }
      if (resp) toast(msg, 'err');
      unode.remove(); L.wrap.remove(); C.live = null; input.value = text; C.atts = keepAtts; paintAtts(); setStreaming(false);
      return;
    }
    let startEv = null;
    try { await readSSE(resp, ev => { if (ev.type === 'start') { startEv = ev; um.id = ev.user_message_id; unode.dataset.id = ev.user_message_id; C.conv.messages.push(um); } onEvent(ev); }); }
    catch (err) { if (err.name !== 'AbortError') toast('انقطع البث؛ يكمل التوليد في الخلفية — أعد فتح المحادثة', 'warn'); }
    if (C.live === L) {          // انقطع قبل done: إعادة الاشتراك من آخر حدث
      L.wrap.remove(); C.live = null;
      if (startEv && C.conv && C.conv.uuid === conv.uuid) { attachLive(conv.uuid, 0); return; }
    }
    setStreaming(false);
    if (C.conv && C.conv.uuid === conv.uuid) { paintHeader(); }
    refreshCfg().then(loadList);
  }
  async function stop() {
    if (!C.conv) return;
    const uuid = C.conv.uuid, L = C.live;
    el('chStatus').textContent = 'يوقف…';
    try { await api('POST', '/api/chat/conversations/' + encodeURIComponent(uuid) + '/stop'); } catch (err) { toast(err.message, 'err'); }
    // الخادم يعيد بعد حفظ الرد الجزئي؛ إن تأخر حدث done في البث نحرّر الخانة ونعيد تحميل المحادثة
    setTimeout(() => {
      if (L && !L.closed && C.live === L) { try { L.abort && L.abort.abort(); } catch (err) { /* */ } L.closed = true; L.wrap.remove(); C.live = null; setStreaming(false);
        if (C.conv && C.conv.uuid === uuid) openConv(uuid); }
    }, 1500);
  }

  // إعادة المحاولة والاستئناف: بث في فقاعة حية بلا رسالة مستخدم جديدة
  async function streamAction(kind) {
    if (C.streaming || !C.conv) return;
    const conv = C.conv, last = conv.messages[conv.messages.length - 1];
    if (!last) return;
    const model = currentModel();
    if (kind === 'retry' && !model) { toast('اكتب اسم الموديل المخصص', 'warn'); return; }
    const body = kind === 'retry' ? Object.assign({ provider: C.provider, account: C.account, model, effort: el('chEffort').value }, toolBody()) : {};
    root.querySelectorAll('.chActs').forEach(x => x.remove());
    const oldNode = el('chMsgs').querySelector('.chMsg[data-id="' + CSS.escape(last.id) + '"]');
    if (kind === 'retry' && oldNode) oldNode.style.display = 'none';
    const L = liveStart(conv.uuid);
    L.abort = new AbortController();
    setStreaming(true); toBottom(); C.lastI = 0;
    let resp;
    try {
      resp = await fetch('/api/chat/conversations/' + encodeURIComponent(conv.uuid) + '/' + kind, {
        method: 'POST', headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: L.abort.signal });
    } catch (err) { resp = null; toast(err.message, 'err'); }
    if (!resp || !resp.ok) {
      let msg = resp ? 'HTTP ' + resp.status : 'تعذّر الاتصال';
      try { const d = await resp.json(); msg = d.detail || msg; } catch (err) { /* */ }
      if (resp) toast(msg, 'err');
      L.wrap.remove(); C.live = null; if (oldNode) oldNode.style.display = ''; setStreaming(false); paintActions();
      return;
    }
    let started = false;
    try { await readSSE(resp, ev => { if (ev.type === 'start') started = true; onEvent(ev); }); }
    catch (err) { if (err.name !== 'AbortError') toast('انقطع البث؛ يكمل التوليد في الخلفية — أعد فتح المحادثة', 'warn'); }
    if (C.live === L && !L.closed) {
      L.wrap.remove(); C.live = null;
      if (started && C.conv && C.conv.uuid === conv.uuid) { openConv(conv.uuid); return; }
    }
    setStreaming(false); paintActions();
    refreshCfg().then(loadList);
  }

  // ── نافذة منبثقة ─────────────────────────────────────────────────────────────
  function modal(title, body, footer, onMount, wide) {
    const m = el('chModal');
    m.innerHTML = '<div class="rounded-xl border border-slate-700 bg-slate-900 w-full flex flex-col" style="max-width:' + (wide ? '1200px' : '860px') + ';max-height:92vh">' +
      '<div class="px-4 py-3 border-b border-slate-800 flex items-center gap-2"><div class="font-bold text-slate-50">' + title + '</div>' +
      '<button id="mClose" class="btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">✕</button></div>' +
      '<div class="p-4 overflow-y-auto flex-1 min-h-0">' + body + '</div>' +
      (footer ? '<div class="px-4 py-3 border-t border-slate-800 flex items-center gap-2 flex-wrap">' + footer + '</div>' : '') + '</div>';
    m.classList.remove('hidden');
    m.querySelector('#mClose').onclick = closeModal;
    m.onclick = ev => { if (ev.target === m) closeModal(); };
    if (onMount) onMount(m);
  }
  function closeModal() { el('chModal').classList.add('hidden'); el('chModal').innerHTML = ''; }

  // ── الاستهلاك والرصيد ────────────────────────────────────────────────────────
  const usd = x => '$' + (+x || 0).toFixed(2);
  const ktok = n => (n || 0) >= 1e6 ? ((n / 1e6).toFixed(1) + 'M') : (Math.round((n || 0) / 1000) + 'K');
  async function refreshUsage() {
    try { C.usage = await api('GET', '/api/chat/usage'); C.usageAcc = (await api('GET', '/api/chat/usage/accounts')).accounts; } catch (err) { C.usage = C.usage || null; C.usageAcc = C.usageAcc || {}; }
    paintUsage();
  }
  function paintUsage() {
    const b = el('chUsage'), U = C.usage;
    if (!b) return;
    if (!U) { b.classList.add('hidden'); return; }
    b.classList.remove('hidden');
    let warn = false;
    if (!['cli:default', 'api:anthropic'].includes(C.account)) {
      const a = (C.usageAcc || {})[C.account] || { today_tokens: 0, usd: 0 };
      b.textContent = '📊 اليوم: ' + ktok(a.today_tokens) + ' توكن' + (a.usd ? ' · 7 أيام: ' + usd(a.usd) : '');
    } else if (C.provider === 'api') {
      const a = U.api;
      b.textContent = (a.remaining_usd != null ? '💰 المتبقي: ' + usd(a.remaining_usd) : '💰 الرصيد غير مضبوط') + ' · اليوم: ' + usd(a.today_usd);
      warn = a.remaining_pct != null && a.remaining_pct < 20;
    } else {
      const t = U.cli.today;
      b.textContent = '📊 اليوم: ' + ktok(t.total) + ' توكن' + (t.cache_pct != null ? ' (كاش ' + Math.round(t.cache_pct) + '%)' : '');
      const rl = U.cli.rate_limit, info = rl && rl.info;
      warn = !!(info && info.status && info.status !== 'allowed');
    }
    b.style.background = warn ? '#78350f' : ''; b.style.color = warn ? '#fde68a' : '';
  }
  function resetText(ts) {
    if (!ts) return '';
    try { return new Date(ts * 1000).toLocaleString('ar', { dateStyle: 'medium', timeStyle: 'short' }); } catch (err) { return String(ts); }
  }
  function otherUsage(row, tbl, tokCols) {
    const rows = Object.entries(C.usageAcc || {}).filter(([ref]) => !['cli:default', 'api:anthropic'].includes(ref));
    if (!rows.length) return '';
    return '<div class="rounded-lg border border-slate-800 p-3"><div class="font-semibold">الحسابات الأخرى — آخر 7 أيام</div>' +
      tbl(['الحساب', 'ردود', 'إدخال', 'إخراج', 'كتابة كاش', 'قراءة كاش', 'التكلفة'], rows.map(([ref, x]) => row(['<span dir="auto">' + e(x.label || ref) + '</span>', x.messages, ...tokCols(x),
        x.usd ? usd(x.usd) + (x.unpriced ? '+' : '') : '—'])).join('')) +
      '<div class="text-xs text-slate-500 mt-1">التكلفة تظهر لما أعاد المزوّد تكلفته أو له سعر في جدول الأسعار.</div></div>';
  }
  async function openUsage() {
    await refreshUsage();
    const U = C.usage; if (!U) { toast('تعذّر جلب الاستهلاك', 'err'); return; }
    const a = U.api, c = U.cli;
    const row = cells => '<tr class="border-t border-slate-800">' + cells.map(x => '<td class="px-2 py-1">' + x + '</td>').join('') + '</tr>';
    const head = cols => '<tr class="text-slate-400">' + cols.map(x => '<th class="px-2 py-1 text-right font-normal">' + x + '</th>').join('') + '</tr>';
    const tokCols = m => [ktok(m.input), ktok(m.output), ktok(m.cache_write), ktok(m.cache_read)];
    const apiRows = Object.entries(a.by_model).map(([m, x]) => row(['<span class="mono" dir="ltr">' + e(m) + '</span>', x.messages, ...tokCols(x), usd(x.usd)])).join('');
    const cliRows = Object.entries(c.by_model).map(([m, x]) => row(['<span class="mono" dir="ltr">' + e(m) + '</span>', x.messages, ...tokCols(x)])).join('');
    const rl = c.rate_limit || {}, info = rl.info || {}, win = info.unifiedWindows || {};
    const winTxt = Object.entries(win).map(([k, w]) => '<div>' + e({ five_hour: 'نافذة 5 ساعات', seven_day: 'نافذة 7 أيام' }[k] || k) + ': ' +
      Math.round((w.utilization || 0) * 100) + '% · ' + e(w.status || '') + (w.resetsAt ? ' · يتجدد ' + e(resetText(w.resetsAt)) : '') + '</div>').join('');
    const tbl = (h, rows) => rows ? '<table class="w-full text-xs mt-2">' + head(h) + rows + '</table>' : '<div class="text-xs text-slate-500 mt-2">لا استهلاك مسجّل.</div>';
    modal('💰 الاستهلاك والرصيد',
      '<div class="space-y-4 text-sm">' +
      '<div class="rounded-lg border border-slate-800 p-3"><div class="font-semibold">API (مفتاح Anthropic)</div>' +
        '<div class="grid grid-cols-3 gap-2 mt-2 text-xs">' +
          '<div>الرصيد الابتدائي: <b>' + (a.budget_usd ? usd(a.budget_usd) : '—') + '</b></div>' +
          '<div>المصروف منذ الضبط: <b>' + usd(a.spent_usd) + '</b></div>' +
          '<div>المتبقي: <b style="color:' + (a.remaining_pct != null && a.remaining_pct < 20 ? '#fbbf24' : '#a7f3d0') + '">' + (a.remaining_usd != null ? usd(a.remaining_usd) + ' (' + a.remaining_pct + '%)' : '—') + '</b></div>' +
          '<div>اليوم: <b>' + usd(a.today_usd) + '</b></div>' +
          '<div class="col-span-2 text-slate-500">' + (a.budget_set_at ? 'ضُبط الرصيد ' + e(H().fmt(a.budget_set_at)) : 'الجدول أدناه: آخر 7 أيام') + '</div></div>' +
        tbl(['الموديل', 'ردود', 'إدخال', 'إخراج', 'كتابة كاش', 'قراءة كاش', 'التكلفة'], apiRows) +
        (a.unpriced ? '<div class="text-xs text-amber-300 mt-1">' + a.unpriced + ' رد بموديل بلا سعر في الجدول (لم يُحسب).</div>' : '') +
        '<div class="flex gap-2 items-center mt-3"><span class="text-xs text-slate-400">تحديث الرصيد ($):</span>' +
          '<input id="uBudget" type="number" step="0.01" min="0" class="field text-xs" style="width:120px" dir="ltr" value="' + (a.budget_usd || '') + '">' +
          '<button id="uBudgetSave" class="btn text-slate-950 text-xs" style="background:' + ORANGE + '">حفظ (يبدأ العدّ من الآن)</button>' +
          '<button id="uBudgetZero" class="btn bg-slate-800 hover:bg-slate-700 text-xs">تصفير</button>' +
          '<a href="https://platform.claude.com/settings/billing" target="_blank" rel="noopener" class="text-xs underline mr-auto" style="color:' + ORANGE + '">صفحة الفوترة ↗</a></div>' +
        '<div class="text-xs text-slate-500 mt-1">التكلفة تقديرية من جدول الأسعار في ⚙ الإعدادات؛ الرقم الدقيق في صفحة الفوترة.</div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3"><div class="font-semibold">Claude CLI (الاشتراك) — آخر 7 أيام</div>' +
        '<div class="grid grid-cols-2 gap-2 mt-2 text-xs">' +
          '<div>اليوم: <b>' + ktok(c.today.total) + '</b> توكن' + (c.today.cache_pct != null ? ' · كاش ' + c.today.cache_pct + '%' : '') + '</div>' +
          '<div>هذا الأسبوع: <b>' + ktok(c.week.total) + '</b> توكن' + (c.week.cache_pct != null ? ' · كاش ' + c.week.cache_pct + '%' : '') + '</div></div>' +
        tbl(['الموديل', 'ردود', 'إدخال', 'إخراج', 'كتابة كاش', 'قراءة كاش'], cliRows) +
        '<div class="text-xs mt-3 space-y-1"><div class="text-slate-400">آخر حالة حد' + (rl.info_at ? ' (' + e(H().fmt(rl.info_at)) + ')' : '') + ':</div>' +
          (winTxt || '<div class="text-slate-500">لم تُسجَّل بعد؛ تظهر بعد أول رد عبر CLI.</div>') +
          (rl.limit_error ? '<div class="text-amber-300">⚠️ ' + e(rl.limit_error) + ' <span class="text-slate-500">(' + e(H().fmt(rl.limit_error_at)) + ')</span></div>' : '') +
        '</div></div>' + otherUsage(row, tbl, tokCols) + '</div>', '', m => {
        const q = id => m.querySelector('#' + id);
        const setBudget = async v => {
          try { await api('PUT', '/api/chat/settings', { api_budget_usd: v }); toast('حُدّث الرصيد', 'ok'); closeModal(); openUsage(); } catch (err) { toast(err.message, 'err'); }
        };
        q('uBudgetSave').onclick = () => { const v = parseFloat(q('uBudget').value); if (!(v >= 0)) { toast('أدخل مبلغاً صحيحاً', 'warn'); return; } setBudget(v); };
        q('uBudgetZero').onclick = () => { if (confirm('تصفير الرصيد؟ (يتوقف عرض المتبقي)')) setBudget(0); };
      });
  }
  el('chUsage').onclick = () => openUsage().catch(err => toast(err.message, 'err'));

  // ── الإعدادات ────────────────────────────────────────────────────────────────
  async function openSettings() {
    await refreshCfg(); await refreshUsage();
    C.prices = (C.usage && C.usage.prices) || {};
    const c = C.cfg, s = c.settings, defAcc = s.account || { cli: 'cli:default', api: 'api:anthropic' }[s.provider] || '';
    const opt = (v, cur, label) => '<option value="' + v + '"' + (v === cur ? ' selected' : '') + '>' + e(label || v) + '</option>';
    modal('⚙ إعدادات المحادثة',
      '<div class="space-y-4 text-sm">' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-1"><div class="font-semibold">Claude CLI (الاشتراك)</div>' +
        '<div class="text-xs text-slate-400 mono" dir="ltr">' + e(c.cli.path || 'غير موجود') + ' · ' + e(c.cli.version || '') + '</div>' +
        '<div class="text-xs text-slate-500">يعمل بتسجيل دخول claude الحالي؛ ANTHROPIC_API_KEY يُحذف من بيئته حتى لا يُحسب على API.</div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="flex items-center gap-2"><div class="font-semibold">الحسابات والنماذج</div>' +
        '<button id="sManage" class="btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">إدارة الحسابات</button></div>' +
        '<label class="flex items-start gap-2 text-xs text-slate-400"><input id="sFb" type="checkbox"' + (s.auto_fallback ? ' checked' : '') + '><span>عند بلوغ حساب حدّه، أعد الطلب تلقائياً بحساب آخر يقدّم الموديل نفسه. (قبل أن يبدأ الرد فقط، ويظهر لك التبديل)</span></label></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">مفتاح Anthropic API الأساسي</div>' +
        '<div class="text-xs text-slate-400">' + (c.api.key_set ? 'محفوظ: <span class="mono" dir="ltr">' + e(c.api.key_hint) + '</span>' : 'لا مفتاح محفوظ') +
          ' · يُحفظ في data/secrets.json (صلاحية 600) ولا يُعرض كاملاً أبداً.' + (c.api.sdk ? '' : ' <span class="text-red-300">حزمة anthropic غير مثبتة.</span>') + '</div>' +
        '<div class="flex gap-2"><input id="sKey" type="password" autocomplete="off" class="field text-xs mono" dir="ltr" placeholder="sk-ant-…">' +
          '<button id="sKeySave" class="btn text-slate-950 text-xs" style="background:' + ORANGE + '">حفظ</button>' +
          (c.api.key_set ? '<button id="sKeyDel" class="btn bg-red-950 hover:bg-red-900 text-red-200 text-xs">حذف</button>' : '') + '</div></div>' +
      '<div class="grid grid-cols-2 gap-3">' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">الحساب الافتراضي</div><select id="sAcc" class="field text-sm">' +
          (c.accounts || []).filter(a => a.ready || a.ref === defAcc).map(a => opt(a.ref, defAcc, (a.provider === 'cli' ? 'Claude CLI · ' : '') + a.label)).join('') + '</select></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">الموديل الافتراضي</div><input id="sModel" class="field text-sm mono" dir="ltr" value="' + e(s.model) + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">مستوى التفكير الافتراضي</div><select id="sEffort" class="field text-sm">' + c.efforts.map(x => opt(x, s.effort)).join('') + '</select></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">حد ملفات المعرفة المحقونة (محارف)</div><input id="sKb" type="number" class="field text-sm" value="' + s.knowledge_budget + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">حد تاريخ المحادثة المُمرَّر (محارف)</div><input id="sHb" type="number" class="field text-sm" value="' + s.history_budget + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">موديل استخراج الذاكرة</div><input id="sMm" class="field text-sm mono" dir="ltr" value="' + e(s.memory_model) + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">اقتراح الذاكرة تلقائياً بعد سكون (دقائق)</div><div class="flex gap-2"><select id="sAm" class="field text-sm">' +
          opt('1', s.auto_memory ? '1' : '0', 'مفعّل') + opt('0', s.auto_memory ? '1' : '0', 'مطفأ') + '</select><input id="sIdle" type="number" class="field text-sm" value="' + s.auto_memory_idle_min + '"></div></label>' +
      '</div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">أدوات المشروع (API و Claude CLI)</div>' +
        '<div class="grid grid-cols-3 gap-2 text-xs">' +
          '<label class="space-y-1 col-span-2"><div class="text-slate-400">المجلد الافتراضي (يُضاف لقائمة المجلدات دائماً)</div><input id="sRoot" class="field text-xs mono" dir="ltr" value="' + e(s.api_tools_root || '') + '"></label>' +
          '<label class="space-y-1"><div class="text-slate-400">أقصى جولات لكل رسالة</div><input id="sRounds" type="number" min="1" max="50" class="field text-xs" value="' + (s.api_tools_max_rounds || 15) + '"></label>' +
          '<label class="space-y-1"><div class="text-slate-400">الصلاحية الافتراضية للمحادثات الجديدة (CLI و API)</div><select id="sPerm" class="field text-xs">' +
            ['off', 'read', 'ask', 'auto'].map(k => opt(k, s.api_permission || 'read', PERM_LABEL[k])).join('') + '</select></label>' +
          '<label class="space-y-1"><div class="text-slate-400">البيئة الافتراضية</div><select id="sEnv" class="field text-xs">' +
            opt('wsl', s.api_env || 'wsl', '🐧 WSL (Linux)') + opt('windows', s.api_env || 'wsl', '🪟 Windows (This computer)') + '</select></label>' +
          '<label class="space-y-1"><div class="text-slate-400">مهلة run_command (ث، حتى 300)</div><input id="sCmdTo" type="number" min="1" max="300" class="field text-xs" value="' + (s.api_cmd_timeout || 60) + '"></label>' +
          '<div class="col-span-2 text-slate-500 self-end">' + (c.api_tools.exists ? '✓ ' + e(c.api_tools.local) : '<span class="text-red-300">✗ غير موجود: ' + e(c.api_tools.local) + '</span>') +
          ' · محجوب قراءةً وكتابةً: ‎.env*‎ (عدا ‎.env.example‎)، المفاتيح والشهادات، نسخ القواعد، و ‎*.sql‎ في الجذر؛ والكتابة داخل ‎.git/‎ ممنوعة. ' +
          'الأوامر التخريبية مرفوضة دائماً، و git push أو ذكر ملف حساس يطلب موافقتك حتى في «تلقائي». موافقة بلا رد خلال ' + (c.api_tools.approval_timeout_min || 30) + ' دقيقة = رفض.</div></div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">رصيد API والأسعار</div>' +
        '<label class="flex items-center gap-2 text-xs"><span class="text-slate-400">الرصيد الابتدائي ($، 0 = غير مضبوط):</span><input id="sBudget" type="number" step="0.01" min="0" class="field text-xs" style="width:120px" dir="ltr" value="' + (s.api_budget_usd || 0) + '">' +
          '<span class="text-slate-500">' + (s.api_budget_set_at ? 'ضُبط ' + e(H().fmt(s.api_budget_set_at)) : '') + ' · تغييره يبدأ العدّ من لحظة الحفظ</span></label>' +
        '<div class="text-xs text-slate-400">الأسعار ($ لكل مليون توكن):</div>' +
        '<table class="w-full text-xs"><tr class="text-slate-400"><th class="text-right font-normal">الموديل</th><th class="font-normal">إدخال</th><th class="font-normal">إخراج</th><th class="font-normal">كتابة كاش</th><th class="font-normal">قراءة كاش</th></tr>' +
          Object.entries(C.prices || {}).map(([mdl, p]) => '<tr data-pm="' + e(mdl) + '"><td class="mono" dir="ltr">' + e(mdl) + '</td>' +
            ['input', 'output', 'cache_write', 'cache_read'].map(k => '<td><input data-pk="' + k + '" type="number" step="0.001" min="0" class="field text-xs" dir="ltr" value="' + p[k] + '"></td>').join('') + '</tr>').join('') +
        '</table><button id="sPriceReset" class="btn bg-slate-800 hover:bg-slate-700 text-xs">استعادة الأسعار الافتراضية</button></div>' +
      '</div>',
      '<button id="sSave" class="btn text-slate-950" style="background:' + ORANGE + '">حفظ الإعدادات</button>', m => {
        const q = id => m.querySelector('#' + id);
        q('sManage').onclick = () => { closeModal(); manageAccounts(); };
        q('sKeySave').onclick = async () => {
          try { await api('PUT', '/api/chat/api-key', { key: q('sKey').value }); toast('حُفظ المفتاح', 'ok'); closeModal(); openSettings(); } catch (err) { toast(err.message, 'err'); }
        };
        if (q('sKeyDel')) q('sKeyDel').onclick = async () => {
          if (!confirm('حذف مفتاح API المحفوظ؟')) return;
          try { await api('DELETE', '/api/chat/api-key'); toast('حُذف المفتاح', 'ok'); closeModal(); openSettings(); } catch (err) { toast(err.message, 'err'); }
        };
        const readPrices = () => {
          const out = {};
          m.querySelectorAll('tr[data-pm]').forEach(tr => { const r = {}; tr.querySelectorAll('input[data-pk]').forEach(i => { r[i.dataset.pk] = +i.value || 0; }); out[tr.dataset.pm] = r; });
          return out;
        };
        q('sPriceReset').onclick = async () => {
          try { await api('PUT', '/api/chat/settings', { api_prices: null }); toast('استُعيدت الأسعار الافتراضية', 'ok'); closeModal(); openSettings(); } catch (err) { toast(err.message, 'err'); }
        };
        q('sSave').onclick = async () => {
          try {
            const body = { account: q('sAcc').value, auto_fallback: q('sFb').checked, model: q('sModel').value.trim(), effort: q('sEffort').value,
              knowledge_budget: +q('sKb').value, history_budget: +q('sHb').value, memory_model: q('sMm').value.trim(), auto_memory: q('sAm').value === '1',
              auto_memory_idle_min: +q('sIdle').value, api_prices: readPrices(),
              api_tools_root: q('sRoot').value.trim(), api_tools_max_rounds: +q('sRounds').value,
              api_permission: q('sPerm').value, api_env: q('sEnv').value, api_cmd_timeout: +q('sCmdTo').value };
            if (+q('sBudget').value !== (+s.api_budget_usd || 0)) body.api_budget_usd = +q('sBudget').value;
            await api('PUT', '/api/chat/settings', body);
            refreshUsage();
            toast('حُفظت الإعدادات', 'ok'); closeModal(); await refreshCfg(); if (!C.conv) paintControls(null);
          } catch (err) { toast(err.message, 'err'); }
        };
      });
  }
  el('chSettingsBtn').onclick = () => openSettings().catch(err => toast(err.message, 'err'));

  // ── الذاكرة: محرّر ومراجعات ──────────────────────────────────────────────────
  async function openMemory(sel) {
    let ov;
    try { ov = await api('GET', '/api/chat/memory'); } catch (err) { toast(err.message, 'err'); return; }
    const account = ov.files.filter(f => !f.project_uuid), projFiles = ov.files.filter(f => f.project_uuid);
    const item = (scope, key, label, sub) => '<button data-scope="' + scope + '" data-key="' + e(key) + '" class="mItem block w-full text-right px-2 py-1.5 rounded hover:bg-slate-800 text-sm">' +
      '<div class="truncate" dir="auto">' + e(label) + '</div>' + (sub ? '<div class="text-[11px] text-slate-500 truncate">' + sub + '</div>' : '') + '</button>';
    const withMem = ov.projects.filter(p => p.chars || projFiles.some(f => f.project_uuid === p.uuid));
    const nav =
      '<div class="text-xs font-semibold text-slate-500 px-2 mt-1">عامة (تُحقن في كل محادثة)</div>' + item('global', 'GLOBAL_MEMORY.md', '🌐 GLOBAL_MEMORY.md', H().size(ov.global.chars)) +
      '<div class="text-xs font-semibold text-slate-500 px-2 mt-3 flex items-center">ذاكرة الحساب (من Claude Desktop)<button id="mNewFile" class="mr-auto text-xs text-slate-300 hover:text-white">+ ملف</button></div>' +
      account.map(f => item('file', f.path, f.path, H().size(f.chars) + (f.edited_at ? ' · عُدّل هنا' : ''))).join('') +
      '<div class="text-xs font-semibold text-slate-500 px-2 mt-3">ذاكرة المشاريع</div>' +
      '<select id="mProj" class="field text-xs my-1"><option value="">اختر مشروعاً…</option>' + ov.projects.map(p => '<option value="' + e(p.uuid) + '">' + e(p.name) + (p.chars ? ' ·' : '') + '</option>').join('') + '</select>' +
      withMem.map(p => item('project', p.uuid, '📁 ' + p.name, H().size(p.chars || 0) + (p.edited_at ? ' · عُدّل هنا' : '')) +
        projFiles.filter(f => f.project_uuid === p.uuid).map(f => item('file', f.path, '  ↳ ' + f.path.split('/').slice(3).join('/'), H().size(f.chars))).join('')).join('');
    modal('🗂 الذاكرة', '<div class="flex gap-4" style="min-height:60vh"><div class="w-64 shrink-0 border-l border-slate-800 pl-2 overflow-y-auto" style="max-height:75vh">' + nav + '</div>' +
      '<div id="mEdit" class="flex-1 min-w-0 text-sm text-slate-500">اختر ذاكرة لعرضها وتحريرها. كل حفظ يُسجَّل مراجعةً يمكن استعادتها.</div></div>', '', m => {
      m.querySelectorAll('.mItem').forEach(b => b.onclick = () => editMemory(m, b.dataset.scope, b.dataset.key));
      m.querySelector('#mProj').onchange = ev => { if (ev.target.value) editMemory(m, 'project', ev.target.value); };
      m.querySelector('#mNewFile').onclick = () => {
        const p = prompt('مسار ملف الذاكرة الجديد (مثال: /areas/topic.md):', '/areas/');
        if (p) editMemory(m, 'file', p.trim(), true);
      };
      if (sel) editMemory(m, sel.scope, sel.key);
    }, true);
  }
  async function editMemory(m, scope, key, isNew) {
    let item = { scope, key, content: '' };
    if (!isNew) { try { item = await api('GET', '/api/chat/memory/item?scope=' + scope + '&key=' + encodeURIComponent(key)); } catch (err) { toast(err.message, 'err'); return; } }
    let revs = [];
    try { revs = await api('GET', '/api/chat/memory/revisions?scope=' + scope + '&key=' + encodeURIComponent(key)); } catch (err) { /* */ }
    const title = scope === 'global' ? '🌐 الذاكرة العامة — GLOBAL_MEMORY.md' : scope === 'project' ? '📁 ذاكرة المشروع: ' + e(item.project_name || key) : '📄 ' + e(key);
    const box = m.querySelector('#mEdit');
    box.className = 'flex-1 min-w-0 flex flex-col gap-2';
    box.innerHTML = '<div class="flex items-center gap-2 flex-wrap"><div class="font-semibold text-slate-100" dir="auto">' + title + '</div>' +
      (item.edited_at ? '<span class="text-xs text-slate-500">عُدّل هنا ' + e(H().fmt(item.edited_at)) + ' (لن يكتب فوقه الاستيراد)</span>' : '') +
      '<div class="mr-auto flex gap-2"><button id="mPrev" class="btn bg-slate-800 hover:bg-slate-700 text-xs">معاينة</button>' +
      (scope === 'file' && !isNew ? '<button id="mDel" class="btn bg-red-950 hover:bg-red-900 text-red-200 text-xs">حذف</button>' : '') +
      '<button id="mSave" class="btn text-slate-950 text-xs" style="background:' + ORANGE + '">حفظ</button></div></div>' +
      '<textarea id="mText" dir="auto" class="field mono text-xs flex-1" style="min-height:50vh;resize:vertical"></textarea>' +
      '<div id="mPreview" class="hidden md rounded border border-slate-800 p-3" dir="auto" style="max-height:50vh;overflow:auto"></div>' +
      '<div class="flex items-center gap-2 text-xs"><span class="text-slate-500">المراجعات:</span><select id="mRevs" class="field text-xs" style="width:auto;max-width:420px">' +
        (revs.length ? revs.map(r => '<option value="' + r.id + '">#' + r.id + ' · ' + e(H().fmt(r.created_at)) + ' · ' + e(r.source) + ' · ' + H().size(r.chars) + '</option>').join('') : '<option value="">لا مراجعات بعد</option>') +
      '</select><button id="mRevShow" class="btn bg-slate-800 hover:bg-slate-700 text-xs">عرض</button><button id="mRevRestore" class="btn bg-slate-800 hover:bg-slate-700 text-xs">استعادة</button></div>';
    const q = id => box.querySelector('#' + id);
    q('mText').value = item.content || '';
    q('mPrev').onclick = () => { const p = q('mPreview'); p.classList.toggle('hidden'); p.innerHTML = md(q('mText').value); addCopyButtons(p); };
    q('mSave').onclick = async () => {
      try { await api('PUT', '/api/chat/memory/item', { scope, key, content: q('mText').value }); toast('حُفظت الذاكرة', 'ok'); editMemory(m, scope, key); }
      catch (err) { toast(err.message, 'err'); }
    };
    if (q('mDel')) q('mDel').onclick = async () => {
      if (!confirm('حذف ملف الذاكرة ' + key + '؟ (يبقى في المراجعات)')) return;
      try { await api('DELETE', '/api/chat/memory/file?path=' + encodeURIComponent(key)); toast('حُذف', 'ok'); closeModal(); openMemory(); } catch (err) { toast(err.message, 'err'); }
    };
    q('mRevShow').onclick = async () => {
      if (!q('mRevs').value) return;
      try { const r = await api('GET', '/api/chat/memory/revisions/' + q('mRevs').value);
        const p = q('mPreview'); p.classList.remove('hidden'); p.innerHTML = '<div class="text-xs text-slate-500 mb-2">مراجعة #' + r.id + ' (' + e(r.source) + ') — الفرق عن النص الحالي:</div>' + diffHtml(q('mText').value, r.content); }
      catch (err) { toast(err.message, 'err'); }
    };
    q('mRevRestore').onclick = async () => {
      if (!q('mRevs').value || !confirm('استعادة المراجعة #' + q('mRevs').value + '؟ (النص الحالي يبقى في المراجعات)')) return;
      try { await api('POST', '/api/chat/memory/revisions/' + q('mRevs').value + '/restore'); toast('استُعيدت', 'ok'); editMemory(m, scope, key); } catch (err) { toast(err.message, 'err'); }
    };
  }
  el('chMemBtn').onclick = () => openMemory();

  // فرق أسطر (LCS) للمقارنة قبل/بعد
  function diffHtml(a, b) {
    const x = (a || '').split('\n'), y = (b || '').split('\n');
    if (x.length * y.length > 4e6) return '<pre class="mono text-xs whitespace-pre-wrap" dir="auto">' + e(b) + '</pre>';
    const n = x.length, mm = y.length, L = Array.from({ length: n + 1 }, () => new Uint32Array(mm + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = mm - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const out = []; let i = 0, j = 0;
    while (i < n || j < mm) {
      if (i < n && j < mm && x[i] === y[j]) { out.push('<div>' + (e(x[i]) || '&nbsp;') + '</div>'); i++; j++; }
      else if (j < mm && (i >= n || L[i][j + 1] >= L[i + 1][j])) { out.push('<div class="dIns">+ ' + e(y[j]) + '</div>'); j++; }
      else { out.push('<div class="dDel">- ' + e(x[i]) + '</div>'); i++; }
    }
    return '<div class="mono text-xs whitespace-pre-wrap" dir="auto" style="line-height:1.6">' + out.join('') + '</div>';
  }

  // ── اقتراحات الذاكرة ─────────────────────────────────────────────────────────
  async function refreshProposals() {
    try { C.proposals = await api('GET', '/api/chat/memory/proposals'); } catch (err) { return; }
    const n = C.proposals.length, b = el('chMemBadge');
    b.textContent = n; b.classList.toggle('hidden', !n);
    paintBanner();
  }
  function paintBanner() {
    const p = C.conv && C.proposals.find(x => x.conversation_uuid === C.conv.uuid), b = el('chBanner');
    const other = C.proposals.filter(x => !C.conv || x.conversation_uuid !== C.conv.uuid);
    if (!p && !other.length) { b.className = 'hidden'; b.innerHTML = ''; return; }
    b.className = 'px-5 py-2 border-b border-amber-900 bg-amber-950 text-amber-100 text-sm flex items-center gap-2 flex-wrap';
    b.innerHTML = p ? '🧠 اقتراح لتحديث الذاكرة من هذه المحادثة جاهز (' + (p.changes || []).length + ' تغيير).' +
        '<button id="chBanRev" class="btn text-slate-950 text-xs mr-auto" style="background:' + ORANGE + '">مراجعة (قبل/بعد)</button>'
      : '🧠 ' + other.length + ' اقتراح ذاكرة بانتظار المراجعة: ' + other.slice(0, 3).map(x => '<button data-p="' + x.id + '" class="chBanOther underline" dir="auto">' + e(x.conversation_name || 'محادثة') + '</button>').join('، ');
    if (p) b.querySelector('#chBanRev').onclick = () => reviewProposal(p);
    b.querySelectorAll('.chBanOther').forEach(x => x.onclick = () => reviewProposal(C.proposals.find(y => y.id === +x.dataset.p)));
  }
  function reviewProposal(p) {
    if (!p) return;
    const sec = (key, label, s) => !s ? '' :
      '<div class="rounded-lg border border-slate-800 mb-4"><div class="px-3 py-2 border-b border-slate-800 flex items-center gap-2"><label class="flex items-center gap-2 font-semibold">' +
        '<input type="checkbox" id="pa_' + key + '" checked> ' + label + '</label><button data-k="' + key + '" class="pEditT btn bg-slate-800 hover:bg-slate-700 text-xs mr-auto">تحرير النص الجديد</button></div>' +
      '<div class="grid gap-3 p-3" style="grid-template-columns:1fr"><div><div class="text-xs text-slate-500 mb-1">الفرق (قبل ← بعد)</div><div class="rounded bg-slate-950 border border-slate-800 p-2" style="max-height:45vh;overflow:auto">' + diffHtml(s.before, s.after) + '</div></div>' +
      '<textarea id="pt_' + key + '" dir="auto" class="field mono text-xs hidden" style="min-height:35vh"></textarea></div></div>';
    modal('🧠 مراجعة تحديث الذاكرة — ' + e(p.conversation_name || ''),
      (p.changes && p.changes.length ? '<div class="mb-3"><div class="text-xs text-slate-400 mb-1">التغييرات المقترحة:</div><ul class="list-disc pr-5 text-sm space-y-0.5">' + p.changes.map(c => '<li dir="auto">' + e(c) + '</li>').join('') + '</ul></div>' : '') +
      sec('global', '🌐 الذاكرة العامة (GLOBAL_MEMORY.md)', p.global) + sec('project', '📁 ذاكرة المشروع: ' + e(p.project ? p.project.name : ''), p.project) +
      '<div class="text-xs text-slate-500">' + e(p.account_label || PROVIDER_LABEL[p.provider] || p.provider) + ' · ' + e(p.model) + ' · ' + (p.source === 'auto' ? 'اقتراح تلقائي بعد السكون' : 'طلب يدوي') + '</div>',
      '<button id="pApply" class="btn text-slate-950" style="background:' + ORANGE + '">اعتماد المحدَّد</button><button id="pDismiss" class="btn bg-slate-800 hover:bg-slate-700">تجاهل</button>', m => {
        const q = id => m.querySelector('#' + id);
        ['global', 'project'].forEach(k => { if (q('pt_' + k)) q('pt_' + k).value = p[k].after; });
        m.querySelectorAll('.pEditT').forEach(b => b.onclick = () => q('pt_' + b.dataset.k).classList.toggle('hidden'));
        q('pApply').onclick = async () => {
          const body = {};
          if (p.global) { body.apply_global = q('pa_global').checked; body.global_memory = q('pt_global').value; }
          if (p.project) { body.apply_project = q('pa_project').checked; body.project_memory = q('pt_project').value; }
          try { const r = await api('POST', '/api/chat/memory/proposals/' + p.id + '/apply', body); toast('حُدّثت الذاكرة: ' + (r.applied.join('، ') || 'لا شيء'), 'ok'); closeModal(); refreshProposals(); }
          catch (err) { toast(err.message, 'err'); }
        };
        q('pDismiss').onclick = async () => {
          try { await api('POST', '/api/chat/memory/proposals/' + p.id + '/dismiss'); toast('تُجوهل الاقتراح', 'info'); closeModal(); refreshProposals(); } catch (err) { toast(err.message, 'err'); }
        };
      }, true);
  }
  el('chExtract').onclick = async () => {
    if (!C.conv) return;
    const b = el('chExtract'), label = b.textContent;
    b.disabled = true; b.textContent = '🧠 يستخرج…';
    try {
      const r = await api('POST', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/memory/extract', { provider: C.provider, account: C.account, model: isClaude(C.provider) ? undefined : currentModel() });
      if (r.status === 'empty') toast('لا قرارات أو معلومات جديدة تستحق الحفظ في هذه المحادثة', 'info');
      else { await refreshProposals(); reviewProposal(r); }
    } catch (err) { toast(err.message, 'err'); }
    finally { b.disabled = false; b.textContent = label; }
  };

  // ── فتح وإغلاق ───────────────────────────────────────────────────────────────
  async function refreshCfg() { C.cfg = await api('GET', '/api/chat/config'); return C.cfg; }
  el('chSearch').oninput = ev => { clearTimeout(C.st); C.st = setTimeout(() => { C.q = ev.target.value.trim(); loadList(); }, 220); };
  el('chFilterProject').onchange = ev => { C.project = ev.target.value; loadList(); };
  const paintScope = () => root.querySelectorAll('.chSc').forEach(b => b.classList.toggle('on', b.dataset.sc === C.scope));
  root.querySelectorAll('.chSc').forEach(b => b.onclick = () => { C.scope = b.dataset.sc; paintScope(); loadList(); });
  el('chNew').onclick = () => newChat();
  el('chClose').onclick = close;
  document.addEventListener('keydown', ev => {
    if (!C.open || ev.key !== 'Escape') return;
    if (!el('chModal').classList.contains('hidden')) closeModal();
  });
  function close() { C.open = false; root.classList.add('hidden'); }
  async function open(uuid) {
    C.open = true; root.classList.remove('hidden');
    if (window.HubArchive) { try { window.HubArchive.close(); } catch (err) { /* */ } }
    try { await refreshCfg(); await loadProjects(); } catch (err) { toast('المحادثة غير متاحة (' + err.message + '). إن كانت اللوحة تعمل منذ قبل التحديث فأعد تشغيلها.', 'err'); return; }
    paintScope(); refreshProposals(); refreshUsage();
    if (uuid) await openConv(uuid);
    else if (!C.conv) newChat();
    else loadList();
  }
  setInterval(() => { if (C.open) refreshProposals(); }, 60000);
  const btn = document.getElementById('btnChat');
  if (btn) btn.onclick = () => open();
  window.HubChat = { open };
})();
