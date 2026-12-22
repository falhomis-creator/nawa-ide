#!/usr/bin/env python3
"""اختبارات «أرشيف كلود» (archive_module.py) — كلها على تصدير وهمي وبيانات مؤقتة تحت /tmp:
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_archive
لا يُمسّ data/ الحقيقي ولا يُشغَّل claude."""
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
ROOT = tempfile.mkdtemp(prefix="archive-test-", dir="/tmp")
os.environ["CLAUDE_HUB_DATA"] = os.path.join(ROOT, "server-data")      # server.py لا يرى البيانات الحقيقية
os.environ.setdefault("CLAUDE_HUB_GIT", "git")
sys.path.insert(0, HUB)
import archive_module as am  # noqa: E402

P1, P2 = "11111111-aaaa-4aaa-8aaa-000000000001", "11111111-aaaa-4aaa-8aaa-000000000002"
C1, C2, C3, C4 = ("22222222-bbbb-4bbb-8bbb-00000000000%d" % i for i in (1, 2, 3, 4))


def tearDownModule():
    shutil.rmtree(ROOT, ignore_errors=True)


def projects_v1():
    return [
        {"uuid": P1, "name": "منصة شروة", "description": "متجر متعدد المستأجرين", "prompt_template": "أجب بالعربية دائماً.",
         "created_at": "2026-01-01T10:00:00Z", "updated_at": "2026-02-01T10:00:00Z",
         "docs": [{"uuid": "d1", "filename": "دليل.md", "content": "# دليل المشروع\nالقاعدة الأولى.", "created_at": "2026-01-02T00:00:00Z"},
                  {"uuid": "d2", "filename": "../../evil/schema.json", "content": "{\"a\": 1}", "created_at": "2026-01-03T00:00:00Z"}]},
        {"uuid": P2, "name": "Side Project", "description": "", "prompt_template": "", "created_at": "2026-01-05T10:00:00Z",
         "updated_at": "2026-01-06T10:00:00Z", "docs": []},
    ]


def conversations_v1():
    return [
        {"uuid": C1, "name": "تصميم قاعدة البيانات", "project_uuid": P1, "created_at": "2026-02-01T09:00:00Z", "updated_at": "2026-02-01T09:30:00Z",
         "chat_messages": [
             {"uuid": "m1", "sender": "human", "text": "كيف أُصمِّم جدول المحافظ الإلكترونيّة؟", "created_at": "2026-02-01T09:00:00Z"},
             {"uuid": "m2", "sender": "assistant", "text": "", "content": [{"type": "text", "text": "استعمل PostgreSQL مع قيد UNIQUE على المعرّف."}],
              "created_at": "2026-02-01T09:01:00Z"}]},
        {"uuid": C2, "name": "Refactor plan", "project": {"uuid": P2, "name": "Side Project"}, "created_at": "2026-02-02T09:00:00Z",
         "updated_at": "2026-02-02T09:30:00Z",
         "chat_messages": [{"uuid": "m3", "sender": "human", "text": "Please refactor the Webhook handler", "created_at": "2026-02-02T09:00:00Z",
                            "attachments": [{"file_name": "handler.py", "extracted_content": "x"}]}]},
        {"uuid": C3, "name": "سؤال عابر", "created_at": "2026-02-03T09:00:00Z", "updated_at": "2026-02-03T09:30:00Z",
         "chat_messages": [{"uuid": "m4", "sender": "human", "text": "ما عاصمة اليابان؟ هي طوكيو.", "created_at": "2026-02-03T09:00:00Z"}]},
    ]


def make_zip(projects, conversations, prefix=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        if projects is not None:
            z.writestr(prefix + "projects.json", json.dumps(projects, ensure_ascii=False))
        if conversations is not None:
            z.writestr(prefix + "conversations.json", json.dumps(conversations, ensure_ascii=False))
        z.writestr(prefix + "users.json", "[]")
    return buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="case-", dir=ROOT))
        self.arc = am.Archive(self.dir / "data", self.dir / "imports")

    def count(self, table):
        with self.arc.db() as con:
            return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class Import(Base):
    def test_zip_import_counts_and_links(self):
        res = self.arc.import_zip(make_zip(projects_v1(), conversations_v1(), prefix="export-2026/"))
        self.assertEqual((res["projects"], res["projects_new"], res["conversations"], res["conversations_new"], res["messages"]), (2, 2, 3, 3, 4))
        self.assertEqual(res["general"], 1)
        self.assertTrue((self.dir / "data" / "archive.db").is_file())
        conv = self.arc.get_conversation(C1)
        self.assertEqual((conv["project_uuid"], conv["project_name"]), (P1, "منصة شروة"))
        self.assertEqual(conv["messages"][1]["text"], "استعمل PostgreSQL مع قيد UNIQUE على المعرّف.")      # من content حين يخلو text
        self.assertEqual(self.arc.get_conversation(C2)["project_uuid"], P2)                                   # من project.uuid
        self.assertIn("[مرفقات: handler.py]", self.arc.get_conversation(C2)["messages"][0]["text"])
        general = self.arc.get_conversation(C3)
        self.assertIsNone(general["project_uuid"])
        self.assertEqual(general["project_name"], "محادثات عامة")
        listed = {p["uuid"]: p for p in self.arc.list_projects()}
        self.assertEqual((listed[P1]["conversations"], listed[am.GENERAL]["conversations"], listed[am.GENERAL]["name"]), (1, 1, "محادثات عامة"))
        self.assertEqual([c["uuid"] for c in self.arc.list_conversations(project=am.GENERAL)["items"]], [C3])
        self.assertEqual([c["uuid"] for c in self.arc.list_conversations(project=P1)["items"]], [C1])

    def test_folder_import_json_then_zip(self):
        with self.assertRaises(am.ArchiveError):
            self.arc.import_folder()                                   # المجلد غير موجود
        imp = self.dir / "imports"
        imp.mkdir()
        with self.assertRaises(am.ArchiveError):
            self.arc.import_folder()                                   # فارغ
        (imp / "old.zip").write_bytes(make_zip(projects_v1(), conversations_v1()))
        self.assertEqual(self.arc.import_folder()["conversations"], 3)
        (imp / "projects.json").write_text(json.dumps(projects_v1()[:1], ensure_ascii=False), encoding="utf-8")
        res = self.arc.import_folder()                                 # ملفات JSON المباشرة تسبق ZIP
        self.assertEqual((res["projects"], res["conversations"], res["source"]), (1, 0, str(imp)))

    def test_bad_inputs(self):
        for blob in (b"not a zip", make_zip(None, None)):
            with self.assertRaises(am.ArchiveError):
                self.arc.import_zip(blob)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("conversations.json", "{broken")
        with self.assertRaises(am.ArchiveError):
            self.arc.import_zip(buf.getvalue())
        res = self.arc.import_zip(make_zip([{"name": "بلا معرّف"}], [{"uuid": "../x", "name": "سيئ"}]))
        self.assertEqual((res["projects"], res["conversations"], len(res["warnings"])), (0, 0, 2))

    def test_unknown_project_gets_a_stub_then_real_data(self):
        ghost = "33333333-cccc-4ccc-8ccc-000000000009"
        self.arc.import_zip(make_zip([], [{"uuid": C4, "name": "يتيمة", "project_uuid": ghost, "created_at": "2026-03-01T00:00:00Z",
                                           "updated_at": "2026-03-01T00:00:00Z", "chat_messages": []}]))
        self.assertEqual(self.arc.get_project(ghost)["stub"], 1)
        self.arc.import_zip(make_zip([{"uuid": ghost, "name": "الحقيقي", "prompt_template": "تعليمات"}], None))
        p = self.arc.get_project(ghost)
        self.assertEqual((p["stub"], p["name"], p["conversations"]), (0, "الحقيقي", 1))


