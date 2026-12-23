"""واجهة Nawa (002 T7) — فحوص ثابتة ونهايات مسارات، بلا متصفح ولا خادم خلفي ولا شبكة.

- الهوية: رموز Claude Desktop Warm Minimalist في index.html (فاتح افتراضي + داكن) وخلو ملفات الواجهة من الألوان الصريحة.
- الهيكل: الأعمدة الثلاثة ومربّع الإدخال ومنتقي الوضع وبطاقة Progress و «Used in this session».
- العقود: ما ترسله الواجهة إلى ‎/api/agent/*‎ و ‎/api/speckit/*‎، وحارس «لا agent_mode للمحادثات القديمة».
- عدم الكسر: معرّفات لوحة Handoff والأرشيف ومدير الحسابات باقية، وملفات الواجهة تُخدم من تطبيق الخادم.
- اختياري: ‎NAWA_JSDOM=<مجلد node_modules فيه jsdom>‎ يشغّل فحص الدخان ‎tests/ui/smoke.js‎ (خارج البوابة: بلا اعتماديات).

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_ui‎
"""
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HERE, HUB):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_agent as ta  # noqa: E402

STATIC = Path(HUB, "static")
HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b(?![0-9a-zA-Z_-])")
# لوحة الألوان المعتمدة (الفاتح الدافئ): الرمز ⇒ القيمة
PALETTE = {"--bg": "#FAF9F5", "--card": "#FFFFFF", "--surface": "#F0EEE7", "--border": "#E6E4DD", "--text": "#1C1B18",
           "--text-2": "#6E6C65", "--accent": "#D97757", "--busy": "#EAB308"}


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def block(css: str, selector: str) -> str:
    """جسم أول قاعدة CSS تبدأ بالمحدِّد."""
    i = css.index(selector + " {")
    return css[i:css.index("}", i)]


