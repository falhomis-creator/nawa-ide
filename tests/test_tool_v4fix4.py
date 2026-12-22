#!/usr/bin/env python3
"""v4-fix4 tests for bin/handoff_tool.py — run with:  python3 -m unittest -v tests.test_tool_v4fix4  (from ~/claude-hub)

doc-drift (the three documentation paths, full path only, ancestry) · task_id (<spec>#<N>, budget-used / decision-count
across titles) · gate-check item 5 (« · » lines, <…> placeholders) · flaky-check (.claude/KNOWN_FLAKY) · regression-status
(head, full, failed_labels) · owner-review-move / owner-review-count / review-log-trim on a copy of the 028 HANDOFF.md
snapshot (tests/fixtures/handoff_028_closed.md) · run-report reads the owner's file. Temporary folders only; the real
logs are read (never written) for the cost check, which is skipped when they are not there.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("HANDOFF_TOOL", os.path.join(os.path.dirname(HERE), "bin", "handoff_tool.py"))
FX = os.path.join(HERE, "fixtures", "handoff_028_closed.md")
REAL_LOGS = os.environ.get("V4FIX4_REAL_LOGS", "/mnt/c/sharwa-platform/.claude/logs")
SPEC = "027-x"
GENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def load_tool():
    spec = importlib.util.spec_from_file_location("handoff_tool_v4fix4", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HT = load_tool()


def tool(repo, *args, handoff=None, rc=False):
    extra = ["--handoff", handoff] if handoff else []
    p = subprocess.run([sys.executable, "-I", TOOL, "--repo", repo, "--git", "git", *extra, *args], capture_output=True, text=True)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        raise AssertionError(f"no JSON (exit {p.returncode}): {p.stdout!r} {p.stderr!r}")
    return (out, p.returncode) if rc else out


class GitRepo(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="v4fix4-")
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(self.repo, ".claude", "logs"))
        self.git("init", "-q", "-b", "main")
        self.commit("src/a.py", "x = 0\n")
        self.w("HANDOFF.md", f"# HANDOFF — {SPEC} · المهمة 8: عنوان أول\n\nSTATUS: READY_FOR_CODE\n\n## 1. المهمة\n\n## 5. السجل\n")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True,
                              env=dict(os.environ, **GENV)).stdout.strip()

    def w(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def commit(self, rel, text):
        self.w(rel, text)
        self.git("add", rel)
        self.git("commit", "-q", "-m", f"c {rel}")
        return self.git("rev-parse", "HEAD")

    def drift(self, a, b):
        return tool(self.repo, "doc-drift", "--from", a, "--to", b, "--spec", SPEC)


class DocDrift(GitRepo):
    def test_same_head(self):
        h = self.git("rev-parse", "HEAD")
        r = self.drift(h, h)
        self.assertTrue(r["ok"])
        self.assertEqual(r["files"], [])

    def test_the_three_paths(self):
        h = self.git("rev-parse", "HEAD")
        self.commit(f"apps/sharwa-front/specs/{SPEC}/tasks.md", "- [x] T1\n")
        self.commit(f"apps/sharwa-front/specs/{SPEC}/baseline/task-8.md", "# t8\n")
        self.commit("apps/sharwa-front/.specify/memory/restore-points.md", "| r |\n")
        r = self.drift(h, "HEAD")
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(r["files"]), 3)

    def test_other_baseline_file_refused(self):
        h = self.git("rev-parse", "HEAD")
        self.commit(f"apps/sharwa-front/specs/{SPEC}/baseline/run-baseline.ps1", "x\n")
        r = self.drift(h, "HEAD")
        self.assertFalse(r["ok"])
        self.assertEqual(r["outside"], [f"apps/sharwa-front/specs/{SPEC}/baseline/run-baseline.ps1"])

    def test_full_path_only(self):
        h = self.git("rev-parse", "HEAD")
        self.commit("restore-points.md", "| r |\n")                              # same name, another folder
        self.assertFalse(self.drift(h, "HEAD")["ok"])
        h = self.git("rev-parse", "HEAD")
        self.commit(f"apps/sharwa-front/specs/{SPEC}/research.md", "x\n")       # a Markdown file of the spec, not one of the three
        self.assertFalse(self.drift(h, "HEAD")["ok"])
        h = self.git("rev-parse", "HEAD")
        self.commit("apps/sharwa-front/specs/999-other/tasks.md", "x\n")         # another spec's tasks.md
        self.assertFalse(self.drift(h, "HEAD")["ok"])

    def test_not_an_ancestor(self):
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "side")
        side = self.commit(f"apps/sharwa-front/specs/{SPEC}/tasks.md", "side\n")
        self.git("checkout", "-q", "main")
        self.commit(f"apps/sharwa-front/specs/{SPEC}/tasks.md", "main\n")
        r = self.drift(side, "HEAD")
        self.assertFalse(r["ok"])
        self.assertTrue(self.drift(base, "HEAD")["ok"])


class TaskId(GitRepo):
    def test_read_and_two_titles(self):
        a = "# HANDOFF — 028-sharwa-remote-mcp · المهمة 17: اختبارات القبول (T160–T169)"
        b = "# HANDOFF — 028-sharwa-remote-mcp · المهمة 17 — عنوان آخر بعد جلسة إكمال"
        self.assertEqual(HT.task_id_of(a), "028-sharwa-remote-mcp#17")
        self.assertEqual(HT.task_id_of(b), "028-sharwa-remote-mcp#17")
        self.assertTrue(HT.same_task(a, b))
        self.assertFalse(HT.same_task(a, a.replace("17", "18")))
        self.assertEqual(tool(self.repo, "read")["task_id"], f"{SPEC}#8")

    def test_no_task_number_keeps_the_line(self):
        line = "# HANDOFF — 028-sharwa-remote-mcp · مغلقة (`rp/028-closed`) — جاهزة لبدء 029"
        self.assertEqual(HT.task_id_of(line), line)

    def test_budget_and_count_across_titles(self):
        log = os.path.join(self.d, "decisions.jsonl")
        k1 = f"# HANDOFF — {SPEC} · المهمة 8: عنوان أول"
        k2 = f"# HANDOFF — {SPEC} · المهمة 8 — عنوان ثانٍ"
        k3 = f"# HANDOFF — {SPEC} · المهمة 9: أخرى"
        with open(log, "w", encoding="utf-8") as fh:
            for k, i in ((k1, 1), (k2, 2), (k3, 3)):
                fh.write(json.dumps({"task_key": k, "id": f"E-8.{i}", "by": "AUTO-FABLE", "verdict": "APPROVE",
                                     "decision_ar": "ميزانية النداءات الحية: 2", "live_calls_approved": 2, "ts": "2026-12-01T00:00:00"}, ensure_ascii=False) + "\n")
        r = tool(self.repo, "decision-count", "--task-key", k2, "--auto-since-owner", "--decisions-log", log)
        self.assertEqual(r["count"], 2, r)
        r = tool(self.repo, "budget-used", "--task-key", k1, "--decisions-log", log)
        self.assertEqual((r["decisions"], r["used"]), (2, 4), r)

    def test_metrics_line_has_task_id(self):
        steps = os.path.join(self.d, "steps.jsonl")
        k1 = f"# HANDOFF — {SPEC} · المهمة 8: عنوان أول"
        k2 = f"# HANDOFF — {SPEC} · المهمة 8 — عنوان ثانٍ"
        with open(steps, "w", encoding="utf-8") as fh:
            for k, c in ((k1, 1.5), (k2, 2.0)):
                fh.write(json.dumps({"run_id": "R1", "task_key": k, "role": "exec", "model": "opus", "start": c, "cost_usd": c}, ensure_ascii=False) + "\n")
        out = os.path.join(self.d, "metrics.jsonl")
        r = tool(self.repo, "metrics-task", "--steps-file", steps, "--task-key", k2, "--run-id", "R1",
                 "--decisions-log", os.path.join(self.d, "none.jsonl"), "--accepted-by", "x", "--outcome", "accepted", "--out", out)
        self.assertEqual(r["line"]["task_id"], f"{SPEC}#8")
        self.assertEqual(r["line"]["cost_usd"], 3.5)


class Scope(unittest.TestCase):
    def test_dot_separated_and_placeholder(self):
        d = tempfile.mkdtemp(prefix="v4fix4-scope-")
        try:
            p = os.path.join(d, "HANDOFF.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("# HANDOFF — 027-x · المهمة 8: x\n\nSTATUS: READY_FOR_CODE\n\n## 1. المهمة\n\n### النطاق والملفات المتوقعة\n\n```\n"
                         "apps/sharwa-saas/sharwa_mcp/oauth/<وحدة جديدة>.py                              (T176، حساس)\n"
                         "apps/sharwa-saas/sharwa_mcp/config.py · apps/sharwa-saas/config/settings.py     (إعداد الحدّ — T176 · حساس)\n"
                         "apps/sharwa-saas/deploy/README.md · apps/sharwa-saas/.env.example               (T180)\n"
                         "src/x.py                                                                      (تعليق · بنقطة)\n```\n\n## 2. x\n")
            pats = HT.scope_patterns(HT.Doc(p))
            rxs = [HT.glob_rx(x) for x in pats]
            hit = lambda path: any(r.match(path) for r in rxs)
            for ok in ("apps/sharwa-saas/sharwa_mcp/oauth/connect.py", "apps/sharwa-saas/config/settings.py",
                       "apps/sharwa-saas/sharwa_mcp/config.py", "apps/sharwa-saas/.env.example", "apps/sharwa-saas/deploy/README.md", "src/x.py"):
                self.assertTrue(hit(ok), ok)
            for bad in ("apps/sharwa-saas/sharwa_mcp/oauth/sub/connect.py", "apps/sharwa-saas/sharwa_mcp/oauth/connect.ts",
                        "apps/sharwa-saas/sharwa_mcp/oauth/.py", "بنقطة)"):
                self.assertFalse(hit(bad), bad)
            self.assertEqual(len(pats), 6, pats)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Flaky(GitRepo):
    def test_flaky_check(self):
        self.w(".claude/KNOWN_FLAKY", "# comment\nai_support.tests.test_semantic_query_model\n\n")
        r = tool(self.repo, "flaky-check", "--labels", '["ai_support.tests.test_semantic_query_model"]')
        self.assertTrue(r["all_known"])
        r = tool(self.repo, "flaky-check", "--labels", '["ai_support.tests.test_semantic_query_model", "x.y"]')
        self.assertFalse(r["all_known"])
        self.assertEqual(r["unknown"], ["x.y"])
        self.assertFalse(tool(self.repo, "flaky-check", "--labels", "[]")["all_known"])   # nothing failed ⇒ no reason for a rerun

    def test_missing_file(self):
        self.assertFalse(tool(self.repo, "flaky-check", "--labels", '["a.b"]')["all_known"])

    def test_control_file_and_fingerprint(self):
        self.assertIn("KNOWN_FLAKY", HT.CONTROL_FILES)
        self.w(".claude/KNOWN_FLAKY", "# x\n")
        self.assertIn("KNOWN_FLAKY", tool(self.repo, "fingerprints")["fingerprints"])


class RegStatus(GitRepo):
    def test_head_full_and_failed_labels(self):
        out = os.path.join(self.d, "r027t8-exec")
        os.makedirs(out)
        with open(os.path.join(out, "summary.tsv"), "w", newline="") as fh:
            fh.write("label\tstatus\tseconds\tran\tresult\r\na.ok\texit=0\t2\tRan 5 tests in 0.5s\tOK\r\n"
                     "b.flaky\texit=1\t2\tRan 2 tests in 0.5s\tFAILED (failures=1)\r\nDONE\r\n")
        h = self.git("rev-parse", "HEAD")
        reg = os.path.join(self.repo, ".claude", "logs", "regression")
        os.makedirs(reg, exist_ok=True)
        with open(os.path.join(reg, f"{SPEC}-t8-exec.json"), "w") as fh:
            json.dump({"spec": SPEC, "task": 8, "role": "exec", "outdir": out, "pid": 1, "flags": "-ToolsOff -OutDir x",
                       "launched_epoch": 1, "head": h}, fh)
        r = tool(self.repo, "regression-status", "--role", "exec", "--since", "0")
        self.assertEqual(r["head"], h)
        self.assertTrue(r["full"])
        self.assertEqual(r["failed_labels"], ["b.flaky"])
        self.assertEqual(r["failures"], 2)          # nonzero + notOK of the same line, as summary_counts counts them


class OwnerReview(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="v4fix4-or-")
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(self.repo, ".claude", "logs"))
        self.h = os.path.join(self.repo, "HANDOFF.md")
        shutil.copy(FX, self.h)
        self.arch = os.path.join(self.repo, ".claude", "handoff-archive.md")
        self.rv = os.path.join(self.repo, ".claude", "logs", "028-sharwa-remote-mcp_owner_review.md")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def text(self, p=None):
        with open(p or self.h, encoding="utf-8") as fh:
            return fh.read()

    def test_move_once(self):
        before = self.text()
        r = tool(self.repo, "owner-review-move", "--dry-run", "1")
        self.assertEqual(r["moved"], 23)
        self.assertEqual(self.text(), before)                                   # a dry run writes nothing
        self.assertFalse(os.path.exists(self.rv))
        r = tool(self.repo, "owner-review-move")
        self.assertEqual((r["moved"], r["total"]), (23, 23), r)
        after = self.text()
        self.assertIn("ينتظر مراجعة المالك: 23 بنداً — .claude/logs/028-sharwa-remote-mcp_owner_review.md", after)
        self.assertNotIn("**ينتظر مراجعة المالك — قبل الدمج", after)
        self.assertIn("DEFERRED_PRE_ENABLEMENT", after)                         # the pre-enablement section stays
        self.assertIn("| 6 | `eval_actions027` |", after)
        self.assertEqual("\r\n" in after, "\r\n" in before)                     # the file's line ends are kept
        self.assertEqual(self.text(self.rv).count("23. **المهمة 19"), 1)
        self.assertEqual(tool(self.repo, "owner-review-move")["moved"], 0)       # once
        c = tool(self.repo, "owner-review-count")
        self.assertEqual((c["count"], c["max"], c["changed"]), (23, 23, False))

    def test_count_line_follows_the_file(self):
        tool(self.repo, "owner-review-move")
        with open(self.rv, "a", encoding="utf-8") as fh:
            fh.write("24. **المهمة 1 من 029** — بند جديد.\n")
        c = tool(self.repo, "owner-review-count", "--write", "1")
        self.assertEqual((c["count"], c["written"]), (24, True))
        self.assertIn("ينتظر مراجعة المالك: 24 بنداً", self.text())

    def test_review_log_trim(self):
        r = tool(self.repo, "review-log-trim", "--archive", self.arch)
        self.assertGreaterEqual(r["archived_blocks"], 7, r)
        self.assertGreater(r["archived_log_items"], 20, r)
        after = self.text()
        self.assertIn("### مراجعة المهمة 19 — الحكم: ACCEPTED", after)
        self.assertNotIn("### مراجعة المهمة 18 — الحكم", after)
        self.assertIn("### سجل المراجعات السابقة", after)
        self.assertIn("- **المهمة 18** — ACCEPTED", after)
        self.assertNotIn("- **المهمة 17** — ACCEPTED", after)
        self.assertIn("## 5. السجل", after)
        arch = self.text(self.arch)
        self.assertIn("### مراجعة المهمة 18 — الحكم", arch)
        self.assertIn("- **المهمة 17** — ACCEPTED", arch)
        self.assertEqual(tool(self.repo, "review-log-trim", "--archive", self.arch)["archived_blocks"], 0)   # nothing left to move

    def test_trim_refuses_an_open_marker(self):
        t = self.text()
        i = t.index("### مراجعة المهمة 18 — الحكم")
        j = t.index("\n", i) + 1
        t = t[:j] + "\nOWNER-DECISION: E-028.99 — سؤال مفتوح\n" + t[j:]            # inside a block that would move
        with open(self.h, "w", encoding="utf-8", newline="") as fh:
            fh.write(t)
        r = tool(self.repo, "review-log-trim", "--archive", self.arch)
        self.assertEqual(r["archived_blocks"], 0)
        self.assertIn("open marker", r["reason"])

    def test_run_report_reads_the_file(self):
        tool(self.repo, "owner-review-move")
        with open(self.rv, "a", encoding="utf-8") as fh:
            fh.write("24. **بند جديد في هذا التشغيل**\n")
        out = os.path.join(self.d, "summary.md")
        log = os.path.join(self.d, "decisions.jsonl")
        open(log, "w").close()
        tool(self.repo, "run-report", "--run-id", "R", "--decisions-log", log, "--owner-review-before", "23", "--out", out)
        rep = self.text(out)
        self.assertIn("24. **بند جديد في هذا التشغيل**", rep)
        self.assertNotIn("23. **المهمة 19", rep)
        self.assertIn("24 بنداً؛ الجديد في هذا التشغيل: 1", rep)


@unittest.skipUnless(os.path.isdir(REAL_LOGS), "the real logs are not here")
class RealCosts(unittest.TestCase):
    def test_task_costs_by_task_id(self):
        t = HT.all_runs_task_costs(REAL_LOGS, with_steps=True, all_steps=True)
        s = "028-sharwa-remote-mcp"
        self.assertEqual(round(t[(s, 17)]["cost"], 2), 22.59)
        self.assertEqual(round(t[(s, 18)]["cost"], 2), 15.34)
        pre = [t[(s, n)]["cost"] for n in range(9, 17)]
        self.assertEqual(round(sum(pre) / len(pre), 2), 18.78)
        pre_rule = sorted(k for k, v in t.items() if v["accepted"] and not v["fix3"])
        self.assertEqual([k[1] for k in pre_rule if k[0] == s], list(range(9, 17)))


if __name__ == "__main__":
    unittest.main()
