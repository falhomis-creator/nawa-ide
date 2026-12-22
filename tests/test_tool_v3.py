#!/usr/bin/env python3
"""v3 tests for bin/handoff_tool.py — run with:  python3 -m unittest -v tests/test_tool_v3.py  (from ~/claude-hub)

Everything happens in temporary folders. The real tasks.md is only COPIED (read-only); nothing inside
/mnt/c/sharwa-platform is written. git.exe / tasklist.exe are replaced by small fake scripts.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("HANDOFF_TOOL", os.path.join(os.path.dirname(HERE), "bin", "handoff_tool.py"))
REAL_TASKS = "/mnt/c/sharwa-platform/apps/sharwa-front/specs/027-ai-actions-core/tasks.md"


def tool(*args, cwd=None, env=None, timeout=60):
    p = subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, timeout=timeout, cwd=cwd, env=env)
    out = p.stdout.decode("utf-8", "replace").strip()
    try:
        data = json.loads(out.splitlines()[-1]) if out else {}
    except ValueError:
        data = {"_raw": out}
    return p.returncode, data, p.stderr.decode("utf-8", "replace")


class AccountsResumeConcurrency(unittest.TestCase):
    """C3: two concurrent accounts-resume calls racing with the script's cooldown writes ⇒ valid JSON, no lost update."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v3-resume-")
        self.state = os.path.join(self.tmp, "accounts-state.json")
        self.signal = os.path.join(self.tmp, "signals", "resume-now")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parallel_resume_and_cooldowns(self):
        for it in range(4):
            with open(self.state, "w", encoding="utf-8") as fh:
                json.dump({"accounts": {"acc-r": {"cooldown": {"opus": "2099-01-01T00:00:00+00:00"}}}}, fh)
            procs = []
            cmd = [sys.executable, "-I", TOOL]
            for _ in range(2):
                procs.append(subprocess.Popen(cmd + ["accounts-resume", "--state", self.state, "--signal", self.signal,
                                                     "--account", "acc-r", "--model", "opus"], stdout=subprocess.PIPE))
            for i in range(1, 7):
                for r in range(3):
                    procs.append(subprocess.Popen(cmd + ["accounts-cooldown", "--state", self.state, "--account", f"acc-{i}",
                                                         "--model", f"m{r}", "--minutes", "30", "--touch"], stdout=subprocess.PIPE))
            procs.append(subprocess.Popen(cmd + ["accounts-cooldown", "--state", self.state, "--account", "acc-r",
                                                 "--model", "sonnet", "--minutes", "30"], stdout=subprocess.PIPE))
            outs = [p.communicate(timeout=60)[0] for p in procs]
            self.assertTrue(all(p.returncode == 0 for p in procs), f"iteration {it}: a call failed")
            for o in outs[:2]:
                d = json.loads(o.decode())
                self.assertTrue(d["ok"])
            with open(self.state, encoding="utf-8") as fh:
                st = json.load(fh)                                            # valid JSON
            accts = st["accounts"]
            self.assertNotIn("opus", accts["acc-r"].get("cooldown", {}), "resume lost")
            self.assertIn("sonnet", accts["acc-r"]["cooldown"], "the script's concurrent cooldown was lost")
            for i in range(1, 7):
                self.assertEqual(sorted(accts[f"acc-{i}"]["cooldown"]), ["m0", "m1", "m2"], f"lost update on acc-{i}")
                self.assertIn("last_used", accts[f"acc-{i}"])
            with open(self.signal, encoding="utf-8") as fh:
                sig = json.load(fh)
            self.assertEqual(sig["by"], "accounts-resume")
            leftovers = [f for f in os.listdir(self.tmp) if f.startswith(".tmp-")]
            self.assertEqual(leftovers, [], "temporary files left behind")

    def test_bad_ids_rejected(self):
        for args in (["--account", "../etc"], ["--account", "A B"], ["--model", "op us;rm"], ["--model", "-x"]):
            rc, d, _ = tool("accounts-resume", "--state", self.state, "--signal", self.signal, *args)
            self.assertIn(rc, (2, 3), args)          # 3 = the tool's regex, 2 = argparse (a value that looks like a flag)
        self.assertFalse(os.path.exists(self.signal))

    def test_resume_all(self):
        with open(self.state, "w", encoding="utf-8") as fh:
            json.dump({"accounts": {"acc-a": {"cooldown": {"opus": "x", "sonnet": "y"}, "status": {"opus": "cooling"}},
                                    "acc-b": {"cooldown": {"haiku": "z"}}}}, fh)
        rc, d, _ = tool("accounts-resume", "--state", self.state, "--signal", self.signal)
        self.assertEqual(rc, 0)
        self.assertEqual(len(d["cleared"]), 4)
        st = json.load(open(self.state, encoding="utf-8"))
        self.assertEqual(st["accounts"]["acc-a"]["cooldown"], {})
        self.assertEqual(st["accounts"]["acc-a"]["status"], {})
        self.assertEqual(st["accounts"]["acc-b"]["cooldown"], {})


