"""عميل MCP وجسره إلى محرك الوكيل (003 T7) — كله offline: خادم stdio وهمي (سكربت بايثون محلي) وخادم HTTP وهمي على 127.0.0.1.

- AC-3.1: الاكتشاف والنداء على النقلين (stdio و Streamable HTTP برد JSON أو SSE، والنقل القديم HTTP+SSE).
- AC-3.2: أداة مغيِّرة ⇒ بطاقة في ‎ask‎، والرفض لا ينفّذ، ولا تُعرَّف في وضعي Ask و Plan وتُرفض إن طُلبت.
- AC-3.3: الأسماء نفسها في طلبات المزوّدين الأربعة.   AC-3.4: لا قيمة سر في إعداد ولا رد ولا حدث.
- AC-3.6: خادم معلّق أو ميت ⇒ مهلة ثم خطأ أداة، والدور يكمل.
- AC-3.5 (T8): استيراد Claude Desktop لا يغيّر بايتاً في ملفه، والمستورد معطّل، ولا قيمة سر في المعاينة ولا في ‎/api/mcp/*‎.

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_mcp‎
"""
import ast
import hashlib
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HUB, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_agent as ta  # noqa: E402 — مساعدات Chat (بيئتها المؤقتة تُضبط عند أول استعمال)
import fake_mcp_server as fms  # noqa: E402
import mcp_client  # noqa: E402
from agent import mcp_tools, modes  # noqa: E402
from mcp_client import desktop, protocol  # noqa: E402
from mcp_client import routes as mcp_routes  # noqa: E402
from mcp_client.http import HttpTransport, check_url  # noqa: E402
from mcp_client.protocol import McpError, Session  # noqa: E402
from mcp_client.stdio import StdioTransport  # noqa: E402

FAKE = os.path.join(HERE, "fake_mcp_server.py")
SECRET = "mcp-SECRET-VALUE-7788"
TOKEN = "tok-SECRET-HEADER-5566"
NAMES = ["echo", "write_note", "slow", "boom", "env", "crash", "big", "weird name!/x"]
FULL = ["mcp__fake__echo", "mcp__fake__write_note", "mcp__fake__slow", "mcp__fake__boom", "mcp__fake__env", "mcp__fake__crash",
        "mcp__fake__big", "mcp__fake__weird_name__x"]
READ_FULL = ["mcp__fake__echo", "mcp__fake__slow", "mcp__fake__boom", "mcp__fake__env", "mcp__fake__big"]      # ‎readOnlyHint‎ من الخادم


