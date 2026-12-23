"""المواصفة 004 — خلفية مساحة العمل (‎workspace/‎)، offline كله: مشروع مؤقت، مستودع Git مؤقت، ونداءات ASGI مباشرة.

- Roots / Tree / ReadWrite / FsOps: FR-101…105 (AC-1.1…1.3).   PathMatrix: مصفوفة المسارات على كل مسار.   LoopGuard: FR-110.
- SearchPython / SearchRg / SearchParity: FR-106 و FR-107 (AC-1.4): المحرّك القياسي، محرّك ‎rg‎ بسكربت وهمي، والتطابق مع ‎rg‎ حقيقي إن وُجد.
- GitRead / GitWrite: FR-108 و FR-109 (AC-1.5) على مستودع مؤقت حقيقي؛ والفحص الثابت للأوامر الممنوعة.
- Boundaries: اتجاه الاعتماد (G-03) وغياب ‎shell=True‎ (G-05).

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_workspace‎
"""
import ast
import asyncio
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HERE, HUB):
    if p not in sys.path:
        sys.path.insert(0, p)

from workspace import WorkspaceError, files, routes, search  # noqa: E402
from workspace import git as wgit  # noqa: E402

SECRET = "sk-test-WORKSPACE-SECRET-0000"
PORT = 4398
HUB_HEADER = {"x-claude-hub": "1"}


def asgi(app, method, path, body=None, query=None, headers=None, client="127.0.0.1", host=f"127.0.0.1:{PORT}", timeout=60.0):
    """طلب HTTP واحد على تطبيق ASGI بلا مقبس ⇒ (الحالة، الجسم محلَّلاً إن كان JSON، ترويسات الرد)."""
    raw = b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8"))
    qs = urllib.parse.urlencode(query or {}) if not isinstance(query, str) else query
    hdrs = {"host": host, "content-length": str(len(raw)), **{k.lower(): v for k, v in (headers or {}).items()}}
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
             "query_string": qs.encode(), "root_path": "", "client": (client, 5555), "server": ("127.0.0.1", PORT),
             "headers": [(k.encode(), v.encode()) for k, v in hdrs.items() if v is not None]}
    out = {"status": None, "headers": {}, "body": b""}

    async def run():
        sent = False

        async def receive():
            nonlocal sent
            if sent:
                await asyncio.sleep(3600)
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                out["status"], out["headers"] = msg["status"], {k.decode().lower(): v.decode() for k, v in msg["headers"]}
            elif msg["type"] == "http.response.body":
                out["body"] += msg.get("body", b"")
        await asyncio.wait_for(app(scope, receive, send), timeout)           # رد لا ينتهي (بث عالق) يُفشل الاختبار ولا يعلّقه
    asyncio.run(run())
    data = out["body"]
    if out["headers"].get("content-type", "").startswith("application/json"):
        data = json.loads(data or b"null")
    return out["status"], data, out["headers"]


def git(repo: Path, *args, check=True):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-C", str(repo), *args], capture_output=True, check=check)


