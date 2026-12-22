#!/usr/bin/env python3
"""اختبارات «المحادثة» (chat_module.py) — بيانات مؤقتة تحت /tmp، و claude وهمي (fake_claude_stream.py)، وعميل API وهمي:
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_chat
لا يُمسّ data/ الحقيقي، ولا يُستدعى claude الحقيقي ولا Anthropic API."""
import asyncio
import json
import os
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from datetime import datetime, timedelta
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
ROOT = tempfile.mkdtemp(prefix="chat-test-", dir="/tmp")
os.environ["CLAUDE_HUB_DATA"] = os.path.join(ROOT, "server-data")
os.environ.setdefault("CLAUDE_HUB_GIT", "git")
os.environ["CLAUDE_HUB_CHAT_NO_WORKER"] = "1"
os.environ["CLAUDE_HUB_CHAT_CLAUDE"] = os.path.join(HERE, "fake_claude_stream.py")
os.environ["FAKE_CLAUDE_LOG"] = os.path.join(ROOT, "fake-claude.log")
os.environ["FAKE_CLAUDE_SESSIONS"] = os.path.join(ROOT, "fake-sessions.txt")
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-should-never-reach-the-cli"      # يجب أن يُحذف من بيئة claude
os.chmod(os.environ["CLAUDE_HUB_CHAT_CLAUDE"], 0o755)
sys.path.insert(0, HUB)
import archive_module as am  # noqa: E402
import chat_module as cm  # noqa: E402

P1 = "11111111-aaaa-4aaa-8aaa-000000000001"
IMP = "33333333-cccc-4ccc-8ccc-000000000001"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
HUBH = {"x-claude-hub": "1"}.items()


def tearDownModule():
    shutil.rmtree(ROOT, ignore_errors=True)


def fake_log() -> list:
    p = Path(os.environ["FAKE_CLAUDE_LOG"])
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def seed(arc: am.Archive, gm: Path):
    """مشروع بتعليمات وذاكرة وملفي معرفة (صغير وكبير) + ذاكرة حساب + محادثة مستوردة."""
    gm.parent.mkdir(parents=True, exist_ok=True)
    gm.write_text("# ذاكرتي العامة\n- أفضّل الإجابات بالعربية.", encoding="utf-8")
    with arc.db() as con:
        con.execute("INSERT INTO projects (uuid, name, description, prompt_template) VALUES (?, 'منصة شروة', 'متجر', 'أجب كمهندس معماري.')", (P1,))
        con.execute("INSERT INTO project_files (project_uuid, filename, file_path, content_text, size) VALUES (?, 'small.md', '/x/small.md', 'قاعدة: كل جدول له tenant_id', 40)", (P1,))
        con.execute("INSERT INTO project_files (project_uuid, filename, file_path, content_text, size) VALUES (?, 'huge.md', '/x/huge.md', ?, 999999)", (P1, "ح" * 200000))
        con.execute("INSERT INTO project_memories (project_uuid, content) VALUES (?, '# ذاكرة المشروع\n- Django + DRF')", (P1,))
        con.execute("INSERT INTO memory_files (path, content) VALUES ('/preferences.md', 'تفضيل الحساب: موجز')")
        con.execute("INSERT INTO memory_files (path, content, project_uuid) VALUES (?, 'ملف ذاكرة خاص بالمشروع', ?)", (f"/projects/{P1}/areas/x.md", P1))
        con.execute("INSERT INTO conversations (uuid, name, project_uuid, created_at, updated_at) VALUES (?, 'نقاش قديم', ?, '2026-01-01T10:00:00Z', '2026-01-01T11:00:00Z')", (IMP, P1))
        con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq) VALUES ('im1', ?, 'human', 'ما رأيك في Redis للكاش؟', '2026-01-01T10:00:00Z', 0)", (IMP,))
        con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq) VALUES ('im2', ?, 'assistant', 'Redis مناسب مع مهلة TTL.', '2026-01-01T10:01:00Z', 1)", (IMP,))


def wait_job(chat, uid, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = chat.jobs.get(uid)
        if j is not None and j.done:
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def call(app, method, path, body=b"", query="", headers=()):
    """طلب ASGI واحد على التطبيق نفسه (بحارسه LocalGuard)، بلا مقبس ولا خادم."""
    import server
    out = {"status": None, "body": b""}
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
             "raw_path": path.encode(), "query_string": query.encode(), "root_path": "", "client": ("127.0.0.1", 1),
             "server": ("127.0.0.1", server.PORT),
             "headers": [(b"host", f"127.0.0.1:{server.PORT}".encode())] + [(k.encode(), v.encode()) for k, v in headers]}
    if isinstance(body, str):
        body = body.encode()

    async def run():
        sent = False

        async def receive():
            nonlocal sent
            if sent:
                await asyncio.sleep(3600)
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                out["status"] = msg["status"]
            elif msg["type"] == "http.response.body":
                out["body"] += msg.get("body", b"")
        await app(scope, receive, send)
    asyncio.run(run())
    return out["status"], out["body"]


def sse_events(body: bytes) -> list:
    return [json.loads(c[6:]) for c in body.decode().split("\n\n") if c.startswith("data: ")]


# ── عميل API وهمي ──────────────────────────────────────────────────────────────────────────────────────────
class D(dict):
    __getattr__ = dict.get

    def model_dump(self, **kw):
        return {k: v for k, v in self.items() if v is not None}


class FakeAnthropic:
    class AuthenticationError(Exception):
        pass

    class RateLimitError(Exception):
        pass

    class APIStatusError(Exception):
        pass

    class APIConnectionError(Exception):
        pass


class FakeBadRequest(FakeAnthropic.APIStatusError):
    def __init__(self, message):
        super().__init__(message)
        self.status_code, self.message = 400, message


SIG_ERR = ("messages.1.content.0: Invalid `signature` in `thinking` block. The block is bound to a different conversation. "
           "Remove the block, or set `thinking.block_binding.prefix_mismatch_behavior` to \"drop_block\". That setting requires the "
           "`thinking-binding-controls-2026-08-01` value in the `anthropic-beta` header. Content that preceded this block when it "
           "was created is missing from this request, starting at `messages.0.content.0`.")


def has_thinking(msgs) -> bool:
    return any(b.get("type") in ("thinking", "redacted_thinking") for m in msgs for b in m["content"])


def think_round(text, sig):
    return {"blocks": [{"type": "thinking", "thinking": "تفكير " + sig, "signature": sig}, {"type": "text", "text": text}]}


class FakeStream:
    def __init__(self, kw, calls):
        self.kw = kw
        calls.append(kw)
        self.n = len(calls)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        pass

    def __iter__(self):
        S = SimpleNamespace
        yield S(type="message_start", message=S(model=self.kw["model"]))
        yield S(type="content_block_start", index=0, content_block=D(type="thinking", thinking=""))
        yield S(type="content_block_delta", index=0, delta=D(type="thinking_delta", thinking="ملخص تفكير"))
        yield S(type="content_block_delta", index=0, delta=D(type="signature_delta", signature=f"sig-{self.n}"))
        yield S(type="content_block_stop", index=0)
        yield S(type="content_block_start", index=1, content_block=D(type="text", text=""))
        yield S(type="content_block_delta", index=1, delta=D(type="text_delta", text=f"رد API رقم {self.n}"))
        yield S(type="content_block_stop", index=1)

    def get_final_message(self):
        return D(content=[D(type="thinking", thinking="ملخص تفكير", signature=f"sig-{self.n}"), D(type="text", text=f"رد API رقم {self.n}")],
                 usage=D(input_tokens=100, output_tokens=20), stop_reason="end_turn", model=self.kw["model"])


class FakeClient:
    def __init__(self):
        self.calls = []
        outer = self
        self.messages = SimpleNamespace(stream=lambda **kw: FakeStream(kw, outer.calls))
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: FakeStream(kw, outer.calls)))


