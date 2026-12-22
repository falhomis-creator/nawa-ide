#!/usr/bin/env python3
"""v4 tests for server.py, in-process (no port, no real data): run with the hub's venv —
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_server_v4
CLAUDE_HUB_DATA points at a temporary folder before server.py is imported; projects point at temporary repos only."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
DATA = tempfile.mkdtemp(prefix="v4-hubdata-")
os.environ["CLAUDE_HUB_DATA"] = DATA
os.environ["CLAUDE_HUB_GIT"] = "git"
sys.path.insert(0, HUB)
import server  # noqa: E402

LOOP = os.environ.get("LOOP_SRC", "/mnt/c/sharwa-platform/.claude/handoff-loop.sh")
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def tearDownModule():
    shutil.rmtree(DATA, ignore_errors=True)


class Settings(unittest.TestCase):
    def test_autonomous_argv(self):
        s = server.LoopSettings(autonomous=True, max_tasks=2, auto_review_mode="off", auto_exec_model="sonnet", auto_escalate=False)
        self.assertEqual(s.argv({"autonomous": True}),
                         ["--autonomous", "--max-tasks", "2", "--exec-model", "sonnet", "--review", "off", "--review-model", "opus",
                          "--non-critical-model", "opus", "--critical-model", "opus", "--escalate-exec", "off", "--max-rounds", "2"])

    def test_v32_argv_unchanged(self):
        s = server.LoopSettings()
        self.assertEqual(s.argv({"migrations_modes": True, "auto_decide": True})[:8],
                         ["--exec-model", "sonnet", "--review-model", "opus", "--max-tasks", "3", "--max-rounds", "3"])

    def test_bad_auto_model_and_old_script(self):
        with self.assertRaises(server.HTTPException):
            server.LoopSettings(autonomous=True, auto_exec_model="gpt").checked({"autonomous": True})
        with self.assertRaises(server.HTTPException):
            server.LoopSettings(autonomous=True).checked({"help_ok": True, "autonomous": False})
        self.assertTrue(server.LoopSettings(autonomous=True).checked({"autonomous": True}).autonomous)

    def test_defaults_carry_the_v4_keys(self):
        for k in ("autonomous", "auto_exec_model", "auto_review_mode", "auto_review_model", "auto_non_critical_model",
                  "auto_critical_model", "auto_escalate", "auto_max_rounds"):
            self.assertIn(k, server.DEFAULT_SETTINGS)


class Features(unittest.TestCase):
    def test_v4_script_features(self):
        if not os.path.isfile(LOOP):
            self.skipTest("no loop script")
        root = tempfile.mkdtemp(prefix="v4-feat-")
        try:
            os.makedirs(os.path.join(root, ".claude"))
            shutil.copy(LOOP, os.path.join(root, ".claude", "handoff-loop.sh"))
            f = server.script_features(server.Path(root))
            self.assertTrue(f["autonomous"] and f["review_modes"] and f["preflight"], f)
            self.assertTrue(f["migrations_modes"] and f["auto_decide"], f)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class Metrics(unittest.TestCase):
    def test_grouped_table(self):
        rows = [{"exec_model": "opus", "review_mode": "sensitive", "minutes": 30, "rounds": 1, "accepted_by": "review:opus"},
                {"exec_model": "opus", "review_mode": "sensitive", "minutes": 50, "rounds": 3, "escalations": ["fable (round 3)"], "accepted_by": "SELF-ACCEPTED"},
                {"exec_model": "sonnet", "review_mode": "off", "minutes": 10, "rounds": 1}]
        (server.DATA_DIR / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n", encoding="utf-8")
        d = server.metrics_table()
        g = {(x["exec_model"], x["review_mode"]): x for x in d["groups"]}
        self.assertEqual((g[("opus", "sensitive")]["tasks"], g[("opus", "sensitive")]["avg_minutes"], g[("opus", "sensitive")]["avg_rounds"],
                          g[("opus", "sensitive")]["escalated_pct"]), (2, 40.0, 2.0, 50.0))
        self.assertEqual(g[("sonnet", "off")]["accepted"], 0)


class OwnerP5(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="v4-p5-")
        r = self.root
        os.makedirs(os.path.join(r, "apps/sharwa-saas/documents/migrations"))
        os.makedirs(os.path.join(r, ".claude/logs"))
        self.g("init", "-q", "-b", "027-x")
        open(os.path.join(r, ".git/info/exclude"), "a").write("/HANDOFF.md\n/.claude/\n")
        open(os.path.join(r, "a.txt"), "w").write("1\n")
        self.g("add", "-A"); self.g("commit", "-q", "-m", "base")
        base = self.g("rev-parse", "--short=8", "HEAD")
        self.g("tag", "-a", "rp/027-08-t-before", "-m", "b")
        open(os.path.join(r, "apps/sharwa-saas/documents/migrations/0004_x.py"), "w").write("from django.db import migrations\n")
        self.g("add", "-A"); self.g("commit", "-q", "-m", "mig")
        h = (f"# HANDOFF — 027-x · المهمة 8: t\n\nSTATUS: READY_FOR_REVIEW\nالجولة: 1 · الفرع: `027-x` · القاعدة: `{base}`\n"
             "الوسمان: `rp/027-08-t-before` / `rp/027-08-t-after`\n\n## 3. تقرير المنفّذ\n\nSTOP-POINT: P-5 — قبل migrate_schemas.\n\n"
             "## 4. المراجعة\n\n## 5. السجل\n\n| الوقت | من | الانتقال | ملاحظة |\n|---|---|---|---|\n")
        open(os.path.join(r, "HANDOFF.md"), "wb").write(h.replace("\n", "\r\n").encode("utf-8"))
        server.save_projects([{"id": "p5", "name": "t", "path": r, "defaults": dict(server.DEFAULT_SETTINGS)}])

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def g(self, *a):
        return subprocess.run(["git", *a], cwd=self.root, capture_output=True, text=True, env=ENV, check=True).stdout.strip()

    def test_files_then_approve(self):
        f = server.p5_files("p5")
        self.assertTrue(f["stop_point_migration"], f)
        self.assertEqual([x["key"] for x in f["files"]], ["documents/0004"])
        res = server.p5_approve("p5", server.P5In(resume=False))
        self.assertIn("P5-APPROVED-BY-OWNER: documents/0004@" + f["files"][0]["sha12"], res["applied"]["line"])
        text = open(os.path.join(self.root, "HANDOFF.md"), encoding="utf-8").read()
        self.assertNotIn("STOP-POINT: P-5", text)
        self.assertTrue(os.path.exists(res["backup"]))
        rec = json.loads(open(os.path.join(self.root, ".claude/logs/decisions.jsonl"), encoding="utf-8").readline())
        self.assertEqual((rec["by"], rec["kind"], rec["sensitive"]), ("owner", "P5", True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