def make_project(base: Path) -> Path:
    """مشروع صغير: ملفات عادية، سرّ في ‎.env‎، مجلد ضجيج، روابط رمزية (داخلية وخارجة)، وملف خارج الجذر."""
    p = base / "proj"
    (p / "src" / "pkg").mkdir(parents=True)
    (p / "node_modules" / "lib").mkdir(parents=True)
    (p / "build").mkdir()
    (p / "src" / "app.py").write_text("def main():\n    return 'مرحبا'\n", encoding="utf-8")
    (p / "src" / "pkg" / "util.py").write_text("VALUE = 1\n", encoding="utf-8")
    (p / "README.md").write_text("# مشروع\n\nسطر ثانٍ\n", encoding="utf-8")
    (p / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    (p / "logo.bin").write_bytes(b"\x89PNG\x00\x01\x02" * 10)
    (p / "latin.txt").write_bytes("caf\xe9\n".encode("latin-1"))
    (p / ".env").write_text(f"API_KEY={SECRET}\n", encoding="utf-8")
    (p / ".gitignore").write_text("build/\n*.log\n", encoding="utf-8")
    (p / "build" / "out.js").write_text("x\n", encoding="utf-8")
    (p / "debug.log").write_text("log\n", encoding="utf-8")
    (p / "node_modules" / "lib" / "index.js").write_text("module.exports = 1\n", encoding="utf-8")
    (base / "outside.txt").write_text(f"outside {SECRET}\n", encoding="utf-8")
    os.symlink(p / "src" / "app.py", p / "inside-link.py")
    os.symlink(base / "outside.txt", p / "escape-link.txt")
    os.symlink(base, p / "escape-dir")
    return p


class Base(unittest.TestCase):
    GIT = False

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ws-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.proj = make_project(self.dir)
        if self.GIT:
            subprocess.run(["git", "init", "-q", "-b", "main", str(self.proj)], check=True)
            git(self.proj, "config", "user.name", "t")
            git(self.proj, "config", "user.email", "t@x")
        self.other = self.dir / "other"
        self.other.mkdir()
        self.loop = False
        self.registered = [{"root": str(self.proj), "label": "مشروع", "source": "project"}]
        from fastapi import FastAPI
        self.app = FastAPI()
        self.router = routes.build_router(lambda: self.registered, lambda real: self.loop, PORT)
        self.app.include_router(self.router)
        self.ws = self.router.workspace
        self.root = str(self.proj)

    def get(self, url, /, **query):
        st, body, _ = asgi(self.app, "GET", url, query={"root": self.root, **query})
        return st, body

    def send(self, method, url, /, **body):
        st, data, _ = asgi(self.app, method, url, {"root": self.root, **body}, headers=HUB_HEADER)
        return st, data

    def post(self, url, /, **body):
        return self.send("POST", url, **body)

    def put(self, url, /, **body):
        return self.send("PUT", url, **body)

    def read(self, rel):
        st, body = self.get("/api/workspace/file", path=rel)
        self.assertEqual(st, 200, body)
        return body

    def snapshot(self):
        """كل ما على القرص تحت المجلد المؤقت (المسار ⇒ بايتات أو هدف رابط)، لإثبات أن المرفوض لم يغيّر شيئاً."""
        out = {}
        for base, dirs, names in os.walk(self.dir):
            dirs[:] = [d for d in dirs if d != ".git" and not os.path.islink(os.path.join(base, d))]
            for n in names + [d for d in os.listdir(base) if os.path.islink(os.path.join(base, d))]:
                f = os.path.join(base, n)
                out[os.path.relpath(f, self.dir)] = os.readlink(f) if os.path.islink(f) else Path(f).read_bytes()
        return out


class RootsTest(Base):
    def test_only_registered_roots_are_served(self):
        self.registered += [{"root": str(self.proj) + "/", "label": "مكرر"}, {"root": "/", "label": "الجذر"}, {"root": "", "label": "فارغ"},
                            {"root": str(self.dir / "gone"), "source": "folder"}, {"root": "a\x00b"}]
        st, body = self.get("/api/workspace/roots")
        self.assertEqual(st, 200)
        self.assertEqual([(r["root"], r["label"], r["source"], r["exists"], r["repo"], r["handoff_running"]) for r in body["roots"]],
                         [(str(self.proj), "مشروع", "project", True, False, False), (str(self.dir / "gone"), "gone", "folder", False, False, False)])
        for bad in (str(self.other), str(self.dir), "/", "", str(self.proj / "src"), "/etc", str(self.dir / "gone")):
            for path, q in (("/api/workspace/tree", {}), ("/api/workspace/file", {"path": "README.md"})):
                st, body, _ = asgi(self.app, "GET", path, query={"root": bad, **q})
                self.assertIn(st, (400, 404), (bad, path))
            st, _, _ = asgi(self.app, "PUT", "/api/workspace/file", {"root": bad, "path": "x.txt", "content": "x", "create": True}, headers=HUB_HEADER)
            self.assertIn(st, (400, 404), bad)
        self.assertFalse((self.other / "x.txt").exists() or (self.dir / "x.txt").exists())
        self.loop = True
        self.assertTrue(self.get("/api/workspace/roots")[1]["roots"][0]["handoff_running"])


class Tree(Base):
    GIT = True

    def names(self, path="."):
        st, body = self.get("/api/workspace/tree", path=path)
        self.assertEqual(st, 200, body)
        return body

    def test_one_level_with_flags_and_order(self):
        body = self.names()
        self.assertEqual((body["path"], body["truncated"]), (".", False))
        by = {e["name"]: e for e in body["entries"]}
        self.assertEqual([e["name"] for e in body["entries"]][:4], [".git", "build", "node_modules", "src"])       # المجلدات أولاً
        self.assertEqual([e["name"] for e in body["entries"] if e["type"] == "file"], sorted((n for n, e in by.items() if e["type"] == "file"), key=str.casefold))
        self.assertEqual((by["src"]["type"], by["src"]["locked"], "size" in by["src"]), ("dir", False, False))
        self.assertEqual((by["README.md"]["type"], by["README.md"]["size"], by["README.md"]["locked"]), ("file", len("# مشروع\n\nسطر ثانٍ\n".encode()), False))
        self.assertTrue(by[".env"]["locked"])                                           # يُسرد باسمه مقفلاً
        self.assertEqual((by[".git"]["locked"], by[".git"]["noisy"]), (True, True))
        self.assertTrue(by["node_modules"]["noisy"])
        self.assertEqual((by["build"].get("ignored"), by["debug.log"].get("ignored"), by["src"].get("ignored")), (True, True, None))
        self.assertEqual((by["inside-link.py"]["symlink"], by["inside-link.py"]["type"], by["inside-link.py"]["locked"]), (True, "file", False))
        self.assertEqual((by["escape-link.txt"]["locked"], by["escape-dir"]["locked"]), (True, True))       # رابط يخرج من الجذر
        self.assertNotIn(SECRET, json.dumps(body))
        sub = self.names("src")
        self.assertEqual([(e["name"], e["path"], e["type"]) for e in sub["entries"]], [("pkg", "src/pkg", "dir"), ("app.py", "src/app.py", "file")])
        self.assertEqual(self.names("node_modules")["entries"][0]["path"], "node_modules/lib")          # الضجيج يُفتح بطلب صريح

    def test_refusals_and_cap(self):
        for path, want in ((".git", 403), (".git/objects", 403), ("..", 403), ("../other", 403), (str(self.other), 403), ("escape-dir", 403),
                           ("missing", 404), ("README.md", 404), ("src/../../other", 403)):
            st, body = self.get("/api/workspace/tree", path=path)
            self.assertEqual(st, want, (path, body))
        with mock.patch.object(files, "MAX_ENTRIES", 3):
            body = self.names()
        self.assertEqual((len(body["entries"]), body["truncated"]), (3, True))

    def test_outside_a_repository_nothing_is_marked_ignored(self):
        shutil.rmtree(self.proj / ".git")
        self.assertFalse(any(e.get("ignored") for e in self.names()["entries"]))


class ReadWrite(Base):
    def test_read_text_with_sha_eol_and_mode(self):
        os.chmod(self.proj / "src" / "app.py", 0o755)
        b = self.read("src/app.py")
        raw = (self.proj / "src" / "app.py").read_bytes()
        self.assertEqual((b["editable"], b["content"], b["sha"], b["eol"], b["mode"], b["size"], b["path"]),
                         (True, raw.decode(), files.sha_of(raw), "lf", 0o755, len(raw), "src/app.py"))
        self.assertEqual(self.read("win.txt")["eol"], "crlf")
        self.assertEqual(self.read("inside-link.py")["path"], "src/app.py")              # رابط داخلي: يُقرأ هدفه

    def test_binary_large_and_non_utf8_are_described_not_served(self):
        (self.proj / "big.txt").write_bytes(b"a" * (files.MAX_EDIT_BYTES + 1))
        for rel, reason in (("logo.bin", "binary"), ("latin.txt", "encoding"), ("big.txt", "large")):
            b = self.read(rel)
            self.assertEqual((b["editable"], b["reason"], "content" in b, "sha" in b), (False, reason, False, False), rel)

    def test_stale_sha_is_a_conflict_and_the_disk_is_untouched(self):
        f = self.proj / "README.md"
        seen = self.read("README.md")
        f.write_text("تعديل من خارج المحرر\n", encoding="utf-8")                            # تغيّر على القرص بعد القراءة
        before = self.snapshot()
        st, body = self.put("/api/workspace/file", path="README.md", content="نسخة المحرر\n", expect_sha=seen["sha"])
        self.assertEqual(st, 409)
        self.assertEqual((body["detail"]["conflict"], body["detail"]["sha"], body["detail"]["path"]), (True, files.sha_of(f.read_bytes()), "README.md"))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.put("/api/workspace/file", path="README.md", content="x")[0], 400)             # لا كتابة عمياء فوق قائم
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.put("/api/workspace/file", path="README.md", content="x", expect_sha="")[0], 400)
        self.assertEqual(self.snapshot(), before)
        # بعد نافذة التعارض: إما البصمة الحالية التي أعادها الرفض («قارنتُ وأكتب فوقه»)، أو force الصريح
        st, ok = self.put("/api/workspace/file", path="README.md", content="نسخة المحرر\n", expect_sha=body["detail"]["sha"])
        self.assertEqual((st, f.read_text(encoding="utf-8")), (200, "نسخة المحرر\n"))
        st, ok = self.put("/api/workspace/file", path="README.md", content="بالقوة\n", expect_sha="0" * 64, force=True)
        self.assertEqual((st, f.read_text(encoding="utf-8")), (200, "بالقوة\n"))

    def test_write_is_atomic_keeps_mode_and_returns_the_new_sha(self):
        f = self.proj / "src" / "app.py"
        os.chmod(f, 0o750)
        seen = self.read("src/app.py")
        new = "def main():\r\n    return 2\r\n"
        st, body = self.put("/api/workspace/file", path="src/app.py", content=new, expect_sha=seen["sha"])
        self.assertEqual(st, 200, body)
        self.assertEqual(f.read_bytes(), new.encode())                                   # نهاية السطر كما أرسلها المحرر
        self.assertEqual((body["sha"], body["created"], body["eol"], body["size"]), (files.sha_of(new.encode()), False, "crlf", len(new)))
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o750)
        self.assertEqual([n for n in os.listdir(f.parent) if n.startswith(".nawa-")], [])
        st, body2 = self.put("/api/workspace/file", path="src/app.py", content="x = 1\n", expect_sha=body["sha"])       # البصمة المعادة تصلح للحفظ التالي
        self.assertEqual(st, 200)
        with mock.patch("os.replace", side_effect=OSError(28, "No space left on device")):
            st, err = self.put("/api/workspace/file", path="src/app.py", content="y = 2\n", expect_sha=body2["sha"])
        self.assertEqual((st, f.read_text()), (409, "x = 1\n"))
        self.assertEqual([n for n in os.listdir(f.parent) if n.startswith(".nawa-")], [])                # الفشل لا يترك ملفاً مؤقتاً

    def test_new_files_need_create_and_limits_hold(self):
        self.assertEqual(self.put("/api/workspace/file", path="new/deep/a.txt", content="x")[0], 404)
        st, body = self.put("/api/workspace/file", path="new/deep/a.txt", content="جديد\n", create=True)
        self.assertEqual((st, body["created"], body["path"], (self.proj / "new" / "deep" / "a.txt").read_text(encoding="utf-8")), (200, True, "new/deep/a.txt", "جديد\n"))
        self.assertEqual(self.put("/api/workspace/file", path="new/deep/a.txt", content="x", create=True)[0], 409)
        self.assertEqual(self.put("/api/workspace/file", path="src", content="x", create=True)[0], 409)
        self.assertEqual(self.put("/api/workspace/file", path="big.txt", content="a" * (files.MAX_EDIT_BYTES + 1), create=True)[0], 413)
        self.assertEqual(self.put("/api/workspace/file", path="n.txt", content=5, create=True)[0], 400)
        self.assertFalse((self.proj / "big.txt").exists() or (self.proj / "n.txt").exists())