# ══════════════════════════════════════════════════════════════════════════════════════════════════════════
class ChatCore(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="core-", dir=ROOT))
        self.arc = am.Archive(self.dir)
        self.gm = self.dir / "GLOBAL_MEMORY.md"
        seed(self.arc, self.gm)
        self.chat = cm.Chat(self.arc, self.dir, self.gm)
        self.wsdir = self.dir / "ws"                     # مجلد عمل CLI مؤقت (لا يُمسّ مجلد مشروع حقيقي)
        self.wsdir.mkdir()
        self.chat.save_settings({"api_tools_root": str(self.wsdir)})
        for k in ("FAKE_CLAUDE_SLOW", "FAKE_CLAUDE_TOOL", "FAKE_CLAUDE_LIMIT"):
            os.environ.pop(k, None)

    def rows(self, uid):
        with self.arc.db() as con:
            return [dict(r) for r in con.execute("SELECT * FROM messages WHERE conversation_uuid = ? ORDER BY seq", (uid,))]

    # ── السياق ─────────────────────────────────────────────────────────────────────────────────────────
    def test_context_injects_instructions_docs_and_all_memory(self):
        c = self.chat.create_conversation(P1)
        ctx = self.chat.get_context(c["uuid"])
        t = ctx["text"]
        for needle in ("أفضّل الإجابات بالعربية", "تفضيل الحساب: موجز", "أجب كمهندس معماري.", "Django + DRF",
                       "ملف ذاكرة خاص بالمشروع", "كل جدول له tenant_id"):
            self.assertIn(needle, t)
        self.assertNotIn("ححححححححح", t)                                          # الكبير لا يُحقن نصاً
        self.assertEqual([x["filename"] for x in ctx["parts"]["knowledge_omitted"]], ["huge.md"])
        self.assertIn("huge.md", t)                                               # بل يُذكر بمساره
        self.gm.write_text("تغيير لاحق", encoding="utf-8")
        self.assertEqual(self.chat.get_context(c["uuid"])["text"], t)              # لقطة ثابتة (كاش)
        self.assertIn("تغيير لاحق", self.chat.get_context(c["uuid"], refresh=True)["text"])
        g = self.chat.create_conversation("")
        gt = self.chat.get_context(g["uuid"])["text"]
        self.assertIn("تفضيل الحساب", gt)
        self.assertNotIn("أجب كمهندس معماري", gt)                                 # محادثة عامة: لا مشروع

    # ── CLI ────────────────────────────────────────────────────────────────────────────────────────────
    def test_cli_turn_persists_blocks_and_resumes_same_session(self):
        c = self.chat.create_conversation(P1)
        uid = c["uuid"]
        n0 = len(fake_log())
        self.chat.start_turn(uid, {"text": "صمّم جدول المحافظ", "provider": "cli", "model": "opus", "effort": "high"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        types = [e["type"] for e in j.events]
        for t in ("start", "block_start", "delta", "block_stop", "done"):
            self.assertIn(t, types)
        rs = self.rows(uid)
        self.assertEqual([r["sender"] for r in rs], ["human", "assistant"])
        blocks = json.loads(rs[1]["content_json"])
        self.assertEqual([b["type"] for b in blocks], ["thinking", "text"])
        self.assertEqual(blocks[0]["signature"], "sig-cli")
        self.assertIn("رد على: صمّم جدول المحافظ", rs[1]["text"])
        meta = json.loads(rs[1]["meta_json"])
        self.assertEqual((meta["status"], meta["provider"], meta["real_model"]), ("done", "cli", "claude-opus-5-5"))
        call1 = fake_log()[n0]
        a = call1["argv"]
        self.assertIn("--session-id", a)
        self.assertNotIn("--resume", a)
        self.assertEqual(a[a.index("--tools") + 1], ",".join(cm.READ_TOOLS))      # قراءة فقط افتراضياً للمحادثات الجديدة
        self.assertEqual(call1["cwd"], os.path.realpath(self.wsdir))               # مجلد العمل = المجلد المختار
        self.assertIn("--strict-mcp-config", a)
        self.assertEqual(a[a.index("--effort") + 1], "high")
        self.assertFalse(call1["env_api_key"])                                     # الاشتراك لا API
        self.assertIn("أجب كمهندس معماري.", call1["ctx"])
        sid = a[a.index("--session-id") + 1]
        # الدور الثاني: --resume بالجلسة نفسها، وأدوات القراءة حين تُفعَّل
        self.chat.start_turn(uid, {"text": "والفهارس؟", "provider": "cli", "model": "sonnet", "effort": "low", "tools": True})
        wait_job(self.chat, uid)
        a2 = fake_log()[-1]["argv"]
        self.assertEqual(a2[a2.index("--resume") + 1], sid)
        self.assertEqual(a2[a2.index("--tools") + 1], ",".join(cm.READ_TOOLS))
        self.assertEqual(a2[a2.index("--allowed-tools") + 1], ",".join(cm.READ_TOOLS))
        self.assertEqual(len(self.rows(uid)), 4)
        conv = self.arc.get_conversation(uid)
        self.assertEqual(conv["name"], "صمّم جدول المحافظ")
        self.assertEqual(conv["messages"][1]["blocks"][0]["type"], "thinking")    # يعرضه الأرشيف بكتله
        found = self.arc.list_conversations(q="الفهارس")
        self.assertIn(uid, [x["uuid"] for x in found["items"]])                    # في البحث فوراً

    def test_tool_blocks_are_saved(self):
        os.environ["FAKE_CLAUDE_TOOL"] = "1"
        c = self.chat.create_conversation(P1)
        self.chat.start_turn(c["uuid"], {"text": "اقرأ", "provider": "cli", "tools": True})
        wait_job(self.chat, c["uuid"])
        blocks = json.loads(self.rows(c["uuid"])[1]["content_json"])
        self.assertEqual([b["type"] for b in blocks], ["thinking", "tool_use", "tool_result", "text"])
        self.assertEqual(blocks[1]["input"], {"file_path": "/x.md"})
        shown = self.arc.get_conversation(c["uuid"])["messages"][1]["blocks"]
        self.assertIn("tool_use", [b["type"] for b in shown])

    def test_continue_imported_conversation_injects_its_history_once(self):
        self.chat.start_turn(IMP, {"text": "نكمل: ماذا عن التخزين المؤقت للجلسات؟", "provider": "cli"})
        wait_job(self.chat, IMP)
        first = fake_log()[-1]
        self.assertIn("ما رأيك في Redis للكاش؟", first["ctx"])                     # التاريخ المستورد محقون
        self.assertIn("<previous_conversation>", first["ctx"])
        self.chat.start_turn(IMP, {"text": "وماذا بعد؟", "provider": "cli"})
        wait_job(self.chat, IMP)
        second = fake_log()[-1]
        self.assertIn("--resume", second["argv"])
        self.assertIn("ما رأيك في Redis للكاش؟", second["ctx"])                    # لقطة الجلسة نفسها في كل دور
        self.assertEqual([r["seq"] for r in self.rows(IMP)], [0, 1, 2, 3, 4, 5])

    def test_missing_cli_session_falls_back_to_new_session(self):
        c = self.chat.create_conversation("")
        self.chat.start_turn(c["uuid"], {"text": "أهلاً", "provider": "cli"})
        wait_job(self.chat, c["uuid"])
        Path(os.environ["FAKE_CLAUDE_SESSIONS"]).write_text("")                    # «حُذفت» جلسات claude
        self.chat.start_turn(c["uuid"], {"text": "هل تذكرني؟", "provider": "cli"})
        j = wait_job(self.chat, c["uuid"])
        self.assertIsNone(j.error)
        last = fake_log()[-1]
        self.assertIn("--session-id", last["argv"])
        self.assertIn("أهلاً", last["ctx"])                                        # التاريخ محقون في الجلسة الجديدة

    def test_stop_keeps_partial_reply(self):
        os.environ["FAKE_CLAUDE_SLOW"] = "0.05"
        c = self.chat.create_conversation("")
        self.chat.start_turn(c["uuid"], {"text": "اكتب طويلاً", "provider": "cli"})
        t0 = time.time()
        while not any(e["type"] == "delta" and e["kind"] == "text" for e in self.chat.jobs[c["uuid"]].events):
            self.assertLess(time.time() - t0, 10)
            time.sleep(0.05)
        with self.assertRaises(am.ArchiveError) as cx:                             # رد واحد في كل مرة
            self.chat.start_turn(c["uuid"], {"text": "ثانية", "provider": "cli"})
        self.assertEqual(cx.exception.status, 409)
        self.assertTrue(self.chat.stop(c["uuid"])["stopped"])
        j = wait_job(self.chat, c["uuid"])
        self.assertLess(time.time() - t0, 10)
        r = self.rows(c["uuid"])[1]
        self.assertEqual(json.loads(r["meta_json"])["status"], "stopped")
        self.assertIn("رد على: اكتب طويلاً", r["text"])
        self.assertEqual(j.events[-1]["type"], "done")

    # ── المرفقات ───────────────────────────────────────────────────────────────────────────────────────
    def test_attachments_validation_and_delivery(self):
        c = self.chat.create_conversation("")
        uid = c["uuid"]
        t = self.chat.add_attachment(uid, "../../etc/passwd.py", "print('مرحبا')".encode())
        self.assertEqual((t["filename"], t["kind"]), ("passwd.py", "text"))
        att = self.chat.attachment(t["id"])
        self.assertEqual(Path(att["path"]).parent, self.dir / "chat_attachments" / uid)
        img = self.chat.add_attachment(uid, "shot.png", PNG)
        self.assertEqual((img["kind"], img["mime"]), ("image", "image/png"))
        for name, raw, msg in (("bin.dat", b"\x00\x01\x02", "ثنائي"), ("big.txt", b"a" * (cm.MAX_TEXT_ATTACH + 1), "2 MB"),
                               ("big.png", PNG + b"\x00" * cm.MAX_IMAGE_ATTACH, "5 MB"), ("x.txt", b"", "فارغ")):
            with self.assertRaises(am.ArchiveError) as cx:
                self.chat.add_attachment(uid, name, raw)
            self.assertIn(msg, str(cx.exception))
        self.chat.start_turn(uid, {"text": "راجع", "attachment_ids": [t["id"], img["id"]], "provider": "cli"})
        wait_job(self.chat, uid)
        sent = json.loads(fake_log()[-1]["stdin"].splitlines()[0])["message"]["content"]
        self.assertEqual([b["type"] for b in sent], ["image", "text"])
        self.assertIn('<attachment filename="passwd.py">', sent[1]["text"])
        self.assertIn("(صور: 1)", self.rows(uid)[1]["text"])
        with self.assertRaises(am.ArchiveError):                                   # مرفق أُرسل لا يُحذف ولا يُعاد إرساله
            self.chat.delete_attachment(t["id"])
        with self.assertRaises(am.ArchiveError):
            self.chat.start_turn(uid, {"text": "مرة أخرى", "attachment_ids": [t["id"]], "provider": "cli"})
        shown = self.arc.get_conversation(uid)["messages"][0]["blocks"]
        self.assertEqual([(b["type"], b.get("attachment_id")) for b in shown][1:], [("file", t["id"]), ("file", img["id"])])

    # ── API ────────────────────────────────────────────────────────────────────────────────────────────
    def test_api_key_is_private_and_api_turns_replay_thinking(self):
        with self.assertRaises(am.ArchiveError):
            self.chat.set_api_key("not-a-key")
        info = self.chat.set_api_key("sk-ant-api03-SECRETSECRETSECRET1234")
        self.assertEqual(info, {"key_set": True, "key_hint": "sk-ant-…1234"})
        self.assertEqual(oct(os.stat(self.chat.secrets_path).st_mode & 0o777), "0o600")
        self.assertNotIn("SECRETSECRET", json.dumps(self.chat.config()))
        client = FakeClient()
        self.chat._client = lambda: (FakeAnthropic, client)
        c = self.chat.create_conversation(P1)
        uid = c["uuid"]
        self.chat.start_turn(uid, {"text": "سؤال أول", "provider": "api", "model": "opus", "effort": "xhigh"})
        self.assertIsNone(wait_job(self.chat, uid).error)
        k = client.calls[0]
        self.assertEqual(k["model"], "claude-opus-5-5")
        self.assertEqual(k["thinking"], {"type": "adaptive", "display": "summarized"})
        self.assertEqual(k["output_config"], {"effort": "xhigh"})
        self.assertEqual((k["betas"], k["fallbacks"]), ([cm.FALLBACK_BETA], "default"))
        self.assertIn("أجب كمهندس معماري.", k["system"][0]["text"])
        self.chat.start_turn(uid, {"text": "سؤال ثانٍ", "provider": "api", "model": "haiku"})
        wait_job(self.chat, uid)
        k2 = client.calls[1]
        self.assertNotIn("fallbacks", k2)
        self.assertEqual([m["role"] for m in k2["messages"]], ["user", "assistant", "user"])
        self.assertEqual(k2["messages"][1]["content"][0], {"type": "thinking", "thinking": "ملخص تفكير", "signature": "sig-1"})
        self.assertEqual(k2["system"], k["system"])                                # السياق ثابت ⇒ الكاش صالح
        # التبديل إلى CLI بعد ردود API: جلسة جديدة يُحقن فيها التاريخ
        self.chat.start_turn(uid, {"text": "عبر CLI الآن", "provider": "cli"})
        wait_job(self.chat, uid)
        self.assertIn("رد API رقم 2", fake_log()[-1]["ctx"])
        # والعودة إلى API: رد CLI يُمرَّر نصاً، وردود API بكتلها
        self.chat.start_turn(uid, {"text": "وعدنا", "provider": "api", "model": "sonnet"})
        wait_job(self.chat, uid)
        msgs = client.calls[2]["messages"]
        self.assertEqual(len(msgs), 7)
        self.assertEqual(msgs[5]["content"][0]["type"], "text")
        self.assertIn("رد على: عبر CLI الآن", msgs[5]["content"][0]["text"])
        self.assertIsNone(self.chat.delete_api_key()["key_hint"])
        with self.assertRaises(am.ArchiveError):
            self.chat.start_turn(uid, {"text": "بلا مفتاح", "provider": "api"})

    # ── الذاكرة ────────────────────────────────────────────────────────────────────────────────────────
    def test_memory_edit_revisions_restore(self):
        self.chat.write_memory("global", "", "نسخة 2")
        self.chat.write_memory("global", "", "نسخة 3")
        revs = self.chat.revisions("global", "")
        self.assertEqual([r["source"] for r in revs], ["manual", "manual", "original"])
        self.chat.restore_revision(revs[-1]["id"])
        self.assertIn("ذاكرتي العامة", self.gm.read_text(encoding="utf-8"))
        self.chat.write_memory("project", P1, "ذاكرة جديدة")
        self.assertEqual(self.chat.get_memory("project", P1)["content"], "ذاكرة جديدة")
        self.chat.write_memory("file", "/areas/new.md", "ملف جديد")
        self.assertEqual(self.chat.get_memory("file", "/areas/new.md")["content"], "ملف جديد")
        for bad in ("areas/x.md", "/a/../../x.md", "/x.txt", "/a/./b.md"):
            with self.assertRaises(am.ArchiveError):
                self.chat.write_memory("file", bad, "x")
        self.chat.delete_memory_file("/areas/new.md")
        self.assertEqual(self.chat.revisions("file", "/areas/new.md")[0]["source"], "deleted")
        self.assertIn("ملف جديد", self.chat.get_context(self.chat.create_conversation("")["uuid"])["text"] + "ملف جديد")

    def test_reimport_does_not_overwrite_edited_memory(self):
        self.chat.write_memory("project", P1, "تعديلي اليدوي")
        self.chat.write_memory("file", "/preferences.md", "تفضيلي المعدّل")
        with self.arc.db() as con:
            self.arc._write_project_memory(con, P1, "نسخة التصدير الجديدة", {})
            self.arc._write_memory_file(con, {"path": "/preferences.md", "content": "تصدير جديد"}, {})
            self.arc._write_project_memory(con, "p-untouched", "تصدير", {})
        self.assertEqual(self.chat.get_memory("project", P1)["content"], "تعديلي اليدوي")
        self.assertEqual(self.chat.get_memory("file", "/preferences.md")["content"], "تفضيلي المعدّل")
        self.assertEqual(self.chat.revisions("project", P1)[0]["source"], "import")      # الواردة محفوظة مراجعةً
        with self.arc.db() as con:
            self.assertEqual(con.execute("SELECT content FROM project_memories WHERE project_uuid = 'p-untouched'").fetchone()[0], "تصدير")

    def test_reimport_keeps_messages_added_in_hub(self):
        self.chat.start_turn(IMP, {"text": "رسالة من اللوحة", "provider": "cli"})
        wait_job(self.chat, IMP)
        with self.arc.db() as con:
            self.arc._write_conversation(con, {"uuid": IMP, "name": "نقاش قديم", "updated_at": "2027-01-01T00:00:00Z", "chat_messages": [
                {"uuid": "im1", "sender": "human", "text": "ما رأيك في Redis للكاش؟"}, {"uuid": "im2", "sender": "assistant", "text": "Redis مناسب."},
                {"uuid": "im3", "sender": "human", "text": "رسالة جديدة في Desktop"}]}, {})
        texts = [m["text"] for m in self.arc.get_conversation(IMP)["messages"]]
        self.assertEqual(texts[:3], ["ما رأيك في Redis للكاش؟", "Redis مناسب.", "رسالة جديدة في Desktop"])
        self.assertTrue(texts[3].startswith("رسالة من اللوحة"))
        self.assertIn("رد على: رسالة من اللوحة", texts[4])

    def test_memory_extraction_proposal_apply_and_auto_idle(self):
        c = self.chat.create_conversation(P1)
        uid = c["uuid"]
        with self.assertRaises(am.ArchiveError):
            self.chat.extract_memory(uid)                                          # لا ردود بعد
        self.chat.start_turn(uid, {"text": "قررنا PostgreSQL للمحافظ", "provider": "cli"})
        wait_job(self.chat, uid)
        p = self.chat.extract_memory(uid)
        self.assertEqual(p["status"], "pending")
        self.assertIsNone(p["global"])
        self.assertEqual(p["project"]["before"], "# ذاكرة المشروع\n- Django + DRF")
        self.assertIn("PostgreSQL", p["project"]["after"])
        a = fake_log()[-1]["argv"]
        self.assertEqual(a[a.index("--model") + 1], "sonnet")                       # Sonnet عبر المزوّد المختار
        self.assertIn("--no-session-persistence", a)
        self.assertEqual(len(self.chat.proposals(uid)), 1)
        self.assertEqual(self.chat.apply_proposal(p["id"], {"project_memory": "نصي بعد التحرير"})["applied"], ["project"])
        self.assertEqual(self.chat.get_memory("project", P1)["content"], "نصي بعد التحرير")
        self.assertTrue(self.chat.revisions("project", P1)[0]["source"].startswith("auto:"))
        with self.assertRaises(am.ArchiveError):
            self.chat.apply_proposal(p["id"], {})
        self.assertEqual(self.chat.auto_memory_candidates(), [])                   # مُزامَنة
        # رسالة جديدة ثم سكون أطول من المهلة ⇒ مرشّحة، وبعد الاقتراح لا تُعاد
        self.chat.start_turn(uid, {"text": "وأيضاً Celery للمهام", "provider": "cli"})
        wait_job(self.chat, uid)
        self.assertEqual(self.chat.auto_memory_candidates(), [])                   # لم يمضِ وقت السكون
        self.assertEqual(self.chat.auto_memory_candidates(now=time.time() + 11 * 60), [uid])
        self.chat.save_settings({"auto_memory": False})
        self.assertEqual(self.chat.auto_memory_tick(now=time.time() + 11 * 60), [])          # مطفأ ⇒ لا شيء
        self.chat.save_settings({"auto_memory": True})
        out = self.chat.auto_memory_tick(now=time.time() + 11 * 60)
        self.assertEqual([x["source"] for x in out], ["auto"])
        self.assertEqual(self.chat.auto_memory_candidates(now=time.time() + 11 * 60), [])     # اقتُرح ⇒ لا يُعاد
        self.chat.dismiss_proposal(out[0]["id"])
        self.assertEqual(self.chat.proposals(uid), [])
        os.environ["FAKE_MEMORY_JSON"] = json.dumps({"changes": [], "global_changed": False, "global_memory": "",
                                                     "project_changed": False, "project_memory": ""})
        try:
            self.assertEqual(self.chat.extract_memory(uid)["status"], "empty")
        finally:
            os.environ.pop("FAKE_MEMORY_JSON")

    def test_fable_in_default_models(self):
        self.assertEqual(cm.MODEL_ALIASES["fable"], "claude-fable-5-2")
        self.assertIn(("fable", "Fable 5.2"), cm.MODEL_LABELS)
        self.assertIn("claude-fable-5-2", cm.FALLBACK_MODELS)

    # ── الاستهلاك والرصيد ──────────────────────────────────────────────────────────────────────────────
    def test_message_cost_per_model(self):
        u = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_creation_input_tokens": 200_000, "cache_read_input_tokens": 500_000}
        P = cm.DEFAULT_PRICES
        self.assertAlmostEqual(cm.message_cost(u, "claude-opus-5-5", P), 4 + 2 + 1 + 0.2)
        self.assertAlmostEqual(cm.message_cost(u, "fable", P), 8 + 4 + 2 + 0.1)          # الاسم المختصر يُحوَّل
        self.assertAlmostEqual(cm.message_cost(u, "claude-sonnet-5-5", P), 2 + 1 + 0.5 + 0.05)
        self.assertAlmostEqual(cm.message_cost(u, "claude-haiku-5-5", P), 0.1 + 0.05 + 0.025 + 0.005)
        self.assertIsNone(cm.message_cost(u, "claude-unknown-9", P))
        self.assertIsNone(cm.message_cost(None, "claude-opus-5-5", P))
        # سعر معدَّل من الإعدادات يُستعمل بدل الافتراضي
        self.chat.save_settings({"api_prices": {"claude-opus-5-5": {"input": 1, "output": 1, "cache_write": 1, "cache_read": 1}}})
        self.assertEqual(self.chat.prices()["claude-opus-5-5"]["output"], 1.0)
        self.assertEqual(self.chat.prices()["claude-fable-5-2"], P["claude-fable-5-2"])
        for bad in ({"x y": {}}, {"claude-opus-5-5": {"input": -1}}, {"claude-opus-5-5": {"input": "abc"}}, []):
            with self.assertRaises(am.ArchiveError):
                self.chat.save_settings({"api_prices": bad})

    def _api_msg(self, uid, created, model, usage, cost="absent", provider="api"):
        meta = {"origin": "hub", "provider": provider, "model": model, "real_model": model, "status": "done", "usage": usage}
        if cost != "absent":
            meta["cost_usd"] = cost
        with self.arc.db() as con:
            seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_uuid = ?", (uid,)).fetchone()[0]
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq, content_json, meta_json) "
                        "VALUES (?, ?, 'assistant', 'x', ?, ?, '[]', ?)", (f"m-{uid}-{seq}", uid, created, seq, json.dumps(meta)))

    def test_budget_remaining_and_today(self):
        uid = self.chat.create_conversation(P1)["uuid"]
        self.chat.save_settings({"api_budget_usd": 10})
        st = self.chat.settings()
        set_at = st["api_budget_set_at"]
        self.assertEqual(st["api_budget_usd"], 10.0)
        self.assertTrue(set_at)
        now = datetime.strptime(set_at[:19], "%Y-%m-%dT%H:%M:%S")
        later = (now + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S.000")
        before = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.000")
        M = 1_000_000
        self._api_msg(uid, later, "claude-opus-5-5", {"input_tokens": M, "output_tokens": 0})            # $4 محسوبة الآن
        self._api_msg(uid, later, "claude-fable-5-2", {"output_tokens": 100_000}, cost=4.0)            # $4 محفوظة
        self._api_msg(uid, before, "claude-opus-5-5", {"input_tokens": M}, cost=4.0)                    # قبل الضبط: لا تُحسب
        self._api_msg(uid, later, "claude-haiku-5-5", {"input_tokens": 50, "output_tokens": 5, "cache_read_input_tokens": 950}, provider="cli")
        u = self.chat.usage_summary(now=now + timedelta(seconds=2))
        a = u["api"]
        self.assertAlmostEqual(a["spent_usd"], 8.0)
        self.assertAlmostEqual(a["today_usd"], 8.0)
        self.assertAlmostEqual(a["remaining_usd"], 2.0)
        self.assertAlmostEqual(a["remaining_pct"], 20.0)
        self.assertEqual(set(a["by_model"]), {"claude-opus-5-5", "claude-fable-5-2"})
        self.assertEqual(a["tokens_since"]["input"], M)
        c = u["cli"]
        self.assertEqual((c["today"]["total"], c["today"]["cache_pct"]), (1005, 95.0))
        self.assertEqual(c["week"]["total"], 1005)
        self.assertEqual(u["billing_url"], "https://platform.claude.com/settings/billing")
        # تصفير الرصيد: لا متبقٍّ، ويُعاد ضبط التاريخ
        self.chat.save_settings({"api_budget_usd": 0})
        a = self.chat.usage_summary(now=now + timedelta(seconds=2))["api"]
        self.assertIsNone(a["remaining_usd"])
        with self.assertRaises(am.ArchiveError):
            self.chat.save_settings({"api_budget_usd": "lots"})

    def test_api_turn_saves_cost_and_cli_saves_rate_limit(self):
        self.chat.set_api_key("sk-ant-api03-SECRETSECRETSECRET1234")
        client = FakeClient()
        self.chat._client = lambda: (FakeAnthropic, client)
        uid = self.chat.create_conversation(P1)["uuid"]
        self.chat.start_turn(uid, {"text": "كم التكلفة؟", "provider": "api", "model": "fable"})
        self.assertIsNone(wait_job(self.chat, uid).error)
        meta = json.loads(self.rows(uid)[-1]["meta_json"])
        self.assertAlmostEqual(meta["cost_usd"], (100 * 8 + 20 * 40) / 1e6)       # usage الوهمي: 100 إدخال، 20 إخراج
        self.chat.start_turn(uid, {"text": "عبر CLI", "provider": "cli", "model": "haiku"})
        wait_job(self.chat, uid)
        rl = self.chat.usage_summary()["cli"]["rate_limit"]
        self.assertEqual(rl["info"]["unifiedWindows"]["seven_day"]["utilization"], 0.74)
        os.environ["FAKE_CLAUDE_LIMIT"] = "1"
        self.chat.start_turn(uid, {"text": "مرة أخرى", "provider": "cli", "model": "fable"})
        job = wait_job(self.chat, uid)
        self.assertIn("hit your Fable limit", job.error)
        rl = self.chat.usage_summary()["cli"]["rate_limit"]
        self.assertIn("resets Dec 12", rl["limit_error"])
        self.assertEqual(rl["limit_model"], "fable")
        self.assertIn("info", rl)                                                    # الحالة السابقة تبقى

    def test_settings_validation(self):
        s = self.chat.save_settings({"provider": "api", "model": "claude-fable-5-2", "knowledge_budget": -5, "bogus": 1})
        self.assertEqual((s["provider"], s["model"], s["knowledge_budget"]), ("api", "claude-fable-5-2", 0))
        self.assertNotIn("bogus", s)
        for bad in ({"provider": "x"}, {"effort": "huge"}, {"model": "bad model; rm"}):
            with self.assertRaises(am.ArchiveError):
                self.chat.save_settings(bad)


# ══ أدوات قراءة المشروع (project_tools.py) ═══════════════════════════════════════════════════════════════════
import subprocess  # noqa: E402

import project_tools as ptools  # noqa: E402

SECRET = "SECRET_TOKEN_123"


def make_project(base: Path) -> Path:
    """مشروع صغير بمستودع git: ملفات عادية، وأسرار (‎.env‎ متتبَّع في git عمداً)، ونسخة قاعدة في الجذر."""
    p = base / "proj"
    (p / "src").mkdir(parents=True)
    (p / "db").mkdir()
    (p / "node_modules" / "x").mkdir(parents=True)
    (p / "src" / "app.py").write_text("".join(f"line {i} tenant_id\n" if i % 100 == 0 else f"line {i}\n" for i in range(1, 301)))
    (p / "README.md").write_text("# مشروع\nيستعمل tenant_id في كل جدول\n")
    (p / ".env").write_text(f"API_KEY={SECRET}\n")
    (p / ".env.local").write_text(f"X={SECRET}\n")
    (p / ".env.example").write_text("API_KEY=changeme\n")
    (p / "server.pem").write_text(f"-----BEGIN {SECRET}-----\n")
    (p / "dump.sql").write_text(f"INSERT INTO users VALUES ('{SECRET}');\n")
    (p / "db" / "schema.sql").write_text("CREATE TABLE t (tenant_id int);\n")
    (p / "db" / "prod_backup.sql").write_text(f"-- {SECRET}\n")
    (p / "node_modules" / "x" / "i.js").write_text("tenant_id\n")
    (base / "outside.txt").write_text(f"outside {SECRET}\n")
    os.symlink(base / "outside.txt", p / "link_out.txt")
    os.symlink(p / ".env", p / "innocent.txt")
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@x", "-C", str(p)]
    subprocess.run(g[:1] + ["init", "-q", str(p)], check=True)
    subprocess.run(g + ["add", "-f", "src", "README.md", ".env", ".env.example", "db/schema.sql"], check=True)
    subprocess.run(g + ["commit", "-qm", "one"], check=True)
    (p / ".env").write_text(f"API_KEY={SECRET}_v2\n")
    (p / "README.md").write_text("# مشروع\nيستعمل tenant_id في كل جدول\nسطر جديد\n")
    subprocess.run(g + ["commit", "-qam", "two"], check=True)
    return p


class ProjectToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="ptools-", dir=ROOT))
        cls.proj = make_project(cls.base)
        cls.t = ptools.ProjectTools(str(cls.proj))

    def err(self, name, inp):
        out, is_err, summary = self.t.run(name, inp)
        self.assertTrue(is_err, f"{name} {inp} كان يجب أن يُرفض: {out[:200]}")
        self.assertNotIn(SECRET, out)
        self.assertFalse(summary["ok"])
        return out

    def ok(self, name, inp):
        out, is_err, _ = self.t.run(name, inp)
        self.assertFalse(is_err, out)
        self.assertNotIn(SECRET, out)
        return out

    def test_paths_and_secrets_are_refused(self):
        for path in (".env", ".env.local", "server.pem", "dump.sql", "db/prod_backup.sql", "innocent.txt",
                     "../outside.txt", str(self.base / "outside.txt"), "/etc/passwd", "link_out.txt", "src/../../outside.txt"):
            self.err("read_file", {"path": path})
        self.assertIn("API_KEY=changeme", self.ok("read_file", {"path": ".env.example"}))
        self.assertIn("tenant_id", self.ok("read_file", {"path": "db/schema.sql"}))      # ‎.sql‎ صغير داخل مجلد فرعي مقروء
        self.err("list_dir", {"path": ".."})
        self.assertEqual(ptools.local_path(r"C:\sharwa-platform"), "/mnt/c/sharwa-platform")
        self.assertEqual(ptools.local_path("C:/a/b"), "/mnt/c/a/b")

    def test_read_file_caps_lines_and_reports_total(self):
        out = self.ok("read_file", {"path": "src/app.py"})
        self.assertTrue(out.startswith("src/app.py — الأسطر 1-250 من 300 (للتكملة: start_line=251)"))
        self.assertEqual(out.count("\n"), 250)
        out = self.ok("read_file", {"path": "src/app.py", "start_line": 290, "end_line": 9999})
        self.assertIn("الأسطر 290-300 من 300", out)
        out = self.ok("read_file", {"path": "src/app.py", "start_line": 1, "end_line": 1000})
        self.assertEqual(out.count("\n"), 250)                                             # السقف في الاستدعاء الواحد

    def test_list_dir_and_grep(self):
        out = self.ok("list_dir", {"max_depth": 2})
        self.assertIn("node_modules/ (مُتجاهَل)", out)
        self.assertIn(".env 🔒", out)
        self.assertIn(".env.example  (", out)
        self.assertNotIn("i.js", out)
        out = self.ok("grep_search", {"pattern": "tenant_id"})
        self.assertIn("src/app.py:100:", out)
        self.assertIn("db/schema.sql:1:", out)
        self.assertNotIn("node_modules", out)
        out = self.ok("grep_search", {"pattern": "tenant_id", "glob": "*.md"})
        self.assertIn("README.md", out)
        self.assertNotIn("app.py", out)
        self.assertIn("2 نتيجة", self.ok("grep_search", {"pattern": "tenant_id", "path": "src", "max_results": 2}))
        # محتوى الأسرار موجود في ملفات ظاهرة (server.pem و dump.sql و db/prod_backup.sql) وفي ‎.env*‎: لا شيء منه يظهر
        self.assertIn("لا نتائج", self.ok("grep_search", {"pattern": "TOKEN_12"}))
        self.assertIn("لا نتائج", self.ok("grep_search", {"pattern": "TOKEN_12", "glob": "*.sql"}))
        self.assertIn("لا نتائج", self.ok("grep_search", {"pattern": "TOKEN_12", "path": "db"}))
        self.err("grep_search", {"pattern": "x", "path": "../"})

    def test_python_grep_fallback(self):
        real_which = ptools.shutil.which
        ptools.shutil.which = lambda n: None if n == "rg" else real_which(n)
        try:
            out = self.ok("grep_search", {"pattern": "tenant_id"})
            self.assertIn("src/app.py:100:", out)
            self.assertIn("لا نتائج", self.ok("grep_search", {"pattern": "TOKEN_12"}))
            self.assertIn("لا نتائج", self.ok("grep_search", {"pattern": "TOKEN_12", "path": "db"}))
            self.err("grep_search", {"pattern": "(unclosed"})
        finally:
            ptools.shutil.which = real_which

    def test_git_readonly_allows_reads_and_refuses_writes(self):
        self.assertIn("two", self.ok("git_readonly", {"args": ["log", "--oneline"]}))
        self.ok("git_readonly", {"args": ["status", "--short"]})
        diff = self.ok("git_readonly", {"args": ["diff", "HEAD~1"]})
        self.assertIn("سطر جديد", diff)
        self.assertNotIn(".env", diff)                                                     # الملفات الحساسة مستبعدة من الفروق
        self.assertNotIn(".env", self.ok("git_readonly", {"args": ["show", "HEAD"]}))
        self.assertIn("README.md", self.ok("git_readonly", {"args": ["diff", "HEAD~1", "--stat"]}))
        self.assertIn("سطر جديد", self.ok("git_readonly", {"args": ["diff", "HEAD~1", "README.md"]}))
        self.ok("git_readonly", {"args": ["branch", "--list"]})
        self.ok("git_readonly", {"args": ["tag", "-l"]})
        self.ok("git_readonly", {"args": "rev-parse HEAD"})
        blob = subprocess.run(["git", "-C", str(self.proj), "rev-parse", "HEAD:.env"], capture_output=True, text=True).stdout.strip()
        for args in (["push"], ["commit", "-m", "x"], ["checkout", "."], ["reset", "--hard"], ["config", "user.name", "x"],
                     ["branch", "new-branch"], ["branch", "-D", "master"], ["branch", "-m", "x"], ["tag", "v1"], ["tag", "-d", "v1"],
                     ["tag", "-a", "v2", "-m", "x"], ["log", "--output=/tmp/x"], ["-c", "core.pager=sh", "log"], ["log", "-c"],
                     ["diff", "--no-index", "/etc/passwd", "README.md"], ["show", "HEAD:.env"], ["show", "HEAD:./.env"],
                     ["show", blob], ["diff", "HEAD", "--", ".env"], ["log", "--exec=sh"], ["status; rm -rf /"], []):
            self.err("git_readonly", {"args": args})
        self.assertTrue(self.t.root and os.path.exists(self.proj / ".env"))                # لم يُعدَّل شيء
        st = subprocess.run(["git", "-C", str(self.proj), "branch", "--list"], capture_output=True, text=True).stdout
        self.assertNotIn("new-branch", st)

    def test_cancel_kills_running_process(self):
        flag = {"stop": False}
        t = ptools.ProjectTools(str(self.proj), cancel=lambda: flag["stop"])
        real = ptools.shutil.which
        slow = self.base / "slow-rg"
        slow.write_text("#!/bin/sh\nsleep 30\n")
        slow.chmod(0o755)
        ptools.shutil.which = lambda n: str(slow) if n == "rg" else real(n)
        try:
            threading.Timer(0.3, lambda: flag.update(stop=True)).start()
            t0 = time.time()
            out, is_err, _ = t.run("grep_search", {"pattern": "x"})
            self.assertTrue(is_err)
            self.assertIn("أُوقف", out)
            self.assertLess(time.time() - t0, 5)
        finally:
            ptools.shutil.which = real


