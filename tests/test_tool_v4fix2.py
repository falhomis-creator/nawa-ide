#!/usr/bin/env python3
"""v4-fix2 tests for bin/handoff_tool.py — run with:  python3 -m unittest -v tests.test_tool_v4fix2  (from ~/claude-hub)

valid_repo_path (one check for verdict-check, apply-decision and gate 5) · glob_rx keeps a leading dot · DEFERRED-OWNER
only at the start of a line, without the closing backtick, once per (task, id) in the final report. Temporary folders
only; nothing inside /mnt/c/sharwa-platform is touched.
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
_spec = importlib.util.spec_from_file_location("handoff_tool_fix2", TOOL)
ht = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ht)
RL_FALSE = {k: False for k in ("push_force_history", "sharwa_db", "regression_bypass", "test_removed_or_skipped",
                               "baseline_lowered", "live_calls", "protected_paths")}
ROUTE = "apps/sharwa-front/src/app/api/bff/ai-actions/[...path]/route.ts"
# the two §3 lines of HANDOFF.md (task 9 of 028) behind .claude/logs/20261129-125030_deferred.jsonl
LINE1 = "- `DEFERRED-OWNER: P-6 — فحص MCP Inspector اليدوي (T093)`"
LINE2 = "- `DEFERRED-OWNER: P-6 — فحص MCP Inspector اليدوي (T093)` (الخطوات في `task-9.md` §3)."
# the two records of .claude/logs/20261129-125030_deferred.jsonl, verbatim
JSONL = (
    '{"run_id": "20261129-125030", "task_key": "# HANDOFF — 028-sharwa-remote-mcp · المهمة 9: مهايئ الأدوات (T082–T096) — مسودة تنتظر E-028.9", "task_no": 9, "id": "P-6", "text": "فحص MCP Inspector اليدوي (T093)`", "ts": "2026-11-29T13:36:23+03:00"}\n'
    '{"run_id": "20261129-125030", "task_key": "# HANDOFF — 028-sharwa-remote-mcp · المهمة 9: مهايئ الأدوات (T082–T096) — مسودة تنتظر E-028.9", "task_no": 9, "id": "P-6", "text": "فحص MCP Inspector اليدوي (T093)` (الخطوات في `task-9.md` §3).", "ts": "2026-11-29T13:36:23+03:00"}\n'
)
TEXT = "فحص MCP Inspector اليدوي (T093)"


class RepoPath(unittest.TestCase):
    def test_accepted(self):
        for p in ("apps/x/[...path]/route.ts", "apps/x/[[...slug]]/page.tsx", "apps/x/(shell)/x.tsx", "%5Fd/x", ROUTE,
                  ".claude/IMPLEMENTER_PLAYBOOK.md", "a/b.c/d...e", "apps/x/"):
            self.assertTrue(ht.valid_repo_path(p), p)

    def test_refused(self):
        for p in ("../x", "a/../b", "/abs", "C:\\x", "C:/x", "a/./b", "./x", "a/..", ".", "..", "a\\b", "", "  ", "a\nb",
                  "a\x00b", None, 3):
            self.assertFalse(ht.valid_repo_path(p), repr(p))

    def test_glob_rx_keeps_the_leading_dot(self):
        self.assertTrue(ht.glob_rx(".claude/IMPLEMENTER_PLAYBOOK.md").match(".claude/IMPLEMENTER_PLAYBOOK.md"))
        self.assertIsNone(ht.glob_rx(".claude/IMPLEMENTER_PLAYBOOK.md").match("claude/IMPLEMENTER_PLAYBOOK.md"))
        self.assertTrue(ht.glob_rx("./src/a.py").match("src/a.py"))
        self.assertTrue(ht.glob_rx("././src/a.py").match("src/a.py"))
        self.assertTrue(ht.glob_rx("`.claude/x`").match(".claude/x"))

    def test_glob_rx_brackets_are_literal(self):
        rx = ht.glob_rx("apps/x/[...path]/route.ts")
        self.assertTrue(rx.match("apps/x/[...path]/route.ts"))
        self.assertIsNone(rx.match("apps/x/p/route.ts"))
        self.assertIsNone(rx.match("apps/x/[abcpath]/route.ts"))


class VerdictAndApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fix2-")
        os.makedirs(os.path.join(self.tmp, "src"))
        open(os.path.join(self.tmp, "src", "a.py"), "w").close()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vc(self, scope):
        d = {"id": "X-8.1", "level": 2, "class": "critical", "verdict": "APPROVE", "decision_ar": "قرار", "rationale_ar": "مبرر",
             "evidence": [{"file": "src/a.py", "loc": "1"}], "constraints": ["قيد"], "set_base": None, "sensitive": False,
             "red_lines": dict(RL_FALSE), "scope_added": scope}
        p = os.path.join(self.tmp, "v.txt")
        open(p, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False))
        out = subprocess.run([sys.executable, "-I", TOOL, "--repo", self.tmp, "verdict-check", "--verdict", p, "--id", "X-8.1",
                              "--delegate", "--autonomous", "--level", "2"], capture_output=True, text=True)
        return json.loads(out.stdout)

    def test_verdict_check_accepts_next_routes(self):
        d = self.vc([ROUTE, "apps/x/[[...slug]]/page.tsx", "apps/x/(shell)/x.tsx"])
        self.assertTrue(d["approve"], d.get("problems"))

    def test_verdict_check_refuses_escapes(self):
        for bad in ("../x", "a/../b", "/abs", "C:\\x", "a/./b"):
            d = self.vc(["src/ok.py", bad])
            self.assertFalse(d["approve"], bad)
            self.assertIn("scope_added must be a list of repo-relative paths", d["problems"], bad)

    def test_added_scope_reader_skips_invalid_lines(self):
        h = os.path.join(self.tmp, "HANDOFF.md")
        open(h, "w", encoding="utf-8").write("# HANDOFF — 027-x · المهمة 8: م\n\nSTATUS: READY_FOR_CODE\n\n"
                                             f"> **النطاق المضاف:** `{ROUTE}`\n> **النطاق المضاف:** `../etc/passwd`\n")
        self.assertEqual(ht.handoff_added_scope(ht.Doc(h)), [ROUTE])


class DeferredOwner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fix2-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def m(self, line):
        m = ht.DEFERRED_RE.match(line)
        return (m.group(2), ht.deferred_text(m)) if m else None

    def test_the_two_literal_lines_give_one_text(self):
        self.assertEqual(self.m(LINE1), ("P-6", TEXT))
        self.assertEqual(self.m(LINE2), ("P-6", TEXT))

    def test_start_of_line_only(self):
        self.assertIsNone(self.m("ويُكتب في التقرير سطر `DEFERRED-OWNER: P-6 — فحص MCP Inspector اليدوي (T093)`، ويُعلَّم"))
        self.assertIsNone(self.m("نص `DEFERRED-OWNER: P-6 — x`"))
        self.assertEqual(self.m("DEFERRED-OWNER: DO-8.1 — نشر"), ("DO-8.1", "نشر"))
        self.assertEqual(self.m("> **DEFERRED-OWNER:** DO-8.2 — نشر**"), ("DO-8.2", "نشر"))
        self.assertEqual(self.m("3. DEFERRED-OWNER: DO-8.3 — نشر`"), ("DO-8.3", "نشر"))
        self.assertEqual(self.m("  * `DEFERRED-OWNER: DO-8.4 — نشر` تعليق"), ("DO-8.4", "نشر"))

    def test_markers_on_a_handoff(self):
        h = os.path.join(self.tmp, "HANDOFF.md")
        open(h, "w", encoding="utf-8").write("# HANDOFF — 028-x · المهمة 9: م\n\nSTATUS: READY_FOR_REVIEW\n\n## 3. تقرير المنفّذ (Claude Code)\n\n"
                                             + LINE1 + "\n" + LINE2 + "\nسطر `DEFERRED-OWNER: P-7 — مقتبس` داخل نص\n\n## 4. المراجعة\n")
        d = ht.Doc(h)
        d.read()
        got = [(x["id"], x["text"]) for x in d.markers(3)["deferred_owner"]]
        self.assertEqual(got, [("P-6", TEXT), ("P-6", TEXT)])

    def test_report_once_per_task_and_id(self):
        j = os.path.join(self.tmp, "deferred.jsonl")
        open(j, "w", encoding="utf-8").write(JSONL)
        dl = os.path.join(self.tmp, "decisions.jsonl")
        open(dl, "w").close()
        out = os.path.join(self.tmp, "summary.md")
        p = subprocess.run([sys.executable, "-I", TOOL, "--repo", self.tmp, "run-report", "--run-id", "20261129-125030",
                            "--decisions-log", dl, "--deferred", j, "--out", out], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        body = open(out, encoding="utf-8").read()
        sec = body.split("## بنود DEFERRED-OWNER", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(sec.count("`P-6`"), 1, sec)
        self.assertIn(f"`P-6` (المهمة 9): {TEXT}\n", sec + "\n")   # the old record's trailing backtick is gone
        # a second id of the same task, and the same id in another task, stay
        open(j, "a", encoding="utf-8").write(json.dumps({"run_id": "20261129-125030", "task_key": "k10", "task_no": 10, "id": "P-6", "text": "x"}, ensure_ascii=False) + "\n"
                                             + json.dumps({"run_id": "20261129-125030", "task_key": JSONL.split('"task_key": "')[1].split('"')[0], "task_no": 9, "id": "P-7", "text": "y"}, ensure_ascii=False) + "\n")
        out = os.path.join(self.tmp, "summary2.md")   # run-report appends to --out
        subprocess.run([sys.executable, "-I", TOOL, "--repo", self.tmp, "run-report", "--run-id", "20261129-125030",
                        "--decisions-log", dl, "--deferred", j, "--out", out], capture_output=True, text=True, check=True)
        sec = open(out, encoding="utf-8").read().split("## بنود DEFERRED-OWNER", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(sec.count("`P-6`"), 2, sec)
        self.assertEqual(sec.count("`P-7`"), 1, sec)


if __name__ == "__main__":
    unittest.main()