class FsOps(Base):
    def test_create_rename_and_delete(self):
        st, body = self.post("/api/workspace/fs/create", path="docs", kind="dir")
        self.assertEqual((st, body["type"], (self.proj / "docs").is_dir()), (200, "dir", True))
        st, body = self.post("/api/workspace/fs/create", path="docs/a.md")
        self.assertEqual((st, body["type"], (self.proj / "docs" / "a.md").read_text()), (200, "file", ""))
        for path, kind in (("docs", "dir"), ("docs/a.md", "file"), ("README.md", "dir")):
            self.assertEqual(self.post("/api/workspace/fs/create", path=path, kind=kind)[0], 409, path)
        self.assertEqual(self.post("/api/workspace/fs/create", path="x", kind="socket")[0], 400)
        st, body = self.post("/api/workspace/fs/rename", **{"from": "docs/a.md", "to": "docs/sub/b.md"})
        self.assertEqual((st, body["from"], body["path"], (self.proj / "docs" / "sub" / "b.md").exists(), (self.proj / "docs" / "a.md").exists()),
                         (200, "docs/a.md", "docs/sub/b.md", True, False))
        st, body = self.post("/api/workspace/fs/rename", **{"from": "docs", "to": "handbook"})
        self.assertEqual((st, body["type"], (self.proj / "handbook" / "sub" / "b.md").exists()), (200, "dir", True))
        self.assertEqual(self.post("/api/workspace/fs/rename", **{"from": "handbook", "to": "src"})[0], 409)               # الهدف قائم
        self.assertEqual(self.post("/api/workspace/fs/rename", **{"from": "missing", "to": "m2"})[0], 404)
        self.assertEqual(self.post("/api/workspace/fs/rename", **{"from": "handbook", "to": "handbook/inner"})[0], 409)    # إلى داخل نفسه

    def test_delete_needs_confirmation_and_recursion_is_explicit(self):
        before = self.snapshot()
        st, body = self.post("/api/workspace/fs/delete", path="README.md")
        self.assertEqual((st, body["detail"]["needs_confirm"], body["detail"]["type"]), (409, True, "file"))
        st, body = self.post("/api/workspace/fs/delete", path="src", confirm=True)
        self.assertEqual((st, body["detail"]["needs_recursive"], body["detail"]["entries"]), (409, True, 3))
        self.assertEqual(self.post("/api/workspace/fs/delete", path="src", confirm="yes", recursive=True)[0], 409)         # التأكيد قيمة منطقية صريحة
        self.assertEqual(self.snapshot(), before)
        st, body = self.post("/api/workspace/fs/delete", path="README.md", confirm=True)
        self.assertEqual((st, body["deleted"], (self.proj / "README.md").exists()), (200, 1, False))
        st, body = self.post("/api/workspace/fs/delete", path="src", confirm=True, recursive=True)
        self.assertEqual((st, body["deleted"], (self.proj / "src").exists()), (200, 4, False))
        (self.proj / "empty").mkdir()
        self.assertEqual(self.post("/api/workspace/fs/delete", path="empty", confirm=True)[0], 200)                        # الفارغ بلا recursive
        self.assertEqual(self.post("/api/workspace/fs/delete", path="missing", confirm=True)[0], 404)

    def test_what_is_never_touched(self):
        (self.proj / "conf").mkdir()
        (self.proj / "conf" / "id_rsa").write_text(SECRET)
        (self.proj / "vendor" / "lib" / ".git").mkdir(parents=True)
        before = self.snapshot()
        for path in (".", "", ".env", "conf", "conf/id_rsa", "vendor", "vendor/lib/.git", "escape-link.txt", "inside-link.py", "escape-dir", "../outside.txt"):
            st, body = self.post("/api/workspace/fs/delete", path=path, confirm=True, recursive=True)
            self.assertIn(st, (400, 403), (path, body))
        for src, dst in ((".env", "env.txt"), ("README.md", ".env"), ("README.md", "../other/r.md"), ("README.md", ".git/r.md"), ("src", "escape-dir/src"),
                         (".", "x"), ("inside-link.py", "l.py"), ("README.md", "conf/credentials.json"), ("README.md", "new/.ssh/r.md")):
            st, body = self.post("/api/workspace/fs/rename", **{"from": src, "to": dst})
            self.assertIn(st, (400, 403), (src, dst, body))
        for path, kind in ((".env.local", "file"), (".git/hooks/x", "file"), ("../other/d", "dir"), ("escape-dir/d", "dir"), ("a/.ssh", "dir")):
            st, body = self.post("/api/workspace/fs/create", path=path, kind=kind)
            self.assertIn(st, (400, 403), (path, body))
        self.assertEqual(self.snapshot(), before)


class PathMatrix(Base):
    """AC-1.1 و AC-1.2 — كل مسار ملفات يرفض المسار الخارج والحساس و ‎.git‎، ولا يعيد بايتاً منها ولا يغيّر شيئاً."""
    BAD = ("../outside.txt", "src/../../outside.txt", "escape-link.txt", "escape-dir/outside.txt", ".env", ".git/config", "\x00")

    def test_every_file_route_refuses_them(self):
        (self.proj / ".git").mkdir()
        (self.proj / ".git" / "config").write_text(f"[remote]\n url = https://u:{SECRET}@example.invalid/r.git\n")
        bad = self.BAD + (str(self.dir / "outside.txt"), str(self.proj / ".env"))
        before = self.snapshot()
        git_before = (self.proj / ".git" / "config").read_bytes()
        for path in bad:
            calls = [self.get("/api/workspace/file", path=path), self.get("/api/workspace/tree", path=path),
                     self.put("/api/workspace/file", path=path, content="x", force=True), self.put("/api/workspace/file", path=path, content="x", create=True),
                     self.post("/api/workspace/fs/create", path=path), self.post("/api/workspace/fs/rename", **{"from": path, "to": "moved.txt"}),
                     self.post("/api/workspace/fs/rename", **{"from": "README.md", "to": path}),
                     self.post("/api/workspace/fs/delete", path=path, confirm=True, recursive=True)]
            for i, (st, body) in enumerate(calls):
                self.assertIn(st, (400, 403, 404), (path, i, body))
                self.assertNotIn(SECRET, json.dumps(body, ensure_ascii=False), (path, i))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.proj / ".git" / "config").read_bytes(), git_before)

    def test_windows_style_and_encoded_paths_stay_inside(self):
        for path in ("C:\\Windows\\system32\\drivers\\etc\\hosts", "..\\outside.txt", "%2e%2e/outside.txt"):
            st, body = self.get("/api/workspace/file", path=path)
            self.assertIn(st, (403, 404), (path, body))
            self.assertNotIn(SECRET, json.dumps(body, ensure_ascii=False))


class LoopGuard(Base):
    def test_writes_are_refused_while_the_handoff_loop_runs(self):
        seen = self.read("README.md")
        self.loop = True
        before = self.snapshot()
        for st, body in (self.put("/api/workspace/file", path="README.md", content="x", expect_sha=seen["sha"]),
                         self.put("/api/workspace/file", path="n.txt", content="x", create=True), self.post("/api/workspace/fs/create", path="d", kind="dir"),
                         self.post("/api/workspace/fs/rename", **{"from": "README.md", "to": "R.md"}),
                         self.post("/api/workspace/fs/delete", path="README.md", confirm=True)):
            self.assertEqual(st, 409, body)
            self.assertIn("handoff", body["detail"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.get("/api/workspace/tree")[0], self.get("/api/workspace/file", path="README.md")[0]), (200, 200))        # القراءة تعمل
        self.loop = False
        self.assertEqual(self.put("/api/workspace/file", path="README.md", content="x", expect_sha=seen["sha"])[0], 200)

    def test_a_failing_loop_probe_does_not_break_reads(self):
        router = routes.build_router(lambda: self.registered, lambda real: 1 / 0, PORT)
        self.assertEqual(router.workspace.files.tree(self.root)["path"], ".")
        with self.assertRaises(WorkspaceError):
            router.workspace.files.read(str(self.other), "x")


def search_project(p: Path) -> None:
    (p / "src" / "long.txt").write_text("x" * 600 + " needle " + "y" * 300 + "\nNeedle again needle\n", encoding="utf-8")
    (p / "src" / "ar.txt").write_text("سطر عربي فيه مرحبا ثم مرحبا\nword words sword\n", encoding="utf-8")
    (p / ".github").mkdir()
    (p / ".github" / "ci.yml").write_text("name: needle\n", encoding="utf-8")
    (p / "conf").mkdir()
    (p / "conf" / "secrets.json").write_text('{"needle": "%s"}' % SECRET, encoding="utf-8")
    (p / ".env.example").write_text("needle=1\n", encoding="utf-8")
    (p / "logo.bin").write_bytes(b"\x00\x01needle\x00")
    (p / "node_modules" / "lib" / "index.js").write_text("needle\n", encoding="utf-8")
    (p / "build" / "out.js").write_text("needle\n", encoding="utf-8")
    (p / "debug.log").write_text("needle\n", encoding="utf-8")


class SearchBase(Base):
    GIT = True
    ENGINE = "python"

    def setUp(self):
        super().setUp()
        search_project(self.proj)

    def find(self, query, **kw):
        st, body = self.post("/api/workspace/search", query=query, engine=kw.pop("engine", self.ENGINE), **kw)
        self.assertEqual(st, 200, body)
        return body

    @staticmethod
    def lines(body):
        return [(f["path"], [m["line"] for m in f["matches"]]) for f in body["files"]]