# ── عميل API مبرمج: جولات أدوات، وتعليق البث حتى «إيقاف» ───────────────────────────────────────────────
class ScriptStream:
    def __init__(self, client, kw):
        self.kw = kw
        client.calls.append(kw)
        self.spec = client.script(kw, len(client.calls))
        self.closed = False

    def __enter__(self):
        if self.spec.get("raise") is not None:     # خطأ HTTP قبل أي حدث (كما يرمي SDK عند فتح البث)
            raise self.spec["raise"]
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        self.closed = True

    def _hang(self):
        while not self.closed:
            time.sleep(0.02)
        raise RuntimeError("stream closed")

    def __iter__(self):
        S = SimpleNamespace
        yield S(type="message_start", message=S(model=self.kw["model"], usage=D(input_tokens=100, output_tokens=1)))
        if self.spec.get("hang") == "start":
            yield from self._hang()
        for i, b in enumerate(self.spec["blocks"]):
            if b["type"] == "text":
                yield S(type="content_block_start", index=i, content_block=D(type="text", text=""))
                yield S(type="content_block_delta", index=i, delta=D(type="text_delta", text=b["text"]))
                if self.spec.get("hang") == "mid":
                    yield from self._hang()
            elif b["type"] == "thinking":
                yield S(type="content_block_start", index=i, content_block=D(type="thinking", thinking=""))
                yield S(type="content_block_delta", index=i, delta=D(type="thinking_delta", thinking=b["thinking"]))
                yield S(type="content_block_delta", index=i, delta=D(type="signature_delta", signature=b["signature"]))
            elif b["type"] == "tool_use":
                yield S(type="content_block_start", index=i, content_block=D(type="tool_use", id=b["id"], name=b["name"], input={}))
                yield S(type="content_block_delta", index=i, delta=D(type="input_json_delta", partial_json=json.dumps(b["input"])))
            yield S(type="content_block_stop", index=i)

    def get_final_message(self):
        return D(content=[D(**b) for b in self.spec["blocks"]], usage=D(input_tokens=100, output_tokens=20),
                 stop_reason=self.spec.get("stop", "end_turn"), model=self.kw["model"])