class NoDuplicates(Base):
    def test_reimport_same_export_changes_nothing(self):
        blob = make_zip(projects_v1(), conversations_v1())
        self.arc.import_zip(blob)
        before = {t: self.count(t) for t in ("projects", "project_files", "conversations", "messages", "messages_fts")}
        res = self.arc.import_zip(blob)
        self.assertEqual((res["projects_new"], res["conversations_new"]), (0, 0))
        self.assertEqual({t: self.count(t) for t in before}, before)
        self.assertEqual(before, {"projects": 2, "project_files": 2, "conversations": 3, "messages": 4, "messages_fts": 4})

    def test_newer_export_updates_in_place_and_keeps_local_star(self):
        self.arc.import_zip(make_zip(projects_v1(), conversations_v1()))
        self.arc.set_star(C1, True)
        projects, convs = projects_v1(), conversations_v1()
        projects[0].update(name="منصة شروة 2", prompt_template="تعليمات جديدة", updated_at="2026-03-01T10:00:00Z")
        projects[0]["docs"][0]["content"] = "# دليل محدَّث"
        convs[0].update(name="تصميم القاعدة (محدَّث)", updated_at="2026-03-01T09:30:00Z")
        convs[0]["chat_messages"].append({"uuid": "m9", "sender": "human", "text": "وماذا عن الفهارس؟", "created_at": "2026-03-01T09:30:00Z"})
        del convs[0]["project_uuid"]                                   # تصدير بلا حقل المشروع لا يفكّ الربط
        res = self.arc.import_zip(make_zip(projects, convs))
        self.assertEqual((res["projects_new"], res["conversations_new"]), (0, 0))
        conv = self.arc.get_conversation(C1)
        self.assertEqual((conv["name"], conv["starred"], conv["project_uuid"], len(conv["messages"])), ("تصميم القاعدة (محدَّث)", 1, P1, 3))
        p = self.arc.get_project(P1)
        self.assertEqual((p["name"], p["prompt_template"], len(p["files"])), ("منصة شروة 2", "تعليمات جديدة", 2))
        self.assertEqual((self.count("conversations"), self.count("messages"), self.count("messages_fts"), self.count("project_files")), (3, 5, 5, 2))
        fid = next(f["id"] for f in p["files"] if f["filename"] == "دليل.md")
        self.assertEqual(self.arc.get_file(P1, fid)["content_text"], "# دليل محدَّث")

    def test_older_export_does_not_overwrite(self):
        self.arc.import_zip(make_zip(projects_v1(), conversations_v1()))
        old = conversations_v1()[:1]
        old[0].update(name="نسخة قديمة", updated_at="2025-12-01T00:00:00Z")
        old[0]["chat_messages"] = old[0]["chat_messages"][:1]
        res = self.arc.import_zip(make_zip(None, old))
        self.assertEqual((res["conversations"], res["conversations_skipped_older"]), (0, 1))
        conv = self.arc.get_conversation(C1)
        self.assertEqual((conv["name"], len(conv["messages"])), ("تصميم قاعدة البيانات", 2))


class Docs(Base):
    def test_docs_are_extracted_to_disk_and_table(self):
        res = self.arc.import_zip(make_zip(projects_v1(), []))
        self.assertEqual(res["files"], 2)
        folder = self.dir / "data" / "project_files" / P1
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["schema.json", "دليل.md"])           # ../../evil لا يخرج من المجلد
        self.assertFalse((self.dir / "evil").exists())
        self.assertEqual((folder / "دليل.md").read_text(encoding="utf-8"), "# دليل المشروع\nالقاعدة الأولى.")
        files = {f["filename"]: f for f in self.arc.get_project(P1)["files"]}
        self.assertEqual((files["دليل.md"]["source"], files["دليل.md"]["file_path"]), ("export", str(folder / "دليل.md")))
        self.assertEqual(self.arc.get_file(P1, files["schema.json"]["id"])["content_text"], "{\"a\": 1}")


class Upload(Base):
    def setUp(self):
        super().setUp()
        self.arc.import_zip(make_zip(projects_v1(), conversations_v1()))

    def test_manual_upload_view_replace_delete(self):
        row = self.arc.add_file(P2, "C:\\Users\\me\\ملاحظات.txt", "سطر أول\nسطر ثانٍ".encode("utf-8"))
        self.assertEqual((row["filename"], row["source"], row["content_text"]), ("ملاحظات.txt", "upload", "سطر أول\nسطر ثانٍ"))
        path = Path(row["file_path"])
        self.assertEqual(path.parent, self.dir / "data" / "project_files" / P2)
        self.assertTrue(path.is_file())
        again = self.arc.add_file(P2, "ملاحظات.txt", b"v2")                       # الاسم نفسه يُستبدل ولا يتكرر
        self.assertEqual((again["id"], again["content_text"], len(self.arc.get_project(P2)["files"])), (row["id"], "v2", 1))
        for name in ("tool.py", "types.ts", "data.json", "doc.md", "scan.PDF"):
            self.arc.add_file(P2, name, b"%PDF-1.4 x" if name.endswith("PDF") else b"x = 1")
        self.assertEqual(len(self.arc.get_project(P2)["files"]), 6)
        out = self.arc.delete_file(P2, row["id"])
        self.assertFalse(path.exists())
        self.assertTrue(Path(out["trash"]).is_file())                              # إلى data/trash لا حذفاً نهائياً
        self.assertEqual(len(self.arc.get_project(P2)["files"]), 5)
        with self.assertRaises(am.ArchiveError):
            self.arc.get_file(P2, row["id"])

    def test_upload_refusals(self):
        for name, blob in (("run.exe", b"x"), ("noext", b"x"), ("empty.md", b""), ("big.txt", b"x" * (am.MAX_FILE_BYTES + 1)), ("..", b"x")):
            with self.assertRaises(am.ArchiveError, msg=name):
                self.arc.add_file(P2, name, blob)
        with self.assertRaises(am.ArchiveError):
            self.arc.add_file("no-such-project", "a.md", b"x")
        with self.assertRaises(am.ArchiveError):
            self.arc.add_file(am.GENERAL, "a.md", b"x")                            # «محادثات عامة» ليست مشروعاً
        self.assertEqual(self.arc.get_project(P2)["files"], [])


