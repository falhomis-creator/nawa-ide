"""المواصفة 004 — خلفية مساحة العمل (‎workspace/‎)، offline كله: مشروع مؤقت، مستودع Git مؤقت، ونداءات ASGI مباشرة.

- Roots / Tree / ReadWrite / FsOps: FR-101…105 (AC-1.1…1.3).   PathMatrix: مصفوفة المسارات على كل مسار.   LoopGuard: FR-110.
- Boundaries: اتجاه الاعتماد (G-03) وغياب ‎shell=True‎ (G-05).

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_workspace‎
"""
import ast
import asyncio
import json
import os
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

from workspace import WorkspaceError, files, routes  # noqa: E402

SECRET = "sk-test-WORKSPACE-SECRET-0000"
PORT = 4398
HUB_HEADER = {"x-claude-hub": "1"}


def asgi(app, method, path, body=None, query=None, headers=None, client="127.0.0.1", host=f"127.0.0.1:{PORT}"):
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
        await app(scope, receive, send)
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


if __name__ == "__main__":
    unittest.main()