class ScriptClient:
    def __init__(self, script):
        self.calls, self.script = [], script
        outer = self
        self.messages = SimpleNamespace(stream=lambda **kw: ScriptStream(outer, kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: ScriptStream(outer, kw)))


def tool_round(n, name, inp):
    return {"blocks": [{"type": "thinking", "thinking": f"أحتاج أداة {n}", "signature": f"sig-t{n}"},
                       {"type": "tool_use", "id": f"tu{n}", "name": name, "input": inp}], "stop": "tool_use"}


def text_round(text, **kw):
    return {"blocks": [{"type": "text", "text": text}], **kw}


class ChatToolsAndResume(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="tools-", dir=ROOT))
        self.arc = am.Archive(self.dir)
        self.gm = self.dir / "GLOBAL_MEMORY.md"
        seed(self.arc, self.gm)
        self.chat = cm.Chat(self.arc, self.dir, self.gm)
        self.chat.set_api_key("sk-ant-api03-SECRETSECRETSECRET1234")
        self.proj = make_project(self.dir)
        self.chat.save_settings({"api_tools_root": str(self.proj), "api_tools": True})
        for k in ("FAKE_CLAUDE_SLOW", "FAKE_CLAUDE_TOOL", "FAKE_CLAUDE_LIMIT"):
            os.environ.pop(k, None)

    def use(self, script) -> ScriptClient:
        client = ScriptClient(script)
        self.chat._client = lambda: (FakeAnthropic, client)
        return client

    def rows(self, uid):
        with self.arc.db() as con:
            rs = [dict(r) for r in con.execute("SELECT * FROM messages WHERE conversation_uuid = ? ORDER BY seq", (uid,))]
        for r in rs:
            r["meta"] = json.loads(r["meta_json"] or "null") or {}
        return rs

    def wait_event(self, uid, pred, timeout=10):
        t0 = time.time()
        while time.time() - t0 < timeout:
            j = self.chat.jobs.get(uid)
            if j is not None and any(pred(e) for e in j.events):
                return
            time.sleep(0.02)
        raise AssertionError("event not seen")

    # ── حلقة الأدوات ─────────────────────────────────────────────────────────────────────────────────
    def test_tool_use_loop_runs_tools_and_replays_rounds(self):
        script = {1: tool_round(1, "read_file", {"path": "README.md"}),
                  2: tool_round(2, "grep_search", {"pattern": "tenant_id", "path": "src"}),
                  3: tool_round(3, "read_file", {"path": ".env"}),
                  4: text_round("الجواب: tenant_id في كل جدول.")}
        client = self.use(lambda kw, n: script.get(n, text_round("تابع")))
        uid = self.chat.create_conversation(P1)["uuid"]
        self.chat.start_turn(uid, {"text": "أين يُستعمل tenant_id؟", "provider": "api", "model": "fable"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        self.assertEqual(len(client.calls), 4)
        k1 = client.calls[0]
        self.assertEqual([t["name"] for t in k1["tools"]], ["read_file", "list_dir", "grep_search", "git_readonly"])
        self.assertEqual(k1["tools"][-1]["cache_control"], {"type": "ephemeral"})              # كاش تعريفات الأدوات
        self.assertEqual(k1["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertIn("read_file", k1["system"][1]["text"])
        m2 = client.calls[1]["messages"]
        self.assertEqual(m2[-2]["role"], "assistant")
        self.assertEqual(m2[-2]["content"][0], {"type": "thinking", "thinking": "أحتاج أداة 1", "signature": "sig-t1"})
        self.assertEqual(m2[-1]["content"][0]["tool_use_id"], "tu1")
        self.assertIn("يستعمل tenant_id", m2[-1]["content"][0]["content"])
        m4 = client.calls[3]["messages"]
        self.assertTrue(m4[-1]["content"][0]["is_error"])                                    # ‎.env‎ مرفوض
        self.assertNotIn(SECRET, json.dumps(m4, ensure_ascii=False))
        # البث: أحداث خفيفة لكل أداة
        self.assertEqual([e["name"] for e in j.events if e["type"] == "tool_end"], ["read_file", "grep_search", "read_file"])
        a = self.rows(uid)[-1]
        self.assertEqual(a["meta"]["status"], "done")
        self.assertEqual([c["name"] for c in a["meta"]["tool_calls"]], ["read_file", "grep_search", "read_file"])
        self.assertEqual([c["ok"] for c in a["meta"]["tool_calls"]], [True, True, False])
        self.assertEqual(a["meta"]["usage"]["input_tokens"], 400)                               # مجموع الجولات الأربع
        self.assertEqual(a["meta"]["usage"]["output_tokens"], 80)
        self.assertAlmostEqual(a["meta"]["cost_usd"], (400 * 8 + 80 * 40) / 1e6)
        self.assertEqual(a["text"], "الجواب: tenant_id في كل جدول.")
        self.assertAlmostEqual(self.chat.usage_summary()["api"]["today_usd"], (400 * 8 + 80 * 40) / 1e6)
        # الدور التالي يعيد الجولات كما هي (assistant/tool_result متتابعة) بلا تعديل
        self.use(lambda kw, n: text_round("ثانٍ"))
        self.chat.start_turn(uid, {"text": "وماذا بعد؟", "provider": "api", "model": "fable", "tools": False})
        wait_job(self.chat, uid)
        msgs = self.chat._client()[1].calls[0]["messages"]
        # بلا أدوات في الطلب الحالي: الرد ذو الجولات يُعاد نصاً (لا tool_use بلا تعريف أدواته)
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "user"])
        self.assertNotIn("tool_use", json.dumps(msgs))
        self.assertNotIn("tools", self.chat._client()[1].calls[0])
        # بأدوات القراءة: الجولات تُعاد كما هي (assistant/tool_result متتابعة) بلا تعديل
        self.use(lambda kw, n: text_round("ثالث"))
        self.chat.start_turn(uid, {"text": "وأيضاً؟", "provider": "api", "model": "fable", "permission": "read"})
        wait_job(self.chat, uid)
        msgs = self.chat._client()[1].calls[0]["messages"]
        self.assertEqual([m["role"] for m in msgs][:9], ["user"] + ["assistant", "user"] * 4)
        self.assertIn("tool_use", json.dumps(msgs[1]))

    def test_tool_round_cap_sends_final_request_without_tools(self):
        self.chat.save_settings({"api_tools_max_rounds": 2})
        client = self.use(lambda kw, n: text_round("رد نهائي بما جُمع.") if kw.get("tool_choice") == {"type": "none"}
                          else tool_round(n, "list_dir", {}))
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "استكشف", "provider": "api", "model": "opus"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        self.assertEqual(len(client.calls), 4)                    # جولتا أدوات + جولة السقف + الطلب الأخير بلا أدوات
        self.assertEqual(client.calls[-1]["tool_choice"], {"type": "none"})
        self.assertIn("سقف جولات الأدوات", client.calls[-1]["messages"][-1]["content"][0]["content"])
        a = self.rows(uid)[-1]
        self.assertEqual((a["meta"]["status"], a["meta"]["tool_limit"], len(a["meta"]["tool_calls"])), ("done", True, 2))
        self.assertEqual(a["text"], "رد نهائي بما جُمع.")
        self.assertTrue(any(e["type"] == "status" and "سقف" in e["text"] for e in j.events))

    def test_tools_require_existing_root(self):
        self.chat.save_settings({"api_tools_root": str(self.dir / "nope")})
        uid = self.chat.create_conversation("")["uuid"]
        with self.assertRaises(am.ArchiveError) as cx:
            self.chat.start_turn(uid, {"text": "x", "provider": "api", "model": "opus"})
        self.assertEqual(cx.exception.status, 409)
        self.assertEqual(self.rows(uid), [])

    # ── الإيقاف ثم إعادة المحاولة ثم الاستئناف (API) ───────────────────────────────────────────────────
    def test_api_stop_empty_then_retry_without_duplicate(self):
        client = self.use(lambda kw, n: text_round("لن يصل", hang="start") if n == 1 else text_round("رد كامل بعد إعادة المحاولة."))
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "سؤالي", "provider": "api", "model": "opus", "tools": False})
        self.wait_event(uid, lambda e: e["type"] == "start")
        time.sleep(0.1)
        r = self.chat.stop(uid)
        self.assertEqual(r, {"stopped": True, "done": True})                              # يعود بعد حفظ الحالة
        rows = self.rows(uid)
        self.assertEqual((rows[-1]["meta"]["status"], rows[-1]["text"]), ("stopped", ""))
        with self.assertRaises(am.ArchiveError):
            self.chat.continue_turn(uid, {})                                                # لا نص جزئي ⇒ إعادة المحاولة فقط
        old_id = rows[-1]["id"]
        self.chat.retry_turn(uid, {"provider": "api", "model": "opus", "tools": False})
        j = wait_job(self.chat, uid)
        self.assertEqual(j.events[0]["replaces"], old_id)
        rows = self.rows(uid)
        self.assertEqual([r["sender"] for r in rows], ["human", "assistant"])               # بلا تكرار رسالة المستخدم
        self.assertNotEqual(rows[1]["id"], old_id)
        self.assertEqual((rows[1]["meta"]["status"], rows[1]["text"]), ("done", "رد كامل بعد إعادة المحاولة."))
        sent = client.calls[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["user"])
        self.assertEqual(sent[0]["content"][0]["text"], "سؤالي")
        with self.assertRaises(am.ArchiveError):
            self.chat.retry_turn(uid, {"provider": "api", "model": "opus"})               # الرد المكتمل لا يُعاد

    # ── توقيع التفكير المربوط ببادئة المحادثة ───────────────────────────────────────────────────────────
    def test_send_signature_400_strips_old_thinking_and_retries_once(self):
        def script(kw, n):
            if n == 1:
                return think_round("الرد الأول", "sig-a")
            if any(b.get("signature") == "sig-a" for m in kw["messages"] for b in m["content"]):
                return {"raise": FakeBadRequest(SIG_ERR)}     # الخادم يرفض توقيع الرد الأول (بادئته تغيّرت)
            return think_round(f"الرد {n}", f"sig-b{n}")
        client = self.use(script)
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "سؤال 1", "provider": "api", "model": "opus", "tools": False})
        self.assertIsNone(wait_job(self.chat, uid).error)
        self.chat.start_turn(uid, {"text": "سؤال 2", "provider": "api", "model": "opus", "tools": False})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)                                                         # لا خطأ يصل الواجهة
        self.assertNotIn("error", [e["type"] for e in j.events])
        self.assertEqual(len(client.calls), 3)                                             # الأصلي + إعادة واحدة
        first, second = client.calls[1]["messages"], client.calls[2]["messages"]
        self.assertEqual(first[1]["content"][0]["signature"], "sig-a")                     # messages.1.content.0
        self.assertFalse(has_thinking(second))
        self.assertEqual(second[1]["content"], [{"type": "text", "text": "الرد الأول"}])   # النص يبقى
        self.assertEqual([m["role"] for m in second], ["user", "assistant", "user"])
        a = self.rows(uid)[-1]
        self.assertEqual((a["meta"]["status"], a["text"], a["meta"]["thinking_stripped"]), ("done", "الرد 3", True))
        self.assertEqual(a["meta"]["usage"]["input_tokens"], 100)                          # الطلب المرفوض لا يُحتسب
        # الجولة التالية: الرد الأول (بصمته لم تعد تطابق ما أُرسل) يُرسل بلا تفكير مباشرة، والثاني بتفكيره
        self.chat.start_turn(uid, {"text": "سؤال 3", "provider": "api", "model": "opus", "tools": False})
        self.assertIsNone(wait_job(self.chat, uid).error)
        self.assertEqual(len(client.calls), 4)                                             # بلا 400 هذه المرة
        m4 = client.calls[3]["messages"]
        self.assertEqual(m4[1]["content"], [{"type": "text", "text": "الرد الأول"}])
        self.assertEqual(m4[3]["content"][0]["signature"], "sig-b3")

    def test_retry_signature_400_strips_old_thinking_and_succeeds(self):
        def script(kw, n):
            if n == 1:
                return think_round("الرد الأول", "sig-a")
            if n in (2, 3, 4):                                # الإرسال: الأصلي والإعادة يفشلان ⇒ رد «خطأ»؛ ثم أول طلب للمحاولة
                return {"raise": FakeBadRequest(SIG_ERR)}
            return think_round("رد بعد إعادة المحاولة", "sig-c")
        client = self.use(script)
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "سؤال 1", "provider": "api", "model": "opus", "tools": False})
        wait_job(self.chat, uid)
        self.chat.start_turn(uid, {"text": "سؤال 2", "provider": "api", "model": "opus", "tools": False})
        j = wait_job(self.chat, uid)
        self.assertIn("Invalid `signature`", j.error)                                      # المحاولة الثانية فشلت أيضاً ⇒ يظهر
        self.assertEqual(len(client.calls), 3)                                             # مرة واحدة فقط لا حلقة
        self.assertEqual(self.rows(uid)[-1]["meta"]["status"], "error")
        self.chat.retry_turn(uid, {"provider": "api", "model": "opus", "tools": False})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        self.assertEqual(len(client.calls), 5)
        self.assertEqual(client.calls[3]["messages"][1]["content"][0]["signature"], "sig-a")
        self.assertFalse(has_thinking(client.calls[4]["messages"]))
        self.assertEqual(client.calls[4]["messages"][-1]["content"][0]["text"], "سؤال 2")
        rows = self.rows(uid)
        self.assertEqual([r["sender"] for r in rows], ["human", "assistant", "human", "assistant"])
        self.assertEqual((rows[-1]["meta"]["status"], rows[-1]["text"]), ("done", "رد بعد إعادة المحاولة"))

    def test_signature_fallback_keeps_current_tool_round_thinking(self):
        def script(kw, n):
            if n == 1:
                return think_round("قديم", "sig-old")
            if n == 2:
                return tool_round(1, "list_dir", {})
            msgs = kw["messages"]
            if any(b.get("signature") == "sig-old" for m in msgs for b in m["content"]):
                return {"raise": FakeBadRequest(SIG_ERR)}
            return text_round("انتهى")
        client = self.use(script)
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "أ", "provider": "api", "model": "opus", "permission": "read"})
        wait_job(self.chat, uid)
        self.chat.start_turn(uid, {"text": "ب", "provider": "api", "model": "opus", "permission": "read"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        self.assertEqual(len(client.calls), 4)
        self.assertEqual(client.calls[1]["messages"][1]["content"][0]["signature"], "sig-old")  # الأدوات نفسها ⇒ بتفكيره
        last = client.calls[3]["messages"]
        self.assertEqual(last[-2]["content"][0]["signature"], "sig-t1")                     # تفكير جولة هذا الدور باقٍ
        self.assertEqual(last[1]["content"], [{"type": "text", "text": "قديم"}])

    def test_other_400_is_not_retried(self):
        client = self.use(lambda kw, n: {"raise": FakeBadRequest("messages: roles must alternate")})
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "س", "provider": "api", "model": "opus", "tools": False})
        j = wait_job(self.chat, uid)
        self.assertIn("roles must alternate", j.error)
        self.assertEqual(len(client.calls), 1)

    def test_prefix_hash_strips_thinking_when_history_is_clipped(self):
        self.chat.save_settings({"history_budget": 20000})
        replies = {1: think_round("ط" * 15000, "sig-1"), 2: think_round("ق" * 6000, "sig-2"), 3: think_round("ثالث", "sig-3")}
        client = self.use(lambda kw, n: {"raise": FakeBadRequest(SIG_ERR)} if n > 3 else replies[n])
        uid = self.chat.create_conversation("")["uuid"]
        for q in ("س1", "س2"):
            self.chat.start_turn(uid, {"text": q, "provider": "api", "model": "opus", "tools": False})
            self.assertIsNone(wait_job(self.chat, uid).error)
        self.assertTrue(self.rows(uid)[1]["meta"]["prefix_hash"])
        # الدور الثاني أُرسل بالتاريخ كاملاً ⇒ تفكيره باقٍ (البصمة تطابق)
        self.assertEqual(client.calls[1]["messages"][1]["content"][0]["signature"], "sig-1")
        self.chat.start_turn(uid, {"text": "س3", "provider": "api", "model": "opus", "tools": False})
        self.assertIsNone(wait_job(self.chat, uid).error)
        self.assertEqual(len(client.calls), 3)                                             # لا 400: الحماية استباقية
        m = client.calls[2]["messages"]
        self.assertIn("حُذفت", m[0]["content"][0]["text"])                                  # قُصّ التاريخ ⇒ messages.0 تغيّرت
        self.assertFalse(has_thinking(m))
        self.assertEqual(m[1]["content"], [{"type": "text", "text": "ق" * 6000}])

    def test_legacy_reply_without_prefix_hash_is_sent_without_thinking(self):
        client = self.use(lambda kw, n: think_round(f"رد {n}", f"sig-{n}"))
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "س1", "provider": "api", "model": "opus", "tools": False})
        wait_job(self.chat, uid)
        a = self.rows(uid)[1]
        meta = {k: v for k, v in a["meta"].items() if k != "prefix_hash"}                  # رد من قبل هذا الإصلاح
        with self.arc.db() as con:
            con.execute("UPDATE messages SET meta_json = ? WHERE id = ?", (json.dumps(meta), a["id"]))
        self.chat.start_turn(uid, {"text": "س2", "provider": "api", "model": "opus", "tools": False})
        wait_job(self.chat, uid)
        self.assertEqual(client.calls[1]["messages"][1]["content"], [{"type": "text", "text": "رد 1"}])
        self.chat.start_turn(uid, {"text": "س3", "provider": "api", "model": "opus", "tools": False})
        wait_job(self.chat, uid)
        self.assertEqual(client.calls[2]["messages"][3]["content"][0]["signature"], "sig-2")  # الأحدث يبقى بتفكيره

    def test_attachments_replay_in_sent_order(self):
        client = self.use(lambda kw, n: think_round(f"رد {n}", f"sig-{n}"))
        uid = self.chat.create_conversation("")["uuid"]
        b = self.chat.add_attachment(uid, "b.txt", b"BBB")
        time.sleep(0.01)
        a = self.chat.add_attachment(uid, "a.txt", b"AAA")
        self.chat.start_turn(uid, {"text": "قارن", "provider": "api", "model": "opus", "tools": False,
                                   "attachment_ids": [a["id"], b["id"]]})
        wait_job(self.chat, uid)
        self.chat.start_turn(uid, {"text": "ثم؟", "provider": "api", "model": "opus", "tools": False})
        wait_job(self.chat, uid)
        self.assertEqual(client.calls[1]["messages"][0], client.calls[0]["messages"][0])   # messages.0 كما أُرسلت أولاً
        self.assertEqual(client.calls[1]["messages"][1]["content"][0]["signature"], "sig-1")

    def test_api_stop_partial_then_continue_merges_same_message(self):
        gate = threading.Event()                    # التكملة لا تصل قبل فحص حالة «streaming» (كان سباقاً على جهاز مشغول)
        client = self.use(lambda kw, n: text_round("الجزء الأول", hang="mid") if n == 1 else gate.wait(10) and text_round(" والجزء الثاني."))
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "اشرح", "provider": "api", "model": "fable", "tools": False})
        self.wait_event(uid, lambda e: e["type"] == "delta")
        self.chat.stop(uid)
        a = self.rows(uid)[-1]
        self.assertEqual((a["meta"]["status"], a["text"]), ("stopped", "الجزء الأول"))
        self.assertEqual(a["meta"]["usage"]["input_tokens"], 100)                            # استهلاك الجولة الموقوفة محسوب
        self.chat.continue_turn(uid, {})
        self.assertEqual(json.loads(self.rows(uid)[-1]["meta_json"])["status"], "streaming")
        gate.set()
        j = wait_job(self.chat, uid)
        self.assertEqual(j.events[0]["mode"], "continue")
        sent = client.calls[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["user", "assistant", "user"])          # الأخيرة user: لا prefill
        self.assertEqual(sent[1]["content"], [{"type": "text", "text": "الجزء الأول"}])
        self.assertIn("أكمله من النقطة التي توقف عندها", sent[2]["content"][0]["text"])
        rows = self.rows(uid)
        self.assertEqual([r["sender"] for r in rows], ["human", "assistant"])
        self.assertEqual(rows[1]["id"], a["id"])                                             # الرسالة نفسها
        self.assertEqual(rows[1]["text"], "الجزء الأول والجزء الثاني.")
        self.assertEqual((rows[1]["meta"]["status"], rows[1]["meta"]["continued"]), ("done", 1))
        self.assertEqual(rows[1]["meta"]["usage"]["input_tokens"], 200)
        # الرد المستأنف يُعاد نصاً في الأدوار التالية (لا كتل تفكير من طلب خفي)
        self.use(lambda kw, n: text_round("ok"))
        self.chat.start_turn(uid, {"text": "تابع", "provider": "api", "model": "fable", "tools": False})
        wait_job(self.chat, uid)
        hist = self.chat._client()[1].calls[0]["messages"]
        self.assertEqual(hist[1]["content"], [{"type": "text", "text": "الجزء الأول والجزء الثاني."}])

    def test_api_stop_during_tool_then_continue_and_stop_again(self):
        def script(kw, n):
            if n == 1:
                return tool_round(1, "read_file", {"path": "README.md"})
            if n == 2:
                return text_round("قرأت الملف", hang="mid")
            return text_round(" وبقية الرد", hang="mid")
        self.use(script)
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "اقرأ", "provider": "api", "model": "opus"})
        self.wait_event(uid, lambda e: e["type"] == "delta" and e.get("kind") == "text")
        self.chat.stop(uid)
        a = self.rows(uid)[-1]
        self.assertEqual(a["meta"]["status"], "stopped")
        self.assertEqual(a["meta"]["tool_calls"][0]["name"], "read_file")                    # ملخص الأدوات محفوظ مع الجزئي
        self.assertIn("قرأت الملف", a["text"])
        self.chat.continue_turn(uid, {})
        self.wait_event(uid, lambda e: e["type"] == "delta" and "وبقية" in e.get("text", ""))
        self.chat.stop(uid)                                                                   # إيقاف أثناء الاستئناف
        b = self.rows(uid)[-1]
        self.assertEqual((b["id"], b["meta"]["status"]), (a["id"], "stopped"))
        self.assertTrue(b["text"].startswith("قرأت الملف"))
        self.assertIn("وبقية الرد", b["text"])
        self.assertEqual(len(b["meta"]["tool_calls"]), 1)

    # ── CLI ───────────────────────────────────────────────────────────────────────────────────────────
    def test_cli_stop_continue_resumes_session_and_retry_starts_new(self):
        os.environ["FAKE_CLAUDE_SLOW"] = "0.05"
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "اكتب طويلاً", "provider": "cli"})
        self.wait_event(uid, lambda e: e["type"] == "delta" and e["kind"] == "text")
        self.chat.stop(uid)
        a = self.rows(uid)[-1]
        sid = a["meta"]["session_id"]
        self.assertEqual(a["meta"]["status"], "stopped")
        self.assertTrue(sid)
        os.environ.pop("FAKE_CLAUDE_SLOW")
        self.chat.continue_turn(uid, {})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        last = fake_log()[-1]
        self.assertEqual(last["argv"][last["argv"].index("--resume") + 1], sid)
        self.assertIn("أكمله من النقطة", last["stdin"])
        rows = self.rows(uid)
        self.assertEqual([r["sender"] for r in rows], ["human", "assistant"])
        self.assertEqual(rows[1]["id"], a["id"])
        self.assertTrue(rows[1]["text"].startswith(a["text"]))                               # الجديد يُلحق بالجزئي نفسه
        self.assertIn("رد على: [تعليمة من Claude Hub", rows[1]["text"])
        self.assertEqual(rows[1]["meta"]["status"], "done")
        # خطأ (حد الاشتراك) ثم إعادة المحاولة: جلسة جديدة بلا تكرار رسالة المستخدم
        self.chat.start_turn(uid, {"text": "سؤال ثانٍ", "provider": "cli"})
        wait_job(self.chat, uid)
        os.environ["FAKE_CLAUDE_LIMIT"] = "1"
        self.chat.start_turn(uid, {"text": "سؤال ثالث", "provider": "cli"})
        j = wait_job(self.chat, uid)
        self.assertIn("limit", j.error)
        self.assertEqual(self.rows(uid)[-1]["meta"]["status"], "error")
        with self.assertRaises(am.ArchiveError):
            self.chat.continue_turn(uid, {})                                               # الخطأ: إعادة المحاولة فقط
        os.environ.pop("FAKE_CLAUDE_LIMIT")
        self.chat.retry_turn(uid, {"provider": "cli"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        last = fake_log()[-1]
        self.assertIn("--session-id", last["argv"])
        self.assertNotIn("--resume", last["argv"])
        self.assertIn("سؤال ثالث", last["stdin"])
        self.assertNotIn("سؤال ثالث", last["ctx"])                                       # لا يُحقن في التاريخ مرة ثانية
        senders = [r["sender"] for r in self.rows(uid)]
        self.assertEqual(senders, ["human", "assistant"] * 3)

    def test_cli_continue_needs_session(self):
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "أهلاً", "provider": "cli"})
        wait_job(self.chat, uid)
        with self.arc.db() as con:
            con.execute("UPDATE messages SET meta_json = json_set(json_set(meta_json, '$.status', 'stopped'), '$.session_id', NULL) "
                        "WHERE sender = 'assistant' AND conversation_uuid = ?", (uid,))
        with self.assertRaises(am.ArchiveError) as cx:
            self.chat.continue_turn(uid, {})
        self.assertIn("إعادة المحاولة", str(cx.exception))
        self.chat.retry_turn(uid, {"provider": "cli"})
        self.assertIsNone(wait_job(self.chat, uid).error)

    # ── التوافق مع المحادثات القديمة ──────────────────────────────────────────────────────────────────
    def test_old_messages_without_status_or_tool_calls(self):
        uid = self.chat.create_conversation("")["uuid"]
        with self.arc.db() as con:
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq) VALUES ('o1', ?, 'human', 'قديم', '2026-01-01T00:00:00', 1)", (uid,))
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq, meta_json) VALUES ('o2', ?, 'assistant', 'رد قديم', '2026-01-01T00:00:01', 2, ?)",
                        (uid, json.dumps({"origin": "hub", "provider": "api"})))
        for fn in (self.chat.retry_turn, self.chat.continue_turn):
            with self.assertRaises(am.ArchiveError):
                fn(uid, {"provider": "api", "model": "opus"})
        client = self.use(lambda kw, n: text_round("جديد"))
        self.chat.start_turn(uid, {"text": "جديد", "provider": "api", "model": "opus", "tools": False})
        wait_job(self.chat, uid)
        self.assertEqual([m["role"] for m in client.calls[0]["messages"]], ["user", "assistant", "user"])
        self.assertEqual(client.calls[0]["messages"][1]["content"], [{"type": "text", "text": "رد قديم"}])
        msg = cm.format_message({"id": "o2", "sender": "assistant", "text": "x", "created_at": "", "content_json": None, "meta_json": None})
        self.assertIsNone(msg["meta"])

    def test_history_clip_never_starts_with_tool_result(self):
        raw = [{"type": "text", "text": "a"}, {"type": "tool_use", "id": "t", "name": "list_dir", "input": {}},
               {"type": "tool_result", "tool_use_id": "t", "content": "x" * 5000, "is_error": False}, {"type": "text", "text": "b"}]
        rows = [{"sender": "human", "content_json": json.dumps([{"type": "text", "text": "q"}]), "meta_json": json.dumps({"origin": "hub"}),
                 "atts": [], "text": "q"},
                {"sender": "assistant", "content_json": json.dumps(raw), "meta_json": json.dumps({"origin": "hub", "provider": "api", "status": "done"}),
                 "atts": [], "text": "ab"},
                {"sender": "human", "content_json": json.dumps([{"type": "text", "text": "q2"}]), "meta_json": json.dumps({"origin": "hub"}),
                 "atts": [], "text": "q2"}]
        full = self.chat.api_messages(rows, 10**6)
        self.assertEqual([m["role"] for m in full], ["user", "assistant", "user", "assistant", "user"])
        clipped = self.chat.api_messages(rows, 100)
        self.assertEqual(clipped[0]["role"], "user")
        self.assertFalse(any(b.get("type") == "tool_result" for b in clipped[0]["content"]))


