// فحص دخان للواجهة في jsdom — اختياري وخارج البوابة (البوابة بلا اعتماديات): يحمّل static/index.html بملفاته الستة
// مع fetch وهمي (لا خادم ولا شبكة)، ثم يمر على المسارات: السمة، القائمة، الأوضاع، البث بالأدوات، النقاط، Spec-Kit، التنقل، الإشارات.
// التشغيل:  NODE_PATH=<مجلد فيه node_modules/jsdom> node tests/ui/smoke.js
'use strict';
const fs = require('fs'), path = require('path');
const { JSDOM, VirtualConsole } = require('jsdom');
const STATIC = path.join(__dirname, '..', '..', 'static');
const read = f => fs.readFileSync(path.join(STATIC, f), 'utf8');
const SRC = { '/archive-ui.js': 'archive.js', '/providers-ui.js': 'providers.js', '/agent-ui.js': 'agent.js', '/speckit-ui.js': 'speckit.js', '/context-ui.js': 'context.js',
  '/connectors-ui.js': 'connectors.js', '/sync-ui.js': 'sync.js', '/chat-ui.js': 'chat.js' };

let html = read('index.html').replace('<script src="/vendor/tailwind.js"></script>', '');
for (const [url, file] of Object.entries(SRC)) {
  const tag = '<script src="' + url + '"></script>';
  if (!html.includes(tag)) throw new Error('index.html لا يحمّل ' + url);
  html = html.replace(tag, () => '<script>' + read(file).replace(/<\/script/g, '<\\/script') + '\n//# sourceURL=' + file + '</script>');
}

// ── بيانات وهمية ───────────────────────────────────────────────────────────────────────────────────
const LONG = Array.from({ length: 30 }, (_, i) => 'سطر طويل رقم ' + i).join('\n');
const SK = { root: '/home/u/proj', spec: 'specs/001-demo', task: '2', task_line: 9, title: 'الثانية', items: ['T010', 'T011'], task_items: ['T010', 'T011'],
             tasks_path: 'specs/001-demo/tasks.md', tasks_sha: 'a'.repeat(64), truncated: false, result: { done: ['T010'], pending: ['T011'], verify: 'pass', unknown: [], line: 'x' } };
