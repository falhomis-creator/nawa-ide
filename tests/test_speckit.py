#!/usr/bin/env python3
"""اختبارات Spec-Kit داخل Nawa (agent/speckit.py ومساراته) — offline وبلا أوامر حقيقية:
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_speckit
الـ fixtures في tests/fixtures/speckit/ تُقرأ فقط؛ كل ما يكتب يعمل على نسخة في مجلد مؤقت."""
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HUB, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
import test_agent as ta  # noqa: E402 — مساعدات Chat (بيئتها المؤقتة تُضبط عند أول استعمال لا عند الاستيراد)
import project_tools as ptools  # noqa: E402
from agent import speckit, speckit_run  # noqa: E402

FIX = Path(HERE) / "fixtures" / "speckit"
AR, EN, EDGE = FIX / "ar-sharwa", FIX / "en-standard", FIX / "edge"
AR_SPEC, EN_SPEC = "apps/sharwa-front/specs/027-ai-actions-core", "specs/001-photo-albums"


def fingerprint(root) -> dict:
    """بصمة شجرة: المسار النسبي ⇒ sha256 (والمجلدات بقيمة None). تتغير بأي كتابة أو إنشاء أو حذف."""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs:
            out[os.path.relpath(os.path.join(d, n), root)] = None
        for n in files:
            f = os.path.join(d, n)
            out[os.path.relpath(f, root)] = hashlib.sha256(Path(f).read_bytes()).hexdigest() if not os.path.islink(f) else "link"
    return out