class Theme(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")
        self.css = self.html[self.html.index("<style>"):self.html.index("</style>")]

    def test_warm_light_palette_is_the_default(self):
        root = block(self.css, ":root")
        for token, value in PALETTE.items():
            self.assertRegex(root, re.escape(token) + r":\s*" + value + r"\b", token)
        self.assertIn("--r-card: 14px", root)
        self.assertIn("--r-composer: 18px", root)
        self.assertIn("color-scheme: light", root)

    def test_dark_theme_overrides_every_semantic_token(self):
        light, dark = block(self.css, ":root"), block(self.css, '[data-theme="dark"]')
        names = lambda b: set(re.findall(r"(--[a-z0-9-]+):", b))       # noqa: E731
        missing = names(light) - names(dark) - {"--r-card", "--r-composer"}
        self.assertEqual(missing, set())
        self.assertIn("color-scheme: dark", dark)
        self.assertRegex(dark, r"--accent:\s*#D97757")                 # لون التأكيد واحد في السمتين

    def test_theme_is_applied_before_paint_and_saved(self):
        head = self.html[:self.html.index("<style>")]
        self.assertIn("nawa.theme", head)
        self.assertIn("window.NawaTheme", head)
        self.assertIn("d.dataset.theme = read()", head)
        self.assertLess(head.index("window.NawaTheme"), head.index("/vendor/tailwind.js"))       # قبل Tailwind والرسم: بلا وميض
        self.assertIn("return 'light'", head)                                                    # الافتراضي فاتح

    def test_tailwind_colors_read_the_theme_variables(self):
        head = self.html[:self.html.index("<style>")]
        for family in ("slate", "red", "amber", "emerald", "sky", "violet"):
            self.assertIn(f"{family}: fam('{family}')", head, family)
            for shade in (50, 500, 950):
                for blk in (":root", '[data-theme="dark"]'):
                    self.assertRegex(block(self.css, blk), rf"--{family}-{shade}:\d+ \d+ \d+;", (family, shade, blk))
        self.assertIn("<alpha-value>", head)
        self.assertIn("borderColor: line", head)

    def test_no_literal_colors_outside_the_token_blocks(self):
        rest = self.css[self.css.index("html, body {"):]
        self.assertEqual([m for m in HEX.findall(rest) if m.lower() != "#fff"], [])
        for name in ("chat.js", "agent.js", "speckit.js", "providers.js", "context.js", "connectors.js", "sync.js"):
            src = read(name)
            self.assertEqual(HEX.findall(src), [], name)
            self.assertNotIn("rgba(", src, name)
            self.assertIn("var(--", src, name)

    def test_legacy_views_keep_only_the_accent_literal(self):
        body = self.html[self.html.index("</style>"):]
        self.assertEqual({m.lower() for m in HEX.findall(body)} - {"#d97757"}, set())
        self.assertEqual({m.lower() for m in HEX.findall(read("archive.js"))} - {"#d97757"}, set())


class Shell(unittest.TestCase):
    def setUp(self):
        self.chat, self.agent, self.sk, self.html = read("chat.js"), read("agent.js"), read("speckit.js"), read("index.html")
        self.ctx = read("context.js")

    def test_three_columns_and_composer(self):
        for needle in ('id="chSide"', 'id="chSide2"', 'id="chMain"', 'id="chBox"', 'id="chInput"', 'id="chSend"', 'id="chAttach"', 'id="chBar"',
                       'id="chModel"', 'id="chEffort"', 'id="agModeBar"', 'id="skPanel"', 'id="agSession"', 'id="agTools"', 'id="agCps"', 'id="agCpBadge"',
                       'id="chAccCard"', 'id="chAccount"', 'id="chSideBtn"', 'id="chSide2Btn"', 'id="chThemeBtn"', 'id="chDirBtn"', 'id="chNavArchive"'):
            self.assertIn(needle, self.chat, needle)
        for label in ("Progress", "Used in this session", "Connectors / Tools", "Memory", "Checkpoints", "Show more", "Used tool", "Running", "Waiting for approval"):
            self.assertIn(label, self.chat, label)
        self.assertIn("#chSide{width:260px", self.chat)
        self.assertIn("border-radius:var(--r-card)", self.chat)
        self.assertIn("border-radius:var(--r-composer)", self.chat)
        self.assertLess(self.chat.index('id="chBox"'), self.chat.index('id="chBar"'))       # سطر المنتقيات خارج البطاقة وتحتها
        self.assertNotIn('id="chPerm"', self.chat)                                           # منتقي واحد للوضع بدل قائمة الصلاحية

    def test_shell_is_direction_agnostic(self):
        for name, src in (("chat.js", self.chat), ("agent.js", self.agent), ("speckit.js", self.sk), ("context.js", self.ctx)):
            self.assertEqual(re.findall(r"(?<![\w-])(?:m[lr]-auto|text-(?:left|right)|p[lr]-\d|border-[lr])(?![\w-])", src), [], name)
            self.assertEqual(re.findall(r"(?<![\w-])(?:margin|padding|border)-(?:left|right)\s*:", src), [], name)
        self.assertIn("root.dir = LS.get('nawa.dir', 'rtl')", self.chat)
        self.assertIn("margin-inline-start:auto", self.chat)

    def test_top_switch_is_the_same_in_every_panel(self):
        self.assertIn("window.NawaNav", self.html)
        self.assertIn("NawaNav.go('archive')", self.html)
        for src in (self.html, self.chat, read("archive.js")):
            self.assertIn('class="seg"', src)
            for label in ("محادثة", "الأرشيف", "المشاريع"):
                self.assertIn(">" + label + "<", src)
        self.assertIn("&lt;/&gt;", self.html)                                                # الموضع التمهيدي لمساحة الكود
        self.assertIn("&lt;/&gt;", self.chat)

    def test_legacy_ids_survive(self):
        for needle in ('id="btnChat"', 'id="btnArchive"', 'id="btnAccounts"', 'id="btnProviders"', 'id="projectList"', 'id="accountsView"', 'id="content"',
                       'id="toasts"', 'id="logView"', 'id="aAcross"', 'id="autoLine"', 'id="decisionCard"', 'id="btnStart"', 'id="btnAuto"', 'id="btnMemSave"'):
            self.assertIn(needle, self.html, needle)
        order = [self.html.index(f'<script src="/{n}"></script>') for n in ("archive-ui.js", "providers-ui.js", "agent-ui.js", "speckit-ui.js", "chat-ui.js")]
        self.assertEqual(order, sorted(order))                                               # chat.js آخراً: يجد HubAgent و HubSpecKit جاهزين
        for needle in ("window.HubBlocks", "window.HubArchive", 'id="arcBtnClose"', 'id="arcChat"'):
            self.assertIn(needle, read("archive.js"), needle)
        self.assertIn("window.HubProviders", read("providers.js"))
        self.assertIn("window.HubChat = { open, close", self.chat)

    def test_mode_picker_contract(self):
        self.assertIn("window.HubAgent = { init, modes, conversation, event, badges", self.agent)
        self.assertIn("/api/agent/config", self.agent)
        self.assertIn("label: 'محادثة'", self.agent)
        # التحويل للمحادثات القديمة (OD-002.2): off ← محادثة · read ← Ask · ask/auto ← Agent
        self.assertIn("return ws.permission === 'off' ? '' : ws.permission === 'read' ? 'ask' : 'agent';", self.agent)
        # agent_mode لا يُرسل إلا إن اختير صراحةً
        self.assertIn("C.ws.agent_mode != null ? { agent_mode: C.ws.agent_mode } : {}", self.chat)
        self.assertIn("patch.permission === 'auto' && (C.ws || {}).permission !== 'auto'", self.chat)      # Auto يُؤكَّد قبل حفظه
        self.assertIn("confirm(", self.chat[self.chat.index("function pickMode"):self.chat.index("function pickMode") + 700])

    def test_checkpoints_contract(self):
        for needle in ("/api/agent/checkpoints?limit=30&conversation=", "/diff", "/restore", "dry_run: true", "safety_checkpoint", "checkpoint_created", "data-undo", "data-cp"):
            self.assertIn(needle, self.agent, needle)
        self.assertLess(self.agent.index("dry_run: true"), self.agent.index("B.api('POST', url, {})"))      # المعاينة قبل الاسترجاع

    def test_speckit_contract(self):
        self.assertIn("window.HubSpecKit = { init", self.sk)
        for path in ("/api/speckit/roots", "/api/speckit/specs?", "/api/speckit/spec?", "/api/speckit/doc?", "/api/speckit/context", "/api/speckit/run",
                     "/api/speckit/mark", "/api/speckit/verify"):
            self.assertIn(path, self.sk, path)
        for needle in ("expect_sha: K.data.sha", "confirm: true", "needs_confirm", "command: t.verify[i]", "api_folders: folders.concat([K.root])", "handoff_running",
                       "'X-Claude-Hub': '1'"):
            self.assertIn(needle, self.sk, needle)
        self.assertNotIn("tasks.md', '", self.sk)                                            # اللوحة لا تكتب الملف بنفسها: كل كتابة عبر ‎/api/speckit/mark‎

    def test_mentions_contract(self):
        """003 T3 — إكمال ‎@‎ وشرائح الإشارات: ما يكشفه ‎context.js‎ وما يرسله، وجسره في ‎chat.js‎."""
        ctx = self.ctx
        self.assertIn("window.HubContext = { init, compose, sent, conversation, event, badges", ctx)
        for needle in ("/api/agent/mentions/suggest?kind=", "/api/agent/mentions/resolve", "mentions: S.chips", "root: root()",
                       "body.mentions = S.chips.map(c => ({ kind: c.kind, value: c.value }))", "ev.stopImmediatePropagation()",
                       "B.el('chFile').click()", "role=\"listbox\"", "role=\"option\"", "inset-inline-start", "var(--r-card)"):
            self.assertIn(needle, ctx, needle)
        from agent import mentions
        self.assertEqual(re.findall(r"\{ kind: '(\w+)', label:", ctx), list(mentions.KINDS))       # أنواع الخادم نفسها (004: ومعها ‎terminal‎)
        self.assertIn("if (S.chips.length) body.mentions", ctx)                              # بلا شرائح لا يُضاف الحقل
        self.assertNotIn("localStorage", ctx)                                                # لا يحفظ شيئاً: الحل والحفظ على الخادم
        chat = self.chat
        self.assertIn("[window.HubAgent, window.HubSpecKit, window.HubContext, window.HubConnectors, window.HubSync].filter(Boolean)", chat)
        send = chat[chat.index("async function send()"):chat.index("async function stop()")]
        self.assertLess(send.index("notify('compose', body)"), send.index("fetch('/api/chat/conversations/'"))
        self.assertLess(send.index("if (!resp || !resp.ok)"), send.index("notify('sent')"))       # الشرائح تبقى إن رُفض الإرسال
        self.assertIn("window.HubContext ? window.HubContext.badges(m) : ''", chat)
        self.assertIn("el('chAttach').onclick = () => { el('chFile').value = ''; el('chFile').click(); }", chat)       # الرفع يعمل بلا context.js
        html = self.html
        self.assertLess(html.index('src="/context-ui.js"'), html.index('src="/chat-ui.js"'))

    def test_context_meter_and_compaction_contract(self):
        """003 T5 — مؤشر السياق وزر الضغط والتراجع وفاصل «ضُغط ما سبق» وأمر ‎/compact‎."""
        ctx, chat = self.ctx, self.chat
        for needle in ("/api/agent/context?conversation=", "'/api/agent/compact'", "'/api/agent/compact/undo'", "meter.id = 'cxMeter'",
                       "class=\"cxDivider\" role=\"separator\"", "c.after_message_id", "event, badges, command, painted",
                       "ev.type === 'compaction_done'", "لم تُحذف أي رسالة", "inline-size:"):
            self.assertIn(needle, ctx, needle)
        self.assertIn("B.el('chWsSide').insertAdjacentElement('beforebegin', meter)", ctx)       # في السطر الهادئ تحت مربّع الإدخال
        self.assertIn("if (EXT().some(x => x.command && x.command(text)))", chat)
        send = chat[chat.index("async function send()"):chat.index("async function stop()")]
        self.assertLess(send.index("x.command(text)"), send.index("ensureConv()"))           # الأمر لا ينشئ محادثة ولا يرسل
        paint = chat[chat.index("function paintMessages()"):chat.index("async function paintHeader()")]
        self.assertIn("notify('painted');", paint)

    def test_think_tags_switch_in_account_form(self):
        src = read("providers.js")
        self.assertIn('name="think_tags"', src)
        self.assertIn("body.think_tags = f.think_tags.checked ? 'auto' : 'off'", src)
        # 003 T6: مفتاح واجهة OpenAI (تلقائي / Chat Completions / Responses) لحسابات OpenAI المتوافقة وحدها
        self.assertIn('<select name="api" class="field text-sm">', src)
        self.assertIn("if (f.api) body.api = f.api.value;", src)
        self.assertIn("p.api === 'responses' ? 'Responses' : 'Chat Completions'", src)
        self.assertIn("a.provider === 'openai'", src)


class Served(ta.ChatBase):
    """ملفات الواجهة من تطبيق الخادم نفسه (ببيانات مؤقتة)."""

    def app(self):
        import server
        self.assertNotEqual(os.path.realpath(server.DATA_DIR), os.path.realpath(os.path.join(HUB, "data")))
        return server.app

    def get(self, path, **headers):
        return self.e.tc.call(self.app(), "GET", path, headers=list(headers.items()))

    def test_ui_files_are_served(self):
        for path, marker, name in (("/agent-ui.js", b"window.HubAgent", "agent.js"), ("/speckit-ui.js", b"window.HubSpecKit", "speckit.js"),
                                   ("/context-ui.js", b"window.HubContext", "context.js"), ("/connectors-ui.js", b"window.HubConnectors", "connectors.js"), ("/sync-ui.js", b"window.HubSync", "sync.js")):
            st, body = self.get(path)
            self.assertEqual(st, 200, path)
            self.assertIn(marker, body)
            self.assertEqual(body, (STATIC / name).read_bytes())
        st, body = self.get("/")
        html = body.decode()
        self.assertEqual(st, 200)
        for needle in ('src="/agent-ui.js"', 'src="/speckit-ui.js"', 'src="/context-ui.js"', 'src="/chat-ui.js"', 'src="/archive-ui.js"', 'src="/providers-ui.js"', "NawaTheme", "#FAF9F5"):
            self.assertIn(needle, html, needle)
        self.assertIn(b"HubChat", self.get("/chat-ui.js")[1])

    def test_ui_files_obey_the_local_guard(self):
        for path in ("/agent-ui.js", "/speckit-ui.js", "/context-ui.js", "/connectors-ui.js", "/api/mcp/servers", "/sync-ui.js", "/api/sync/status",
                     "/api/sync/memory"):
            self.assertEqual(self.get(path, host="evil.example")[0], 403, path)

    def test_mcp_routes_are_mounted_behind_the_guard(self):
        """003 T8 — ‎/api/mcp/*‎ على تطبيق الخادم: القراءة تعمل، والكتابة بلا الترويسة الخاصة أو بأصل غريب مرفوضة."""
        import json
        app, call = self.app(), self.e.tc.call
        st, body = self.get("/api/mcp/servers")
        self.assertEqual((st, "servers" in json.loads(body)), (200, True))
        new = json.dumps({"id": "ui-guard-probe", "transport": "stdio", "command": "x"})
        self.assertEqual(call(app, "POST", "/api/mcp/servers", new)[0], 403)
        self.assertEqual(call(app, "POST", "/api/mcp/servers", new, headers=[("x-claude-hub", "1"), ("origin", "https://claude.ai")])[0], 403)
        self.assertEqual(call(app, "POST", "/api/mcp/desktop/import", "{}")[0], 403)
        st, body = call(app, "POST", "/api/mcp/servers", new, headers=[("x-claude-hub", "1")])
        self.assertEqual((st, json.loads(body)["enabled"]), (200, False))
        self.assertEqual(call(app, "DELETE", "/api/mcp/servers/ui-guard-probe", headers=[("x-claude-hub", "1")])[0], 200)

    def test_sync_endpoint_is_the_only_guard_exception_and_keeps_its_own_guard(self):
        """003 T10 — ‎POST /api/sync/claude‎ يمر من LocalGuard بلا ‎X-Claude-Hub‎ ليصل حارسه هو؛ وكل ما عداه كما كان."""
        import json
        app, call = self.app(), self.e.tc.call
        ext = "chrome-extension://" + "abcdefghijklmnop" * 2
        ping = json.dumps({"kind": "ping"})
        for path in ("/api/sync/scan", "/api/sync/token", "/api/sync/imports/upload"):
            self.assertEqual(call(app, "POST", path, "{}")[0], 403, path)                # بلا الترويسة الخاصة
        self.assertEqual(call(app, "DELETE", "/api/sync/token")[0], 403)
        self.assertEqual(call(app, "POST", "/api/sync/token", '{"action": "rotate"}', headers=[("x-claude-hub", "1"), ("origin", ext)])[0], 403)
        st, body = call(app, "POST", "/api/sync/claude", ping, headers=[("origin", ext)])
        self.assertEqual((st, b"X-Claude-Hub" in body), (401, False))                    # وصل حارس النقطة: لا رمز بعد
        self.assertEqual(call(app, "POST", "/api/sync/claude", ping, headers=[("host", "evil.example"), ("origin", ext)])[0], 403)
        st, body = call(app, "POST", "/api/sync/token", '{"action": "rotate"}', headers=[("x-claude-hub", "1")])
        token = json.loads(body)["token"]
        try:
            self.assertEqual(call(app, "POST", "/api/sync/claude", ping, headers=[("origin", "https://claude.ai"), ("x-nawa-sync-token", token)])[0], 403)
            self.assertEqual(call(app, "POST", "/api/sync/claude", ping, headers=[("x-claude-hub", "1"), ("origin", ext)])[0], 401)       # الترويسة ليست رمزاً
            st, body = call(app, "POST", "/api/sync/claude", ping, headers=[("origin", ext), ("x-nawa-sync-token", token)])
            self.assertEqual((st, json.loads(body)), (200, {"ok": True, "kind": "ping", "app": "nawa"}))
            self.assertEqual(call(app, "POST", "/api/sync/claude/", ping, headers=[("origin", ext), ("x-nawa-sync-token", token)])[0], 403)     # المسار بحرفه
            self.assertEqual(call(app, "PUT", "/api/sync/claude", ping, headers=[("origin", ext), ("x-nawa-sync-token", token)])[0], 405)
            self.assertNotIn(token.encode(), self.get("/api/sync/status")[1])
        finally:
            self.assertEqual(call(app, "DELETE", "/api/sync/token", headers=[("x-claude-hub", "1")])[0], 200)

    def test_workspace_routes_are_mounted_behind_the_guard(self):
        """004 T1 — ‎/api/workspace/*‎ على تطبيق الخادم: الجذور من المشاريع والمجلدات المحفوظة، والكتابة بلا الترويسة أو بأصل غريب مرفوضة."""
        import json
        app, call = self.app(), self.e.tc.call
        st, body = self.get("/api/workspace/roots")
        self.assertEqual((st, isinstance(json.loads(body)["roots"], list)), (200, True))
        self.assertEqual(self.get("/api/workspace/roots", host="evil.example")[0], 403)
        self.assertEqual(call(app, "GET", "/api/workspace/tree", query="root=/etc")[0], 404)                 # ليس جذراً مسجلاً
        self.assertEqual(call(app, "GET", "/api/workspace/file", query="root=/etc&path=passwd")[0], 404)
        new = json.dumps({"root": "/tmp", "path": "nawa-guard-probe.txt", "content": "x", "create": True})
        self.assertEqual(call(app, "PUT", "/api/workspace/file", new)[0], 403)
        self.assertEqual(call(app, "PUT", "/api/workspace/file", new, headers=[("x-claude-hub", "1"), ("origin", "https://example.com")])[0], 403)
        self.assertEqual(call(app, "PUT", "/api/workspace/file", new, headers=[("x-claude-hub", "1")])[0], 404)               # مرّ الحارس فرفضه الجذر
        for path in ("/api/workspace/fs/create", "/api/workspace/fs/rename", "/api/workspace/fs/delete"):
            self.assertEqual(call(app, "POST", path, "{}")[0], 403, path)
        self.assertFalse(os.path.exists("/tmp/nawa-guard-probe.txt"))

    def test_websocket_upgrades_pass_the_guard_only_from_the_dashboard_origin(self):
        """004 T4 — فرع ‎websocket‎ في ‎LocalGuard‎: ‎Host‎ محلي و ‎Origin‎ حاضر ومطابق، ثم تذكرة المسار. قبل ذلك كانت الترقية تمرّ بلا فحص."""
        import asyncio
        import server
        from workspace import guard as wguard
        app = self.app()
        host = f"127.0.0.1:{server.PORT}"

        def upgrade(guarded, path="/api/workspace/terminals/nope/ws", origin=f"http://{host}", hostname=host, query=b""):
            sent, reached = [], []

            async def inner(scope, receive, send):
                reached.append(scope["path"])
                await send({"type": "websocket.close", "code": 4000})
            scope = {"type": "websocket", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "ws", "path": path, "raw_path": path.encode(),
                     "query_string": query, "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", server.PORT), "subprotocols": [],
                     "headers": [(b"host", hostname.encode())] + ([(b"origin", origin.encode())] if origin is not None else [])}

            async def run():
                q = asyncio.Queue()
                await q.put({"type": "websocket.connect"})

                async def send(msg):
                    sent.append(msg)
                await asyncio.wait_for((server.LocalGuard(inner) if guarded == "unit" else app)(scope, q.get, send), 10)
            asyncio.run(run())
            return sent, reached
        self.assertEqual(upgrade("unit"), ([{"type": "websocket.close", "code": 4000}], ["/api/workspace/terminals/nope/ws"]))       # الأصل المطابق يمرّ
        for kw in (dict(origin=None), dict(origin="https://evil.example"), dict(origin="null"), dict(origin=f"http://127.0.0.1:{server.PORT + 1}"),
                   dict(hostname="evil.example"), dict(hostname=f"attacker.test:{server.PORT}"), dict(path="/any/other/path", origin=None)):
            self.assertEqual(upgrade("unit", **kw), ([{"type": "websocket.close", "code": 1008}], []), kw)                   # لا يصل التطبيق أصلاً
        sent, _ = upgrade("app")                                                             # على التطبيق كله: مرّ الحارس فرفضه مسار الطرفية (لا تذكرة)
        self.assertEqual([m["type"] for m in sent], ["websocket.close"])
        self.assertEqual(self.e.tc.call(app, "POST", "/api/workspace/terminals", "{}")[0], 403)                         # إنشاء جلسة بلا الترويسة
        self.assertEqual(self.e.tc.call(app, "POST", "/api/workspace/terminals", '{"root": "/"}', headers=[("x-claude-hub", "1")])[0], 404)
        self.assertEqual(self.e.tc.call(app, "POST", "/api/workspace/terminals/nope/ticket", "{}")[0], 403)             # التذكرة تُطلب بالترويسة
        self.assertEqual(self.e.tc.call(app, "POST", "/api/workspace/terminals/nope/ticket", "{}", headers=[("x-claude-hub", "1")])[0], 404)
        self.assertEqual(self.e.tc.call(app, "POST", "/api/workspace/terminals/nope/ticket", "{}", headers=[("x-claude-hub", "1"), ("origin", "https://evil.example")])[0], 403)
        self.assertEqual(self.e.tc.call(app, "GET", "/api/workspace/terminals/nope/stream", query="ticket=x")[0], 403)
        self.assertTrue(wguard.local_hosts(server.PORT) == server.LocalGuard(None).hosts)                                # قائمة واحدة للمضيفين في الطبقتين
        start = Path(HUB, "start.sh").read_text(encoding="utf-8")
        self.assertIn("websockets", Path(HUB, "requirements.txt").read_text(encoding="utf-8"))
        step = start[start.index("import websockets"):]
        self.assertIn("|| echo", step[:step.index("\nfi\n")])                                                           # خطوة غير قاتلة (OD-004.9)
        self.assertIn("grep -v '^websockets' requirements.txt", start)

    def test_config_feeds_the_mode_picker(self):
        import json
        st, body = self.get("/api/agent/config")
        cfg = json.loads(body)
        self.assertEqual(st, 200)
        self.assertEqual([m["id"] for m in cfg["modes"]], ["ask", "plan", "agent", "debug"])
        self.assertEqual({m["id"]: m["permission"]["ceiling"] for m in cfg["modes"]}, {"ask": "read", "plan": "read", "agent": "auto", "debug": "auto"})
        for m in cfg["modes"]:
            self.assertTrue(m["label"] and m["description"])


    def test_connectors_contract(self):
        """003 T8 — قسم Connectors ونافذة إدارة خوادم MCP واستيراد Claude Desktop."""
        cn, chat, html = read("connectors.js"), read("chat.js"), read("index.html")
        self.assertIn("window.HubConnectors = { init, conversation, event, refresh, serverOf }", cn)
        for needle in ("'/api/mcp/servers'", "'/api/mcp/servers/' + encodeURIComponent(id) + '/test'", "'/tools'", "'/api/mcp/desktop/discover'",
                       "'/api/mcp/desktop/import', { path: f.path, names }", "{ enabled: ev.target.checked }", "{ trusted: ev.target.checked }",
                       "{ always_ask: ev.target.checked }", "{ read_tools: Array.from(read) }", "B.el('cnBox')", "/^mcp__([a-z0-9-]+)__/"):
            self.assertIn(needle, cn, needle)
        self.assertIn("يشغّل هذا الأمر على جهازك", cn)                                          # تفعيل خادم stdio بتأكيد صريح
        self.assertIn("(معطّلاً)", cn)
        self.assertNotIn("localStorage", cn)                                                 # لا يحفظ سراً ولا إعداداً في المتصفح
        self.assertNotIn("env_values", cn)
        session = chat[chat.index('<section id="agSession">'):chat.index('</section></div></aside>')]
        self.assertIn('<div id="cnBox"></div>', session)
        self.assertLess(session.index("Connectors / Tools"), session.index('id="cnBox"'))
        self.assertLess(session.index('id="cnBox"'), session.index(">Memory<"))
        self.assertLess(html.index('src="/connectors-ui.js"'), html.index('src="/chat-ui.js"'))

    def test_sync_and_memory_sources_contract(self):
        """003 T9 — «مزامنة» والسحب والإفلات وقسم Memory بمصادره ومفاتيح حقنه."""
        sy, chat, html = read("sync.js"), read("chat.js"), read("index.html")
        self.assertIn("window.HubSync = { init, conversation, scan, upload, pair, refresh: loadMemory }", sy)
        for needle in ("'/api/sync/memory'", "'/api/sync/memory/sources/' + encodeURIComponent(c.dataset.src), { inject: c.checked }",
                       "'/api/sync/scan', { what }", "'/api/sync/imports/upload?filename=' + encodeURIComponent(f.name)", "'X-Claude-Hub': '1'",
                       "'/api/sync/status'", "'/api/sync/config'", "if (st.config.sync_on_open) scan('all', true)", "addEventListener('drop'",
                       "B.el('syBox')", "/\\.zip$/i"):
            self.assertIn(needle, sy, needle)
        self.assertNotIn("claude.ai/api", sy)                                                # G-08: الواجهة لا تتصل بغير اللوحة
        self.assertNotIn("https://", sy)
        self.assertNotIn("localStorage", sy)
        session = chat[chat.index('<section id="agSession">'):chat.index('</section></div></aside>')]
        self.assertLess(session.index(">Memory<"), session.index('<div id="syBox"></div>'))
        self.assertLess(session.index('<div id="syBox"></div>'), session.index(">Checkpoints<"))
        self.assertLess(html.index('src="/sync-ui.js"'), html.index('src="/chat-ui.js"'))
        self.assertIn("{ code: 'Code', sync: 'Sync' }[c.origin] || 'أرشيف'", chat)             # FR-408: المصدر ظاهر في القائمة

    def test_extension_pairing_contract(self):
        """003 T10 — قسم «إضافة المتصفح»: العنوان المحلي والمنفذ، وتوليد الرمز وعرضه بطلب صريح، دون حفظه في المتصفح."""
        sy = read("sync.js")
        pair = sy[sy.index("function pair(host, st) {"):sy.index("// ── الجسر")]
        for needle in ("'http://127.0.0.1:' + (ep.port || location.port || 4321) + (ep.path || '/api/sync/claude')", "api('POST', '/api/sync/token', { action })",
                       "api('DELETE', '/api/sync/token')", "show('rotate')", "show('reveal')", "extensions/nawa-claude-sync/", "Load unpacked",
                       'id="syToken"', "readonly", "confirm("):
            self.assertIn(needle, pair, needle)
        self.assertIn("if (window.HubSync.pair) window.HubSync.pair(q('syPair'), st);", sy)
        self.assertIn('<section id="syPair"></section>', sy)
        for banned in ("localStorage", "sessionStorage", "document.cookie", "console.", "clipboard"):
            self.assertNotIn(banned, sy, banned)                                         # الرمز يُعرض فقط: لا يُحفظ ولا يُسجَّل
        self.assertEqual(sy.count("r.token"), 1)