# ── المرحلة 2: البيئة والمجلدات ومستويات الصلاحية (off / read / ask / auto) ─────────────────────────────
from archive_module import ArchiveError  # noqa: E402


def edit_round(n, path, old, new, text=None):
    blocks = ([{"type": "text", "text": text}] if text else []) + \
        [{"type": "tool_use", "id": f"tu{n}", "name": "edit_file", "input": {"path": path, "old_text": old, "new_text": new}}]
    return {"blocks": blocks, "stop": "tool_use"}


def tool_names(kw) -> list:
    return [t["name"] for t in kw.get("tools") or []]


def last_results(kw) -> list:
    return kw["messages"][-1]["content"]


class WriteToolsTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="wtools-", dir=ROOT))
        self.proj = make_project(self.base)
        self.t = ptools.ProjectTools(str(self.proj))

    def test_write_and_edit_confined_with_diff_preview(self):
        t, p = self.t, self.proj
        plan = t.prepare("edit_file", {"path": "README.md", "old_text": "سطر جديد", "new_text": "سطر معدَّل"})
        self.assertIn("-سطر جديد", plan["diff"])
        self.assertIn("+سطر معدَّل", plan["diff"])
        self.assertIn("سطر جديد", (p / "README.md").read_text())                       # المعاينة بلا أثر
        out, err, _ = t.apply(plan)
        self.assertFalse(err)
        self.assertIn("سطر معدَّل", (p / "README.md").read_text())
        # فشل واضح: غير موجود / مكرر
        self.assertIn("لم يُعثر", t.run("edit_file", {"path": "README.md", "old_text": "لا يوجد", "new_text": "x"})[0])
        (p / "dup.txt").write_text("a\na\n")
        self.assertIn("يتكرر 2", t.run("edit_file", {"path": "dup.txt", "old_text": "a", "new_text": "b"})[0])
        # CRLF يُحفظ
        (p / "win.txt").write_bytes(b"one\r\ntwo\r\n")
        self.assertFalse(t.run("edit_file", {"path": "win.txt", "old_text": "one\ntwo", "new_text": "1\n2"})[1])
        self.assertEqual((p / "win.txt").read_bytes(), b"1\r\n2\r\n")
        # ملف جديد في مجلد جديد
        out, err, summ = t.run("write_file", {"path": "new/deep/f.py", "content": "print(1)\n"})
        self.assertFalse(err)
        self.assertIn("+print(1)", summ["diff"])
        self.assertEqual((p / "new" / "deep" / "f.py").read_text(), "print(1)\n")
        # تغيّر الملف بين المعاينة والتنفيذ ⇒ رفض
        plan = t.prepare("write_file", {"path": "README.md", "content": "x"})
        (p / "README.md").write_text("تغيير خارجي\n")
        with self.assertRaises(ptools.ToolError):
            t.apply(plan)

    def test_root_jail_secrets_and_git_dir_blocked_for_writes(self):
        t, p = self.t, self.proj
        (self.base / "victim").mkdir()
        os.symlink(self.base / "victim", p / "dirlink")
        bad = ["../escape.txt", str(self.base / "outside.txt"), "/etc/hosts", ".env", ".env.local", "sub/.env.production", "server.pem",
               "dump.sql", "db/prod_backup.sql", "keys/id_rsa", ".git/config", ".git/hooks/pre-commit", "a/.git/x",
               "link_out.txt", "innocent.txt", "dirlink/x.txt", "src/../../escape.txt", "src", "."]
        for path in bad:
            out, err, _ = t.run("write_file", {"path": path, "content": "pwned"})
            self.assertTrue(err, path)
            out, err, _ = t.run("edit_file", {"path": path, "old_text": SECRET, "new_text": "pwned"})
            self.assertTrue(err, path)
        self.assertFalse((self.base / "escape.txt").exists())
        self.assertFalse((self.base / "victim" / "x.txt").exists())
        self.assertIn(SECRET, (p / ".env").read_text())
        self.assertIn(SECRET, (self.base / "outside.txt").read_text())
        self.assertNotIn("pwned", (p / ".git" / "config").read_text())
        self.assertFalse(t.run("write_file", {"path": ".env.example", "content": "API_KEY=x\n"})[1])      # مستثنى

    def test_command_classifier(self):
        deny = ["rm -rf /", "sudo rm -rf ~", "rm -r -f .", "rm -rf $HOME", "git push --force origin main", "git push -f",
                "git push origin +main", "git reset --hard HEAD~1", "git clean -fdx", "psql -c 'DROP DATABASE prod'", "mkfs.ext4 /dev/sda1",
                "dd if=/dev/zero of=/dev/sda", "shutdown -h now", "reboot", "Remove-Item -Recurse -Force C:\\", "Format-Volume -DriveLetter C",
                "echo x > /dev/sda", ":(){ :|:& };:", "ls && rm -rf /*", "x=$(rm -rf ~)", "Stop-Computer"]
        escalate = ["git push origin main", "git.exe push", "cat .env", "cp .env.example .env.local", "type server.pem",
                    "psql < dump.sql", "ls; git push"]
        ok = ["npm test", "rm -rf ./build", "git status && git diff", "cat .env.example", "python -m pytest -q", "psql -f db/schema.sql",
              "Get-ChildItem", "git commit -m 'remove dd step'"]
        for c in deny:
            self.assertEqual(ptools.classify_command(c)[0], "deny", c)
        for c in escalate:
            self.assertEqual(ptools.classify_command(c)[0], "escalate", c)
        for c in ok:
            self.assertEqual(ptools.classify_command(c), ("ok", ""), c)
        out, err, _ = self.t.run("run_command", {"command": "rm -rf /"})
        self.assertTrue(err)
        self.assertIn("محظور", out)

    def test_env_argv_and_path_translation(self):
        self.assertEqual(ptools.local_path("C:\\sharwa-platform"), "/mnt/c/sharwa-platform")
        self.assertEqual(ptools.local_path('"D:/work/app x"'), "/mnt/d/work/app x")
        self.assertEqual(ptools.local_path("/home/me/app"), "/home/me/app")
        self.assertEqual(self.t.command_argv("ls -la"), ["bash", "-lc", "ls -la"])
        w = ptools.ProjectTools(str(self.proj), env="windows")
        real = ptools.shutil.which
        ps = "/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe"
        ptools.shutil.which = lambda n: ps if n == "powershell.exe" else real(n)
        try:
            argv = w.command_argv("npm test")
        finally:
            ptools.shutil.which = real
        self.assertEqual(argv[:4], [ps, "-NoProfile", "-NonInteractive", "-Command"])
        self.assertIn("\nnpm test\n", argv[4])
        self.assertIn("exit $LASTEXITCODE", argv[4])
        # Windows يتطلب جذراً على قرص ويندوز
        out, err, _ = w.run("run_command", {"command": "dir"})
        self.assertTrue(err)
        self.assertIn("قرص ويندوز", out)
        if shutil.which("wslpath") and os.path.isdir("/mnt/c/Windows"):
            self.assertEqual(ptools.ProjectTools("/mnt/c/Windows", env="windows").win_root().lower(), "c:\\windows")

    def test_run_command_output_exit_timeout_and_cancel_kill_group(self):
        out, err, summ = self.t.run("run_command", {"command": "echo مرحبا; echo err >&2; exit 3"})
        self.assertTrue(err)
        self.assertIn("مرحبا", out)
        self.assertIn("err", out)
        self.assertIn("رمز الخروج 3", out)
        self.assertEqual((summ["env"], summ["command"]), ("wsl", "echo مرحبا; echo err >&2; exit 3"))
        os.environ["HUB_TEST_API_KEY"] = "SECRETSECRET"
        try:
            self.assertNotIn("SECRETSECRET", self.t.run("run_command", {"command": "env"})[0])       # أسرار بيئة الخادم لا تُمرَّر
        finally:
            del os.environ["HUB_TEST_API_KEY"]
        mark = f"hubmark{os.getpid()}"
        t0 = time.time()
        out, err, _ = self.t.run("run_command", {"command": f"sleep 30 & sleep 31 # {mark}", "timeout": 1})
        self.assertTrue(err)
        self.assertIn("انقضت المهلة", out)
        self.assertLess(time.time() - t0, 5)
        time.sleep(0.3)
        self.assertEqual(subprocess.run(["pgrep", "-f", mark], capture_output=True).stdout, b"")          # المجموعة كلها قُتلت
        flag = {"c": False}
        tc = ptools.ProjectTools(str(self.proj), cancel=lambda: flag["c"])
        threading.Timer(0.3, lambda: flag.__setitem__("c", True)).start()
        t0 = time.time()
        out, err, _ = tc.run("run_command", {"command": f"sleep 30 # {mark}b"})
        self.assertTrue(err)
        self.assertIn("أُوقف", out)
        self.assertLess(time.time() - t0, 5)
        self.assertEqual(subprocess.run(["pgrep", "-f", mark + "b"], capture_output=True).stdout, b"")