class SearchPython(SearchBase):
    def test_matches_carry_line_column_and_ranges(self):
        b = self.find("needle")
        self.assertEqual((b["engine"], b["total"], b["files_count"], b["truncated"]), ("python", 4, 3, False))
        self.assertEqual(self.lines(b), [(".env.example", [1]), (".github/ci.yml", [1]), ("src/long.txt", [1, 2])])       # مرتبة بالمسار، والمخفي غير الحساس يظهر
        m = b["files"][2]["matches"][1]
        self.assertEqual((m["line"], m["col"], m["text"], m["ranges"]), (2, 1, "Needle again needle", [[0, 6], [13, 19]]))      # بلا حساسية حالة افتراضياً
        ar = self.find("مرحبا", include=["ar.txt"])["files"][0]["matches"][0]
        self.assertEqual((ar["col"], ar["ranges"], ar["text"][ar["ranges"][0][0]:ar["ranges"][0][1]]), (14, [[13, 18], [22, 27]], "مرحبا"))       # الإزاحات بالمحارف
        self.assertNotIn(SECRET, json.dumps(b, ensure_ascii=False))

    def test_long_lines_are_clipped_around_the_first_match(self):
        m = self.find("needle", include=["long.txt"])["files"][0]["matches"][0]
        self.assertEqual((len(m["text"]), m["clipped"], m["offset"], m["col"]), (search.MAX_LINE, True, 508, 602))
        a, b = m["ranges"][0]
        self.assertEqual(m["text"][a:b], "needle")

    def test_options(self):
        self.assertEqual(self.lines(self.find("Needle", case=True)), [("src/long.txt", [2])])
        self.assertEqual(self.find("word", word=True)["files"][0]["matches"][0]["ranges"], [[0, 4]])                    # لا words ولا sword
        self.assertEqual(self.lines(self.find(r"n[e]+dle\b", regex=True)), self.lines(self.find("needle")))
        self.assertEqual(self.lines(self.find("a.c")), [])                                                              # النص الحرفي ليس تعبيراً
        self.assertEqual(self.lines(self.find("needle", include=["*.txt"])), [("src/long.txt", [1, 2])])
        self.assertEqual(self.lines(self.find("needle", include="*.yml, *.example")), [(".env.example", [1]), (".github/ci.yml", [1])])
        self.assertEqual(self.lines(self.find("needle", exclude=["src/**"])), [(".env.example", [1]), (".github/ci.yml", [1])])
        self.assertEqual(self.lines(self.find("needle", exclude=["src", ".github"])), [(".env.example", [1])])            # اسم مجلد يستثني ما تحته
        self.assertEqual(self.lines(self.find("VALUE", include=["src/pkg/*.py"])), [("src/pkg/util.py", [1])])
        self.assertEqual(self.lines(self.find("VALUE", include=["src/*.py"])), [])                                       # ‎*‎ لا تعبر المجلدات
        self.assertEqual(self.lines(self.find("1", path="src")), [("src/pkg/util.py", [1])])

    def test_context_lines(self):
        m = self.find("return", context=1)["files"][0]["matches"][0]
        self.assertEqual((m["line"], m["before"], m["after"]), (2, [{"line": 1, "text": "def main():"}], []))
        m = self.find("مشروع", context=9)["files"][0]["matches"][0]                                                    # السياق محدود بـ MAX_CONTEXT وبطول الملف
        self.assertEqual((m["before"], [x["line"] for x in m["after"]]), ([], [2, 3]))

    def test_ignored_sensitive_binary_and_noisy_never_appear(self):
        git(self.proj, "add", "-f", "build/out.js", "README.md")                         # متتبَّع لكنه متجاهَل: يبقى خارج النتائج
        paths = [f["path"] for f in self.find("needle")["files"]]
        for hidden in ("conf/secrets.json", ".env", "logo.bin", "node_modules/lib/index.js", "build/out.js", "debug.log", "escape-link.txt"):
            self.assertNotIn(hidden, paths)
        self.assertEqual(self.lines(self.find("API_KEY")), [])
        self.assertEqual(self.lines(self.find("outside")), [])                           # الروابط لا تُتبع
        shutil.rmtree(self.proj / ".git")                                                # خارج مستودع: مشي، ومجلدات الضجيج تُتخطى
        paths = [f["path"] for f in self.find("needle")["files"]]
        self.assertEqual(paths, [".env.example", ".github/ci.yml", "build/out.js", "debug.log", "src/long.txt"])

    def test_limits_and_bad_input(self):
        b = self.find("e", limit=3)
        self.assertEqual((b["total"], b["truncated"], b["reason"]), (3, True, "limit"))
        self.assertEqual(self.find("e", limit=10 ** 9)["truncated"], False)             # الحد الأقصى يُفرض بصمت
        with mock.patch.object(search, "TIME_LIMIT", -1):
            b = self.find("needle")
        self.assertEqual((b["total"], b["truncated"], b["reason"]), (0, True, "timeout"))
        (self.proj / "huge.txt").write_bytes(b"needle\n" * 10)
        with mock.patch.object(search, "MAX_FILE_BYTES", 20):
            self.assertNotIn("huge.txt", [f["path"] for f in self.find("needle")["files"]])
        for body in (dict(query=""), dict(query="a\nb"), dict(query="x" * 2000), dict(query=5), dict(query="(", regex=True), dict(query="x", limit="many"),
                     dict(query="x", include=["a"] * 50), dict(query="x", exclude=["!a"]), dict(query="x", include=5), dict(query="x", engine="grep")):
            st, err = self.post("/api/workspace/search", **{"engine": "python", **body})
            self.assertEqual(st, 400, (body, err))
        for path, want in (("..", 403), (".git", 403), ("missing", 404), ("escape-dir", 403)):
            self.assertEqual(self.post("/api/workspace/search", query="x", path=path, engine="python")[0], want, path)
        st, _, _ = asgi(self.app, "POST", "/api/workspace/search", {"root": str(self.other), "query": "x"}, headers=HUB_HEADER)
        self.assertEqual(st, 404)

    def test_engine_choice_follows_what_is_installed(self):
        with mock.patch("shutil.which", return_value=None):
            st, body = self.post("/api/workspace/search", query="needle")
            self.assertEqual((st, body["engine"]), (200, "python"))                      # غياب rg لا يُفشل شيئاً
            self.assertEqual(self.post("/api/workspace/search", query="needle", engine="rg")[0], 400)


FAKE_RG = r"""import json, os, sys, time
open(os.environ["FAKE_RG_LOG"], "w").write(json.dumps(sys.argv[1:]))
mode = os.environ.get("FAKE_RG_MODE", "ok")
def emit(path, n, text, subs):
    print(json.dumps({"type": "match", "data": {"path": {"text": path}, "lines": {"text": text}, "line_number": n,
                                               "submatches": [{"match": {"text": ""}, "start": a, "end": b} for a, b in subs]}}), flush=True)
if mode == "bad":
    sys.stderr.write("regex parse error:\n    (\n    ^\nerror: unclosed group\n")
    sys.exit(2)
if mode == "fail":
    sys.stderr.write("rg: something broke\n")
    sys.exit(2)
if mode == "flood":
    open(os.environ["FAKE_RG_LOG"] + ".pid", "w").write(str(os.getpid()))
    i = 0
    while True:
        i += 1
        emit("./src/app.py", i, "needle %d\n" % i, [(0, 6)])
print(json.dumps({"type": "begin", "data": {"path": {"text": "./src/ar.txt"}}}))
print("not json at all")
line = "سطر عربي فيه مرحبا ثم مرحبا\n"
b = line.encode()
first = b.index("مرحبا".encode())
second = b.index("مرحبا".encode(), first + 1)
emit("./src/ar.txt", 1, line, [(first, first + 10), (second, second + 10)])
print(json.dumps({"type": "context", "data": {"path": {"text": "./src/ar.txt"}, "lines": {"text": "x\n"}, "line_number": 2, "submatches": []}}))
emit("./.env", 1, "API_KEY=%s\n" % os.environ.get("FAKE_RG_SECRET", ""), [(0, 7)])
emit("./conf/secrets.json", 1, "secret\n", [(0, 6)])
emit("./.git/config", 1, "secret\n", [(0, 6)])
print(json.dumps({"type": "match", "data": {"path": {"bytes": "AAA="}, "lines": {"text": "x\n"}, "line_number": 1, "submatches": [{"start": 0, "end": 1}]}}))
emit("./win.txt", 2, "two\r\n", [(0, 3)])
print(json.dumps({"type": "summary", "data": {}}))
"""


