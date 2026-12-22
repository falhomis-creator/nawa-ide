#!/usr/bin/env python3
"""اختبارات حزمة agent/ (محرك الوكيل) — offline ومستقلة: مشروع مؤقت، وكائن Job وهمي، ومسجِّل بدل تنفيذ الأوامر:
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_agent
لا يُستورد chat_module ولا server هنا (الحزمة تعمل بدونهما)، ولا يُنفَّذ أي أمر طرفية: ProjectTools.run_command مستبدلة بمسجِّل."""
import ast
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HUB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HUB not in sys.path:
    sys.path.insert(0, HUB)
import project_tools as ptools  # noqa: E402
from agent import anthropic_loop, approvals, cli_gate, executor, loop  # noqa: E402

SECRET = "SECRET_TOKEN_123"


class FakeJob:
    """ما تحتاجه agent/ من كائن الدور (chat_module.Job) لا أكثر."""

    def __init__(self, perm: str, root: str):
        self.cancel, self.rounds, self.env = False, 0, "wsl"
        self.tools, self.perm, self.tools_root = perm != "off", perm, root
        self.events, self.blocks, self.tool_calls, self.approvals = [], [], [], {}
        self.cli_tools, self.cli_cwd, self.cli_calls = None, None, {}

    def emit(self, ev: dict) -> None:
        ev["i"] = len(self.events)
        self.events.append(ev)

    def on_tool_result(self, item: dict) -> None:
        self.blocks.append({"type": "tool_result", "tool_use_id": item.get("tool_use_id"), "content": item.get("content"),
                            "is_error": bool(item.get("is_error"))})