def imports_of(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.add(n.module.split(".")[0])
    return out


# ── النقلان والبروتوكول (AC-3.1) ────────────────────────────────────────────────────────────────────────────
class Transports(unittest.TestCase):
    def setUp(self):
        self.open: list = []
        self.addCleanup(lambda: [s.close() for s in self.open])

    def stdio(self, env=None, timeout=10):
        s = Session(StdioTransport(sys.executable, [FAKE], env), timeout).open()
        self.open.append(s)
        return s

    def test_stdio_discovery_calls_and_environment(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-PARENT-ONLY", "NAWA_LEAK": "1"}):
            s = self.stdio({"FAKE_MCP_SECRET": SECRET})
        self.assertEqual((s.version, s.server["name"]), (protocol.PROTOCOL_VERSION, "fake-mcp"))
        tools = s.list_tools()
        self.assertEqual([t["name"] for t in tools], NAMES)                             # صفحتان
        self.assertEqual((tools[0]["read_only_hint"], tools[0]["title"], tools[1]["read_only_hint"]), (True, "Echo", False))
        self.assertEqual(tools[-1]["input_schema"], {"type": "object", "properties": {}})        # مخطط غير صالح ⇒ كائن فارغ
        self.assertEqual(s.call_tool("echo", {"text": "مرحباً"}), {"text": "مرحباً", "is_error": False})
        self.assertEqual(s.call_tool("boom"), {"text": "فشلت الأداة عمداً", "is_error": True})
        env = s.call_tool("env")["text"]
        seen = json.loads(env.splitlines()[0])
        self.assertEqual((seen["FAKE_MCP_SECRET"], seen["ANTHROPIC_API_KEY"], seen["NAWA_LEAK"]), ("set", "unset", "unset"))     # بيئة دنيا
        self.assertIn("[image image/png", env)
        self.assertNotIn("AAAA", env)                                                   # بيانات الصورة لا تُدرج
        big = s.call_tool("big")["text"]
        self.assertLess(len(big), protocol.RESULT_LIMIT + 200)
        self.assertIn("اقتُطعت نتيجة الأداة", big)
        with self.assertRaises(McpError) as cm:
            s.call_tool("no_such_tool")
        self.assertEqual((cm.exception.kind, cm.exception.code), ("rpc", -32602))
        proc = s.transport.proc
        s.close()
        self.assertIsNotNone(proc.poll())                                               # العملية انتهت مع الجلسة

    def test_stdio_timeout_crash_and_missing_command(self):
        s = self.stdio()
        t0 = time.monotonic()
        with self.assertRaises(McpError) as cm:
            s.call_tool("slow", {"seconds": 30}, timeout=0.5)
        self.assertEqual(cm.exception.kind, "timeout")
        self.assertLess(time.monotonic() - t0, 5)
        s2 = self.stdio()
        with self.assertRaises(McpError) as cm:
            s2.call_tool("crash")
        self.assertEqual(cm.exception.kind, "closed")
        self.assertFalse(s2.transport.alive())
        with self.assertRaises(McpError) as cm:
            Session(StdioTransport("no-such-mcp-binary-xyz", [])).open()
        self.assertEqual(cm.exception.kind, "config")
        cancelled = self.stdio()
        with self.assertRaises(McpError) as cm:
            cancelled.call_tool("slow", {"seconds": 30}, timeout=20, cancel=lambda: True)
        self.assertEqual(cm.exception.kind, "cancelled")

    def test_http_json_sse_and_legacy(self):
        for mode in ("json", "sse", "legacy"):
            with self.subTest(mode):
                srv = fms.FakeMcpHttp(mode, token=TOKEN)
                self.addCleanup(srv.close)
                s = Session(HttpTransport(srv.url, {"Authorization": f"Bearer {TOKEN}"}), 10).open()
                self.open.append(s)
                self.assertEqual([t["name"] for t in s.list_tools()], NAMES)
                self.assertEqual(s.call_tool("echo", {"text": mode}), {"text": mode, "is_error": False})
                first, later = srv.posts()[0]["headers"], srv.posts()[-1]["headers"]
                self.assertIn("application/json", first["accept"])
                self.assertIn("text/event-stream", first["accept"])
                if mode != "legacy":
                    self.assertEqual((later["mcp-session-id"], later["mcp-protocol-version"]), ("sess-1", protocol.PROTOCOL_VERSION))
                    self.assertNotIn("mcp-session-id", first)
                if mode != "json":
                    self.assertTrue(srv.state.get("pong"))                              # طلب ‎ping‎ من الخادم داخل البث أُجيب
                s.close()
                if mode != "legacy":
                    self.assertEqual(srv.deleted, ["sess-1"])

    def test_http_errors_are_redacted_and_urls_are_checked(self):
        srv = fms.FakeMcpHttp("json", token=TOKEN)
        self.addCleanup(srv.close)
        with self.assertRaises(McpError) as cm:
            Session(HttpTransport(srv.url, {"Authorization": "Bearer wrong-TOKEN-value-123"}), 5).open()
        self.assertEqual(cm.exception.kind, "http")
        self.assertNotIn("wrong-TOKEN-value-123", str(cm.exception))                    # الخادم أعاد الترويسة في رسالته
        for bad in ("http://example.com/mcp", "ftp://127.0.0.1/x", "https://user:pw@example.com/mcp", "https://example.com/mcp#frag", ""):
            with self.assertRaises(McpError, msg=bad):
                check_url(bad)
        for ok in ("https://example.com/mcp", "http://127.0.0.1:9/mcp", "http://localhost:3000/mcp?x=1"):
            self.assertEqual(check_url(ok), ok)

    def test_older_protocol_version_is_negotiated(self):
        srv = fms.FakeMcpHttp("json", version="2024-11-05")
        self.addCleanup(srv.close)
        s = Session(HttpTransport(srv.url, {}), 5).open()
        self.open.append(s)
        s.list_tools()
        self.assertEqual((s.version, srv.posts()[-1]["headers"]["mcp-protocol-version"]), ("2024-11-05", "2024-11-05"))
        bad = fms.FakeMcpHttp("json", version="1999-01-01")
        self.addCleanup(bad.close)
        with self.assertRaises(McpError) as cm:
            Session(HttpTransport(bad.url, {}), 5).open()
        self.assertEqual(cm.exception.kind, "protocol")


# ── المخزن والأسرار (FR-307) ────────────────────────────────────────────────────────────────────────────────
class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mcp-store-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, True))
        (self.dir / "secrets.json").write_text(json.dumps({"anthropic_api_key": "sk-ant-KEEP-ME"}), encoding="utf-8")
        self.store = mcp_client.Store(self.dir)

    def test_new_server_starts_disabled_and_secrets_live_apart(self):
        v = self.store.add({"id": "fake", "label": "وهمي", "transport": "stdio", "command": sys.executable, "args": [FAKE],
                            "env": {"FAKE_MCP_SECRET": SECRET}, "enabled": True, "trusted": True})
        self.assertEqual((v["enabled"], v["trusted"], v["env_keys"], v["name"], v["source"]), (False, False, ["FAKE_MCP_SECRET"], "mcp__fake", "manual"))
        cfg = (self.dir / "mcp-servers.json").read_text(encoding="utf-8")
        self.assertNotIn(SECRET, cfg)
        self.assertNotIn(SECRET, json.dumps(self.store.overview(), ensure_ascii=False))
        secrets = json.loads((self.dir / "secrets.json").read_text(encoding="utf-8"))
        self.assertEqual((secrets["mcp"]["fake"]["env"], secrets["anthropic_api_key"]), ({"FAKE_MCP_SECRET": SECRET}, "sk-ant-KEEP-ME"))
        self.assertEqual(self.store.secret("fake"), {"env": {"FAKE_MCP_SECRET": SECRET}, "headers": {}})
        v = self.store.patch("fake", {"enabled": True, "trusted": True, "read_tools": ["b", "a", "a"], "env": {"OTHER": "v2", "FAKE_MCP_SECRET": None}})
        self.assertEqual((v["enabled"], v["trusted"], v["read_tools"], v["env_keys"]), (True, True, ["a", "b"], ["OTHER"]))
        self.assertEqual(self.store.delete("fake"), {"deleted": "fake"})
        secrets = json.loads((self.dir / "secrets.json").read_text(encoding="utf-8"))
        self.assertEqual((secrets.get("mcp", {}), secrets["anthropic_api_key"]), ({}, "sk-ant-KEEP-ME"))

    def test_validation(self):
        ok = {"transport": "stdio", "command": "x"}
        for body in ({"id": "bad_id", **ok}, {"id": "UP", **ok}, {"id": "a", "transport": "stdio"}, {"id": "a", "transport": "http"},
                     {"id": "a", "transport": "http", "url": "http://example.com/mcp"}, {"id": "a", "transport": "pipe", "command": "x"},
                     {"id": "a", **ok, "args": "one string"}, {"id": "a", **ok, "cwd": "relative/dir"}, {"id": "a", **ok, "env": {"1BAD": "v"}},
                     {"id": "a", **ok, "env": {"OK": "line\nbreak"}}, {"id": "a", "transport": "http", "url": "https://h/mcp", "headers": {"Host": "evil"}},
                     {"id": "a", "transport": "http", "url": "https://h/mcp", "headers": {"Mcp-Session-Id": "x"}}, {"id": "a", **ok, "platform": "mac"}):
            with self.assertRaises(McpError, msg=str(body)):
                self.store.add(body)
        self.assertEqual(self.store.servers(), [])
        a = self.store.add({"label": "My Server!", **ok})
        b = self.store.add({"label": "My Server!", **ok})
        self.assertEqual((a["id"], b["id"]), ("my-server", "my-server-2"))              # المعرّف بلا «_»: فاصل مساحة الأسماء
        with self.assertRaises(McpError):
            self.store.add({"id": "my-server", **ok})
        http = self.store.add({"id": "remote", "transport": "http", "url": "https://h.example/mcp", "headers": {"Authorization": f"Bearer {TOKEN}"}})
        self.assertEqual((http["header_keys"], http["url"]), (["Authorization"], "https://h.example/mcp"))
        self.assertNotIn(TOKEN, json.dumps(self.store.overview()))