class Search(Base):
    def setUp(self):
        super().setUp()
        self.arc.import_zip(make_zip(projects_v1(), conversations_v1()))

    def ids(self, q, **kw):
        return [c["uuid"] for c in self.arc.list_conversations(q=q, **kw)["items"]]

    def test_fts5_table_is_real(self):
        with self.arc.db() as con:
            sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'messages_fts'").fetchone()[0]
            self.assertIn("fts5", sql.lower())
            hit = con.execute("SELECT conversation_uuid FROM messages_fts WHERE messages_fts MATCH ?", ('"postgresql"',)).fetchall()
        self.assertEqual([r[0] for r in hit], [C1])

    def test_arabic(self):
        self.assertEqual(self.ids("المحافظ"), [C1])
        self.assertEqual(self.ids("الإلكترونية"), [C1])            # بلا تشكيل، وة/ه، وأ/إ/ا
        self.assertEqual(self.ids("الالكترونيه"), [C1])
        self.assertEqual(self.ids("اصمم جدول"), [C1])              # «أُصمِّم» بتشكيلها في النص
        self.assertEqual(self.ids("طوكيو"), [C3])
        self.assertEqual(self.ids("محافظ"), [C1])                  # جزء من كلمة (trigram)

    def test_english_case_and_multi_term(self):
        self.assertEqual(self.ids("webhook"), [C2])
        self.assertEqual(self.ids("WEBHOOK refactor"), [C2])
        self.assertEqual(self.ids("postgresql unique"), [C1])
        self.assertEqual(self.ids("webhook postgresql"), [])       # الكلمتان في الرسالة نفسها
        self.assertEqual(self.ids("no-such-word-xyz"), [])

    def test_short_terms_title_filters_and_snippet(self):
        self.assertEqual(self.ids("ما"), [C3])                     # أقصر من 3 محارف ⇒ LIKE
        self.assertEqual(self.ids("Refactor plan"), [C2])          # العنوان
        self.assertEqual(self.ids("عابر"), [C3])
        self.assertEqual(self.ids("جدول", project=P2), [])
        self.assertEqual(self.ids("جدول", project=P1), [C1])
        self.arc.set_star(C3, True)
        self.assertEqual(self.ids("", starred=True), [C3])
        self.assertEqual(self.ids("جدول", starred=True), [])
        self.assertEqual(self.ids(""), [C3, C2, C1])               # الأحدث أولاً
        self.assertEqual(self.ids('"quoted" %_'), [])              # محارف خاصة لا تكسر الاستعلام
        item = self.arc.list_conversations(q="unique")["items"][0]
        self.assertIn("UNIQUE", item["snippet"])
        self.assertEqual(self.arc.list_conversations(q="")["items"][0]["snippet"], None)

    def test_search_follows_reimport(self):
        convs = conversations_v1()
        convs[2].update(updated_at="2026-04-01T00:00:00Z")
        convs[2]["chat_messages"][0]["text"] = "ما عاصمة كوريا؟ هي سيول."
        self.arc.import_zip(make_zip(None, convs))
        self.assertEqual((self.ids("طوكيو"), self.ids("سيول")), ([], [C3]))


class Viewer(Base):
    def setUp(self):
        super().setUp()
        self.arc.import_zip(make_zip(projects_v1(), conversations_v1()))

    def test_star_and_markdown(self):
        self.assertEqual(self.arc.set_star(C1, True)["starred"], 1)
        self.assertEqual(self.arc.set_star(C1, False)["starred"], 0)
        with self.assertRaises(am.ArchiveError):
            self.arc.set_star("nope", True)
        md = self.arc.markdown(C1)
        self.assertTrue(md.startswith("# تصميم قاعدة البيانات\n"))
        self.assertIn("- المشروع: منصة شروة", md)
        self.assertIn("## أنا — 2026-02-01T09:00:00Z\n\nكيف أُصمِّم جدول المحافظ الإلكترونيّة؟", md)
        self.assertIn("## Claude — 2026-02-01T09:01:00Z\n\nاستعمل PostgreSQL", md)

    def test_cli_context_file_and_command(self):
        out = self.arc.cli_context(C1, last=1)
        ctx = Path(out["context_file"])
        self.assertEqual(ctx.parent, self.dir / "data" / "tmp" / "archive-context")
        text = ctx.read_text(encoding="utf-8")
        self.assertIn("أجب بالعربية دائماً.", text)                                             # تعليمات المشروع
        self.assertIn(str(self.dir / "data" / "project_files" / P1 / "دليل.md"), text)          # مسارات ملفات المعرفة
        self.assertIn("- الرسائل: 2", text)
        self.assertIn("- أول طلب: كيف أُصمِّم", text)
        self.assertIn("## آخر 1 رسالة (من 2)", text)
        self.assertIn("استعمل PostgreSQL", text)
        self.assertEqual((out["messages_total"], out["messages_included"], len(out["knowledge_files"])), (2, 1, 2))
        self.assertTrue(out["command"].startswith("claude --add-dir "))
        self.assertIn(f'--append-system-prompt "$(cat {ctx})"', out["command"])
        self.assertNotIn("-p ", out["command"])
        general = self.arc.cli_context(C3)
        self.assertTrue(general["command"].startswith("claude --append-system-prompt "))        # بلا مشروع ⇒ بلا --add-dir
        self.assertIn("- الاسم: محادثات عامة", Path(general["context_file"]).read_text(encoding="utf-8"))


class Wiring(unittest.TestCase):
    def test_schema_columns(self):
        d = Path(tempfile.mkdtemp(prefix="schema-", dir=ROOT))
        arc = am.Archive(d)
        arc.summary()
        con = sqlite3.connect(d / "archive.db")
        cols = lambda t: [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
        self.assertEqual(cols("projects")[:7], ["uuid", "name", "description", "prompt_template", "created_at", "updated_at", "starred"])
        self.assertEqual(cols("project_files")[:6], ["id", "project_uuid", "filename", "file_path", "content_text", "created_at"])
        self.assertEqual(cols("conversations"), ["uuid", "name", "project_uuid", "created_at", "updated_at", "starred",
                                                 "summary", "account_uuid", "origin", "cli_session_id", "cli_synced_seq",
                                                 "provider", "model", "effort", "context_json", "memory_synced_at",
                                             "workspace_json", "cli_cwd", "account", "cli_account"])
        self.assertEqual(cols("messages")[:5], ["id", "conversation_uuid", "sender", "text", "created_at"])
        self.assertEqual(cols("messages")[-1], "meta_json")                    # chat_module: بعد أعمدة الترحيل السابقة
        # الترحيل الإضافي: الأعمدة الجديدة بعد القديمة، والجداول الجديدة
        self.assertEqual(cols("projects")[-3:], ["is_private", "is_starter_project", "creator_name"])
        self.assertEqual(cols("project_files")[-1], "doc_uuid")
        self.assertEqual(cols("messages")[-4:-1], ["content_json", "parent_uuid", "updated_at"])
        self.assertEqual(cols("raw_records"), ["category", "record_key", "sha256", "json", "source_file", "part", "first_seen", "last_seen"])
        self.assertEqual(cols("import_runs"), ["id", "started_at", "finished_at", "source", "manifest_created_at", "files_json",
                                               "stats_json", "warnings_json"])
        for t in ("memory_files", "project_memories", "code_agents", "code_routines", "code_routine_runs", "artifacts", "reflections",
                  "feedback_items", "account_profile", "login_events"):
            self.assertTrue(cols(t), t)
        con.close()

    @staticmethod
    def call(app, method, path, body=b"", query="", headers=()):
        """طلب ASGI واحد على التطبيق نفسه (بحارسه LocalGuard)، بلا مقبس ولا خادم."""
        import asyncio
        import server
        out = {"status": None, "body": b""}
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
                 "raw_path": path.encode(), "query_string": query.encode(), "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", server.PORT),
                 "headers": [(b"host", f"127.0.0.1:{server.PORT}".encode())] + [(k.encode(), v.encode()) for k, v in headers]}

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

    def test_server_serves_the_archive_on_test_data(self):
        import server
        hub = {"x-claude-hub": "1"}.items()
        self.assertEqual(Path(os.environ["CLAUDE_HUB_DATA"]), server.DATA_DIR)                 # لا البيانات الحقيقية
        st, body = self.call(server.app, "GET", "/api/health")
        self.assertEqual((st, json.loads(body)["ok"]), (200, True))                           # المسارات القائمة تعمل
        st, body = self.call(server.app, "GET", "/api/archive/summary")
        with am.Archive(server.DATA_DIR).db() as con:       # 0 وحده؛ وقد تزرع test_chat محادثة إن شاركته العملية نفسها
            seeded = con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        self.assertEqual((st, json.loads(body)["conversations"]), (200, seeded))
        st, body = self.call(server.app, "POST", "/api/archive/import/upload", make_zip(projects_v1(), conversations_v1()))
        self.assertEqual(st, 403)                                                             # بلا ترويسة اللوحة: الحارس يرفض
        st, body = self.call(server.app, "POST", "/api/archive/import/upload", make_zip(projects_v1(), conversations_v1()), headers=hub)
        self.assertEqual((st, json.loads(body)["conversations"]), (200, 3))
        st, body = self.call(server.app, "POST", "/api/archive/import/upload", b"junk", headers=hub)
        self.assertEqual(st, 400)
        st, body = self.call(server.app, "GET", "/api/archive/conversations", query="q=%D8%B7%D9%88%D9%83%D9%8A%D9%88")
        self.assertEqual((st, [c["uuid"] for c in json.loads(body)["items"]]), (200, [C3]))
        st, body = self.call(server.app, "POST", f"/api/archive/projects/{P2}/files", "مرحبا".encode(), query="filename=%D9%85.md", headers=hub)
        self.assertEqual((st, json.loads(body)["filename"]), (200, "م.md"))
        st, body = self.call(server.app, "POST", f"/api/archive/conversations/{C1}/star", b'{"starred": true}', headers=hub)
        self.assertEqual((st, json.loads(body)["starred"]), (200, 1))
        st, body = self.call(server.app, "GET", f"/api/archive/conversations/{C1}/markdown")
        self.assertEqual((st, body.decode().splitlines()[0]), (200, "# تصميم قاعدة البيانات"))
        st, body = self.call(server.app, "POST", f"/api/archive/conversations/{C1}/cli-context", headers=hub)
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(body)["context_file"].startswith(str(server.DATA_DIR)))
        self.assertEqual(self.call(server.app, "GET", "/api/archive/conversations/nope")[0], 404)
        st, body = self.call(server.app, "GET", "/archive-ui.js")
        self.assertEqual(st, 200)
        self.assertIn("أرشيف كلود".encode(), body)
        st, body = self.call(server.app, "GET", "/")
        html = body.decode()
        self.assertIn('id="btnArchive"', html)
        self.assertIn('src="/archive-ui.js"', html)


