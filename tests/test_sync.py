"""مرآة Claude (003، الركيزة 4) — كلها offline: ملفات JSONL و ZIP اصطناعية في مجلدات مؤقتة، بلا شبكة ولا مجلد ‎~/.claude‎ الحقيقي.

- AC-4.1: مسح مجلد جلسات مرتين ⇒ الثانية صفر إدراج؛ الإلحاق يدرج الجديد وحده؛ محادثة Nawa لا تتغير.
- AC-4.2: سطر تالف أو ناقص لا يوقف المسح ولا يُحسب مقروءاً.
- AC-4.3: ZIP تصدير في ‎data/imports/‎ يُستورد مرة، يُنقل إلى ‎done/‎، وإعادة وضعه لا تكرر شيئاً؛ والذاكرة السحابية تظهر بمصدرها.
- FR-405: الذاكرة بمصادرها ومفتاح الحقن لكل مصدر.   G-07: ملفات الجلسات لا تُكتب.

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_sync‎
"""
import ast
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HUB, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_agent as ta  # noqa: E402 — مساعدات Chat (بيئتها المؤقتة تُضبط عند أول استعمال)
import archive_module as am  # noqa: E402
import sync  # noqa: E402
from sync import claude_code, exports, state  # noqa: E402
from sync import routes as sync_routes  # noqa: E402

S1 = "aaaaaaaa-1111-4111-8111-000000000001"
S2 = "aaaaaaaa-1111-4111-8111-000000000002"
HUBC = "bbbbbbbb-2222-4222-8222-000000000001"
P1 = "11111111-aaaa-4aaa-8aaa-000000000001"
C1 = "cccccccc-3333-4333-8333-000000000001"
C2 = "cccccccc-3333-4333-8333-000000000002"
CWD = "/home/u/work/my-app"
B64 = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo" * 40


def mid(n: int) -> str:
    return f"dddddddd-4444-4444-8444-{n:012d}"


def user(n, text, **kw):
    return {"type": "user", "uuid": mid(n), "parentUuid": mid(n - 1) if n > 1 else None, "sessionId": S1, "cwd": CWD, "isSidechain": False,
            "timestamp": f"2026-12-01T10:{n:02d}:00.000Z", "message": {"role": "user", "content": text}, **kw}


def assistant(n, content, **kw):
    return {"type": "assistant", "uuid": mid(n), "parentUuid": mid(n - 1), "sessionId": S1, "cwd": CWD, "isSidechain": False,
            "timestamp": f"2026-12-01T10:{n:02d}:00.000Z",
            "message": {"id": f"msg_{n}", "role": "assistant", "model": "claude-test-1", "content": content, "usage": {"input_tokens": 1}}, **kw}


SESSION = [
    {"type": "summary", "summary": "إصلاح اختبار الدفع", "leafUuid": mid(5)},
    {"type": "queue-operation", "operation": "enqueue", "sessionId": S1, "content": "ضجيج"},
    user(1, "لماذا يفشل اختبار الدفع؟"),
    user(90, "<local-command-stdout>meta</local-command-stdout>", isMeta=True),
    assistant(2, [{"type": "thinking", "thinking": "أفحص الملف أولاً", "signature": "SIG-MUST-NOT-BE-STORED"}, {"type": "text", "text": "سأقرأ ملف الاختبار."},
                  {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {"file_path": "tests/test_pay.py"}}]),
    user(3, [{"type": "tool_result", "tool_use_id": "toolu_1", "content": [{"type": "text", "text": "س" * 30000},
                                                                               {"type": "image", "source": {"type": "base64", "data": B64}}]}]),
    assistant(91, [{"type": "text", "text": "سلسلة جانبية"}], isSidechain=True),
    {"type": "attachment", "uuid": mid(92), "sessionId": S1, "attachment": {"x": 1}},
    assistant(4, [{"type": "text", "text": "السبب مهلة قصيرة في المحاكي؛ ارفعها إلى 5 ثوانٍ."}]),
]


def jsonl(lines) -> bytes:
    return b"".join(json.dumps(x, ensure_ascii=False).encode("utf-8") + b"\n" for x in lines)


def fingerprint(path: Path) -> tuple:
    st = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), st.st_mtime_ns, st.st_size


def imports_of(path: Path) -> set:
    out = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.add(n.module.split(".")[0])
    return out


def export_zip(convs=None, projects=None, memories=None, prefix="") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in (("conversations.json", convs), ("projects.json", projects), ("memories.json", memories)):
            if data is not None:
                zf.writestr(prefix + name, json.dumps(data, ensure_ascii=False))
        zf.writestr(prefix + "users.json", json.dumps([{"uuid": "u1", "full_name": "X", "email_address": "x@example.com"}]))
    return buf.getvalue()


def conv(uid, name, n, updated="2026-11-01T10:00:00Z", **kw):
    return {"uuid": uid, "name": name, "created_at": "2026-11-01T09:00:00Z", "updated_at": updated, **kw,
            "chat_messages": [{"uuid": f"{uid}-m{i}", "sender": "human" if i % 2 == 0 else "assistant", "text": f"{name} رسالة {i}",
                               "created_at": f"2026-11-01T09:{i:02d}:00Z"} for i in range(n)]}