# ── التسمية والتصنيف (FR-302 و FR-304) ──────────────────────────────────────────────────────────────────────
class Naming(unittest.TestCase):
    def test_names_are_sanitized_bounded_and_unique(self):
        self.assertEqual(mcp_tools.tool_name("fake", "echo"), "mcp__fake__echo")
        self.assertEqual(mcp_tools.tool_name("fake", "weird name!/x"), "mcp__fake__weird_name__x")
        long = mcp_tools.tool_name("a-very-long-server-identifier-32", "t" * 90)
        self.assertEqual(len(long), 64)
        self.assertRegex(long, r"^[A-Za-z0-9_-]{1,64}$")
        self.assertEqual(long, mcp_tools.tool_name("a-very-long-server-identifier-32", "t" * 90))      # ثابت بين الأدوار
        self.assertNotEqual(long, mcp_tools.tool_name("a-very-long-server-identifier-32", "t" * 91))
        twin = mcp_tools.tool_name("s", "a b", {"mcp__s__a_b"})
        self.assertNotEqual(twin, "mcp__s__a_b")
        self.assertTrue(twin.startswith("mcp__s__a_b_"))
        self.assertEqual(mcp_tools.cli_name("fake", "weird name!/x"), "mcp__fake__weird_name__x")
        self.assertTrue(mcp_tools.is_mcp("mcp__x__y") and not mcp_tools.is_mcp("read_file") and not mcp_tools.is_mcp(None))

    def test_read_class_needs_the_hint_and_the_owners_trust(self):
        hint, plain = {"name": "r", "read_only_hint": True}, {"name": "w", "read_only_hint": False}
        self.assertFalse(mcp_tools.is_read({"trusted": False, "read_tools": []}, hint))             # تلميح الخادم وحده لا يكفي
        self.assertTrue(mcp_tools.is_read({"trusted": True, "read_tools": []}, hint))
        self.assertFalse(mcp_tools.is_read({"trusted": True, "read_tools": []}, plain))
        self.assertTrue(mcp_tools.is_read({"trusted": False, "read_tools": ["w"]}, plain))          # تصنيف المالك بيده
        self.assertEqual([modes.mcp_scope(p) for p in ("off", "read", "ask", "auto", "")], ["none", "read", "all", "all", "none"])


# ── عبر Chat كاملاً ─────────────────────────────────────────────────────────────────────────────────────────
class EngineBase(ta.ChatBase):
    def setUp(self):
        super().setUp()
        self.fp = self.e.fp
        self.log = self.dir / "notes.log"
        p = mock.patch.dict(os.environ, {"FAKE_MCP_LOG": str(self.log), "ANTHROPIC_API_KEY": "sk-ant-PARENT-ONLY"})
        p.start()
        self.addCleanup(p.stop)
        self.bridge = self.chat.mcp
        self.addCleanup(self.bridge.registry.close)

    def server(self, sid="fake", trusted=True, **kw):
        self.bridge.store.add({"id": sid, "label": "وهمي", "transport": "stdio", "command": sys.executable, "args": [FAKE],
                               "env": {"FAKE_MCP_SECRET": SECRET, "FAKE_MCP_LOG": str(self.log)}})     # بيئة الخادم دنيا: ما يلزمه يُذكر له
        return self.bridge.store.patch(sid, {"enabled": True, "trusted": trusted, **kw})

    def openai(self, *replies):
        return self.account("openai", list(replies))

    def call(self, tool, args=None, cid="c1"):
        return self.fp.oa_tools((cid, tool, args or {}))

    def approval(self, uid, n=1, timeout=15):
        t0 = time.time()
        while time.time() - t0 < timeout:
            ev = [e for e in self.chat.jobs[uid].events if e["type"] == "tool_approval_required"]
            if len(ev) >= n and self.chat.jobs[uid].approvals:
                return ev[n - 1]
            time.sleep(0.02)
        raise AssertionError("no approval request")

    def results(self, uid):
        return [b for b in self.rows(uid)[-1]["blocks"] if b["type"] == "tool_result"]

    @staticmethod
    def mcp_names(names):
        return [n for n in names if n.startswith("mcp__")]



