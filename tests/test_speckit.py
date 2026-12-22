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
from agent import speckit  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