class Syntax(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node غير مثبت")
    def test_every_static_script_parses(self):
        for f in sorted(STATIC.glob("*.js")) + [Path(HERE, "ui", "smoke.js")]:
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, timeout=60)
            self.assertEqual(r.returncode, 0, f"{f.name}: {r.stderr.decode('utf-8', 'replace')[:400]}")

    @unittest.skipUnless(shutil.which("node"), "node غير مثبت")
    def test_mention_preview_signature(self):
        """003 T3 — المعاينة لا تعيد الحل إلا إن تغيّرت الإشارات نفسها (المكتوبة أو الشرائح أو الجذر)، لا عند كل ضغطة مفتاح."""
        js = r"""
const vm = require('vm'), fs = require('fs');
const w = {};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { window: w, document: {}, setTimeout, clearTimeout });
const sig = w.HubContext.signature, git = [{ kind: 'git', value: '' }];
console.log(JSON.stringify({
  plain: sig('نص عادي بلا إشارات', [], '/r'),
  email: sig('راسل a@file.com أو x@map', [], '/r'),
  prose: sig('اقرأ @file:a.py', [], '/r') === sig('اقرأ @file:a.py ثم اشرح الدالة الأولى بالتفصيل، a@b.com', [], '/r'),
  value: sig('اقرأ @file:a.py', [], '/r') === sig('اقرأ @file:a.pyx', [], '/r'),
  added: sig('اقرأ @file:a.py', [], '/r') === sig('اقرأ @file:a.py و @git', [], '/r'),
  chip: sig('نص', git, '/r') !== '' && sig('نص', git, '/r') === sig('نص آخر أطول', git, '/r'),
  chips: sig('نص', git, '/r') === sig('نص', git.concat([{ kind: 'folder', value: 'src' }]), '/r'),
  root: sig('@map', [], '/r') === sig('@map', [], '/other'),
  quoted: sig('انظر @file:"my file.py:3-9" ثم', [], '/r'),
  kinds: ['file:x', 'folder:x', 'git', 'archive:x', 'spec:x', 'map'].every(k => sig('(@' + k + ')', [], '') !== ''),
}));
"""
        r = subprocess.run(["node", "-e", js, str(STATIC / "context.js")], capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[:600])
        import json
        got = json.loads(r.stdout.decode("utf-8"))
        self.assertEqual((got["plain"], got["email"]), ("", ""))                             # لا إشارة ⇒ لا طلب أصلاً
        self.assertTrue(got["prose"] and got["chip"] and got["kinds"], got)                  # الكلام العادي لا يغيّر البصمة
        self.assertFalse(got["value"] or got["added"] or got["chips"] or got["root"], got)   # وما يغيّر النتيجة يغيّرها
        self.assertIn('@file:\\"my file.py:3-9\\"', got["quoted"])                              # القيمة بين علامتي تنصيص كاملةً
        ctx = read("context.js")
        self.assertIn("if (sig === S.sig) {", ctx)
        self.assertIn("if (sig === S.asking) return;", ctx)
        import agent.mentions as mentions
        self.assertEqual(tuple(re.search(r"REF_RX = /.*?@\(([a-z|]+)\)", ctx).group(1).split("|")), mentions.KINDS)       # أنواع الخادم نفسها

    @unittest.skipUnless(shutil.which("node") and os.environ.get("NAWA_JSDOM"), "اختياري: NAWA_JSDOM=<node_modules فيه jsdom>")
    def test_jsdom_smoke(self):
        r = subprocess.run(["node", str(Path(HERE, "ui", "smoke.js"))], capture_output=True, timeout=180, env={**os.environ, "NODE_PATH": os.environ["NAWA_JSDOM"]})
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out[-1500:])
        self.assertRegex(out, r"failed=0 js_errors=0")


if __name__ == "__main__":
    unittest.main()