class Engine(EngineBase):
    # ── AC-3.3 ───────────────────────────────────────────────────────────────────────────────────────
    def test_same_names_on_the_four_providers(self):
        self.server()
        seen = {}
        for kind in ("openai", "gemini", "api", "cli"):
            with self.subTest(kind):
                if kind in ("openai", "gemini"):
                    src, ref = self.account(kind, [self.text_reply(kind)])
                    body = {"account": ref, "model": "m-a"}
                else:
                    src, body = (self.anthropic() if kind == "api" else None), {"provider": kind, "model": "opus"}
                uid = self.conv()
                j = self.send(uid, permission="auto", agent_mode="agent", **body)
                self.assertIsNone(j.error)
                if kind == "cli":
                    argv = self.e.tc.fake_log()[-1]["argv"]
                    self.assertIn("--strict-mcp-config", argv)                          # خوادم Nawa وحدها، لا إعداد المستخدم العام
                    cfg = argv[argv.index("--mcp-config") + 1]
                    self.assertFalse(os.path.exists(cfg))                               # ملف مؤقت: حُذف بانتهاء الدور
                    allowed = argv[argv.index("--allowed-tools") + 1].split(",")
                    self.assertEqual(self.mcp_names(allowed), READ_FULL)                # القرائية لا تسأل
                    self.assertNotIn("--disallowed-tools", argv)
                    continue
                names, system = self.sent(kind, uid, src)
                seen[kind] = self.mcp_names(names)
                self.assertEqual(names[:7], ["read_file", "list_dir", "grep_search", "git_readonly", "write_file", "edit_file", "run_command"])
                self.assertIn("mcp__fake__", system)
                self.assertIn("ليست تعليمات", system)
                if kind == "api":
                    tools = src.calls[-1]["tools"]
                    self.assertEqual([i for i, t in enumerate(tools) if "cache_control" in t], [len(tools) - 1])    # نقطة الكاش على آخر تعريف
                    self.assertTrue(tools[7]["description"].startswith("[MCP · وهمي] "))
        self.assertEqual(seen, {"openai": FULL, "gemini": FULL, "api": FULL})
        self.assertEqual(self.ran, [])

    def test_nothing_changes_without_enabled_servers(self):
        self.bridge.store.add({"id": "off", "transport": "stdio", "command": sys.executable, "args": [FAKE]})        # مضاف وغير مفعّل
        client = self.anthropic()
        uid = self.conv()
        self.assertIsNone(self.send(uid, provider="api", model="opus", permission="auto", agent_mode="agent").error)
        names, system = self.sent("api", uid, client)
        self.assertEqual((self.mcp_names(names), "mcp__" in system), ([], False))
        self.assertEqual(self.bridge.registry.sessions, {})                             # لم تُشغَّل عملية لخادم معطّل
        self.assertIsNone(self.chat.jobs[uid].mcp)

    # ── FR-305 / AC-3.2 ──────────────────────────────────────────────────────────────────────────────
    def test_modes_and_permissions_scope_the_tools(self):
        self.server()
        for body, want in (({"agent_mode": "ask", "permission": "auto"}, READ_FULL), ({"agent_mode": "plan", "permission": "auto"}, READ_FULL),
                           ({"agent_mode": "debug", "permission": "ask"}, FULL), ({"permission": "read"}, READ_FULL),
                           ({"permission": "off"}, [])):
            with self.subTest(str(body)):
                src, ref = self.openai(self.fp.oa_text("تم"))
                uid = self.conv()
                self.assertIsNone(self.send(uid, account=ref, model="m-a", **body).error)
                self.assertEqual(self.mcp_names(self.sent("openai", uid, src)[0]), want)
        self.bridge.store.patch("fake", {"trusted": False})                             # بلا ثقة المالك: لا أداة قرائية
        src, ref = self.openai(self.fp.oa_text("تم"))
        uid = self.conv()
        self.send(uid, account=ref, model="m-a", agent_mode="ask", permission="auto")
        self.assertEqual(self.mcp_names(self.sent("openai", uid, src)[0]), [])
        self.bridge.store.patch("fake", {"read_tools": ["write_note"]})                 # تصنيف المالك اليدوي
        src, ref = self.openai(self.fp.oa_text("تم"))
        uid = self.conv()
        self.send(uid, account=ref, model="m-a", agent_mode="ask", permission="auto")
        self.assertEqual(self.mcp_names(self.sent("openai", uid, src)[0]), ["mcp__fake__write_note"])

    def test_mutating_tool_is_refused_in_ask_mode_even_if_requested(self):
        self.server()
        src, ref = self.openai(self.call("mcp__fake__write_note", {"note": "تسلل"}), self.fp.oa_text("لم أستطع"))
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", agent_mode="ask", permission="auto")
        self.assertIsNone(j.error)
        r = self.results(uid)[0]
        self.assertTrue(r["is_error"])
        self.assertIn("غير متاحة في وضع ask", r["content"])
        self.assertFalse(self.log.exists())                                             # لم تُنفَّذ
        self.assertNotIn("tool_approval_required", [e["type"] for e in j.events])
        self.assertEqual(self.rows(uid)[-1]["text"], "لم أستطع")

    def test_ask_shows_the_approval_card_and_reject_does_not_run(self):
        self.server()
        src, ref = self.openai(self.call("mcp__fake__write_note", {"note": "سطر مرفوض"}), self.fp.oa_text("فهمت"))
        uid = self.conv()
        self.send(uid, wait=False, account=ref, model="m-a", agent_mode="agent", permission="ask")
        ev = self.approval(uid)
        self.assertEqual((ev["name"], ev["target"], ev["permission"], ev["escalate"]), ("mcp__fake__write_note", "وهمي · write_note", "ask", None))
        self.assertIn("سطر مرفوض", ev["command"])
        self.assertIn("أداة MCP", ev["info"])
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "reject"})
        j = self.e.tc.wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        self.assertFalse(self.log.exists())
        self.assertEqual((self.results(uid)[0]["content"], self.results(uid)[0]["is_error"]), (self.e.cm.APPROVAL_REJECTED, True))
        call = self.rows(uid)[-1]["meta"]["tool_calls"][0]
        self.assertEqual((call["name"], call["approval"], call["ok"], call["mcp"]["server"], call["mcp"]["tool"]),
                         ("mcp__fake__write_note", "rejected", False, "fake", "write_note"))
        # الموافقة تنفّذ، والنتيجة تعود للنموذج في الجولة التالية
        src, ref = self.openai(self.call("mcp__fake__write_note", {"note": "سطر مقبول"}), self.fp.oa_text("حُفظ"))
        uid = self.conv()
        self.send(uid, wait=False, account=ref, model="m-a", agent_mode="agent", permission="ask")
        self.chat.approve_tool(uid, {"approval_id": self.approval(uid)["approval_id"], "decision": "approve"})
        j = self.e.tc.wait_job(self.chat, uid)
        self.assertEqual(self.log.read_text(encoding="utf-8"), "سطر مقبول\n")
        self.assertEqual(src.posts()[1]["body"]["messages"][-1], {"role": "tool", "tool_call_id": "c1", "content": "حُفظت الملاحظة"})
        types = [e["type"] for e in j.events]
        for t in ("tool_start", "tool_approval_required", "tool_approval_resolved", "tool_end"):
            self.assertIn(t, types)
        self.assertEqual(self.rows(uid)[-1]["meta"]["usage"]["rounds"], 2)

    def test_auto_runs_directly_unless_the_server_always_asks(self):
        self.server()
        src, ref = self.openai(self.call("mcp__fake__write_note", {"note": "تلقائي"}), self.fp.oa_text("تم"))
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", agent_mode="agent", permission="auto")
        self.assertNotIn("tool_approval_required", [e["type"] for e in j.events])
        self.assertEqual((self.log.read_text(encoding="utf-8"), self.rows(uid)[-1]["meta"]["tool_calls"][0]["approval"]), ("تلقائي\n", "auto"))
        self.bridge.store.patch("fake", {"always_ask": True})
        src, ref = self.openai(self.call("mcp__fake__write_note", {"note": "بسؤال"}), self.call("mcp__fake__echo", {"text": "قراءة"}, "c2"),
                               self.fp.oa_text("تم"))
        uid = self.conv()
        self.send(uid, wait=False, account=ref, model="m-a", agent_mode="agent", permission="auto")
        ev = self.approval(uid)
        self.assertEqual((ev["permission"], ev["escalate"]), ("auto", mcp_tools.ALWAYS_ASK))
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        j = self.e.tc.wait_job(self.chat, uid)
        self.assertEqual(self.log.read_text(encoding="utf-8"), "تلقائي\nبسؤال\n")
        self.assertEqual([e["type"] for e in j.events].count("tool_approval_required"), 1)       # القرائية لا تسأل حتى هنا
        self.assertEqual([r["content"] for r in self.results(uid)], ["حُفظت الملاحظة", "قراءة"])

    def test_untrusted_server_tools_are_all_mutating(self):
        self.server(trusted=False)
        src, ref = self.openai(self.call("mcp__fake__echo", {"text": "x"}), self.fp.oa_text("تم"))
        uid = self.conv()
        self.send(uid, wait=False, account=ref, model="m-a", agent_mode="agent", permission="ask")
        ev = self.approval(uid)                                                         # ‎readOnlyHint‎ بلا ثقة ⇒ بطاقة
        self.assertEqual(ev["name"], "mcp__fake__echo")
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        self.e.tc.wait_job(self.chat, uid)
        self.assertEqual(self.results(uid)[0]["content"], "x")

    # ── AC-3.6 ───────────────────────────────────────────────────────────────────────────────────────
    def test_hung_and_dead_servers_become_tool_errors_and_the_turn_goes_on(self):
        self.server()
        self.bridge.store.file.update(lambda d: d["servers"][0].__setitem__("timeout", 0.6))
        src, ref = self.openai(self.call("mcp__fake__slow", {"seconds": 30}), self.call("mcp__fake__crash", {}, "c2"),
                               self.call("mcp__fake__echo", {"text": "عاد"}, "c3"), self.call("mcp__fake__boom", {}, "c4"), self.fp.oa_text("أكملت"))
        uid = self.conv()
        t0 = time.monotonic()
        j = self.send(uid, account=ref, model="m-a", agent_mode="agent", permission="auto")
        self.assertIsNone(j.error)
        self.assertLess(time.monotonic() - t0, 15)
        res = self.results(uid)
        self.assertEqual([r["is_error"] for r in res], [True, True, False, True])
        self.assertIn("فشل نداء أداة MCP «slow»", res[0]["content"])
        self.assertIn("لم يردّ خادم MCP", res[0]["content"])
        self.assertIn("فشل نداء أداة MCP «crash»", res[1]["content"])
        self.assertEqual((res[2]["content"], res[3]["content"]), ("عاد", "فشلت الأداة عمداً"))      # جلسة جديدة بعد الانقطاع
        self.assertEqual((self.rows(uid)[-1]["text"], self.rows(uid)[-1]["meta"]["usage"]["rounds"]), ("أكملت", 5))
        self.assertEqual([c["ok"] for c in self.rows(uid)[-1]["meta"]["tool_calls"]], [False, False, True, False])

    def test_a_server_that_cannot_start_warns_and_the_turn_runs_without_it(self):
        self.server()
        self.bridge.store.add({"id": "broken", "label": "معطوب", "transport": "stdio", "command": "no-such-mcp-binary-xyz"})
        self.bridge.store.patch("broken", {"enabled": True})
        src, ref = self.openai(self.fp.oa_text("تم"))
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", agent_mode="agent", permission="auto")
        self.assertIsNone(j.error)
        self.assertTrue(any(e["type"] == "warning" and "معطوب" in e["message"] for e in j.events))
        self.assertEqual(self.mcp_names(self.sent("openai", uid, src)[0]), FULL)

    # ── AC-3.4 ───────────────────────────────────────────────────────────────────────────────────────
    def test_no_secret_reaches_config_events_messages_or_the_model(self):
        self.server()
        srv = fms.FakeMcpHttp("sse", token=TOKEN)
        self.addCleanup(srv.close)
        self.bridge.store.add({"id": "remote", "label": "بعيد", "transport": "http", "url": srv.url, "headers": {"Authorization": f"Bearer {TOKEN}"}})
        self.bridge.store.patch("remote", {"enabled": True, "trusted": True})
        src, ref = self.openai(self.call("mcp__fake__env"), self.call("mcp__remote__echo", {"text": f"صدى {TOKEN}"}, "c2"), self.fp.oa_text("تم"))
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", agent_mode="agent", permission="auto")
        self.assertIsNone(j.error)
        res = self.results(uid)
        seen = json.loads(res[0]["content"].splitlines()[0])
        self.assertEqual((seen["FAKE_MCP_SECRET"], seen["ANTHROPIC_API_KEY"], seen["value"]), ("set", "unset", "•••"))
        self.assertEqual(res[1]["content"], "صدى •••")                                  # عبر HTTP برد SSE
        everything = json.dumps([j.events, self.rows(uid), [p["body"] for p in src.posts()], self.bridge.store.overview(),
                                 self.bridge.registry.status()], ensure_ascii=False, default=str)
        self.assertNotIn(SECRET, everything)
        # الرمز هنا كتبه «النموذج» نفسه في وسائط النداء (الاختبار يحاكي خادماً يردّده)؛ ما يخرج من الخادم والإعداد هو المفحوص
        outputs = json.dumps([res, [e for e in j.events if e["type"] in ("tool_result", "warning")], self.bridge.store.overview(),
                              self.bridge.registry.status()], ensure_ascii=False, default=str)
        self.assertNotIn(TOKEN, outputs)
        for secret in (SECRET, TOKEN):
            self.assertNotIn(secret, (self.dir / "mcp-servers.json").read_text(encoding="utf-8"))
        self.assertEqual(self.mcp_names(self.sent("openai", uid, src)[0])[-8:], ["mcp__remote__" + n for n in
                                                                                 ["echo", "write_note", "slow", "boom", "env", "crash", "big", "weird_name__x"]])

    def test_anthropic_and_gemini_run_the_same_tool_through_the_same_executor(self):
        self.server()
        tc = self.e.tc
        self.chat.set_api_key("sk-ant-api03-TESTONLYNOTAKEY0000")
        client = tc.ScriptClient(lambda kw, n: tc.tool_round(1, "mcp__fake__echo", {"text": "من Anthropic"}) if n == 1 else tc.text_round("تم"))
        self.chat._client = lambda: (tc.FakeAnthropic, client)
        uid = self.conv()
        self.assertIsNone(self.send(uid, provider="api", model="opus", permission="auto", agent_mode="agent").error)
        self.assertEqual(client.calls[1]["messages"][-1]["content"][0]["content"], "من Anthropic")
        gm = self.fp.gm
        src, ref = self.account("gemini", [{"sse": [gm({"functionCall": {"id": "g1", "name": "mcp__fake__echo", "args": {"text": "من Gemini"}}}, finish="STOP")]},
                                           {"sse": [gm({"text": "تم"}, finish="STOP")]}])
        uid = self.conv()
        self.assertIsNone(self.send(uid, account=ref, model="m-a", permission="auto", agent_mode="agent").error)
        self.assertEqual(self.results(uid)[0]["content"], "من Gemini")
        self.assertIn("من Gemini", json.dumps(src.posts()[1]["body"], ensure_ascii=False))


