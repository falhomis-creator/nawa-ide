#!/usr/bin/env python3
"""v3 tests for server.py, in-process (no port, no real data): run with the hub's venv —
    cd ~/claude-hub && CLAUDE_HUB_DATA=<tmp> .venv/bin/python -m unittest -v tests.test_server_v3
CLAUDE_HUB_DATA is set by the test itself to a temporary folder before server.py is imported, so the real
data/accounts-state.json and data/signals are never touched. Projects point at temporary fake repos only."""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
DATA = tempfile.mkdtemp(prefix="v3-hubdata-")
os.environ["CLAUDE_HUB_DATA"] = DATA
sys.path.insert(0, HUB)
import server  # noqa: E402

REAL_TASKS = "/mnt/c/sharwa-platform/apps/sharwa-front/specs/027-ai-actions-core/tasks.md"


def tearDownModule():
    shutil.rmtree(DATA, ignore_errors=True)


class ResumeNowEndpoint(unittest.TestCase):
    def test_data_dir_is_the_test_copy(self):
        self.assertEqual(str(server.ACCOUNTS_STATE), os.path.join(DATA, "accounts-state.json"))

    def test_resume_goes_through_accounts_resume(self):
        state = server.ACCOUNTS_STATE
        state.write_text(json.dumps({"accounts": {"acc-dummy": {"cooldown": {"opus": "2099-01-01T00:00:00+00:00",
                                                                             "sonnet": "2099-01-01T00:00:00+00:00"}},
                                                  "acc-other": {"cooldown": {"opus": "2099-01-01T00:00:00+00:00"}}}}))
        res = server.accounts_resume_now(server.ResumeIn(account="acc-dummy", model="opus"))
        self.assertTrue(res.get("ok"), res)
        self.assertEqual([c["account"] + "/" + c["model"] for c in res["cleared"]], ["acc-dummy/opus"])
        st = json.loads(state.read_text())
        self.assertNotIn("opus", st["accounts"]["acc-dummy"]["cooldown"])
        self.assertIn("sonnet", st["accounts"]["acc-dummy"]["cooldown"])
        self.assertIn("opus", st["accounts"]["acc-other"]["cooldown"])
        sig = json.loads((server.SIGNALS_DIR / "resume-now").read_text())
        self.assertEqual(sig["by"], "accounts-resume")            # written by the tool, not by the server
        # no body ⇒ everything
        res = server.accounts_resume_now(None)
        self.assertEqual(len(res["cleared"]), 2)

    def test_resume_rejects_bad_ids(self):
        for kw in ({"account": "../x"}, {"model": "a b"}):
            with self.assertRaises(server.HTTPException):
                server.accounts_resume_now(server.ResumeIn(**kw))

    def test_server_never_writes_state_or_signal(self):
        src = open(os.path.join(HUB, "server.py"), encoding="utf-8").read()
        self.assertNotIn('(SIGNALS_DIR / "resume-now").touch', src)
        self.assertNotIn("atomic_json(ACCOUNTS_STATE", src)


class TasksProgressEndpoint(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="v3-srvproj-")
        self.spec = os.path.join(self.root, "apps", "sharwa-front", "specs", "027-ai-actions-core")
        os.makedirs(self.spec)
        with open(os.path.join(self.root, "HANDOFF.md"), "wb") as fh:
            fh.write("# HANDOFF — 027-ai-actions-core · المهمة 8: المراجع المعتمة\r\n\r\nSTATUS: READY_FOR_CODE\r\n".encode())
        if os.path.isfile(REAL_TASKS):
            shutil.copyfile(REAL_TASKS, os.path.join(self.spec, "tasks.md"))
        else:
            with open(os.path.join(self.spec, "tasks.md"), "w", encoding="utf-8") as fh:
                fh.write("".join(f"## المهمة {n} — t{n}\n" for n in range(1, 8)) + "## المهمة 8 — المراجع\n"
                         + "".join(f"- [x] T0{60 + i} x\n" for i in range(8)) + "".join(f"## المهمة {n} — t\n" for n in range(9, 18)))
        server.save_projects([{"id": "t3", "name": "t", "path": self.root, "defaults": dict(server.DEFAULT_SETTINGS)}])
        server._progress_cache.clear()
        self._caches = (server.GIT_CACHE.get, server.TASKLIST_CACHE.get)
        server.GIT_CACHE.get = server.TASKLIST_CACHE.get = lambda key, wait: ({"files": [], "count": 0}, {"age_s": 0})

    def tearDown(self):
        server.GIT_CACHE.get, server.TASKLIST_CACHE.get = self._caches
        shutil.rmtree(self.root, ignore_errors=True)

    def test_endpoint_and_cache(self):
        d = server.project_tasks_progress("t3")
        self.assertTrue(d["available"], d)
        with open(os.path.join(self.spec, "tasks.md"), encoding="utf-8") as fh:      # a copy of a live file: its task count grows
            total = len(re.findall(r"^## المهمة \d+", fh.read(), re.M))
        self.assertEqual((d["items_done"], d["items_total"], d["task_number"], d["tasks_total"]), (8, 8, 8, total))
        self.assertFalse(d["cached"])
        self.assertTrue(server.project_tasks_progress("t3")["cached"])
        t = os.path.join(self.spec, "tasks.md")
        os.utime(t, (time.time() + 5, time.time() + 5))            # a new mtime ⇒ parsed again
        self.assertFalse(server.project_tasks_progress("t3")["cached"])

    def test_activity_carries_progress(self):
        a = server.project_activity("t3")
        self.assertIn("progress", a)
        self.assertEqual(a["progress"]["items_total"], 8)
        self.assertIn("latest_run", a)
        self.assertIn("pid_alive", a["state"])

    def test_never_500(self):
        os.unlink(os.path.join(self.spec, "tasks.md"))
        d = server.project_tasks_progress("t3")
        self.assertFalse(d["available"]); self.assertIn("tasks.md", d["reason"])
        server._progress_cache.clear()
        real = server.ht
        try:
            server.ht = lambda *a, **k: {"error": "timeout after 3s"}
            d = server.project_tasks_progress("t3")
            self.assertFalse(d["available"]); self.assertIn("انتهت المهلة", d["reason"])
            def boom(*a, **k):
                raise RuntimeError("x")
            server.ht = boom
            d = server.project_tasks_progress("t3")
            self.assertFalse(d["available"])
        finally:
            server.ht = real


if __name__ == "__main__":
    unittest.main(verbosity=2)
