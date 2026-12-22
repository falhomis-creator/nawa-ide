#!/usr/bin/env python3
"""v4 tests for bin/handoff_tool.py — run with:  python3 -m unittest -v tests.test_tool_v4  (from ~/claude-hub)

sensitivity · gate-check · pins-check · the migration pre-check and approvals · the autonomous verdicts · auto-rule ·
markers (decision_complete, deferred_owner) · decisions-digest · memory-check --max-added · rehearsal-register ·
handoff-diff. Temporary folders and Linux git only; fixtures/v4 holds the planner's control files. Nothing inside
/mnt/c/sharwa-platform is touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("HANDOFF_TOOL", os.path.join(os.path.dirname(HERE), "bin", "handoff_tool.py"))
FX = os.path.join(HERE, "fixtures", "v4")
RL_FALSE = {k: False for k in ("push_force_history", "sharwa_db", "regression_bypass", "test_removed_or_skipped",
                               "baseline_lowered", "live_calls", "protected_paths")}
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

TASKS = """# tasks
## المهمة 7 — سابقة
- [x] T050 عمل
## المهمة 8 — مهمة عادية
- [ ] T060 عمل
## المهمة 9 — كشف الحساب ⚠️ مصادقة
- [ ] T068 عمل
"""
HANDOFF = """# HANDOFF — 027-x · المهمة {task}: مهمة

STATUS: READY_FOR_REVIEW
MIGRATION: none
الجولة: 1 · الفرع: `027-x` · القاعدة: `{base}`
الوسمان: `rp/027-{tt}-t-before` / `rp/027-{tt}-t-after`
آخر تحديث: 2026-11-29 بواسطة Desktop

## 1. المهمة (المخطط)

نص.
{scope}
## 2. معيار القبول والبوابات (المخطط)

| # | الأمر |
|---|---|

## 3. تقرير المنفّذ (Claude Code)

{s3}

## 4. المراجعة (المراجع)

{s4}

## 5. السجل

| الوقت | من | الانتقال | ملاحظة |
|---|---|---|---|
| 2026-11-29 | Desktop | تجهيز | — |
"""
SCOPE = """
### النطاق والملفات المتوقعة