class StateWriteReset(unittest.TestCase):
    def test_reset_and_unset(self):
        tmp = tempfile.mkdtemp(prefix="v3-state-")
        try:
            p = os.path.join(tmp, "loop-state.json")
            json.dump({"run_id": "old", "stop_reason": "old stop", "ended": "x", "exit_code": 1, "foo": 1}, open(p, "w"))
            rc, _, _ = tool("state-write", "--path", p, "--reset", "--set", "run_id=new", "--set-json", "stop_reason=null",
                            "--set-json", "ended=null", "--set-json", "exit_code=null")
            self.assertEqual(rc, 0)
            d = json.load(open(p))
            self.assertEqual(d["run_id"], "new")
            self.assertIsNone(d["stop_reason"]); self.assertIsNone(d["ended"]); self.assertIsNone(d["exit_code"])
            self.assertNotIn("foo", d)
            rc, _, _ = tool("state-write", "--path", p, "--unset", "ended", "--set", "phase=run")
            d = json.load(open(p))
            self.assertNotIn("ended", d)
            self.assertEqual(d["phase"], "run")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TasksProgress(unittest.TestCase):
    """A1: tasks-progress on temporary COPIES of the real tasks.md (the original is only read)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="v3-proj-")
        self.specdir = os.path.join(self.root, "apps", "sharwa-front", "specs", "027-ai-actions-core")
        os.makedirs(self.specdir)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def handoff(self, first_line):
        with open(os.path.join(self.root, "HANDOFF.md"), "wb") as fh:
            fh.write((first_line + "\r\n\r\nSTATUS: READY_FOR_CODE\r\n").encode("utf-8"))

    def run_tp(self):
        rc, d, err = tool("tasks-progress", "--project", self.root)
        self.assertEqual(rc, 0, err)                     # never a non-zero exit
        return d

    @unittest.skipUnless(os.path.isfile(REAL_TASKS), "real tasks.md not available")
    def test_task8_of_real_copy(self):
        shutil.copyfile(REAL_TASKS, os.path.join(self.specdir, "tasks.md"))
        with open(REAL_TASKS, encoding="utf-8") as fh:       # a live file: tasks are appended to it over time
            total = len(re.findall(r"^## المهمة \d+", fh.read(), re.M))
        self.handoff("# HANDOFF — 027-ai-actions-core · المهمة 8: المراجع المعتمة")
        d = self.run_tp()
        self.assertTrue(d["available"], d)
        self.assertEqual((d["items_done"], d["items_total"], d["task_number"], d["tasks_total"]), (8, 8, 8, total))
        self.assertEqual([x["id"] for x in d["items"]], [f"T{n:03d}" for n in range(60, 68)])
        self.assertTrue(d["task_title"].startswith("المراجع المعتمة"), d["task_title"])
        self.assertTrue(all(len(x["text"]) <= 140 for x in d["items"]))
        self.assertEqual(d["spec"], "027-ai-actions-core")
        self.assertIn("mtime", d)

    @unittest.skipUnless(os.path.isfile(REAL_TASKS), "real tasks.md not available")
    def test_task9_of_real_copy_open_items(self):
        shutil.copyfile(REAL_TASKS, os.path.join(self.specdir, "tasks.md"))
        self.handoff("# HANDOFF — 027-ai-actions-core · المهمة 9: كشف الحساب و PDF")
        d = self.run_tp()
        self.assertEqual((d["items_total"], d["task_number"]), (6, 9))
        self.assertEqual([x["id"] for x in d["items"]][:1], ["T068"])

    def test_section_without_items_and_indented_lines(self):
        with open(os.path.join(self.specdir, "tasks.md"), "w", encoding="utf-8") as fh:
            fh.write("# t\n## المهمة 7 — سابقة\n- [x] T001 a\n## المهمة 8 — قسم بلا بنود\n\nنص فقط.\n  - [x] المنفَّذ: ليس بنداً\n"
                     "## المهمة 9 — تالية\n- [ ] T100 b\n- [X] T101 c\n    - [ ] مزاح\n  المنفَّذ: …\n")
        self.handoff("# HANDOFF — 027-ai-actions-core · المهمة 8: x")
        d = self.run_tp()
        self.assertTrue(d["available"], d)
        self.assertEqual((d["items_total"], d["items_done"], d["tasks_total"], d["task_title"]), (0, 0, 3, "قسم بلا بنود"))
        self.handoff("# HANDOFF — 027-ai-actions-core · المهمة 9: x")
        d = self.run_tp()
        self.assertEqual([(x["id"], x["done"]) for x in d["items"]], [("T100", False), ("T101", True)])

    def test_spec_with_dotdot_rejected(self):
        with open(os.path.join(self.specdir, "tasks.md"), "w", encoding="utf-8") as fh:
            fh.write("## المهمة 8 — x\n- [x] T1 a\n")
        for first in ("# HANDOFF — 027-../../../etc · المهمة 8: x", "# HANDOFF — ../027-ai-actions-core · المهمة 8: x",
                      "# HANDOFF — 027-AI_actions · المهمة 8: x"):
            self.handoff(first)
            d = self.run_tp()
            self.assertFalse(d["available"], first)
            self.assertIn("المواصفة", d["reason"])

    def test_symlink_escape_rejected(self):
        outside = tempfile.mkdtemp(prefix="v3-outside-")
        try:
            with open(os.path.join(outside, "tasks.md"), "w", encoding="utf-8") as fh:
                fh.write("## المهمة 8 — x\n- [x] T1 a\n")
            os.symlink(outside, os.path.join(self.root, "apps", "sharwa-front", "specs", "027-evil"))
            self.handoff("# HANDOFF — 027-evil · المهمة 8: x")
            d = self.run_tp()
            self.assertFalse(d["available"])
            self.assertIn("خارج", d["reason"])
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    def test_missing_files(self):
        d = self.run_tp()                                  # no HANDOFF.md
        self.assertFalse(d["available"]); self.assertIn("HANDOFF.md", d["reason"])
        self.handoff("# HANDOFF — 027-ai-actions-core · المهمة 8: x")
        d = self.run_tp()                                  # no tasks.md
        self.assertFalse(d["available"]); self.assertIn("tasks.md", d["reason"])
        with open(os.path.join(self.specdir, "tasks.md"), "w", encoding="utf-8") as fh:
            fh.write("## المهمة 7 — x\n- [x] T1 a\n")
        d = self.run_tp()                                  # no section 8
        self.assertFalse(d["available"]); self.assertIn("المهمة 8", d["reason"])
        with open(os.path.join(self.specdir, "tasks.md"), "wb") as fh:
            fh.write(b"\xff\xfe broken")
        d = self.run_tp()                                  # not UTF-8
        self.assertFalse(d["available"])
        self.handoff("# HANDOFF — 027-ai-actions-core")   # no task number
        d = self.run_tp()
        self.assertFalse(d["available"]); self.assertIn("رقم المهمة", d["reason"])


FAKE_TASKLIST = os.path.join(HERE, "fake_tasklist.sh")


class RegressionCheck(unittest.TestCase):
    """B2: regression-check with a temporary git repo (Linux git as the git.exe substitute), fake tasklist.exe and a
    fake summary.tsv in a temporary folder (never C:\\Users\\Public)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v3-reg-")
        self.repo = os.path.join(self.tmp, "repo")
        self.base = os.path.join(self.tmp, "public")
        os.makedirs(self.repo); os.makedirs(self.base)
        self.alive = os.path.join(self.tmp, "alive.txt")
        open(self.alive, "w").close()
        self.env = dict(os.environ, HANDOFF_REGRESSION_BASE=self.base, FAKE_ALIVE=self.alive, HANDOFF_TASKLIST=FAKE_TASKLIST,
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.git("init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "HANDOFF.md"), "wb") as fh:
            fh.write("# HANDOFF — 027-ai-actions-core · المهمة 9: كشف الحساب\r\n\r\nSTATUS: READY_FOR_REVIEW\r\n".encode())
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as fh:
            fh.write("/.claude/logs/\n")
        self.git("add", "HANDOFF.md"); self.git("commit", "-q", "-m", "c1")
        self.outdir = os.path.join(self.base, "r027t9-review")
        os.makedirs(self.outdir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def t(self, *args, git="git"):
        p = subprocess.run([sys.executable, "-I", TOOL, "--repo", self.repo, "--git", git, *args], capture_output=True,
                           env=self.env, timeout=60)
        return p.returncode, json.loads(p.stdout.decode().strip().splitlines()[-1])

    def register(self, role="review", flags=None, pid="4242", outdir=None):
        outdir = outdir or (self.outdir if role == "review" else os.path.join(self.base, f"r027t9-{role}"))
        return self.t("regression-register", "--role", role, "--outdir", outdir, "--pid", pid,
                      "--flags", flags if flags is not None else f"-ToolsOff -OutDir {outdir}")

    def summary(self, done=True, folder=None):
        rows = ["label\tstatus\tseconds\tran\tresult", "api.core.tests.test_api_layout\texit=0\t12\tRan 11 tests in 3.0s\tOK",
                "ai_actions.tests.test_cards\texit=0\t40\tRan 20 tests in 9.1s\tOK (skipped=1)",
                "products.x\texit=1\t50\tRan 7 tests in 9.9s\tFAILED (failures=1)", "products.y\tTIMEOUT\t180\t\t"]
        if done:
            rows.append("DONE")
        p = os.path.join(folder or self.outdir, "summary.tsv")
        with open(p, "wb") as fh:                                  # what PowerShell 5 writes: UTF-8 BOM, CRLF
            fh.write(b"\xef\xbb\xbf" + "\r\n".join(rows).encode() + b"\r\n")
        future = time.time() + 30
        os.utime(p, (future, future))

    def check(self, role="review", git="git", extra=()):
        rc, d = self.t("regression-check", "--role", role, *extra, git=git)
        self.assertEqual(rc, 0)
        return d

    def assert_only_fails(self, d, *names):
        bad = sorted(k for k, v in d["conditions"].items() if not v["ok"])
        self.assertFalse(d["reuse"])
        for n in names:
            self.assertIn(n, bad, d["conditions"])
            self.assertTrue(d["conditions"][n]["reason"])

    def test_all_conditions_true(self):
        rc, r = self.register()
        self.assertEqual(rc, 0, r)
        self.assertEqual(len(r["head"]), 40)
        self.summary()
        d = self.check()
        self.assertTrue(d["reuse"], d["conditions"])
        self.assertEqual(d["counts"], {"commands": 4, "ran": 38, "nonzero": 1, "notOK": 2, "TIMEOUT": 1})
        self.assertEqual(sorted(d["conditions"]), sorted(["role", "companion", "full_suite", "done", "head", "fresh", "clean_tree", "process_ended"]))

    def test_no_done(self):
        self.register(); self.summary(done=False)
        self.assert_only_fails(self.check(), "done")

    def test_head_differs(self):
        self.register(); self.summary()
        with open(os.path.join(self.repo, "b.txt"), "w") as fh:
            fh.write("x\n")
        self.git("add", "b.txt"); self.git("commit", "-q", "-m", "c2")
        d = self.check()
        self.assert_only_fails(d, "head")
        self.assertIn("HEAD مختلف", d["conditions"]["head"]["reason"])

    def test_dirty_tree(self):
        self.register(); self.summary()
        open(os.path.join(self.repo, "untracked.txt"), "w").close()
        self.assert_only_fails(self.check(), "clean_tree")

    def test_labels_or_only_or_no_toolsoff(self):
        for flags in (f"-ToolsOff -Labels a.b -OutDir {self.outdir}", f"-ToolsOff -Only guards -OutDir {self.outdir}", f"-OutDir {self.outdir}"):
            self.register(flags=flags); self.summary()
            self.assert_only_fails(self.check(), "full_suite")

    def test_role_exec(self):
        exec_dir = os.path.join(self.base, "r027t9-exec"); os.makedirs(exec_dir)
        self.register(role="exec"); self.summary(folder=exec_dir)
        d = self.check(role="exec")
        self.assert_only_fails(d, "role", "companion")
        self.assertIn("§8", d["conditions"]["role"]["reason"])
        d = self.check()                                           # an -exec run is never found for the reviewer
        self.assert_only_fails(d, "companion")

    def test_pid_alive(self):
        self.register(); self.summary()
        with open(self.alive, "w") as fh:
            fh.write("4242\n")
        self.assert_only_fails(self.check(), "process_ended")

    def test_git_timeout(self):
        slow = os.path.join(self.tmp, "slow-git.sh")
        with open(slow, "w") as fh:
            fh.write("#!/bin/sh\nsleep 5\n")
        os.chmod(slow, 0o755)
        self.register(); self.summary()
        d = self.check(git=slow, extra=("--git-timeout", "1"))
        self.assert_only_fails(d, "head", "fresh", "clean_tree")
        self.assertIn("timed out", d["conditions"]["head"]["reason"])

    def test_tasklist_failure_or_timeout(self):
        self.register(); self.summary()
        self.env["FAKE_TASKLIST_FAIL"] = "1"
        self.assert_only_fails(self.check(), "process_ended")
        del self.env["FAKE_TASKLIST_FAIL"]
        self.env["FAKE_TASKLIST_SLEEP"] = "3"
        self.assert_only_fails(self.check(extra=("--tasklist-timeout", "1")), "process_ended")

    def test_register_rejects_other_folders(self):
        rc, d = self.register(outdir=os.path.join(self.base, "r027t8-review"))
        self.assertEqual(rc, 3); self.assertIn("unified", d["error"])
        rc, d = self.register(pid="abc")
        self.assertEqual(rc, 3)

    def test_status_for_the_guard(self):
        since = time.time() - 1
        self.register(); self.summary(done=False)
        with open(os.path.join(self.outdir, "x.err.log"), "w") as fh:
            fh.write("".join(f"line {i}\n" for i in range(1, 51)))
        with open(self.alive, "w") as fh:
            fh.write("4242\n")
        rc, d = self.t("regression-status", "--role", "review", "--since", str(since), "--tail", "40")
        self.assertEqual((d["registered"], d["in_step"], d["done"], d["pid_alive"], d["commands"]), (True, True, False, True, 4))
        self.assertEqual(d["err_tail"].split("\n")[0], "line 11")
        rc, d = self.t("regression-status", "--role", "review", "--since", str(time.time() + 60))
        self.assertFalse(d["in_step"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