class SearchRg(SearchBase):
    """محرّك ‎rg‎ بسكربت وهمي: بناء argv، تحليل ‎--json‎، الترشيح بعد القراءة، القطع عند الحد، والأخطاء."""
    ENGINE = "rg"

    def setUp(self):
        super().setUp()
        self.log = self.dir / "rg-argv.json"
        fake = self.dir / "rg"
        fake.write_text("#!" + sys.executable + "\n" + FAKE_RG, encoding="utf-8")
        fake.chmod(0o755)
        self.ws.search._rg = str(fake)
        p = mock.patch.dict(os.environ, {"FAKE_RG_LOG": str(self.log), "FAKE_RG_SECRET": SECRET, "FAKE_RG_MODE": "ok"})
        p.start()
        self.addCleanup(p.stop)

    def argv(self):
        return json.loads(self.log.read_text(encoding="utf-8"))

    def test_json_is_parsed_and_sensitive_paths_are_dropped_after_the_fact(self):
        b = self.find("مرحبا")
        self.assertEqual((b["engine"], self.lines(b)), ("rg", [("src/ar.txt", [1]), ("win.txt", [2])]))
        m = b["files"][0]["matches"][0]
        self.assertEqual((m["col"], m["ranges"], m["text"]), (14, [[13, 18], [22, 27]], "سطر عربي فيه مرحبا ثم مرحبا"))        # بايتات rg ⇒ محارف
        self.assertEqual(b["files"][1]["matches"][0]["text"], "two")                    # بلا ‎\r\n‎
        self.assertNotIn(SECRET, json.dumps(b, ensure_ascii=False))
        self.assertEqual(self.find("مرحبا", context=1)["files"][0]["matches"][0]["after"], [{"line": 2, "text": "word words sword"}])        # السياق من القرص، مشترك

    def test_argv_is_explicit_and_never_a_shell_string(self):
        self.find("-e $(touch pwned); `x`", include=["*.py", "src/**"], exclude=["docs"], path="src")
        a = self.argv()
        self.assertEqual(a[-4:], ["-e", "-e $(touch pwned); `x`", "--", "./src"])        # النص معامل واحد بعد ‎-e‎
        for flag in ("--json", "--no-config", "--hidden", "-F", "-i", "--sort"):
            self.assertIn(flag, a, flag)
        self.assertNotIn("-w", a)
        for g in ("*.py", "/src/**", "!docs", "!**/node_modules/**", "!.env", "!*.pem"):
            self.assertEqual(a[a.index(g) - 1], "-g", g)
        self.assertNotIn("--no-ignore", a)                                               # داخل مستودع: قواعد Git
        self.assertFalse((self.proj / "pwned").exists() or (self.dir / "pwned").exists())
        self.find("x", regex=True, case=True, word=True)
        a = self.argv()
        self.assertTrue("-s" in a and "-w" in a and "-F" not in a and "-i" not in a)
        shutil.rmtree(self.proj / ".git")
        self.find("x")
        self.assertIn("--no-ignore", self.argv())

    def test_the_limit_stops_the_process(self):
        with mock.patch.dict(os.environ, {"FAKE_RG_MODE": "flood"}):
            b = self.find("needle", limit=7)
        self.assertEqual((b["total"], b["truncated"], b["reason"]), (7, True, "limit"))
        pid = int(Path(str(self.log) + ".pid").read_text())
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            import time
            time.sleep(0.02)
        else:
            self.fail("عملية rg بقيت حية بعد بلوغ الحد")

    def test_errors(self):
        with mock.patch.dict(os.environ, {"FAKE_RG_MODE": "bad"}):
            st, body = self.post("/api/workspace/search", query="(", regex=True, engine="rg")
        self.assertEqual((st, "unclosed group" in body["detail"]), (400, True))
        with mock.patch.dict(os.environ, {"FAKE_RG_MODE": "fail"}):
            self.assertEqual(self.post("/api/workspace/search", query="x", engine="rg")[0], 409)
        self.ws.search._rg = str(self.dir / "no-such-rg")
        self.assertEqual(self.post("/api/workspace/search", query="x", engine="rg")[0], 409)


@unittest.skipUnless(shutil.which("rg"), "rg غير مثبت كبرنامج على هذا الجهاز")
class SearchParity(SearchBase):
    """AC-1.4 — المحرّكان على المشروع نفسه، داخل مستودع وخارجه (يعمل حيث ‎rg‎ مثبت)."""
    CASES = [dict(query="needle"), dict(query="Needle", case=True), dict(query="مرحبا"), dict(query="word", word=True), dict(query=r"n[e]+dle\b", regex=True),
             dict(query="needle", include=["*.txt"]), dict(query="needle", exclude=["src/**"]), dict(query="needle", include=["src/**"], context=1),
             dict(query="e", limit=5), dict(query="x", exclude=["pkg"]), dict(query="1", path="src"), dict(query="main", context=2), dict(query="out")]

    def test_both_engines_agree(self):
        git(self.proj, "add", "-f", "build/out.js", "README.md")
        for repo in (True, False):
            if not repo:
                shutil.rmtree(self.proj / ".git")
            for c in self.CASES:
                a, b = self.find(engine="rg", **c), self.find(engine="python", **c)
                self.assertEqual({k: a[k] for k in ("files", "total", "truncated")}, {k: b[k] for k in ("files", "total", "truncated")}, (repo, c))


class GitBase(Base):
    GIT = True

    def setUp(self):
        super().setUp()
        git(self.proj, "add", "README.md", "src", ".gitignore", "win.txt")
        git(self.proj, "commit", "-qm", "first commit")
        self.head = git(self.proj, "rev-parse", "HEAD").stdout.decode().strip()

    def status(self):
        st, body = self.get("/api/workspace/git/status")
        self.assertEqual(st, 200, body)
        return body

    @staticmethod
    def pairs(items):
        return sorted((i["path"], i["status"]) for i in items)

    def index(self):
        return git(self.proj, "diff", "--cached", "--name-status").stdout.decode().split("\n")


class GitRead(GitBase):
    def test_status_separates_staged_unstaged_untracked_and_renames(self):
        s = self.status()
        self.assertEqual((s["repo"], s["branch"], s["detached"], s["initial"], s["ahead"], s["behind"], s["upstream"]), (True, "main", False, False, 0, 0, None))
        self.assertEqual((s["staged"], s["unstaged"], s["conflicted"]), ([], [], []))
        untracked = dict(self.pairs(s["untracked"]))
        self.assertEqual(sorted(untracked), [".env", "escape-dir", "escape-link.txt", "inside-link.py", "latin.txt", "logo.bin", "node_modules/lib/index.js"])
        self.assertEqual([i.get("locked") for i in s["untracked"] if i["path"] == ".env"], [True])                 # يُسرد باسمه مقفلاً
        self.assertNotIn("build/out.js", untracked)                                      # المتجاهَل لا يظهر
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        (self.proj / "win.txt").unlink()
        (self.proj / "staged.txt").write_text("مرحلي\n", encoding="utf-8")
        git(self.proj, "add", "staged.txt")
        git(self.proj, "mv", "src/app.py", "src/main.py")
        (self.proj / "staged.txt").write_text("مرحلي ثم معدَّل\n", encoding="utf-8")
        s = self.status()
        self.assertEqual(self.pairs(s["staged"]), [("src/main.py", "R"), ("staged.txt", "A")])
        self.assertEqual([i.get("old_path") for i in s["staged"] if i["status"] == "R"], ["src/app.py"])
        self.assertEqual(self.pairs(s["unstaged"]), [("README.md", "M"), ("staged.txt", "M"), ("win.txt", "D")])
        with mock.patch.object(wgit, "MAX_ENTRIES", 2):
            s = self.status()
        self.assertEqual((len(s["staged"]) + len(s["unstaged"]) + len(s["untracked"]), s["truncated"]), (2, True))

    def test_conflicts_detached_head_and_ahead_behind(self):
        git(self.proj, "checkout", "-q", "-b", "feature")
        (self.proj / "README.md").write_text("من الفرع\n", encoding="utf-8")
        git(self.proj, "commit", "-qam", "feature change")
        git(self.proj, "checkout", "-q", "main")
        (self.proj / "README.md").write_text("من الرئيسي\n", encoding="utf-8")
        git(self.proj, "commit", "-qam", "main change")
        git(self.proj, "branch", "-q", "--set-upstream-to=feature", check=False)
        s = self.status()
        self.assertEqual((s["upstream"], s["ahead"], s["behind"]), ("feature", 1, 1))
        git(self.proj, "merge", "feature", check=False)
        s = self.status()
        self.assertEqual(self.pairs(s["conflicted"]), [("README.md", "UU")])
        git(self.proj, "merge", "--abort")
        git(self.proj, "checkout", "-q", "--detach")
        s = self.status()
        self.assertEqual((s["branch"], s["detached"]), (None, True))

    def test_diff_gives_the_patch_and_both_sides(self):
        (self.proj / "README.md").write_text("# مشروع\n\nسطر معدَّل\n", encoding="utf-8")
        st, d = self.get("/api/workspace/git/diff", path="README.md")
        self.assertEqual(st, 200, d)
        self.assertIn("-سطر ثانٍ\n+سطر معدَّل", d["diff"])
        self.assertEqual((d["staged"], d["old"], d["new"]), (False, {"exists": True, "content": "# مشروع\n\nسطر ثانٍ\n"}, {"exists": True, "content": "# مشروع\n\nسطر معدَّل\n"}))
        git(self.proj, "add", "README.md")
        (self.proj / "README.md").write_text("ثالث\n", encoding="utf-8")
        st, d = self.get("/api/workspace/git/diff", path="README.md", staged="1")
        self.assertEqual((d["staged"], d["old"]["content"], d["new"]["content"]), (True, "# مشروع\n\nسطر ثانٍ\n", "# مشروع\n\nسطر معدَّل\n"))       # HEAD مقابل الفهرس
        st, d = self.get("/api/workspace/git/diff", path="README.md")
        self.assertEqual((d["old"]["content"], d["new"]["content"]), ("# مشروع\n\nسطر معدَّل\n", "ثالث\n"))                                       # الفهرس مقابل القرص
        st, d = self.get("/api/workspace/git/diff", path="latin.txt")                    # غير متتبَّع وليس UTF-8
        self.assertEqual((d["diff"], d["old"], d["new"]), ("", {"exists": False, "content": ""}, {"exists": True, "content": "", "skipped": "encoding"}))
        self.assertEqual(self.get("/api/workspace/git/diff", path="logo.bin")[1]["new"]["skipped"], "binary")
        (self.proj / "win.txt").unlink()
        st, d = self.get("/api/workspace/git/diff", path="win.txt")
        self.assertEqual((d["old"]["content"], d["new"]["exists"]), ("one\r\ntwo\r\n", False))
        with mock.patch.object(wgit, "MAX_DIFF_CHARS", 20):
            d = self.get("/api/workspace/git/diff", path="README.md")[1]
        self.assertEqual((len(d["diff"]), d["clipped"]), (20, True))

    def test_log_and_branches(self):
        (self.proj / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
        git(self.proj, "commit", "-qam", "second: تعديل التطبيق")
        git(self.proj, "branch", "side")
        st, body = self.get("/api/workspace/git/log")
        self.assertEqual([c["subject"] for c in body["commits"]], ["second: تعديل التطبيق", "first commit"])
        c = body["commits"][1]
        self.assertEqual((c["id"], c["short"], c["author"], c["date"][:2]), (self.head, self.head[:len(c["short"])], "t", "20"))
        self.assertEqual(len(self.get("/api/workspace/git/log", n="1")[1]["commits"]), 1)
        self.assertEqual([c["subject"] for c in self.get("/api/workspace/git/log", path="README.md")[1]["commits"]], ["first commit"])
        self.assertEqual(self.get("/api/workspace/git/log", n="x")[0], 400)
        st, body = self.get("/api/workspace/git/branches")
        self.assertEqual((body["current"], sorted(b["name"] for b in body["branches"]), [b["current"] for b in body["branches"] if b["name"] == "main"]),
                         ("main", ["main", "side"], [True]))

    def test_not_a_repository_and_an_empty_one(self):
        shutil.rmtree(self.proj / ".git")
        self.assertEqual(self.status(), {"root": self.root, "repo": False})
        self.assertEqual((self.get("/api/workspace/git/log")[1]["commits"], self.get("/api/workspace/git/branches")[1]["branches"]), ([], []))
        self.assertEqual(self.get("/api/workspace/git/diff", path="README.md")[0], 409)
        for path, body in (("stage", {"all": True}), ("unstage", {"all": True}), ("discard", {"paths": ["README.md"], "confirm": True}), ("commit", {"message": "x"})):
            self.assertEqual(self.post("/api/workspace/git/" + path, **body)[0], 409, path)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.proj)], check=True)
        s = self.status()
        self.assertEqual((s["repo"], s["initial"], s["branch"]), (True, True, "main"))
        self.assertEqual(self.get("/api/workspace/git/log")[1], {"root": self.root, "repo": True, "commits": []})

    def test_sensitive_and_outside_paths_are_refused(self):
        (self.proj / ".env").write_text(f"API_KEY={SECRET}-changed\n")
        git(self.proj, "add", "-f", ".env")
        for path in (".env", "../outside.txt", ".git/config", str(self.dir / "outside.txt"), "", "."):
            for staged in ("", "1"):
                st, body = self.get("/api/workspace/git/diff", path=path, staged=staged)
                self.assertIn(st, (400, 403), (path, body))
                self.assertNotIn(SECRET, json.dumps(body, ensure_ascii=False))
        st, body = self.get("/api/workspace/git/diff", path="escape-link.txt")           # رابط يخرج: طرف القرص لا يُقرأ
        self.assertEqual(st, 403)
        self.assertNotIn(SECRET, json.dumps(self.status(), ensure_ascii=False))