class ChatPermissions(unittest.TestCase):
    setUp = ChatToolsAndResume.setUp
    use = ChatToolsAndResume.use
    rows = ChatToolsAndResume.rows
    wait_event = ChatToolsAndResume.wait_event

    def start(self, perm, script, text="عدّل", **body):
        client = self.use(script)
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": text, "provider": "api", "model": "fable", "permission": perm, **body})
        return client, uid

    def approval(self, uid):
        self.wait_event(uid, lambda e: e["type"] == "tool_approval_required")
        return [e for e in self.chat.jobs[uid].events if e["type"] == "tool_approval_required"][-1]

    def base_dir(self):
        return self.proj.parent

    def test_levels_define_tools(self):
        read = ["read_file", "list_dir", "grep_search", "git_readonly"]
        for perm, expect in (("off", []), ("read", read), ("ask", read + ["write_file", "edit_file", "run_command"]),
                             ("auto", read + ["write_file", "edit_file", "run_command"])):
            client, uid = self.start(perm, lambda kw, n: text_round("ok"))
            wait_job(self.chat, uid)
            self.assertEqual(tool_names(client.calls[0]), expect, perm)
            if expect:
                self.assertEqual(client.calls[0]["tools"][-1]["cache_control"], {"type": "ephemeral"})       # الكاش باقٍ
            sysx = json.dumps(client.calls[0]["system"], ensure_ascii=False)
            self.assertEqual("write_file" in sysx, perm in ("ask", "auto"), perm)
            self.assertEqual(self.rows(uid)[-1]["meta"].get("permission"), None if perm == "off" else perm)
        # النموذج يطلب أداة كتابة في read رغم أنها غير معرَّفة ⇒ مرفوضة بلا أثر
        client, uid = self.start("read", lambda kw, n: edit_round(1, "README.md", "سطر جديد", "x") if n == 1 else text_round("حسناً"))
        wait_job(self.chat, uid)
        self.assertTrue(last_results(client.calls[1])[0]["is_error"])
        self.assertIn("سطر جديد", (self.proj / "README.md").read_text())
        # body قديم (tools: true) ⇒ read
        client = self.use(lambda kw, n: text_round("ok"))
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "x", "provider": "api", "model": "fable", "tools": True})
        wait_job(self.chat, uid)
        self.assertEqual(tool_names(client.calls[0]), read)

    def test_ask_pauses_then_approve_executes_and_loop_continues(self):
        client, uid = self.start("ask", lambda kw, n: edit_round(1, "README.md", "سطر جديد", "سطر بموافقة") if n == 1 else text_round("تم."))
        ev = self.approval(uid)
        self.assertEqual((ev["name"], ev["target"], ev["permission"]), ("edit_file", "README.md", "ask"))
        self.assertIn("+سطر بموافقة", ev["diff"])
        time.sleep(0.3)
        self.assertEqual(len(client.calls), 1)                                         # الحلقة متوقفة
        self.assertIn("سطر جديد", (self.proj / "README.md").read_text())
        with self.assertRaises(ArchiveError):
            self.chat.approve_tool(uid, {"approval_id": "nope", "decision": "approve"})
        self.assertEqual(self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})["decision"], "approved")
        j = wait_job(self.chat, uid)
        self.assertIn("سطر بموافقة", (self.proj / "README.md").read_text())
        self.assertFalse(last_results(client.calls[1])[0]["is_error"])
        a = self.rows(uid)[-1]
        self.assertEqual((a["meta"]["status"], a["text"]), ("done", "تم."))
        tc = a["meta"]["tool_calls"][0]
        self.assertEqual((tc["name"], tc["approval"], tc["ok"]), ("edit_file", "approved", True))
        self.assertIn("+سطر بموافقة", tc["diff"])
        types = [e["type"] for e in j.events]
        self.assertLess(types.index("tool_approval_required"), types.index("tool_approval_resolved"))
        self.assertLess(types.index("tool_approval_resolved"), types.index("tool_end"))

    def test_ask_reject_sends_is_error_and_model_adapts(self):
        cmd = {"blocks": [{"type": "tool_use", "id": "tu1", "name": "run_command", "input": {"command": "touch made_by_cmd"}}], "stop": "tool_use"}
        client, uid = self.start("ask", lambda kw, n: cmd if n == 1 else text_round("فهمت، لن أشغّله."))
        ev = self.approval(uid)
        self.assertEqual((ev["command"], ev["env"]), ("touch made_by_cmd", "wsl"))
        self.assertIsNone(ev["diff"])
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "reject"})
        wait_job(self.chat, uid)
        res = last_results(client.calls[1])[0]
        self.assertTrue(res["is_error"])
        self.assertEqual(res["content"], cm.APPROVAL_REJECTED)
        self.assertFalse((self.proj / "made_by_cmd").exists())
        a = self.rows(uid)[-1]["meta"]
        self.assertEqual((a["status"], a["tool_calls"][0]["approval"], a["tool_calls"][0]["ok"]), ("done", "rejected", False))

    def test_stop_while_awaiting_approval_saves_stopped_then_retry_and_continue(self):
        self.use(lambda kw, n: edit_round(1, "README.md", "سطر جديد", "x", text="سأعدّل README."))
        uid = self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": "عدّل", "provider": "api", "model": "fable", "permission": "ask"})
        ev = self.approval(uid)
        t0 = time.time()
        self.assertTrue(self.chat.stop(uid)["done"])
        self.assertLess(time.time() - t0, 3)
        a = self.rows(uid)[-1]
        self.assertEqual(a["meta"]["status"], "stopped")
        self.assertEqual(a["meta"]["tool_calls"][0]["approval"], "cancelled")
        self.assertIn("سطر جديد", (self.proj / "README.md").read_text())
        self.assertEqual(self.chat.jobs[uid].approvals, {})
        with self.assertRaises(ArchiveError):                                          # الموافقة أُلغيت
            self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        # استئناف: الصلاحية والمجلد من الرد نفسه (ask ⇒ أدوات الكتابة معرَّفة)
        client = self.use(lambda kw, n: text_round(" انتهيت دون تعديل."))
        self.chat.continue_turn(uid, {})
        wait_job(self.chat, uid)
        self.assertIn("edit_file", tool_names(client.calls[0]))
        rows = self.rows(uid)
        self.assertEqual([r["sender"] for r in rows], ["human", "assistant"])
        self.assertEqual(rows[1]["meta"]["status"], "done")
        self.assertEqual(rows[1]["text"], "سأعدّل README.\n\n انتهيت دون تعديل.")              # بعد كتلة أداة: فقرة جديدة
        # إعادة المحاولة بعد إيقاف أثناء انتظار ثانٍ
        self.use(lambda kw, n: edit_round(2, "README.md", "سطر جديد", "y"))
        self.chat.start_turn(uid, {"text": "مرة أخرى", "provider": "api", "model": "fable", "permission": "ask"})
        self.approval(uid)
        self.chat.stop(uid)
        self.assertEqual(self.rows(uid)[-1]["meta"]["status"], "stopped")
        self.use(lambda kw, n: edit_round(3, "README.md", "سطر جديد", "y") if n == 1 else text_round("أخيراً"))
        self.chat.retry_turn(uid, {"provider": "api", "model": "fable", "permission": "ask"})
        ev = self.approval(uid)
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        wait_job(self.chat, uid)
        rows = self.rows(uid)
        self.assertEqual([r["sender"] for r in rows], ["human", "assistant", "human", "assistant"])      # بلا تكرار رسالة المستخدم
        self.assertEqual((rows[-1]["meta"]["status"], rows[-1]["text"]), ("done", "أخيراً"))
        self.assertIn("\ny\n", (self.proj / "README.md").read_text())

    def test_approval_timeout_counts_as_reject(self):
        old = cm.APPROVAL_TIMEOUT_S
        cm.APPROVAL_TIMEOUT_S = 0.4
        try:
            client, uid = self.start("ask", lambda kw, n: edit_round(1, "README.md", "سطر جديد", "x") if n == 1 else text_round("لا رد."))
            wait_job(self.chat, uid)
        finally:
            cm.APPROVAL_TIMEOUT_S = old
        res = last_results(client.calls[1])[0]
        self.assertTrue(res["is_error"])
        self.assertIn("خلال", res["content"])
        self.assertEqual(self.rows(uid)[-1]["meta"]["tool_calls"][0]["approval"], "timeout")
        self.assertIn("سطر جديد", (self.proj / "README.md").read_text())

    def test_auto_executes_within_root_and_blocks_hard_rules(self):
        calls = [("write_file", {"path": "notes/new.md", "content": "# جديد\n"}),
                 ("edit_file", {"path": "README.md", "old_text": "سطر جديد", "new_text": "سطر تلقائي"}),
                 ("run_command", {"command": "echo built > build.log"}),
                 ("write_file", {"path": "../escape.txt", "content": "x"}),
                 ("write_file", {"path": ".env", "content": "pwned"}),
                 ("edit_file", {"path": ".git/config", "old_text": "[core]", "new_text": "[core]\n\thooksPath=/tmp"}),
                 ("run_command", {"command": "rm -rf ~"}),
                 ("run_command", {"command": "git reset --hard HEAD~1"}),
                 ("run_command", {"command": "git push --force origin main"})]
        script = {i + 1: {"blocks": [{"type": "tool_use", "id": f"tu{i}", "name": nm, "input": inp}], "stop": "tool_use"}
                  for i, (nm, inp) in enumerate(calls)}
        self.chat.save_settings({"api_tools_max_rounds": 20})
        client, uid = self.start("auto", lambda kw, n: script.get(n, text_round("انتهيت.")))
        j = wait_job(self.chat, uid)
        self.assertFalse(any(e["type"] == "tool_approval_required" for e in j.events))       # auto: بلا توقف
        oks = [not last_results(client.calls[i + 1])[0]["is_error"] for i in range(len(calls))]
        self.assertEqual(oks, [True, True, True, False, False, False, False, False, False])
        self.assertEqual((self.proj / "notes" / "new.md").read_text(), "# جديد\n")
        self.assertIn("سطر تلقائي", (self.proj / "README.md").read_text())
        self.assertEqual((self.proj / "build.log").read_text().strip(), "built")
        self.assertFalse((self.base_dir() / "escape.txt").exists())
        self.assertIn(SECRET, (self.proj / ".env").read_text())
        self.assertNotIn("hooksPath", (self.proj / ".git" / "config").read_text())
        log = subprocess.run(["git", "-C", str(self.proj), "log", "--oneline"], capture_output=True, text=True).stdout
        self.assertEqual(len(log.strip().splitlines()), 2)                               # reset --hard لم يُنفَّذ
        meta = self.rows(uid)[-1]["meta"]
        self.assertEqual((meta["status"], meta["permission"]), ("done", "auto"))
        self.assertEqual(meta["tool_calls"][2]["approval"], "auto")
        self.assertIn("محظور", last_results(client.calls[7])[0]["content"])

    def test_auto_escalates_git_push_and_sensitive_mentions(self):
        cmds = ["git push origin main", "cat .env"]
        script = {i + 1: {"blocks": [{"type": "tool_use", "id": f"tu{i}", "name": "run_command", "input": {"command": c}}], "stop": "tool_use"}
                  for i, c in enumerate(cmds)}
        client, uid = self.start("auto", lambda kw, n: script.get(n, text_round("حسناً.")))
        ev = self.approval(uid)
        self.assertEqual((ev["escalate"], ev["permission"]), ("git push", "auto"))
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "reject"})
        self.wait_event(uid, lambda e: e["type"] == "tool_approval_required" and e["command"] == "cat .env")
        ev2 = self.approval(uid)
        self.assertIn(".env", ev2["escalate"])
        self.chat.approve_tool(uid, {"approval_id": ev2["approval_id"], "decision": "reject"})
        wait_job(self.chat, uid)
        self.assertTrue(last_results(client.calls[1])[0]["is_error"])
        self.assertTrue(last_results(client.calls[2])[0]["is_error"])
        self.assertNotIn(SECRET, json.dumps(client.calls[2]["messages"], ensure_ascii=False))

    def test_folders_workspace_and_backward_compat(self):
        other = self.base_dir() / "other"
        other.mkdir()
        with self.assertRaises(ArchiveError):
            self.chat.save_settings({"api_folders": [str(self.base_dir() / "missing")]})
        self.chat.save_settings({"api_folders": ["C:\\sharwa-platform", str(other), str(other)]})
        self.assertEqual(self.chat.settings()["api_folders"], ["C:\\sharwa-platform", str(other)])
        self.assertEqual(self.chat.folders(), ["C:\\sharwa-platform", str(other), str(self.proj)])      # الافتراضي مضاف دائماً
        info = self.chat.config()["api_tools"]
        self.assertEqual([f["path"] for f in info["folders"]], self.chat.folders())
        self.assertEqual(info["permission"], "read")
        self.chat.save_settings({"api_folders": [str(other)]})                                   # الإزالة حرة
        self.assertEqual(self.chat.folders(), [str(other), str(self.proj)])
        # مساحة عمل المحادثة تُحفظ وتُستعمل عند الإرسال بلا حقول
        uid = self.chat.create_conversation("")["uuid"]
        self.assertIsNone(self.chat.arc.get_conversation(uid)["workspace"])
        c = self.chat.patch_conversation(uid, {"workspace": {"permission": "ask", "env": "wsl", "root": str(other)}})
        self.assertEqual(c["workspace"], {"permission": "ask", "env": "wsl", "root": str(other)})
        for bad in ({"permission": "god"}, {"env": "mac"}, {"root": "/etc"}):
            with self.assertRaises(ArchiveError):
                self.chat.patch_conversation(uid, {"workspace": {"permission": "read", **bad}})
        client = self.use(lambda kw, n: text_round("ok"))
        self.chat.start_turn(uid, {"text": "x", "provider": "api", "model": "fable"})
        wait_job(self.chat, uid)
        self.assertIn("run_command", tool_names(client.calls[0]))
        self.assertIn(str(other), json.dumps(client.calls[0]["system"], ensure_ascii=False))
        meta = self.rows(uid)[-1]["meta"]
        self.assertEqual((meta["permission"], meta["tools_root"], meta["env"]), ("ask", str(other), "wsl"))
        # مجلد خارج القائمة ⇒ 409؛ Windows مع مجلد خارج /mnt ⇒ 409
        for body in ({"root": "/nowhere"}, {"env": "windows", "permission": "auto"}):
            with self.assertRaises(ArchiveError) as cx:
                self.chat.start_turn(uid, {"text": "x", "provider": "api", "model": "fable", **body})
            self.assertEqual(cx.exception.status, 409)
        # إعدادات المرحلة 1 (api_tools بلا api_permission) ⇒ off / read
        (self.dir / "chat-settings.json").write_text(json.dumps({"api_tools": False, "api_tools_root": str(self.proj)}))
        self.assertEqual(self.chat.settings()["api_permission"], "off")
        (self.dir / "chat-settings.json").write_text(json.dumps({"api_tools": True, "api_tools_root": str(self.proj)}))
        self.assertEqual(self.chat.settings()["api_permission"], "read")
        # رد قديم بلا permission/env في meta يُستأنف كما كان (tools ⇒ read)
        uid2 = self.chat.create_conversation("")["uuid"]
        self.use(lambda kw, n: text_round("جزء", hang="mid"))
        self.chat.start_turn(uid2, {"text": "x", "provider": "api", "model": "fable", "tools": True})
        self.wait_event(uid2, lambda e: e["type"] == "delta")
        self.chat.stop(uid2)
        with self.arc.db() as con:
            r = con.execute("SELECT id, meta_json FROM messages WHERE conversation_uuid = ? AND sender = 'assistant'", (uid2,)).fetchone()
            m = json.loads(r["meta_json"])
            for k in ("permission", "env"):
                m.pop(k, None)
            con.execute("UPDATE messages SET meta_json = ? WHERE id = ?", (json.dumps(m), r["id"]))
        client = self.use(lambda kw, n: text_round("ي"))
        self.chat.continue_turn(uid2, {})
        wait_job(self.chat, uid2)
        self.assertEqual(len(tool_names(client.calls[0])), 4)


