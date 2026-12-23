"""واجهة Nawa (002 T7) — فحوص ثابتة ونهايات مسارات، بلا متصفح ولا خادم خلفي ولا شبكة.

- الهوية: رموز Claude Desktop Warm Minimalist في index.html (فاتح افتراضي + داكن) وخلو ملفات الواجهة من الألوان الصريحة.
- الهيكل: الأعمدة الثلاثة ومربّع الإدخال ومنتقي الوضع وبطاقة Progress و «Used in this session».
- العقود: ما ترسله الواجهة إلى ‎/api/agent/*‎ و ‎/api/speckit/*‎، وحارس «لا agent_mode للمحادثات القديمة».
- عدم الكسر: معرّفات لوحة Handoff والأرشيف ومدير الحسابات باقية، وملفات الواجهة تُخدم من تطبيق الخادم.
- اختياري: ‎NAWA_JSDOM=<مجلد node_modules فيه jsdom>‎ يشغّل فحص الدخان ‎tests/ui/smoke.js‎ (خارج البوابة: بلا اعتماديات).

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_ui‎
"""
import json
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
        self.assertIn("&lt;/&gt;", self.html)                                                # زر مساحة الكود (المواصفة 004)
        self.assertIn("&lt;/&gt;", self.chat)

    def test_code_button_opens_the_ide_and_the_way_back_works(self):
        """004 T6 — ‎</>‎ صار زراً فعّالاً يفتح ‎/ide/‎ (بمجلد المحادثة)، والعودة برابط ‎/?compose=‎ تضع النص في مربع الرسالة دون إرساله."""
        for src, bid in ((self.html, "btnIde"), (self.chat, "chNavIde")):
            tag = re.search(r'<button id="%s"[^>]*>&lt;/&gt;</button>' % bid, src)
            self.assertIsNotNone(tag, bid)
            self.assertNotIn("disabled", tag.group(0))
            self.assertIn('class="fit mono"', tag.group(0))
        self.assertIn("$('btnIde').onclick = () => { window.location.assign('/ide/'); };", self.html)
        self.assertIn("window.location.assign('/ide/' + (r ? '?root=' + encodeURIComponent(r) : ''))", self.chat)
        self.assertIn("window.HubChat = { open, close, compose, isOpen: () => C.open };", self.chat)
        compose = self.chat[self.chat.index("function compose(text)"):self.chat.index("window.HubChat = {")]
        self.assertIn(".slice(0, 2000)", compose)                                            # نص محدود الطول
        self.assertIn("input.value =", compose)                                              # قيمة حقل لا HTML
        self.assertNotIn("innerHTML", compose)
        self.assertNotIn("send(", compose)                                                   # يُملأ المربع ولا يُرسَل شيء
        nav = self.html[self.html.index("window.NawaNav = {"):self.html.index("window.NawaNav.start();")]
        self.assertIn("new URLSearchParams(window.location.search).get('compose')", nav)
        self.assertIn("window.history.replaceState(null, '', window.location.pathname)", nav)   # الرابط يُنظَّف فلا يتكرر عند التحديث
        self.assertIn("Promise.resolve(chat.open()).then(() => chat.compose(text))", nav)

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