# ══ التصدير المقسَّم: manifest.json + <category>-<NNN>.zip ═══════════════════════════════════════════════════
ACC = "acc00000-0000-4000-8000-000000000001"
PA, PB = "44444444-dddd-4ddd-8ddd-00000000000a", "44444444-dddd-4ddd-8ddd-00000000000b"
SC1, SC2, SC3 = ("55555555-eeee-4eee-8eee-00000000000%d" % i for i in (1, 2, 3))
EMAIL, IP = "owner.secret@example.org", "203.0.113.77"


def split_projects(dup_names=False):
    docs = [{"uuid": "doc-aaaa1111", "filename": "spec.md", "content": "# المواصفات", "created_at": "2026-05-01T00:00:00Z"},
            {"uuid": "doc-bbbb2222", "filename": "spec.md" if dup_names else "notes.txt", "content": "ملاحظات ثانية",
             "created_at": "2026-05-02T00:00:00Z"}]
    return [{"uuid": PA, "name": "مشروع مقسَّم", "description": "وصف", "is_private": True, "is_starter_project": False,
             "prompt_template": "تعليمات أ", "created_at": "2026-05-01T00:00:00Z", "updated_at": "2026-05-03T00:00:00Z",
             "creator": {"uuid": ACC, "full_name": "المالك"}, "docs": docs},
            {"uuid": PB, "name": "Starter", "description": "", "is_private": False, "is_starter_project": True, "prompt_template": "",
             "created_at": "2026-05-01T00:00:00Z", "updated_at": "2026-05-01T00:00:00Z", "creator": {"uuid": ACC, "full_name": "المالك"},
             "docs": []}]


def split_conv(uid, name, n=2, updated="2026-06-01T10:00:00Z", extra_text=""):
    msgs = []
    for i in range(n):
        human = i % 2 == 0
        msgs.append({"uuid": f"{uid}-m{i}", "text": f"رسالة {i} في {name} {extra_text}".strip(),
                     "content": [{"type": "thinking", "thinking": "تفكير داخلي", "start_timestamp": None},
                                 {"type": "tool_use", "name": "search", "input": {"q": "x"}},
                                 {"type": "text", "text": f"رسالة {i} في {name}", "citations": []}],
                     "sender": "human" if human else "assistant", "created_at": f"2026-06-01T10:0{i}:00Z",
                     "updated_at": f"2026-06-01T10:0{i}:00Z",
                     "attachments": [{"file_name": "log.txt", "file_size": 9, "file_type": "txt", "extracted_content": "سجل مرفق فريد"}] if i == 0 else [],
                     "files": [], "parent_message_uuid": f"{uid}-m{i - 1}" if i else "00000000-0000-4000-8000-000000000000"})
    return {"uuid": uid, "name": name, "summary": f"ملخص {name}", "created_at": "2026-06-01T10:00:00Z", "updated_at": updated,
            "account": {"uuid": ACC}, "chat_messages": msgs}


def split_conversations():
    return [split_conv(SC1, "محادثة مقسمة أولى", 3), split_conv(SC2, "Second split chat", 2), split_conv(SC3, "ثالثة", 1)]


def zip_members(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data if isinstance(data, (str, bytes)) else json.dumps(data, ensure_ascii=False))