class FakeBadRequest(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.status_code, self.message = 400, message


def make_project(base: Path) -> Path:
    """مشروع صغير بلا git: ملفات عادية، وسرّ في ‎.env‎، وملف خارج الجذر."""
    p = base / "proj"
    (p / "src").mkdir(parents=True)
    (p / ".git").mkdir()
    (p / "src" / "app.py").write_text("print('hi')\n")
    (p / "README.md").write_text("# مشروع\n")
    (p / ".env").write_text(f"API_KEY={SECRET}\n")
    (base / "outside.txt").write_text(f"outside {SECRET}\n")
    return p


def imported_names(path, package: str) -> set:
    """الأسماء التي يستوردها ملف من حزمة (بأسمائها المحلية)."""
    out = set()
    for n in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.level == 0 and (n.module or "").split(".")[0] == package:
            out.update(a.asname or a.name for a in n.names)
    return out


def imports_of(path: str) -> set:
    """أسماء الوحدات العليا التي يستوردها ملف (بما فيها الاستيراد داخل الدوال)."""
    out = set()
    for n in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            out.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.add(n.module.split(".")[0])
    return out


class Boundaries(unittest.TestCase):
    """G-02 و G-03: اتجاه الاعتماد وحجم chat_module.py."""

    def test_dependency_direction(self):
        files = sorted(Path(HUB, "agent").glob("*.py"))
        self.assertGreaterEqual(len(files), 6)
        for f in files:
            self.assertFalse(imports_of(f) & {"chat_module", "server", "archive_module"}, f.name)
        for f in sorted(Path(HUB, "providers").glob("*.py")):
            self.assertNotIn("agent", imports_of(f), f.name)
        self.assertNotIn("agent", imports_of(Path(HUB, "project_tools.py")))

    def test_old_loop_module_is_gone_and_names_stay_importable(self):
        self.assertFalse(Path(HUB, "providers", "agent.py").exists())
        self.assertIsNone(importlib.util.find_spec("providers.agent"))
        self.assertTrue(callable(loop.run_turn) and callable(anthropic_loop.run_turn))
        # الأسماء التي تستعملها الاختبارات والواجهة من chat_module تبقى مستوردة فيه من agent/ (بلا تعريف ثانٍ)
        names = imported_names(Path(HUB, "chat_module.py"), "agent")
        self.assertLessEqual({"approvals", "executor", "loop", "anthropic_loop", "cli_gate", "APPROVAL_REJECTED", "APPROVAL_TIMEOUT_S",
                              "FALLBACK_MODELS", "FALLBACK_BETA", "prefix_hash", "prefix_head", "strip_thinking", "EXEC_ALLOWED"}, names)
        for name in ("APPROVAL_REJECTED", "APPROVAL_TIMEOUT_S", "APPROVAL_TIMEOUT_MSG"):
            self.assertTrue(hasattr(approvals, name), name)

    def test_chat_module_size_budget(self):
        n = len(Path(HUB, "chat_module.py").read_text(encoding="utf-8").splitlines())
        self.assertLessEqual(n, 2600, "chat_module.py كبر: المنطق الجديد مكانه agent/")


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="agent-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.proj = make_project(self.dir)
        self.ran = []                           # الأوامر التي كانت ستُنفَّذ

        def record(tools, command, timeout):
            self.ran.append(command)
            return "exit 0", False, "exit 0"
        p = mock.patch.object(ptools.ProjectTools, "run_command", record)
        p.start()
        self.addCleanup(p.stop)

    def job(self, perm="read"):
        return FakeJob(perm, str(self.proj))

    def tools(self, job):
        return executor.project_tools(job, {"api_tools_root": str(self.proj), "api_cmd_timeout": 60})

    @staticmethod
    def call(name, cid="c1", **inp):
        return {"type": "tool_use", "id": cid, "name": name, "input": inp}

    def decide_when_asked(self, job, decision):
        """يحسم أول طلب موافقة يظهر على الدور، من خيط آخر كما تفعل الصفحة."""
        seen = {}

        def run():
            t0 = time.time()
            while time.time() - t0 < 5:
                ev = [e for e in job.events if e["type"] == "tool_approval_required"]
                if ev and job.approvals:
                    seen.update(ev[-1])
                    approvals.decide(job, {"approval_id": ev[-1]["approval_id"], "decision": decision})
                    return
                time.sleep(0.01)
        t = threading.Thread(target=run)
        t.start()
        self.addCleanup(t.join, 5)
        return seen


class Executor(Base):
    def test_notes_describe_the_permission(self):
        _, note = self.tools(self.job("read"))
        self.assertIn("أدوات قراءة فقط", note)
        self.assertNotIn("write_file", note)
        _, note = self.tools(self.job("ask"))
        self.assertIn("write_file", note)
        self.assertIn(executor.TOOLS_MODE["ask"], note)
        self.assertIn(executor.TOOLS_MODE["auto"], self.tools(self.job("auto"))[1])

    def test_read_calls_go_through_project_tools_guards(self):
        job = self.job("read")
        tools, _ = self.tools(job)
        calls = [self.call("read_file", "c1", path="README.md"), self.call("read_file", "c2", path=".env"),
                 self.call("read_file", "c3", path="../outside.txt"), self.call("no_such_tool", "c4"), self.call("read_file", "c5", path=5),
                 {"type": "tool_use", "id": "c6", "name": "read_file", "input": {}, "input_error": '{"path": "REA'}]
        results, limit = executor.exec_tool_calls(job, tools, calls, 15, 30)
        self.assertFalse(limit)
        self.assertEqual([r["is_error"] for r in results], [False, True, True, True, True, True])
        self.assertEqual([r["tool_use_id"] for r in results], ["c1", "c2", "c3", "c4", "c5", "c6"])
        self.assertNotIn(SECRET, str(results))
        self.assertEqual(len(job.tool_calls), 6)
        self.assertEqual([e["type"] for e in job.events].count("tool_start"), 5)        # وسائط مقطوعة لا تبدأ أداة أصلاً
        self.assertEqual([b["type"] for b in job.blocks], ["tool_result"] * 6)

    def test_write_tools_are_refused_below_ask(self):
        for perm in ("off", "read"):
            job = self.job(perm)
            tools, _ = self.tools(job)
            results, _ = executor.exec_tool_calls(job, tools, [self.call("write_file", path="x.txt", content="x"),
                                                               self.call("run_command", "c2", command="echo hi")], 15, 30)
            self.assertEqual([r["is_error"] for r in results], [True, True], perm)
        self.assertFalse((self.proj / "x.txt").exists())
        self.assertEqual(self.ran, [])

    def test_ask_waits_for_the_owner(self):
        for decision, applied in (("reject", False), ("approve", True)):
            (self.proj / "README.md").write_text("سطر جديد\n")
            job = self.job("ask")
            tools, _ = self.tools(job)
            seen = self.decide_when_asked(job, decision)
            results, _ = executor.exec_tool_calls(job, tools, [self.call("edit_file", path="README.md", old_text="جديد", new_text="معتمد")], 15, 30)
            self.assertIn("+سطر معتمد", seen["diff"])
            self.assertEqual(results[0]["is_error"], not applied)
            self.assertEqual((self.proj / "README.md").read_text(), "سطر معتمد\n" if applied else "سطر جديد\n")
            self.assertEqual(job.tool_calls[0]["approval"], "approved" if applied else "rejected")
            if not applied:
                self.assertEqual(results[0]["content"], approvals.APPROVAL_REJECTED)
            self.assertEqual(job.approvals, {})

    def test_approval_timeout_and_stop(self):
        job = self.job("ask")
        tools, _ = self.tools(job)
        results, _ = executor.exec_tool_calls(job, tools, [self.call("write_file", path="n.txt", content="x")], 15, 0.3)
        self.assertTrue(results[0]["is_error"])
        self.assertEqual(job.tool_calls[0]["approval"], "timeout")
        job = self.job("ask")
        threading.Timer(0.2, lambda: setattr(job, "cancel", True)).start()
        results, _ = executor.exec_tool_calls(job, tools, [self.call("write_file", path="n.txt", content="x")], 15, 30)
        self.assertEqual(job.tool_calls[0]["approval"], "cancelled")
        self.assertFalse((self.proj / "n.txt").exists())

    def test_auto_denies_dangerous_runs_normal_and_escalates_push(self):
        job = self.job("auto")
        tools, _ = self.tools(job)
        seen = self.decide_when_asked(job, "reject")
        results, _ = executor.exec_tool_calls(job, tools, [self.call("run_command", "c1", command="git push --force origin main"),
                                                           self.call("run_command", "c2", command="echo ok"),
                                                           self.call("run_command", "c3", command="git push origin main"),
                                                           self.call("write_file", "c4", path="auto.txt", content="x")], 15, 30)
        self.assertEqual([r["is_error"] for r in results], [True, False, True, False])
        self.assertEqual(self.ran, ["echo ok"])
        self.assertEqual((seen["command"], bool(seen["escalate"])), ("git push origin main", True))
        self.assertEqual([c.get("approval") for c in job.tool_calls], [None, "auto", "rejected", "auto"])
        self.assertTrue((self.proj / "auto.txt").exists())

    def test_round_cap_answers_without_running(self):
        job = self.job("auto")
        job.rounds = 2
        tools, _ = self.tools(job)
        results, limit = executor.exec_tool_calls(job, tools, [self.call("run_command", command="echo no")], 2, 30)
        self.assertTrue(limit)
        self.assertEqual(results[0]["content"], executor.TOOL_LIMIT_NOTE.format(n=2))
        self.assertEqual(self.ran, [])


class Approvals(Base):
    def test_decide_validates_the_request(self):
        job = self.job("ask")
        for body, status in (({"decision": "maybe"}, 400), ({"decision": "approve", "approval_id": "nope"}, 409), (None, 400)):
            with self.assertRaises(approvals.ApprovalError) as cx:
                approvals.decide(job, body)
            self.assertEqual(cx.exception.status, status)
        slot = {"event": threading.Event(), "decision": None}
        job.approvals["a1"] = slot
        self.assertEqual(approvals.decide(job, {"approval_id": "a1", "decision": "approve"}), {"ok": True, "decision": "approved"})
        self.assertTrue(slot["event"].is_set())
        with self.assertRaises(approvals.ApprovalError):                # حُسم مرة: لا يُحسم ثانية
            approvals.decide(job, {"approval_id": "a1", "decision": "reject"})

    def test_await_emits_request_and_resolution(self):
        job = self.job("ask")
        self.decide_when_asked(job, "approve")
        plan = {"name": "run_command", "command": "npm test", "target": "npm test", "env": "wsl", "cwd": str(self.proj), "timeout": 60}
        self.assertEqual(approvals.await_approval(job, "t1", plan, 30), "approved")
        types = [e["type"] for e in job.events]
        self.assertEqual([t for t in types if t.startswith("tool_approval")], ["tool_approval_required", "tool_approval_resolved"])
        req = next(e for e in job.events if e["type"] == "tool_approval_required")
        self.assertEqual((req["tool_use_id"], req["command"], req["permission"], req["root"]), ("t1", "npm test", "ask", str(self.proj)))


class CliGate(Base):
    def gate_job(self, perm):
        job = self.job(perm)
        job.cli_cwd = os.path.realpath(self.proj)
        job.cli_tools = ptools.ProjectTools(job.cli_cwd)
        return job

    def test_plan_applies_the_same_rules_as_api_tools(self):
        job = self.gate_job("auto")
        self.assertIn("أمر محظور", cli_gate.build_plan(job, "Bash", {"command": "git push --force origin main"})[1])
        plan, deny = cli_gate.build_plan(job, "Bash", {"command": "git push origin main", "timeout": 90000})
        self.assertEqual((deny, bool(plan["escalate"]), plan["timeout"]), (None, True, 90))
        for path in (".env", "../outside.txt", ".git/config"):
            self.assertIsNotNone(cli_gate.build_plan(job, "Write", {"file_path": str(self.proj / path), "content": "x"})[1], path)
        plan, deny = cli_gate.build_plan(job, "Edit", {"file_path": str(self.proj / "README.md"), "old_string": "# مشروع", "new_string": "# جديد"})
        self.assertIsNone(deny)
        self.assertIn("+# جديد", plan["diff"])
        self.assertIsNotNone(cli_gate.build_plan(job, "Read", {"file_path": "/etc/hosts"})[1])       # خارج الجذر في auto
        self.assertEqual(cli_gate.cli_target("Read", {"file_path": f"{job.cli_cwd}/src/app.py"}, job.cli_cwd), "src/app.py")

    def test_permission_levels(self):
        req = {"tool_name": "Bash", "input": {"command": "echo hi"}, "tool_use_id": "t"}
        self.assertEqual(cli_gate.permission(self.gate_job("read"), req, 30)["behavior"], "deny")
        self.assertEqual(cli_gate.permission(self.gate_job("auto"), req, 30), {"behavior": "allow", "updatedInput": {"command": "echo hi"}})
        job = self.gate_job("ask")
        self.decide_when_asked(job, "reject")
        self.assertEqual(cli_gate.permission(job, req, 30), {"behavior": "deny", "message": approvals.APPROVAL_REJECTED})
        job = self.gate_job("ask")
        self.assertIn("دقيقة", cli_gate.permission(job, req, 0.3)["message"])
        self.assertEqual(self.ran, [])                                    # الحارس يقرر فقط؛ التنفيذ عند claude


class AnthropicHelpers(unittest.TestCase):
    def test_prefix_hash_and_thinking_helpers(self):
        system, tool = [{"type": "text", "text": "S"}], {"name": "read_file", "input_schema": {}}
        head = anthropic_loop.prefix_head(system, [dict(tool, cache_control={"type": "ephemeral"})])
        msgs = [{"role": "user", "content": [{"type": "text", "text": "hi"}]},
                {"role": "assistant", "content": [{"type": "thinking", "thinking": "t", "signature": "s"}, {"type": "text", "text": "x"}]},
                {"role": "assistant", "content": [{"type": "redacted_thinking", "data": "d"}]}]
        h = anthropic_loop.prefix_hash(head, msgs)
        self.assertEqual((len(h), h), (24, anthropic_loop.prefix_hash(anthropic_loop.prefix_head(system, [tool]), msgs)))       # cache_control لا يغيّر البصمة
        self.assertNotEqual(h, anthropic_loop.prefix_hash(head, msgs[:1]))
        stripped = anthropic_loop.strip_thinking(msgs)
        self.assertEqual([m["role"] for m in stripped], ["user", "assistant"])
        self.assertEqual(stripped[1]["content"], [{"type": "text", "text": "x"}])
        err = FakeBadRequest("messages.1.content.0: Invalid `signature` in `thinking` block")
        self.assertTrue(anthropic_loop.is_thinking_signature_error(err))
        self.assertFalse(anthropic_loop.is_thinking_signature_error(ValueError("Invalid signature in thinking block")))
        total = {}
        anthropic_loop.add_usage(total, {"input_tokens": 3, "output_tokens": 2, "service_tier": "x"})
        anthropic_loop.add_usage(total, {"input_tokens": 1})
        anthropic_loop.add_usage(total, None)
        self.assertEqual(total, {"input_tokens": 4, "output_tokens": 2})


if __name__ == "__main__":
    unittest.main()
