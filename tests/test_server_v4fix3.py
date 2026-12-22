#!/usr/bin/env python3
"""v4-fix3 tests for server.py (in-process, temporary data): run with the hub's venv —
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_server_v4fix3
The «متقدم» switch --resume-across-tasks (saved per project, default off) reaches argv only when the script knows it;
the v4 defaults of «تشغيل تلقائي كامل» stay Opus everywhere with --review sensitive."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
DATA = tempfile.mkdtemp(prefix="fix3-hubdata-")
os.environ["CLAUDE_HUB_DATA"] = DATA
os.environ["CLAUDE_HUB_GIT"] = "git"
sys.path.insert(0, HUB)
import server  # noqa: E402

LOOP = os.environ.get("LOOP_SRC", "/mnt/c/sharwa-platform/.claude/handoff-loop.sh")


def tearDownModule():
    shutil.rmtree(DATA, ignore_errors=True)


class Fix3Settings(unittest.TestCase):
    def test_defaults(self):
        d = server.DEFAULT_SETTINGS
        self.assertFalse(d["auto_resume_across_tasks"])
        self.assertEqual((d["auto_exec_model"], d["auto_review_mode"], d["auto_review_model"], d["auto_non_critical_model"]),
                         ("opus", "sensitive", "opus", "opus"))
        self.assertTrue(d["auto_escalate"])

    def test_argv_with_and_without_the_feature(self):
        s = server.LoopSettings(autonomous=True, max_tasks=1, auto_resume_across_tasks=True)
        a = s.argv({"autonomous": True, "resume_across_tasks": True})
        self.assertEqual(a[a.index("--resume-across-tasks") + 1], "on")
        self.assertNotIn("--resume-across-tasks", s.argv({"autonomous": True}))
        off = server.LoopSettings(autonomous=True, max_tasks=1).argv({"autonomous": True, "resume_across_tasks": True})
        self.assertEqual(off[off.index("--resume-across-tasks") + 1], "off")

    def test_never_in_the_v32_form(self):
        a = server.LoopSettings(auto_resume_across_tasks=True).argv({"resume_across_tasks": True, "auto_decide": True})
        self.assertNotIn("--resume-across-tasks", a)

    def test_script_feature(self):
        if not os.path.isfile(LOOP):
            self.skipTest("no loop script")
        root = tempfile.mkdtemp(prefix="fix3-feat-")
        try:
            os.makedirs(os.path.join(root, ".claude"))
            shutil.copy(LOOP, os.path.join(root, ".claude", "handoff-loop.sh"))
            self.assertTrue(server.script_features(server.Path(root))["resume_across_tasks"])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_page_has_the_switch_and_the_line(self):
        html = open(os.path.join(HUB, "static", "index.html"), encoding="utf-8").read()
        for needle in ('id="aAcross"', 'id="autoLine"', "function autoLineOf", "auto_resume_across_tasks"):
            self.assertIn(needle, html)


if __name__ == "__main__":
    unittest.main()