def build_set(folder, dup_names=False, conv_parts=None, manifest_extra=(), manifest=True, extra_parts=None):
    """مجموعة تصدير اصطناعية كاملة (7 فئات + manifest) في folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    zip_members(folder / "projects-000.zip", {f"projects/{p['uuid']}.json": p for p in split_projects(dup_names)})
    for i, convs in enumerate(conv_parts or [split_conversations()]):
        zip_members(folder / f"conversations-{i:03d}.zip", {"conversations.json": convs})
    zip_members(folder / "memories-000.zip", {f"memories/{ACC}.json": {
        "account_uuid": ACC, "project_memories": {PA: "ذاكرة المشروع أ"},
        "memory_files": [{"path": "/profile.md", "content": "# ملف التعريف", "updated_at": "2026-06-01T00:00:00Z"},
                         {"path": f"/projects/{PA}/context.md", "content": "سياق المشروع أ", "updated_at": "2026-06-01T00:00:00Z"},
                         {"path": "/areas/wifi.md", "content": "شبكة الواي فاي", "updated_at": "2026-06-01T00:00:00Z"}]}})
    zip_members(folder / "claude_code_cloud-000.zip", {
        "claude_code_cloud/agents.json": {"claude_code_cloud": [{"agent_id": "agt_1", "name": "وكيل", "description": None, "instructions": None,
                                                                  "instructions_withheld": True, "instructions_app_text_left_out": False,
                                                                  "created_at": "2026-06-01T00:00:00Z", "updated_at": "2026-06-01T00:00:00Z",
                                                                  "deleted_at": None}]},
        "claude_code_cloud/routines.json": {"claude_code_cloud": [
            {"routine_id": f"rt_{i}", "agent_id": None, "name": f"روتين {i}", "prompt": "افعل", "prompt_withheld": False, "enabled": i == 1,
             "schedule": {"cron": None, "run_once_at": "2026-06-02T00:00:00Z"}, "created_at": "2026-06-01T00:00:00Z",
             "updated_at": "2026-06-01T00:00:00Z", "ended_at": None} for i in (1, 2)]},
        "claude_code_cloud/routine_runs.json": {"claude_code_cloud": [
            {"routine_id": "rt_1", "scheduled_for": "2026-06-02T00:00:00Z", "started_at": f"2026-06-02T00:0{i}:00Z",
             "finished_at": f"2026-06-02T00:1{i}:00Z", "status": "succeeded", "session_id": f"ses_{i}"} for i in range(3)]}})
    zip_members(folder / "frames-000.zip", {"artifacts/artifacts.json": {"artifacts": [
        {"link": f"https://claude.ai/artifact/{i}", "id": f"art-{i}", "title": f"إطار {i}", "description": "", "type": "html",
         "created_at": "2026-06-01T00:00:00Z", "last_used_on": "2026-06-01", "view_count": i, "unique_viewer_count": 1,
         "public_view_count": 0, "kind": "page", "updated_at": "2026-06-01T00:00:00Z", "visibility": "private", "owner_account": ACC}
        for i in (1, 2)]}})
    zip_members(folder / "feedback-000.zip", {f"reflections/{ACC}.json": {"account_uuid": ACC, "feedback": [], "reflections": [
        {"period": "2026-11", "content": {"hero_title": "شهرك", "hero_body": "نص", "stats": [{"label": "محادثات", "value": 3}],
                                          "topics": ["تطوير"], "period": "2026-11"},
         "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-01T00:00:00Z"}]}})
    zip_members(folder / "light_metadata-000.zip", {
        "users.json": [{"uuid": ACC, "full_name": "المالك", "email_address": EMAIL, "verified_phone_number": None}],
        "login_history.json": {"login_events": [
            {"account_uuid": ACC, "timestamp": f"2026-06-0{i}T00:00:00Z", "ip_address": IP, "method": "email",
             "user_agent": {"browser_family": "Chrome", "os_family": "Windows"}, "location_info": {"country": "YE", "region": None, "city": None}}
            for i in (1, 2, 3)]}})
    for name, members in (extra_parts or {}).items():
        zip_members(folder / name, members)
    if manifest:
        names = sorted(p.name for p in folder.glob("*-[0-9][0-9][0-9].zip")) + list(manifest_extra)
        (folder / "manifest.json").write_text(json.dumps({
            "created_at": "2026-12-08T00:00:00Z", "total_files": len(names), "version": "1.0", "instructions": "…",
            "data_files": [{"batch_index": i, "category": n.rsplit("-", 1)[0], "part": int(n[-7:-4]), "filename": n,
                            "export_url": "https://example.invalid/x"} for i, n in enumerate(names)]}), encoding="utf-8")
    return folder


SPLIT_COUNTS = {"projects": 2, "project_files": 2, "conversations": 3, "messages": 6, "messages_fts": 6, "memory_files": 3,
                "project_memories": 1, "code_agents": 1, "code_routines": 2, "code_routine_runs": 3, "artifacts": 2, "reflections": 1,
                "feedback_items": 0, "account_profile": 1, "login_events": 3, "import_runs": 1}


def logical_dump_sha(db_path):
    """sha256 لنسخة القاعدة المنطقية (كل الجداول مرتبة) عدا import_runs و sqlite_sequence (يتغيران بكل تشغيل بطبيعتهما)."""
    import hashlib
    con = sqlite3.connect(db_path)
    h = hashlib.sha256()
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT IN ('import_runs', 'sqlite_sequence') ORDER BY name"):
        h.update(t.encode())
        for row in sorted(repr(tuple(r)) for r in con.execute(f'SELECT * FROM "{t}"')):
            h.update(row.encode())
    con.close()
    return h.hexdigest()


class SplitBase(Base):
    def counts(self):
        return {t: self.count(t) for t in SPLIT_COUNTS}

    def stats(self, res, cat):
        s = res["categories"][cat]
        return (s["new"], s["updated"], s["unchanged"])


class SplitExport(SplitBase):
    def test_A2_full_set_from_imports_folder(self):
        build_set(self.dir / "imports")
        res = self.arc.import_folder()
        self.assertEqual(self.counts(), SPLIT_COUNTS)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(list(res["categories"]), list(am.ax.CATEGORY_ORDER))                      # الترتيب الثابت
        self.assertEqual(self.stats(res, "conversations"), (3, 0, 0))
        self.assertEqual((res["categories"]["conversations"]["messages"], res["categories"]["conversations"]["general"]), (6, 3))
        self.assertEqual(res["categories"]["projects"]["files"], 2)
        self.assertEqual(self.stats(res, "claude_code_cloud"), (6, 0, 0))
        self.assertEqual(self.stats(res, "light_metadata"), (4, 0, 0))
        conv = self.arc.get_conversation(SC1)
        self.assertEqual((conv["summary"], conv["account_uuid"], conv["project_uuid"]), ("ملخص محادثة مقسمة أولى", ACC, None))
        self.assertIn("سجل مرفق فريد", conv["messages"][0]["text"])                                   # محتوى المرفق المستخرج
        with self.arc.db() as con:
            m = con.execute("SELECT content_json, parent_uuid, updated_at FROM messages WHERE id = ?", (SC1 + "-m1",)).fetchone()
            self.assertEqual([b["type"] for b in json.loads(m["content_json"])], ["thinking", "tool_use", "text"])   # كل الكتل كما هي
            self.assertEqual(m["parent_uuid"], SC1 + "-m0")
            raw = {r[0]: r[1] for r in con.execute("SELECT category, COUNT(*) FROM raw_records GROUP BY category")}
            self.assertEqual(raw, {"projects": 2, "conversations": 3, "memories": 4, "claude_code_cloud/agents": 1,
                                   "claude_code_cloud/routines": 2, "claude_code_cloud/routine_runs": 3, "frames": 2,
                                   "feedback/reflections": 1})
            stored = con.execute("SELECT json FROM raw_records WHERE category = 'conversations' AND record_key = ?", (SC1,)).fetchone()[0]
            self.assertEqual(json.loads(stored), split_conversations()[0])                             # السجل كاملاً كما هو
            run = con.execute("SELECT * FROM import_runs").fetchone()
            self.assertEqual(run["manifest_created_at"], "2026-12-08T00:00:00Z")
            self.assertEqual(len(json.loads(run["files_json"])), 7)
            self.assertNotIn("export_url", run["files_json"])
        p = self.arc.get_project(PA)
        self.assertEqual((p["is_private"], p["is_starter_project"], p["creator_name"], p["memory"]), (1, 0, "المالك", "ذاكرة المشروع أ"))
        self.assertEqual([m["path"] for m in p["memory_files"]], [f"/projects/{PA}/context.md"])
        self.assertEqual(sorted(f["filename"] for f in p["files"]), ["notes.txt", "spec.md"])
        code = self.arc.code_cloud()
        self.assertEqual((len(code["agents"]), len(code["routines"]), [len(r["runs"]) for r in code["routines"]]), (1, 2, [3, 0]))
        self.assertEqual(len(self.arc.list_artifacts()), 2)
        self.assertEqual(self.arc.list_reflections()["reflections"][0]["content"]["hero_title"], "شهرك")
        self.assertEqual([m["path"] for m in self.arc.list_memory("واي")["files"]], ["/areas/wifi.md"])     # بحث الذاكرة المحلي
        s = self.arc.summary()
        self.assertEqual((s["memory_files"], s["code_routine_runs"], s["login_events"], s["last_import"]["stats"]["frames"]["new"]), (3, 3, 3, 2))
        self.assertEqual(len(self.arc.import_runs()), 1)

    def test_A3_reimport_same_set_changes_nothing(self):
        build_set(self.dir / "imports")
        self.arc.import_folder()
        before, sha = self.counts(), logical_dump_sha(self.arc.db_path)
        files_before = sorted((p.name, p.read_bytes()) for p in (self.dir / "data" / "project_files").rglob("*") if p.is_file())
        res = self.arc.import_folder()
        for cat, st in res["categories"].items():
            self.assertEqual((cat, st["new"], st["updated"], st["errors"]), (cat, 0, 0, 0))
            self.assertEqual(st["unchanged"], st["records"], cat)
        after = self.counts()
        self.assertEqual(after.pop("import_runs"), 2)
        before.pop("import_runs")
        self.assertEqual(after, before)
        self.assertEqual(logical_dump_sha(self.arc.db_path), sha)
        self.assertEqual(sorted((p.name, p.read_bytes()) for p in (self.dir / "data" / "project_files").rglob("*") if p.is_file()), files_before)

    def test_A4_modified_conversation_is_updated(self):
        build_set(self.dir / "imports")
        self.arc.import_folder()
        convs = split_conversations()
        convs[1]["updated_at"] = "2026-07-01T00:00:00Z"
        convs[1]["chat_messages"].append({"uuid": SC2 + "-new", "text": "سؤال جديد عن الكوانتم", "content": [], "sender": "human",
                                          "created_at": "2026-07-01T00:00:00Z", "attachments": [], "files": []})
        build_set(self.dir / "imports", conv_parts=[convs])
        res = self.arc.import_folder()
        self.assertEqual(self.stats(res, "conversations"), (0, 1, 2))
        self.assertEqual(res["categories"]["conversations"]["messages"], 3)
        self.assertEqual(self.stats(res, "projects"), (0, 0, 2))
        self.assertEqual((self.count("messages"), self.count("messages_fts")), (7, 7))
        self.assertEqual([c["uuid"] for c in self.arc.list_conversations(q="الكوانتم")["items"]], [SC2])
        older = split_conversations()
        older[1]["updated_at"] = "2026-01-01T00:00:00Z"
        older[1]["name"] = "قديمة"
        build_set(self.dir / "imports", conv_parts=[older])
        res = self.arc.import_folder()
        self.assertEqual(res["categories"]["conversations"]["skipped_older"], 1)
        self.assertEqual(self.arc.get_conversation(SC2)["name"], "Second split chat")

    def test_A5_two_conversation_parts_no_duplicates(self):
        c = split_conversations()
        build_set(self.dir / "imports", conv_parts=[[c[0], c[1]], [c[1], c[2]]])
        res = self.arc.import_folder()
        self.assertEqual(res["categories"]["conversations"]["parts"], 2)
        self.assertEqual(self.stats(res, "conversations"), (3, 0, 1))                                # المكررة بين الجزأين: «بلا تغيير»
        self.assertEqual((self.count("conversations"), self.count("messages")), (3, 6))
        self.assertEqual(res["warnings"], [])

    def test_A6_manifest_lists_missing_part(self):
        build_set(self.dir / "imports", manifest_extra=["conversations-001.zip"])
        (self.dir / "imports" / "stray-000.zip").write_bytes(make_zip([], []))                    # ملف بلا ذكر ⇒ تحذير
        man = json.loads((self.dir / "imports" / "manifest.json").read_text(encoding="utf-8"))
        man["total_files"] = 99
        (self.dir / "imports" / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        res = self.arc.import_folder()
        self.assertTrue(any("conversations-001.zip" in w and "غائب" in w for w in res["warnings"]), res["warnings"])
        self.assertTrue(any("stray-000.zip" in w and "غير مذكور" in w for w in res["warnings"]))
        self.assertTrue(any("total_files" in w for w in res["warnings"]))
        self.assertEqual(self.count("conversations"), 3)

    def test_A7_two_docs_same_name(self):
        build_set(self.dir / "imports", dup_names=True)
        self.arc.import_folder()
        folder = self.dir / "data" / "project_files" / PA
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["spec (doc-bbbb).md", "spec.md"])
        self.assertEqual((folder / "spec.md").read_text(encoding="utf-8"), "# المواصفات")
        self.assertEqual((folder / "spec (doc-bbbb).md").read_text(encoding="utf-8"), "ملاحظات ثانية")
        self.arc.add_file(PA, "upload.md", b"manual")                                                # المرفوع يدوياً لا يمسه الاستيراد
        projects = split_projects(dup_names=True)
        projects[0]["updated_at"] = "2026-08-01T00:00:00Z"
        projects[0]["docs"].append({"uuid": "doc-cccc3333", "filename": "upload.md", "content": "من التصدير", "created_at": "x"})
        zip_members(self.dir / "imports" / "projects-000.zip", {f"projects/{p['uuid']}.json": p for p in projects})
        self.arc.import_folder()
        self.assertEqual((folder / "upload.md").read_bytes(), b"manual")
        self.assertEqual((folder / "upload (doc-cccc).md").read_text(encoding="utf-8"), "من التصدير")
        with self.arc.db() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM project_files WHERE project_uuid = ? AND doc_uuid IS NOT NULL", (PA,)).fetchone()[0], 3)

    def test_A8_existing_project_link_survives_new_export(self):
        legacy = [dict(split_conv(SC1, "قديمة مربوطة", 1, updated="2026-05-01T00:00:00Z"), project_uuid=P1)]
        self.arc.import_zip(make_zip(projects_v1(), legacy))
        self.assertEqual(self.arc.get_conversation(SC1)["project_uuid"], P1)
        build_set(self.dir / "imports")
        res = self.arc.import_folder()
        self.assertEqual(self.stats(res, "conversations"), (2, 1, 0))
        conv = self.arc.get_conversation(SC1)
        self.assertEqual((conv["project_uuid"], conv["name"], len(conv["messages"])), (P1, "محادثة مقسمة أولى", 3))
        self.assertEqual(res["categories"]["conversations"]["general"], 2)

    def test_A9_light_metadata_is_isolated(self):
        build_set(self.dir / "imports")
        self.arc.import_folder()
        with self.arc.db() as con:
            for table, col in (("messages_fts", "text"), ("raw_records", "json"), ("messages", "text"), ("memory_files", "content"),
                               ("import_runs", "warnings_json"), ("import_runs", "stats_json")):
                for needle in (EMAIL, IP, "203.0.113"):
                    self.assertEqual(con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?", ("%" + needle + "%",)).fetchone()[0], 0,
                                     (table, needle))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM raw_records WHERE category LIKE 'light%'").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT email_address FROM account_profile").fetchone()[0], EMAIL)   # محفوظ في جدوله وحده
        summary = json.dumps(self.arc.summary(), ensure_ascii=False)
        self.assertNotIn(EMAIL, summary)
        self.assertNotIn("203.0.113", summary)
        self.assertEqual(self.arc.summary()["login_events"], 3)
        self.assertEqual(self.arc.list_conversations(q=IP)["total"], 0)
        self.assertEqual(self.arc.list_conversations(q="example.org")["total"], 0)
        self.assertEqual(self.arc.list_memory(IP)["files"], [])
        acc = self.arc.private_account()[0]
        self.assertEqual(acc["email_address"], "o***@example.org")
        self.assertEqual(self.arc.private_account(reveal=True)[0]["email_address"], EMAIL)
        logins = self.arc.private_logins()
        self.assertEqual((logins["total"], {r["ip_address"] for r in logins["items"]}), (3, {"203.0.113.x"}))
        self.assertEqual(self.arc.private_logins(reveal=True)["items"][0]["ip_address"], IP)

    def test_A10_streaming_reader_memory(self):
        """300 محادثة (~150 MB بعد الفك) تُستورد في عملية مستقلة، وذروة الذاكرة ru_maxrss تُقاس وتُطبع."""
        import subprocess
        imp = self.dir / "big"
        imp.mkdir()
        filler = ("نص عربي طويل للاختبار " * 40 + "English filler text for the streaming reader. " * 20)
        with zipfile.ZipFile(imp / "conversations-000.zip", "w", zipfile.ZIP_DEFLATED) as z, z.open("conversations.json", "w") as fh:
            fh.write(b"[")
            for i in range(300):
                msgs = [{"uuid": f"big-{i}-{j}", "text": f"{j} " + filler * 6, "sender": "human" if j % 2 == 0 else "assistant",
                         "content": [{"type": "text", "text": filler * 6}, {"type": "tool_result", "content": [{"type": "text", "text": filler * 8}]}],
                         "created_at": "2026-06-01T00:00:00Z", "attachments": [], "files": []} for j in range(10)]
                conv = {"uuid": f"66666666-ffff-4fff-8fff-{i:012d}", "name": f"big {i}", "created_at": "2026-06-01T00:00:00Z",
                        "updated_at": "2026-06-01T00:00:00Z", "chat_messages": msgs}
                fh.write((b"," if i else b"") + json.dumps(conv, ensure_ascii=False).encode("utf-8"))
            fh.write(b"]")
        unpacked = zipfile.ZipFile(imp / "conversations-000.zip").getinfo("conversations.json").file_size
        code = ("import sys, json, resource, time; sys.path.insert(0, sys.argv[1]); import archive_module as am; t = time.time();"
                "r = am.Archive(sys.argv[2], sys.argv[3]).import_folder();"
                "print(json.dumps({'maxrss_mb': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 'secs': round(time.time() - t, 1),"
                " 'stats': r['categories']['conversations']}))")
        out = subprocess.run([sys.executable, "-I", "-c", code, HUB, str(self.dir / "bigdata"), str(imp)], capture_output=True, text=True,
                             timeout=900)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        r = json.loads(out.stdout.strip().splitlines()[-1])
        print(f"\n[A10] unpacked={unpacked / 1048576:.0f} MB · ru_maxrss={r['maxrss_mb']:.0f} MB · {r['secs']}s · "
              f"new={r['stats']['new']} messages={r['stats']['messages']}", file=sys.stderr)
        self.assertGreater(unpacked, 140 * 1048576)
        self.assertEqual((r["stats"]["new"], r["stats"]["messages"]), (300, 3000))
        self.assertLess(r["maxrss_mb"], 400)

    def test_A12_concurrent_import_is_refused(self):
        build_set(self.dir / "imports")
        with self.arc.import_lock():
            with self.assertRaises(am.ArchiveError) as cm:
                self.arc.import_folder()
            self.assertEqual(cm.exception.status, 409)
            other = am.Archive(self.dir / "data", self.dir / "imports")           # كائن آخر على القاعدة نفسها
            with self.assertRaises(am.ArchiveError):
                other.import_zip(make_zip(projects_v1(), []))
        self.assertEqual(self.arc.import_folder()["categories"]["conversations"]["new"], 3)          # بعد تحرير القفل

    def test_A13_unknown_category_kept_raw(self):
        build_set(self.dir / "imports", extra_parts={"widgets-000.zip": {"widgets.json": [{"id": "w1", "v": 1}, {"id": "w2", "v": 2}]}})
        res = self.arc.import_folder()
        self.assertEqual(list(res["categories"])[-1], "widgets")                                     # بعد الفئات المعروفة
        self.assertEqual(self.stats(res, "widgets"), (2, 0, 0))
        self.assertTrue(any("widgets" in w for w in res["warnings"]))
        with self.arc.db() as con:
            rows = con.execute("SELECT record_key, json FROM raw_records WHERE category = 'widgets' ORDER BY record_key").fetchall()
        self.assertEqual([(r[0], json.loads(r[1])) for r in rows], [("widgets.json#w1", {"id": "w1", "v": 1}), ("widgets.json#w2", {"id": "w2", "v": 2})])     # المفتاح: <العضو>#<المعرّف>

    def test_A14_legacy_single_zip_still_works(self):
        imp = self.dir / "imports"
        imp.mkdir()
        (imp / "data-2026-12-01.zip").write_bytes(make_zip(projects_v1(), conversations_v1()))
        res = self.arc.import_folder()
        self.assertEqual((res["projects"], res["conversations"], res["messages"], res["general"]), (2, 3, 4, 1))
        self.assertEqual(self.count("import_runs"), 1)
        self.assertEqual(self.arc.import_folder()["conversations_new"], 0)

    def test_broken_part_warns_and_rest_imports(self):
        build_set(self.dir / "imports")
        (self.dir / "imports" / "frames-000.zip").write_bytes(b"not a zip")
        with zipfile.ZipFile(self.dir / "imports" / "memories-000.zip", "w") as z:
            z.writestr(f"memories/{ACC}.json", "{broken")
        res = self.arc.import_folder()
        self.assertEqual((res["categories"]["frames"]["errors"], res["categories"]["memories"]["errors"]), (1, 1))
        self.assertEqual((self.count("conversations"), self.count("artifacts"), self.count("memory_files")), (3, 0, 0))
        self.assertEqual(self.count("code_routines"), 2)

    def test_stream_reader_edge_cases(self):
        ax = am.ax
        for text in ("[]", " \n[ ]", '﻿[{"a": 1}, {"b": "x]y"}]', "[1, 2.5, \"s\", null, [3]]"):
            kind, it = ax.open_json(io.BytesIO(text.encode("utf-8")))
            self.assertEqual((kind, list(it)), ("list", json.loads(text.lstrip("﻿"))))
        big = [{"k": "x" * 3_000_000}, {"k": "ص" * 1_500_000}]                  # عناصر تتجاوز كتلة القراءة
        kind, it = ax.open_json(io.BytesIO(json.dumps(big, ensure_ascii=False).encode("utf-8")))
        self.assertEqual(list(it), big)
        self.assertEqual(ax.open_json(io.BytesIO(b'{"artifacts": []}')), ("object", {"artifacts": []}))
        for bad in (b"[{\"a\": 1}", b"[{\"a\": }]"):
            with self.assertRaises(ValueError):
                list(ax.open_json(io.BytesIO(bad))[1])


class SplitServer(SplitBase):
    def test_A11_stage_commit_via_server_and_A12_409(self):
        import fcntl
        import server
        from fastapi import FastAPI
        app = FastAPI()                                   # خادم اختبار بقاعدة اختبار مستقلة، بالحارس والموجّه نفسيهما
        app.add_middleware(server.LocalGuard)
        data = self.dir / "srv-data"
        app.include_router(am.build_router(data, HUB, self.dir / "srv-imports"))

        class S:                                          # بديل server في هذا الاختبار: DATA_DIR و app
            DATA_DIR = data
        S.app = app
        server = S
        hub = list({"x-claude-hub": "1"}.items())
        src = build_set(self.dir / "upload-src")
        batch = "batch-a11-0001"
        files = sorted(src.iterdir())
        for f in files:
            st, body = Wiring.call(server.app, "POST", "/api/archive/import/stage", f.read_bytes(),
                                   query=f"batch={batch}&filename={f.name}", headers=hub)
            self.assertEqual(st, 200, body)
        self.assertEqual(Wiring.call(server.app, "POST", "/api/archive/import/stage", b"x", query=f"batch={batch}&filename=a.zip")[0], 403)
        self.assertEqual(Wiring.call(server.app, "POST", "/api/archive/import/stage", b"x", query="batch=../../x&filename=a.zip", headers=hub)[0], 400)
        self.assertEqual(Wiring.call(server.app, "POST", "/api/archive/import/stage", b"x", query=f"batch={batch}&filename=run.exe", headers=hub)[0], 400)
        staged = server.DATA_DIR / "tmp" / "archive-upload" / batch
        self.assertEqual(sorted(p.name for p in staged.iterdir()), [f.name for f in files])
        lock = server.DATA_DIR / "locks" / "archive-import.lock"                       # استيراد آخر يعمل ⇒ 409
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            st, body = Wiring.call(server.app, "POST", "/api/archive/import/commit", query=f"batch={batch}", headers=hub)
            fcntl.flock(fh, fcntl.LOCK_UN)
        self.assertEqual(st, 409, body)
        self.assertTrue(staged.is_dir())                                                # الدفعة باقية لإعادة المحاولة
        st, body = Wiring.call(server.app, "POST", "/api/archive/import/commit", query=f"batch={batch}", headers=hub)
        self.assertEqual(st, 200, body)
        res = json.loads(body)
        self.assertEqual(self.stats(res, "conversations"), (3, 0, 0))
        self.assertEqual({c: s["new"] for c, s in res["categories"].items()},
                         {"projects": 2, "conversations": 3, "memories": 4, "claude_code_cloud": 6, "frames": 2, "feedback": 1,
                          "light_metadata": 4})
        self.assertFalse(staged.exists())
        self.assertTrue(Path(res["batch_trash"]).is_dir())
        self.assertEqual(Path(res["batch_trash"]).parent, server.DATA_DIR / "trash")
        self.assertEqual(sorted(p.name for p in Path(res["batch_trash"]).iterdir()), [f.name for f in files])
        st, body = Wiring.call(server.app, "GET", "/api/archive/summary")
        s = json.loads(body)
        self.assertEqual((s["memory_files"], s["code_routine_runs"], s["artifacts"], s["login_events"]), (3, 3, 2, 3))
        self.assertNotIn(EMAIL, body.decode())
        for path in ("/api/archive/import-runs", "/api/archive/memory", "/api/archive/code", "/api/archive/artifacts",
                     "/api/archive/reflections", "/api/archive/private/account", "/api/archive/private/logins", f"/api/archive/memory/project/{PA}"):
            st, body = Wiring.call(server.app, "GET", path)
            self.assertEqual(st, 200, path)
            self.assertNotIn(EMAIL.encode(), body, path)
            self.assertNotIn(IP.encode(), body, path)
        st, body = Wiring.call(server.app, "GET", "/api/archive/private/logins", query="reveal=1")
        self.assertIn(IP.encode(), body)
        st, body = Wiring.call(server.app, "GET", "/api/archive/memory/file", query="path=%2Fprofile.md")
        self.assertEqual((st, json.loads(body)["content"]), (200, "# ملف التعريف"))
        self.assertEqual(Wiring.call(server.app, "POST", "/api/archive/import/commit", query=f"batch={batch}", headers=hub)[0], 404)


PX = "44444444-dddd-4ddd-8ddd-00000000000c"            # مشروع لا يرد في projects
SC4 = "55555555-eeee-4eee-8eee-000000000004"           # محادثة لم تُصدَّر بعد


def write_mapping(folder, rows, name="claude-project-mapping.json"):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps([{"conversation_uuid": c, "conversation_name": f"م {c[-1]}", "project_uuid": pu,
                                            "project_name": pn} for c, pu, pn in rows], ensure_ascii=False), encoding="utf-8")


class ProjectMapping(SplitBase):
    def proj(self, conv):
        with self.arc.db() as con:
            return con.execute("SELECT project_uuid FROM conversations WHERE uuid = ?", (conv,)).fetchone()[0]

    def test_M1_folder_mapping_links_and_survives_reimport_without_file(self):
        build_set(self.dir / "imports")
        write_mapping(self.dir / "imports", [(SC1, PA, "مشروع مقسَّم"), (SC2, PB, "Starter"), (SC4, PA, "مشروع مقسَّم")])
        res = self.arc.import_folder()
        self.assertEqual((self.proj(SC1), self.proj(SC2), self.proj(SC3)), (PA, PB, None))
        m = res["categories"]["project_mapping"]
        self.assertEqual((m["files"], m["new"], m["linked"], m["relinked"], m["pending"]), (1, 3, 2, 0, 1))
        self.assertEqual(res["general"], 1)
        self.assertEqual(self.count("projects"), 2)                                     # لا سطور بديلة لمشروعين حقيقيين
        self.assertNotIn("manifest", " ".join(res["warnings"]))                          # ملف الربط لا يُعدّ جزءاً غريباً
        (self.dir / "imports" / "claude-project-mapping.json").unlink()                  # إعادة استيراد بلا الملف
        res2 = self.arc.import_folder()
        self.assertEqual((self.proj(SC1), self.proj(SC2)), (PA, PB))
        self.assertEqual(res2["project_mapping"]["files"], 0)
        self.assertEqual(res2["project_mapping"]["linked"], 2)
        self.assertEqual(self.stats(res2, "conversations"), (0, 0, 3))

    def test_M2_mapping_added_later_relinks_unchanged_conversations(self):
        build_set(self.dir / "imports")
        self.arc.import_folder()
        self.assertIsNone(self.proj(SC1))
        write_mapping(self.dir / "imports", [(SC1, PX, "مشروع خارجي")])
        res = self.arc.import_folder()
        self.assertEqual(self.stats(res, "conversations"), (0, 0, 3))
        self.assertEqual(self.proj(SC1), PX)
        self.assertEqual(res["project_mapping"]["relinked"], 1)
        self.assertEqual(res["general"], 2)
        with self.arc.db() as con:
            self.assertEqual(tuple(con.execute("SELECT name, stub FROM projects WHERE uuid = ?", (PX,)).fetchone()), ("مشروع خارجي", 1))
        names = {p["uuid"]: p for p in self.arc.list_projects()["projects"]} if isinstance(self.arc.list_projects(), dict) else None
        if names is not None:
            self.assertEqual(names[PX]["conversations"], 1)

    def test_M3_mapping_wins_over_export_field_and_pending_links_later(self):
        conv = split_conv(SC1, "أولى")
        conv["project_uuid"] = PB
        build_set(self.dir / "imports", conv_parts=[[conv]])
        write_mapping(self.dir / "imports", [(SC1, PA, "مشروع مقسَّم"), (SC4, PB, "Starter")])
        res = self.arc.import_folder()
        self.assertEqual(self.proj(SC1), PA)
        self.assertEqual(res["project_mapping"]["pending"], 1)
        (self.dir / "imports" / "claude-project-mapping.json").unlink()
        for f in (self.dir / "imports").glob("conversations-*.zip"):
            f.unlink()
        zip_members(self.dir / "imports" / "conversations-000.zip", {"conversations.json": [split_conv(SC4, "رابعة")]})
        res = self.arc.import_folder()
        self.assertEqual(self.proj(SC4), PB)                                             # ربط محفوظ يُطبَّق عند وصولها
        self.assertEqual((res["project_mapping"]["pending"], res["general"]), (0, 0))

    def test_M4_invalid_and_bad_files_warn_only(self):
        build_set(self.dir / "imports")
        (self.dir / "imports" / "claude-project-mapping.json").write_text(json.dumps(
            [{"conversation_uuid": SC1, "project_uuid": PA}, {"conversation_uuid": "x", "project_uuid": PA}, "junk"]), encoding="utf-8")
        (self.dir / "imports" / "old-project-mapping.json").write_text("{not json", encoding="utf-8")
        res = self.arc.import_folder()
        self.assertEqual(self.proj(SC1), PA)
        m = res["project_mapping"]
        self.assertEqual((m["files"], m["records"], m["new"], m["invalid"]), (1, 3, 1, 2))
        self.assertTrue(any("old-project-mapping.json" in w for w in res["warnings"]))

    def test_M5_mapping_only_folder_and_dict_format(self):
        build_set(self.dir / "imports")
        self.arc.import_folder()
        only = self.dir / "only"
        only.mkdir()
        (only / "claude-project-mapping.json").write_text(json.dumps({SC2: PA}), encoding="utf-8")
        res = self.arc.import_dir(only)
        self.assertEqual((self.proj(SC2), res["project_mapping"]["relinked"]), (PA, 1))

    def test_M6_upload_batch_with_mapping(self):
        src = build_set(self.dir / "upload-src")
        write_mapping(src, [(SC3, PB, "Starter")])
        batch = "batch-map-0001"
        for f in sorted(src.iterdir()):
            tmp, final = self.arc.stage_target(batch, f.name)
            tmp.write_bytes(f.read_bytes())
            tmp.replace(final)
        res = self.arc.commit_batch(batch)
        self.assertEqual(self.proj(SC3), PB)
        self.assertEqual(res["project_mapping"]["files"], 1)
        res2 = self.arc.import_dir(build_set(self.dir / "again"))                         # إعادة استيراد لاحقة بلا الملف
        self.assertEqual((self.proj(SC3), res2["project_mapping"]["linked"]), (PB, 1))


if __name__ == "__main__":
    unittest.main()