const CONVS = {
  c1: { uuid: 'c1', name: 'محادثة قديمة', origin: 'hub', project_uuid: 'p1', project_name: 'مشروع أ', provider: 'cli', account: 'cli:default', model: 'sonnet', effort: 'medium',
        workspace: { permission: 'ask', env: 'wsl', root: '/home/u/proj' },
        messages: [
          { id: 'm1', sender: 'human', created_at: '2026-12-01T10:00:00', text: LONG, blocks: [{ type: 'text', text: LONG }] },
          { id: 'm2', sender: 'assistant', created_at: '2026-12-01T10:00:09', text: 'تم.', blocks: [{ type: 'text', text: 'تم.' }],
            meta: { origin: 'hub', provider: 'cli', model: 'sonnet', status: 'done', agent_mode: 'agent', checkpoint: { id: 'cp1', files: 2, commands: 1 }, speckit: SK,
                    tool_calls: [{ id: 't1', name: 'read_file', target: 'a.py', ok: true, info: '12 سطراً' }, { id: 't2', name: 'edit_file', target: 'a.py', ok: true, info: '+1 −1', diff: '--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n' }] } }] },
  c2: { uuid: 'c2', name: 'تُولَّد الآن', origin: 'hub', project_uuid: null, project_name: null, provider: 'cli', account: 'cli:default', model: 'sonnet', effort: 'medium',
        workspace: { permission: 'read', env: 'wsl', root: '/home/u/proj', agent_mode: 'plan' }, messages: [] },
};
const LIST = [
  { uuid: 'c1', name: 'محادثة قديمة', project_uuid: 'p1', project_name: 'مشروع أ', origin: 'hub', updated_at: '2026-12-01T10:00:09' },
  { uuid: 'c2', name: 'تُولَّد الآن', project_uuid: null, project_name: null, origin: 'hub', updated_at: '2026-12-01T09:00:00' },
  ...Array.from({ length: 9 }, (_, i) => ({ uuid: 'x' + i, name: 'أرشيف ' + i, project_uuid: 'p1', project_name: 'مشروع أ', origin: 'import', updated_at: '2026-11-0' + (i + 1) + 'T00:00:00' })),
];
const CFG = {
  settings: { provider: 'cli', model: 'sonnet', effort: 'medium', account: '', api_env: 'wsl', api_tools_root: '/home/u/proj', api_permission: 'read', tools: true, agent_mode: '',
              checkpoints: true, checkpoint_keep: 100, speckit_context_budget: 24000, knowledge_budget: 1, history_budget: 1, memory_model: 'haiku', auto_memory: false, auto_memory_idle_min: 5 },
  cli: { path: '/x/claude', version: '1' }, api: { key_set: false, sdk: null }, models: [{ id: 'sonnet', label: 'Sonnet', api_id: 's' }, { id: 'opus', label: 'Opus', api_id: 'o' }],
  efforts: ['low', 'medium', 'high'], read_tools: [], running: ['c2'],
  api_tools: { root: '/home/u/proj', local: '/home/u/proj', exists: true, folders: [{ path: '/home/u/proj', local: '/home/u/proj', exists: true, windows_ok: false }],
               envs: [{ id: 'wsl', label: 'WSL (Linux)' }, { id: 'windows', label: 'Windows' }], permissions: ['off', 'read', 'ask', 'auto'], approval_timeout_min: 30 },
  accounts: [{ ref: 'cli:default', provider: 'cli', label: 'Claude CLI', ready: true }, { ref: 'openai:or', provider: 'openai', label: 'OpenRouter', ready: true, default_model: 'x/y' }],
};
const PROVIDERS = { presets: [{ id: 'openrouter', label: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1' }],
  accounts: [{ ref: 'cli:default', provider: 'cli', label: 'Claude CLI', ready: true, enabled: true, priority: 0 },
             { ref: 'openai:or', provider: 'openai', preset: 'openrouter', label: 'OpenRouter', ready: true, enabled: true, priority: 1, managed_by: 'providers', key_hint: '…abcd',
               key_set: true, base_url: 'https://openrouter.ai/api/v1', default_model: 'x/y', think_tags: 'auto', last_check: { ok: true, models: 3, key_verified: true } }] };
const AGENT_CFG = { modes: [['ask', 'Ask', 'read'], ['plan', 'Plan', 'read'], ['agent', 'Agent', 'auto'], ['debug', 'Debug', 'auto']].map(([id, label, ceiling]) =>
  ({ id, label, description: 'وصف ' + label, tools: [], cli_tools: [], permission: { floor: 'ask', ceiling, edits: 'permission' } })), default: '', checkpoints: { enabled: true, keep: 100 } };
const CPS = [{ id: 'cp1', kind: 'auto', status: 'sealed', created_at: '2026-12-01T10:00:05', seq: 1, conversation: 'c1', message_id: 'm2', root: '/home/u/proj', label: null, files: 2, commands: 1 }];
const SPEC = { id: '001-demo', dir: 'specs/001-demo', path: 'specs/001-demo/tasks.md', sha: 'a'.repeat(64), root: '/home/u/proj', handoff_running: false, warnings: [],
  progress: { done: 1, total: 3, tasks_done: 1, tasks_total: 2 }, next: { key: '2', line: 9, title: 'الثانية' },
  tasks: [{ kind: 'task', lang: 'ar', number: 1, suffix: '', key: '1', title: 'الأولى', line: 3, end_line: 8, done: 1, total: 1, verify: [], files: [], duplicate: false,
            items: [{ id: 'T001', ref: 'T001', text: 'بند منجز', done: true, line: 5, markers: [] }] },
          { kind: 'task', lang: 'ar', number: 2, suffix: '', key: '2', title: 'الثانية', line: 9, end_line: 20, done: 0, total: 2, verify: ['git push origin main'], files: [], duplicate: false,
            items: [{ id: 'T010', ref: 'T010', text: 'بند أول', done: false, line: 11, markers: [] }, { id: 'T011', ref: 'T011', text: 'بند ثانٍ', done: false, line: 12, markers: [] }] }] };

// ── fetch وهمي ─────────────────────────────────────────────────────────────────────────────────────
const calls = [];
const json = (data, status) => ({ ok: (status || 200) < 400, status: status || 200, json: async () => data, text: async () => JSON.stringify(data), body: null });
function sse(events) {
  const enc = new TextEncoder(); let i = 0;
  return { ok: true, status: 200, json: async () => ({}), body: { getReader: () => ({ read: async () => (i < events.length ? { done: false, value: enc.encode('data: ' + JSON.stringify(Object.assign({ i }, events[i++])) + '\n\n') } : { done: true }) }) } };
}
let verifyTries = 0;
// 003 T8…T10: خوادم MCP، الذاكرة بمصادرها، المرآة ورمز إضافة المتصفح
const MCP = [{ id: 'fs', name: 'mcp__fs', label: 'filesystem', transport: 'stdio', command: 'npx', args: ['-y', 'server-filesystem'], env_keys: ['API_KEY'], header_keys: [],
    enabled: true, trusted: true, always_ask: false, platform: 'wsl', source: 'manual', read_tools: [], status: { tools: 3 }, last_check: { ok: true, tools: 3, seconds: 0.2 } },
  { id: 'gh', name: 'mcp__gh', label: 'github', transport: 'http', url: 'http://127.0.0.1:9/mcp', command: '', args: [], env_keys: [], header_keys: ['Authorization'],
    enabled: false, trusted: false, always_ask: false, platform: 'wsl', source: 'desktop', read_tools: [], status: {}, last_check: null }];
const MEM = { sources: [{ id: 'local', label: 'محلي', files: 1, chars: 900, inject: true, items: [{ key: 'GLOBAL_MEMORY.md', label: 'الذاكرة العامة' }] },
  { id: 'export', label: 'تصدير Claude', files: 2, chars: 12000, inject: true, items: [{ key: '/preferences.md', label: '/preferences.md' }] },
  { id: 'sync', label: 'إضافة المتصفح', files: 0, chars: 0, inject: true, items: [] }] };
const SYNC = { token: { set: false, created: null }, n: 0 };
const METER = { compacted: null };
async function fetchMock(url, opt) {
  opt = opt || {};
  const method = (opt.method || 'GET').toUpperCase(), u = new URL(url, 'http://127.0.0.1:9'), p = u.pathname;
  let body = null; try { body = opt.body && typeof opt.body === 'string' ? JSON.parse(opt.body) : null; } catch (e) { /* */ }
  calls.push({ method, path: p, query: u.search, body, headers: opt.headers || {} });
  if (method !== 'GET' && (opt.headers || {})['X-Claude-Hub'] !== '1') return json({ detail: 'بلا ترويسة اللوحة' }, 403);
  if (p === '/api/chat/config') return json(CFG);
  if (p === '/api/chat/settings') return json(CFG.settings);
  if (p === '/api/archive/projects') return json([{ uuid: 'p1', name: 'مشروع أ' }, { uuid: 'v', name: 'افتراضي', virtual: true }]);
  if (p === '/api/archive/conversations') return json({ items: LIST, total: LIST.length });
  if (p === '/api/chat/memory/proposals') return json([]);
  if (p === '/api/chat/usage') return json({ api: { by_model: {}, today_usd: 0 }, cli: { today: { total: 1200, cache_pct: 50 }, week: { total: 9000, cache_pct: 40 }, by_model: {}, rate_limit: null }, prices: {} });
  if (p === '/api/chat/usage/accounts') return json({ accounts: {} });
  if (p === '/api/agent/config') return json(AGENT_CFG);
  if (p === '/api/agent/checkpoints') return json({ items: u.searchParams.get('conversation') === 'c1' ? CPS : [] });
  if (p === '/api/agent/checkpoints/cp1/diff') return json({ id: 'cp1', files: [{ path: 'a.py', status: 'modified', diff: '--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n', plus: 1, minus: 1, binary: false, truncated: false },
                                                                     { path: 'b.bin', status: 'modified', diff: '', plus: 0, minus: 0, binary: true, truncated: false }] });
  if (/^\/api\/agent\/checkpoints\/[^/]+\/restore$/.test(p)) return json({ restored: ['a.py'], deleted: [], recreated: [], unchanged: ['b.bin'], skipped: [], includes: [], safety_checkpoint: body && body.dry_run ? null : 'safe1', dry_run: !!(body && body.dry_run) });
  if (p === '/api/agent/context' || p === '/api/agent/compact' || p === '/api/agent/compact/undo') {
    const uid = u.searchParams.get('conversation') || (body && body.conversation);
    if (p.endsWith('/compact')) METER.compacted = uid; else if (p.endsWith('/undo')) METER.compacted = null;
    const on = METER.compacted === uid;
    return json({ conversation: uid, model: 'sonnet', provider: 'openai', window: 200000, used: on ? 9000 : 36000, ratio: on ? 0.045 : 0.18, source: on ? 'estimate' : 'usage',
      threshold: 0.8, keep: 6, auto: true, auto_paused: false, cli: false, turns: on ? 6 : 12, can_compact: !on,
      compaction: on ? { id: 'k1', upto_seq: 1, created_at: 'x', model: 'sonnet', chars: 420, messages: 1, turns: 1, auto: false, after_message_id: 'm1', summary: 'ملخّص ما سبق' } : null });
  }
  if (p === '/api/agent/mentions/suggest') {
    const kind = u.searchParams.get('kind'), q = (u.searchParams.get('q') || '').toLowerCase();
    const all = kind === 'file' ? ['src/app.py', 'src/util.py', 'README.md'] : kind === 'folder' ? ['src'] : [];
    return json({ items: all.filter(x => x.toLowerCase().includes(q)).map(x => ({ kind, value: x, label: x.split('/').pop(), hint: x })) });
  }
  if (p === '/api/agent/mentions/resolve') {
    const refs = (body.text || '').split(' ').filter(t => ['@file:', '@folder:', '@git', '@map'].some(k => t.startsWith(k)));
    (body.mentions || []).forEach(c => refs.push('@' + c.kind + (c.value ? ':' + c.value : '')));
    const items = Array.from(new Set(refs)).map(ref => Object.assign({ ref, kind: ref.slice(1).split(':')[0], value: ref.split(':').slice(1).join(':'), label: 'إشارة', chars: 1234, truncated: false },
      ref.endsWith('.env') ? { chars: 0, error: 'ملف محجوب (أسرار/مفاتيح/نسخ قواعد): .env' } : {}));
    return json({ items, chars: 1234 * items.length, budget: 60000, dropped: 0 });
  }
  if (p === '/api/mcp/servers' && method === 'GET') return json({ servers: MCP });
  let mm = p.match(/^\/api\/mcp\/servers\/([^/]+)$/);
  if (mm && method === 'PATCH') { Object.assign(MCP.find(x => x.id === mm[1]) || {}, body); return json({}); }
  if (p === '/api/sync/memory') return json(MEM);
  mm = p.match(/^\/api\/sync\/memory\/sources\/([^/]+)$/);
  if (mm && method === 'PUT') { MEM.sources.find(x => x.id === mm[1]).inject = body.inject; return json({ source: mm[1], inject: body.inject }); }
  if (p === '/api/sync/scan') return json({ code: { messages: 4, conversations_new: 1 }, imports: { files: 0 } });
  if (p === '/api/sync/status') return json({ config: { sync_on_open: false, code_windows: false, code_dirs: [], sync_code_interval_s: 0, sync_imports_interval_s: 0 },
    code: { conversations: 2, files: 3, roots: [{ label: 'WSL', path: '/home/u/.claude/projects', exists: true }] }, imports: { dir: '/d/imports', pending: [], imported_files: 1 },
    endpoint: { path: '/api/sync/claude', port: 4321, token: SYNC.token } });
  if (p === '/api/sync/token' && method === 'POST') {
    if (body.action === 'rotate') SYNC.token = { set: true, created: '2026-12-23T10:00:00' }, SYNC.n++;
    return json({ token: 'tok-smoke-' + SYNC.n, set: SYNC.token.set, created: SYNC.token.created });
  }
  if (p === '/api/sync/token' && method === 'DELETE') { SYNC.token = { set: false, created: null }; return json({ set: false, created: null }); }
  if (p === '/api/speckit/roots') return json({ roots: [{ root: '/home/u/proj', label: 'مشروع', source: 'project', exists: true, has_specs: true, handoff_running: false }] });
  if (p === '/api/speckit/specs') return json({ root: '/home/u/proj', label: 'مشروع', containers: ['specs'], handoff_running: false,
    specs: [{ id: '001-demo', title: 'تجربة', dir: 'specs/001-demo', files: { spec: true, plan: true, tasks: true }, progress: SPEC.progress, next: SPEC.next, warnings: 0 }] });
  if (p === '/api/speckit/spec') return json(SPEC);
  if (p === '/api/speckit/doc') return json({ name: 'spec', path: 'specs/001-demo/spec.md', text: '# عنوان\n\nنص.', sha: 'b'.repeat(64), mtime: 1, truncated: false });
  if (p === '/api/speckit/context') return json({ text: 'سياق', chars: 4, truncated: false, cuts: [], verify: [], budget: 24000, task: { key: '2', title: 'الثانية', line: 9 }, items: ['T010', 'T011'] });
  if (p === '/api/speckit/mark') return json({ progress: { done: 2, total: 3, tasks_done: 1, tasks_total: 2 }, next: SPEC.next, sha: 'c'.repeat(64), checkpoint_id: 'cpm', changed: [{ ref: 'T010', line: 11, done: true }] });
  if (p === '/api/speckit/verify') return ++verifyTries === 1 ? json({ detail: { needs_confirm: true, reason: 'git push', command: 'git push origin main' } }, 409)
    : json({ command: 'git push origin main', ok: false, exit_code: 1, output: 'rejected', info: 'خروج 1 · 0.2ث', duration_ms: 200, clipped: false, task: '2', index: 0 });
  if (p === '/api/speckit/run') return json({ conversation_uuid: 'c2', user_message_id: 'u9', assistant_message_id: 'a9', speckit: SK });
  if (p === '/api/providers') return json(PROVIDERS);
  if (/^\/api\/providers\/accounts\/[^/]+\/models$/.test(p)) return json({ models: [{ id: 'x/y', label: 'x/y' }] });
  if (/^\/api\/providers\/accounts\/[^/]+$/.test(p) && method === 'PATCH') return json(PROVIDERS.accounts[1]);
  let m = p.match(/^\/api\/archive\/conversations\/([^/]+)$/);
  if (m && method === 'GET') return CONVS[m[1]] ? json(JSON.parse(JSON.stringify(CONVS[m[1]]))) : json({ detail: 'لا محادثة' }, 404);
  m = p.match(/^\/api\/chat\/conversations\/([^/]+)$/);
  if (m && method === 'PATCH') { const c = CONVS[m[1]] || {}; if (body.workspace) c.workspace = body.workspace; return json(Object.assign({}, c, { messages: undefined })); }
  if (p === '/api/chat/conversations' && method === 'POST') { CONVS.n1 = { uuid: 'n1', name: '', origin: 'hub', project_uuid: null, messages: [] }; return json(CONVS.n1); }
  if (/\/context$/.test(p)) return json({ text: 'ctx', chars: 3000, built_at: '2026-12-01T10:00:00', parts: { global_memory: true, knowledge_omitted: [] } });
  if (/\/live$/.test(p)) return json({ detail: 'لا توليد' }, 404);
  if (/\/messages$/.test(p) && method === 'POST') return sse([
    Object.assign({ type: 'start', user_message_id: 'u1', assistant_message_id: 'a1', tools: true, mode: 'new', name: 'عنوان' },
      body && body.mentions ? { mentions: body.mentions.map(c => ({ ref: '@' + c.kind + (c.value ? ':' + c.value : ''), kind: c.kind, value: c.value, label: 'إشارة', chars: 10, truncated: false })) } : {}),
    { type: 'tool_start', id: 'k1', name: 'read_file', target: 'a.py' },
    { type: 'tool_end', id: 'k1', name: 'read_file', target: 'a.py', ok: true, info: '3 أسطر' },
    { type: 'checkpoint_created', checkpoint_id: 'cp9', root: '/home/u/proj', created_at: 'x' },
    { type: 'tool_start', id: 'k2', name: 'edit_file', target: 'a.py' },
    { type: 'tool_approval_required', approval_id: 'ap1', tool_use_id: 'k2', name: 'edit_file', target: 'a.py', diff: '--- a\n+++ b\n', root: '/home/u/proj', expires_at: Date.now() + 600000 },
    { type: 'tool_approval_resolved', approval_id: 'ap1', tool_use_id: 'k2', decision: 'approved' },
    { type: 'tool_end', id: 'k2', name: 'edit_file', target: 'a.py', ok: true, info: '+1' },
    { type: 'block_start', index: 0, block: { type: 'text' } }, { type: 'delta', index: 0, text: 'انتهيت.' }, { type: 'block_stop', index: 0 },
    { type: 'done', message: { id: 'a1', sender: 'assistant', created_at: '2026-12-02T00:00:00', text: 'انتهيت.', blocks: [{ type: 'text', text: 'انتهيت.' }],
        meta: { origin: 'hub', provider: 'cli', model: 'sonnet', status: 'done', checkpoint: { id: 'cp9', files: 1, commands: 0 },
                tool_calls: [{ id: 'k1', name: 'read_file', target: 'a.py', ok: true }, { id: 'k2', name: 'edit_file', target: 'a.py', ok: true, approval: 'approved' }] } } },
  ]);
  // الصفحة الأساسية (لوحة المشاريع): ردود فارغة تكفي للتحميل
  if (p === '/api/projects') return json({ projects: [] });
  if (method === 'GET') return json({ detail: 'غير موجود في الفحص: ' + p }, 404);
  return json({});
}

// ── التشغيل ────────────────────────────────────────────────────────────────────────────────────────
const errors = [];
const vc = new VirtualConsole();
vc.on('jsdomError', e => errors.push('jsdomError: ' + (e.detail && e.detail.stack || e.stack || e.message)));
vc.on('error', (...a) => errors.push('console.error: ' + a.map(x => (x && x.stack) || String(x)).join(' ')));
const dom = new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:9/', pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) {
    Object.defineProperty(w, 'innerWidth', { value: 1440, configurable: true });          // شاشة عريضة: بطاقة Progress ظاهرة افتراضياً
    w.fetch = fetchMock; w.TextDecoder = TextDecoder; w.TextEncoder = TextEncoder; w.confirm = () => true; w.prompt = () => null; w.alert = () => {};
    w.CSS = { escape: s => String(s).replace(/[^\w-]/g, '\\$&') };
    w.EventSource = function () { this.close = () => {}; };
    w.navigator.clipboard = { writeText: async () => {} };
    w.HTMLElement.prototype.scrollIntoView = function () {};
    w.addEventListener('unhandledrejection', ev => errors.push('unhandledrejection: ' + ((ev.reason && ev.reason.stack) || ev.reason)));
  } });