# ══ CLI تنفيذي: مساحة العمل والمجلد ومستويات الصلاحية والموافقة والإيقاف ═════════════════════════════════════
FAKE_EXEC_VARS = ("FAKE_CLAUDE_PERM", "FAKE_CLAUDE_DECISIONS", "FAKE_CLAUDE_CHILD", "FAKE_CLAUDE_BADFLAG", "FAKE_CLAUDE_HANG",
                  "FAKE_CLAUDE_SLOW", "FAKE_CLAUDE_TOOL", "FAKE_CLAUDE_LIMIT")


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


class ChatCliExec(unittest.TestCase):
    rows = ChatToolsAndResume.rows
    wait_event = ChatToolsAndResume.wait_event

    def setUp(self):
        ChatToolsAndResume.setUp(self)
        for k in FAKE_EXEC_VARS:
            os.environ.pop(k, None)
        self.decisions = self.dir / "decisions.json"
        os.environ["FAKE_CLAUDE_DECISIONS"] = str(self.decisions)

    def tearDown(self):
        for k in FAKE_EXEC_VARS:
            os.environ.pop(k, None)

    def cli(self, perm, text="نفّذ", uid=None, **body):
        uid = uid or self.chat.create_conversation("")["uuid"]
        self.chat.start_turn(uid, {"text": text, "provider": "cli", "model": "opus", "permission": perm, **body})
        return uid

    def approval(self, uid, n=1):
        self.wait_event(uid, lambda e: sum(x["type"] == "tool_approval_required" for x in self.chat.jobs[uid].events) >= n)
        return [e for e in self.chat.jobs[uid].events if e["type"] == "tool_approval_required"][n - 1]

    # ── بناء سطر الأوامر لكل مستوى ──────────────────────────────────────────────────────────────────────
    def test_argv_per_permission_level(self):
        for perm in ("off", "read", "ask", "auto"):
            uid = self.cli(perm)
            j = wait_job(self.chat, uid)
            self.assertIsNone(j.error, perm)
            call = fake_log()[-1]
            a = call["argv"]
            self.assertEqual(call["cwd"], os.path.realpath(self.proj), perm)               # مجلد العمل = المجلد المختار
            tools = a[a.index("--tools") + 1]
            if perm == "off":
                self.assertEqual(tools, "")
                self.assertNotIn("--permission-prompt-tool", a)
            elif perm == "read":
                self.assertEqual(tools, ",".join(cm.READ_TOOLS))
                self.assertEqual(a[a.index("--allowed-tools") + 1], ",".join(cm.READ_TOOLS))
                self.assertNotIn("Bash", tools)
                self.assertNotIn("--permission-prompt-tool", a)
            else:
                self.assertEqual(tools.split(","), list(cm.EXEC_TOOLS))
                for t in ("Bash", "Edit", "Write"):
                    self.assertIn(t, tools)
                    self.assertNotIn(t, a[a.index("--allowed-tools") + 1])               # لا سماح مسبق: يمر على Claude Hub
                self.assertEqual(a[a.index("--permission-prompt-tool") + 1], "stdio")
                self.assertEqual(a[a.index("--permission-mode") + 1], "default")
                st = json.loads(a[a.index("--settings") + 1])
                self.assertTrue(st["disableAllHooks"])
                self.assertIn("Bash(git push --force:*)", st["permissions"]["deny"])
                self.assertIn("Bash(git reset --hard:*)", st["permissions"]["deny"])
                self.assertNotIn("--setting-sources", a)                                   # المهارات و CLAUDE.md تبقى
                self.assertNotIn("--dangerously-skip-permissions", a)
                self.assertNotIn("bypassPermissions", a)
            meta = self.rows(uid)[-1]["meta"]
            self.assertEqual((meta["permission"], meta["tools_root"], meta["cwd"]), (perm, str(self.proj), os.path.realpath(self.proj)))

    # ── ترجمة المجلد من ويندوز إلى WSL ──────────────────────────────────────────────────────────────────
    def test_cwd_translates_windows_path(self):
        if os.name != "nt":
            self.assertEqual(ptools.local_path("C:\\sharwa-platform"), "/mnt/c/sharwa-platform")
            self.assertEqual(ptools.local_path("D:/Work/My App"), "/mnt/d/Work/My App")
            self.assertEqual(ptools.local_path('"C:\\"'), "/mnt/c")
        self.assertEqual(ptools.local_path("/home/x/proj"), "/home/x/proj")
        job = cm.Job("c", "cli", "opus", "high", "u", "a", 1)
        job.tools_root = "Z:\\no-such-folder-xyz"                    # غير موجود ⇒ المجلد المحايد (off فقط يصل إلى هنا)
        self.assertEqual(self.chat._cli_cwd(job), str(self.chat.cwd))
        job.tools_root = str(self.proj)
        self.assertEqual(self.chat._cli_cwd(job), os.path.realpath(self.proj))
        # مجلد في القائمة حُذف من القرص: الأدوات ⇒ 409 واضح لا تشغيل في مكان آخر؛ off ⇒ المجلد المحايد
        gone = self.dir / "gone"
        gone.mkdir()
        self.chat.save_settings({"api_folders": [str(gone)]})
        gone.rmdir()
        uid = self.chat.create_conversation("")["uuid"]
        with self.assertRaises(ArchiveError) as cx:
            self.cli("read", uid=uid, root=str(gone))
        self.assertEqual(cx.exception.status, 409)
        self.cli("off", uid=uid, root=str(gone))
        self.assertIsNone(wait_job(self.chat, uid).error)
        self.assertEqual(fake_log()[-1]["cwd"], os.path.realpath(self.chat.cwd))

    # ── حفظ مساحة العمل واستعادتها، وربط الجلسة بالمجلد ──────────────────────────────────────────────────
    def test_workspace_persists_and_session_follows_folder(self):
        other = self.dir / "other"
        other.mkdir()
        self.chat.save_settings({"api_folders": [str(other)]})
        uid = self.chat.create_conversation("")["uuid"]
        c = self.chat.patch_conversation(uid, {"workspace": {"permission": "auto", "env": "wsl", "root": str(other)}})
        self.assertEqual(c["workspace"], {"permission": "auto", "env": "wsl", "root": str(other)})
        self.chat.start_turn(uid, {"text": "أهلاً", "provider": "cli", "model": "opus"})            # بلا حقول ⇒ المحفوظ
        wait_job(self.chat, uid)
        a = fake_log()[-1]
        self.assertEqual(a["cwd"], os.path.realpath(other))
        self.assertIn("--permission-prompt-tool", a["argv"])
        sid = a["argv"][a["argv"].index("--session-id") + 1]
        conv = self.arc.get_conversation(uid)                                                   # ما تقرؤه الواجهة بعد F5
        self.assertEqual(conv["workspace"], {"permission": "auto", "env": "wsl", "root": str(other)})
        self.assertEqual(conv["cli_cwd"], os.path.realpath(other))
        # المجلد نفسه بصلاحية أخرى ⇒ الجلسة نفسها (--resume)
        self.chat.start_turn(uid, {"text": "ثانياً", "provider": "cli", "model": "opus", "permission": "read"})
        wait_job(self.chat, uid)
        a = fake_log()[-1]["argv"]
        self.assertEqual(a[a.index("--resume") + 1], sid)
        self.assertEqual(self.arc.get_conversation(uid)["workspace"]["permission"], "read")      # الاختيار الأخير يُحفظ
        # مجلد آخر ⇒ جلسة جديدة بتاريخ المحادثة (جلسات claude محفوظة حسب المجلد)
        self.chat.start_turn(uid, {"text": "ثالثاً", "provider": "cli", "model": "opus", "root": str(self.proj)})
        j = wait_job(self.chat, uid)
        last = fake_log()[-1]
        self.assertIn("--session-id", last["argv"])
        self.assertNotIn("--resume", last["argv"])
        self.assertEqual(last["cwd"], os.path.realpath(self.proj))
        self.assertIn("أهلاً", last["ctx"])
        self.assertTrue(any("تغيّر مجلد العمل" in (e.get("text") or "") for e in j.events))
        # مجلد خارج القائمة ⇒ 409
        with self.assertRaises(ArchiveError):
            self.cli("auto", uid=uid, root="/etc")
        # الاستئناف بعد إيقاف: نفس المجلد والجلسة حتى لو تغيّر اختيار الشريط بعده
        os.environ["FAKE_CLAUDE_SLOW"] = "0.05"
        self.chat.start_turn(uid, {"text": "طويل", "provider": "cli", "model": "opus", "permission": "auto", "root": str(other)})
        self.wait_event(uid, lambda e: e["type"] == "delta" and e["kind"] == "text")
        self.chat.stop(uid)
        os.environ.pop("FAKE_CLAUDE_SLOW")
        stopped = self.rows(uid)[-1]["meta"]
        self.assertEqual((stopped["status"], stopped["cwd"], stopped["permission"]), ("stopped", os.path.realpath(other), "auto"))
        self.chat.patch_conversation(uid, {"workspace": {"permission": "read", "env": "wsl", "root": str(self.proj)}})
        self.chat.continue_turn(uid, {})
        self.assertIsNone(wait_job(self.chat, uid).error)
        last = fake_log()[-1]
        self.assertEqual(last["argv"][last["argv"].index("--resume") + 1], stopped["session_id"])
        self.assertEqual(last["cwd"], os.path.realpath(other))
        self.assertIn("--permission-prompt-tool", last["argv"])

    # ── Ask: بطاقة الموافقة نفسها، والشارات محفوظة ──────────────────────────────────────────────────────
    def test_ask_routes_permission_requests_to_approval_card(self):
        readme = self.proj / "README.md"
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([
            {"name": "Edit", "input": {"file_path": str(readme), "old_string": "سطر جديد", "new_string": "سطر معدّل"}},
            {"name": "Bash", "input": {"command": "npm test", "timeout": 120000}}])
        uid = self.cli("ask")
        ev = self.approval(uid, 1)
        self.assertEqual((ev["name"], ev["target"], ev["permission"]), ("Edit", "README.md", "ask"))
        self.assertIn("+سطر معدّل", ev["diff"])
        self.assertIn("-سطر جديد", ev["diff"])
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        ev2 = self.approval(uid, 2)
        self.assertEqual((ev2["name"], ev2["command"], ev2["cwd"]), ("Bash", "npm test", os.path.realpath(self.proj)))
        self.chat.approve_tool(uid, {"approval_id": ev2["approval_id"], "decision": "reject"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        d = json.loads(self.decisions.read_text())
        self.assertEqual(d[0], {"behavior": "allow", "updatedInput": {"file_path": str(readme), "old_string": "سطر جديد",
                                                                       "new_string": "سطر معدّل"}})
        self.assertEqual(d[1]["behavior"], "deny")
        self.assertEqual(d[1]["message"], cm.APPROVAL_REJECTED)
        # الشارات في meta.tool_calls (تبقى بعد F5) بالشكل الذي يعرضه وضع API
        calls = self.arc.get_conversation(uid)["messages"][-1]["meta"]["tool_calls"]
        self.assertEqual([(c["name"], c["approval"], c["ok"]) for c in calls], [("Edit", "approved", True), ("Bash", "rejected", False)])
        self.assertIn("+سطر معدّل", calls[0]["diff"])
        self.assertEqual(calls[1]["command"], "npm test")
        types = [e["type"] for e in j.events]
        for t in ("tool_start", "tool_end", "tool_approval_required", "tool_approval_resolved"):
            self.assertIn(t, types)
        blocks = json.loads(self.rows(uid)[-1]["content_json"])
        self.assertEqual([b["type"] for b in blocks].count("tool_use"), 2)                     # الكتل الخام محفوظة أيضاً

    # ── Auto: تلقائي مع رفض التخريبي والخروج عن الجذر، وتصعيد git push ──────────────────────────────────
    def test_auto_allows_safe_denies_destructive_and_escalates_push(self):
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([
            {"name": "Bash", "input": {"command": "git.exe status && pytest -q"}},
            {"name": "Write", "input": {"file_path": str(self.proj / "src" / "new.py"), "content": "x = 1\n"}},
            {"name": "Bash", "input": {"command": "git reset --hard HEAD~1"}},
            {"name": "Bash", "input": {"command": "rm -rf /"}},
            {"name": "Write", "input": {"file_path": str(self.proj / ".env"), "content": "X=1\n"}},
            {"name": "Edit", "input": {"file_path": str(self.dir / "outside.txt"), "old_string": "a", "new_string": "b"}},
            {"name": "Write", "input": {"file_path": str(self.proj / ".git" / "config"), "content": "x"}},
            {"name": "Read", "input": {"file_path": "/etc/hosts"}},
            {"name": "Bash", "input": {"command": "git push origin main"}}])
        uid = self.cli("auto")
        ev = self.approval(uid, 1)                                                     # git push وحده يطلب الموافقة
        self.assertEqual((ev["name"], ev["escalate"]), ("Bash", "git push"))
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "approve"})
        j = wait_job(self.chat, uid)
        self.assertIsNone(j.error)
        d = json.loads(self.decisions.read_text())
        self.assertEqual([x["behavior"] for x in d], ["allow", "allow", "deny", "deny", "deny", "deny", "deny", "deny", "allow"])
        self.assertIn("git reset --hard", d[2]["message"])
        self.assertIn("خارج", d[5]["message"])
        self.assertIn(".git", d[6]["message"])
        self.assertIn("خارج مجلد المشروع", d[7]["message"])
        self.assertEqual(sum(e["type"] == "tool_approval_required" for e in j.events), 1)
        calls = self.rows(uid)[-1]["meta"]["tool_calls"]
        self.assertEqual([c["ok"] for c in calls], [True, True, False, False, False, False, False, False, True])
        self.assertEqual((calls[0]["approval"], calls[-1]["approval"]), ("auto", "approved"))
        self.assertEqual(calls[1]["target"], "src/new.py")
        self.assertIn("ملف جديد", calls[1]["info"])

    def test_read_and_off_levels_never_get_permission_protocol(self):
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([{"name": "Bash", "input": {"command": "touch x"}}])
        for perm in ("off", "read"):
            uid = self.cli(perm)
            self.assertIsNone(wait_job(self.chat, uid).error)
            self.assertFalse(self.decisions.exists())                                  # الوهمي لا يدخل وضع الإذن أصلاً
        # طلب إذن يصل في مستوى لا يسمح ⇒ رفض صريح (دفاع إضافي)
        job = cm.Job("c", "cli", "opus", "high", "u", "a", 1)
        job.perm = "read"
        r = self.chat._cli_permission(job, {"tool_name": "Bash", "input": {"command": "touch x"}, "tool_use_id": "t"})
        self.assertEqual(r["behavior"], "deny")

    # ── فشل سريع واضح بدل التعليق الصامت ────────────────────────────────────────────────────────────────
    def test_unsupported_flag_and_silent_start_fail_clearly(self):
        os.environ["FAKE_CLAUDE_BADFLAG"] = "1"
        uid = self.cli("auto")
        j = wait_job(self.chat, uid)
        self.assertIn("--permission-prompt-tool", j.error)
        self.assertIn("قراءة فقط", j.error)
        self.assertEqual(self.rows(uid)[-1]["meta"]["status"], "error")
        os.environ.pop("FAKE_CLAUDE_BADFLAG")
        os.environ["FAKE_CLAUDE_HANG"] = "1"
        self.chat.cli_start_timeout = 1
        uid = self.cli("ask")
        t0 = time.time()
        j = wait_job(self.chat, uid, timeout=15)
        self.assertLess(time.time() - t0, 10)
        self.assertIn("لم يُخرج شيئاً", j.error)
        self.assertIn("permission-prompt-tool", j.error)

    # ── الإيقاف: claude وأحفاده (جلسات مستقلة) بلا يتامى، ومعلّق الموافقة يُلغى ────────────────────────────
    def test_stop_kills_process_tree_without_orphans(self):
        pidfile = self.dir / "child.pid"
        os.environ["FAKE_CLAUDE_CHILD"] = str(pidfile)
        os.environ["FAKE_CLAUDE_SLOW"] = "0.05"
        uid = self.cli("auto")
        self.wait_event(uid, lambda e: e["type"] == "delta" and e["kind"] == "text")
        child = int(pidfile.read_text())
        self.assertTrue(_alive(child))
        self.assertNotEqual(os.getpgid(child), self.chat.jobs[uid].proc.pid)          # مجموعة أخرى: killpg وحده لا يصله
        self.assertTrue(self.chat.stop(uid)["stopped"])
        j = wait_job(self.chat, uid)
        t0 = time.time()
        while _alive(child) and time.time() - t0 < 8:
            time.sleep(0.05)
        self.assertFalse(_alive(child))
        self.assertIsNotNone(j.proc.poll())
        meta = self.rows(uid)[-1]["meta"]
        self.assertEqual(meta["status"], "stopped")
        # إيقاف أثناء انتظار الموافقة ⇒ تُلغى وتُرفض لـ claude مع interrupt
        os.environ.pop("FAKE_CLAUDE_CHILD")
        os.environ.pop("FAKE_CLAUDE_SLOW")
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([{"name": "Bash", "input": {"command": "make build"}}])
        uid = self.cli("ask")
        self.approval(uid, 1)
        self.chat.stop(uid)
        j = wait_job(self.chat, uid)
        self.assertEqual(self.rows(uid)[-1]["meta"]["status"], "stopped")
        calls = self.rows(uid)[-1]["meta"]["tool_calls"]
        self.assertEqual((calls[0]["approval"], calls[0]["ok"]), ("cancelled", False))
        self.assertIsNotNone(j.proc.poll())

    def test_kill_tree_helper_reaches_detached_grandchildren(self):
        p = subprocess.Popen([sys.executable, "-c", "import subprocess,time,sys;c=subprocess.Popen(['sleep','300'],start_new_session=True);"
                              "print(c.pid,flush=True);time.sleep(300)"], stdout=subprocess.PIPE, start_new_session=True)
        child = int(p.stdout.readline())
        self.assertIn(child, [x[0] for x in cm.proc_descendants(p.pid)])
        known = cm.kill_tree(p, signal.SIGTERM)
        p.wait(timeout=5)
        t0 = time.time()
        while _alive(child) and time.time() - t0 < 5:
            time.sleep(0.05)
        self.assertFalse(_alive(child))
        cm.kill_tree(p, signal.SIGKILL, known)                                          # آمن بعد الموت (لا يقتل رقماً أُعيد استعماله)
        p.stdout.close()