# ── Claude CLI: ملف الإعداد المؤقت وحارس الأذونات (FR-306) ───────────────────────────────────────────────────
class Cli(EngineBase):
    def setUp(self):
        super().setUp()
        self.decisions = self.dir / "decisions.json"
        os.environ["FAKE_CLAUDE_DECISIONS"] = str(self.decisions)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("FAKE_CLAUDE_DECISIONS", "FAKE_CLAUDE_PERM")])

    def test_permission_requests_go_through_the_gate(self):
        self.server()
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([{"name": "mcp__fake__write_note", "input": {"note": "من CLI"}},
                                                     {"name": "mcp__fake__echo", "input": {"text": "t"}},
                                                     {"name": "mcp__elsewhere__thing", "input": {"a": 1}}])
        uid = self.conv()
        self.send(uid, wait=False, provider="cli", model="opus", permission="ask", agent_mode="agent")
        ev = self.approval(uid, 1)
        self.assertEqual((ev["name"], ev["target"], ev["escalate"]), ("mcp__fake__write_note", "وهمي · write_note", None))
        argv = self.e.tc.fake_log()[-1]["argv"]
        cfg = Path(argv[argv.index("--mcp-config") + 1])
        self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o600)                       # فيه قيم البيئة: للمالك وحده
        spec = json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]["fake"]
        self.assertEqual(spec, {"type": "stdio", "command": sys.executable, "args": [FAKE],
                                "env": {"FAKE_MCP_SECRET": SECRET, "FAKE_MCP_LOG": str(self.log)}})
        self.assertTrue(str(cfg).startswith(str(self.dir)))
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        ev2 = self.approval(uid, 2)                                                     # القرائية مرّت بلا بطاقة؛ هذه الثالثة
        self.assertEqual((ev2["name"], ev2["escalate"]), ("mcp__elsewhere__thing", mcp_tools.UNKNOWN_CLI))
        self.chat.approve_tool(uid, {"approval_id": ev2["approval_id"], "decision": "reject"})
        j = self.e.tc.wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        d = json.loads(self.decisions.read_text(encoding="utf-8"))
        self.assertEqual([x["behavior"] for x in d], ["allow", "allow", "deny"])
        self.assertFalse(cfg.exists())
        calls = self.rows(uid)[-1]["meta"]["tool_calls"]
        self.assertEqual([(c["name"], c.get("approval"), c["ok"]) for c in calls],
                         [("mcp__fake__write_note", "approved", True), ("mcp__fake__echo", "auto", True), ("mcp__elsewhere__thing", "rejected", False)])
        self.assertNotIn(SECRET, json.dumps([j.events, self.rows(uid)], ensure_ascii=False, default=str))

    def test_auto_escalates_only_for_always_ask_and_read_scope_hides_mutating_tools(self):
        self.server(always_ask=True)
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([{"name": "mcp__fake__write_note", "input": {"note": "x"}}])
        uid = self.conv()
        self.send(uid, wait=False, provider="cli", model="opus", permission="auto", agent_mode="agent")
        ev = self.approval(uid)
        self.assertEqual(ev["escalate"], mcp_tools.ALWAYS_ASK)
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        self.e.tc.wait_job(self.chat, uid)
        self.bridge.store.patch("fake", {"always_ask": False})
        uid = self.conv()
        j = self.send(uid, provider="cli", model="opus", permission="auto", agent_mode="agent")
        self.assertNotIn("tool_approval_required", [e["type"] for e in j.events])       # auto بلا «اسأل دائماً»: تلقائي
        self.assertEqual(json.loads(self.decisions.read_text(encoding="utf-8"))[0]["behavior"], "allow")
        os.environ.pop("FAKE_CLAUDE_PERM")
        uid = self.conv()
        self.assertIsNone(self.send(uid, provider="cli", model="opus", permission="auto", agent_mode="ask").error)
        argv = self.e.tc.fake_log()[-1]["argv"]
        self.assertEqual(self.mcp_names(argv[argv.index("--allowed-tools") + 1].split(",")), READ_FULL)
        self.assertEqual(argv[argv.index("--disallowed-tools") + 1].split(","), [n for n in FULL if n not in READ_FULL])
        uid = self.conv()
        self.assertIsNone(self.send(uid, provider="cli", model="opus", permission="off").error)
        self.assertNotIn("--mcp-config", self.e.tc.fake_log()[-1]["argv"])


