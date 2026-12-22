#!/usr/bin/env python3
"""اختبارات سياق 003 (الركيزة 1): خريطة المستودع ‎agent/repomap.py‎ ومحرك الإشارات ‎agent/mentions.py‎ — offline:
    cd ~/claude-hub && .venv/bin/python -W ignore -m unittest -v tests.test_context
مشاريع مؤقتة، ومزوّدون وهميون محليون، و git للقراءة فقط على مستودع مؤقت. لا شبكة ولا أمر طرفية حقيقي ولا مساس بـ ‎data/‎ الحي."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HUB, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
import test_agent as ta  # noqa: E402 — مساعدات Chat (بيئتها المؤقتة تُضبط عند أول استعمال)
import project_tools as ptools  # noqa: E402
from agent import repomap  # noqa: E402

SECRET = ta.SECRET
APP_PY = '''"""وحدة تجريبية."""
import os

MAX_ITEMS = 10
lower_case = 1


class Store(Base, metaclass=Meta):
    """مخزن."""

    def __init__(self, base: str, keep: int = 3):
        self.base = base

    async def load(self, key):
        def inner():
            return 1
        return inner()


def helper(a, *args, flag=False, **kw) -> dict:
    return {}


async def fetch(url: str):
    return url
'''
MAIN_TS = '''import { x } from "./x";

export interface Options { a: number }
export type Id = string;
enum Color { Red }

export async function loadUser(id: Id, opts?: Options): Promise<void> {
  if (id) {
    function nestedTooDeepToCount() {}
  }
}

export default class UserStore extends Base {
  save() {}
}

export const formatName = (first: string, last: string): string => first + last;
const one = x => x + 1;
const NOT_A_FUNCTION = 5;
'''
UI_JS = '''(function () {
  'use strict';
  function send(text) { return text; }
  const paint = () => {};
      function tooDeep() {}
})();
'''
README = '''# العنوان الرئيس

## قسم أول

```bash
# ليس عنواناً
```

### عميق لا يُعدّ
## قسم ثانٍ
'''


def make_repo(base: Path) -> Path:
    """مشروع فيه كل ما تميّزه الخريطة: رموز، ‎.gitignore‎ في الجذر وفي مجلد فرعي، حساس، رابط رمزي، ثنائي، كبير."""
    p = base / "repo"
    for d in ("pkg", "web", "build", "out", "src/out", "node_modules/lib", "keys", ".ssh", "docs/a/tmp", "logs", "secret_dir"):
        (p / d).mkdir(parents=True)
    (base / "outside.py").write_text(f"def outside_fn():\n    return '{SECRET}'\n")
    w = lambda rel, text: (p / rel).write_text(text, encoding="utf-8")       # noqa: E731
    w(".gitignore", "# تعليق\n*.log\n!keep.log\n/out/\nsecret_dir/\ndocs/**/tmp\n\\#literal\n")
    w("pkg/.gitignore", "gen_*.py\n!gen_keep.py\n")
    w("app.py", APP_PY)
    w("bad.py", "def good_name(a, b):\n    return (\nclass Broken:\n    pass\n")
    w("pkg/mod.py", "def in_pkg():\n    pass\n")
    w("pkg/gen_one.py", "def generated():\n    pass\n")
    w("pkg/gen_keep.py", "def kept_generated():\n    pass\n")
    w("gen_root.py", "def root_gen_is_not_ignored():\n    pass\n")
    w("web/main.ts", MAIN_TS)
    w("web/ui.js", UI_JS)
    w("package.json", json.dumps({"name": "demo", "version": "1.0.0", "scripts": {"build": "x", "test": "y"}}))
    w("pyproject.toml", "[project]\nname = 'demo'\n\n[tool.ruff]\nline-length = 100\n\n[[tool.x.items]]\na = 1\n")
    w("conf.yaml", "name: demo\nservices:\n  web:\n    image: x\nversion: 3\n")
    w("README.md", README)
    w("run.sh", "#!/bin/bash\nsetup() {\n  echo hi\n}\nfunction teardown {\n  echo bye\n}\n")
    w(".env", f"API_KEY={SECRET}\n")
    w("keys/id_rsa", f"-----BEGIN {SECRET}-----\n")
    w(".ssh/config", f"Host {SECRET}\n")
    w("dump.sql", f"-- {SECRET}\n")
    w("node_modules/lib/index.js", "function vendored() {}\n")
    w("debug.log", "x\n")
    w("keep.log", "y\n")
    w("logs/app.log", "z\n")
    w("build/out.js", "function built() {}\n")
    w("out/gen.js", "function emitted() {}\n")
    w("src/out/keep.js", "function nestedOutIsKept() {}\n")
    w("secret_dir/x.py", "def hidden():\n    pass\n")
    w("docs/a/tmp/t.md", "# tmp\n")
    w("docs/a/guide.md", "# دليل\n")
    w("#literal", "x\n")
    w("big.py", "def big_fn():\n    pass\n" + "# pad\n" * 90000)
    (p / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 64)
    (p / "bin.py").write_bytes(b"def looks_like_code():\n\x00\x00pass\n")
    os.symlink(base / "outside.py", p / "link.py")
    os.symlink(base, p / "linkdir")
    return p


def names(entry: dict) -> list:
    return [s["name"] for s in entry["symbols"]]


class RepoMapBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="context-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.repo = make_repo(self.dir)
        self.tools = ptools.ProjectTools(str(self.repo))
        self.rm = repomap.RepoMap(ttl=3600)

    def files(self, refresh=False) -> dict:
        return self.rm.index(self.tools, refresh)["files"]


class Symbols(RepoMapBase):
    def test_python_by_ast(self):
        e = self.files()["app.py"]
        self.assertEqual(names(e), ["MAX_ITEMS", "Store", "__init__", "load", "helper", "fetch"])       # lower_case و inner ليسا رموزاً
        by = {s["name"]: s for s in e["symbols"]}
        self.assertEqual((by["Store"]["kind"], by["Store"]["sig"], by["Store"]["depth"]), ("class", "(Base)", 0))
        self.assertEqual((by["__init__"]["depth"], by["__init__"]["sig"]), (1, "(self, base: str, keep: int=3)"))
        self.assertEqual(by["helper"]["sig"], "(a, *args, flag=False, **kw)")
        self.assertEqual(by["MAX_ITEMS"]["kind"], "const")
        src = APP_PY.split("\n")
        for s in e["symbols"]:
            self.assertIn(s["name"], src[s["line"] - 1], s)
        self.assertEqual(e["lines"], APP_PY.count("\n"))

    def test_python_syntax_error_falls_back_to_regex(self):
        self.assertEqual(names(self.files()["bad.py"]), ["good_name", "Broken"])

    def test_javascript_and_typescript_by_regex(self):
        f = self.files()
        ts = {s["name"]: s["kind"] for s in f["web/main.ts"]["symbols"]}
        self.assertEqual(ts, {"Options": "interface", "Id": "type", "Color": "enum", "loadUser": "function", "UserStore": "class",
                              "formatName": "function", "one": "function"})
        self.assertEqual(names(f["web/ui.js"]), ["send", "paint"])                 # داخل IIFE تُعدّ، والأعمق لا
        self.assertIn("(id: Id, opts?: Options)", [s["sig"] for s in f["web/main.ts"]["symbols"]])

    def test_config_docs_and_shell(self):
        f = self.files()
        self.assertEqual(names(f["package.json"]), ["name", "version", "scripts", "build", "test"])
        self.assertEqual([s["kind"] for s in f["package.json"]["symbols"]][-2:], ["script", "script"])
        self.assertEqual(names(f["pyproject.toml"]), ["project", "tool.ruff", "tool.x.items"])
        self.assertEqual(names(f["conf.yaml"]), ["name", "services", "version"])
        self.assertEqual([(s["name"], s["depth"]) for s in f["README.md"]["symbols"]], [("العنوان الرئيس", 0), ("قسم أول", 1), ("قسم ثانٍ", 1)])
        self.assertEqual(names(f["run.sh"]), ["setup", "teardown"])

    def test_large_and_binary_files_are_listed_without_symbols(self):
        f = self.files()
        self.assertGreater(f["big.py"]["size"], repomap.MAX_PARSE_BYTES)
        self.assertEqual((f["big.py"]["symbols"], f["img.png"]["symbols"], f["bin.py"]["symbols"]), ([], [], []))


class Walk(RepoMapBase):
    def test_gitignore_root_nested_negation_anchor_and_globstar(self):
        f = set(self.files())
        for gone in ("debug.log", "logs/app.log", "build/out.js", "out/gen.js", "secret_dir/x.py", "docs/a/tmp/t.md", "pkg/gen_one.py", "#literal"):
            self.assertNotIn(gone, f)
        for kept in ("keep.log", "src/out/keep.js", "docs/a/guide.md", "pkg/gen_keep.py", "pkg/mod.py", "gen_root.py", ".gitignore"):
            self.assertIn(kept, f)

    def test_sensitive_skip_dirs_and_symlinks_never_appear(self):
        f = self.files()
        for gone in (".env", "keys/id_rsa", ".ssh/config", "dump.sql", "node_modules/lib/index.js", "link.py"):
            self.assertNotIn(gone, f)
        self.assertFalse([p for p in f if p.startswith(("linkdir", ".git/", ".ssh", "node_modules"))])
        whole = json.dumps(self.rm.index(self.tools), ensure_ascii=False) + self.rm.render(self.tools, ".", 200000)["text"]
        self.assertNotIn(SECRET, whole)
        self.assertNotIn("outside_fn", whole)

    def test_matcher_rules(self):
        ig = repomap.Ignore("", "*.pyc\n/dist\nlogs/\n!logs/keep/\na/**/z\n**/cache\nfoo/bar\n[Tt]humbs.db\n")
        v = ig.verdict
        self.assertEqual((v("x.pyc", False), v("a/b/x.pyc", False), v("x.py", False)), (True, True, None))
        self.assertEqual((v("dist", True), v("src/dist", True)), (True, None))                  # مثبّت بالجذر
        self.assertEqual((v("logs", True), v("logs", False), v("a/logs", True), v("logs/keep", True)), (True, None, True, False))
        self.assertEqual((v("a/z", True), v("a/b/c/z", False), v("b/a/z", False)), (True, True, None))
        self.assertEqual((v("cache", True), v("x/y/cache", True)), (True, True))
        self.assertEqual((v("foo/bar", False), v("x/foo/bar", False)), (True, None))             # فيه ‎/‎ فهو مثبّت
        self.assertEqual((v("Thumbs.db", False), v("thumbs.db", False), v("xhumbs.db", False)), (True, True, None))
        sub = repomap.Ignore("pkg", "gen_*.py\n")
        self.assertEqual((sub.verdict("pkg/gen_a.py", False), sub.verdict("gen_a.py", False), sub.verdict("other/gen_a.py", False)), (True, None, None))
        self.assertTrue(repomap.ignored([ig, repomap.Ignore("logs", "!keep.txt\n")], "logs", True))
        self.assertFalse(repomap.ignored([repomap.Ignore("", "*.txt\n"), repomap.Ignore("d", "!keep.txt\n")], "d/keep.txt", False))

    def test_file_cap(self):
        many = self.dir / "many"
        many.mkdir()
        for i in range(30):
            (many / f"f{i:02}.txt").write_text("x")
        old, repomap.MAX_FILES = repomap.MAX_FILES, 10
        self.addCleanup(setattr, repomap, "MAX_FILES", old)
        idx = self.rm.index(ptools.ProjectTools(str(many)))
        self.assertEqual((len(idx["files"]), idx["truncated"]), (10, True))
        self.assertIn("سقف", self.rm.render(ptools.ProjectTools(str(many)))["text"])


class Cache(RepoMapBase):
    def test_only_changed_files_are_parsed_again(self):
        """AC-1.7"""
        first = set(self.files())
        n = self.rm.parsed
        self.assertGreater(n, 8)
        self.assertEqual(set(self.files(refresh=True)), first)
        self.assertEqual(self.rm.parsed, n)                                        # لا شيء تغيّر ⇒ لا تحليل
        (self.repo / "pkg" / "mod.py").write_text("def in_pkg():\n    pass\n\n\ndef added_later():\n    pass\n")
        f = self.files(refresh=True)
        self.assertEqual(self.rm.parsed, n + 1)
        self.assertEqual(names(f["pkg/mod.py"]), ["in_pkg", "added_later"])
        (self.repo / "pkg" / "mod.py").unlink()
        (self.repo / "new.py").write_text("def brand_new():\n    pass\n")
        f = self.files(refresh=True)
        self.assertNotIn("pkg/mod.py", f)
        self.assertEqual((names(f["new.py"]), self.rm.parsed), (["brand_new"], n + 2))

    def test_ttl_and_root_limit(self):
        self.files()
        (self.repo / "late.py").write_text("def late():\n    pass\n")
        self.assertNotIn("late.py", self.files())                                  # داخل ‎ttl‎: الفهرس نفسه
        self.rm.ttl = 0
        self.assertIn("late.py", self.files())
        rm = repomap.RepoMap(max_roots=2)
        for i in range(3):
            d = self.dir / f"r{i}"
            d.mkdir()
            rm.index(ptools.ProjectTools(str(d)))
        self.assertEqual(len(rm.cache), 2)
        self.assertNotIn(os.path.realpath(self.dir / "r0"), rm.cache)


class Render(RepoMapBase):
    def test_budget_is_strict_and_detail_degrades(self):
        """FR-113 — النص لا يتجاوز الميزانية أبداً، والتفصيل ينزل مستوى مستوى."""
        for i in range(40):                                                        # ما يكفي ليضيق الحد الأدنى عن قائمة الملفات
            (self.repo / "docs" / "a" / f"long_document_name_{i:02}.txt").write_text("x")
        seen = {}
        for budget in [200000] + list(range(4000, 400, -100)):
            r = self.rm.render(self.tools, ".", budget)
            self.assertLessEqual(len(r["text"]), budget, budget)
            self.assertEqual((r["chars"], r["tokens_est"]), (len(r["text"]), len(r["text"]) // 4))
            seen.setdefault(r["level"], r)
        self.assertEqual(list(seen), [0, 1, 2, 3])                                 # ينزل مستوى مستوى مع ضيق الميزانية
        full = seen[0]
        self.assertFalse(full["truncated"])
        for needle in ("app.py (", "  class Store(Base)  :", "    def load(self, key)  :", "  def helper(a, *args, flag=False, **kw)  :",
                       "  function loadUser(id: Id, opts?: Options)  :", "  # العنوان الرئيس  :1", "  [tool.ruff]  :", "    script build"):
            self.assertIn(needle, full["text"], needle)
        self.assertIn("app.py: Store, helper, fetch", seen[1]["text"])
        self.assertNotIn("def helper", seen[1]["text"])
        self.assertIn("web/ — main.ts, ui.js", seen[2]["text"])
        self.assertIn("docs/a/ (41 ملفاً)", seen[3]["text"])
        for lv in (1, 2, 3):
            self.assertTrue(seen[lv]["truncated"])
            self.assertIn("@map:", seen[lv]["text"])
        self.assertEqual(self.rm.render(self.tools, ".", 1)["level"], 3)           # ميزانية دون الحد الأدنى تُرفع إليه
        for i in range(60):                                                        # حتى قائمة المجلدات لا تسع ⇒ قصّ معلَّم
            (self.repo / f"dir_number_{i:02}").mkdir()
            (self.repo / f"dir_number_{i:02}" / "f.txt").write_text("x")
        self.rm.index(self.tools, refresh=True)
        cut = self.rm.render(self.tools, ".", 500)
        self.assertEqual((cut["level"], cut["truncated"]), (3, True))
        self.assertLessEqual(cut["chars"], 500)
        self.assertIn("اقتُطعت الخريطة", cut["text"])

    def test_scope_by_folder_and_file(self):
        r = self.rm.render(self.tools, "web", 200000)
        self.assertEqual((r["files"], r["path"]), (2, "web"))
        self.assertIn("web/main.ts", r["text"])
        self.assertNotIn("app.py", r["text"])
        r = self.rm.render(self.tools, "app.py", 200000)
        self.assertEqual((r["files"], r["symbols"]), (1, 6))
        for bad in ("../outside.py", ".env", "link.py", "debug.log", "nope/"):
            with self.assertRaises(ptools.ToolError, msg=bad):
                self.rm.render(self.tools, bad)

    def test_suggest(self):
        s = self.rm.suggest
        self.assertEqual(s(self.tools, "mod")[0], "pkg/mod.py")
        self.assertEqual(s(self.tools, "main web"), ["web/main.ts"])
        self.assertEqual(s(self.tools, "APP")[0], "app.py")
        self.assertEqual(s(self.tools, "zzz"), [])
        self.assertEqual(len(s(self.tools, "", limit=3)), 3)
        folders = s(self.tools, "", "folder")
        self.assertEqual(folders[:3], ["pkg", "src", "web"])
        self.assertIn("src/out", folders)
        self.assertFalse({"build", "out", "node_modules", "keys", ".ssh", "secret_dir"} & set(folders))
        self.assertNotIn(".env", s(self.tools, "env"))

    def test_this_repository(self):
        """AC-1.6 — الخريطة على Nawa نفسه (قراءة فقط)."""
        rm, tools = repomap.RepoMap(), ptools.ProjectTools(HUB)
        f = rm.index(tools)["files"]
        self.assertIn("run_turn", names(f["agent/loop.py"]))
        self.assertIn("send", names(f["static/chat.js"]))
        self.assertIn("RepoMap", names(f["agent/repomap.py"]))
        self.assertFalse([p for p in f if p.startswith(("data/", "node_modules/", "backups/", ".git/", "__pycache__/")) or p.endswith(".pyc")])
        self.assertNotIn(".env", f)
        r = rm.render(tools, "agent", 8000)
        self.assertLessEqual(r["chars"], 8000)
        self.assertIn("agent/loop.py", r["text"])


class RepoMapRoute(ta.ChatBase):
    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        from agent import routes
        self.app = FastAPI()
        self.app.include_router(routes.build_router(self.chat))
        repomap.DEFAULT.cache.clear()

    def get(self, url, **query):
        import urllib.parse
        st, raw = self.e.tc.call(self.app, "GET", url, b"", urllib.parse.urlencode(query))
        return st, json.loads(raw or b"null")

    def test_repomap_route(self):
        st, d = self.get("/api/agent/repomap")                                     # الجذر الافتراضي من الإعدادات
        self.assertEqual(st, 200)
        self.assertIn("src/app.py", d["text"])
        self.assertNotIn(SECRET, json.dumps(d))
        self.assertNotIn(".env", d["text"])
        st, d = self.get("/api/agent/repomap", root=str(self.proj), path="src", budget=600)
        self.assertEqual((st, d["files"], d["path"]), (200, 1, "src"))
        self.assertLessEqual(d["chars"], 600)
        self.assertEqual(self.get("/api/agent/repomap", root=str(self.dir))[0], 409)             # ليس في المجلدات المحفوظة
        self.assertEqual(self.get("/api/agent/repomap", path="../outside.txt")[0], 400)
        self.assertEqual(self.get("/api/agent/repomap", path=".env")[0], 400)


if __name__ == "__main__":
    unittest.main()