PROJECT = {"uuid": P1, "name": "منصة شروة", "description": "متجر", "prompt_template": "أجب كمهندس معماري.", "created_at": "2026-10-01T00:00:00Z",
           "updated_at": "2026-10-02T00:00:00Z", "docs": [{"uuid": "doc-1", "filename": "rules.md", "content": "قاعدة: tenant_id"}]}
MEMORIES = [{"account_uuid": "acc-1", "conversations_memory": "المالك يفضّل العربية والإيجاز.", "project_memories": {P1: "المشروع Django + DRF."}}]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="sync-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.data, self.claude, self.mnt = self.dir / "data", self.dir / "claude", self.dir / "mnt"
        self.assertNotEqual(os.path.realpath(self.claude), os.path.realpath(Path.home() / ".claude"))
        p = mock.patch.dict(os.environ, {"NAWA_CLAUDE_CODE_DIR": str(self.claude)})
        p.start()
        self.addCleanup(p.stop)
        self.proj = self.claude / "projects" / "-home-u-work-my-app"
        self.proj.mkdir(parents=True)
        self.arc = am.Archive(self.data)
        self.gm = self.data / "GLOBAL_MEMORY.md"
        self.own: set = set()
        self.mirror = sync.Mirror(self.arc, self.data, self.gm, lambda: self.own, self.mnt)
        self.imports = self.data / "imports"

    def session(self, lines, sid=S1, folder=None) -> Path:
        f = (folder or self.proj) / f"{sid}.jsonl"
        f.write_bytes(jsonl(lines))
        return f

    def q(self, sql, *args):
        with self.arc.db() as con:
            return [dict(r) for r in con.execute(sql, args)]

    def msgs(self, uid):
        return self.q("SELECT * FROM messages WHERE conversation_uuid = ? ORDER BY seq", uid)

    def hub_conversation(self):
        with self.arc.db() as con:
            con.execute("INSERT INTO conversations (uuid, name, created_at, updated_at, origin, cli_session_id) VALUES (?, 'محادثة Nawa', 't0', 't1', 'hub', ?)", (HUBC, S2))
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, seq, meta_json) VALUES ('h1', ?, 'human', 'سؤال في اللوحة', 0, ?)",
                        (HUBC, json.dumps({"origin": "hub"})))
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, seq, meta_json) VALUES ('h2', ?, 'assistant', 'جواب اللوحة', 1, ?)",
                        (HUBC, json.dumps({"origin": "hub", "session_id": S2})))
        return self.q("SELECT * FROM conversations WHERE uuid = ?", HUBC), self.msgs(HUBC)

    def drop(self, name: str, blob: bytes) -> Path:
        self.imports.mkdir(parents=True, exist_ok=True)
        f = self.imports / name
        f.write_bytes(blob)
        return f