WEB = Path(HUB, "web")
ARABIC = re.compile(r"[\u0600-\u06FF]")
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(")


def web_sources():
    return sorted(p for p in (WEB / "src").rglob("*") if p.suffix in (".ts", ".tsx", ".css"))


def dict_keys(name: str) -> list:
    return re.findall(r"^\s*'([\w.]+)':", (WEB / "src" / "i18n" / name).read_text(encoding="utf-8"), re.M)


class IdeShell(unittest.TestCase):
    """004 الجولة 2 — عقود مشروع ‎web/‎ الثابتة: الهوية نفسها برموزها، قاموسان متطابقان، لا CDN، ولا نص عربي داخل المكوّنات."""

    def test_project_layout_and_build_setup(self):
        import json
        for rel in ("package.json", "package-lock.json", "tsconfig.json", "vite.config.ts", "index.html", "src/main.tsx", "src/app/App.tsx",
                    "src/api/client.ts", "src/i18n/ar.ts", "src/i18n/en.ts", "src/theme/tokens.css"):
            self.assertTrue((WEB / rel).is_file(), rel)
        pkg = json.loads((WEB / "package.json").read_text(encoding="utf-8"))
        self.assertTrue(pkg["private"])
        self.assertEqual(set(pkg["dependencies"]), {"react", "react-dom", "monaco-editor", "@xterm/xterm", "@xterm/addon-fit"})
        for name, version in pkg["dependencies"].items():
            self.assertRegex(version, r"^\d+\.\d+\.\d+$", name)                             # إصدارات مثبّتة: بناء يتكرر كما هو
        self.assertEqual(pkg["scripts"]["build"], "tsc --noEmit && vite build")
        lock = json.loads((WEB / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["lockfileVersion"], 3)
        for name, entry in lock["packages"].items():
            if name:
                self.assertTrue(entry["resolved"].startswith("https://registry.npmjs.org/"), name)
                self.assertTrue(entry["integrity"].startswith("sha512-"), name)
        for name in pkg["dependencies"]:
            self.assertEqual(lock["packages"]["node_modules/" + name]["version"], pkg["dependencies"][name])
        vite = (WEB / "vite.config.ts").read_text(encoding="utf-8")
        self.assertIn("base: '/ide/'", vite)
        self.assertIn("host: '127.0.0.1'", vite)                                             # خادم التطوير محلي فقط
        script = Path(HUB, "bin", "build_ide.sh").read_text(encoding="utf-8")
        self.assertIn("npm ci --prefer-offline --ignore-scripts", script)
        self.assertIn("--dns-result-order=ipv4first", script)
        self.assertTrue(os.access(Path(HUB, "bin", "build_ide.sh"), os.X_OK))
        ignore = Path(HUB, ".gitignore").read_text(encoding="utf-8").split()
        self.assertIn("node_modules/", ignore)
        self.assertIn("dist/", ignore)
        tracked = subprocess.run(["git", "-C", HUB, "ls-files", "web"], capture_output=True, text=True).stdout.split()
        self.assertFalse([f for f in tracked if "/node_modules/" in f or "/dist/" in f])    # لا بناء ولا حزم في المستودع

    def test_start_script_builds_without_blocking_or_failing(self):
        start = Path(HUB, "start.sh").read_text(encoding="utf-8")
        step = start[start.index("web/dist/index.html"):start.index("unset CLAUDECODE")]
        self.assertIn("command -v npm", step)
        self.assertIn("( bash bin/build_ide.sh > data/ide-build.log 2>&1 || true ) &", step)   # في الخلفية وغير قاتلة
        self.assertLess(start.index("already running"), start.index("web/dist/index.html"))  # لا بناء ثانٍ إن كانت اللوحة تعمل

    def test_tokens_are_the_same_identity_in_both_themes(self):
        """الرموز في ‎tokens.css‎ هي رموز ‎static/index.html‎ نفسها اسماً وقيمة، في السمتين."""
        css = (WEB / "src" / "theme" / "tokens.css").read_text(encoding="utf-8")
        html = read("index.html")

        def tokens(text, selector):
            body = block(text, selector)
            found = re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body)                           # ثلاثيات ‎R G B‎ خرائط Tailwind للواجهة القائمة وحدها
            return {k: re.sub(r"\s+", "", v).lower() for k, v in found if not re.fullmatch(r"\d+\s+\d+\s+\d+", v.strip())}
        for selector in (":root", '[data-theme="dark"]'):
            mine, theirs = tokens(css, selector), tokens(html, selector)
            self.assertGreaterEqual(len(theirs), 25, selector)
            for name, value in theirs.items():
                self.assertEqual(mine.get(name), value, (selector, name))
        self.assertEqual(tokens(css, ":root")["--accent"], "#d97757")
        self.assertEqual(tokens(css, ":root")["--bg"], "#faf9f5")

    def test_no_literal_colours_outside_the_tokens_file(self):
        for f in web_sources():
            if f.name == "tokens.css":
                continue
            src = f.read_text(encoding="utf-8")
            self.assertIsNone(COLOR.search(src), f"{f.relative_to(WEB)}: {COLOR.search(src) and COLOR.search(src).group(0)}")
        self.assertIsNone(COLOR.search((WEB / "index.html").read_text(encoding="utf-8")))

    def test_dictionaries_match_and_cover_every_key_in_use(self):
        ar, en = dict_keys("ar.ts"), dict_keys("en.ts")
        self.assertGreaterEqual(len(ar), 60)
        self.assertEqual(len(ar), len(set(ar)))                                              # لا مفتاح مكرر
        self.assertEqual(len(en), len(set(en)))
        self.assertEqual(set(ar), set(en))
        self.assertIn("export const en: Record<Key, string> = {", (WEB / "src" / "i18n" / "en.ts").read_text(encoding="utf-8"))   # والمترجم يفرضه أيضاً
        used = set()
        for f in web_sources():
            if f.suffix != ".css":
                used.update(re.findall(r"\bt\(\s*'([\w.]+)'", f.read_text(encoding="utf-8")))
        self.assertGreaterEqual(len(used), 15)
        self.assertEqual(used - set(ar), set())
        self.assertTrue(ARABIC.search((WEB / "src" / "i18n" / "ar.ts").read_text(encoding="utf-8")))

    def test_every_message_is_used_translated_and_keeps_its_placeholders(self):
        """004 T094 — مراجعة الرسائل باللغتين: لا مفتاح بلا استعمال، لا قيمة فارغة، المتغيرات نفسها في اللغتين، ولا لغة في غير قاموسها."""
        def entries(name):
            src = (WEB / "src" / "i18n" / name).read_text(encoding="utf-8")
            return dict(re.findall(r"^\s*'([\w.]+)':\s*'((?:[^'\\]|\\.)*)',?\s*$", src, flags=re.M))
        ar, en = entries("ar.ts"), entries("en.ts")
        self.assertEqual((set(ar), len(ar)), (set(en), len(dict_keys("ar.ts"))))
        code = "\n".join(f.read_text(encoding="utf-8") for f in web_sources() if f.parent.name != "i18n" and f.suffix != ".css")
        used = set(re.findall(r"'([a-z]\w*(?:\.\w+)+)'", code))
        prefixes = set(re.findall(r"`([a-z][\w.]*\.)\$\{", code))                              # مفاتيح تُركَّب: ‎t(`editor.${reason}`)‎
        self.assertEqual([k for k in ar if k not in used and not any(k.startswith(p) for p in prefixes)], [])
        names = lambda v: sorted(re.findall(r"\{(\w+)\}", v))  # noqa: E731
        for k in ar:
            self.assertTrue(ar[k].strip() and en[k].strip(), k)
            self.assertEqual(names(ar[k]), names(en[k]), k)
            self.assertEqual(ar[k].rstrip().endswith("."), en[k].rstrip().endswith("."), k)
        self.assertEqual(sorted(k for k in ar if not ARABIC.search(ar[k])), ["app.lang", "app.title", "panel.git"])     # أسماء علم فقط
        self.assertEqual([k for k in en if ARABIC.search(en[k])], ["app.lang"])                     # زر اللغة يعرض اسم اللغة الأخرى
        # الحالات الفارغة والأخطاء: كل لوحة تقول ما حدث بلغة المالك، وتعذّر الوصول إلى الخادم له رسالته
        for rel in ("panels/Tree.tsx", "panels/Search.tsx", "panels/Git.tsx", "panels/Terminal.tsx", "panels/Verify.tsx", "editor/Diff.tsx", "editor/buffers.ts", "editor/InlineEdit.tsx"):
            self.assertIn("t('app.offline')", web(rel), rel)
        for rel, key in (("panels/Tree.tsx", "tree.empty"), ("panels/Search.tsx", "search.none"), ("panels/Git.tsx", "git.notRepo"), ("panels/Git.tsx", "git.clean"),
                         ("panels/Git.tsx", "git.checkpoints.none"), ("panels/Terminal.tsx", "term.empty"), ("panels/Terminal.tsx", "term.limit"),
                         ("panels/Verify.tsx", "verify.none"), ("panels/Verify.tsx", "verify.noCommands"), ("app/App.tsx", "roots.none"), ("app/App.tsx", "status.noRepo")):
            self.assertIn("'%s'" % key, web(rel), (rel, key))

    def test_no_arabic_text_inside_components(self):
        """AC-2.4 — النص في القاموسين وحدهما: لا حرف عربي في مكوّن أو نمط أو في صفحة الدخول."""
        for f in web_sources() + [WEB / "index.html", WEB / "vite.config.ts"]:
            if f.parent.name == "i18n" and f.name in ("ar.ts", "en.ts"):
                continue
            hit = ARABIC.search(f.read_text(encoding="utf-8"))
            self.assertIsNone(hit, f"{f.relative_to(WEB)}: {hit and hit.group(0)}")

    def test_no_cdn_and_no_external_resource(self):
        for f in web_sources() + [WEB / "index.html"]:
            src = f.read_text(encoding="utf-8")
            self.assertNotRegex(src, r"https?://", str(f.relative_to(WEB)))
            self.assertNotRegex(src, r"""(?:src|href)=["']//""", str(f.relative_to(WEB)))
        client = (WEB / "src" / "api" / "client.ts").read_text(encoding="utf-8")
        self.assertIn("'X-Claude-Hub': '1'", client)                                         # ترويسة اللوحة على كل طلب
        self.assertIn("credentials: 'same-origin'", client)

    def test_theme_direction_and_language_keys_are_shared_with_the_chat_shell(self):
        prefs = (WEB / "src" / "app" / "prefs.ts").read_text(encoding="utf-8")
        page = (WEB / "index.html").read_text(encoding="utf-8")
        for key in ("nawa.theme", "nawa.dir", "nawa.lang"):
            self.assertIn("'" + key + "'", prefs)
            self.assertIn("'" + key + "'", page)                                             # قبل أول رسم: لا وميض
        self.assertIn("nawa.theme", read("index.html"))
        self.assertIn("LS.get('nawa.dir', 'rtl')", read("chat.js"))
        self.assertIn("lang === 'en' ? 'ltr' : 'rtl'", prefs)                                # تبديل اللغة يقلب الاتجاه
        self.assertIn('<html lang="ar" dir="rtl" data-theme="light">', page)                 # الافتراضي: عربي فاتح
        app = (WEB / "src" / "app" / "App.tsx").read_text(encoding="utf-8")
        self.assertIn("remember('nawa.view', view);", app)                                   # العودة إلى اللوحة المطلوبة في الواجهة القائمة
        css = (WEB / "src" / "app" / "app.css").read_text(encoding="utf-8")
        for physical in ("margin-left", "margin-right", "padding-left", "padding-right", "border-left", "border-right", "text-align: right"):
            self.assertNotIn(physical, css.replace(".hit .ln { color: var(--text-3); margin-right: 8px; }", ""), physical)   # خصائص منطقية


def web(rel: str) -> str:
    return (WEB / "src" / rel).read_text(encoding="utf-8")


class IdeEditor(unittest.TestCase):
    """004 المهمة 7 — عقود الشجرة والمحرر والبحث: Monaco محلي بعمّاله، الحفظ ببصمة، التعارض بخياراته الثلاثة، والحذف بتأكيد."""

    def test_monaco_is_bundled_locally_with_its_workers(self):
        src = web("editor/monaco.ts")
        for needle in ("from 'monaco-editor/esm/vs/editor/editor.api'", "'monaco-editor/esm/vs/editor/edcore.main'",
                       "'monaco-editor/esm/vs/basic-languages/monaco.contribution'", "'monaco-editor/esm/vs/editor/editor.worker?worker'",
                       "'monaco-editor/esm/vs/language/json/json.worker?worker'", "MonacoEnvironment"):
            self.assertIn(needle, src, needle)
        for f in web_sources():
            text = f.read_text(encoding="utf-8")
            for bad in ("vs/loader", "require.config", "monaco-editor/min", "@monaco-editor/loader", "cdn.jsdelivr", "unpkg.com"):
                self.assertNotIn(bad, text, f"{f.name}: {bad}")
        self.assertIn("monaco.editor.defineTheme(", src)                                     # سمتان من رموز الهوية لا ألوان حرفية
        self.assertIn("token(name)", src)
        self.assertIn("automaticLayout: true", src)

    def test_heavy_parts_are_lazy_chunks(self):
        reg = web("app/registry.tsx")
        for mod in ("../panels/Tree", "../panels/Search", "../editor/EditorArea"):
            self.assertIn("lazy(() => import('%s'))" % mod, reg, mod)
        self.assertIn("return hasTabs ? <Editor /> : <Welcome />;", reg)                     # Monaco يُجلب عند أول تبويب لا مع الصفحة
        for light in ("app/App.tsx", "app/store.ts", "app/ui.tsx", "panels/Tree.tsx", "panels/Search.tsx", "main.tsx"):
            self.assertNotRegex(web(light), r"from '\.\./editor/|monaco-editor|@xterm/", light)  # لا يسحب المحرر إلى الحزمة الأولى

    def test_save_sends_the_sha_and_conflicts_offer_three_choices(self):
        buf = web("editor/buffers.ts")
        self.assertIn("mode === 'force' ? { force: true } : { expect_sha: b.sha }", buf)     # الحفظ العادي ببصمة ما قُرئ
        self.assertIn("if (e.status === 409 && e.info.conflict) return resolveConflict(b);", buf)
        conflict = buf[buf.index("async function resolveConflict"):buf.index("/** Close a tab")]
        for cid in ("compare", "reload", "overwrite"):
            self.assertIn("{ id: '%s'," % cid, conflict)
        self.assertEqual(buf.count("save(b.tab, 'force')"), 1)                               # الكتابة فوقه من خيار المالك وحده
        self.assertIn("if (answer === 'overwrite') return await save(b.tab, 'force');", conflict)
        self.assertEqual(buf.count("force: true"), 1)
        self.assertIn("{ create: true }", buf)                                               # ملف حُذف من القرص: يُنشأ بعد موافقة
        self.assertIn("getAlternativeVersionId() !== buffer.savedVersion", buf)              # مؤشر التعديل يعود نظيفاً بعد التراجع
        area = web("editor/EditorArea.tsx")
        self.assertIn("monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS", area)
        self.assertIn("e.key.toLowerCase() !== 's'", area)                                   # Ctrl+S حتى والتركيز خارج المحرر
        self.assertIn("saveViewState()", area)
        self.assertIn("requestClose(tab)", area)
        self.assertIn("if (tab.dirty) {", buf)                                               # إغلاق تبويب معدَّل يسأل أولاً

    def test_tree_is_lazy_and_destructive_actions_ask_first(self):
        tree = web("panels/Tree.tsx")
        self.assertIn("ws.tree(root, dir || '.')", tree)                                     # مستوى واحد لكل طلب
        self.assertIn("if (!levels[dir]) void loadDir(dir);", tree)
        for flag in ("entry.locked", "entry.ignored", "entry.noisy"):
            self.assertIn(flag, tree)
        self.assertIn("entry.locked ? toast('info', t('tree.locked'))", tree)                # المحجوب يظهر ولا يُفتح
        remove = tree[tree.index("const remove = async"):tree.index("const rows = ")]
        self.assertLess(remove.index("await ask("), remove.index("ws.fsDelete("))            # التأكيد قبل أي حذف
        self.assertEqual(remove.count("await ask("), 2)                                      # ومجلد غير فارغ يسأل مرة ثانية
        self.assertLess(remove.rindex("await ask("), remove.index("recursive: true"))
        self.assertIn("if (sure === null) return;", remove)
        self.assertIn("if (all === null) return;", remove)
        self.assertIn("if (isDirty(root, entry.path)) return toast('err', t('tree.dirtyFirst'));", remove)
        self.assertEqual(tree.count("confirm: true"), 2)
        self.assertEqual(tree.count("recursive: true"), 1)
        self.assertIn("pathChanged(root, entry.path, done.path);", tree)                     # التبويبات تتبع إعادة التسمية

    def test_search_options_and_open_at_line(self):
        search = web("panels/Search.tsx")
        for opt in ("flip('case')", "flip('word')", "flip('regex')", "include.trim()", "exclude.trim()"):
            self.assertIn(opt, search)
        self.assertIn("openFile(root, file.path, m.line, m.clipped ? 1 : m.col);", search)
        self.assertIn("<mark key={a}>", search)
        self.assertIn("if (mine !== run.current) return;", search)                           # نتيجة بحث قديم لا تطغى على الأحدث
        self.assertNotIn("dangerouslySetInnerHTML", "".join(f.read_text(encoding="utf-8") for f in web_sources()))   # نص الملفات لا يُحقن HTML

    def test_deep_links(self):
        links = web("app/links.ts")
        for key in ("root", "file", "checkpoint"):
            self.assertIn("q.get('%s')" % key, links)
        self.assertIn("line: num('line'),", links)
        self.assertIn("Number.isFinite(n) && n > 0 ? n : undefined", links)                  # رقم سطر صالح أو لا شيء
        app = web("app/App.tsx")
        self.assertIn("openFile(root, link.file, link.line, link.col);", app)
        self.assertIn("usable.some((r) => r.root === x)", app)                               # جذر من الرابط يُقبل إن كان من الجذور المسموحة فقط
        self.assertIn("syncAddress({ root: active.root, file: active.path });", app)

    @unittest.skipUnless((WEB / "dist" / "index.html").is_file(), "لا بناء في web/dist (شغّل bash bin/build_ide.sh)")
    def test_build_output_is_local_and_split(self):
        dist = WEB / "dist"
        page = (dist / "index.html").read_text(encoding="utf-8")
        refs = re.findall(r'(?:src|href)="([^"]+)"', page)
        self.assertTrue(refs)
        for ref in refs:
            self.assertTrue(ref.startswith("/ide/"), ref)                                    # كل الأصول من المسار نفسه
        names = [p.name for p in (dist / "assets").iterdir()]
        for prefix in ("editor.worker-", "json.worker-", "EditorArea-", "codicon-"):
            self.assertTrue([n for n in names if n.startswith(prefix)], prefix)
        entry = [dist / ref[len("/ide/"):] for ref in refs if ref.endswith(".js")]
        self.assertEqual(len(entry), 1)
        self.assertLess(entry[0].stat().st_size, 400_000)                                    # الحزمة الأولى خفيفة: Monaco ليس فيها
        self.assertNotIn("monaco", entry[0].read_text(encoding="utf-8").lower().replace("monacoenvironment", ""))
        for f in (dist / "assets").iterdir():
            if f.suffix in (".js", ".css") and f.stat().st_size < 600_000:
                self.assertNotRegex(f.read_text(encoding="utf-8", errors="replace"), r"https?://(?:cdn|unpkg|fonts\.googleapis)", f.name)


class IdeBuildCheck(unittest.TestCase):
    """004 T092 — فحص البناء الإنتاجي حين تتوفر الحزم محلياً: فحص الأنواع بلا شبكة، وبناء يطابق المصدر الحالي. لا يكتب في ‎web/dist‎."""

    @unittest.skipUnless(shutil.which("node") and (WEB / "node_modules" / "typescript" / "bin" / "tsc").is_file(), "لا حزم في web/node_modules (شغّل bash bin/build_ide.sh)")
    def test_sources_type_check_offline(self):
        before = sorted((str(f), f.stat().st_mtime_ns) for f in (WEB / "dist").rglob("*")) if (WEB / "dist").is_dir() else []
        res = subprocess.run(["node", str(WEB / "node_modules" / "typescript" / "bin" / "tsc"), "--noEmit", "-p", str(WEB)],
                             capture_output=True, text=True, timeout=300, cwd=str(WEB))
        self.assertEqual((res.returncode, res.stdout.strip()[-1500:]), (0, ""), res.stderr[-500:])
        after = sorted((str(f), f.stat().st_mtime_ns) for f in (WEB / "dist").rglob("*")) if (WEB / "dist").is_dir() else []
        self.assertEqual(after, before)

    @unittest.skipUnless((WEB / "dist" / "index.html").is_file(), "لا بناء في web/dist (شغّل bash bin/build_ide.sh)")
    def test_the_build_matches_the_current_sources(self):
        """بناء قديم يُكشف هنا: كل مفتاح في القاموسين الحاليين موجود في الحزمة المبنية."""
        built = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in (WEB / "dist" / "assets").glob("*.js") if f.stat().st_size < 600_000)
        for name in ("ar.ts", "en.ts"):
            keys = dict_keys(name)
            self.assertGreater(len(keys), 150)
            self.assertEqual([k for k in keys if k not in built], [], name)
        script = Path(HUB, "bin", "build_ide.sh").read_text(encoding="utf-8")
        self.assertIn("npm ci --prefer-offline --ignore-scripts", script)                    # تثبيت من ملف القفل، بلا سكربتات حزم
        self.assertIn('if [ "${1:-}" = "--check" ]; then', script)
        pkg = json.loads((WEB / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((WEB / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        for group in ("dependencies", "devDependencies"):
            for dep in pkg[group]:
                got = lock["node_modules/" + dep]                                            # ملف القفل يثبّت كل حزمة بإصدارها وبصمتها
                self.assertRegex(got["version"], r"^\d+\.\d+\.\d+$", dep)
                self.assertTrue(got["integrity"].startswith("sha512-"), dep)
        for name, got in lock.items():
            if name and "resolved" in got:
                self.assertTrue(got["resolved"].startswith("https://registry.npmjs.org/"), name)   # مصدر واحد معروف للحزم


class IdeGitTerminal(unittest.TestCase):
    """004 المهمة 8 — عقود لوحة Git ومحرر الفروق والطرفية ولوحة التحقق."""

    def test_git_panel_actions_are_owner_clicks_and_discard_asks_first(self):
        git = web("panels/Git.tsx")
        for group in ("'conflicted'", "'staged'", "'unstaged'", "'untracked'"):
            self.assertIn(group, git)
        discard = git[git.index("const discard = async"):git.index("const commit = async")]
        self.assertLess(discard.index("await ask("), discard.index("ws.gitDiscard("))          # التأكيد قبل أي تراجع
        self.assertIn("if (sure !== null) await act(() => ws.gitDiscard(root, [change.path], { confirm: true, untracked }), true);", discard)
        self.assertEqual(git.count("ws.gitDiscard("), 1)
        self.assertIn("danger: true", discard)
        self.assertIn("disabled={busy || !text.trim() || !status.staged?.length}", git)       # لا التزام بلا رسالة أو بلا مرحلي
        self.assertIn("if (change.locked) return toast('info', t('git.locked'));", git)       # فرق الملف المحجوب لا يُطلب
        self.assertIn("setState({ branch:", git)
        api = web("api/workspace.ts")
        verbs = set(re.findall(r"'/api/workspace/git/([a-z]+)'", api))
        self.assertEqual(verbs, {"status", "diff", "log", "stage", "unstage", "discard", "commit"})   # لا push ولا pull ولا أي فعل شبكي
        for f in web_sources():
            self.assertNotRegex(f.read_text(encoding="utf-8"), r"git/(push|pull|fetch|reset|rebase|checkout)", f.name)

    def test_diff_editor_sources(self):
        diff = web("editor/Diff.tsx")
        self.assertIn("ws.gitDiff(tab.root, tab.path, !!tab.staged)", diff)
        self.assertIn("ws.checkpointDiff(tab.checkpoint, tab.path, true)", diff)              # الطرفان نصاً من نقاط 002
        self.assertIn("tab.staged ? ['diff.side.head', 'diff.side.index'] : ['diff.side.index', 'diff.side.worktree']", diff)
        self.assertIn("readOnly: !sides.editable,", diff)                                     # فروق Git والنقاط للقراءة؛ التعارض وحده يُحرَّر
        self.assertEqual(diff.count("editable: true"), 1)
        self.assertIn("originalEditable: false", diff)
        for note in ("'diff.binary'", "'diff.large'", "`diff.${skipped}`"):
            self.assertIn(note, diff)
        self.assertIn("owned.forEach((m) => m.dispose());", diff)                             # لا نماذج تتراكم بعد إغلاق الفرق
        git = web("panels/Git.tsx")
        self.assertIn("openDiff({ root, path: change.path, source: 'git', staged,", git)
        self.assertIn("source: 'checkpoint', checkpoint: cp.id", git)
        self.assertIn("contents in (\"1\", \"true\")", Path(HUB, "agent", "routes.py").read_text(encoding="utf-8"))

    def test_terminal_transports_tickets_and_reconnect(self):
        term = web("panels/Terminal.tsx")
        connect = term[term.index("const connect = async"):term.index("const onData = ")]
        self.assertIn("ticket = await ws.termTicket(id);", connect)                           # تذكرة جديدة لكل اتصال (مرة واحدة)
        self.assertIn("${ticket.ws}?ticket=${encodeURIComponent(ticket.ticket)}", connect)
        self.assertIn("ticket.stream,", connect)
        self.assertIn("if (!ticket.transports.websocket) useSse = true;", connect)
        self.assertIn("if (!opened) useSse = true;", connect)                                 # فشل الترقية ⇒ بديل SSE لهذا التبويب
        self.assertEqual(connect.count("x.reset();"), 2)                                      # إعادة الاتصال تعيد الرسم من مخزن الجلسة
        self.assertIn("sock.binaryType = 'arraybuffer';", connect)
        self.assertIn("socket.send(encoder.encode(data));", term)                             # الإدخال ثنائي على WebSocket
        self.assertIn("posting = posting.then(() => ws.termInput(id, data))", term)           # وعلى SSE: POST بالترتيب
        self.assertIn("JSON.stringify({ type: 'resize', cols, rows })", term)
        self.assertIn("new ResizeObserver(() => refit())", term)
        self.assertIn("RETRY_MS", term)
        self.assertEqual(term.count("ws.termClose("), 1)                                      # الإغلاق من زر المالك وحده؛ إخفاء الدرج لا يقتل الجلسة
        close = term[term.index("const close = async"):term.index("const sendToChat")]
        self.assertIn("ws.termClose(id)", close)
        self.assertNotIn("localStorage", term)                                                # لا تذاكر ولا مخرج طرفية في التخزين
        self.assertNotIn("ticket", web("app/store.ts"))
        app = web("app/App.tsx")
        self.assertIn("hidden={drawer !== id}", app)                                          # الدرج يبقى مركَّباً بعد فتحه

    def test_send_to_chat_deposits_the_selection_and_composes_a_mention(self):
        term = web("panels/Terminal.tsx")
        send = term[term.index("const sendToChat = async"):term.index("if (error) return")]
        self.assertLess(send.index("ws.termSelection(current, picked)"), send.index("window.location.assign("))
        self.assertIn("chatLink(`@terminal:${current}${picked.trim() ? ':sel' : ''} `)", send)
        self.assertIn("'?' + new URLSearchParams({ compose }).toString()", web("app/links.ts"))
        self.assertNotIn("${picked}", send)                                                   # النص نفسه لا يدخل الرابط: المعرّف فقط
        import agent.mentions as mentions
        self.assertIsNotNone(mentions.MENTION_RE.fullmatch("@terminal:abc123:sel"))           # الصيغة التي تفهمها المحادثة

    def test_verify_streams_and_stops(self):
        verify = web("panels/Verify.tsx")
        self.assertIn("ws.verifyStart({ root, spec, task, index, command, confirm: confirm || undefined })", verify)
        self.assertIn("`/api/speckit/verify/${started.job}/stream`", verify)
        self.assertIn("output: (d: { text: string }) => setOutput((o) => o + d.text),", verify)
        self.assertIn("ws.verifyStop(job)", verify)
        confirm = verify[verify.index("e.info.needs_confirm"):verify.index("const stop = ")]
        self.assertLess(confirm.index("await ask("), confirm.index("return start(true);"))    # الأمر الحساس يُشغَّل بعد موافقة صريحة
        self.assertIn("r.tasks.filter((x) => x.verify.length)", verify)                       # الأمر من tasks.md في الخادم، لا حقل حر
        self.assertNotIn("<input", verify)
        self.assertNotIn("<textarea", verify)

    def test_panels_are_lazy_and_xterm_stays_in_its_chunk(self):
        reg = web("app/registry.tsx")
        for mod in ("../panels/Git", "../panels/Terminal", "../panels/Verify"):
            self.assertIn("lazy(() => import('%s'))" % mod, reg, mod)
        users = [f.name for f in web_sources() if "@xterm/" in f.read_text(encoding="utf-8")]
        self.assertEqual(users, ["Terminal.tsx"])
        term = web("panels/Terminal.tsx")
        self.assertIn("import '@xterm/xterm/css/xterm.css';", term)
        self.assertIn("token(`--ansi-${n}`)", term)                                           # ألوان الطرفية من رموز الهوية
        dist = WEB / "dist" / "assets"
        if dist.is_dir():
            names = [p.name for p in dist.iterdir()]
            for prefix in ("Terminal-", "Git-", "Verify-", "Tree-", "Search-"):
                self.assertTrue([n for n in names if n.startswith(prefix) and n.endswith(".js")], prefix)


class IdeInlineEdit(unittest.TestCase):
    """004 المهمة 9 — عقود ‎Ctrl+K‎ في الواجهة: الاقتراح معاينة فقط، والكتابة للخادم وحده بعد «قبول»."""

    def test_shortcut_opens_the_box_on_whole_lines(self):
        area = web("editor/EditorArea.tsx")
        self.assertIn("ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyK, () => {", area)
        self.assertIn("setInline((now) => now ?? { tab: open, ...lines, nonce: Date.now() });", area)     # مربّع واحد في المرة
        self.assertIn("setInline(null); // a proposal belongs to the tab it was asked in", area)
        ik = web("editor/InlineEdit.tsx")
        self.assertIn("sel.endLineNumber > sel.startLineNumber && sel.endColumn === 1 ? sel.endLineNumber - 1 : sel.endLineNumber", ik)
        self.assertIn("editor.updateOptions({ readOnly: true });", ik)                           # الأسطر لا تتحرك تحت المعاينة
        self.assertGreaterEqual(ik.count("editor.updateOptions({ readOnly: false });"), 1)

    def test_proposal_is_a_preview_and_only_accept_writes(self):
        ik = web("editor/InlineEdit.tsx")
        propose = ik[ik.index("const propose = async"):ik.index("const apply = async")]
        apply = ik[ik.index("const apply = async"):ik.index("const busy = ")]
        self.assertIn("if (tab.dirty && !(await save(tab.id))) return setError(t('inline.saveFirst'));", propose)   # الاقتراح على النسخة المحفوظة
        self.assertIn("expect_sha: b.sha, start_line: start, end_line: end, instruction: text", propose)
        self.assertNotIn("inlineApply", propose)
        self.assertEqual(ik.count("ws.inlineApply("), 1)
        self.assertIn("expect_sha: p.sha, start_line: p.start_line, end_line: p.end_line, replacement: p.replacement", apply)
        self.assertLess(apply.index("ws.inlineApply("), apply.index("adopt(tab.id, done.content, done.sha"))        # المحرر يأخذ ما كتبه الخادم
        for banned in ("ws.writeFile", "pushEditOperations", "executeEdits", "setValue("):
            self.assertNotIn(banned, ik, banned)                                                  # المكوّن لا يكتب ملفاً ولا يعدّل المخزن بنفسه
        close = ik[ik.index("const close = "):ik.index("const propose = async")]
        self.assertNotIn("inlineApply", close)                                                    # الرفض لا يطلب شيئاً من الخادم
        self.assertIn("abort.current?.abort();", ik)                                              # الإغلاق يلغي البث الجاري
        self.assertIn("p.clear();", ik)
        self.assertIn("toast('ok', t('inline.applied', { id: done.checkpoint_id }));", apply)      # نقطة الاسترجاع تُسمّى للمالك
        buffers = web("editor/buffers.ts")
        adopt = buffers[buffers.index("export function adopt("):buffers.index("function accepted(")]
        self.assertIn("b.sha = sha;", adopt)
        self.assertIn("markDirty(tab, false);", adopt)

    def test_inline_diff_is_drawn_inside_the_editor(self):
        ik = web("editor/InlineEdit.tsx")
        self.assertIn("export function lineDiff(old: string[], next: string[]): Hunks", ik)
        self.assertIn("className: 'ik-del'", ik)
        self.assertIn("dom.className = 'ik-add';", ik)
        self.assertIn("acc.addZone({ afterLineNumber: this.start - 1 + run.after, heightInLines: run.lines.length, domNode: dom })", ik)
        self.assertIn("row.textContent = line", ik)                                               # نص النموذج لا يُحقن HTML
        self.assertNotIn("innerHTML", ik)
        self.assertIn("preview.current?.stream(got);", ik)                                        # حيّ أثناء البث
        self.assertIn("preview.current?.settle(d.replacement);", ik)
        css = web("app/app.css")
        for rule in (".ik-del { background: var(--err-bg); }", ".ik-add { background: var(--ok-bg);"):
            self.assertIn(rule, css)

    def test_api_wrappers_and_stream_helper(self):
        api = web("api/workspace.ts")
        self.assertIn("postStream('/api/agent/inline-edit', body, on, signal)", api)
        self.assertIn("post<InlineApplied>('/api/agent/inline-edit/apply', body)", api)
        client = web("api/client.ts")
        helper = client[client.index("export async function postStream("):client.index("export function b64ToBytes(")]
        self.assertIn("'X-Claude-Hub': '1'", helper)                                              # حارس اللوحة على طلب البث أيضاً
        self.assertIn("if (!res.ok || !res.body) {", helper)                                      # رفض الحراس خطأ HTTP عادي قبل البث
        self.assertIn("throw new ApiError(res.status,", helper)
        self.assertIn("signal,", helper)
        ik = web("editor/InlineEdit.tsx")
        self.assertIn("localStorage.getItem(ACCOUNT_KEY)", ik)
        self.assertIn("const ACCOUNT_KEY = 'nawa.ide.inlineAccount';", ik)
        self.assertNotIn("api_key", ik)
        self.assertNotIn("key_hint", api)                                                         # لا شيء عن المفاتيح في واجهة IDE

    def test_built_chunk_carries_the_feature(self):
        dist = WEB / "dist" / "assets"
        if not dist.is_dir():
            self.skipTest("لا بناء بعد (bash bin/build_ide.sh)")
        editor = [p for p in dist.iterdir() if p.name.startswith("EditorArea-") and p.name.endswith(".js")]
        self.assertEqual(len(editor), 1)
        text = editor[0].read_text(encoding="utf-8", errors="replace")
        self.assertIn("ik-add", text)
        self.assertIn("ik-del", text)
        index = max((p for p in dist.iterdir() if p.name.startswith("index-") and p.name.endswith(".js")), key=lambda p: p.stat().st_size)
        index = index.read_text(encoding="utf-8", errors="replace")
        self.assertNotIn("ik-add", index)                                                         # مع المحرر الكسول، لا في الحزمة الأولى
        self.assertIn("/api/agent/inline-edit/apply", text + index)                               # أغلفة الطلبات في الحزمة المشتركة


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