class GitWrite(GitBase):
    def test_stage_and_unstage_paths_folders_and_all(self):
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        (self.proj / "src" / "new.py").write_text("n = 1\n", encoding="utf-8")
        (self.proj / "src" / ".env.local").write_text(SECRET)
        (self.proj / "win.txt").unlink()
        st, s = self.post("/api/workspace/git/stage", paths=["README.md"])
        self.assertEqual((st, self.pairs(s["staged"]), s["changed"]), (200, [("README.md", "M")], 1))
        st, s = self.post("/api/workspace/git/stage", paths=["src", "win.txt"])              # مجلد: يُفكّ إلى ملفاته، والحساس داخله يُتخطى
        self.assertEqual(self.pairs(s["staged"]), [("README.md", "M"), ("src/new.py", "A"), ("win.txt", "D")])
        self.assertEqual(s["skipped"], ["src/.env.local"])
        st, s = self.post("/api/workspace/git/unstage", paths=["README.md", "win.txt"])
        self.assertEqual(self.pairs(s["staged"]), [("src/new.py", "A")])
        st, s = self.post("/api/workspace/git/stage", all=True)
        staged = dict(self.pairs(s["staged"]))
        self.assertEqual((staged["README.md"], staged["win.txt"], staged["latin.txt"]), ("M", "D", "A"))
        self.assertTrue({".env", "src/.env.local"} <= set(s["skipped"]))
        self.assertFalse({".env", "src/.env.local", "build/out.js"} & set(staged))        # لا حساس ولا متجاهَل في الفهرس
        st, s = self.post("/api/workspace/git/unstage", all=True)
        self.assertEqual(s["staged"], [])
        git(self.proj, "add", "-f", ".env")                                              # رُحِّل من الطرفية: إخراجه من الفهرس مسموح
        st, s = self.post("/api/workspace/git/unstage", paths=[".env"])
        self.assertEqual((st, s["staged"]), (200, []))

    def test_unstage_in_a_repository_without_commits(self):
        shutil.rmtree(self.proj / ".git")
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.proj)], check=True)
        st, s = self.post("/api/workspace/git/stage", paths=["README.md", "src"])
        self.assertEqual(self.pairs(s["staged"]), [("README.md", "A"), ("src/app.py", "A"), ("src/pkg/util.py", "A")])
        st, s = self.post("/api/workspace/git/unstage", paths=["src"])
        self.assertEqual((st, self.pairs(s["staged"]), (self.proj / "src" / "app.py").exists()), (200, [("README.md", "A")], True))

    def test_discard_needs_confirmation_and_untracked_needs_its_own_flag(self):
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        (self.proj / "scratch.txt").write_text("مسودة\n", encoding="utf-8")
        before = self.snapshot()
        st, body = self.post("/api/workspace/git/discard", paths=["README.md", "scratch.txt"])
        self.assertEqual((st, body["detail"]["needs_confirm"], body["detail"]["tracked"], body["detail"]["untracked"]), (409, True, ["README.md"], ["scratch.txt"]))
        st, body = self.post("/api/workspace/git/discard", paths=["README.md", "scratch.txt"], confirm=True)
        self.assertEqual((st, body["detail"]["needs_untracked"], body["detail"]["untracked"]), (409, True, ["scratch.txt"]))
        self.assertEqual(self.post("/api/workspace/git/discard", paths=["README.md"], confirm="true")[0], 409)
        self.assertEqual(self.snapshot(), before)                                        # لا شيء تغيّر في المحاولات الثلاث
        st, s = self.post("/api/workspace/git/discard", paths=["README.md"], confirm=True)
        self.assertEqual((st, (self.proj / "README.md").read_text(encoding="utf-8"), (self.proj / "scratch.txt").exists()), (200, "# مشروع\n\nسطر ثانٍ\n", True))
        st, s = self.post("/api/workspace/git/discard", paths=["scratch.txt"], confirm=True, untracked=True)
        self.assertEqual((st, (self.proj / "scratch.txt").exists(), self.pairs(s["unstaged"])), (200, False, []))
        self.assertEqual(git(self.proj, "rev-parse", "HEAD").stdout.decode().strip(), self.head)          # التاريخ لم يُمس

    def test_commit(self):
        self.assertEqual(self.post("/api/workspace/git/commit", message="لا شيء")[0], 409)                  # لا مرحلي
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        (self.proj / "src" / "app.py").write_text("y = 2\n", encoding="utf-8")
        self.post("/api/workspace/git/stage", paths=["README.md"])
        for bad in ("", "   ", None, 5, "x" * (wgit.MAX_MESSAGE + 1), "a\x00b"):
            self.assertEqual(self.post("/api/workspace/git/commit", message=bad)[0], 400, repr(bad)[:20])
        st, s = self.post("/api/workspace/git/commit", message="  --amend -m حقن؟ $(touch pwned)\n\nجسم الرسالة  ")
        self.assertEqual((st, s["files"], s["staged"], self.pairs(s["unstaged"])), (200, 1, [], [("src/app.py", "M")]))       # غير المرحلي يبقى
        log = git(self.proj, "log", "--pretty=format:%H%x1f%B%x1e").stdout.decode().split("\x1e")
        self.assertEqual(len([x for x in log if x.strip()]), 2)                          # التزام جديد فوق الأول، لا تعديل له
        self.assertEqual(log[0].split("\x1f")[1].strip(), "--amend -m حقن؟ $(touch pwned)\n\nجسم الرسالة")
        self.assertEqual((s["commit"]["id"], s["commit"]["subject"]), (log[0].split("\x1f")[0].strip(), "--amend -m حقن؟ $(touch pwned)"))
        self.assertEqual(git(self.proj, "rev-parse", "HEAD~1").stdout.decode().strip(), self.head)
        self.assertFalse((self.proj / "pwned").exists())

    def test_a_failing_hook_reports_and_commits_nothing(self):
        hook = self.proj / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!" + sys.executable + "\nimport sys\nsys.stderr.write('lint failed: خطأ')\nsys.exit(1)\n", encoding="utf-8")
        hook.chmod(0o755)
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        self.post("/api/workspace/git/stage", paths=["README.md"])
        st, body = self.post("/api/workspace/git/commit", message="محاولة")
        self.assertEqual((st, "lint failed" in body["detail"]), (409, True))
        self.assertEqual(git(self.proj, "rev-parse", "HEAD").stdout.decode().strip(), self.head)

    def test_paths_are_literal_and_guarded(self):
        (self.proj / "*.md").write_text("نجمة\n", encoding="utf-8")
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        (self.proj / "-A").write_text("راية؟\n", encoding="utf-8")
        st, s = self.post("/api/workspace/git/stage", paths=["*.md"])                         # اسم ملف حرفي لا نمط
        self.assertEqual(self.pairs(s["staged"]), [("*.md", "A")])
        st, s = self.post("/api/workspace/git/stage", paths=["-A"])                           # اسم يشبه راية: بعد ‎--‎
        self.assertEqual(self.pairs(s["staged"]), [("*.md", "A"), ("-A", "A")])
        before = self.index()
        for path in ("../outside.txt", ".git/config", str(self.dir / "outside.txt"), ".", "", "a\x00b", ".env", "src/../.env"):
            for op, extra in (("stage", {}), ("discard", {"confirm": True, "untracked": True})):
                st, body = self.post("/api/workspace/git/" + op, paths=[path], **extra)
                self.assertIn(st, (400, 403), (op, path, body))
        for op in ("stage", "unstage", "discard"):
            for bad in (None, [], "README.md", ["a"] * (wgit.MAX_PATHS + 1)):
                self.assertEqual(self.post("/api/workspace/git/" + op, paths=bad, confirm=True)[0], 400, (op, str(bad)[:20]))
        self.assertEqual(self.index(), before)
        self.assertTrue((self.proj / ".env").exists() and (self.dir / "outside.txt").exists())

    def test_the_loop_blocks_git_writes_and_a_subfolder_root_cannot_commit_outside_itself(self):
        (self.proj / "README.md").write_text("معدَّل\n", encoding="utf-8")
        self.loop = True
        for op, body in (("stage", {"all": True}), ("unstage", {"all": True}), ("discard", {"paths": ["README.md"], "confirm": True}), ("commit", {"message": "x"})):
            st, err = self.post("/api/workspace/git/" + op, **body)
            self.assertEqual((st, "handoff" in err["detail"]), (409, True), op)
        self.assertEqual(self.status()["staged"], [])                                    # والقراءة تعمل
        self.loop = False
        self.registered.append({"root": str(self.proj / "src"), "source": "folder"})          # جذر هو مجلد فرعي من المستودع
        sub = str(self.proj / "src")
        (self.proj / "src" / "app.py").write_text("z = 3\n", encoding="utf-8")
        st, s, _ = asgi(self.app, "GET", "/api/workspace/git/status", query={"root": sub})
        self.assertEqual((s["prefix"], self.pairs(s["unstaged"])), ("src/", [("app.py", "M")]))             # مساراته نسبةً إليه، وما خارجه لا يظهر
        git(self.proj, "add", "README.md")
        asgi(self.app, "POST", "/api/workspace/git/stage", {"root": sub, "paths": ["app.py"]}, headers=HUB_HEADER)
        st, err, _ = asgi(self.app, "POST", "/api/workspace/git/commit", {"root": sub, "message": "من المجلد الفرعي"}, headers=HUB_HEADER)
        self.assertEqual((st, "خارج هذا المجلد" in err["detail"]), (409, True))
        git(self.proj, "restore", "--staged", "README.md")
        st, s, _ = asgi(self.app, "POST", "/api/workspace/git/commit", {"root": sub, "message": "من المجلد الفرعي"}, headers=HUB_HEADER)
        self.assertEqual((st, s["files"]), (200, 1))

    def test_no_history_rewriting_or_network_command_exists_in_the_code(self):
        """AC-1.5 — فحص ثابت: الأوامر الفرعية المستعملة قائمة مغلقة، ولا راية خطرة في أي مكان من الوحدة."""
        tree = ast.parse(Path(HUB, "workspace", "git.py").read_text(encoding="utf-8"))
        used = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.List) and n.elts and isinstance(n.elts[0], ast.Constant) and isinstance(n.elts[0].value, str) and n.elts[0].value[:1].isalpha() \
                    and n.elts[0].value not in (".",):
                used.add(n.elts[0].value)
        self.assertEqual(used, {"rev-parse", "status", "show", "diff", "log", "for-each-ref", "ls-files", "add", "restore", "rm", "commit"})
        strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) < 40}
        for banned in ("push", "pull", "fetch", "reset", "rebase", "clean", "checkout", "switch", "merge", "stash", "--amend", "--force", "-f", "--hard",
                       "--no-verify", "filter-branch", "gc", "config", "remote", "clone", "-D", "tag", "cherry-pick", "revert", "apply", "am", "worktree"):
            self.assertNotIn(banned, strings, banned)
        self.assertNotIn("shell=True", Path(HUB, "workspace", "git.py").read_text(encoding="utf-8"))