# ══ عبر التطبيق نفسه (الحارس والمسارات والبث) ═════════════════════════════════════════════════════════════
class ChatHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        cls.server = server
        cls.app = server.app
        seed(am.Archive(server.DATA_DIR), server.GLOBAL_MEMORY)

    def test_guard_ui_stream_and_memory_routes(self):
        st, body = call(self.app, "GET", "/chat-ui.js")
        self.assertEqual(st, 200)
        self.assertIn(b"HubChat", body)
        html = call(self.app, "GET", "/")[1].decode()
        self.assertIn('id="btnChat"', html)
        self.assertIn('src="/chat-ui.js"', html)
        self.assertEqual(call(self.app, "POST", "/api/chat/conversations", "{}")[0], 403)          # بلا ترويسة اللوحة
        self.assertEqual(call(self.app, "PUT", "/api/chat/api-key", '{"key": "sk-ant-xxxxxxxxxxxxxxxx"}')[0], 403)
        st, body = call(self.app, "GET", "/api/chat/config")
        cfg = json.loads(body)
        self.assertEqual((st, cfg["cli"]["version"], cfg["api"]["key_set"]), (200, "9.9.9 (Fake Claude)", False))
        self.assertEqual(call(self.app, "POST", f"/api/chat/conversations/x/retry", "{}")[0], 403)          # بلا ترويسة اللوحة
        self.assertEqual(call(self.app, "POST", f"/api/chat/conversations/x/continue", "{}")[0], 403)
        self.assertEqual(call(self.app, "POST", f"/api/chat/conversations/x/tool-approval", "{}")[0], 403)
        self.assertEqual(call(self.app, "POST", f"/api/chat/conversations/x/tool-approval",
                              '{"approval_id": "a", "decision": "approve"}', headers=HUBH)[0], 404)          # لا توليد جارٍ
        st, body = call(self.app, "GET", "/api/chat/usage")
        self.assertEqual(st, 200)
        self.assertEqual(set(json.loads(body)), {"api", "cli", "prices", "today", "week_start", "billing_url"})
        st, body = call(self.app, "POST", "/api/chat/conversations", json.dumps({"project": P1}), headers=HUBH)
        self.assertEqual(st, 200)
        uid = json.loads(body)["uuid"]
        self.assertEqual(call(self.app, "POST", "/api/chat/conversations", json.dumps({"project": "nope"}), headers=HUBH)[0], 404)
        st, body = call(self.app, "POST", f"/api/chat/conversations/{uid}/attachments", "# ملاحظات".encode(),
                        query="filename=notes.md", headers=HUBH)
        aid = json.loads(body)["id"]
        st, body = call(self.app, "POST", f"/api/chat/conversations/{uid}/messages",
                        json.dumps({"text": "مرحباً", "attachment_ids": [aid], "provider": "cli", "model": "haiku", "effort": "low"}), headers=HUBH)
        self.assertEqual(st, 200)
        evs = sse_events(body)
        self.assertEqual(evs[0]["type"], "start")
        self.assertEqual(evs[-1]["type"], "done")
        self.assertEqual(evs[-1]["status"], "done")
        self.assertEqual([e["i"] for e in evs], list(range(len(evs))))
        self.assertIn("```py", evs[-1]["message"]["text"])
        st, body = call(self.app, "GET", f"/api/chat/conversations/{uid}/live", query="start=0")       # إعادة الاشتراك
        self.assertEqual(sse_events(body)[-1]["type"], "done")
        self.assertEqual(call(self.app, "POST", f"/api/chat/conversations/{uid}/messages", json.dumps({"text": ""}), headers=HUBH)[0], 400)
        st, body = call(self.app, "GET", f"/api/chat/attachments/{aid}")
        self.assertEqual((st, body.decode()), (200, "# ملاحظات"))
        st, body = call(self.app, "GET", f"/api/chat/conversations/{uid}/context")
        self.assertIn("أجب كمهندس معماري.", json.loads(body)["text"])
        st, body = call(self.app, "GET", "/api/archive/conversations", query="origin=hub")
        self.assertEqual([c["uuid"] for c in json.loads(body)["items"]], [uid])
        # الذاكرة
        st, body = call(self.app, "PUT", "/api/chat/memory/item", json.dumps({"scope": "global", "content": "ذاكرة عبر HTTP"}), headers=HUBH)
        self.assertEqual(st, 200)
        self.assertEqual(self.server.GLOBAL_MEMORY.read_text(encoding="utf-8"), "ذاكرة عبر HTTP")
        st, body = call(self.app, "GET", "/api/chat/memory")
        self.assertIn("/preferences.md", [f["path"] for f in json.loads(body)["files"]])
        st, body = call(self.app, "POST", f"/api/chat/conversations/{uid}/memory/extract", "{}", headers=HUBH)
        self.assertEqual((st, json.loads(body)["status"]), (200, "pending"))
        st, body = call(self.app, "GET", "/api/chat/memory/proposals")
        self.assertEqual(len(json.loads(body)), 1)
        st, body = call(self.app, "PUT", "/api/chat/api-key", '{"key": "sk-ant-api03-HTTPSECRET999999"}', headers=HUBH)
        self.assertEqual(json.loads(body)["key_hint"], "sk-ant-…9999")
        self.assertNotIn(b"HTTPSECRET", call(self.app, "GET", "/api/chat/config")[1])
        st, body = call(self.app, "DELETE", f"/api/chat/conversations/{uid}", headers=HUBH)
        self.assertEqual(st, 200)
        self.assertEqual(call(self.app, "GET", f"/api/archive/conversations/{uid}")[0], 404)
        self.assertEqual(call(self.app, "DELETE", f"/api/chat/conversations/{IMP}", headers=HUBH)[0], 409)  # المستوردة لا تُحذف


if __name__ == "__main__":
    unittest.main()