# ── الطبقة 1: جلسات Claude Code (AC-4.1، AC-4.2، G-07) ──────────────────────────────────────────────────────
class CodeScan(Base):
    def test_a_session_becomes_a_conversation_under_the_project_of_its_folder(self):
        self.session(SESSION)
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["files"], st["scanned"], st["conversations_new"], st["messages"], st["bad_lines"], st["errors"]), (1, 1, 1, 4, 0, []))
        c = self.q("SELECT * FROM conversations WHERE uuid = ?", S1)[0]
        self.assertEqual((c["origin"], c["name"], c["model"], c["created_at"], c["updated_at"]),
                         ("code", "إصلاح اختبار الدفع", "claude-test-1", "2026-12-01T10:01:00.000Z", "2026-12-01T10:04:00.000Z"))
        proj = self.q("SELECT * FROM projects WHERE uuid = ?", c["project_uuid"])[0]
        self.assertEqual((proj["name"], proj["stub"]), ("my-app", 0))
        self.assertIn(CWD, proj["description"])
        rows = self.msgs(S1)
        self.assertEqual([(r["id"], r["sender"], r["seq"]) for r in rows],
                         [(mid(1), "human", 0), (mid(2), "assistant", 1), (mid(3), "assistant", 2), (mid(4), "assistant", 3)])
        self.assertTrue(all(r["meta_json"] is None for r in rows))                      # ليست رسائل اللوحة
        stored = json.dumps([r["content_json"] for r in rows])
        self.assertNotIn("SIG-MUST-NOT-BE-STORED", stored)                              # لا توقيع تفكير
        self.assertNotIn(B64[:60], stored)                                              # ولا صورة base64
        result = json.loads(rows[2]["content_json"])[0]
        self.assertEqual((result["type"], result["tool_use_id"]), ("tool_result", "toolu_1"))
        self.assertLess(len(result["content"]), 21000)                                  # نتيجة طويلة تُقصّ
        self.assertIn("[image]", result["content"])
        shown = self.arc.get_conversation(S1)
        self.assertEqual([b["type"] for b in shown["messages"][1]["blocks"]], ["thinking", "text", "tool_use"])
        found = self.arc.list_conversations(q="مهلة قصيرة", origin="code")
        self.assertEqual([i["uuid"] for i in found["items"]], [S1])
        self.assertEqual(self.arc.list_conversations(origin="hub")["total"], 0)

    def test_second_scan_inserts_nothing_and_an_append_adds_only_the_new_lines(self):
        hub = self.hub_conversation()
        f = self.session(SESSION)
        self.mirror.scan("code")
        again = self.mirror.scan("code")["code"]
        self.assertEqual((again["unchanged"], again["scanned"], again["messages"], again["conversations_new"]), (1, 0, 0, 0))
        os.utime(f, ns=(1, 1))                                                          # تغيّر وقت التعديل بلا محتوى جديد
        touched = self.mirror.scan("code")["code"]
        self.assertEqual((touched["scanned"], touched["messages"]), (1, 0))
        with open(f, "ab") as fh:
            fh.write(jsonl([user(5, "وهل نضيف إعادة محاولة؟"), assistant(6, [{"type": "text", "text": "نعم، مرتين كحد أقصى."}])]))
        more = self.mirror.scan("code")["code"]
        self.assertEqual((more["messages"], more["conversations_new"]), (2, 0))
        rows = self.msgs(S1)
        self.assertEqual([r["seq"] for r in rows], list(range(6)))
        self.assertEqual(len({r["id"] for r in rows}), 6)
        self.assertEqual(self.q("SELECT updated_at FROM conversations WHERE uuid = ?", S1)[0]["updated_at"], "2026-12-01T10:06:00.000Z")
        self.assertEqual(len(self.q("SELECT 1 FROM messages_fts WHERE conversation_uuid = ?", S1)), 5)       # رسالة نتيجة الأداة بلا نص
        self.assertEqual((self.q("SELECT * FROM conversations WHERE uuid = ?", HUBC), self.msgs(HUBC)), hub)      # محادثة Nawa كما هي

    def test_corrupt_and_unfinished_lines_do_not_stop_the_scan_nor_count_as_read(self):
        good = jsonl([user(1, "أول"), assistant(2, [{"type": "text", "text": "ثانٍ"}])])
        tail = json.dumps(user(3, "ثالث يُكتب الآن"), ensure_ascii=False).encode("utf-8")
        f = self.proj / f"{S1}.jsonl"
        f.write_bytes(good[:good.index(b"\n") + 1] + b'{"type": "user", "uuid": broken\n' + b"[1, 2]\n" + good[good.index(b"\n") + 1:] + tail[:40])
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["messages"], st["bad_lines"], st["errors"]), (2, 2, []))
        row = self.q("SELECT * FROM sync_files WHERE path = ?", str(f))[0]
        self.assertEqual((row["read_offset"], row["lines"]), (f.stat().st_size - 40, 2))          # الذيل الناقص والسطران التالفان لم يُحسبا
        with open(f, "ab") as fh:
            fh.write(tail[40:] + b"\n")
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["messages"], st["bad_lines"]), (1, 0))
        self.assertEqual([r["text"] for r in self.msgs(S1)], ["أول", "ثانٍ", "ثالث يُكتب الآن"])
        only_partial = self.session([], sid=S2)
        only_partial.write_bytes(tail[:30])
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["messages"], st["conversations_new"]), (0, 0))              # لا سطر مكتمل: لا محادثة بعد

    def test_sessions_owned_by_nawa_and_foreign_ids_are_left_alone(self):
        hub = self.hub_conversation()                                                   # جلسته S2 في ‎cli_session_id‎
        self.session(SESSION, sid=S2)
        live = "aaaaaaaa-1111-4111-8111-000000000003"
        self.session(SESSION, sid=live)
        self.own.add(live)                                                              # دور جارٍ في اللوحة الآن
        with self.arc.db() as con:
            con.execute("INSERT INTO conversations (uuid, name, updated_at) VALUES (?, 'من التصدير', '2026-01-01')", (S1,))
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, seq) VALUES ('e1', ?, 'human', 'نص التصدير', 0)", (S1,))
        self.session(SESSION)
        (self.proj / "not-a-uuid!.jsonl").write_bytes(jsonl(SESSION))
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["files"], st["own"], st["foreign"], st["conversations_new"], st["messages"]), (4, 2, 1, 0, 0))
        self.assertEqual(self.q("SELECT uuid, origin FROM conversations ORDER BY uuid"), [{"uuid": S1, "origin": "export"}, {"uuid": HUBC, "origin": "hub"}])
        self.assertEqual([r["id"] for r in self.msgs(S1)], ["e1"])
        self.assertEqual((self.q("SELECT * FROM conversations WHERE uuid = ?", HUBC), self.msgs(HUBC)), hub)
        self.own.clear()
        self.assertEqual(self.mirror.scan("code")["code"]["conversations_new"], 1)      # انتهى الدور ولم تتبنَّها اللوحة: تُمرأى

    def test_a_rewritten_shorter_file_restarts_without_duplicates(self):
        f = self.session(SESSION)
        self.mirror.scan("code")
        f.write_bytes(jsonl(SESSION[:3]))
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["scanned"], st["messages"], st["errors"]), (1, 0, []))
        self.assertEqual(len(self.msgs(S1)), 4)                                         # لا حذف ولا تكرار
        self.assertEqual(self.q("SELECT read_offset FROM sync_files WHERE path = ?", str(f))[0]["read_offset"], f.stat().st_size)

    def test_a_huge_file_is_read_in_slices_across_scans(self):
        lines = [user(1, "بداية")] + [assistant(n, [{"type": "text", "text": f"جزء {n} " + "ن" * 200}]) for n in range(2, 12)]
        self.session(lines)
        with mock.patch.object(claude_code, "MAX_READ", 900):
            total, rounds = 0, 0
            while rounds < 30:
                st = self.mirror.scan("code")["code"]
                total += st["messages"]
                rounds += 1
                if not st["partial"] and not st["scanned"]:
                    break
        self.assertEqual((total, len(self.msgs(S1))), (11, 11))
        self.assertGreater(rounds, 3)

    def test_source_files_are_never_written(self):
        f = self.session(SESSION)
        before = fingerprint(f)
        os.chmod(f, 0o444)
        os.chmod(self.proj, 0o555)
        self.addCleanup(os.chmod, self.proj, 0o755)
        self.mirror.scan("code")
        self.mirror.scan("code")
        self.assertEqual(fingerprint(f), before)
        self.assertEqual(sorted(x.name for x in self.proj.iterdir()), [f.name])
        src = Path(HUB, "sync", "claude_code.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("open("), 1)
        self.assertIn('open(path, "rb")', src)
        for banned in ("unlink", "rename", "os.replace", "shutil", "write_text", "write_bytes", ".write("):
            self.assertNotIn(banned, src, banned)

    def test_windows_and_owner_roots_are_optional(self):
        win = self.mnt / "c" / "Users" / "HP" / ".claude" / "projects" / "C--work-app"
        win.mkdir(parents=True)
        (self.mnt / "c" / "Users" / "Public" / ".claude" / "projects" / "x").mkdir(parents=True)
        self.session([{**user(1, "من ويندوز"), "cwd": "C:\\work\\app"}], sid=S2, folder=win)
        extra = self.dir / "elsewhere" / "projects" / "-srv-x"
        extra.mkdir(parents=True)
        s3 = "aaaaaaaa-1111-4111-8111-000000000004"
        self.session([{**user(1, "من مسار المالك"), "cwd": "/srv/x"}], sid=s3, folder=extra)
        self.assertEqual([r["label"] for r in self.mirror.code.roots()], ["WSL"])
        self.assertEqual(self.mirror.scan("code")["code"]["files"], 0)
        cfg = self.mirror.config.save({"code_windows": True, "code_dirs": [str(extra.parent)]})
        self.assertEqual((cfg["code_windows"], cfg["code_dirs"]), (True, [str(extra.parent)]))
        self.assertEqual([r["label"] for r in self.mirror.code.roots()], ["WSL", "Windows · HP", "مسار المالك"])
        st = self.mirror.scan("code")["code"]
        self.assertEqual((st["files"], st["conversations_new"]), (2, 2))
        names = {r["name"] for r in self.q("SELECT name FROM projects")}
        self.assertEqual(names, {"app", "x"})                                           # ‎C:\\work\\app‎ ⇒ app


# ── الطبقة 2: مجلد التصدير والذاكرة السحابية (AC-4.3، FR-404) ───────────────────────────────────────────────
class ExportFolder(Base):
    def counts(self):
        return tuple(self.q(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in ("conversations", "messages", "projects", "memory_files", "project_memories"))

    def test_a_zip_is_imported_once_moved_to_done_and_a_copy_changes_nothing(self):
        blob = export_zip([conv(C1, "نقاش الكاش", 4, project_uuid=P1), conv(C2, "عام", 2)], [PROJECT], MEMORIES, prefix="data-2026-12-01/")
        f = self.drop("claude-export.zip", blob)
        st = self.mirror.scan("imports")["imports"]
        r = st["results"][0]
        self.assertEqual((st["files"], st["imported"], st["duplicates"], st["failed"]), (1, 1, 0, 0))
        self.assertEqual((r["status"], r["conversations_new"], r["messages"], r["projects_new"], r["memories"]), ("imported", 2, 6, 1, 2))
        self.assertFalse(f.exists())
        self.assertEqual([p.name for p in (self.imports / "done").iterdir()], ["claude-export.zip"])
        self.assertEqual(self.counts(), (2, 6, 1, 1, 1))
        self.assertEqual({c["uuid"]: (c["origin"], c["project_uuid"]) for c in self.q("SELECT * FROM conversations")}, {C1: ("export", P1), C2: ("export", None)})
        self.assertEqual(self.q("SELECT prompt_template FROM projects WHERE uuid = ?", P1)[0]["prompt_template"], "أجب كمهندس معماري.")
        mem = self.q("SELECT path, content, source, project_uuid FROM memory_files")[0]
        self.assertEqual(mem, {"path": exports.ACCOUNT_MEMORY_PATH, "content": "المالك يفضّل العربية والإيجاز.", "source": "export", "project_uuid": None})
        self.assertEqual(self.q("SELECT content, source FROM project_memories WHERE project_uuid = ?", P1), [{"content": "المشروع Django + DRF.", "source": "export"}])
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM account_profile")[0]["n"], 0)        # ‎users.json‎ لا يُستورد من هذا المسار
        runs = self.q("SELECT COUNT(*) AS n FROM import_runs")[0]["n"]
        self.drop("same-bytes-other-name.zip", blob)                                    # إعادة وضعه باسم آخر
        again = self.mirror.scan("imports")["imports"]
        self.assertEqual((again["imported"], again["duplicates"], again["results"][0]["status"]), (0, 1, "duplicate"))
        self.assertEqual((self.counts(), self.q("SELECT COUNT(*) AS n FROM import_runs")[0]["n"]), ((2, 6, 1, 1, 1), runs))
        self.assertEqual(sorted(p.name for p in (self.imports / "done").iterdir()), ["claude-export.zip", "same-bytes-other-name.zip"])
        self.assertEqual(self.mirror.scan("imports")["imports"]["files"], 0)

    def test_a_newer_export_upserts_and_leaves_nawa_chats_and_local_memory_alone(self):
        self.drop("first.zip", export_zip([conv(C1, "نقاش الكاش", 2)], [PROJECT], MEMORIES))
        self.mirror.scan("imports")
        hub = self.hub_conversation()
        with self.arc.db() as con:                                                      # المالك حرّر ذاكرة الحساب في اللوحة، وأكمل محادثة التصدير فيها
            con.execute("UPDATE memory_files SET content = 'نسختي المحلية', edited_at = '2026-12-02' WHERE path = ?", (exports.ACCOUNT_MEMORY_PATH,))
            con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, seq, meta_json) VALUES ('hx', ?, 'human', 'تكملة في اللوحة', 99, ?)",
                        (C1, json.dumps({"origin": "hub"})))
        newer = [{"account_uuid": "acc-1", "conversations_memory": "نسخة سحابية أحدث.", "project_memories": {P1: "المشروع Django + DRF + Celery."}}]
        self.drop("second.zip", export_zip([conv(C1, "نقاش الكاش (محدَّث)", 5, updated="2026-11-05T10:00:00Z"), conv(C2, "جديدة", 1)],
                                           [{**PROJECT, "prompt_template": "أجب بإيجاز."}], newer))
        r = self.mirror.scan("imports")["imports"]["results"][0]
        self.assertEqual((r["status"], r["conversations"], r["conversations_new"], r["memories_changed"]), ("imported", 2, 1, 2))
        self.assertEqual(self.q("SELECT name FROM conversations WHERE uuid = ?", C1)[0]["name"], "نقاش الكاش (محدَّث)")
        rows = self.msgs(C1)
        self.assertEqual((len(rows), rows[-1]["id"]), (6, "hx"))                        # خمس من التصدير + رسالة اللوحة باقية بعدها
        self.assertEqual(self.q("SELECT prompt_template FROM projects WHERE uuid = ?", P1)[0]["prompt_template"], "أجب بإيجاز.")
        self.assertEqual(self.q("SELECT content FROM memory_files WHERE path = ?", exports.ACCOUNT_MEMORY_PATH)[0]["content"], "نسختي المحلية")
        rev = self.q("SELECT content, source FROM memory_revisions WHERE scope = 'file' AND key = ?", exports.ACCOUNT_MEMORY_PATH)
        self.assertIn({"content": "نسخة سحابية أحدث.", "source": "import"}, rev)        # الوارد محفوظ مراجعةً
        self.assertEqual(self.q("SELECT content FROM project_memories WHERE project_uuid = ?", P1)[0]["content"], "المشروع Django + DRF + Celery.")
        self.assertEqual((self.q("SELECT * FROM conversations WHERE uuid = ?", HUBC), self.msgs(HUBC)), hub)
        older = self.drop("third.zip", export_zip([conv(C1, "نسخة قديمة", 1, updated="2026-10-01T00:00:00Z")]))
        r = self.mirror.scan("imports")["imports"]["results"][0]
        self.assertEqual((r["status"], older.exists()), ("imported", False))
        self.assertEqual(self.q("SELECT name FROM conversations WHERE uuid = ?", C1)[0]["name"], "نقاش الكاش (محدَّث)")       # الأقدم لا يكتب فوق الأحدث

    def test_broken_files_go_to_failed_and_do_not_block_the_rest(self):
        self.drop("garbage.zip", b"this is not a zip")
        self.drop("no-members.zip", export_zip())
        self.drop("good.zip", export_zip([conv(C1, "سليمة", 1)]))
        (self.imports / "notes.txt").write_text("ليس ZIP")
        (self.imports / ".upload-partial.zip").write_bytes(b"x")
        st = self.mirror.scan("imports")["imports"]
        self.assertEqual((st["files"], st["imported"], st["failed"]), (3, 1, 2))
        self.assertEqual(sorted(p.name for p in (self.imports / "failed").iterdir()), ["garbage.zip", "no-members.zip"])
        self.assertEqual(sorted(p.name for p in self.imports.iterdir() if p.is_file()), [".upload-partial.zip", "notes.txt"])
        self.assertEqual(self.mirror.scan("imports")["imports"]["files"], 0)             # الفاشل لا يُعاد في كل مسح
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM conversations")[0]["n"], 1)

    def test_a_split_export_set_is_imported_together_once(self):
        def part(name, payload):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr(name, json.dumps(payload, ensure_ascii=False))
            return buf.getvalue()
        a = part("conversations.json", [conv(C1, "من المجموعة", 2)])
        b = part("memories.json", {"account_uuid": "acc-1", "memory_files": [{"path": "/preferences.md", "content": "موجز", "updated_at": "2026-11-01"}],
                                   "project_memories": {P1: "ذاكرة المشروع"}})
        self.drop("conversations-001.zip", a)
        self.drop("memories-001.zip", b)
        st = self.mirror.scan("imports")["imports"]
        self.assertEqual((st["files"], st["imported"], st["results"][0]["status"], st["results"][0]["conversations_new"]), (2, 2, "imported", 1))
        self.assertEqual(sorted(p.name for p in (self.imports / "done").iterdir()), ["conversations-001.zip", "memories-001.zip"])
        self.assertEqual(self.q("SELECT path, source FROM memory_files"), [{"path": "/preferences.md", "source": "export"}])
        self.drop("conversations-001.zip", a)
        self.drop("memories-001.zip", b)
        again = self.mirror.scan("imports")["imports"]
        self.assertEqual((again["imported"], again["duplicates"]), (0, 2))
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM messages")[0]["n"], 2)

    def test_memory_records_accepts_the_known_shapes(self):
        got = list(exports.memory_records([{"account_uuid": "a", "conversations_memory": " ", "memory_files": [{"path": "/x.md", "content": "c"}, "junk"],
                                             "project_memories": {"p": "t", "q": 5}}, "junk"], "sync"))
        self.assertEqual(got, [("memory_file", {"path": "/x.md", "content": "c"}, {"account_uuid": "a", "source": "sync"}),
                               ("project_memory", "t", {"account_uuid": "a", "source": "sync", "project_uuid": "p"})])
        self.assertEqual(list(exports.memory_records({"conversations_memory": "م"}))[0][1]["path"], exports.ACCOUNT_MEMORY_PATH)


# ── الذاكرة بمصادرها ومفتاح الحقن (FR-405) ──────────────────────────────────────────────────────────────────
class MemorySources(ta.ChatBase):
    def test_sources_are_grouped_and_a_switched_off_source_is_not_injected(self):
        e = self.e
        with self.arc.db() as con:
            con.execute("INSERT INTO memory_files (path, content, source) VALUES ('/sync/note.md', 'ملاحظة من الإضافة', 'sync')")
        self.chat.write_memory("file", "/mine.md", "ذاكرتي المكتوبة في اللوحة")
        ov = {s["id"]: s for s in state.memory_overview(self.arc, self.gm)["sources"]}
        self.assertEqual([s for s in ov], ["local", "export", "sync"])
        self.assertEqual({i["key"] for i in ov["local"]["items"]}, {"GLOBAL_MEMORY.md", "/mine.md"})
        self.assertEqual({i["key"] for i in ov["export"]["items"]}, {"/preferences.md", f"/projects/{e.tc.P1}/areas/x.md", e.tc.P1})
        self.assertEqual(([i["key"] for i in ov["sync"]["items"]], ov["sync"]["inject"], ov["sync"]["files"]), (["/sync/note.md"], True, 1))

        def ctx():
            with self.arc.db() as con:
                return self.chat.build_context(con, e.tc.P1)["text"]
        full = ctx()
        for needle in ("أفضّل الإجابات بالعربية", "ذاكرتي المكتوبة في اللوحة", "تفضيل الحساب: موجز", "Django + DRF", "ملف ذاكرة خاص بالمشروع", "ملاحظة من الإضافة"):
            self.assertIn(needle, full, needle)
        self.assertEqual(state.set_memory_inject(self.arc, "export", False), {"source": "export", "inject": False})
        no_export = ctx()
        for needle in ("تفضيل الحساب: موجز", "Django + DRF", "ملف ذاكرة خاص بالمشروع"):
            self.assertNotIn(needle, no_export, needle)
        for needle in ("أفضّل الإجابات بالعربية", "ذاكرتي المكتوبة في اللوحة", "ملاحظة من الإضافة", "أجب كمهندس معماري."):
            self.assertIn(needle, no_export, needle)                                    # تعليمات المشروع ليست ذاكرة: تبقى
        self.chat.write_memory("project", e.tc.P1, "ذاكرة المشروع بعد تحريري")           # التحرير يجعلها محلية
        self.assertIn("ذاكرة المشروع بعد تحريري", ctx())
        state.set_memory_inject(self.arc, "local", False)
        state.set_memory_inject(self.arc, "sync", False)
        none = ctx()
        for needle in ("أفضّل الإجابات بالعربية", "ذاكرتي المكتوبة في اللوحة", "ملاحظة من الإضافة", "ذاكرة المشروع بعد تحريري"):
            self.assertNotIn(needle, none, needle)
        state.set_memory_inject(self.arc, "export", True)
        self.assertIn("تفضيل الحساب: موجز", ctx())
        self.assertFalse({s["id"]: s["inject"] for s in state.memory_overview(self.arc, self.gm)["sources"]}["local"])
        for bad in (("unknown", True), ("export", "yes"), ("export", None)):
            with self.assertRaises(am.ArchiveError, msg=str(bad)):
                state.set_memory_inject(self.arc, *bad)

    def test_an_existing_database_gains_the_columns_without_losing_rows(self):
        with self.arc.db() as con:
            cols = {r[1] for r in con.execute("PRAGMA table_info(memory_files)")} | {r[1] for r in con.execute("PRAGMA table_info(project_memories)")}
            self.assertIn("source", cols)
            self.assertEqual(con.execute("SELECT source FROM memory_files WHERE path = '/preferences.md'").fetchone()[0], "export")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM sync_files").fetchone()[0], 0)


# ── المسارات والإعداد والاستطلاع ─────────────────────────────────────────────────────────────────────────────
class Routes(Base):
    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        self.app = FastAPI()
        self.router = sync_routes.build_router(self.arc, self.data, self.gm, lambda: self.own, False, self.mnt)
        self.app.include_router(self.router)
        self.mirror = self.router.mirror

    def call(self, method, path, body=None, query="", raw=None):
        st, out = ta.chat_env().tc.call(self.app, method, path, raw if raw is not None else (json.dumps(body) if body is not None else b""), query)
        return st, (json.loads(out) if out[:1] in (b"{", b"[") else out)

    def test_status_scan_and_config(self):
        self.session(SESSION)
        self.drop("e.zip", export_zip([conv(C1, "تصدير", 2)], None, MEMORIES))
        st, s = self.call("GET", "/api/sync/status")
        self.assertEqual((st, s["config"]["sync_on_open"], s["config"]["sync_code_interval_s"], s["imports"]["pending"], s["code"]["conversations"]),
                         (200, True, 0, ["e.zip"], 0))
        self.assertEqual([(r["label"], r["exists"]) for r in s["code"]["roots"]], [("WSL", True)])
        self.assertIsNone(self.mirror.poller.thread)                                    # الاستطلاع لا يبدأ إلا في الخادم الحقيقي
        st, r = self.call("POST", "/api/sync/scan", {})
        self.assertEqual((st, r["code"]["messages"], r["imports"]["imported"]), (200, 4, 1))
        st, r = self.call("POST", "/api/sync/scan", {"what": "code"})
        self.assertEqual((st, list(r), r["code"]["messages"]), (200, ["code"], 0))
        self.assertEqual(self.call("POST", "/api/sync/scan", {"what": "everything"})[0], 400)
        st, s = self.call("GET", "/api/sync/status")
        self.assertEqual((s["code"]["conversations"], s["code"]["files"], s["imports"]["pending"], s["imports"]["imported_files"]), (1, 1, [], 1))
        st, c = self.call("PUT", "/api/sync/config", {"sync_code_interval_s": 60, "sync_on_open": False})
        self.assertEqual((st, c["sync_code_interval_s"], c["sync_on_open"], c["sync_imports_interval_s"]), (200, 60, False, 0))
        self.assertEqual(json.loads((self.data / "sync.json").read_text())["sync_code_interval_s"], 60)
        for bad in ({"sync_code_interval_s": 5}, {"sync_code_interval_s": -1}, {"sync_code_interval_s": "60"}, {"sync_on_open": 1}, {"nope": 1},
                    {"code_dirs": "x"}, {"code_dirs": ["relative"]}, {"sync_imports_interval_s": 10 ** 9}):
            self.assertEqual(self.call("PUT", "/api/sync/config", bad)[0], 400, str(bad))
        self.assertEqual(self.call("PUT", "/api/sync/config", {"code_dirs": [str(self.dir / "missing")]})[0], 404)
        self.assertEqual(ta.chat_env().tc.call(self.app, "POST", "/api/sync/scan", b"{bad")[0], 400)

    def test_upload_lands_in_the_same_folder_and_pipeline(self):
        blob = export_zip([conv(C1, "مرفوع", 3)], [PROJECT], MEMORIES)
        st, r = self.call("POST", "/api/sync/imports/upload", raw=blob, query="filename=..%2F..%2Fmy%20export%20(1).zip")
        self.assertEqual((st, r["filename"], r["size"], r["imports"]["imported"], r["imports"]["results"][0]["conversations_new"]),
                         (200, "my export (1).zip", len(blob), 1, 1))
        self.assertEqual([p.name for p in (self.imports / "done").iterdir()], ["my export (1).zip"])
        self.assertEqual([p.name for p in self.imports.iterdir() if p.is_file()], [])    # لا ملف مؤقت باقٍ
        st, r = self.call("POST", "/api/sync/imports/upload", raw=blob, query="filename=again.zip")
        self.assertEqual((st, r["imports"]["duplicates"], r["imports"]["imported"]), (200, 1, 0))
        for name in ("", "x.txt", "bad%00.zip", ".hidden.zip", "a%2Fb%3Cc%3E.zip"):
            self.assertEqual(self.call("POST", "/api/sync/imports/upload", raw=blob, query="filename=" + name)[0], 400, name)
        self.assertEqual(self.call("POST", "/api/sync/imports/upload", raw=b"", query="filename=empty.zip")[0], 400)
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM conversations")[0]["n"], 1)

    def test_memory_routes_and_ui_file(self):
        self.gm.parent.mkdir(parents=True, exist_ok=True)
        self.gm.write_text("ذاكرة عامة", encoding="utf-8")
        st, m = self.call("GET", "/api/sync/memory")
        self.assertEqual((st, [s["id"] for s in m["sources"]], m["sources"][0]["files"]), (200, ["local", "export", "sync"], 1))
        self.assertEqual(self.call("PUT", "/api/sync/memory/sources/sync", {"inject": False}), (200, {"source": "sync", "inject": False}))
        self.assertFalse(self.call("GET", "/api/sync/memory")[1]["sources"][2]["inject"])
        self.assertEqual(self.call("PUT", "/api/sync/memory/sources/other", {"inject": False})[0], 404)
        self.assertEqual(self.call("PUT", "/api/sync/memory/sources/sync", {"inject": "no"})[0], 400)
        st, js = self.call("GET", "/sync-ui.js")
        self.assertEqual((st, js), (200, Path(HUB, "static", "sync.js").read_bytes()))

    def test_polling_is_off_by_default_and_runs_only_when_an_interval_is_set(self):
        self.session(SESSION)
        ran = []
        poller = state.Poller(self.mirror._intervals, ran.append)
        self.assertEqual((poller.run_once(1000.0), poller.run_once(99999.0), ran), ([], [], []))           # الافتراضي: معطّل
        self.mirror.config.save({"sync_code_interval_s": 60})
        self.assertEqual(poller.run_once(100000.0), [])                                 # أول دورة تبدأ العدّ
        self.assertEqual(poller.run_once(100059.0), [])
        self.assertEqual((poller.run_once(100061.0), ran), (["code"], ["code"]))
        self.assertEqual(poller.run_once(100062.0), [])
        real = state.Poller(self.mirror._intervals, lambda name: self.mirror.scan(name))
        real.run_once(0.0)
        real.run_once(61.0)
        self.assertEqual(len(self.msgs(S1)), 4)                                         # الدورة مسحت فعلاً
        boom = state.Poller(lambda: {"code": 30}, lambda name: 1 / 0)
        boom.run_once(0.0)
        self.assertEqual(boom.run_once(31.0), ["code"])                                 # خطأ في الدورة لا يُسقط الخيط

    def test_concurrent_scans_are_refused_not_interleaved(self):
        self.assertTrue(self.mirror.code.lock.acquire(blocking=False))
        try:
            with self.assertRaises(am.ArchiveError) as cm:
                self.mirror.code.scan()
            self.assertEqual(cm.exception.status, 409)
            st, r = self.call("POST", "/api/sync/scan", {"what": "all"})
            self.assertEqual((st, r["code"]["busy"], "imported" in r["imports"]), (200, True, True))
        finally:
            self.mirror.code.lock.release()


class Boundaries(unittest.TestCase):
    def test_dependency_direction_and_no_network(self):
        files = sorted(Path(HUB, "sync").glob("*.py"))
        self.assertGreaterEqual(len(files), 5)
        for f in files:
            mods = imports_of(f)
            self.assertFalse(mods & {"chat_module", "agent", "server", "mcp_client", "project_tools"}, f.name)
            self.assertFalse(mods & {"urllib", "http", "socket", "ssl", "requests", "httpx", "subprocess"}, f.name)      # G-08: لا شبكة ولا عمليات
            if f.name != "routes.py":
                self.assertNotIn("fastapi", mods, f.name)
        for name in ("chat_module.py", "archive_module.py"):
            self.assertNotIn("sync", imports_of(Path(HUB, name)), name)
        for f in sorted(Path(HUB, "agent").glob("*.py")) + sorted(Path(HUB, "providers").glob("*.py")) + sorted(Path(HUB, "mcp_client").glob("*.py")):
            self.assertNotIn("sync", imports_of(f), f.name)

    def test_caps(self):
        self.assertLessEqual(len(Path(HUB, "chat_module.py").read_text(encoding="utf-8").splitlines()), 2650)


if __name__ == "__main__":
    unittest.main()