```
src/{a,b}.py                                  (العمل)
apps/sharwa-saas/documents/tests/*.py         (الاختبارات)
apps/sharwa-saas/tenants/tests/*.py           (اختبارات)
apps/sharwa-saas/tenants/models.py            (حساس)
```
"""
FULL = ("OWNER-DECISION: X-8.1 — هل نعدّل السطر؟\r\n- ما وجدته: `src/a.py:1` (git grep).\r\n- الخيارات: (أ) نعم. (ب) لا.\r\n"
        "- الموصى به: (أ) — سطر واحد.\r\n- الأثر إن اختير غيره: إعادة تخطيط.\r\n- الملفات المعنية: `src/a.py:1`.\r\n- حساس: لا")


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v4-tool-")
        self.r = os.path.join(self.tmp, "repo")
        os.makedirs(self.r)
        self.log = os.path.join(self.tmp, "decisions.jsonl")
        for d in ("src", ".claude/logs", "apps/sharwa-front/specs/027-x/baseline", "apps/sharwa-saas/ai_actions/core",
                  "apps/sharwa-saas/ai_actions/tests", "apps/sharwa-saas/documents/tests", "apps/sharwa-saas/tenants/tests",
                  "apps/sharwa-saas/venv/Scripts", "apps/sharwa-saas/documents/migrations"):
            os.makedirs(os.path.join(self.r, d), exist_ok=True)
        for name in ("IMPLEMENTER_PLAYBOOK.md", "SENSITIVE_PATHS", "RED_LINE_PINS", "LESSONS_PROPOSED.md"):
            shutil.copy(os.path.join(FX, name), os.path.join(self.r, ".claude", name))
        self.w(".claude/SENSITIVE_TASKS", "027-x: 5\n")
        self.w(".claude/KNOWN_FLAKY", "# fake (v4-fix4)\n")
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS)
        self.w("apps/sharwa-front/specs/027-x/baseline/README.md", "| الاختبارات | **10** |\n")
        self.w("src/a.py", "x = 1\n")
        self.w("apps/sharwa-saas/documents/tests/test_base.py", "def test_a():\n    assert 1\n\n\ndef test_b():\n    assert 2\n")
        self.w("apps/sharwa-saas/tenants/models.py", "x = 1\n")
        self.w("apps/sharwa-saas/ai_actions/__init__.py", "")
        self.w("apps/sharwa-saas/ai_actions/core/__init__.py", "")
        self.w("apps/sharwa-saas/ai_actions/core/policy.py",
               "NEVER = frozenset({'delete', 'refund', 'mark_paid', 'credentials_write', 'owner_permissions_write', 'raw_sql'})\n"
               "FORBIDDEN_DOMAINS = frozenset({'platform'})\n")
        for f, fn in (("test_layout", "test_confirm_is_called_by_its_channel_only"),
                      ("test_policy_v2", "test_sc001_never_actions_are_denied_for_every_resource_and_registration"),
                      ("test_executor_writes", "test_run_never_calls_a_confirm_tool"), ("test_mcp_channel", "test_the_channel_itself_never_confirms")):
            self.w(f"apps/sharwa-saas/ai_actions/tests/{f}.py", f"class T:\n    def {fn}(self):\n        pass\n")
        shutil.copy(os.path.join(HERE, "fake_python.sh"), os.path.join(self.r, "apps/sharwa-saas/venv/Scripts/python.exe"))
        os.chmod(os.path.join(self.r, "apps/sharwa-saas/venv/Scripts/python.exe"), 0o755)
        self.g("init", "-q", "-b", "027-x")
        self.w(".git/info/exclude", "/HANDOFF.md\n/.claude/\n/apps/sharwa-saas/venv/\n")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "base")
        self.base = self.g("rev-parse", "--short=8", "HEAD")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def w(self, rel, text):
        p = os.path.join(self.r, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8").write(text)

    def g(self, *args):
        return subprocess.run(["git", *args], cwd=self.r, capture_output=True, text=True, env=ENV, check=True).stdout.strip()

    def handoff(self, task=8, s3="(فارغ)", s4="", scope=True):
        t = HANDOFF.format(task=task, tt=f"{task:02d}", base=self.base, scope=SCOPE if scope else "", s3=s3, s4=s4)
        open(os.path.join(self.r, "HANDOFF.md"), "wb").write(t.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))

    def tool(self, *args):
        p = subprocess.run([sys.executable, "-I", TOOL, "--repo", self.r, "--git", "git", *args], capture_output=True, text=True)
        try:
            return p.returncode, json.loads(p.stdout)
        except ValueError:
            return p.returncode, {"raw": p.stdout, "err": p.stderr}

    def start(self, task=8):
        self.g("tag", "-a", f"rp/027-{task:02d}-t-before", "-m", "before")

    def commit(self, msg="work"):
        self.g("add", "-A")
        self.g("commit", "-q", "-m", msg)

    def register(self, labels, ran=5, task=8, role="exec"):
        out = os.path.join(self.tmp, f"r027t{task}-{role}")
        os.makedirs(out, exist_ok=True)
        rows = "".join(f"{lb}\texit=0\t2\tRan {ran} tests in 0.1s\tOK\r\n" for lb in labels)
        open(os.path.join(out, "summary.tsv"), "w", encoding="utf-8").write("label\tstatus\tseconds\tran\tresult\r\n" + rows + "DONE\r\n")
        env = dict(ENV, HANDOFF_REGRESSION_BASE=self.tmp)
        subprocess.run([sys.executable, "-I", TOOL, "--repo", self.r, "--git", "git", "regression-register", "--role", role, "--outdir", out,
                        "--pid", "1", "--flags", f"-ToolsOff -OutDir {out}"], env=env, check=True, capture_output=True)

    PINS = ["ai_actions.tests.test_layout", "ai_actions.tests.test_policy_v2", "ai_actions.tests.test_executor_writes",
            "ai_actions.tests.test_mcp_channel", "documents.tests.test_base"]


class Sensitivity(Repo):
    def sens(self, *extra):
        rc, d = self.tool("sensitivity", "--decisions-log", self.log, *extra)
        self.assertEqual(rc, 0, d)
        return d

    def test_plain_task_is_not_sensitive(self):
        self.handoff()
        self.start()
        self.w("src/b.py", "y = 2\n")
        self.commit()
        d = self.sens()
        self.assertFalse(d["sensitive"], d)

    def test_warning_sign_in_the_heading(self):
        self.handoff(task=9)
        d = self.sens()
        self.assertTrue(d["sensitive"])
        self.assertIn("⚠️", " ".join(d["reasons"]))

    def test_planner_line_yes(self):
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS.replace("## المهمة 8 — مهمة عادية\n", "## المهمة 8 — مهمة عادية\nحساس: نعم — مصادقة\n"))
        self.handoff()
        d = self.sens()
        self.assertTrue(d["sensitive"])
        self.assertIn("حساس: نعم", " ".join(d["reasons"]))

    def test_sensitive_tasks_file(self):
        self.w(".claude/SENSITIVE_TASKS", "027-x: 8, 12\n")
        self.handoff()
        self.assertIn("SENSITIVE_TASKS", " ".join(self.sens()["reasons"]))

    def test_029_fallback_task_without_line(self):
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS.replace("## المهمة 7 — سابقة\n", "## المهمة 7 — سابقة\nحساس: لا — واجهة\n"))
        self.handoff()
        d = self.sens()
        self.assertTrue(d["sensitive"])
        self.assertIn("قاعدة الاحتياط", " ".join(d["reasons"]))

    def test_sensitive_path_overrides_planner_no(self):
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS.replace("## المهمة 8 — مهمة عادية\n", "## المهمة 8 — مهمة عادية\nحساس: لا — بسيطة\n"))
        self.handoff()
        self.start()
        self.w("apps/sharwa-saas/tenants/models.py", "x = 2\n")
        self.commit()
        d = self.sens()
        self.assertTrue(d["sensitive"])
        self.assertIn("apps/sharwa-saas/tenants/models.py", " ".join(d["reasons"]))

    def test_test_file_inside_a_sensitive_path_alone_is_not(self):
        self.handoff()
        self.start()
        self.w("apps/sharwa-saas/tenants/tests/test_new.py", "def test_x():\n    pass\n")
        self.commit()
        d = self.sens()
        self.assertFalse(d["sensitive"], d)

    def test_deleted_line_of_an_existing_test(self):
        self.handoff()
        self.start()
        self.w("apps/sharwa-saas/documents/tests/test_base.py", "def test_a():\n    assert 1\n")
        self.commit()
        d = self.sens()
        self.assertTrue(d["sensitive"])
        self.assertIn("ملف اختبار قائم", " ".join(d["reasons"]))

    def test_missing_scope_block(self):
        self.handoff(scope=False)
        d = self.sens()
        self.assertTrue(d["sensitive"])
        self.assertIn("النطاق والملفات المتوقعة", " ".join(d["reasons"]))

    def test_write_puts_the_reason_in_section_4(self):
        self.handoff(task=9)
        self.sens("--write", "1")
        self.assertIn("الحساسية (الحلقة", open(os.path.join(self.r, "HANDOFF.md"), encoding="utf-8").read())


class Gate(Repo):
    def ready(self, labels=None, files=("src/b.py",), ran=5):
        self.handoff()
        self.start()
        for f in files:
            self.w(f, "def test_n():\n    pass\n" if "test_" in f else "y = 2\n")
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS.replace("- [ ] T060", "- [x] T060"))
        self.commit()
        self.register(labels if labels is not None else self.PINS, ran=ran)
        rc, _ = self.tool("gate-register", "--kind", "build", "--rc", "0")
        self.assertEqual(rc, 0)

    def gate(self):
        rc, d = self.tool("gate-check")
        self.assertEqual(rc, 0, d)
        return d

    def test_passes(self):
        self.ready()
        d = self.gate()
        self.assertTrue(d["ok"], d["failed"])

    def test_outside_scope_then_added(self):
        self.ready(files=("src/b.py", "apps/sharwa-saas/other.py"))
        d = self.gate()
        self.assertFalse(d["ok"])
        self.assertIn("خارج النطاق: apps/sharwa-saas/other.py", " ".join(d["failed"]))
        self.handoff(s4="> **النطاق المضاف:** `apps/sharwa-saas/other.py`")
        self.assertTrue(self.gate()["ok"])

    def test_new_test_not_run(self):
        self.ready(files=("src/b.py", "apps/sharwa-saas/documents/tests/test_new.py"))
        d = self.gate()
        self.assertIn("documents.tests.test_new", " ".join(d["failed"]))
        self.register(self.PINS + ["documents.tests.test_new.NewTests"])
        self.assertTrue(self.gate()["ok"])

    def test_label_disappeared(self):
        self.ready()
        json.dump({"027-x": {"tests": 10, "labels": self.PINS + ["api.core.tests.test_gone"], "task": 7}},
                  open(os.path.join(self.r, ".claude/logs/accepted-regression.json"), "w"))
        d = self.gate()
        self.assertIn("تسميات اختفت: api.core.tests.test_gone", " ".join(d["failed"]))

    def test_fewer_tests(self):
        self.ready(ran=1)
        d = self.gate()
        self.assertIn("< آخر عدد مقبول 10", " ".join(d["failed"]))

    def test_unticked_item_and_open_marker(self):
        self.ready()
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS)
        self.commit("untick")
        self.handoff(s3="BLOCKED: x")
        d = self.gate()
        self.assertIn("علامات مفتوحة: BLOCKED", " ".join(d["failed"]))


class Pins(Repo):
    def test_ok_removed_added_guard(self):
        self.handoff()
        self.register(self.PINS)
        rc, d = self.tool("pins-check")
        self.assertTrue(d["ok"], d)
        self.w("apps/sharwa-saas/ai_actions/core/policy.py", "NEVER = frozenset({'delete', 'mark_paid', 'credentials_write', 'owner_permissions_write', 'raw_sql'})\nFORBIDDEN_DOMAINS = frozenset({'platform'})\n")
        rc, d = self.tool("pins-check")
        self.assertFalse(d["ok"])
        self.assertIn("refund", " ".join(d["problems"]))
        self.w("apps/sharwa-saas/ai_actions/core/policy.py", "NEVER = frozenset({'delete', 'refund', 'mark_paid', 'credentials_write', 'owner_permissions_write', 'raw_sql', 'new'})\nFORBIDDEN_DOMAINS = frozenset({'platform', 'x'})\n")
        self.assertTrue(self.tool("pins-check")[1]["ok"])
        self.w("apps/sharwa-saas/ai_actions/tests/test_mcp_channel.py", "class T:\n    def test_other(self):\n        pass\n")
        self.commit("drop a guard")
        rc, d = self.tool("pins-check")
        self.assertFalse(d["ok"])
        self.assertIn("test_the_channel_itself_never_confirms", " ".join(d["problems"]))

    def test_guard_label_must_have_passed(self):
        self.handoff()
        self.register(self.PINS[:3])
        rc, d = self.tool("pins-check")
        self.assertFalse(d["ok"])
        self.assertIn("ai_actions.tests.test_mcp_channel", " ".join(d["problems"]))


class Migrations(Repo):
    def mig(self, body):
        self.w("apps/sharwa-saas/documents/migrations/0004_x.py", "from django.db import migrations\n\n\n" + body)

    def check(self):
        sys.path.insert(0, os.path.dirname(TOOL))
        import handoff_tool as t
        return t.migration_free_code_check(os.path.join(self.r, "apps/sharwa-saas/documents/migrations/0004_x.py"))["problems"]

    def test_seed_pattern_passes(self):
        self.mig("def seed(apps, se):\n    F = apps.get_model('documents', 'Feature')\n    F.objects.get_or_create(code='x')\n\n\n"
                 "class Migration(migrations.Migration):\n    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]\n")
        self.assertEqual(self.check(), [])

    def test_delete_on_existing_model(self):
        self.mig("def f(apps, se):\n    P = apps.get_model('documents', 'Printed')\n    P.objects.all().delete()\n\n\ndef b(apps, se):\n    pass\n\n\n"
                 "class Migration(migrations.Migration):\n    operations = [migrations.RunPython(f, b)]\n")
        self.assertTrue(any("printed" in p for p in self.check()))

    def test_delete_on_a_created_model_is_allowed(self):
        self.mig("def f(apps, se):\n    P = apps.get_model('documents', 'Fresh')\n    P.objects.all().delete()\n\n\ndef b(apps, se):\n    pass\n\n\n"
                 "class Migration(migrations.Migration):\n    operations = [migrations.CreateModel(name='Fresh', fields=[]), migrations.RunPython(f, b)]\n")
        self.assertEqual(self.check(), [])

    def test_os_truncate_and_no_reverse(self):
        self.mig("import os\n\n\ndef f(apps, se):\n    os.system('x')\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RunPython(f)]\n")
        probs = " ".join(self.check())
        self.assertIn("os", probs)
        self.assertIn("بلا دالة عكس", probs)
        self.mig("def f(apps, se):\n    pass\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RunSQL('TRUNCATE x', 'select 1')]\n")
        self.assertIn("truncate", " ".join(self.check()))

    def test_noop_reverse_needs_get_or_create(self):
        self.mig("def f(apps, se):\n    pass\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RunPython(f, migrations.RunPython.noop)]\n")
        self.assertIn("noop", " ".join(self.check()))

    def scan(self, mode):
        rc, d = self.tool("migration-scan", "--before-tag", "rp/027-08-t-before", "--mode", mode, "--declared", "documents/0004",
                          "--migration-line", "allowed", "--tasks-md", os.path.join(self.r, "apps/sharwa-front/specs/027-x/tasks.md"),
                          "--task-no", "8", "--run-sqlmigrate", "0")
        self.assertEqual(rc, 0, d)
        return d

    def prepare(self, body):
        self.w("apps/sharwa-front/specs/027-x/tasks.md", TASKS.replace("## المهمة 8 — مهمة عادية", "## المهمة 8 — هجرة `documents/0004`"))
        self.commit("tasks")
        self.base = self.g("rev-parse", "--short=8", "HEAD")
        self.handoff(s3="STOP-POINT: P-5 — قبل migrate_schemas.")
        self.start()
        self.mig(body)
        self.commit("migration")

    def test_scan_auto_classifies_and_owner_approval_binds(self):
        seed = ("def seed(apps, se):\n    F = apps.get_model('documents', 'Feature')\n    F.objects.get_or_create(code='x')\n\n\n"
                "class Migration(migrations.Migration):\n    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]\n")
        self.prepare(seed)
        d = self.scan("auto")
        self.assertTrue(d["needs_arbiter"], d)
        self.assertFalse(d["allowed"])
        self.assertEqual(d["fixed_reasons"], [])
        d = self.scan("spec")
        self.assertFalse(d["allowed"])
        self.assertIn("free code", " ".join(d["reasons"]))
        rc, r = self.tool("p5-approve", "--by", "owner", "--status", "READY_FOR_REVIEW", "--decisions-log", self.log, "--run-id", "hub-x")
        self.assertEqual(rc, 0, r)
        self.assertIn("P5-APPROVED-BY-OWNER: documents/0004@", r["line"])
        text = open(os.path.join(self.r, "HANDOFF.md"), encoding="utf-8").read()
        self.assertNotIn("STOP-POINT: P-5", text)
        self.assertTrue(self.scan("spec")["allowed"])
        self.assertTrue(json.loads(open(self.log, encoding="utf-8").readline())["sensitive"])
        self.mig(seed + "# changed\n")
        self.commit("change")
        d = self.scan("spec")
        self.assertFalse(d["allowed"])
        self.assertIn("approval void", " ".join(d["reasons"]))

    def test_scan_auto_rejects_without_model(self):
        self.prepare("def f(apps, se):\n    P = apps.get_model('documents', 'Printed')\n    P.objects.all().delete()\n\n\ndef b(apps, se):\n    pass\n\n\n"
                     "class Migration(migrations.Migration):\n    operations = [migrations.RunPython(f, b)]\n")
        d = self.scan("auto")
        self.assertTrue(d["rejected"])
        self.assertFalse(d["needs_arbiter"])

    def test_delegate_approval_then_stale(self):
        seed = ("def seed(apps, se):\n    F = apps.get_model('documents', 'Feature')\n    F.objects.get_or_create(code='x')\n\n\n"
                "class Migration(migrations.Migration):\n    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]\n")
        self.prepare(seed)
        vj = os.path.join(self.tmp, "v.json")
        json.dump({"verdict": "APPROVE", "writes": ["documents_feature"], "reverse_scope": "noop", "conditions": []}, open(vj, "w"))
        rc, r = self.tool("p5-approve", "--by", "delegate", "--model", "opus", "--model-tag", "OPUS", "--verdict-json", vj,
                          "--decisions-log", self.log, "--run-id", "R1")
        self.assertEqual(rc, 0, r)
        d = self.scan("auto")
        self.assertTrue(d["allowed"], d)
        self.mig(seed + "# x\n")
        self.commit("x")
        d = self.scan("auto")
        self.assertEqual(d["stale_delegate"], ["documents/0004"])
        self.assertTrue(d["needs_arbiter"])

    def test_migration_verdict_check(self):
        vf = os.path.join(self.tmp, "mv.txt")
        open(vf, "w").write(json.dumps({"verdict": "APPROVE", "writes": ["t"], "reverse_scope": "x", "evidence": [{"file": "src/a.py"}], "conditions": []}))
        self.assertTrue(self.tool("migration-verdict-check", "--verdict", vf)[1]["approve"])
        open(vf, "w").write(json.dumps({"verdict": "ESCALATE_TO_OWNER", "writes": [], "reverse_scope": "x", "evidence": [{"file": "src/a.py"}]}))
        self.assertEqual(self.tool("migration-verdict-check", "--verdict", vf)[1]["verdict"], "INVALID")


class Verdicts(Repo):
    def verdict(self, **kw):
        d = {"id": "X-8.1", "level": 1, "class": "non-critical", "verdict": "APPROVE", "decision_ar": "قرار", "rationale_ar": "مبرر",
             "evidence": [{"file": "src/a.py", "loc": "1"}], "constraints": ["قيد"], "set_base": None, "sensitive": False,
             "red_lines": dict(RL_FALSE)}
        d.update(kw)
        p = os.path.join(self.tmp, "v.txt")
        open(p, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False))
        return p

    def vc(self, path, level="1"):
        return self.tool("verdict-check", "--verdict", path, "--id", "X-8.1", "--delegate", "--autonomous", "--level", level)[1]

    def test_only_the_three_verdicts(self):
        for v, ok in (("APPROVE", True), ("DIRECT", True), ("DENY", True), ("ESCALATE_TO_OWNER", False), ("REJECT", False)):
            d = self.vc(self.verdict(verdict=v, **({"red_lines": None, "constraints": []} if v == "DENY" else {})), level="2")
            self.assertEqual(d["approve"], ok, (v, d["problems"]))
        self.assertEqual(self.vc(self.verdict(verdict="ESCALATE"), level="1")["verdict"], "ESCALATE")
        self.assertFalse(self.vc(self.verdict(verdict="ESCALATE"), level="2")["ok"])
        self.assertFalse(self.vc(self.verdict(verdict="DIRECT", red_lines=dict(RL_FALSE, sharwa_db=True)), level="2")["approve"])

    def apply(self, v, s3):
        self.handoff(s3=s3)
        vj = os.path.join(self.tmp, "vj.json")
        json.dump(json.loads(open(v, encoding="utf-8").read()), open(vj, "w", encoding="utf-8"), ensure_ascii=False)
        return self.tool("apply-decision", "--autonomous", "--id", "X-8.1", "--section", "3", "--by", "AUTO-OPUS", "--level", "2",
                         "--model-tag", "OPUS", "--model-name", "opus", "--verdict-json", vj, "--decisions-log", self.log, "--run-id", "R")

    def test_apply_deny_and_direct_with_scope(self):
        rc, d = self.apply(self.verdict(verdict="DENY", red_lines=None, constraints=[]), "BLOCKED: x\r\n\r\n" + FULL)
        self.assertEqual(rc, 0, d)
        text = open(os.path.join(self.r, "HANDOFF.md"), encoding="utf-8").read()
        self.assertIn("**الحكم:** DENY", text)
        self.assertIn("STATUS: READY_FOR_CODE", text)
        os.unlink(self.log)
        rc, d = self.apply(self.verdict(verdict="DIRECT", scope_added=["src/c.py"]), "BLOCKED: x\r\n\r\n" + FULL)
        self.assertEqual(rc, 0, d)
        text = open(os.path.join(self.r, "HANDOFF.md"), encoding="utf-8").read()
        self.assertIn("**النطاق المضاف:** `src/c.py`", text)
        self.assertEqual(json.loads(open(self.log, encoding="utf-8").readline())["verdict"], "DIRECT")


class Rules(Repo):
    def test_gate_failed_raises_round(self):
        self.handoff(s3="STOP-POINT: P-5 — قبل migrate_schemas")
        rc, d = self.tool("auto-rule", "--kind", "MIGRATION-REJECTED", "--reason", "سبب أ", "--reason", "سبب ب", "--decisions-log", self.log, "--run-id", "R")
        self.assertEqual((rc, d["status"], d["round"]), (0, "NEEDS_FIX", 2), d)
        text = open(os.path.join(self.r, "HANDOFF.md"), encoding="utf-8").read()
        self.assertIn("- F-2: سبب ب", text)
        self.assertNotIn("\nSTOP-POINT: P-5", text.replace("\r", ""))

    def test_denied_closes_and_counts(self):
        self.handoff(s3="BLOCKED: x\r\n\r\n" + FULL)
        tk = "# HANDOFF — 027-x · المهمة 8: مهمة"
        rc, d = self.tool("auto-rule", "--kind", "DENIED", "--id", "X-8.1", "--section", "3", "--reason", "حذف اختبار", "--decisions-log", self.log, "--run-id", "R")
        self.assertEqual((rc, d["status"]), (0, "READY_FOR_CODE"), d)
        m = self.tool("markers", "--section", "3")[1]
        self.assertFalse(m["blocked"] or m["owner_decision"], m)
        self.assertTrue(m["resolved_rule"])
        self.assertEqual(self.tool("decision-count", "--task-key", tk, "--auto-since-owner", "--decisions-log", self.log)[1]["count"], 1)


class Markers(Repo):
    def test_complete_incomplete_deferred_digest(self):
        self.handoff(s3="BLOCKED: x\r\n\r\n" + FULL + "\r\n\r\nOWNER-DECISION: X-8.2 — سؤال بلا صيغة\r\n\r\nDEFERRED-OWNER: DO-8.1 — نشر على مضيف عام\r\nFACT: حقيقة — دليل")
        m = self.tool("markers", "--section", "3")[1]
        self.assertEqual(m["decision_complete"], {"X-8.1": True, "X-8.2": False})
        self.assertEqual(m["deferred_owner"][0]["id"], "DO-8.1")
        self.assertEqual(m["facts"], 1)
        open(self.log, "w", encoding="utf-8").write(json.dumps({"spec": "027-x", "id": "E-7.1", "by": "AUTO-FABLE", "class": "critical", "sensitive": True,
                                                                  "decision_ar": "اعتماد", "task_key": "# HANDOFF — 027-x · المهمة 7: x"}, ensure_ascii=False) + "\n")
        self.handoff(s4="> **OWNER-DECIDED: E-6.1** — قرار المالك\r\n> **القرار:** نعم")
        rc, d = self.tool("decisions-digest", "--decisions-log", self.log)
        text = open(d["path"], encoding="utf-8").read()
        self.assertIn("`E-7.1`", text)
        self.assertIn("`E-6.1`", text)

    def test_handoff_diff_id_fix(self):
        self.handoff(s3="OWNER-DECISION — سؤال")
        b = os.path.join(self.tmp, "b.md")
        shutil.copy(os.path.join(self.r, "HANDOFF.md"), b)
        t = open(os.path.join(self.r, "HANDOFF.md"), "rb").read().decode().replace("OWNER-DECISION — سؤال", "OWNER-DECISION: AD-8.1 — سؤال")
        open(os.path.join(self.r, "HANDOFF.md"), "wb").write(t.encode())
        self.assertTrue(self.tool("handoff-diff", "--before", b, "--after", os.path.join(self.r, "HANDOFF.md"), "--expect", "id-fix", "--id", "AD-8.1")[1]["ok"])


class Memory(Repo):
    def test_three_lines_allowed_four_not(self):
        b, a = os.path.join(self.tmp, "b"), os.path.join(self.tmp, "a")
        open(b, "w").write("x\n")
        open(a, "w").write("x\n1\n2\n3\n")
        self.assertTrue(self.tool("memory-check", "--before", b, "--after", a, "--cap", "150", "--max-added", "3")[1]["ok"])
        open(a, "w").write("x\n1\n2\n3\n4\n")
        self.assertFalse(self.tool("memory-check", "--before", b, "--after", a, "--cap", "150", "--max-added", "3")[1]["ok"])


class Rehearsal(Repo):
    def test_allowed_and_foreign_differences(self):
        scan = os.path.join(self.tmp, "scan.json")
        self.w("apps/sharwa-saas/documents/migrations/0004_x.py", "from django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n"
               "    operations = [migrations.AddField(model_name='printed', name='k', field=models.IntegerField(default=0))]\n")
        json.dump({"files": [{"path": "apps/sharwa-saas/documents/migrations/0004_x.py", "status": "A", "app": "documents", "key": "documents/0004"}]}, open(scan, "w"))
        b, a = os.path.join(self.tmp, "b.json"), os.path.join(self.tmp, "a.json")
        snap = lambda tables, cols: {"db": "test_x", "tables": tables, "columns": cols}
        json.dump(snap({"public.documents_printed": 3, "public.django_migrations": 9, "public.products_product": 7}, {"public.documents_printed": "a"}), open(b, "w"))
        json.dump(snap({"public.documents_printed": 3, "public.django_migrations": 10, "public.products_product": 7}, {"public.documents_printed": "b"}), open(a, "w"))
        rc, d = self.tool("rehearsal-register", "--before", b, "--after", a, "--scan-json", scan, "--run-id", "R1")
        self.assertTrue(d["ok"], d)
        # v4-fix1: the comparison never writes the marker (only rehearsal-run, run by the loop, does)
        self.assertFalse(os.path.exists(os.path.join(self.r, ".claude/logs/.rehearsal-ok")))
        rc, d = self.tool("rehearsal-register", "--before", b, "--after", b, "--scan-json", scan, "--run-id", "R0")
        self.assertFalse(d["ok"])      # identical snapshots: no django_migrations row added ⇒ no evidence
        json.dump(snap({"public.documents_printed": 3, "public.django_migrations": 10, "public.products_product": 6}, {"public.documents_printed": "b"}), open(a, "w"))
        rc, d = self.tool("rehearsal-register", "--before", b, "--after", a, "--scan-json", scan, "--run-id", "R2")
        self.assertFalse(d["ok"])
        self.assertEqual(d["diffs"][0]["table"], "public.products_product")


if __name__ == "__main__":
    unittest.main()
