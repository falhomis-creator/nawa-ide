// Connectors — window.HubConnectors (يخدمها mcp_client/routes.py على /connectors-ui.js). المواصفة 003، الركيزة 3 (T8).
// يُحمَّل قبل chat.js، و chat.js يناديه عبر الجسر: init(bridge) · conversation(conv) · event(ev).
// شيئان: (1) قسم «Used in this session → Connectors»: خوادم MCP الفعّالة وحالتها وكم مرة استُعملت أدواتها في هذه المحادثة،
// (2) نافذة الإدارة: إضافة خادم، تفعيل، ثقة، «اسأل دائماً»، اختبار اتصال، تصنيف الأدوات قراءةً، واستيراد Claude Desktop.
// لا قيمة سر تمر من هنا إلا في اتجاه واحد (حقل الإدخال ⇒ الخادم): الردود تحمل أسماء المتغيرات والترويسات فقط.
// الألوان كلها من متغيرات السمة في index.html.
(function () {
  'use strict';
  let B = null;
  const S = { servers: [], conv: null, live: {}, seq: 0 };
  const e = v => B.e(v == null ? '' : v);
  const api = (m, p, b) => B.api(m, p, b);
  const enabled = () => S.servers.filter(s => s.enabled);
  const serverOf = name => { const m = /^mcp__([a-z0-9-]+)__/.exec(String(name || '')); return m ? m[1] : null; };
  const dotOf = s => (!s.enabled ? '' : (s.status || {}).error ? 'bad' : ((s.status || {}).connected || (s.last_check || {}).ok) ? 'ok' : 'wait');

  function used() {
    const n = {};
    const add = name => { const id = serverOf(name); if (id) n[id] = (n[id] || 0) + 1; };
    Object.values(S.live).forEach(add);
    ((S.conv && S.conv.messages) || []).forEach(m => ((m.meta && m.meta.tool_calls) || []).forEach(c => add(c.name)));
    return n;
  }
  function paint() {
    const host = B.el('cnBox');
    if (!host) return;
    const on = enabled(), n = used();
    host.innerHTML = '<div class="nwRow"><span class="nwK">Connectors</span>' +
      '<button id="cnManage" class="nwV nwLink" title="خوادم MCP: إضافة، تفعيل، ثقة، اختبار، واستيراد Claude Desktop">' +
        (S.servers.length ? on.length + ' فعّال من ' + S.servers.length : 'إضافة خادم MCP') + '</button></div>' +
      on.map(s => '<div class="cnLine" title="' + e((s.status || {}).error || (s.transport === 'http' ? s.url : s.command)) + '">' +
        '<span class="chDotS ' + dotOf(s) + '"></span><span class="truncate" dir="auto">' + e(s.label) + '</span>' +
        '<span class="cnUse mono" dir="ltr">' + (n[s.id] ? '×' + n[s.id] : (s.status || {}).tools ? (s.status.tools + ' tools') : '') + '</span></div>').join('');
    host.querySelector('#cnManage').onclick = openManage;
  }
  async function refresh() {
    const seq = ++S.seq;
    let rows = [];
    try { rows = (await api('GET', '/api/mcp/servers')).servers || []; } catch (err) { rows = S.servers; }
    if (seq !== S.seq) return;
    S.servers = rows;
    paint();
  }

  // ── نافذة الإدارة ─────────────────────────────────────────────────────────────────────────────────
  const sw = (cls, on, label, title, danger) => '<label class="cnSw" title="' + e(title) + '"><span class="sw sm' + (danger ? ' danger' : '') + '">' +
    '<input type="checkbox" class="' + cls + '"' + (on ? ' checked' : '') + '><span></span></span><span>' + label + '</span></label>';
  function card(s) {
    const c = s.last_check, st = s.status || {};
    const check = st.error ? '<span class="cnBad" dir="auto">' + e(st.error) + '</span>'
      : !c ? 'لم يُختبر بعد' : c.ok ? 'آخر اختبار: نجح · ' + (c.tools || 0) + ' أداة · ' + (c.seconds || 0) + 'ث' : '<span class="cnBad" dir="auto">آخر اختبار فشل: ' + e(c.error) + '</span>';
    const keys = [s.env_keys.length ? 'env: ' + s.env_keys.join(', ') : '', s.header_keys.length ? 'headers: ' + s.header_keys.join(', ') : ''].filter(Boolean).join(' · ');
    return '<div class="cnSrv" data-id="' + e(s.id) + '">' +
      '<div class="cnHead"><span class="chDotS ' + dotOf(s) + '"></span><span class="font-semibold" dir="auto">' + e(s.label) + '</span>' +
        '<span class="mono cnDim" dir="ltr">' + e(s.name) + '__*</span><span class="cnTag" dir="ltr">' + e(s.transport) + (s.platform === 'windows' ? ' · windows' : '') +
        (s.source === 'desktop' ? ' · Claude Desktop' : '') + '</span>' +
        '<span class="ms-auto">' + sw('cnOn', s.enabled, 'مفعّل', 'الخادم المعطّل لا يُشغَّل ولا تُعرض أدواته على أي نموذج') + '</span></div>' +
      '<div class="cnCmd mono" dir="ltr">' + e(s.transport === 'http' ? s.url : [s.command].concat(s.args).join(' ')) + '</div>' +
      '<div class="cnDim">' + (keys ? '<span class="mono" dir="ltr">' + e(keys) + '</span> (القيم محفوظة سراً) · ' : '') + check + '</div>' +
      '<div class="cnActs">' +
        sw('cnTrust', s.trusted, 'موثوق', 'موثوق: الأدوات التي يعلنها الخادم قرائية تُنفَّذ بلا موافقة. غير موثوق: كل أدواته تطلب موافقتك') +
        sw('cnAsk', s.always_ask, 'اسأل دائماً', 'موافقة يدوية على كل أداة مغيِّرة من هذا الخادم حتى مع Auto', true) +
        '<button class="chQuiet cnTest ms-auto">اختبار الاتصال</button><button class="chQuiet cnTools">الأدوات</button>' +
        '<button class="chQuiet cnDel">حذف</button></div>' +
      '<div class="cnList hidden"></div></div>';
  }
  const FORM = '<details class="cnFold" id="cnAddBox"><summary>إضافة خادم يدوياً</summary><div class="cnForm">' +
    '<label>الاسم<input id="cnLabel" class="field" dir="auto" placeholder="مثلاً: filesystem"></label>' +
    '<label>النقل<select id="cnTransport" class="field"><option value="stdio">stdio — أمر محلي</option><option value="http">HTTP — رابط</option></select></label>' +
    '<label class="cnStdio">الأمر<input id="cnCommand" class="field mono" dir="ltr" placeholder="npx"></label>' +
    '<label class="cnStdio">الوسائط (سطر لكل وسيط)<textarea id="cnArgs" class="field mono" dir="ltr" rows="3" placeholder="-y&#10;@modelcontextprotocol/server-filesystem&#10;/home/me/project"></textarea></label>' +
    '<label class="cnStdio">البيئة<select id="cnPlatform" class="field"><option value="wsl">WSL (Linux)</option><option value="windows">Windows — عبر cmd.exe</option></select></label>' +
    '<label class="cnStdio">متغيرات البيئة (NAME=value لكل سطر)<textarea id="cnEnv" class="field mono" dir="ltr" rows="2" autocomplete="off" spellcheck="false"></textarea></label>' +
    '<label class="cnHttp hidden">الرابط<input id="cnUrl" class="field mono" dir="ltr" placeholder="https://example.com/mcp"></label>' +
    '<label class="cnHttp hidden">الترويسات (Name: value لكل سطر)<textarea id="cnHeaders" class="field mono" dir="ltr" rows="2" autocomplete="off" spellcheck="false" placeholder="Authorization: Bearer …"></textarea></label>' +
    '<div><button id="cnAdd" class="btn bg-sky-700 hover:bg-sky-600 text-xs">إضافة (معطّلاً)</button></div></div></details>';
  const IMPORT = '<details class="cnFold" id="cnImpBox"><summary>استيراد من Claude Desktop</summary><div class="cnForm">' +
    '<div class="cnDim">يُقرأ ‎claude_desktop_config.json‎ ولا يُعدَّل أبداً. تُعرض أسماء متغيرات البيئة دون قيمها، والمستورد يبدأ معطّلاً.</div>' +
    '<div class="flex gap-2 items-center"><input id="cnPath" class="field mono" dir="ltr" placeholder="مسار اختياري: ‎/mnt/c/Users/…/claude_desktop_config.json">' +
    '<button id="cnFind" class="btn bg-slate-800 hover:bg-slate-700 text-xs">اكتشاف</button></div><div id="cnFound"></div></div></details>';

  function pairs(text, sep) {
    const out = {};
    String(text || '').split('\n').map(l => l.trim()).filter(Boolean).forEach(l => {
      const i = l.indexOf(sep);
      if (i < 1) throw new Error('سطر غير مفهوم: ' + l.slice(0, 40));
      out[l.slice(0, i).trim()] = l.slice(i + 1).trim();
    });
    return out;
  }
  async function openManage() {
    await refresh();
    B.modal('Connectors — خوادم MCP',
      '<div class="cnDim mb-3">أدوات الخوادم المفعّلة تُعرض على كل النماذج باسم ‎mcp__&lt;الخادم&gt;__&lt;الأداة&gt;‎ وتمر على بوابة الموافقة نفسها. ' +
        'خادم stdio يشغّل أمراً على جهازك: فعّل ما تثق به فقط.</div>' +
      '<div id="cnServers"></div>' + FORM + IMPORT, '', mount, true);
  }
  function mount(m) {
    const q = id => m.querySelector('#' + id);
    const list = () => {
      q('cnServers').innerHTML = S.servers.length ? S.servers.map(card).join('') : '<div class="cnDim">لا خوادم بعد. أضف خادماً أو استورد من Claude Desktop.</div>';
      q('cnServers').querySelectorAll('.cnSrv').forEach(bind);
    };
    const reload = async () => { await refresh(); list(); };
    const patch = async (id, body, ok) => {
      try { await api('PATCH', '/api/mcp/servers/' + encodeURIComponent(id), body); if (ok) B.toast(ok, 'ok'); } catch (err) { B.toast(err.message, 'err'); }
      await reload();
    };
    function bind(box) {
      const id = box.dataset.id, s = S.servers.find(x => x.id === id);
      box.querySelector('.cnOn').onchange = ev => {
        if (ev.target.checked && s.transport === 'stdio' && !confirm('تفعيل «' + s.label + '» يشغّل هذا الأمر على جهازك عند أول استعمال:\n\n' +
          [s.command].concat(s.args).join(' ') + '\n\nمتابعة؟')) { ev.target.checked = false; return; }
        patch(id, { enabled: ev.target.checked }, ev.target.checked ? 'فُعّل الخادم' : 'عُطّل الخادم');
      };
      box.querySelector('.cnTrust').onchange = ev => patch(id, { trusted: ev.target.checked });
      box.querySelector('.cnAsk').onchange = ev => patch(id, { always_ask: ev.target.checked });
      box.querySelector('.cnDel').onclick = async () => {
        if (!confirm('حذف الخادم «' + s.label + '» وقيمه السرية من Nawa؟')) return;
        try { await api('DELETE', '/api/mcp/servers/' + encodeURIComponent(id)); B.toast('حُذف الخادم', 'ok'); } catch (err) { B.toast(err.message, 'err'); }
        reload();
      };
      box.querySelector('.cnTest').onclick = async ev => {
        ev.target.disabled = true; ev.target.textContent = 'يختبر…';
        try {
          const r = await api('POST', '/api/mcp/servers/' + encodeURIComponent(id) + '/test');
          B.toast(r.check.ok ? 'نجح الاتصال: ' + r.check.tools + ' أداة' : 'فشل الاتصال: ' + r.check.error, r.check.ok ? 'ok' : 'err');
        } catch (err) { B.toast(err.message, 'err'); }
        reload();
      };
      box.querySelector('.cnTools').onclick = () => tools(box, s, false);
    }
    async function tools(box, s, keep) {
      const host = box.querySelector('.cnList');
      if (!keep && !host.classList.contains('hidden')) { host.classList.add('hidden'); return; }
      host.classList.remove('hidden');
      host.innerHTML = '<div class="cnDim">يحمّل…</div>';
      let d;
      try { d = await api('GET', '/api/mcp/servers/' + encodeURIComponent(s.id) + '/tools' + (s.enabled ? '?refresh=1' : '')); }
      catch (err) { host.innerHTML = '<div class="cnBad">' + e(err.message) + '</div>'; return; }
      const read = new Set(d.server.read_tools || []);
      host.innerHTML = (d.error ? '<div class="cnBad" dir="auto">' + e(d.error) + '</div>' : '') + (d.tools.length ? d.tools.map(t => {
        const hinted = t.read_only_hint && d.server.trusted && !read.has(t.name);
        return '<label class="cnTool" title="' + e(t.description) + '"><input type="checkbox" data-tool="' + e(t.name) + '"' + (t.read ? ' checked' : '') + (hinted ? ' disabled' : '') + '>' +
          '<span class="mono" dir="ltr">' + e(t.name) + '</span><span class="cnDim truncate" dir="auto">' +
          e(hinted ? 'قرائية بتلميح الخادم وثقتك به' : t.read ? 'صنّفتَها قراءةً: تُنفَّذ بلا موافقة' : 'مغيِّرة: تطلب موافقتك') + '</span></label>';
      }).join('') : '<div class="cnDim">' + (s.enabled ? 'لم يعلن الخادم أدوات.' : 'اضغط «اختبار الاتصال» لقراءة أدوات خادم معطّل.') + '</div>');
      host.querySelectorAll('[data-tool]').forEach(c => c.onchange = async () => {
        if (c.checked) read.add(c.dataset.tool); else read.delete(c.dataset.tool);
        try { await api('PATCH', '/api/mcp/servers/' + encodeURIComponent(s.id), { read_tools: Array.from(read) }); } catch (err) { B.toast(err.message, 'err'); }
        await refresh();
        tools(box, S.servers.find(x => x.id === s.id) || s, true);
      });
    }
    q('cnTransport').onchange = ev => {
      m.querySelectorAll('.cnStdio').forEach(x => x.classList.toggle('hidden', ev.target.value !== 'stdio'));
      m.querySelectorAll('.cnHttp').forEach(x => x.classList.toggle('hidden', ev.target.value !== 'http'));
    };
    q('cnAdd').onclick = async () => {
      const http = q('cnTransport').value === 'http';
      try {
        const body = http ? { label: q('cnLabel').value, transport: 'http', url: q('cnUrl').value.trim(), headers: pairs(q('cnHeaders').value, ':') }
          : { label: q('cnLabel').value, transport: 'stdio', command: q('cnCommand').value.trim(), platform: q('cnPlatform').value,
            args: q('cnArgs').value.split('\n').map(l => l.trim()).filter(Boolean), env: pairs(q('cnEnv').value, '=') };
        await api('POST', '/api/mcp/servers', body);
        B.toast('أُضيف الخادم معطّلاً؛ اختبره ثم فعّله', 'ok');
        ['cnLabel', 'cnCommand', 'cnArgs', 'cnEnv', 'cnUrl', 'cnHeaders'].forEach(id => { q(id).value = ''; });
        q('cnAddBox').open = false;
        reload();
      } catch (err) { B.toast(err.message, 'err'); }
    };
    q('cnFind').onclick = async () => {
      const host = q('cnFound'), path = q('cnPath').value.trim();
      host.innerHTML = '<div class="cnDim">يبحث…</div>';
      let d;
      try { d = await api('GET', '/api/mcp/desktop/discover' + (path ? '?path=' + encodeURIComponent(path) : '')); }
      catch (err) { host.innerHTML = '<div class="cnBad" dir="auto">' + e(err.message) + '</div>'; return; }
      if (!d.files.length) { host.innerHTML = '<div class="cnDim">لم أجد ملف إعداد Claude Desktop في المسارات المعروفة. أدخل مساره يدوياً.</div>'; return; }
      host.innerHTML = d.files.map((f, i) => '<div class="cnSrv" data-file="' + i + '"><div class="cnCmd mono" dir="ltr">' + e(f.path) + '</div>' +
        (f.error ? '<div class="cnBad" dir="auto">' + e(f.error) + '</div>' : !f.servers.length ? '<div class="cnDim">لا خوادم في هذا الملف.</div>' :
          f.servers.map(s => '<label class="cnTool"><input type="checkbox" data-name="' + e(s.name) + '"' + (s.imported || (s.transport === 'stdio' && !s.command) ? ' disabled' : ' checked') + '>' +
            '<span class="font-semibold" dir="auto">' + e(s.name) + '</span><span class="mono cnDim truncate" dir="ltr">' +
            e(s.transport === 'http' ? s.url : [s.command].concat(s.args).join(' ')) + '</span>' +
            '<span class="cnDim" dir="auto">' + e([s.env_keys.length ? 'env: ' + s.env_keys.join(', ') : '', s.header_keys.length ? 'headers: ' + s.header_keys.join(', ') : '',
              s.imported ? 'مستورد سابقاً' : '', s.problem].filter(Boolean).join(' · ')) + '</span></label>').join('') +
          '<div><button class="btn bg-sky-700 hover:bg-sky-600 text-xs cnImport">استيراد المختار (معطّلاً)</button></div>') + '</div>').join('');
      host.querySelectorAll('.cnImport').forEach(btn => btn.onclick = async () => {
        const box = btn.closest('[data-file]'), f = d.files[Number(box.dataset.file)];
        const names = Array.from(box.querySelectorAll('[data-name]')).filter(c => c.checked && !c.disabled).map(c => c.dataset.name);
        if (!names.length) { B.toast('اختر خادماً واحداً على الأقل', 'info'); return; }
        try {
          const r = await api('POST', '/api/mcp/desktop/import', { path: f.path, names });
          const bad = r.results.filter(x => !x.ok);
          B.toast('استُورد ' + r.imported + (bad.length ? ' · تعذّر ' + bad.length + ': ' + bad.map(x => x.name + ' (' + x.error + ')').join('، ') : '') + ' — كلها معطّلة حتى تفعّلها', bad.length ? 'err' : 'ok');
        } catch (err) { B.toast(err.message, 'err'); }
        await reload();
        q('cnFind').click();
      });
    };
    list();
  }

  // ── الجسر ─────────────────────────────────────────────────────────────────────────────────────────
  function conversation(conv) { S.conv = conv; S.live = {}; paint(); }
  function event(ev) {
    if (!ev) return;
    if (ev.type === 'tool_start' && serverOf(ev.name)) { S.live[ev.id] = ev.name; paint(); }
    else if (ev.type === 'done' || ev.type === 'error') refresh();          // الحالة (متصل، خطأ) تتغيّر بعد أول استعمال
  }
  function init(bridge) {
    B = bridge;
    const style = document.createElement('style');
    style.textContent = [
      '#chatView .cnLine{display:flex;align-items:center;gap:8px;min-height:24px;font-size:12.5px;padding-inline-start:2px}',
      '#chatView .cnUse{margin-inline-start:auto;color:var(--text-3);font-size:11px;flex:none}',
      '#chatView .cnSrv{border:1px solid var(--border);border-radius:10px;padding:10px 12px;margin-bottom:8px;display:flex;flex-direction:column;gap:6px;font-size:13px}',
      '#chatView .cnHead,#chatView .cnActs{display:flex;align-items:center;gap:10px;flex-wrap:wrap}',
      '#chatView .cnCmd{font-size:12px;color:var(--text-2);overflow-wrap:anywhere;text-align:start}',
      '#chatView .cnDim{font-size:12px;color:var(--text-3)}',
      '#chatView .cnBad{font-size:12px;color:var(--err)}',
      '#chatView .cnTag{font-size:11px;color:var(--text-2);background:var(--surface);border-radius:99px;padding:1px 8px}',
      '#chatView .cnSw{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--text-2);cursor:pointer}',
      '#chatView .cnList{border-top:1px solid var(--border);padding-top:6px;display:flex;flex-direction:column;gap:2px}',
      '#chatView .cnList.hidden{display:none}',
      '#chatView .cnTool{display:flex;align-items:center;gap:8px;font-size:12.5px;min-height:24px;min-width:0}',
      '#chatView .cnFold{border-top:1px solid var(--border);padding:10px 0 2px;font-size:13px}',
      '#chatView .cnFold>summary{cursor:pointer;color:var(--text-2);font-weight:600}',
      '#chatView .cnForm{display:flex;flex-direction:column;gap:8px;padding-top:10px}',
      '#chatView .cnForm label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--text-2)}',
      '#chatView .cnForm label.cnTool{flex-direction:row}',
      '#chatView .cnForm label.hidden{display:none}',
    ].join('\n');
    document.head.appendChild(style);
    refresh();
  }

  window.HubConnectors = { init, conversation, event, refresh, serverOf };
})();