def handoff_parser():
    """‎tasks_progress_parse‎ من bin/handoff_tool.py — يُحمَّل للقراءة فقط باسم مستقل (لا يُشغَّل منه شيء)."""
    spec = importlib.util.spec_from_file_location("handoff_tool_ro", os.path.join(HUB, "bin", "handoff_tool.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def kit(*roots, loop=lambda root: False) -> speckit.SpecKit:
    return speckit.SpecKit(lambda: [{"root": r if r is None else str(r), "label": Path(str(r)).name, "source": "project"} for r in roots], loop)


class Parser(unittest.TestCase):
    def check(self, root, spec):
        exp = json.loads((root / "expected.json").read_text(encoding="utf-8"))
        raw = (root / spec / "tasks.md").read_bytes()
        got = speckit.parse_tasks(speckit.decode(raw))
        lines = raw.decode("utf-8").split("\n")                                    # أسطر الملف كما هي (‎\r‎ باقٍ في CRLF)
        self.assertEqual(len(got["tasks"]), len(exp["tasks"]), [t["key"] for t in got["tasks"]])
        for t, e in zip(got["tasks"], exp["tasks"]):
            for k in ("kind", "number", "suffix", "title", "done", "total", "verify", "files"):
                self.assertEqual(t[k], e[k], (e["key"], k))
            self.assertEqual(t["key"], e["key"] or f"L{t['line']}")
            self.assertTrue(lines[t["line"] - 1].startswith("## "), t["line"])
            self.assertIn(e["title"].split(" ")[0], lines[t["line"] - 1])
            self.assertEqual([[i["id"], i["done"], i["markers"]] for i in t["items"]], e["items"], e["key"])
            for i in t["items"]:
                src = lines[i["line"] - 1].rstrip("\r")
                self.assertEqual(src[:5].lower(), "- [x]" if i["done"] else "- [ ]", i)
                self.assertTrue(src.endswith(i["text"]), i)
                self.assertEqual(i["ref"], i["id"] or f"L{i['line']}")
                self.assertTrue(t["line"] < i["line"] <= t["end_line"])
        self.assertEqual(got["progress"], exp["progress"])
        self.assertEqual(got["next"]["key"], exp["next"])
        self.assertEqual(len(got["warnings"]), exp["warnings"])
        return got, raw

    def test_arabic_sharwa_fixture_matches_the_reference(self):
        """AC-5.1 — ‎16-ب‎ مهمة مستقلة، CRLF، الأسطر المزاحة ملاحظات، ورأس بنقطتين."""
        got, raw = self.check(AR, AR_SPEC)
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertEqual([t["key"] for t in got["tasks"] if t["kind"] == "task"], ["1", "2", "16", "16-ب", "17"])
        self.assertFalse(any(i["id"] == "T999" for t in got["tasks"] for i in t["items"]))
        self.assertEqual({t["lang"] for t in got["tasks"][:5]}, {"ar"})
        t6 = got["tasks"][1]["items"][2]
        self.assertGreater(len(t6["text"]), 140)                                   # النص كامل (handoff يقصّه)
        self.assertEqual(speckit.parse_tasks(raw.decode().replace("\r\n", "\n")), got)      # CRLF و LF: النتيجة نفسها بأرقام الأسطر نفسها

    def test_english_spec_kit_fixture_matches_the_reference(self):
        """AC-5.1 — ‎## Phase N‎ و ‎## Task N‎ و ‎[P]‎ و ‎[US1]‎."""
        got, _ = self.check(EN, EN_SPEC)
        self.assertEqual([t["key"] for t in got["tasks"]], ["phase-1", "phase-2", "phase-3", "task-4", "phase-3.1"])
        self.assertEqual({t["lang"] for t in got["tasks"]}, {"en"})
        self.assertNotIn("T011", [i["id"] for t in got["tasks"] for i in t["items"]])        # ‎* [ ]‎ ليس بنداً

    def test_own_tasks_file(self):
        """AC-5.3 — ‎specs/002-unified-agent-engine/tasks.md‎: 8 مهام وكل بنودها بمعرّفات ‎T…‎."""
        got = speckit.parse_tasks(Path(HUB, "specs", "002-unified-agent-engine", "tasks.md").read_text(encoding="utf-8"))
        tasks = [t for t in got["tasks"] if t["kind"] == "task"]
        self.assertEqual([t["key"] for t in tasks], [str(n) for n in range(1, 9)])
        self.assertEqual(got["warnings"], [])
        items = [i for t in tasks for i in t["items"]]
        self.assertTrue(all(i["id"] and i["id"].startswith("T") for i in items))
        self.assertEqual(len({i["id"] for i in items}), len(items))
        self.assertGreaterEqual(len(items), 50)
        self.assertTrue(all(t["total"] and t["verify"] and t["files"] for t in tasks), [(t["key"], t["verify"], t["files"]) for t in tasks])
        self.assertTrue(all("tests" in " ".join(t["verify"]) for t in tasks))
        self.assertEqual(got["progress"]["tasks_total"], 8)

    def test_duplicates_bom_and_bad_bytes(self):
        raw = (EDGE / "specs" / "003-duplicates" / "tasks.md").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        with self.assertRaises(UnicodeDecodeError):
            raw.decode("utf-8")
        got = speckit.parse_tasks(speckit.decode(raw))                             # يُقرأ بتسامح
        self.assertEqual([(t["key"], t["duplicate"], t["total"]) for t in got["tasks"]], [("4", True, 2), ("4", True, 2), ("5", False, 2)])
        self.assertEqual(len(got["warnings"]), 2)
        self.assertIn("«4» مكرر", got["warnings"][0])
        self.assertIn("T041", got["warnings"][1])
        no_id = got["tasks"][1]["items"][1]
        self.assertEqual((no_id["id"], no_id["ref"]), (None, f"L{no_id['line']}"))             # بند بلا معرّف ⇒ يُعرَّف بسطره
        first, second = got["tasks"][0], got["tasks"][1]
        self.assertEqual(speckit.find_task(got, "5")["title"], "سليمة")
        self.assertIs(speckit.find_task(got, f"L{second['line']}"), second)
        self.assertIs(speckit.find_task(got, f"4@{first['line']}"), first)
        for ref, status in (("4", 409), ("9", 404), ("", 404), ("4@999", 404), (f"5@{first['line']}", 404), ("L1", 404)):
            with self.assertRaises(speckit.SpecKitError) as c:
                speckit.find_task(got, ref)
            self.assertEqual(c.exception.status, status, ref)

    def test_file_without_task_heads(self):
        got = speckit.parse_tasks((EDGE / "specs" / "004-no-heads" / "tasks.md").read_text(encoding="utf-8"))
        self.assertEqual((got["tasks"], got["next"], got["progress"]["tasks_total"]), ([], None, 0))
        self.assertIn("التشغيل معطَّل", got["warnings"][0])
        self.assertEqual(speckit.parse_tasks("")["tasks"], [])

    def test_heading_forms(self):
        def one(head):
            t = speckit.parse_tasks(head + "\n\n- [ ] T001 بند\n")["tasks"]
            return (t[0]["key"], t[0]["kind"], t[0]["title"]) if t else None
        self.assertEqual(one("## المهمة 3 — عنوان"), ("3", "task", "عنوان"))
        self.assertEqual(one("## المهمة 3: عنوان"), ("3", "task", "عنوان"))
        self.assertEqual(one("## المهمة 3 - عنوان"), ("3", "task", "عنوان"))
        self.assertEqual(one("## المهمة 12"), ("12", "task", ""))
        self.assertEqual(one("## المهمة 16-ب — عنوان"), ("16-ب", "task", "عنوان"))
        self.assertEqual(one("## المهمة 16-b: Title"), ("16-b", "task", "Title"))
        self.assertEqual(one("## المهمة 16-2"), ("16-2", "task", ""))
        self.assertEqual(one("## المهمة 3-عنوان ملتصق"), ("3", "task", "عنوان ملتصق"))               # ليست لاحقة
        self.assertEqual(one("## Task 2: Parser"), ("task-2", "task", "Parser"))
        self.assertEqual(one("## task 2 - Parser"), ("task-2", "task", "Parser"))
        self.assertEqual(one("## Phase 3.2: Core — models"), ("phase-3.2", "phase", "Core — models"))
        self.assertEqual(one("## Checklist"), ("L1", "section", "Checklist"))
        self.assertEqual(one("### المهمة 3 — مستوى ثالث"), None)
        self.assertEqual(one("## المهمة ٣ — رقم هندي"), ("L1", "section", "المهمة ٣ — رقم هندي"))     # كما في handoff: أرقام ASCII فقط

    def test_only_commands_under_the_verify_label_are_taken(self):
        """أوامر التحقق تُنفَّذ لاحقاً: لا يؤخذ إلا ما تحت سطر «التحقق» مباشرة."""
        def verify(body):
            return speckit.parse_tasks("## المهمة 1 — x\n" + body + "\n- [ ] T001 بند `not-a-command`\n")["tasks"][0]["verify"]
        self.assertEqual(verify("**التحقق:**\n\n- `a`\n- `b` ثم `c`\n\n- `note`\n"), ["a", "b", "c"])
        self.assertEqual(verify("**التحقق:** `a`\n\n- `note`\n"), ["a"])
        self.assertEqual(verify("التحقق: `a`\n- `b`\nنص `c`\n- `d`\n"), ["a", "b"])
        self.assertEqual(verify("**Verify**: `a`\n**التحقق:** `a`\n"), ["a"])                   # بلا تكرار
        self.assertEqual(verify("نص يذكر التحقق: لاحقاً `x`\n- `y`\n"), [])
        self.assertEqual(verify("**التحقق:**\n\n\n- `بعد سطرين فارغين`\n"), [])
        self.assertEqual(verify("- `a`\n"), [])

    def test_section_helper(self):
        text = (AR / AR_SPEC / "spec.md").read_text(encoding="utf-8")
        g = speckit.section(text, ("الحراس", "Guards"))
        self.assertTrue(g.startswith("## 5. الحراس"))
        self.assertIn("G-02", g)
        self.assertNotIn("القرارات", g)
        self.assertEqual(speckit.section(text, ("غير موجود",)), "")


class HandoffParity(unittest.TestCase):
    """FR-506 / AC-5.2 — لكل رأس عربي برقم غير مكرر: البنود وعددها والعنوان = ‎tasks_progress_parse‎."""

    @classmethod
    def setUpClass(cls):
        cls.ht = handoff_parser()

    def compare(self, text) -> int:
        ht, got = self.ht, speckit.parse_tasks(text)
        heads = [t for t in got["tasks"] if t["lang"] == "ar"]
        count = {}
        for t in heads:
            count[t["number"]] = count.get(t["number"], 0) + 1
        n = 0
        for t in heads:
            if count[t["number"]] > 1:                                             # مكرر عند handoff (ومنه ‎16‎ مع ‎16-ب‎): يرفضه
                with self.assertRaises(ValueError):
                    ht.tasks_progress_parse(text, t["number"])
                continue
            h = ht.tasks_progress_parse(text, t["number"])
            mine = [{"id": i["id"], "text": i["text"] if len(i["text"]) <= ht.ITEM_TEXT_MAX else i["text"][:ht.ITEM_TEXT_MAX - 1].rstrip() + "…",
                     "done": i["done"]} for i in t["items"]]
            self.assertEqual(h["items"], mine, t["key"])
            self.assertEqual((h["items_done"], h["items_total"], h["tasks_total"]), (t["done"], t["total"], len(heads)), t["key"])
            self.assertEqual(h["task_title"].lstrip(":： "), t["title"] if not t["suffix"] or t["title"] else t["suffix"], t["key"])
            if "—" in h["task_title"] or not h["task_title"].startswith(":"):
                self.assertEqual(h["task_title"], t["title"] or t["suffix"], t["key"])       # صيغة الشرطة: تطابق حرفي
            n += 1
        return n

    def test_fixtures_and_real_files(self):
        raw = (AR / AR_SPEC / "tasks.md").read_bytes().decode("utf-8")
        self.assertEqual(self.compare(raw), 3)                                     # 1 و 2 و 17 (16 مكرر عند handoff)
        self.assertEqual(self.compare(raw.replace("\r\n", "\n")), 3)
        self.assertEqual(self.compare(speckit.decode((EDGE / "specs" / "003-duplicates" / "tasks.md").read_bytes())), 1)
        for spec in sorted(Path(HUB, "specs").glob("[0-9][0-9][0-9]-*/tasks.md")):
            self.assertGreaterEqual(self.compare(spec.read_text(encoding="utf-8")), 1, spec)

    def test_generated_variants(self):
        text = "\n".join([
            "# عنوان", "## المهمة 1 — أولى  بمسافتين — وشرطة ثانية", "- [x] T001 منجز", "- [ ] T002   مسافات   داخلية", "-[ ] T003 بلا مسافة: ليس بنداً",
            " - [ ] T004 مزاح", "- [ ]T005 ملتصق", "- [x] بلا معرّف", "- [ ] T006a معرّف غير قياسي", "## المهمة 2 – شرطة قصيرة", "- [X] T010 X كبير",
            "## المهمة 3", "نص بلا بنود", "## المهمة 30 — رقم يبدأ بـ 3", "- [ ] T300 بند", "## قسم عادي", "- [ ] ليس من مهمة", "## المهمة 4-ج — فرعية وحدها",
            "- [ ] T400 بند", "## المهمة 5: بنقطتين", "- [ ] T500 " + "ط" * 200, ""])
        self.assertEqual(self.compare(text), 6)
        self.assertEqual(self.compare(text.replace("\n", "\r\n")), 6)
        with self.assertRaises(ValueError):
            self.ht.tasks_progress_parse("# بلا رؤوس\n", 1)
        self.assertEqual(speckit.parse_tasks("# بلا رؤوس\n")["tasks"], [])


class Discovery(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="speckit-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.before = fingerprint(FIX)
        self.addCleanup(lambda: self.assertEqual(fingerprint(FIX), self.before, "الـ fixtures تغيّرت: المهمة 5 قراءة فقط"))

    def tree(self, *specs, root="p"):
        base = self.dir / root
        for s in specs:
            (base / s).mkdir(parents=True, exist_ok=True)
            (base / s / "tasks.md").write_text("## المهمة 1 — x\n\n- [ ] T001 بند\n", encoding="utf-8")
        base.mkdir(exist_ok=True)
        return base

    def test_containers_up_to_three_levels(self):
        """FR-502 — ‎specs/‎ في الجذر وحتى 3 مستويات، وتجاهل node_modules والمخفيات والروابط."""
        base = self.tree("specs/001-a", "apps/web/specs/002-b", "a/b/c/specs/003-c", "a/b/c/d/specs/004-too-deep", "node_modules/pkg/specs/005-dep",
                         ".hidden/specs/006-hidden", "venv/specs/007-venv", "backups/x/specs/008-backup")
        os.symlink(base / "apps", base / "linked")
        (base / "specs.txt").write_text("ملف لا مجلد")
        self.assertEqual(speckit.SpecKit.containers(str(base)), ["specs", "apps/web/specs", "a/b/c/specs"])
        self.assertEqual([s["id"] for s in kit(base).specs(str(base))["specs"]], ["001-a", "002-b", "003-c"])
        self.assertEqual(speckit.SpecKit.containers(str(AR)), ["apps/sharwa-front/specs"])
        self.assertEqual(speckit.SpecKit.containers(str(self.tree(root="empty"))), [])
        with mock.patch.object(speckit, "MAX_DIRS", 2):                            # حد المجلدات المفتوحة: يتوقف ولا يطول
            self.assertEqual(speckit.SpecKit.containers(str(base)), ["specs"])
        with mock.patch.object(speckit, "MAX_CONTAINERS", 1):
            self.assertEqual(speckit.SpecKit.containers(str(base)), ["specs"])

    def test_only_registered_roots(self):
        """FR-501 / AC-5.8 — جذر غير مسموح ⇒ رفض بلا أي قراءة."""
        base, other = self.tree("specs/001-a"), self.tree("specs/001-a", root="other")
        k = kit(base, "", None, "/", str(base) + "/")
        self.assertEqual([r["real"] for r in k.allowed()], [os.path.realpath(base)])                 # بلا تكرار، وبلا ‎/‎ ولا الفارغ
        self.assertEqual(k.root(str(base) + "/")["real"], os.path.realpath(base))
        with mock.patch.object(speckit.SpecKit, "containers", side_effect=AssertionError("قراءة قبل الرفض")), \
                mock.patch.object(ptools.ProjectTools, "resolve", side_effect=AssertionError("قراءة قبل الرفض")):
            for bad in (str(other), str(self.dir), str(base / "specs"), "/", "", "..", str(base) + "/../other", "C:\\Windows", "x\x00y"):
                for fn in (lambda: k.specs(bad), lambda: k.spec(bad, "001-a"), lambda: k.doc(bad, "001-a", "tasks")):
                    with self.assertRaises(speckit.SpecKitError) as c:
                        fn()
                    self.assertIn(c.exception.status, (400, 404), bad)
        link = self.dir / "link"
        os.symlink(other, link)                                                    # رابط إلى مجلد غير مسجل: يُحل ثم يُرفض
        with self.assertRaises(speckit.SpecKitError):
            k.specs(str(link))
        gone = kit(self.dir / "missing")
        self.assertEqual(gone.roots()["roots"][0]["exists"], False)
        with self.assertRaises(speckit.SpecKitError) as c:
            gone.specs(str(self.dir / "missing"))
        self.assertEqual(c.exception.status, 404)

    def test_spec_names_are_validated(self):
        """AC-5.8 — اسم مواصفة فيه ‎..‎ أو مسار مطلق أو خارج ‎specs/‎ ⇒ 400/404 بلا قراءة ملف."""
        base = self.tree("specs/001-a", "apps/web/specs/001-a", "apps/web/specs/002-b", "src/003-not-in-specs")
        (self.dir / "outside" / "009-out").mkdir(parents=True)
        (self.dir / "outside" / "009-out" / "tasks.md").write_text("## المهمة 1 — خارج الجذر\n- [ ] T001 سرّ\n")
        os.symlink(self.dir / "outside" / "009-out", base / "specs" / "009-out")
        k = kit(base)
        with mock.patch.object(speckit.SpecKit, "_read", side_effect=AssertionError("قراءة ملف")):
            for bad in ("..", "../001-a", "specs/../specs/001-a", "specs/../../outside/009-out", "/etc/passwd", str(base / "specs" / "001-a"), "C:\\x\\specs\\001-a", "", ".", "specs",
                        "001-a/tasks.md", "specs/.hidden/001-a", "abc", "1-a", "001-a\x00", "specs\\..\\001-a", "001-a/..", "001-" + "a" * 90):
                with self.assertRaises(speckit.SpecKitError) as c:
                    k.spec(str(base), bad)
                self.assertEqual(c.exception.status, 400, bad)
            for missing in ("004-none", "src/003-not-in-specs", "specs/002-b", "nowhere/specs/001-a", "009-out", "specs/009-out"):
                with self.assertRaises(speckit.SpecKitError) as c:
                    k.spec(str(base), missing)
                self.assertEqual(c.exception.status, 404, missing)
            with self.assertRaises(speckit.SpecKitError) as c:                     # الاسم وحده غامض بين مجلدين
                k.spec(str(base), "001-a")
            self.assertEqual(c.exception.status, 409)
        self.assertEqual(k.spec(str(base), "specs/001-a")["dir"], "specs/001-a")
        self.assertEqual(k.spec(str(base), "apps\\web\\specs\\001-a")["dir"], "apps/web/specs/001-a")
        self.assertEqual(k.spec(str(base), "002-b")["dir"], "apps/web/specs/002-b")
        self.assertNotIn("009-out", [s["id"] for s in k.specs(str(base))["specs"]])

    def test_reads_go_through_the_workspace_guard(self):
        """FR-508 — الروابط إلى خارج الجذر والملفات الحساسة لا تُقرأ."""
        base = self.tree("specs/001-a", "specs/002-b")
        (self.dir / "secret.txt").write_text(f"# سرّ {ta.SECRET}\n")
        (base / ".env").write_text(f"KEY={ta.SECRET}\n")
        os.remove(base / "specs" / "001-a" / "tasks.md")
        os.symlink(self.dir / "secret.txt", base / "specs" / "001-a" / "tasks.md")           # tasks.md رابط إلى خارج الجذر
        os.symlink(base / ".env", base / "specs" / "001-a" / "spec.md")                      # spec.md رابط إلى ‎.env‎
        os.symlink(self.dir / "secret.txt", base / "specs" / "002-b" / "plan.md")
        k = kit(base)
        listing = k.specs(str(base))
        self.assertEqual([(s["id"], s["files"]) for s in listing["specs"]], [("002-b", {"spec": False, "plan": False, "tasks": True})])
        self.assertNotIn(ta.SECRET, json.dumps(listing))
        for name in ("tasks", "spec", "plan"):
            with self.assertRaises(speckit.SpecKitError) as c:
                k.doc(str(base), "specs/001-a", name)
            self.assertEqual(c.exception.status, 404)
        with self.assertRaises(speckit.SpecKitError):
            k.spec(str(base), "specs/001-a")

    def test_listing_and_documents(self):
        """FR-503 و FR-505 و FR-507."""
        k = kit(AR, EN, EDGE, loop=lambda root: root == os.path.realpath(EN))
        roots = k.roots()["roots"]
        self.assertEqual([(r["label"], r["source"], r["exists"], r["has_specs"], r["handoff_running"]) for r in roots],
                         [("ar-sharwa", "project", True, True, False), ("en-standard", "project", True, True, True), ("edge", "project", True, True, False)])
        ar = k.specs(str(AR))
        exp = json.loads((AR / "expected.json").read_text(encoding="utf-8"))
        self.assertEqual((ar["containers"], ar["handoff_running"], len(ar["specs"])), (["apps/sharwa-front/specs"], False, 1))
        s = ar["specs"][0]
        self.assertEqual((s["id"], s["dir"], s["title"], s["files"], s["progress"], s["next"]["key"]),
                         (exp["spec"], exp["dir"], exp["title"], {"spec": True, "plan": True, "tasks": True}, exp["progress"], exp["next"]))
        self.assertTrue(k.specs(str(EN))["handoff_running"])
        edge = k.specs(str(EDGE))["specs"]                                         # ‎006-empty‎ بلا وثائق و ‎notes‎ ليس ‎NNN-slug‎
        self.assertEqual([(s["id"], s["files"]["tasks"], s["warnings"]) for s in edge], [("003-duplicates", True, 2), ("004-no-heads", True, 1), ("005-docs-only", False, 0)])
        self.assertEqual((edge[2]["title"], edge[2]["progress"], edge[2]["next"]), ("خطة بلا مواصفة ولا مهام", None, None))
        self.assertEqual((edge[1]["progress"]["tasks_total"], edge[1]["next"]), (0, None))

        full = k.spec(str(AR), exp["spec"])
        raw = (AR / AR_SPEC / "tasks.md").read_bytes()
        self.assertEqual((full["id"], full["dir"], full["path"], full["sha"]), (exp["spec"], AR_SPEC, AR_SPEC + "/tasks.md", hashlib.sha256(raw).hexdigest()))
        self.assertEqual((full["next"]["key"], full["progress"], full["handoff_running"]), ("2", exp["progress"], False))
        self.assertEqual(set(full["tasks"][0]) >= {"key", "number", "suffix", "title", "kind", "line", "done", "total", "verify", "files", "items"}, True)
        self.assertEqual(set(full["tasks"][0]["items"][0]) >= {"id", "text", "done", "line", "markers"}, True)
        with self.assertRaises(speckit.SpecKitError) as c:
            k.spec(str(EDGE), "005-docs-only")
        self.assertEqual(c.exception.status, 404)

        for name in speckit.DOCS:
            d = k.doc(str(AR), exp["spec"], name)
            data = (AR / AR_SPEC / f"{name}.md").read_bytes()
            self.assertEqual((d["name"], d["path"], d["text"], d["sha"], d["truncated"]), (name, f"{AR_SPEC}/{name}.md", data.decode("utf-8"), hashlib.sha256(data).hexdigest(), False))
            self.assertAlmostEqual(d["mtime"], os.path.getmtime(AR / AR_SPEC / f"{name}.md"), places=3)
        bom = k.doc(str(EDGE), "003-duplicates", "tasks")                          # BOM وبايت غير صالح: يُقرأ بتسامح والبصمة للبايتات الأصلية
        self.assertTrue(bom["text"].startswith("# مهام فيها شذوذ"))
        self.assertIn("\ufffd", bom["text"])
        self.assertEqual(bom["sha"], hashlib.sha256((EDGE / "specs" / "003-duplicates" / "tasks.md").read_bytes()).hexdigest())
        for bad, status in (("readme", 400), ("../spec", 400), ("", 400)):
            with self.assertRaises(speckit.SpecKitError) as c:
                k.doc(str(AR), exp["spec"], bad)
            self.assertEqual(c.exception.status, status)
        with self.assertRaises(speckit.SpecKitError) as c:
            k.doc(str(EDGE), "005-docs-only", "spec")
        self.assertEqual(c.exception.status, 404)
        with mock.patch.object(speckit, "MAX_DOC_BYTES", 64):                      # حد الحجم: الوثيقة تُقتطع بعلامة، و tasks.md الأكبر لا يُحلَّل ناقصاً
            d = speckit.SpecKit._read(ptools.ProjectTools(str(AR)), AR_SPEC + "/spec.md", 64)
            self.assertEqual((len(d[1]), d[2]), (64, True))
        with mock.patch.object(speckit.SpecKit, "_read", staticmethod(lambda tools, rel, limit=0: (rel, b"## x\n", True, 0.0))):
            with self.assertRaises(speckit.SpecKitError) as c:
                k.spec(str(AR), exp["spec"])
            self.assertEqual(c.exception.status, 409)

    def test_loop_probe_failure_does_not_break_the_panel(self):
        def boom(root):
            raise OSError("proc")
        k = kit(AR, loop=boom)
        self.assertEqual(k.roots()["roots"][0]["handoff_running"], False)
        self.assertEqual(k.specs(str(AR))["handoff_running"], False)

    def test_module_never_writes_or_reads_handoff_state(self):
        """FR-519 — لا فتح للكتابة، ولا ذكر لـ HANDOFF.md أو ‎.claude‎ في كود القراءة."""
        src = Path(HUB, "agent", "speckit.py").read_text(encoding="utf-8")
        code = "\n".join(ln.split("#")[0] for ln in src.split('"""')[2::2] for ln in ln.splitlines())
        for word in ('"w"', '"wb"', '"a"', "write_text", "write_bytes", "os.replace", "os.remove", "unlink", "mkdir", "subprocess", "HANDOFF", ".claude"):
            self.assertNotIn(word, code, word)
        self.assertLessEqual(ta.imported_names(Path(HUB, "agent", "speckit.py"), "chat_module") | ta.imported_names(Path(HUB, "agent", "speckit.py"), "server"), set())


class Routes(ta.ChatBase):
    """مسارات القراءة ‎/api/speckit/*‎ على تطبيق مؤقت، ثم على تطبيق الخادم نفسه (بحارسه)."""

    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        from agent import routes
        self.before = fingerprint(FIX)
        self.addCleanup(lambda: self.assertEqual(fingerprint(FIX), self.before))
        self.projects = [{"id": "ar", "name": "شروة (fixture)", "path": str(AR)}, {"id": "en", "path": str(EN)}]
        self.running = set()
        self.chat.save_settings({"api_tools_root": str(self.proj), "api_folders": [str(EDGE), str(AR)]})
        self.app = FastAPI()
        self.router = routes.build_router(self.chat, list_projects=lambda: self.projects, loop_running=lambda root: root in self.running)
        self.app.include_router(self.router)

    def get(self, path, app=None, headers=(), **q):
        st, body = self.e.tc.call(app or self.app, "GET", path, query=urllib.parse.urlencode(q), headers=headers)
        return st, json.loads(body)

    def test_read_endpoints(self):
        """T045 — العقد في plan.md §5.3."""
        st, d = self.get("/api/speckit/roots")
        self.assertEqual(st, 200)
        self.assertEqual([(r["root"], r["label"], r["source"], r["has_specs"], r["handoff_running"]) for r in d["roots"]],
                         [(str(AR), "شروة (fixture)", "project", True, False), (str(EN), "en", "project", True, False),
                          (str(EDGE), "edge", "folder", True, False), (str(self.proj), "proj", "folder", False, False)])
        self.running.add(os.path.realpath(AR))
        self.assertTrue(self.get("/api/speckit/roots")[1]["roots"][0]["handoff_running"])
        st, d = self.get("/api/speckit/specs", root=str(AR))
        self.assertEqual((st, d["containers"], d["specs"][0]["id"], d["specs"][0]["progress"]["total"], d["handoff_running"]),
                         (200, ["apps/sharwa-front/specs"], "027-ai-actions-core", 14, True))
        st, d = self.get("/api/speckit/spec", root=str(AR), spec="027-ai-actions-core")
        self.assertEqual((st, [t["key"] for t in d["tasks"]][:5], d["warnings"], len(d["sha"])), (200, ["1", "2", "16", "16-ب", "17"], [], 64))
        st, d = self.get("/api/speckit/doc", root=str(EN), spec=EN_SPEC, name="plan")
        self.assertEqual((st, d["path"], d["truncated"]), (200, EN_SPEC + "/plan.md", False))
        self.assertTrue(d["text"].startswith("# Implementation Plan"))
        self.assertEqual(self.get("/api/speckit/doc", root=str(EN), spec=EN_SPEC)[1]["name"], "spec")           # الافتراضي
        self.assertEqual(self.get("/api/speckit/specs", root=str(self.proj))[1]["specs"], [])                    # مشروع بلا ‎specs/‎

    def test_rejections(self):
        """AC-5.8"""
        for path, q, status in (("/api/speckit/specs", {"root": str(self.dir)}, 404), ("/api/speckit/specs", {}, 400), ("/api/speckit/specs", {"root": HUB}, 404),
                                ("/api/speckit/spec", {"root": str(AR), "spec": "../../HANDOFF"}, 400), ("/api/speckit/spec", {"root": str(AR), "spec": "999-none"}, 404),
                                ("/api/speckit/spec", {"root": str(AR)}, 400), ("/api/speckit/doc", {"root": str(AR), "spec": "027-ai-actions-core", "name": "../HANDOFF"}, 400),
                                ("/api/speckit/doc", {"root": "/etc", "spec": "027-ai-actions-core", "name": "spec"}, 404),
                                ("/api/speckit/spec", {"root": str(EDGE), "spec": "005-docs-only"}, 404)):
            st, d = self.get(path, **q)
            self.assertEqual(st, status, (path, q))
            self.assertTrue(d["detail"])
        self.chat.save_settings({"api_folders": []})                               # المجلد يخرج من المحفوظات ⇒ لم يعد مسموحاً
        self.assertEqual(self.get("/api/speckit/specs", root=str(EDGE))[0], 404)

    def test_mounted_on_the_server_app(self):
        import server
        self.assertNotEqual(os.path.realpath(server.DATA_DIR), os.path.realpath(os.path.join(HUB, "data")))
        chat = server._chat_router.chat
        old_projects = server.PROJECTS_FILE.read_bytes() if server.PROJECTS_FILE.exists() else None
        old = {k: chat.settings()[k] for k in ("api_tools_root", "api_folders")}

        def restore():
            chat.save_settings(old)
            server.PROJECTS_FILE.write_bytes(old_projects) if old_projects is not None else server.PROJECTS_FILE.unlink(missing_ok=True)
        self.addCleanup(restore)
        server.save_projects([{"id": "fx", "name": "fixture", "path": str(AR), "defaults": {}}])
        chat.save_settings({"api_tools_root": str(self.proj), "api_folders": []})
        with mock.patch.object(server, "find_loop", lambda root: None) as _, mock.patch.object(server, "loop_lock_held", lambda root: False):
            st, d = self.get("/api/speckit/roots", app=server.app)
            self.assertEqual((st, [(r["root"], r["source"], r["handoff_running"]) for r in d["roots"]]), (200, [(str(AR), "project", False), (str(self.proj), "folder", False)]))
            self.assertEqual(self.get("/api/speckit/spec", app=server.app, root=str(AR), spec="027-ai-actions-core")[1]["next"]["key"], "2")
            self.assertEqual(self.get("/api/speckit/specs", app=server.app, root=str(EN))[0], 404)
        seen = []
        with mock.patch.object(server, "find_loop", lambda root: seen.append(str(root)) or {"pid": 1}), mock.patch.object(server, "loop_lock_held", lambda root: False):
            self.assertTrue(self.get("/api/speckit/specs", app=server.app, root=str(AR))[1]["handoff_running"])
        self.assertEqual(seen, [os.path.realpath(AR)])
        st, _ = self.e.tc.call(server.app, "GET", "/api/speckit/roots", headers=[("host", "evil.example")])
        self.assertEqual(st, 403)                                                  # LocalGuard يغطي المسارات الجديدة


# ══ المهمة 6: الجسر — السياق والتشغيل وسطر النتيجة والتعليم والتحقق ═══════════════════════════════════════════════
class Pure(unittest.TestCase):
    """دوال خالصة في agent/speckit_run.py و agent/turn_context.py."""

    def test_result_line(self):
        """T053 — آخر سطر ‎SPECKIT-RESULT‎، وبنود المهمة وحدها."""
        from agent.speckit_run import parse_result
        info = {"items": ["T005"], "task_items": ["T004", "T005", "T006", "L30"]}
        self.assertIsNone(parse_result("تم بلا سطر نتيجة", info))
        self.assertIsNone(parse_result("", info))
        r = parse_result("نص\nSPECKIT-RESULT: done=T005 pending=T006 verify=pass\n", info)
        self.assertEqual((r["done"], r["pending"], r["verify"], r["unknown"]), (["T005"], ["T006"], "pass", []))
        r = parse_result("SPECKIT-RESULT: done=T001 verify=fail\nثم\n**SPECKIT-RESULT:** done=`T005`, t004 ,T999,T005 pending=none verify=Skipped.", info)
        self.assertEqual((r["done"], r["pending"], r["verify"], r["unknown"]), (["T005", "T004"], [], "skipped", ["T999"]))      # الأخير يغلب، وبلا تكرار
        r = parse_result("speckit-result: done= pending=T006,L30 verify=ربما", info)
        self.assertEqual((r["done"], r["pending"], r["verify"]), ([], ["T006", "L30"], None))
        self.assertEqual(parse_result("في منتصف السطر SPECKIT-RESULT: done=T005", info), None)
        self.assertLessEqual(len(parse_result("SPECKIT-RESULT: done=T005 " + "x" * 900, info)["line"]), 300)

    def test_turn_context_helpers(self):
        """T050 — الوسوم العامة فقط تخرج في الحدث و meta، والمعالج لا يُسقط حفظ الرد."""
        from agent import turn_context as tctx
        tc = tctx.make("سياق", checkpoint=True, protect=["a/tasks.md", "HANDOFF.md", ".claude/"], speckit={"task": "2", "items": ["T005"]})
        self.assertEqual(tctx.tags(tc), {"speckit": {"task": "2", "items": ["T005"]}})
        self.assertEqual((tctx.tags(None), tctx.user_meta(None), tctx.user_meta(tc)), ({}, {}, {"turn_context": tc}))
        ctx = {"text": "أصل", "files_dir": "/x"}
        self.assertEqual((tctx.apply(ctx, tc), ctx, tctx.apply(ctx, None), tctx.apply(ctx, {"text": ""})),
                         ({"text": "أصل\n\nسياق", "files_dir": "/x"}, {"text": "أصل", "files_dir": "/x"}, ctx, ctx))
        self.assertEqual(tctx.saved({"meta_json": json.dumps({"turn_context": tc})}), tc)
        for bad in ({}, {"meta_json": None}, {"meta_json": "{"}, {"meta_json": json.dumps({"turn_context": "نص"})}, {"meta_json": json.dumps({"turn_context": {"text": 5}})}):
            self.assertIsNone(tctx.saved(bad))
        meta = {}
        tctx.finish(tc, "SPECKIT-RESULT: done=T005 verify=pass", meta)
        self.assertEqual((meta["speckit"]["task"], meta["speckit"]["result"]["done"], meta["speckit"]["result"]["verify"]), ("2", ["T005"], "pass"))
        with mock.patch.dict(tctx.FINISHERS, {"speckit": lambda v, text: 1 / 0}):
            meta = {}
            tctx.finish(tc, "x", meta)
            self.assertEqual(meta, {"speckit": {"task": "2", "items": ["T005"]}})
        job = ta.FakeJob("auto", "/x")
        self.assertIsNone(tctx.blocked(job, "a/tasks.md"))                         # دور بلا سياق: لا حماية
        job.turn_context = tc
        for rel in ("a/tasks.md", "A/Tasks.md", "HANDOFF.md", "handoff.md", ".claude/settings.json", ".claude/x/y", ".claude", "a\\tasks.md"):
            self.assertIn("محمي", tctx.blocked(job, rel), rel)
        for rel in ("a/tasks.md.bak", "b/tasks.md", "tasks.md", "docs/HANDOFF.md", ".claude-other/x", "src/.claude/x", "", None):
            self.assertIsNone(tctx.blocked(job, rel), rel)

    def test_compose_respects_the_budget_and_marks_every_cut(self):
        """FR-511 — الميزانية حد أعلى، وكل اقتطاع معلَّم بمسار ملفه؛ وقسم المهمة أولى بالمساحة."""
        from agent import speckit_run as run
        tasks = "## المهمة 5 — كبيرة\n\n**التحقق:** `make test`\n\n" + "".join(f"- [ ] T{n:03d} بند {'س' * 60}\n" for n in range(1, 120))
        parsed = speckit.parse_tasks(tasks)
        task = parsed["tasks"][0]
        spec = "# مواصفة\n\n## 1. الخلاصة\n\n" + "خ" * 9000 + "\n\n## 5. الحراس\n\n" + "- **G-01** " + "ح" * 9000 + "\n"
        plan = "# خطة\n\n## 3. المهمة 5 — كبيرة\n\n" + "ط" * 9000 + "\n\n## 4. المهمة 50 — أخرى\n\nلا يخص المهمة 5 إطلاقاً؟ بل يذكرها.\n"
        for budget in (4000, 8000, 24000, 200000):
            c = run.compose("مشروع", "specs/005-big", "specs/005-big/tasks.md", tasks, parsed, task, ["T001"], spec, plan, budget)
            self.assertLessEqual(c["chars"], budget, budget)
            self.assertEqual((c["chars"], c["budget"], c["verify"]), (len(c["text"]), budget, ["make test"]))
            self.assertEqual(c["truncated"], budget < 200000)
            self.assertEqual(c["text"].count("اقتُطع"), len(c["cuts"]))
            for title in ("## قواعد التنفيذ", "## الحراس (من spec.md)", "## خلاصة المواصفة", "## من الخطة (plan.md)", "## قسم المهمة (حرفياً من tasks.md)", "SPECKIT-RESULT: done="):
                self.assertIn(title, c["text"], (budget, title))
            self.assertLess(c["text"].index("## الحراس"), c["text"].index("## قسم المهمة"))
        full = run.compose("مشروع", "specs/005-big", "specs/005-big/tasks.md", tasks, parsed, task, [], spec, plan, 200000)
        self.assertIn(tasks.strip(), full["text"])                                 # قسم المهمة حرفياً
        self.assertIn("لا بنود غير منجزة", full["text"])
        cut = run.compose("مشروع", "specs/005-big", "specs/005-big/tasks.md", tasks, parsed, task, ["T001"], spec, plan, 8000)
        self.assertIn("specs/005-big/spec.md", cut["text"])
        self.assertIn("T001 بند", cut["text"])
        bare = run.compose("مشروع", "specs/005-big", "specs/005-big/tasks.md", tasks, parsed, task, ["T001"], None, None, 200000)      # بلا spec.md ولا plan.md
        self.assertEqual((bare["truncated"], "## الحراس" in bare["text"], "## من الخطة" in bare["text"]), (False, False, False))

    def test_plan_slice_picks_only_this_task(self):
        from agent.speckit_run import plan_slice
        ar = speckit.parse_tasks((AR / AR_SPEC / "tasks.md").read_bytes().decode())
        plan = (AR / AR_SPEC / "plan.md").read_text(encoding="utf-8")
        by = {t["key"]: t for t in ar["tasks"]}
        self.assertEqual(plan_slice(plan, by["2"]), "## 3. المهمة 2 — المنفّذ\n\n`execute_action` يأخذ قفلاً ثم يتحقق من الحراس.")
        self.assertIn("نص ثابت من جدول", plan_slice(plan, by["16-ب"]))
        self.assertEqual(plan_slice(plan, by["16"]), "")                           # ‎المهمة 16‎ لا تطابق ‎المهمة 16-ب‎
        one = plan_slice(plan, by["1"])                                            # قسمها + سطر يذكر أحد ملفاتها تحت عنوان قسمه
        self.assertIn("## 2. المهمة 1 — الأساس", one)
        self.assertNotIn("execute_action", one)
        own = Path(HUB, "specs", "002-unified-agent-engine")
        t5 = speckit.find_task(speckit.parse_tasks((own / "tasks.md").read_text(encoding="utf-8")), "5")
        s = plan_slice((own / "plan.md").read_text(encoding="utf-8"), t5)
        self.assertIn("| `agent/speckit.py` | الاكتشاف، محلّل `tasks.md`", s)
        self.assertIn("tests/test_speckit.py", s)
        en = speckit.parse_tasks((EN / EN_SPEC / "tasks.md").read_text(encoding="utf-8"))
        eplan = (EN / EN_SPEC / "plan.md").read_text(encoding="utf-8")
        self.assertIn("Storage service wraps SQLite", plan_slice(eplan, en["tasks"][1]))
        self.assertIn("Native HTML5 drag events", plan_slice(eplan, en["tasks"][3]))
        self.assertEqual(plan_slice(eplan, en["tasks"][0]), "")
        self.assertEqual(plan_slice(plan, ar["tasks"][-1]), "")                    # قسم عام


VERIFY_TASKS = """# مهام للتحقق

## المهمة 1 — أوامر

**التحقق:**

- `python -m pytest -q tests/unit`
- `git push origin main`
- `git reset --hard HEAD~1`

- [ ] T001 بند
- [x] T002 منجز

## المهمة 2 — بلا أوامر

- [x] T003 منجز
"""


class BridgeBase(ta.ChatBase):
    """عُدّة جسر التنفيذ: نسخة مؤقتة من fixture العربية، تطبيق بمسارات ‎agent/‎، ومسجِّل أوامر (لا أمر حقيقي يُنفَّذ).
    بلا اختبارات: يرثها ‎Bridge‎ هنا واختبارات التكامل في ‎tests/test_e2e.py‎."""
    SPEC = "027-ai-actions-core"
    NEW = "api/ai_actions/guard.py"
    REPLY = "نُفّذ البند.\n\nSPECKIT-RESULT: done=T005 pending=T006 verify=skipped"

    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        from agent import routes
        self.fix = fingerprint(FIX)
        self.root = self.dir / "sharwa"
        shutil.copytree(AR, self.root)
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "handoff-loop.sh").write_text("#!/bin/bash\n# حلقة handoff (وهمية)\n")
        (self.root / ".claude" / "handoff-state.json").write_text('{"task": 2}\n')
        (self.root / "api" / "ai_actions").mkdir(parents=True)
        self.tasks = self.root / AR_SPEC / "tasks.md"
        self.tasks0 = self.tasks.read_bytes()
        self.handoff = self.state()
        self.addCleanup(self.untouched)
        self.running = set()
        self.projects = [{"id": "sharwa", "name": "شروة", "path": str(self.root)}]
        self.chat.save_settings({"api_tools_root": str(self.root), "api_folders": [str(self.proj)]})
        self.app = FastAPI()
        self.router = routes.build_router(self.chat, list_projects=lambda: self.projects, loop_running=lambda root: root in self.running)
        self.app.include_router(self.router)

    def state(self) -> dict:
        return {k: v for k, v in fingerprint(self.root).items() if k == "HANDOFF.md" or k.startswith(".claude")}

    def untouched(self):
        """AC-5.7 — بصمة ‎HANDOFF.md‎ و ‎.claude/‎ قبل الاختبار وبعده، والـ fixtures الأصلية كذلك."""
        self.assertEqual(self.state(), self.handoff, "HANDOFF.md أو ‎.claude/‎ تغيّر")
        self.assertEqual(len(self.handoff), 4)
        self.assertEqual(fingerprint(FIX), self.fix)

    def post(self, path, app=None, headers=(), **body):
        st, raw = self.e.tc.call(app or self.app, "POST", path, json.dumps(body), headers=headers)
        return st, json.loads(raw or b"null")

    def body(self, **kw):
        return {"root": str(self.root), "spec": self.SPEC, "task": "2", **kw}

    def approver(self, uid, decision="approve"):
        """يحسم كل بطاقة موافقة تظهر على دور المحادثة، من خيط آخر كما تفعل الصفحة ⇒ قائمة ما عُرض."""
        seen = []

        def loop():
            t0, handled = time.time(), set()
            while time.time() - t0 < 15:
                j = self.chat.jobs.get(uid)
                if j is not None:
                    for ev in [e for e in list(j.events) if e["type"] == "tool_approval_required" and e["approval_id"] not in handled]:
                        handled.add(ev["approval_id"])
                        seen.append(ev)
                        try:
                            self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": decision})
                        except Exception:       # noqa: BLE001 — انتهى الدور قبل الحسم
                            pass
                    if j.done:
                        return
                time.sleep(0.01)
        t = threading.Thread(target=loop)
        t.start()
        self.addCleanup(t.join, 15)
        return seen

    def run_task(self, wait=True, approve="approve", **kw):
        st, d = self.post("/api/speckit/run", **self.body(**kw))
        self.assertEqual(st, 200, d)
        seen = self.approver(d["conversation_uuid"], approve) if approve else []
        return d, (self.e.tc.wait_job(self.chat, d["conversation_uuid"]) if wait else None), seen

    def write_call(self, kind, path=None, content="GUARD = True\n"):
        """ردّا المزوّد الوهمي: نداء ‎write_file‎ ثم نص ينتهي بسطر النتيجة ⇒ (جسم الطلب، المصدر)."""
        fp, tc, inp = self.e.fp, self.e.tc, {"path": path or self.NEW, "content": content}
        if kind == "openai":
            s, ref = self.account(kind, [fp.oa_tools(("c1", "write_file", inp)), fp.oa_text(self.REPLY)])
            return {"account": ref, "model": "m-a"}, s
        if kind == "gemini":
            s, ref = self.account(kind, [{"sse": [fp.gm({"functionCall": {"name": "write_file", "args": inp}, "thoughtSignature": "S"}, finish="STOP")]},
                                         {"sse": [fp.gm({"text": self.REPLY}, finish="STOP")]}])
            return {"account": ref, "model": "m-a"}, s
        if kind == "api":
            self.chat.set_api_key("sk-ant-api03-TESTONLYNOTAKEY0000")
            client = tc.ScriptClient(lambda kw, n: tc.tool_round(n, "write_file", inp) if n % 2 else tc.text_round(self.REPLY))
            self.chat._client = lambda: (tc.FakeAnthropic, client)
            return {"provider": "api", "model": "opus"}, client
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([{"name": "Write", "input": {"file_path": str(self.root / inp["path"]), "content": content}}])
        self.addCleanup(os.environ.pop, "FAKE_CLAUDE_PERM", None)
        return {"provider": "cli", "model": "opus"}, None


class VerifyStream(BridgeBase):
    """004 T5 (FR-115، AC-1.9) — بث أمر التحقق وإيقافه: الفحوص نفسها، المخرج أثناء التنفيذ، والنتيجة بشكل المسار المتزامن."""

    def setUp(self):
        super().setUp()
        d = self.root / "apps" / "sharwa-front" / "specs" / "050-verify"
        d.mkdir()
        (d / "tasks.md").write_text(VERIFY_TASKS, encoding="utf-8")
        self.b = {"root": str(self.root), "spec": "050-verify", "task": "1"}
        self.runner = self.router.speckit_runner
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)

    def stream(self, job):
        st, raw = self.e.tc.call(self.app, "GET", f"/api/speckit/verify/{job}/stream")
        events = []
        for block in raw.decode("utf-8").split("\n\n"):
            lines = [ln for ln in block.split("\n") if ln and not ln.startswith(":")]
            if lines:
                events.append((lines[0].split(": ", 1)[1], json.loads(lines[1].split(": ", 1)[1])))
        return st, events

    def test_output_arrives_before_the_command_ends_and_the_result_matches_the_sync_route(self):
        calls = []

        def fake(tools, command, timeout, on_output=None):
            calls.append((tools.root, tools.env, command, timeout, on_output is not None))
            if on_output:
                on_output("سطر أول\n")
                self.gate.wait(10)
                on_output("سطر ثانٍ\n")
            return f"$ {command}\nسطر أول\nسطر ثانٍ\n[رمز الخروج 0 · 0.2ث]", False, "خروج 0 · 0.2ث"
        with mock.patch.object(ptools.ProjectTools, "run_command", fake):
            st, started = self.post("/api/speckit/verify/start", index=0, **self.b)
            self.assertEqual((st, started["command"], started["task"], started["index"]), (200, "python -m pytest -q tests/unit", "1", 0))
            job = self.runner.verify_job(started["job"])
            self.assertEqual(job.wait(0, 5), (["سطر أول\n"], None))                           # المخرج وصل والأمر ما زال يعمل
            self.assertEqual(self.post("/api/speckit/verify/start", index=0, **self.b)[0], 409)          # تحقق واحد على المشروع
            self.assertEqual(self.post("/api/speckit/verify", index=0, **self.b)[0], 409)
            self.gate.set()
            st, events = self.stream(started["job"])
            self.assertEqual((st, [k for k, _ in events], [e["text"] for k, e in events if k == "output"]),
                             (200, ["output", "output", "done"], ["سطر أول\n", "سطر ثانٍ\n"]))
            done = events[-1][1]
            st, sync = self.post("/api/speckit/verify", index=0, **self.b)                       # المسار القائم على الأمر نفسه
            self.assertEqual(st, 200)
            self.assertEqual({k: v for k, v in done.items() if k != "duration_ms"}, {k: v for k, v in sync.items() if k != "duration_ms"})
            self.assertEqual(set(done), {"command", "ok", "exit_code", "output", "info", "duration_ms", "clipped", "task", "index"})
            self.assertEqual(calls, [(os.path.realpath(self.root), "wsl", "python -m pytest -q tests/unit", 1800, True),
                                     (os.path.realpath(self.root), "wsl", "python -m pytest -q tests/unit", 1800, False)])
            self.assertEqual(self.runner.verifying, set())
            self.assertEqual(self.stream(started["job"])[1], events)                             # إعادة الاتصال بعد الانتهاء: المخرج كله ثم النتيجة
            self.assertEqual(self.post(f"/api/speckit/verify/{started['job']}/stop")[1], {"job": started["job"], "stopping": False})

    def test_stop_kills_the_command_and_reports_stopped(self):
        seen = []

        def fake(tools, command, timeout, on_output=None):
            on_output("يعمل…\n")
            for _ in range(400):
                if tools.cancel():                       # ما يفعله ‎run_command‎ الحقيقي: يقتل مجموعة العمليات ثم يرمي
                    seen.append("killed")
                    raise ptools.ToolError("أُوقف التنفيذ (قُتلت مجموعة العمليات)")
                time.sleep(0.02)
            return "$ x\n[رمز الخروج 0 · 8ث]", False, "خروج 0 · 8ث"
        with mock.patch.object(ptools.ProjectTools, "run_command", fake):
            job = self.post("/api/speckit/verify/start", index=0, **self.b)[1]["job"]
            self.assertEqual(self.runner.verify_job(job).wait(0, 5)[0], ["يعمل…\n"])
            self.assertEqual(self.post(f"/api/speckit/verify/{job}/stop"), (200, {"job": job, "stopping": True}))
            st, events = self.stream(job)
        done = events[-1][1]
        self.assertEqual((events[-1][0], done["ok"], done["stopped"], done["exit_code"], done["info"], seen), ("done", False, True, None, "أُوقف أمر التحقق", ["killed"]))
        self.assertIn("يعمل…", done["output"])
        self.assertEqual(self.runner.verifying, set())                                           # المشروع تحرّر لتحقق تالٍ

    def test_start_applies_every_check_of_the_sync_route_and_failures_become_results(self):
        ran = []

        def fake(tools, command, timeout, on_output=None):
            ran.append(command)
            raise ptools.ToolError("تعذّر الإقلاع")
        with mock.patch.object(ptools.ProjectTools, "run_command", fake):
            st, r = self.post("/api/speckit/verify/start", index=1, **self.b)                    # مصعَّد بلا تأكيد
            self.assertEqual((st, r["detail"]["needs_confirm"]), (409, True))
            self.assertEqual(self.post("/api/speckit/verify/start", index=2, confirm=True, **self.b)[0], 403)        # محظور
            for extra, status in (({"index": 3}, 404), ({"index": "x"}, 400), ({"index": 0, "command": "echo من العميل"}, 409), ({"index": 0, "task": "9"}, 404),
                                  ({"index": 0, "root": str(self.dir)}, 404), ({"index": 0, "env": "windows"}, 409)):
                self.assertEqual(self.post("/api/speckit/verify/start", **{**self.b, **extra})[0], status, extra)
            self.running.add(os.path.realpath(self.root))                                        # حلقة handoff
            self.assertEqual(self.post("/api/speckit/verify/start", index=0, **self.b)[0], 409)
            self.running.clear()
            self.assertEqual((ran, self.runner.jobs, self.runner.verifying), ([], {}, set()))    # لا شيء نُفّذ ولا مهمة سُجّلت
            job = self.post("/api/speckit/verify/start", index=0, **self.b)[1]["job"]
            st, events = self.stream(job)
        done = events[-1][1]
        self.assertEqual((done["ok"], "تعذّر الإقلاع" in done["error"], "stopped" in done, ran), (False, True, False, ["python -m pytest -q tests/unit"]))
        for path in ("/api/speckit/verify/nope/stop",):
            self.assertEqual(self.post(path)[0], 404)
        self.assertEqual(self.e.tc.call(self.app, "GET", "/api/speckit/verify/nope/stream")[0], 404)

    def test_the_job_registry_and_the_stream_are_bounded(self):
        with mock.patch.object(ptools.ProjectTools, "run_command", lambda tools, command, timeout, on_output=None: (f"$ {command}\n[رمز الخروج 0 · 0ث]", False, "خروج 0 · 0ث")):
            ids = []
            for _ in range(speckit_run.JOBS_KEEP + 5):
                ids.append(self.post("/api/speckit/verify/start", index=0, **self.b)[1]["job"])
                self.assertIsNotNone(self.runner.verify_job(ids[-1]).wait(0, 5)[1])
                for _ in range(200):
                    if not self.runner.verifying:
                        break
                    time.sleep(0.005)
        self.assertEqual((len(self.runner.jobs), ids[-1] in self.runner.jobs, ids[0] in self.runner.jobs), (speckit_run.JOBS_KEEP, True, False))
        job = speckit_run.VerifyJob("c", "1", 0)
        with mock.patch.object(speckit_run, "JOB_STREAM_MAX", 10):
            job.push("12345678")
            job.push("abcdefgh")
            job.push("لن يُضاف")
        self.assertEqual((job.capped, len(job.chunks), job.text().startswith("12345678ab\n…[توقف بث المخرج")), (True, 2, True))


class RunCommandStream(unittest.TestCase):
    """004 T5 — المعامل ‎on_output‎ في ‎ProjectTools.run_command‎ على المنفّذ الحقيقي (لا مسجِّل هنا)."""

    def test_run_command_streams_real_output_and_returns_the_same_result(self):
        """‎on_output‎ إضافة بحتة: عملية Python حقيقية (بلا صدفة)، والمخرج يُفكّ تزايدياً ولو قُسم محرف بين مقطعين."""
        root = tempfile.mkdtemp(prefix="run-stream-")
        self.addCleanup(shutil.rmtree, root, True)
        tools = ptools.ProjectTools(root)
        code = ("import sys, time\n"
                "b = 'مرحبا\\n'.encode()\n"
                "sys.stdout.buffer.write(b[:3]); sys.stdout.flush(); time.sleep(0.15)\n"            # محرف عربي مقسوم
                "sys.stdout.buffer.write(b[3:] + b'second\\n'); sys.stdout.flush()\n")
        got = []
        with mock.patch.object(tools, "command_argv", return_value=[sys.executable, "-u", "-c", code]):
            out, err, info = tools.run_command("py", 30, on_output=got.append)
            plain = tools.run_command("py", 30)
            boom = tools.run_command("py", 30, on_output=lambda text: 1 / 0)                      # مستمع يفشل لا يُفشل الأمر
        self.assertEqual(("".join(got), err, "\ufffd" in "".join(got)), ("مرحبا\nsecond\n", False, False))
        self.assertGreaterEqual(len(got), 2)
        for res in (plain, boom):
            self.assertEqual((res[1], res[0].split("\n")[2:4]), (False, ["مرحبا", "second"]))
        self.assertEqual(out.split("\n")[:4], plain[0].split("\n")[:4])


class Bridge(BridgeBase):
    """T050…T057 — جسر التنفيذ: السياق، التشغيل، التعليم، التحقق."""

    # ── السياق ──────────────────────────────────────────────────────────────────────────────────────
    def test_context_preview(self):
        """T051 / FR-511 / FR-515 — معاينة بلا بدء دور."""
        st, d = self.post("/api/speckit/context", **self.body())
        self.assertEqual(st, 200, d)
        text = d["text"]
        for part in ("# سياق مهمة Spec-Kit", "المشروع: شروة", f"المواصفة: {self.SPEC}", f"‎{AR_SPEC}/‎", "المهمة: 2 — المنفّذ والحراس", f"‎{AR_SPEC}/tasks.md‎ السطر",
                     "البنود المطلوبة الآن: T005، T006", "تقدّم المهمة: 2 / 4 · تقدّم المواصفة: 7 / 14", "## قواعد التنفيذ", f"لا تعدّل ‎{AR_SPEC}/tasks.md‎",
                     "لا تلمس ‎HANDOFF.md‎", "SPECKIT-RESULT: done=T001,T002 pending=T003 verify=pass", "**G-01** لا تنفيذ بلا موافقة صريحة", "## خلاصة المواصفة",
                     "المساعد ينفّذ إجراءات محددة", "## 3. المهمة 2 — المنفّذ", "`execute_action` يأخذ قفلاً", "## المهمة 2 — المنفّذ والحراس  (US1، US3)",
                     "- [ ] T005 [US3] رفض الطلبات خارج النطاق", "- [X] T007 بند منجز بحرف X كبير"):
            self.assertIn(part, text, part)
        for absent in ("نص ثابت من جدول", "## المهمة 16", "القرارات المفتوحة", "\r", "ملف حالة handoff"):
            self.assertNotIn(absent, text, absent)
        self.assertEqual((d["chars"], d["truncated"], d["cuts"], d["items"], d["task"]["key"], d["budget"]),
                         (len(text), False, [], ["T005", "T006"], "2", 24000))
        self.assertEqual(d["verify"], ["python manage.py test ai_actions.tests.test_executor"])
        self.assertEqual(self.post("/api/speckit/context", **self.body(items=["T004"]))[1]["items"], ["T004"])
        self.assertIn("المهمة: 16-ب — رفض ثابت", self.post("/api/speckit/context", **self.body(task="16-ب"))[1]["text"])
        self.assertEqual(self.post("/api/speckit/context", **self.body(task="1"))[1]["items"], [])                # كلها منجزة: المعاينة تبقى
        section = [t for t in speckit.parse_tasks(self.tasks0.decode())["tasks"] if t["kind"] == "section"][0]
        for body, status in ((self.body(items=["T001"]), 400), (self.body(items=[]), 400), (self.body(items="T005"), 400), (self.body(task="9"), 404),
                             (self.body(task=section["key"]), 409), (self.body(task=None), 404), (self.body(spec="../x"), 400), (self.body(root=str(self.dir)), 404),
                             ({"root": str(self.root)}, 400)):
            st, d = self.post("/api/speckit/context", **body)
            self.assertEqual(st, status, body)
        # ميزانية صغيرة ومواصفة كبيرة: اقتطاع معلَّم والحد محترم
        spec = self.root / AR_SPEC / "spec.md"
        spec.write_text(spec.read_text(encoding="utf-8").replace("- **G-02**", "- **G-02** " + "حارس طويل " * 900), encoding="utf-8")
        self.assertEqual(self.chat.save_settings({"speckit_context_budget": 100})["speckit_context_budget"], 4000)       # الحد الأدنى
        st, d = self.post("/api/speckit/context", **self.body())
        self.assertEqual((st, d["truncated"], d["cuts"], d["budget"]), (200, True, ["الحراس (من spec.md)"], 4000))
        self.assertLessEqual(d["chars"], 4000)
        self.assertIn(f"اقرأ الباقي بأداة القراءة من ‎{AR_SPEC}/spec.md‎", d["text"])
        self.assertIn("- [ ] T005 [US3] رفض الطلبات خارج النطاق", d["text"])        # قسم المهمة كامل
        with self.assertRaises(self.e.am.ArchiveError):
            self.chat.save_settings({"speckit_context_budget": "كبير"})
        self.assertEqual((self.chat.jobs, self.chat.checkpoints.base.exists()), ({}, False))      # لا دور ولا نقطة
        self.running.add(os.path.realpath(self.root))                              # أثناء حلقة handoff: المعاينة قراءة فتبقى متاحة
        self.assertEqual(self.post("/api/speckit/context", **self.body())[0], 200)

    def test_no_task_heads_disables_running(self):
        shutil.copytree(EDGE / "specs" / "004-no-heads", self.root / "apps" / "sharwa-front" / "specs" / "004-no-heads")
        for path in ("/api/speckit/context", "/api/speckit/run"):
            st, d = self.post(path, **self.body(spec="004-no-heads", task="1"))
            self.assertEqual(st, 409)
            self.assertIn("التشغيل معطَّل", d["detail"])
        self.assertEqual(self.chat.jobs, {})

    # ── التشغيل ─────────────────────────────────────────────────────────────────────────────────────
    def test_run_on_the_four_fake_providers(self):
        """AC-5.4 — السياق وصل للنموذج، ونقطة قبل أول تعديل (مفروضة ولو عُطّلت)، وبطاقة موافقة في ‎ask‎."""
        self.chat.save_settings({"checkpoints": False})
        for kind in ("openai", "gemini", "api", "cli"):
            with self.subTest(kind):
                opts, src = self.write_call(kind)
                target = self.root / self.NEW
                target.unlink(missing_ok=True)
                d, j, cards = self.run_task(**opts)
                uid = d["conversation_uuid"]
                self.assertIsNone(j.error)
                self.assertEqual((d["user_message_id"], d["assistant_message_id"], d["speckit"]["task"]), (j.user_mid, j.asst_mid, "2"))
                names, system = self.sent(kind, uid, src)                           # ما وصل النموذج فعلاً
                for part in ("# سياق مهمة Spec-Kit", "المهمة: 2 — المنفّذ والحراس", "- [ ] T005 [US3] رفض الطلبات خارج النطاق", "**G-01**", "SPECKIT-RESULT: done="):
                    self.assertIn(part, system, (kind, part))
                self.assertIn("Write" if kind == "cli" else "write_file", names)
                types = [e["type"] for e in j.events]
                start = j.events[0]
                self.assertEqual((start["type"], start["agent_mode"], start["permission"], start["speckit"]["task"], start["speckit"]["items"]),
                                 ("start", "agent", "ask", "2", ["T005", "T006"]))
                self.assertEqual(len(cards), 1, kind)                              # بطاقة الموافقة ظهرت
                self.assertEqual(cards[0]["name"], "Write" if kind == "cli" else "write_file")
                self.assertEqual(types.count("checkpoint_created"), 1)
                self.assertLess(types.index("tool_approval_required"), types.index("checkpoint_created"))
                self.assertLess(types.index("checkpoint_created"), types.index("tool_end"))                 # النقطة قبل أول تعديل
                u, a = self.rows(uid)[:2]
                self.assertTrue(u["meta"]["turn_context"]["text"].startswith("# سياق مهمة Spec-Kit"))
                self.assertEqual((u["meta"]["turn_context"]["checkpoint"], u["meta"]["turn_context"]["speckit"]["spec"]), (True, AR_SPEC))
                self.assertIn(f"نفّذ المهمة 2 — المنفّذ والحراس (US1، US3) ⚠️ خط أحمر مالي من المواصفة {self.SPEC} (البنود: T005، T006).", u["text"])
                self.assertNotIn("سياق مهمة Spec-Kit", u["text"])                   # السياق لا يظهر في نص الرسالة
                m = a["meta"]
                self.assertEqual((m["status"], m["agent_mode"], m["permission"], m["checkpoint"]["files"]), ("done", "agent", "ask", 1))
                self.assertEqual((m["speckit"]["task"], m["speckit"]["spec"], m["speckit"]["tasks_sha"]), ("2", AR_SPEC, hashlib.sha256(self.tasks0).hexdigest()))
                if kind == "cli":
                    self.assertIsNone(m["speckit"]["result"])                       # claude الوهمي لا يكتب سطر النتيجة
                else:
                    r = m["speckit"]["result"]
                    self.assertEqual((r["done"], r["pending"], r["verify"], r["unknown"]), (["T005"], ["T006"], "skipped", []))
                    self.assertEqual(target.read_text(), "GUARD = True\n")
                cp = self.chat.checkpoints.status(m["checkpoint"]["id"])
                self.assertEqual(([f["path"] for f in cp["files"]], cp["conversation"]), ([self.NEW], uid))
                self.assertEqual(self.tasks.read_bytes(), self.tasks0)             # OD-002.9: النموذج لا يعلّم البنود
                self.assertEqual(self.saved_ws(uid), {"permission": "ask", "env": self.saved_ws(uid)["env"], "root": str(self.root), "agent_mode": "agent"})
                conv = self.arc.get_conversation(uid)
                self.assertEqual(conv["name"], f"Spec-Kit · {self.SPEC} · المهمة 2")
        self.assertEqual(self.ran, [])

    def test_rejected_card_writes_nothing(self):
        """FR-514 — بوابة الموافقة كما هي: الرفض ⇒ لا كتابة ولا نقطة."""
        opts, _ = self.write_call("openai")
        d, j, cards = self.run_task(approve="reject", **opts)
        self.assertEqual((len(cards), (self.root / self.NEW).exists(), [e for e in j.events if e["type"] == "checkpoint_created"]), (1, False, []))
        self.assertNotIn("checkpoint", self.rows(d["conversation_uuid"])[1]["meta"])

    def test_model_cannot_edit_tasks_or_handoff_files(self):
        """OD-002.9 و FR-519 — ‎tasks.md‎ و ‎HANDOFF.md‎ و ‎.claude/‎ محمية من أدوات التعديل في دور Spec-Kit، حتى في ‎auto‎."""
        fp = self.e.fp
        marked = self.tasks0.decode().replace("- [ ] T005", "- [x] T005")
        s, ref = self.account("openai", [fp.oa_tools(("c1", "write_file", {"path": AR_SPEC + "/tasks.md", "content": marked}),
                                                     ("c2", "edit_file", {"path": "HANDOFF.md", "old_text": "HANDOFF", "new_text": "X"}),
                                                     ("c3", "write_file", {"path": ".claude/handoff-state.json", "content": "{}"}),
                                                     ("c4", "write_file", {"path": ".claude/new.json", "content": "{}"}),
                                                     ("c5", "write_file", {"path": self.NEW, "content": "ok\n"})), fp.oa_text(self.REPLY)])
        d, j, cards = self.run_task(permission="auto", account=ref, model="m-a")
        self.assertIsNone(j.error)
        ends = [e for e in j.events if e["type"] == "tool_end"]
        self.assertEqual([(e["ok"], e["info"]) for e in ends[:4]], [(False, "محمي في هذا الدور")] * 4)
        self.assertEqual((ends[4]["ok"], cards, (self.root / self.NEW).read_text()), (True, [], "ok\n"))
        self.assertEqual((self.tasks.read_bytes(), (self.root / ".claude" / "new.json").exists()), (self.tasks0, False))
        results = [b for m in s.posts()[1]["body"]["messages"] if m["role"] == "tool" for b in [m["content"]]]
        self.assertEqual(sum("محمي في هذا الدور" in r for r in results), 4)        # النموذج يُبلَّغ بالسبب
        cp = self.chat.checkpoints.status(self.rows(d["conversation_uuid"])[1]["meta"]["checkpoint"]["id"])
        self.assertEqual([f["path"] for f in cp["files"]], [self.NEW])
        # حارس CLI: الطلب نفسه يُرفض قبل أي بطاقة
        from agent import cli_gate
        job = ta.FakeJob("auto", str(self.root))
        job.cli_tools, job.cli_cwd, job.turn_context = ptools.ProjectTools(str(self.root)), str(self.root), j.turn_context
        for name, path in (("Edit", self.tasks), ("Write", self.root / "HANDOFF.md"), ("Write", self.root / ".claude" / "x.json")):
            plan, deny = cli_gate.build_plan(job, name, {"file_path": str(path), "content": "x", "old_string": "a", "new_string": "b"})
            self.assertEqual(plan, None)
            self.assertIn("محمي في هذا الدور", deny)
        self.assertIsNone(cli_gate.build_plan(job, "Write", {"file_path": str(self.root / self.NEW), "content": "x"})[1])
        # دور عادي (ليس Spec-Kit) على المجلد نفسه: لا حماية إضافية — السلوك القائم كما هو
        s2, ref2 = self.account("openai", [fp.oa_tools(("c1", "write_file", {"path": AR_SPEC + "/tasks.md", "content": marked})), fp.oa_text("تم")])
        uid = self.conv()
        self.assertIsNone(self.send(uid, account=ref2, model="m-a", permission="auto", root=str(self.root)).error)
        self.assertIn(b"- [x] T005", self.tasks.read_bytes())
        self.tasks.write_bytes(self.tasks0)

    def test_retry_and_continue_rebuild_the_same_context(self):
        """FR-512 — السياق محفوظ مع رسالة المستخدم: إعادة المحاولة تحقنه من جديد، والنقطة تبقى مفروضة."""
        fp = self.e.fp
        self.chat.save_settings({"checkpoints": False})
        s, ref = self.account("openai", [fp.http_err(404, "no such model"), fp.oa_tools(("c1", "write_file", {"path": self.NEW, "content": "v2\n"})), fp.oa_text(self.REPLY)])
        d, j, _ = self.run_task(permission="auto", account=ref, model="m-a")
        uid = d["conversation_uuid"]
        self.assertTrue(j.error)
        first = self.rows(uid)[1]["meta"]
        self.assertEqual((first["status"], first["speckit"]["result"]), ("error", None))
        self.chat.retry_turn(uid, {"account": ref, "model": "m-a"})
        j2 = self.e.tc.wait_job(self.chat, uid)
        self.assertIsNone(j2.error)
        self.assertEqual((j2.events[0]["mode"], j2.events[0]["speckit"]["task"], j2.turn_context["checkpoint"]), ("retry", "2", True))
        system = self.sent("openai", uid, s)[1]
        self.assertIn("# سياق مهمة Spec-Kit", system)
        self.assertEqual(system.count("# سياق مهمة Spec-Kit"), 1)
        m = self.rows(uid)[1]["meta"]
        self.assertEqual((m["speckit"]["result"]["done"], m["checkpoint"]["files"], (self.root / self.NEW).read_text()), (["T005"], 1, "v2\n"))
        # إعادة المحاولة على مزوّد آخر (Claude CLI الوهمي): السياق نفسه يصل ملف سياقه
        def stop_last():
            with self.arc.db() as con:
                con.execute("UPDATE messages SET meta_json = json_set(meta_json, '$.status', 'stopped') WHERE id = ?", (self.rows(uid)[1]["id"],))
        stop_last()
        self.chat.retry_turn(uid, {"provider": "cli", "model": "opus"})
        j4 = self.e.tc.wait_job(self.chat, uid)
        self.assertIsNone(j4.error)
        self.assertIn("# سياق مهمة Spec-Kit", self.sent("cli", uid, None)[1])
        self.assertEqual((j4.events[0]["speckit"]["task"], self.rows(uid)[1]["meta"]["speckit"]["result"]), ("2", None))
        stop_last()                                                                # الاستئناف: الرد نفسه يُكمَل بالسياق نفسه
        self.chat.continue_turn(uid, {})
        j5 = self.e.tc.wait_job(self.chat, uid)
        self.assertIsNone(j5.error)
        self.assertEqual((j5.events[0]["mode"], j5.events[0]["speckit"]["task"], j5.turn_context["checkpoint"]), ("continue", "2", True))
        self.assertIn("# سياق مهمة Spec-Kit", self.sent("cli", uid, None)[1])
        self.assertEqual((len(self.rows(uid)), self.rows(uid)[1]["meta"]["speckit"]["task"]), (2, "2"))
        # دور عادي بعده في المحادثة نفسها: بلا سياق المهمة وبلا وسم
        s3, ref3 = self.account("openai", [fp.oa_text("رد عادي")])
        j3 = self.send(uid, account=ref3, model="m-a")
        self.assertNotIn("speckit", j3.events[0])
        self.assertNotIn("# سياق مهمة Spec-Kit", self.sent("openai", uid, s3)[1])
        self.assertNotIn("speckit", self.rows(uid)[3]["meta"])
        self.assertNotIn("turn_context", self.rows(uid)[2]["meta"])

    def test_turn_context_is_internal_only(self):
        """T050 — ليس حقلاً في جسم HTTP: قيمة يرسلها العميل تُهمَل، ومسار المحادثة لا يمرّرها."""
        s, ref = self.account("openai", [self.e.fp.oa_text("تم")])
        uid = self.conv()
        evil = {"text": "حقن من العميل", "checkpoint": True, "protect": [], "speckit": {"task": "x"}}
        j = self.send(uid, account=ref, model="m-a", permission="read", turn_context=evil)
        self.assertEqual((j.turn_context, "speckit" in j.events[0]), (None, False))
        self.assertNotIn("حقن من العميل", json.dumps(s.posts()[0]["body"], ensure_ascii=False))
        self.assertNotIn("turn_context", self.rows(uid)[0]["meta"])
        src = Path(HUB, "chat_module.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("turn_context=turn_context"), 0)
        self.assertRegex(src, r"chat\.start_turn, uid, [a-z_]+\)")                   # المسار العام: جسم الطلب وحده

    def test_run_validation(self):
        """T052 / T056 — الفحوص قبل أي دور، ولا محادثة فارغة تبقى بعد فشل."""
        s, ref = self.account("openai", [self.e.fp.oa_text(self.REPLY)])
        ok = {"account": ref, "model": "m-a"}

        def convs():
            with self.arc.db() as con:
                return con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        n = convs()
        for body, status, word in ((self.body(permission="read", **ok), 400, "ask أو auto"), (self.body(permission="off", **ok), 400, "ask أو auto"),
                                   (self.body(task="1", **ok), 409, "منجزة"), (self.body(task="4", **ok), 404, "لا مهمة"), (self.body(items=["T001"], **ok), 400, "ليست في المهمة"),
                                   (self.body(root=str(self.dir), **ok), 404, "ليس مشروعاً"), (self.body(spec="999-none", **ok), 404, "غير موجودة"),
                                   (self.body(account="openai:none", model="m-a"), 404, ""), (self.body(account=ref, model="m-a", effort="خارق"), 400, "جهد"),
                                   (self.body(conversation="00000000-0000-4000-8000-000000000000", **ok), 404, ""), (self.body(project="none", **ok), 404, "")):
            st, d = self.post("/api/speckit/run", **body)
            self.assertEqual(st, status, (body, d))
            self.assertIn(word, d["detail"])
        self.assertEqual((convs(), self.chat.jobs, s.posts()), (n, {}, []))
        self.running.add(os.path.realpath(self.root))                              # حلقة handoff «جارية» وهمية
        st, d = self.post("/api/speckit/run", **self.body(**ok))
        self.assertEqual((st, "handoff" in d["detail"], convs(), self.chat.jobs), (409, True, n, {}))
        self.running.clear()
        # مشروع مسجل ليس في المجلدات المحفوظة: الوكيل لا يعمل خارجها
        self.chat.save_settings({"api_tools_root": str(self.proj), "api_folders": []})
        st, d = self.post("/api/speckit/run", **self.body(**ok))
        self.assertEqual((st, "المجلدات المحفوظة" in d["detail"], convs()), (409, True, n))
        self.assertEqual(self.post("/api/speckit/context", **self.body())[0], 200)                # القراءة تبقى: مشروع مسجل
        self.chat.save_settings({"api_folders": [str(self.root) + "/"]})           # محفوظ بصيغة أخرى للمسار نفسه
        st, d = self.post("/api/speckit/run", **self.body(task="1", items=["T001"], **ok))                       # بنود منجزة تُطلب صراحةً
        self.assertEqual(st, 200, d)
        j = self.e.tc.wait_job(self.chat, d["conversation_uuid"])
        self.assertEqual((j.events[0]["root"], j.events[0]["speckit"]["items"], convs()), (str(self.root) + "/", ["T001"], n + 1))
        uid = d["conversation_uuid"]                                               # محادثة قائمة تُستعمل كما هي
        st, d = self.post("/api/speckit/run", **self.body(conversation=uid, **ok))
        self.assertEqual((st, d["conversation_uuid"]), (200, uid))
        self.e.tc.wait_job(self.chat, uid)
        self.assertEqual((convs(), len(self.rows(uid))), (n + 1, 4))
        self.chat.jobs[uid].done = False                                           # توليد جارٍ في المحادثة ⇒ 409 من المحرك كما هو
        st, d = self.post("/api/speckit/run", **self.body(conversation=uid, **ok))
        self.assertEqual((st, len(self.rows(uid))), (409, 4))
        self.chat.jobs[uid].done = True

    # ── تعليم البنود ────────────────────────────────────────────────────────────────────────────────
    def sha(self):
        return hashlib.sha256(self.tasks.read_bytes()).hexdigest()

    def test_mark_changes_exactly_one_line(self):
        """AC-5.5 / FR-517 — بايت واحد في سطر واحد، CRLF محفوظ، ‎expect_sha‎، ونقطة يدوية قبله."""
        old = self.tasks0
        st, d = self.post("/api/speckit/mark", **self.body(items=[{"id": "T005", "done": True}], expect_sha=self.sha()))
        self.assertEqual(st, 200, d)
        new = self.tasks.read_bytes()
        a, b = old.split(b"\n"), new.split(b"\n")
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        self.assertEqual((len(a), len(new), len(diff)), (len(b), len(old), 1))
        self.assertEqual((a[diff[0]][:11], b[diff[0]][:11], sum(x != y for x, y in zip(old, new))), (b"- [ ] T005 ", b"- [x] T005 ", 1))
        self.assertEqual((new.count(b"\r\n"), new.replace(b"\r\n", b"").count(b"\n")), (old.count(b"\r\n"), 0))
        self.assertEqual((d["sha"], d["progress"], d["next"]["key"], d["changed"]),
                         (hashlib.sha256(new).hexdigest(), {"done": 8, "total": 14, "tasks_done": 1, "tasks_total": 5}, "2", [{"ref": "T005", "line": diff[0] + 1, "done": True}]))
        cp = self.chat.checkpoints.status(d["checkpoint_id"])                      # نقطة يدوية: استرجاعها يعيد الملف بايتاً ببايت
        self.assertEqual((cp["kind"], [(f["path"], f["status"]) for f in cp["files"]]), ("manual", [(AR_SPEC + "/tasks.md", "modified")]))
        self.assertIn("تعليم 1 بند", cp["label"])
        # بصمة قديمة ⇒ 409 بلا كتابة
        st, e = self.post("/api/speckit/mark", **self.body(items=[{"id": "T006", "done": True}], expect_sha=hashlib.sha256(old).hexdigest()))
        self.assertEqual((st, "تغيّر" in e["detail"], self.tasks.read_bytes()), (409, True, new))
        # عدة بنود في طلب واحد: بالمعرّف، وبالسطر (بند بلا معرّف)، وإلغاء تعليم
        parsed = speckit.parse_tasks(new.decode())
        no_id = [i for t in parsed["tasks"] for i in t["items"] if not i["id"]][0]
        st, d2 = self.post("/api/speckit/mark", **self.body(items=[{"id": "T006", "done": True}, {"line": no_id["line"], "done": True}, {"id": "T007", "done": False},
                                                                  {"id": "T004", "done": True}], expect_sha=d["sha"]))
        self.assertEqual((st, [(c["ref"], c["done"]) for c in d2["changed"]]), (200, [("T006", True), ("T007", False), (no_id["ref"], True)]))      # T004 منجز أصلاً
        self.assertEqual(sum(x != y for x, y in zip(new, self.tasks.read_bytes())), 3)
        self.assertIn(b"- [ ] T007 ", self.tasks.read_bytes())
        # لا تغيير ⇒ لا كتابة ولا نقطة
        before, count = os.stat(self.tasks).st_mtime_ns, len(self.chat.checkpoints.list())
        st, d3 = self.post("/api/speckit/mark", **self.body(items=[{"id": "T006", "done": True}], expect_sha=d2["sha"]))
        self.assertEqual((st, d3["changed"], d3["checkpoint_id"], d3["sha"], os.stat(self.tasks).st_mtime_ns, len(self.chat.checkpoints.list())),
                         (200, [], None, d2["sha"], before, count))
        self.assertEqual(self.chat.checkpoints.restore(d["checkpoint_id"])["restored"], [AR_SPEC + "/tasks.md"])
        self.assertEqual(self.tasks.read_bytes(), old)
        self.assertEqual(os.stat(self.tasks).st_mode & 0o777, os.stat(AR / AR_SPEC / "tasks.md").st_mode & 0o777)

    def test_mark_rejections_write_nothing(self):
        sha = self.sha()
        for body, status in ((self.body(items=[{"id": "T999", "done": True}], expect_sha=sha), 404), (self.body(items=[{"line": 1, "done": True}], expect_sha=sha), 404),
                             (self.body(items=[{"id": "T005", "line": 3, "done": True}], expect_sha=sha), 404), (self.body(items=[], expect_sha=sha), 400),
                             (self.body(items=[{"id": "T005"}], expect_sha=sha), 400), (self.body(items=[{"id": "T005", "done": "yes"}], expect_sha=sha), 400),
                             (self.body(items=[{"done": True}], expect_sha=sha), 400), (self.body(items=[{"id": "T005", "done": True}]), 400),
                             (self.body(items=[{"id": "T005", "done": True}], expect_sha="abc"), 400), (self.body(items="T005", expect_sha=sha), 400),
                             (self.body(items=[{"id": "T005", "line": "x", "done": True}], expect_sha=sha), 400),
                             (self.body(root=str(self.dir), items=[{"id": "T005", "done": True}], expect_sha=sha), 404),
                             (self.body(spec="../../HANDOFF", items=[{"id": "T005", "done": True}], expect_sha=sha), 400)):
            st, d = self.post("/api/speckit/mark", **body)
            self.assertEqual(st, status, (body, d))
        self.running.add(os.path.realpath(self.root))                              # T056: أثناء حلقة handoff ⇒ 409
        self.assertEqual(self.post("/api/speckit/mark", **self.body(items=[{"id": "T005", "done": True}], expect_sha=sha))[0], 409)
        self.running.clear()
        from agent import checkpoints
        with mock.patch.object(checkpoints.Store, "manual", side_effect=checkpoints.CheckpointError("قرص ممتلئ")):       # لا نقطة ⇒ لا كتابة
            st, d = self.post("/api/speckit/mark", **self.body(items=[{"id": "T005", "done": True}], expect_sha=sha))
            self.assertEqual((st, "لم يُكتب شيء" in d["detail"]), (409, True))
        self.assertEqual((self.tasks.read_bytes(), self.chat.checkpoints.list()), (self.tasks0, []))

    def test_mark_duplicates_bom_and_odd_bytes(self):
        """رأس ومعرّف مكرران ⇒ بالسطر؛ BOM وبايت غير UTF-8 يبقيان كما هما (لا إعادة ترميز)."""
        d3 = self.root / "apps" / "sharwa-front" / "specs" / "003-duplicates"
        shutil.copytree(EDGE / "specs" / "003-duplicates", d3)
        f = d3 / "tasks.md"
        old = f.read_bytes()
        body = {"root": str(self.root), "spec": "003-duplicates", "expect_sha": hashlib.sha256(old).hexdigest()}
        st, d = self.post("/api/speckit/mark", items=[{"id": "T041", "done": True}], **body)
        self.assertEqual((st, "مكرر" in d["detail"], f.read_bytes()), (409, True, old))
        items = [i for t in speckit.parse_tasks(speckit.decode(old))["tasks"] for i in t["items"]]
        second = [i for i in items if i["id"] == "T041"][1]
        odd = [i for i in items if i["id"] == "T051"][0]
        st, d = self.post("/api/speckit/mark", items=[{"id": "T041", "line": second["line"], "done": True}, {"id": "T051", "done": True}, {"id": "T040", "done": False}], **body)
        self.assertEqual(st, 200, d)
        new = f.read_bytes()
        self.assertEqual((len(new), sum(x != y for x, y in zip(old, new)), new[:3], b"\xff\xfe" in new), (len(old), 3, b"\xef\xbb\xbf", True))
        got = [i for t in speckit.parse_tasks(speckit.decode(new))["tasks"] for i in t["items"]]
        self.assertEqual([(i["id"], i["done"]) for i in got], [("T040", False), ("T041", False), ("T041", True), (None, False), ("T050", False), ("T051", True)])
        # tasks.md رابط رمزي ⇒ لا يُقرأ ولا يُكتب عبره
        target = self.dir / "elsewhere.md"
        target.write_bytes(self.tasks0)
        self.tasks.unlink()
        os.symlink(target, self.tasks)
        st, d = self.post("/api/speckit/mark", **self.body(items=[{"id": "T005", "done": True}], expect_sha=hashlib.sha256(self.tasks0).hexdigest()))
        self.assertEqual((st, target.read_bytes()), (404, self.tasks0))
        self.tasks.unlink()
        self.tasks.write_bytes(self.tasks0)

    # ── التحقق ──────────────────────────────────────────────────────────────────────────────────────
    def test_verify_runs_only_the_command_from_the_file(self):
        """AC-5.6 / FR-518 — مرفوض ⇒ لا يصل للمنفّذ؛ مصعَّد بلا تأكيد ⇒ لا يُنفَّذ؛ ونص العميل لا يُنفَّذ أبداً."""
        d = self.root / "apps" / "sharwa-front" / "specs" / "050-verify"
        d.mkdir()
        (d / "tasks.md").write_text(VERIFY_TASKS, encoding="utf-8")
        calls = []

        def fake(tools, command, timeout):
            calls.append((tools.root, tools.env, command, timeout))
            fail = "unit" not in command
            return f"$ {command}\nمخرجات\n[رمز الخروج {int(fail)} · 0.2ث]", fail, f"خروج {int(fail)} · 0.2ث"
        body = {"root": str(self.root), "spec": "050-verify", "task": "1"}
        with mock.patch.object(ptools.ProjectTools, "run_command", fake):
            st, r = self.post("/api/speckit/verify", index=0, **body)
            self.assertEqual((st, r["command"], r["ok"], r["exit_code"], r["clipped"], r["task"], r["index"]), (200, "python -m pytest -q tests/unit", True, 0, False, "1", 0))
            self.assertIn("مخرجات", r["output"])
            self.assertGreaterEqual(r["duration_ms"], 0)
            self.assertEqual(calls, [(os.path.realpath(self.root), "wsl", "python -m pytest -q tests/unit", 1800)])
            self.assertEqual(self.post("/api/speckit/verify", **body)[1]["index"], 0)                      # الافتراضي: أول أمر
            del calls[:]
            st, r = self.post("/api/speckit/verify", index=1, **body)                                      # مصعَّد بلا تأكيد
            self.assertEqual((st, r["detail"], calls), (409, {"needs_confirm": True, "reason": "git push", "command": "git push origin main"}, []))
            for confirm in ("yes", 1, False, None):
                self.assertEqual(self.post("/api/speckit/verify", index=1, confirm=confirm, **body)[0], 409)
            self.assertEqual(calls, [])
            st, r = self.post("/api/speckit/verify", index=1, confirm=True, **body)
            self.assertEqual((st, r["ok"], r["exit_code"], [c[2] for c in calls]), (200, False, 1, ["git push origin main"]))
            del calls[:]
            st, r = self.post("/api/speckit/verify", index=2, **body)                                      # مرفوض في كل المستويات
            self.assertEqual((st, "محظور" in r["detail"]), (403, True))
            self.assertEqual(self.post("/api/speckit/verify", index=2, confirm=True, **body)[0], 403)
            for extra, status in (({"index": 3}, 404), ({"index": -1}, 404), ({"index": "x"}, 400), ({"index": 0, "command": "echo من العميل"}, 409),
                                  ({"index": 0, "task": "2"}, 404), ({"index": 0, "task": "9"}, 404), ({"index": 0, "spec": "999-none"}, 404),
                                  ({"index": 0, "root": str(self.dir)}, 404), ({"index": 0, "env": "windows"}, 409)):
                st, r = self.post("/api/speckit/verify", **{**body, **extra})
                self.assertEqual(st, status, (extra, r))
            self.assertEqual(self.post("/api/speckit/verify", index=0, command="python -m pytest -q tests/unit", **body)[0], 200)      # النص المطابق للملف يمر
            self.assertEqual([c[2] for c in calls], ["python -m pytest -q tests/unit"])
            del calls[:]
            self.router.speckit_runner.verifying.add(os.path.realpath(self.root))                           # تحقق آخر يعمل على المشروع
            self.assertEqual(self.post("/api/speckit/verify", index=0, **body)[0], 409)
            self.router.speckit_runner.verifying.clear()
            self.running.add(os.path.realpath(self.root))                                                   # T056: حلقة handoff
            st, r = self.post("/api/speckit/verify", index=0, **body)
            self.assertEqual((st, "handoff" in r["detail"]), (409, True))
            self.running.clear()
            with mock.patch.object(ptools.ProjectTools, "run_command", side_effect=ptools.ToolError("تعذّر الإقلاع")):
                self.assertEqual(self.post("/api/speckit/verify", index=0, **body)[0], 409)
            self.assertEqual((calls, self.router.speckit_runner.verifying), ([], set()))
        self.assertEqual(self.ran, [])

    def test_handoff_loop_makes_the_panel_read_only(self):
        """T056 / AC-5.7 — حلقة «جارية» وهمية: القراءة تعمل، والتشغيل والتعليم والتحقق ⇒ 409."""
        self.running.add(os.path.realpath(self.root))
        get = lambda path, **q: self.e.tc.call(self.app, "GET", path, query=urllib.parse.urlencode(q))[0]      # noqa: E731
        self.assertEqual([get("/api/speckit/roots"), get("/api/speckit/specs", root=str(self.root)), get("/api/speckit/spec", root=str(self.root), spec=self.SPEC),
                          get("/api/speckit/doc", root=str(self.root), spec=self.SPEC, name="tasks"), self.post("/api/speckit/context", **self.body())[0]], [200] * 5)
        s, ref = self.account("openai", [self.e.fp.oa_text(self.REPLY)])
        for path, extra in (("/api/speckit/run", {"account": ref, "model": "m-a"}), ("/api/speckit/mark", {"items": [{"id": "T005", "done": True}], "expect_sha": self.sha()}),
                            ("/api/speckit/verify", {"index": 0})):
            st, d = self.post(path, **self.body(**extra))
            self.assertEqual((st, d["detail"]), (409, "حلقة handoff تعمل على هذا المشروع الآن؛ لوحة Spec-Kit للقراءة فقط حتى تنتهي"), path)
        self.assertEqual((self.tasks.read_bytes(), self.chat.jobs, s.posts(), self.ran, self.chat.checkpoints.base.exists()), (self.tasks0, {}, [], [], False))

    def test_write_endpoints_on_the_server_app_need_the_panel_header(self):
        import server
        self.assertNotEqual(os.path.realpath(server.DATA_DIR), os.path.realpath(os.path.join(HUB, "data")))
        for path in ("/api/speckit/context", "/api/speckit/run", "/api/speckit/mark", "/api/speckit/verify"):
            self.assertEqual(self.post(path, app=server.app, **self.body())[0], 403, path)                 # بلا ‎X-Claude-Hub‎
            st, d = self.post(path, app=server.app, headers=self.e.tc.HUBH, **self.body(root=str(self.dir), items=[{"id": "T005", "done": True}], expect_sha="0" * 64))
            self.assertEqual(st, 404, (path, d))                                                           # مركَّب، والجذر غير المسجل مرفوض
        st, raw = self.e.tc.call(server.app, "POST", "/api/speckit/context", "[1]", headers=self.e.tc.HUBH)
        self.assertEqual(st, 400)

    def test_agent_package_boundaries(self):
        """G-02 / G-03 — الحزمة لا تستورد chat_module ولا server، و chat_module ضمن حده."""
        for f in sorted(Path(HUB, "agent").glob("*.py")):
            self.assertEqual(ta.imported_names(f, "chat_module") | ta.imported_names(f, "server") | ta.imported_names(f, "archive_module"), set(), f.name)
        self.assertLessEqual(len(Path(HUB, "chat_module.py").read_text(encoding="utf-8").splitlines()), 2650)
        self.assertLessEqual(len(Path(HUB, "server.py").read_text(encoding="utf-8").splitlines()), 1962 + 30)      # السقف نفسه في test_e2e (004: تركيب workspace/)
        run = Path(HUB, "agent", "speckit_run.py").read_text(encoding="utf-8")
        self.assertNotIn("subprocess", run)                                        # التنفيذ عبر ProjectTools.run_command وحده


if __name__ == "__main__":
    unittest.main()