const w = dom.window, d = w.document;
process.on('unhandledRejection', r => errors.push('node unhandledRejection: ' + ((r && r.stack) || r)));
let passed = 0; const failed = [];
const $ = s => d.querySelector(s), $$ = s => Array.from(d.querySelectorAll(s));
const wait = ms => new Promise(r => setTimeout(r, ms || 30));
const click = n => { if (!n) { failed.push('عنصر مفقود للنقر @ ' + new Error().stack.split('\n')[2].trim()); return; } n.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true })); };
const last = (method, re) => calls.filter(c => c.method === method && re.test(c.path)).pop();
function check(name, cond, extra) { if (cond) passed++; else failed.push(name + (extra ? ' — ' + extra : '')); }

(async () => {
  await wait(120);
  const chat = $('#chatView');
  check('الهبوط الافتراضي على المحادثة', chat && !chat.classList.contains('hidden'));
  check('السمة الافتراضية فاتحة', d.documentElement.dataset.theme === 'light');
  check('الأعمدة الثلاثة', !!$('#chSide') && !!$('#chSide2') && !!$('#chMain'));
  check('المبدّل العلوي وزر مساحة الكود </>', $$('#chSide .seg button').length === 4 && $('#chNavIde').textContent === '</>' && !$('#chNavIde').disabled
    && !$('#btnIde').disabled && typeof w.HubChat.compose === 'function');

  // السمة: تبديل فوري يُحفظ
  click($('#chThemeBtn'));
  check('الداكن يُفعَّل ويُحفظ', d.documentElement.dataset.theme === 'dark' && w.localStorage.getItem('nawa.theme') === 'dark');
  click($('#chThemeBtn'));
  check('العودة إلى الفاتح', d.documentElement.dataset.theme === 'light' && w.localStorage.getItem('nawa.theme') === 'light');

  // القائمة: مشاريع وبداخلها محادثاتها، ونقطة صفراء للجارية
  check('مجموعتان (مشروع + عامة)', $$('#chList .chGrp').length === 2, String($$('#chList .chGrp').length));
  check('المجموعة الطويلة تُقتطع مع «عرض الكل»', $$('#chList .chItem').length === 7 && !!$('#chList .chMoreG'), String($$('#chList .chItem').length));
  check('نقطة النشاط على المحادثة الجارية', !!$('#chList .chItem[data-c="c2"] .chDot.busy'));
  click($('#chList .chMoreG')); check('عرض الكل', $$('#chList .chItem').length === 11);
  check('بطاقة الحساب', $('#chAccName').textContent === 'Claude CLI' && !!$('#chAccCard select#chAccount'));

  // منتقي الوضع: محادثة جديدة (read بلا وضع) تُعرض Ask
  const modesOf = () => $$('#agModeBar [data-m]').map(b => b.textContent + (b.classList.contains('on') ? '*' : '')).join(' ');
  check('منتقي الوضع الواحد', modesOf() === 'محادثة Ask* Plan Agent Debug', modesOf());
  check('Auto معطّل خارج Agent/Debug', $('#agAuto').disabled === true);

  // محادثة قديمة: ask بلا agent_mode ⇒ Agent، ولا يُكتب شيء
  const before = calls.length;
  click($('#chList .chItem[data-c="c1"]')); await wait(80);
  check('تحويل العرض للمحادثة القديمة (ask ⇒ Agent)', modesOf() === 'محادثة Ask Plan Agent* Debug', modesOf());
  check('لا كتابة عند الفتح', !calls.slice(before).some(c => c.method !== 'GET'));
  check('العنصر النشط pill', $('#chList .chItem[data-c="c1"]').classList.contains('on'));
  check('رسالة المستخدم الطويلة مطويّة', !!$('#chMsgs .chUser .chClamp') && $('#chMsgs .chMore').textContent === 'Show more');
  click($('#chMsgs .chMore')); check('Show more يفتح', !$('#chMsgs .chUser .chClamp') && $('#chMsgs .chMore').textContent === 'Show less');
  const sum = $('#chMsgs .chBot details.chTl > summary');
  check('الأدوات سطر واحد مدمج', sum && /Used 2 tools/.test(sum.textContent) && /read_file · edit_file/.test(sum.textContent), sum && sum.textContent);
  check('السطر مغلق افتراضياً ويتوسّع', $('#chMsgs details.chTl').open === false && $$('#chMsgs .chTlList .chTlRow').length === 2);
  check('شارة النقطة على الرد', !!$('#chMsgs .chBot .agChip[data-cp="cp1"]'));
  check('لوحة النقاط وعدّادها', $('#agCpBadge').textContent === '1' && $$('#agCps .agCp').length === 1);
  check('أدوات الجلسة', /read_file/.test($('#agTools').textContent), $('#agTools').textContent);
  check('سطر الذاكرة', /ذاكرة عامة/.test($('#chCtx').textContent), $('#chCtx').textContent);

  // Spec-Kit: اللوحة تنتقل إلى مهمة الرد وتختار ما اقترحه النموذج
  await wait(80);
  check('Progress: المواصفة والمهمة', $('#skSpec') && $('#skTask') && $('#skTask').value === '2', $('#skTask') && $('#skTask').value);
  check('الخط الزمني والبند النشط', $$('#skPanel .skIt').length === 2 && $$('#skPanel .skIt.active').length === 1);
  check('اقتراح النموذج مختار بانتظار التأكيد', $$('#skPanel .skIt.sel').length === 1 && /تأكيد تعليم 1 بند/.test(($('#skMark') || {}).textContent || ''));
  click($('#skMark')); await wait(60);
  const mk = last('POST', /speckit\/mark$/);
  check('التعليم بتأكيد المالك', mk && mk.body.expect_sha === 'a'.repeat(64) && mk.body.items.length === 1 && mk.body.items[0].line === 11 && mk.body.items[0].done === true, JSON.stringify(mk && mk.body));
  check('تراجع عن التعليم متاح', !!$('#skUndo'));
  click($('#skPanel [data-v="0"]')); await wait(60);
  const vf = calls.filter(c => /speckit\/verify$/.test(c.path));
  check('التحقق: تأكيد صريح للأمر المصعَّد', vf.length === 2 && !vf[0].body.confirm && vf[1].body.confirm === true && vf[1].body.command === 'git push origin main');
  check('نتيجة التحقق', !!$('#skPanel .skRes.bad') && !$('#chModal').classList.contains('hidden'));
  click($('#chModal #mClose'));
  click($('#skCtx')); await wait(40); check('معاينة السياق', /سياق المهمة/.test($('#chModal').textContent)); click($('#chModal #mClose'));

  // النقاط: الفرق ثم معاينة ثم استرجاع ثم إشعار التراجع
  click($('#agCps [data-diff="cp1"]')); await wait(40);
  check('نافذة الفرق', /a\.py/.test($('#chModal').textContent) && !!$('#chModal .chDiff') && !!$('#agDoRestore'));
  click($('#agDoRestore')); await wait(40);
  check('المعاينة قبل الاسترجاع (dry_run)', last('POST', /cp1\/restore$/).body.dry_run === true && /استرجع 1 ملف/.test($('#agGo').textContent));
  click($('#agGo')); await wait(40);
  check('الاسترجاع الفعلي', last('POST', /cp1\/restore$/).body.dry_run === undefined && $('#chModal').classList.contains('hidden'));
  check('إشعار التراجع بنقطة الأمان', !!$('#agCps [data-undo="safe1"]'));
  click($('#agCps [data-undo="safe1"]')); await wait(40);
  check('التراجع يسترجع نقطة الأمان', !!last('POST', /safe1\/restore$/) && !$('#agCps [data-undo]'));

  // الإرسال من محادثة قديمة: بلا agent_mode؛ والبث يعرض Running ثم السطر النهائي
  $('#chInput').value = 'مرحبا'; click($('#chSend')); await wait(150);
  const sent = last('POST', /c1\/messages$/);
  check('المحادثة القديمة لا يُرسل لها agent_mode', sent && !('agent_mode' in sent.body) && sent.body.permission === 'ask', JSON.stringify(sent && sent.body));
  check('الرد المحفوظ بعد البث', /انتهيت/.test($('#chMsgs').textContent) && !!$('#chMsgs .agChip[data-cp="cp9"]'));
  check('زر الإرسال يعود', $('#chSend').textContent === '↑' && !$('#chSend').classList.contains('stop'));

  // اختيار وضع صراحةً يُحفظ ويُرسل
  click($('#agModeBar [data-m="plan"]')); await wait(40);
  const pw = last('PATCH', /chat\/conversations\/c1$/);
  check('اختيار Plan يُحفظ في مساحة العمل', pw && pw.body.workspace.agent_mode === 'plan' && pw.body.workspace.permission === 'read', JSON.stringify(pw && pw.body));
  click($('#agModeBar [data-m="agent"]')); await wait(40);
  check('Agent ⇒ ask و Auto متاح', last('PATCH', /c1$/).body.workspace.permission === 'ask' && $('#agAuto').disabled === false);
  $('#agAuto').checked = true; $('#agAuto').dispatchEvent(new w.Event('change', { bubbles: true })); await wait(40);
  check('Auto ⇒ auto بعد التأكيد', last('PATCH', /c1$/).body.workspace.permission === 'auto' && last('PATCH', /c1$/).body.workspace.agent_mode === 'agent');
  click($('#agModeBar [data-m=""]')); await wait(40);
  check('«محادثة» ⇒ off بلا وضع', last('PATCH', /c1$/).body.workspace.permission === 'off' && last('PATCH', /c1$/).body.workspace.agent_mode === '');

  // تشغيل مهمة بنقرة
  click($('#agModeBar [data-m="agent"]')); await wait(40);
  if ($('#skUnsel')) click($('#skUnsel'));
  click($('#skRun')); await wait(120);
  const rn = last('POST', /speckit\/run$/);
  check('تشغيل المهمة بالحساب والموديل الحاليين', rn && rn.body.task === '2' && rn.body.spec === 'specs/001-demo' && rn.body.permission === 'ask' && rn.body.account === 'cli:default' && rn.body.model === 'sonnet', JSON.stringify(rn && rn.body));
  check('تُفتح محادثة المهمة', $('#chTitle').textContent === 'تُولَّد الآن');
  check('وضع المحادثة المحفوظ يُعرض', modesOf() === 'محادثة Ask Plan* Agent Debug', modesOf());

  // الطيّ والاتجاه والتنقل
  click($('#chSideBtn')); check('طيّ الشريط الجانبي', chat.classList.contains('noSide') && w.localStorage.getItem('nawa.side.off') === '1'); click($('#chSideBtn'));
  click($('#chSide2Btn')); check('طيّ بطاقة Progress', chat.classList.contains('noSide2')); click($('#chSide2Btn'));
  click($('#chDirBtn')); check('LTR', chat.dir === 'ltr' && w.localStorage.getItem('nawa.dir') === 'ltr'); click($('#chDirBtn')); check('RTL', chat.dir === 'rtl');
  click($('#chClose')); check('«المشاريع» تعيد لوحة Handoff', chat.classList.contains('hidden') && w.localStorage.getItem('nawa.view') === 'projects');
  click($('#btnArchive')); await wait(60); check('الأرشيف يفتح', !$('#archiveView').classList.contains('hidden'));
  click($('#arcNavChat')); await wait(80); check('من الأرشيف إلى المحادثة', !chat.classList.contains('hidden') && $('#archiveView').classList.contains('hidden'));

  // محادثة جديدة: الوضع المختار صراحةً يُرسل مع أول رسالة
  click($('#chNew')); await wait(60);
  check('محادثة جديدة بالافتراضي (Ask بلا كتابة)', modesOf() === 'محادثة Ask* Plan Agent Debug' && $('#chTitle').textContent === 'محادثة جديدة', modesOf());
  click($('#agModeBar [data-m="debug"]')); await wait(30);
  $('#chInput').value = 'شخّص'; click($('#chSend')); await wait(150);
  const first = last('POST', /n1\/messages$/);
  check('الوضع المختار يُرسل مع الرسالة', first && first.body.agent_mode === 'debug' && first.body.permission === 'ask' && first.body.root === '/home/u/proj', JSON.stringify(first && first.body));

  // الإشارات (003): إكمال ‎@‎ بلوحة المفاتيح، الشرائح والمعاينة، قائمة ‎+‎، والإرسال بالحقل المنظّم
  const inp = $('#chInput');
  const type = v => { inp.value = v; inp.selectionStart = inp.selectionEnd = v.length; inp.dispatchEvent(new w.Event('input', { bubbles: true })); };
  const key = (k, n) => (n || inp).dispatchEvent(new w.KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }));
  const menuOpen = () => !!$('#cxMenu') && !$('#cxMenu').classList.contains('hidden');
  const options = () => $$('#cxMenu .cxIt .cxL').map(n => n.textContent);
  const posts = () => calls.filter(c => c.method === 'POST' && c.path.endsWith('/messages')).length;
  const lastPost = () => calls.filter(c => c.method === 'POST' && c.path.endsWith('/messages')).pop();
  const chipsNow = () => $$('#cxChips .cxChip').map(n => n.querySelector('.cxRef').textContent + (n.classList.contains('err') ? '!' : ''));
  check('HubContext محمَّل وشرائحه في مربّع الإدخال', !!w.HubContext && !!$('#chBox #cxChips') && w.HubContext.kinds().join() === 'file,folder,git,archive,spec,map,terminal');
  type('راسل a@b.com'); await wait(20);
  check('البريد ليس إشارة', !menuOpen());
  type('اقرأ @'); await wait(20);
  check('@ يفتح قائمة الأنواع السبعة', menuOpen() && options().length === 7 && options()[6] === 'الطرفية', options().join());
  type('اقرأ @fi'); await wait(20);
  check('الترشيح بالحروف', options().join() === 'ملف', options().join());
  const sentBefore = posts();
  key('Enter'); await wait(80);
  check('Enter يختار النوع ولا يرسل', inp.value === 'اقرأ @file:' && posts() === sentBefore && menuOpen(), inp.value);
  check('اقتراحات القيم من الخادم', options().join() === 'app.py,util.py,README.md', options().join());
  type('اقرأ @file:util'); await wait(80);
  check('البحث يضيّق الاقتراحات', options().join() === 'util.py', options().join());
  key('Tab'); await wait(30);
  check('Tab يدرج الإشارة ويغلق القائمة', inp.value === 'اقرأ @file:src/util.py ' && !menuOpen() && posts() === sentBefore, inp.value);
  type('اقرأ @file:src/util.py و @file:.env'); await wait(80); key('Escape'); await wait(450);
  check('Esc يغلق القائمة', !menuOpen());
  const resolves = () => calls.filter(c => c.path === '/api/agent/mentions/resolve').length, r0 = resolves();
  type('اقرأ @file:src/util.py و @file:.env ثم'); await wait(20); type('اقرأ @file:src/util.py و @file:.env ثم اشرح'); await wait(450);
  check('كتابة كلام عادي لا تعيد حل الإشارات', r0 > 0 && resolves() === r0, r0 + ' → ' + resolves());
  type('اقرأ @file:src/util.py و @file:.env'); await wait(20);
  check('معاينة الشرائح: الحجم والخطأ', chipsNow().join() === '@file:src/util.py,@file:.env!' && $('#cxChips').textContent.includes('1.2k') && $('#cxChips').textContent.includes('محجوب'), chipsNow().join());
  click($('#cxChips .cxChip.err .cxDel')); await wait(30);
  check('حذف شريحة مكتوبة يحذفها من النص', !inp.value.includes('.env') && chipsNow().join() === '@file:src/util.py', inp.value);
  click($('#chAttach')); await wait(20);
  check('زر + يعرض «رفع ملف…» ثم الأنواع', menuOpen() && options()[0] === 'رفع ملف…' && options().length === 8, options().join());
  click($$('#cxMenu .cxIt')[3]); await wait(30);
  check('Git من + يضيف شريحة بلا قيمة', !menuOpen() && chipsNow().includes('@git'), chipsNow().join());
  click($('#chAttach')); await wait(20); click($$('#cxMenu .cxIt')[2]); await wait(80);
  check('مجلد من + يفتح حقل بحث باقتراحاته', menuOpen() && !$('#cxQ').classList.contains('hidden') && options().join() === 'src', options().join());
  key('Enter', $('#cxQ')); await wait(450);
  check('اختيار القيمة يضيف شريحة منظّمة', !menuOpen() && chipsNow().join() === '@file:src/util.py,@git,@folder:src', chipsNow().join());
  click($('#chSend')); await wait(200);
  const withM = lastPost();
  check('الإرسال يحمل mentions المنظّمة', withM && JSON.stringify(withM.body.mentions) === '[{"kind":"git","value":""},{"kind":"folder","value":"src"}]' && withM.body.text.includes('@file:src/util.py'), JSON.stringify(withM && withM.body));
  check('الشرائح تُفرَّغ بعد الإرسال', chipsNow().length === 0);
  check('شرائح الإشارات على رسالة المستخدم', $$('#chMsgs .chUser .cxSent .cxChip .cxRef').map(n => n.textContent).join() === '@git,@folder:src', $$('#chMsgs .cxSent .cxChip').map(n => n.textContent).join());
  type('بلا إشارات'); click($('#chSend')); await wait(200);
  check('بلا شرائح لا يُرسل الحقل', !('mentions' in lastPost().body));

  // مؤشر السياق والضغط (003 T5): المؤشر، النافذة، الضغط والتراجع، الفاصل، وأمر ‎/compact‎
  click($('#chList .chItem[data-c="c1"]')); await wait(200);
  const meter = $('#cxMeter');
  check('مؤشر السياق يظهر للمحادثة المفتوحة', $('#chTitle').textContent === 'محادثة قديمة' && meter && !meter.classList.contains('hidden') && meter.textContent.includes('~18%'), meter && meter.textContent);
  check('لا فاصل قبل الضغط', $$('#chMsgs .cxDivider').length === 0);
  click(meter); await wait(30);
  check('نافذة السياق تعرض التقدير وزر الضغط', !$('#chModal').classList.contains('hidden') && !!$('#chModal #cxCompact') && !$('#chModal #cxUndo') && $('#chModal').textContent.includes('36k / 200k'));
  click($('#chModal #cxCompact')); await wait(120);
  const compactCall = calls.filter(c => c.method === 'POST' && c.path === '/api/agent/compact').pop();
  check('الضغط يُطلب للمحادثة', !!compactCall && compactCall.body.conversation === 'c1');
  check('بعد الضغط: الملخّص وزر التراجع', !!$('#chModal #cxUndo') && $('#chModal .cxSummary').textContent === 'ملخّص ما سبق' && !$('#chModal #cxCompact'));
  click($('#chModal #mClose'));
  const divider = $('#chMsgs .cxDivider');
  check('فاصل «ضُغط ما سبق» بعد آخر رسالة مضغوطة، والرسائل كلها باقية', !!divider && divider.previousElementSibling.dataset.id === 'm1' && $$('#chMsgs .chMsg').length >= 2 && !!meter.querySelector('.cxDot'));
  click(divider && divider.querySelector('[data-act="undo"]')); await wait(120);
  check('التراجع يزيل الفاصل', $$('#chMsgs .cxDivider').length === 0 && calls.some(c => c.path === '/api/agent/compact/undo') && meter.textContent.includes('~18%'));
  const postsBefore = posts();
  type('/compact'); click($('#chSend')); await wait(150);
  check('أمر /compact يضغط ولا يرسل رسالة', posts() === postsBefore && inp.value === '' && $$('#chMsgs .cxDivider').length === 1);

  // 003 T8: Connectors في «Used in this session» ونافذة الإدارة
  check('HubConnectors و HubSync محمَّلان', !!w.HubConnectors && !!w.HubSync && typeof w.HubSync.pair === 'function');
  check('سطر Connectors والخادم المفعّل', ($('#cnBox #cnManage') || {}).textContent === '1 فعّال من 2' && $$('#cnBox .cnLine').length === 1 && /3 tools/.test($('#cnBox .cnLine').textContent),
    ($('#cnBox') || {}).textContent);
  click($('#cnBox #cnManage')); await wait(100);
  check('نافذة الخوادم: بطاقتان وأسماء المتغيرات بلا قيم', $$('#chModal .cnSrv').length === 2 && /env: API_KEY/.test($('#chModal').textContent) && /Claude Desktop/.test($('#chModal').textContent));
  const ghOn = $('#chModal .cnSrv[data-id="gh"] .cnOn');
  if (ghOn) { ghOn.checked = true; ghOn.dispatchEvent(new w.Event('change', { bubbles: true })); } await wait(120);
  check('تفعيل خادم يُرسل PATCH ويحدّث السطر', (last('PATCH', /\/api\/mcp\/servers\/gh$/) || { body: {} }).body.enabled === true && $('#cnBox #cnManage').textContent === '2 فعّال من 2');
  click($('#chModal #mClose'));

  // 003 T9: الذاكرة بمصادرها وزر «مزامنة»
  check('Memory: ثلاثة مصادر بمفاتيح حقن', $$('#syBox [data-src]').length === 3 && $$('#syBox [data-src]').every(c => c.checked) && ($('#syScan') || {}).textContent === 'مزامنة',
    ($('#syBox') || {}).textContent);
  const exp = $('#syBox [data-src="export"]');
  if (exp) { exp.checked = false; exp.dispatchEvent(new w.Event('change', { bubbles: true })); } await wait(100);
  const put = last('PUT', /\/api\/sync\/memory\/sources\/export$/);
  check('إطفاء مصدر يُرسل PUT ويُعاد الرسم', put && put.body.inject === false && $('#syBox [data-src="export"]').checked === false);
  click($('#syScan')); await wait(120);
  check('«مزامنة» تمسح كل المصادر وتعرض الخلاصة', (last('POST', /\/api\/sync\/scan$/) || { body: {} }).body.what === 'all' && /Code: \+4 رسالة في 1 جلسة جديدة/.test($('#syNote').textContent),
    ($('#syNote') || {}).textContent);

  // 003 T10: إقران إضافة المتصفح — الرمز يُعرض بطلب صريح ولا يُحفظ في المتصفح
  click($('#syMore')); await wait(100);
  check('قسم الإقران: العنوان المحلي وزر التوليد', /http:\/\/127\.0\.0\.1:4321\/api\/sync\/claude/.test(($('#chModal #syPair') || {}).textContent || '') &&
    ($('#chModal #syRotate') || {}).textContent === 'توليد رمز' && !$('#chModal #syReveal') && /لا رمز بعد/.test($('#chModal #syPair').textContent));
  click($('#chModal #syRotate')); await wait(100);
  const tokBox = $('#chModal #syToken');
  check('توليد الرمز يعرضه مرة للنسخ', (last('POST', /\/api\/sync\/token$/) || { body: {} }).body.action === 'rotate' && tokBox && tokBox.value === 'tok-smoke-1' &&
    !tokBox.classList.contains('hidden') && tokBox.readOnly && !!$('#chModal #syReveal') && $('#chModal #syRotate').textContent === 'تدوير الرمز');
  check('الرمز لا يُحفظ في المتصفح', !JSON.stringify(Object.assign({}, w.localStorage)).includes('tok-smoke') && !JSON.stringify(Object.assign({}, w.sessionStorage)).includes('tok-smoke'));
  click($('#chModal #syRevoke')); await wait(100);
  check('إلغاء الرمز يعطّل النقطة', !!last('DELETE', /\/api\/sync\/token$/) && $('#chModal #syRotate').textContent === 'توليد رمز' && !$('#chModal #syToken').value);
  click($('#chModal #mClose'));

  // النوافذ القائمة ما زالت تعمل داخل الهيكل الجديد
  click($('#chSettingsBtn')); await wait(80);
  check('نافذة الإعدادات + قسم الوكيل', !!$('#chModal #sMode') && !!$('#chModal #sCp') && !!$('#chModal #sPerm'));
  click($('#chModal #mClose'));
  click($('#chUsage')); await wait(60); check('نافذة الاستهلاك', !$('#chModal').classList.contains('hidden')); click($('#chModal #mClose'));

  // مدير الحسابات: مفتاح think_tags (B-5)
  await w.HubProviders.open(); await wait(40);
  click($('#provView [data-act="edit"][data-ref="openai:or"]')); await wait(40);
  const tt = $('#pvEdit input[name="think_tags"]');
  check('مفتاح think_tags في نموذج الحساب', tt && tt.checked === true);
  tt.checked = false; $('#pvEdit').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); await wait(60);
  check('think_tags يُرسل off', (last('PATCH', /providers\/accounts\//) || { body: {} }).body.think_tags === 'off');

  const real = errors.filter(x => !/غير موجود في الفحص|Not implemented/.test(x));
  console.log('ui smoke: passed=' + passed + ' failed=' + failed.length + ' js_errors=' + real.length);
  failed.forEach(f => console.log('  ✗ ' + f));
  real.slice(0, 12).forEach(x => console.log('  ! ' + String(x).split('\n').slice(0, 4).join('\n    ')));
  process.exit(failed.length || real.length ? 1 : 0);
})().catch(err => { console.log('ui smoke crashed:', err && err.stack || err); errors.slice(0, 8).forEach(x => console.log('  ! ' + String(x).split('\n').slice(0, 4).join('\n    '))); process.exit(2); });