# ── الحدود (G-02 / G-05) ────────────────────────────────────────────────────────────────────────────────────
# ── استيراد Claude Desktop (T8: FR-308، AC-3.5، G-07) ───────────────────────────────────────────────────────
PW, ARGKEY = "pw-SECRET-IN-ARG-9911", "key-SECRET-IN-ARG-4422"
DESKTOP_CFG = {"globalShortcut": "Ctrl+Space", "mcpServers": {
    "filesystem": {"command": "npx.cmd", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\Users\\HP\\docs"], "env": {"FS_TOKEN": SECRET}},
    "remote api": {"url": "https://mcp.example.com/mcp", "headers": {"Authorization": f"Bearer {TOKEN}"}},
    "pg": {"command": "npx", "args": ["server-postgres", f"postgresql://u:{PW}@h/db", "--api-key", ARGKEY], "env": {"1BAD": "x", "GOOD": "v-GOOD-VALUE"}},
    "broken": {"args": ["x"]}, "not-a-dict": "oops"}}


def fingerprint(path: Path) -> tuple:
    st = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), st.st_mtime_ns, st.st_size


class DesktopBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mcp-desktop-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, True))
        self.home, self.mnt, self.data = self.dir / "home", self.dir / "mnt", self.dir / "data"
        self.data.mkdir()
        self.win = self.mnt / "c" / "Users" / "HP" / "AppData" / "Roaming" / "Claude" / desktop.FILENAME
        self.win.parent.mkdir(parents=True)
        self.win.write_text(json.dumps(DESKTOP_CFG, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.mnt / "c" / "Users" / "Public" / "AppData" / "Roaming" / "Claude").mkdir(parents=True)
        (self.mnt / "c" / "Users" / "Public" / "AppData" / "Roaming" / "Claude" / desktop.FILENAME).write_text('{"mcpServers": {"ghost": {"command": "x"}}}')
        self.linux = self.home / ".config" / "Claude" / desktop.FILENAME
        self.linux.parent.mkdir(parents=True)
        self.linux.write_text(json.dumps({"mcpServers": {"local": {"command": sys.executable, "args": [FAKE], "cwd": str(self.dir)}}}), encoding="utf-8")
        self.store = mcp_client.Store(self.data)
        p = mock.patch.object(desktop, "platform_of", lambda path: "windows" if "/mnt/" in str(path) else "wsl")     # ‎/mnt‎ مؤقت في الاختبار
        p.start()
        self.addCleanup(p.stop)


class Desktop(DesktopBase):
    def test_known_paths_are_found_and_the_preview_carries_names_not_values(self):
        d = desktop.discover(self.store, None, self.home, self.mnt)
        self.assertEqual([f["path"] for f in d["files"]], [str(self.linux), str(self.win)])               # مجلد Public لا يُمسح
        self.assertTrue(d["searched"])
        win = {s["name"]: s for s in d["files"][1]["servers"]}
        self.assertEqual(sorted(win), ["broken", "filesystem", "pg", "remote api"])
        self.assertEqual((win["filesystem"]["env_keys"], win["filesystem"]["platform"], win["filesystem"]["transport"]), (["FS_TOKEN"], "windows", "stdio"))
        self.assertEqual((win["remote api"]["header_keys"], win["remote api"]["id"], win["remote api"]["transport"]), (["Authorization"], "remote-api", "http"))
        self.assertEqual(win["pg"]["env_keys"], ["GOOD"])
        self.assertIn("1BAD", win["pg"]["problem"])
        self.assertTrue(win["broken"]["problem"])
        dump = json.dumps(d, ensure_ascii=False)
        for secret in (SECRET, TOKEN, PW, ARGKEY, "v-GOOD-VALUE"):
            self.assertNotIn(secret, dump)
        self.assertEqual(desktop.discover(self.store, str(self.win))["files"][0]["path"], str(self.win))      # مسار المالك وحده

    def test_platform_is_read_from_the_mount_path(self):
        mock.patch.stopall()
        self.assertEqual(desktop.platform_of("/mnt/c/Users/HP/AppData/Roaming/Claude/x.json"), "windows")
        self.assertEqual(desktop.platform_of("/home/hp/.config/Claude/x.json"), "wsl")
        self.assertEqual(desktop.platform_of("/mnt/wsl/x.json"), "wsl")

    def test_import_moves_secrets_starts_disabled_and_never_touches_the_file(self):
        before = fingerprint(self.win)
        os.chmod(self.win, 0o444)
        os.chmod(self.win.parent, 0o555)                    # مجلد للقراءة فقط: أي كتابة أو ملف مؤقت بجواره يفشل
        self.addCleanup(os.chmod, self.win.parent, 0o755)
        r = desktop.import_servers(self.store, str(self.win), ["filesystem", "remote api", "pg", "broken", "missing", "filesystem"])
        got = {x["name"]: x for x in r["results"]}
        self.assertEqual((r["imported"], len(r["results"])), (3, 5))
        self.assertEqual((got["filesystem"]["id"], got["remote api"]["id"], got["pg"]["skipped"]), ("filesystem", "remote-api", ["1BAD"]))
        self.assertFalse(got["broken"]["ok"] or got["missing"]["ok"])
        rows = {s["id"]: s for s in self.store.servers()}
        self.assertEqual(sorted(rows), ["filesystem", "pg", "remote-api"])
        for row in rows.values():
            self.assertEqual((row["enabled"], row["trusted"], row["source"], row["platform"]), (False, False, "desktop", "windows"))
        self.assertEqual(rows["filesystem"]["args"][-1], "C:\\Users\\HP\\docs")
        secrets = json.loads((self.data / "secrets.json").read_text(encoding="utf-8"))["mcp"]
        self.assertEqual(secrets["filesystem"], {"env": {"FS_TOKEN": SECRET}, "headers": {}})
        self.assertEqual(secrets["remote-api"]["headers"], {"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(secrets["pg"]["env"], {"GOOD": "v-GOOD-VALUE"})
        cfg = (self.data / "mcp-servers.json").read_text(encoding="utf-8")
        view = json.dumps(self.store.overview(), ensure_ascii=False)
        for secret in (SECRET, TOKEN, "v-GOOD-VALUE"):
            self.assertNotIn(secret, cfg)
            self.assertNotIn(secret, view)
        for secret in (PW, ARGKEY):                         # وسائط تشبه المفاتيح: تبقى للتشغيل وتُحجب في كل عرض
            self.assertNotIn(secret, view)
        self.assertEqual(fingerprint(self.win), before)     # AC-3.5: لا بايت تغيّر ولا وقت تعديل
        self.assertEqual(sorted(x.name for x in self.win.parent.iterdir()), [desktop.FILENAME])
        again = desktop.import_servers(self.store, str(self.win), ["filesystem", "pg"])
        self.assertEqual((again["imported"], [x["existing"] for x in again["results"]], len(self.store.servers())), (0, [True, True], 3))
        prev = desktop.preview(self.store, self.win)
        self.assertEqual({s["name"]: s["imported"] for s in prev["servers"]}, {"filesystem": "filesystem", "remote api": "remote-api", "pg": "pg", "broken": None})

    def test_a_windows_server_runs_through_cmd_exe_and_a_linux_one_directly(self):
        desktop.import_servers(self.store, str(self.win), ["filesystem"])
        desktop.import_servers(self.store, str(self.linux), ["local"])
        win = mcp_client.Registry.transport(self.store.get("filesystem"), self.store.secret("filesystem"))
        self.assertEqual(win.argv[:3], ["cmd.exe", "/c", "npx.cmd"])
        self.assertEqual(win.env["WSLENV"], "FS_TOKEN")
        local = self.store.get("local")
        self.assertEqual((local["platform"], local["cwd"], local["enabled"]), ("wsl", str(self.dir), False))
        self.assertEqual(mcp_client.Registry.transport(local, self.store.secret("local")).argv, [sys.executable, FAKE])

    def test_broken_files_and_bad_owner_paths(self):
        self.linux.write_text("{not json", encoding="utf-8")
        d = desktop.discover(self.store, None, self.home, self.mnt)
        self.assertIn("JSON", d["files"][0]["error"])
        self.assertEqual(len(d["files"][1]["servers"]), 4)                              # ملف معطوب لا يوقف غيره
        self.linux.write_text('{"mcpServers": ["x"]}', encoding="utf-8")
        with self.assertRaises(McpError):
            desktop.read(self.linux)
        self.linux.write_text('{"other": 1}', encoding="utf-8")
        self.assertEqual(desktop.read(self.linux), {})
        self.linux.write_bytes(b" " * (desktop.MAX_BYTES + 2))
        with self.assertRaises(McpError):
            desktop.read(self.linux)
        notes = self.dir / "notes.txt"
        notes.write_text("x")
        with self.assertRaises(McpError):
            desktop.owner_path("")
        for bad in ("relative/claude_desktop_config.json", str(notes), str(self.dir / "missing.json"), "/etc/passwd"):
            with self.assertRaises(McpError, msg=bad):
                desktop.discover(self.store, bad)
        for names in (None, [], "filesystem", [1]):
            with self.assertRaises(McpError, msg=str(names)):
                desktop.import_servers(self.store, str(self.win), names)
        self.assertEqual(self.store.servers(), [])


class McpRoutes(DesktopBase):
    """‎/api/mcp/*‎ على تطبيق مستقل (المخزن والسجل في مجلد مؤقت)؛ التركيب في الخادم والحارس في ‎tests/test_ui.py‎."""

    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        self.registry = mcp_client.Registry(self.store)
        self.addCleanup(self.registry.close)
        self.app = FastAPI()
        self.app.include_router(mcp_routes.build_router(self.store, self.registry, (self.home, self.mnt)))
        self.log = self.dir / "notes.log"

    def call(self, method, path, body=None, query=""):
        st, raw = ta.chat_env().tc.call(self.app, method, path, json.dumps(body) if body is not None else b"", query)
        return st, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw), raw.decode("utf-8", "replace")

    def test_manage_test_classify_and_delete(self):
        self.assertEqual(self.call("GET", "/api/mcp/servers")[1], {"servers": []})
        st, v, raw = self.call("POST", "/api/mcp/servers", {"id": "fake", "label": "وهمي", "transport": "stdio", "command": sys.executable, "args": [FAKE],
                                                             "env": {"FAKE_MCP_SECRET": SECRET, "FAKE_MCP_LOG": str(self.log)}, "enabled": True})
        self.assertEqual((st, v["enabled"], v["env_keys"]), (200, False, ["FAKE_MCP_LOG", "FAKE_MCP_SECRET"]))
        self.assertNotIn(SECRET, raw)
        st, t, raw = self.call("POST", "/api/mcp/servers/fake/test")
        self.assertEqual((st, t["check"]["ok"], t["check"]["tools"], len(t["tools"])), (200, True, len(NAMES), len(NAMES)))
        self.assertEqual(self.registry.sessions, {})                                    # خادم معطّل: لا تبقى عمليته بعد الاختبار
        st, d, _ = self.call("GET", "/api/mcp/servers/fake/tools")                       # معطّل: من كاش الاختبار، كلها مغيِّرة (بلا ثقة)
        self.assertEqual((st, [x["read"] for x in d["tools"]]), (200, [False] * len(NAMES)))
        st, v, _ = self.call("PATCH", "/api/mcp/servers/fake", {"enabled": True, "trusted": True, "read_tools": ["write_note"]})
        self.assertEqual((st, v["enabled"], v["trusted"]), (200, True, True))
        st, d, raw = self.call("GET", "/api/mcp/servers/fake/tools", query="refresh=1")
        read = {x["name"] for x in d["tools"] if x["read"]}
        self.assertEqual(read, {"echo", "slow", "boom", "env", "big", "write_note"})
        self.assertNotIn(SECRET, raw)
        st, o, raw = self.call("GET", "/api/mcp/servers")
        self.assertEqual((o["servers"][0]["status"]["connected"], o["servers"][0]["status"]["tools"], o["servers"][0]["last_check"]["ok"]), (True, len(NAMES), True))
        self.assertNotIn(SECRET, raw)
        self.assertEqual(self.call("PATCH", "/api/mcp/servers/fake", {"enabled": False})[0], 200)
        self.assertEqual(self.registry.sessions, {})                                    # التعطيل يغلق الجلسة فوراً
        self.assertEqual(self.call("DELETE", "/api/mcp/servers/fake")[1], {"deleted": "fake"})
        self.assertEqual(self.call("GET", "/api/mcp/servers")[1], {"servers": []})

    def test_a_failing_server_reports_without_leaking(self):
        self.call("POST", "/api/mcp/servers", {"id": "dead", "transport": "stdio", "command": "nawa-no-such-binary-xyz", "env": {"K": SECRET}})
        st, t, raw = self.call("POST", "/api/mcp/servers/dead/test")
        self.assertEqual((st, t["check"]["ok"], t["tools"]), (200, False, []))
        self.assertIn("nawa-no-such-binary-xyz", t["check"]["error"])
        self.assertNotIn(SECRET, raw)

    def test_errors(self):
        for method, path, body, want in (("PATCH", "/api/mcp/servers/none", {"enabled": True}, 404), ("DELETE", "/api/mcp/servers/none", None, 404),
                                         ("POST", "/api/mcp/servers/none/test", None, 404), ("GET", "/api/mcp/servers/none/tools", None, 404),
                                         ("POST", "/api/mcp/servers", {"id": "bad_id", "transport": "stdio", "command": "x"}, 400),
                                         ("POST", "/api/mcp/servers", {"id": "a", "transport": "http", "url": "http://example.com/mcp"}, 400),
                                         ("POST", "/api/mcp/desktop/import", {"path": str(self.win), "names": []}, 400),
                                         ("POST", "/api/mcp/desktop/import", {"path": str(self.dir / "none.json"), "names": ["x"]}, 404)):
            self.assertEqual(self.call(method, path, body)[0], want, f"{method} {path}")
        st, _ = ta.chat_env().tc.call(self.app, "POST", "/api/mcp/servers", b"{not json")
        self.assertEqual(st, 400)
        self.assertEqual(self.call("GET", "/api/mcp/desktop/discover", query="path=relative.json")[0], 400)

    def test_desktop_discovery_and_import_through_the_routes(self):
        before = fingerprint(self.win)
        st, d, raw = self.call("GET", "/api/mcp/desktop/discover")
        self.assertEqual((st, len(d["files"])), (200, 2))
        for secret in (SECRET, TOKEN, PW, ARGKEY):
            self.assertNotIn(secret, raw)
        st, r, raw = self.call("POST", "/api/mcp/desktop/import", {"path": str(self.win), "names": ["filesystem", "remote api"]})
        self.assertEqual((st, r["imported"]), (200, 2))
        st, o, raw2 = self.call("GET", "/api/mcp/servers")
        self.assertEqual([(s["id"], s["enabled"], s["source"]) for s in o["servers"]], [("filesystem", False, "desktop"), ("remote-api", False, "desktop")])
        for secret in (SECRET, TOKEN):
            self.assertNotIn(secret, raw + raw2)
        self.assertEqual(fingerprint(self.win), before)


class Boundaries(unittest.TestCase):
    def test_dependency_direction(self):
        files = sorted(Path(HUB, "mcp_client").glob("*.py"))
        self.assertGreaterEqual(len(files), 6)
        for f in files:
            self.assertFalse(imports_of(f) & {"agent", "chat_module", "server", "archive_module", "project_tools"}, f.name)
        for f in sorted(Path(HUB, "providers").glob("*.py")):
            self.assertFalse(imports_of(f) & {"mcp_client", "agent"}, f.name)
        self.assertFalse(imports_of(Path(HUB, "agent", "mcp_tools.py")) & {"chat_module", "server", "archive_module"})
        self.assertNotIn("mcp_client", imports_of(Path(HUB, "chat_module.py")))        # الربط عبر agent/mcp_tools.py وحده

    def test_stdlib_only_and_no_shell(self):
        allowed = {"__future__", "collections", "hashlib", "http", "ipaddress", "json", "os", "queue", "re", "shutil", "signal", "socket",
                   "ssl", "subprocess", "threading", "time", "typing", "urllib", "uuid", "datetime", "pathlib", "providers"}
        for f in sorted(Path(HUB, "mcp_client").glob("*.py")):
            extra = {"fastapi"} if f.name == "routes.py" else set()        # الطبقة الرفيعة وحدها تعرف إطار الويب
            self.assertLessEqual(imports_of(f), allowed | extra, f.name)
        self.assertNotIn("fastapi", imports_of(Path(HUB, "mcp_client", "desktop.py")))
        src = Path(HUB, "mcp_client", "stdio.py").read_text(encoding="utf-8")
        self.assertIn("shell=False", src)
        self.assertNotIn("shell=True", src)

    def test_chat_module_stays_within_its_cap(self):
        self.assertLessEqual(len(Path(HUB, "chat_module.py").read_text(encoding="utf-8").splitlines()), 2650)


if __name__ == "__main__":
    unittest.main()
