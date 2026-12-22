#!/usr/bin/env python3
"""v4-fix3 tests for bin/handoff_tool.py — run with:  python3 -m unittest -v tests.test_tool_v4fix3  (from ~/claude-hub)

stream-session (session id, the context of the last call, cache tokens, tool calls) · journal-check (sections, cap, the
time of the last acceptance) · spec-map on a temporary git repo with a Python and a TSX file (no model) · brief --role
arbiter (≤ 250 lines, the decision block) · post-close-check (restore-points / tasks.md only) · regression-check
--include-exec (the implementer's regression, zero failures, docs-only commits after it). Temporary folders only.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("HANDOFF_TOOL", os.path.join(os.path.dirname(HERE), "bin", "handoff_tool.py"))
SPEC = "027-x"
SECTIONS = ["## 1. ما بُني", "## 2. أنماط ثابتة في هذه المواصفة", "## 3. قرارات حية وأثرها على المهام القادمة",
            "## 4. فخاخ خاصة بالمواصفة", "## 5. ما تحتاجه المهمة التالية"]
HANDOFF = """# HANDOFF — 027-x · المهمة 8: مهمة وهمية (T060)\r
\r
STATUS: READY_FOR_REVIEW\r
MIGRATION: none\r
الجولة: 1 · الفرع: `027-x` · القاعدة: `{base}`\r
الوسمان: `rp/027-08-fake-before` / `rp/027-08-fake-after`\r
\r
## 1. المهمة\r
\r
نفّذ T060.\r
\r
## 3. تقرير المنفّذ\r
\r
BLOCKED: سؤال\r
OWNER-DECISION: X-8.1 — هل نعدّل السطر 10؟\r
- ما وجدته: الدليل\r
- الموصى به: (أ)\r
\r
## 4. المراجعة\r
\r
## 5. السجل\r
"""


def tool(repo, *args, env=None):
    e = dict(os.environ, **(env or {}))
    p = subprocess.run([sys.executable, "-I", TOOL, "--repo", repo, "--git", "git", *args], capture_output=True, text=True, env=e)
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise AssertionError(f"no JSON (exit {p.returncode}): {p.stdout!r} {p.stderr!r}")


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="fix3-")
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(self.repo, ".claude", "logs"))
        os.makedirs(os.path.join(self.repo, "apps", "sharwa-front", "specs", SPEC, "baseline"))
        git(self.repo, "init", "-q", "-b", SPEC)
        self.write("README.md", "x\n")
        self.write(f"apps/sharwa-front/specs/{SPEC}/tasks.md", "# tasks\n## المهمة 8 — x\n- [ ] T060\n")
        self.write("restore-points.md", "| rows |\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "base")
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as fh:
            fh.write("/HANDOFF.md\n/.claude/\n")
        self.head = self.rev()
        self.write("HANDOFF.md", HANDOFF.format(base=self.head[:8]))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def write(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return p

    def rev(self):
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()

    def commit(self, rel, text, msg="c"):
        self.write(rel, text)
        git(self.repo, "add", rel)
        git(self.repo, "commit", "-q", "-m", msg)


class StreamSession(Base):
    def test_session_context_cache_tools(self):
        jl = self.write("s.jsonl", "\n".join(json.dumps(e) for e in [
            {"type": "system", "subtype": "init", "session_id": "abc-1"},
            {"type": "assistant", "session_id": "abc-1", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}],
                                                                     "usage": {"input_tokens": 5, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 10, "output_tokens": 20}}},
            {"type": "assistant", "session_id": "abc-1", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}, {"type": "text", "text": "x"}],
                                                                     "usage": {"input_tokens": 2, "cache_read_input_tokens": 299817, "cache_creation_input_tokens": 307, "output_tokens": 854}}},
            {"type": "result", "session_id": "abc-1", "total_cost_usd": 8.43, "usage": {"input_tokens": 196, "cache_read_input_tokens": 20773467,
                                                                                         "cache_creation_input_tokens": 288403, "output_tokens": 98707}}]) + "\n")
        r = tool(self.repo, "stream-session", "--jsonl", jl)
        self.assertEqual(r["session_id"], "abc-1")
        self.assertEqual(r["context_tokens"], 2 + 299817 + 307 + 854)      # the last API call, not the cumulative usage
        self.assertEqual(r["cache_read_tokens"], 20773467)
        self.assertEqual(r["cache_creation_tokens"], 288403)
        self.assertEqual(r["tool_calls"], 2)
        self.assertTrue(r["result_seen"])

    def test_failed_resume_has_no_session(self):
        jl = self.write("e.jsonl", "")
        r = tool(self.repo, "stream-session", "--jsonl", jl)
        self.assertEqual(r["session_id"], "")
        self.assertFalse(r["result_seen"])


class Journal(Base):
    def journal(self, sections=SECTIONS, extra=0):
        body = [f"# دفتر {SPEC}", ""]
        for s in sections:
            body += [s, "- سطر"]
        body += [f"- حشو {i}" for i in range(extra)]
        return self.write(f".claude/logs/{SPEC}_journal.md", "\n".join(body) + "\n")

    def test_ok(self):
        self.journal()
        r = tool(self.repo, "journal-check", "--spec", SPEC, "--since", str(time.time() - 60))
        self.assertTrue(r["ok"], r)

    def test_missing(self):
        r = tool(self.repo, "journal-check", "--spec", SPEC)
        self.assertFalse(r["ok"])
        self.assertFalse(r["exists"])

    def test_section_missing(self):
        self.journal(SECTIONS[:1] + SECTIONS[2:])
        r = tool(self.repo, "journal-check", "--spec", SPEC)
        self.assertFalse(r["ok"])
        self.assertEqual(r["missing"], ["أنماط ثابتة في هذه المواصفة"])

    def test_order(self):
        self.journal([SECTIONS[1], SECTIONS[0]] + SECTIONS[2:])
        self.assertFalse(tool(self.repo, "journal-check", "--spec", SPEC)["ok"])

    def test_over_cap(self):
        self.journal(extra=150)
        r = tool(self.repo, "journal-check", "--spec", SPEC)
        self.assertFalse(r["ok"])
        self.assertIn("السقف 150", " ".join(r["problems"]))

    def test_not_rewritten_after_acceptance(self):
        p = self.journal()
        os.utime(p, (time.time() - 3600, time.time() - 3600))
        r = tool(self.repo, "journal-check", "--spec", SPEC, "--since", str(time.time() - 60))
        self.assertFalse(r["ok"])
        self.assertIn("لم يُعَد كتابته", " ".join(r["problems"]))


class SpecMap(Base):
    def test_python_and_tsx_names(self):
        git(self.repo, "tag", "-a", "rp/027-07-x-before", "-m", "b")
        self.commit("apps/sharwa-saas/mcp/tools.py",
                    "import os\n\nclass Registry:\n    def inner(self):\n        pass\n\nclass _Hidden:\n    pass\n\n"
                    "def build_tools(x):\n    return x\n\nasync def fetch():\n    pass\n\ndef _private():\n    pass\n")
        git(self.repo, "tag", "-a", "rp/027-07-x-after", "-m", "a")
        git(self.repo, "tag", "-a", "rp/027-08-y-before", "-m", "b")
        self.commit("apps/sharwa-front/src/app/(shell)/mcp/page.tsx",
                    "export default function McpPage() { return null }\nexport const toolLabel = 'x'\n"
                    "export interface ToolRow { id: string }\nexport type Mode = 'a'\nconst local = 1\nexport { local as aliasName }\n")
        bin_dir = os.path.join(self.d, "nomodel")
        os.makedirs(bin_dir)
        with open(os.path.join(bin_dir, "claude"), "w") as fh:        # any model call would leave this marker
            fh.write(f"#!/bin/sh\ntouch {self.d}/MODEL-CALLED\n")
        os.chmod(os.path.join(bin_dir, "claude"), 0o755)
        r = tool(self.repo, "--handoff", os.path.join(self.repo, "HANDOFF.md"), "spec-map", "--spec", SPEC,
                 env={"PATH": bin_dir + os.pathsep + os.environ["PATH"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["model_calls"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.d, "MODEL-CALLED")))
        text = open(r["path"], encoding="utf-8").read()
        self.assertIn("منذ `rp/027-07-x-before`", text)
        self.assertIn("class Registry", text)
        self.assertIn("build_tools()", text)
        self.assertIn("fetch()", text)
        self.assertNotIn("_Hidden", text)
        self.assertNotIn("_private", text)
        self.assertNotIn("inner", text)
        for name in ("McpPage", "toolLabel", "ToolRow", "Mode", "aliasName"):
            self.assertIn(name, text)
        self.assertIn("`rp/027-07-x-after`", text)
        self.assertEqual(r["files"], 2)
        self.assertLessEqual(r["lines"], 200)

    def test_no_before_tag(self):
        r = tool(self.repo, "spec-map", "--spec", SPEC)
        self.assertTrue(r["ok"])
        self.assertEqual(r["files"], 0)


class Brief(Base):
    def test_brief(self):
        rules = self.write("rules.txt", "Red lines — no decision …\nأوضاع الحكم: APPROVE · DIRECT · DENY\n")
        self.write(f".claude/logs/{SPEC}_decisions.md", "# x\n\n| المعرّف | الصنف |\n|---|---|\n| `E-1` | c |\n")
        self.write(f".claude/logs/{SPEC}_journal.md", "# j\n## 1. ما بُني\n- a\n")
        r = tool(self.repo, "brief", "--role", "arbiter", "--id", "X-8.1", "--run-id", "R1", "--rules-file", rules,
                 "--out", os.path.join(self.repo, ".claude", "logs", "R1_brief_arbiter.md"))
        self.assertTrue(r["ok"], r)
        text = open(r["path"], encoding="utf-8").read()
        self.assertLessEqual(len(text.rstrip("\n").split("\n")), 250)
        for needle in ("Red lines", "`E-1`", "## 1. ما بُني", "STATUS: READY_FOR_REVIEW", "OWNER-DECISION: X-8.1", "- الموصى به: (أ)", "نفّذ T060"):
            self.assertIn(needle, text)

    def test_cap(self):
        self.write(f".claude/logs/{SPEC}_journal.md", "\n".join(f"- {i}" for i in range(400)) + "\n")
        r = tool(self.repo, "brief", "--role", "arbiter", "--id", "X-8.1", "--cap", "250")
        self.assertLessEqual(r["lines"], 250)

    def test_role(self):
        r = tool(self.repo, "brief", "--role", "exec")
        self.assertIn("error", r)


class PostClose(Base):
    def test_restore_points_only(self):
        self.commit("restore-points.md", "| rows |\n| t8 |\n")
        self.commit(f"apps/sharwa-front/specs/{SPEC}/tasks.md", "# tasks\n## المهمة 8 — x\n- [x] T060\n")
        r = tool(self.repo, "post-close-check", "--since", self.head, "--spec", SPEC)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["commits"], 2)

    def test_code_after_gate(self):
        self.commit("restore-points.md", "| rows |\n| t8 |\n")
        self.commit("src/a.py", "x = 1\n")
        r = tool(self.repo, "post-close-check", "--since", self.head, "--spec", SPEC)
        self.assertFalse(r["ok"])
        self.assertEqual(r["offending"], ["src/a.py"])


class ReuseExec(Base):
    def companion(self, role, head, rows, done=True, pid=1):
        out = os.path.join(self.d, f"r027t8-{role}")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "summary.tsv"), "w", newline="") as fh:
            fh.write("label\tstatus\tseconds\tran\tresult\r\n" + "".join(rows) + ("DONE\r\n" if done else ""))
        os.makedirs(os.path.join(self.repo, ".claude", "logs", "regression"), exist_ok=True)
        with open(os.path.join(self.repo, ".claude", "logs", "regression", f"{SPEC}-t8-{role}.json"), "w") as fh:
            json.dump({"spec": SPEC, "task": 8, "role": role, "outdir": out, "pid": pid, "flags": "-ToolsOff -OutDir x",
                       "launched_epoch": 1, "head": head}, fh)
        return out

    def check(self, *extra):
        alive = os.path.join(self.d, "alive")
        open(alive, "w").close()
        return tool(self.repo, "--handoff", os.path.join(self.repo, "HANDOFF.md"), "regression-check", "--role", "review", *extra,
                    env={"HANDOFF_TASKLIST": os.path.join(HERE, "fake_tasklist.sh"), "FAKE_ALIVE": alive})

    def test_exec_reused_with_include_exec_only(self):
        self.companion("exec", self.rev(), ["a.b\texit=0\t2\tRan 5 tests in 0.5s\tOK\r\n"])
        time.sleep(1.1)
        os.utime(os.path.join(self.d, "r027t8-exec", "summary.tsv"))
        self.assertFalse(self.check()["reuse"])                       # the v3 rule: only the reviewer's own regression
        r = self.check("--include-exec", "1")
        self.assertTrue(r["reuse"], r)
        self.assertEqual(r["source"], "exec")

    def test_failures_refused(self):
        self.companion("exec", self.rev(), ["a.b\texit=1\t2\tRan 5 tests in 0.5s\tFAILED (failures=1)\r\n"])
        r = self.check("--include-exec", "1")
        self.assertFalse(r["reuse"])
        self.assertFalse(r["exec_check"]["conditions"]["no_failures"]["ok"])

    def test_timeout_refused(self):
        self.companion("exec", self.rev(), ["a.b\tTIMEOUT\t600\t\t\r\n"])
        self.assertFalse(self.check("--include-exec", "1")["reuse"])

    def test_head_changed_by_code(self):
        h = self.rev()
        self.commit("src/a.py", "x = 1\n")
        self.companion("exec", h, ["a.b\texit=0\t2\tRan 5 tests in 0.5s\tOK\r\n"])
        r = self.check("--include-exec", "1")
        self.assertFalse(r["reuse"])
        self.assertFalse(r["exec_check"]["conditions"]["head"]["ok"])

    def test_head_changed_by_docs_only(self):
        h = self.rev()
        out = self.companion("exec", h, ["a.b\texit=0\t2\tRan 5 tests in 0.5s\tOK\r\n"])
        time.sleep(1.1)
        os.utime(os.path.join(out, "summary.tsv"))
        self.commit(f"apps/sharwa-front/specs/{SPEC}/baseline/task-8.md", "# t8\n")
        r = self.check("--include-exec", "1")
        self.assertTrue(r["reuse"], r)
        self.assertIn("توثيق فقط", r["conditions"]["head"]["reason"])


if __name__ == "__main__":
    unittest.main()