class IdeShell(unittest.TestCase):
    """المهمة 6 — بناء واجهة مساحة الكود على ‎/ide/‎: ملفات ثابتة داخل مجلد البناء فقط، وصفحة إرشاد حين لا بناء."""

    def setUp(self):
        from fastapi import FastAPI
        self.dir = Path(tempfile.mkdtemp(prefix="ws-ide-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.dist = self.dir / "web" / "dist"
        self.dist.mkdir(parents=True)
        self.app = FastAPI()
        self.app.include_router(routes.build_router(lambda: [], None, PORT, web_dist=self.dist))

    def build(self):
        (self.dist / "assets").mkdir()
        (self.dist / "index.html").write_text('<!doctype html><div id="root"></div><script type="module" src="/ide/assets/index-a1b2.js"></script>', encoding="utf-8")
        (self.dist / "assets" / "index-a1b2.js").write_text("console.log('ide')", encoding="utf-8")
        (self.dist / "assets" / "index-c3d4.css").write_text(":root{}", encoding="utf-8")
        (self.dist / "assets" / "codicon-e5f6.ttf").write_bytes(b"\0\1\2")
        (self.dist / "favicon.svg").write_text("<svg/>", encoding="utf-8")

    def get(self, path, **kw):
        return asgi(self.app, "GET", path, **kw)

    def test_guide_page_when_there_is_no_build(self):
        for path in ("/ide/", "/ide/assets/index-a1b2.js", "/ide/any/inner/path"):
            st, body, hdrs = self.get(path)
            self.assertEqual(st, 200, path)
            self.assertEqual(hdrs["x-nawa-ide"], "missing-build")
            self.assertEqual(hdrs["cache-control"], "no-store")                           # بعد البناء تظهر الواجهة فوراً
            page = body.decode("utf-8")
            self.assertEqual(page.count("bash bin/build_ide.sh"), 2)                      # مرة بالعربية ومرة بالإنجليزية
            self.assertIn("مساحة الكود لم تُبنَ بعد", page)
            self.assertIn("has not been built yet", page)
            self.assertIn('href="/"', page)
            self.assertNotIn(str(self.dir), page)                                         # لا مسارات من القرص في الصفحة
            self.assertNotIn("http://", page)
            self.assertNotIn("https://", page)                                            # لا CDN ولا مورد خارجي
        from workspace import webui
        self.assertIn("npm", webui.guide_page(npm=False))
        self.assertNotIn("Node.js", webui.guide_page(npm=True))

    def test_serves_the_build_with_the_app_page_for_inner_paths(self):
        self.build()
        index = (self.dist / "index.html").read_bytes()
        for path in ("/ide/", "/ide/index.html", "/ide/files/deep/inner", "/ide/assets"):
            st, body, hdrs = self.get(path)
            self.assertEqual((st, body), (200, index), path)
            self.assertTrue(hdrs["content-type"].startswith("text/html"))
            self.assertEqual(hdrs["cache-control"], "no-cache")                           # الصفحة تُراجَع دائماً؛ الأصول ببصمتها
            self.assertEqual(hdrs["x-content-type-options"], "nosniff")
            self.assertNotIn("x-nawa-ide", hdrs)
        for name, kind in (("index-a1b2.js", "text/javascript"), ("index-c3d4.css", "text/css"), ("codicon-e5f6.ttf", "font/ttf")):
            st, body, hdrs = self.get("/ide/assets/" + name)
            self.assertEqual((st, body), (200, (self.dist / "assets" / name).read_bytes()), name)
            self.assertTrue(hdrs["content-type"].startswith(kind), hdrs["content-type"])
            self.assertEqual(hdrs["cache-control"], "public, max-age=31536000, immutable")
            self.assertEqual(hdrs["x-content-type-options"], "nosniff")
        st, _, hdrs = self.get("/ide/favicon.svg")
        self.assertEqual((st, hdrs["content-type"], hdrs["cache-control"]), (200, "image/svg+xml", "no-cache"))
        for path in ("/ide/assets/missing-0000.js", "/ide/nothing.css", "/ide/assets/index-a1b2.js/x.js"):
            self.assertEqual(self.get(path)[0], 404, path)                                # أصل مفقود ⇒ 404 لا صفحة التطبيق
        st, _, hdrs = self.get("/ide", query={"root": "/x y", "file": "a.py"})
        self.assertEqual((st, hdrs["location"]), (307, "/ide/?root=%2Fx+y&file=a.py"))   # الرابط العميق يبقى بعد التحويل

    def test_paths_never_leave_the_build_folder(self):
        from workspace import webui
        self.build()
        (self.dist.parent / "secret.txt").write_text("sk-outside", encoding="utf-8")
        (self.dist.parent / "package.json").write_text("{}", encoding="utf-8")
        (self.dist / ".env").write_text("KEY=1", encoding="utf-8")
        (self.dist / ".git").mkdir()
        (self.dist / ".git" / "config.txt").write_text("x", encoding="utf-8")
        os.symlink(self.dist.parent / "secret.txt", self.dist / "link.txt")
        os.symlink(self.dist.parent, self.dist / "assets" / "up")
        bad = ("../secret.txt", "assets/../../secret.txt", "assets/../../package.json", "./../secret.txt", ".env", ".git/config.txt", "link.txt",
               "assets/up/secret.txt", "assets\\..\\..\\secret.txt", "..\\secret.txt", "assets/index-a1b2.js\0.txt", "C:/secret.txt",
               str(self.dist.parent / "secret.txt"), "//" + str(self.dist.parent / "secret.txt"), "assets/./index-a1b2.js")
        for rel in bad:
            self.assertIsNone(webui.resolve(self.dist, rel), rel)
            st, body, _ = self.get("/ide/" + rel)
            self.assertEqual(st, 404, rel)
            self.assertNotIn(b"sk-outside", body if isinstance(body, bytes) else json.dumps(body).encode())
        self.assertIsNone(webui.resolve(self.dir / "missing", "index.html"))
        self.assertEqual(webui.resolve(self.dist, "assets/index-a1b2.js")[0], self.dist / "assets" / "index-a1b2.js")

    def test_only_loopback_clients_reach_the_shell(self):
        self.build()
        for client in ("192.168.1.20", "10.0.0.5", "::ffff:192.168.1.20", "8.8.8.8"):
            for path in ("/ide/", "/ide/assets/index-a1b2.js", "/ide"):
                st, body, _ = self.get(path, client=client)
                self.assertEqual(st, 403, (client, path))
                self.assertNotIn("index-a1b2", json.dumps(body, ensure_ascii=False) if not isinstance(body, bytes) else body.decode())
        self.assertEqual(self.get("/ide/", client="::1")[0], 200)


class Boundaries(unittest.TestCase):
    def imports_of(self, f):
        out = set()
        for n in ast.walk(ast.parse(Path(f).read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                out.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                out.add((n.module or "").split(".")[0])
        return out

    def test_workspace_is_a_leaf_package(self):
        """G-03 — ‎workspace/‎ فوق ‎project_tools‎ وحده؛ و ‎agent/‎ والوحدات الأساسية لا تستوردها (الربط في ‎server.py‎)."""
        pkg = sorted(Path(HUB, "workspace").glob("*.py"))
        self.assertGreaterEqual(len(pkg), 4)
        for f in pkg:
            mods = self.imports_of(f)
            self.assertFalse(mods & {"chat_module", "server", "agent", "archive_module", "sync", "mcp_client", "providers", "anthropic"}, f.name)
            if f.name != "routes.py":
                self.assertFalse(mods & {"fastapi", "starlette"}, f.name)
        for f in sorted(Path(HUB, "agent").glob("*.py")) + sorted(Path(HUB, "providers").glob("*.py")) + [Path(HUB, n) for n in ("chat_module.py", "archive_module.py", "project_tools.py")]:
            self.assertNotIn("workspace", self.imports_of(f), f.name)

    def test_no_shell_and_no_free_paths(self):
        for f in sorted(Path(HUB, "workspace").glob("*.py")):
            src = f.read_text(encoding="utf-8")
            self.assertNotIn("shell=True", src, f.name)                                  # G-05
            self.assertNotIn("os.system", src, f.name)
            self.assertNotIn("print(", src, f.name)


REAL_DIST = Path(HUB, "web", "dist")


@unittest.skipUnless((REAL_DIST / "index.html").is_file(), "لا بناء في web/dist (شغّل bash bin/build_ide.sh)")
class IdeBuild(unittest.TestCase):
    """004 T092 — البناء الإنتاجي الحقيقي كما يخدمه المسار ‎/ide/‎: قراءة فقط، بلا شبكة، ولا يُعاد بناء شيء هنا."""

    @classmethod
    def setUpClass(cls):
        from fastapi import FastAPI
        cls.app = FastAPI()
        cls.app.include_router(routes.build_router(lambda: [], None, PORT, web_dist=REAL_DIST))
        cls.files = sorted(f for f in REAL_DIST.rglob("*") if f.is_file())

    def stamp(self):
        return [(str(f), f.stat().st_size, f.stat().st_mtime_ns) for f in sorted(REAL_DIST.rglob("*"))]

    def test_every_built_file_is_served_as_built(self):
        before = self.stamp()
        kinds = {".js": "text/javascript", ".css": "text/css", ".ttf": "font/ttf", ".html": "text/html", ".svg": "image/svg+xml"}
        self.assertGreater(len(self.files), 20)
        for f in self.files:
            rel = f.relative_to(REAL_DIST).as_posix()
            st, body, hdrs = asgi(self.app, "GET", "/ide/" + rel)
            self.assertEqual((st, len(body), body == f.read_bytes()), (200, f.stat().st_size, True), rel)
            self.assertIn(f.suffix, kinds, rel)                                           # لا نوع ملف غير متوقع في البناء (ولا ‎.map‎)
            self.assertTrue(hdrs["content-type"].startswith(kinds[f.suffix]), (rel, hdrs["content-type"]))
            self.assertEqual(hdrs["x-content-type-options"], "nosniff")
            self.assertEqual(hdrs["cache-control"], "public, max-age=31536000, immutable" if rel.startswith("assets/") else "no-cache", rel)
            if rel.startswith("assets/"):
                self.assertRegex(f.name, r"-[A-Za-z0-9_-]{8}\.\w+$", rel)                  # اسم ببصمة المحتوى ⇒ تخزين دائم آمن
        st, page, hdrs = asgi(self.app, "GET", "/ide/files/any/inner/path")
        self.assertEqual((st, page), (200, (REAL_DIST / "index.html").read_bytes()))
        self.assertNotIn("x-nawa-ide", hdrs)                                              # الواجهة نفسها لا صفحة الإرشاد
        self.assertEqual(asgi(self.app, "GET", "/ide/", client="192.168.1.20")[0], 403)
        self.assertEqual(self.stamp(), before)                                            # الفحص لا يكتب في البناء

    def test_the_page_and_its_chunks_reference_only_what_was_built(self):
        names = {f.name for f in self.files}
        page = (REAL_DIST / "index.html").read_text(encoding="utf-8")
        refs = re.findall(r'(?:src|href)="([^"]+)"', page)
        self.assertTrue(refs)
        for ref in refs:
            self.assertTrue(ref.startswith("/ide/") and (REAL_DIST / ref[len("/ide/"):]).is_file(), ref)
        self.assertNotRegex(page, r"https?://")
        self.assertIn('<html lang="ar" dir="rtl" data-theme="light">', page)
        seen = 0
        for f in self.files:
            if f.suffix not in (".js", ".css"):
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            for ref in set(re.findall(r"""["'(](?:\./|assets/|/ide/assets/)([\w.-]+-[A-Za-z0-9_-]{8}\.(?:js|css|ttf))["')]""", text)):
                self.assertIn(ref, names, (f.name, ref))                                  # لا قطعة تُطلب وليست في البناء
                seen += 1
            self.assertNotIn(HUB, text, f.name)                                           # لا مسار من القرص في الحزمة
            self.assertNotIn("sourceMappingURL", text, f.name)
        self.assertGreater(seen, 20)

    def test_size_budget(self):
        total = sum(f.stat().st_size for f in self.files)
        self.assertLess(total, 9_000_000, total)                                          # اليوم نحو 5.2 ميغابايت؛ القفزة تستحق سؤالاً
        entry = [f for f in self.files if f.parent.name == "assets" and f.name.startswith("index-") and f.suffix == ".js"]
        self.assertLess(max(f.stat().st_size for f in entry), 400_000)                    # أول تحميل خفيف: Monaco و xterm قطع مؤجلة
        heavy = sorted((f.stat().st_size, f.name.split("-")[0]) for f in self.files if f.stat().st_size > 300_000)
        self.assertEqual([n for _, n in heavy], ["Terminal", "json.worker", "EditorArea"], heavy)


if __name__ == "__main__":
    unittest.main()
