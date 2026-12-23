#!/usr/bin/env python3
"""اختبارات حزمة agent/ (محرك الوكيل) — offline ومستقلة: مشروع مؤقت، وكائن Job وهمي، ومسجِّل بدل تنفيذ الأوامر:
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_agent
لا يُستورد chat_module ولا server هنا (الحزمة تعمل بدونهما)، ولا يُنفَّذ أي أمر طرفية: ProjectTools.run_command مستبدلة بمسجِّل."""
import ast
import atexit
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HUB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HUB not in sys.path:
    sys.path.insert(0, HUB)
import project_tools as ptools  # noqa: E402
from agent import anthropic_loop, approvals, checkpoints, cli_gate, executor, loop, modes  # noqa: E402

SECRET = "SECRET_TOKEN_123"


class FakeJob:
    """ما تحتاجه agent/ من كائن الدور (chat_module.Job) لا أكثر."""

    def __init__(self, perm: str, root: str):
        self.cancel, self.rounds, self.env = False, 0, "wsl"
        self.tools, self.perm, self.tools_root = perm != "off", perm, root
        self.events, self.blocks, self.tool_calls, self.approvals = [], [], [], {}
        self.cli_tools, self.cli_cwd, self.cli_calls = None, None, {}
        self.agent_mode = ""
        self.checkpoint = None
        self.conv, self.asst_mid, self.provider, self.account, self.model = "conv-1", "msg-1", "openai", "openai:x", "m"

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
                              "FALLBACK_MODELS", "FALLBACK_BETA", "prefix_hash", "prefix_head", "strip_thinking", "READ_TOOLS", "EXEC_TOOLS"}, names)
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


# ══ المهمة 2 — أوضاع الوكيل ══════════════════════════════════════════════════════════════════════════════
class Modes(Base):
    def test_resolve_narrows_and_never_raises_to_auto(self):
        table = {"": ("off", "read", "ask", "auto"), "ask": ("off", "read", "read", "read"), "plan": ("read", "read", "read", "read"),
                 "agent": ("ask", "ask", "ask", "auto"), "debug": ("ask", "ask", "ask", "auto")}
        for mode, want in table.items():
            got = tuple(modes.resolve(mode, p) for p in ptools.PERMISSIONS)
            self.assertEqual(got, want, mode)
            self.assertEqual(tuple(modes.resolve(mode, p) for p in got), got, mode)            # ثابتة عند إعادة التطبيق
            self.assertEqual([p for p, g in zip(ptools.PERMISSIONS, got) if g == "auto" and p != "auto"], [], mode)
        self.assertEqual(modes.MODES, ("ask", "plan", "agent", "debug"))

    def test_profiles_tools_notes_and_cli_flags(self):
        read, write = {"read_file", "list_dir", "grep_search", "git_readonly"}, {"write_file", "edit_file", "run_command"}
        for mode in ("ask", "plan"):
            self.assertEqual(set(modes.PROFILES[mode]["tools"]), read)
            self.assertFalse(any(modes.tool_allowed(mode, t) for t in write))
        for mode in ("agent", "debug"):
            self.assertEqual(set(modes.PROFILES[mode]["tools"]), read | write)
        self.assertTrue(all(modes.tool_allowed("", t) for t in read | write | {"anything"}))            # بلا وضع: لا قيد
        self.assertEqual([m for m in modes.MODES if modes.edit_needs_approval(m, "edit_file")], ["debug"])
        self.assertTrue(modes.edit_needs_approval("debug", "Write"))
        self.assertFalse(modes.edit_needs_approval("debug", "run_command") or modes.edit_needs_approval("debug", "Bash"))
        self.assertEqual((modes.system_note(""), modes.note_suffix("")), ("", ""))
        self.assertEqual(len({modes.system_note(m) for m in modes.MODES}), 4)
        self.assertEqual(modes.cli_flags("off"), ["--tools", ""])
        self.assertEqual(modes.cli_flags("read"), ["--tools", ",".join(modes.READ_TOOLS), "--allowed-tools", ",".join(modes.READ_TOOLS)])
        for perm in ("ask", "auto"):
            f = modes.cli_flags(perm)
            self.assertEqual((f[1].split(","), f[3], f[f.index("--permission-prompt-tool") + 1]), (list(modes.EXEC_TOOLS), "WebSearch,WebFetch", "stdio"))
            self.assertTrue(json.loads(f[f.index("--settings") + 1])["disableAllHooks"])
        d = modes.describe({"agent_mode": "plan"})
        self.assertEqual(([m["id"] for m in d["modes"]], d["default"], d["checkpoints"]), (list(modes.MODES), "plan", {"enabled": True, "keep": 100}))
        self.assertEqual(d["modes"][3]["permission"], {"floor": "ask", "ceiling": "auto", "edits": "approval"})

    def test_executor_refuses_tools_outside_the_mode(self):
        job = self.job("auto")                  # حتى لو وصلت صلاحية واسعة خطأً: ملف الوضع يمنع
        job.agent_mode = "plan"
        tools, _ = self.tools(job)
        results, _ = executor.exec_tool_calls(job, tools, [self.call("write_file", "c1", path="x.txt", content="x"),
                                                           self.call("run_command", "c2", command="echo no"),
                                                           self.call("read_file", "c3", path="README.md")], 15, 30)
        self.assertEqual([r["is_error"] for r in results], [True, True, False])
        self.assertIn("plan", results[0]["content"])
        self.assertFalse((self.proj / "x.txt").exists())
        self.assertEqual((self.ran, job.approvals), ([], {}))
        self.assertEqual([c["ok"] for c in job.tool_calls], [False, False, True])

    def test_debug_edits_always_ask_even_in_auto(self):
        job = self.job("auto")
        job.agent_mode = "debug"
        tools, _ = self.tools(job)
        seen = self.decide_when_asked(job, "approve")
        results, _ = executor.exec_tool_calls(job, tools, [self.call("run_command", "c1", command="echo repro"),
                                                           self.call("edit_file", "c2", path="README.md", old_text="# مشروع", new_text="# مصلَّح")], 15, 30)
        self.assertEqual([r["is_error"] for r in results], [False, False])
        self.assertEqual(self.ran, ["echo repro"])                                 # الأمر العادي نُفِّذ تلقائياً
        self.assertEqual([c["approval"] for c in job.tool_calls], ["auto", "approved"])
        self.assertEqual((seen["name"], (self.proj / "README.md").read_text()), ("edit_file", "# مصلَّح\n"))
        job = self.job("auto")                                                     # agent + auto: التعديل نفسه بلا بطاقة
        job.agent_mode = "agent"
        executor.exec_tool_calls(job, tools, [self.call("write_file", path="a.txt", content="x")], 15, 30)
        self.assertEqual(job.tool_calls[0]["approval"], "auto")

    def test_cli_gate_debug_rule(self):
        job = self.job("auto")
        job.agent_mode, job.cli_cwd = "debug", os.path.realpath(self.proj)
        job.cli_tools = ptools.ProjectTools(job.cli_cwd)
        self.assertEqual(cli_gate.permission(job, {"tool_name": "Bash", "input": {"command": "echo hi"}, "tool_use_id": "t1"}, 30)["behavior"], "allow")
        seen = self.decide_when_asked(job, "reject")
        r = cli_gate.permission(job, {"tool_name": "Write", "input": {"file_path": str(self.proj / "n.txt"), "content": "x"}, "tool_use_id": "t2"}, 30)
        self.assertEqual((r["behavior"], seen["name"]), ("deny", "Write"))
        job.agent_mode = "agent"
        self.assertEqual(cli_gate.permission(job, {"tool_name": "Write", "input": {"file_path": str(self.proj / "n.txt"), "content": "x"},
                                                   "tool_use_id": "t3"}, 30)["behavior"], "allow")


# ── عبر Chat كاملاً: مزوّدون وهميون على 127.0.0.1 و claude وهمي وعميل Anthropic وهمي ────────────────────────────
_ENV: dict = {}
KEY = "test-key-NOTAREALKEY-0000"


def chat_env():
    """test_chat يضبط بيئة مؤقتة قبل استيراد chat_module. يُستورد عند أول اختبار يحتاجه لا عند تحميل هذا الملف، حتى لا يتغير
    ترتيب ضبط البيئة حين تُشغَّل الطقوم معاً في عملية واحدة؛ ومجلده المؤقت يُعاد إنشاؤه إن حذفه طقم سبق."""
    if not _ENV:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import test_chat as tc
        import archive_module as am
        import chat_module as cm
        import fake_providers as fp
        _ENV.update(tc=tc, am=am, cm=cm, fp=fp, tmp=os.path.dirname(os.environ["FAKE_CLAUDE_LOG"]))
        atexit.register(shutil.rmtree, _ENV["tmp"], True)
    os.makedirs(_ENV["tmp"], exist_ok=True)
    return SimpleNamespace(**_ENV)


class ChatBase(Base):
    def setUp(self):
        super().setUp()
        self.e = e = chat_env()
        for k in [k for k in os.environ if k.startswith("FAKE_CLAUDE_") and k not in ("FAKE_CLAUDE_LOG", "FAKE_CLAUDE_SESSIONS")]:
            os.environ.pop(k)
        self.arc = e.am.Archive(self.dir)
        self.gm = self.dir / "GLOBAL_MEMORY.md"
        e.tc.seed(self.arc, self.gm)
        self.chat = e.cm.Chat(self.arc, self.dir, self.gm)
        self.assertNotEqual(os.path.realpath(self.dir), os.path.realpath(os.path.join(HUB, "data")))
        self.chat.save_settings({"api_tools_root": str(self.proj)})
        self.servers = []
        self.addCleanup(lambda: [s.close() for s in self.servers])

    def account(self, kind, replies):
        """حساب OpenAI-compat أو Gemini على خادم وهمي محلي يعيد الردود بالترتيب (الأخير يتكرر)."""
        replies = list(replies)
        s = self.e.fp.FakeServer(lambda req: {"json": {"data": []}} if req["method"] == "GET" else (replies.pop(0) if len(replies) > 1 else replies[0]))
        self.servers.append(s)
        a = self.chat.registry.add({"preset": "gemini" if kind == "gemini" else "custom", "base_url": s.url, "key": KEY})
        if a["base_url"] != s.url:
            self.chat.registry.store.update(lambda d: d["accounts"][-1].__setitem__("base_url", s.url))
        return s, a["ref"]

    def text_reply(self, kind, text="تم"):
        fp = self.e.fp
        return {"sse": [fp.gm({"text": text}, finish="STOP")]} if kind == "gemini" else fp.oa_text(text)

    def anthropic(self):
        self.chat.set_api_key("sk-ant-api03-TESTONLYNOTAKEY0000")
        client = self.e.tc.FakeClient()
        self.chat._client = lambda: (self.e.tc.FakeAnthropic, client)
        return client

    def conv(self):
        return self.chat.create_conversation(self.e.tc.P1)["uuid"]

    def send(self, uid, wait=True, **body):
        job = self.chat.start_turn(uid, {"text": "سؤال", **body})
        return self.e.tc.wait_job(self.chat, uid) if wait else job

    def rows(self, uid):
        with self.arc.db() as con:
            rs = [dict(r) for r in con.execute("SELECT * FROM messages WHERE conversation_uuid = ? ORDER BY seq", (uid,))]
        return [{**r, "meta": json.loads(r["meta_json"] or "{}"), "blocks": json.loads(r["content_json"] or "[]")} for r in rs]

    def saved_ws(self, uid):
        with self.arc.db() as con:
            return json.loads(con.execute("SELECT workspace_json FROM conversations WHERE uuid = ?", (uid,)).fetchone()[0] or "{}")

    def sent(self, kind, uid, src):
        """ما وصل المزوّد فعلاً في أول طلب للدور الأخير ⇒ (أسماء الأدوات، نص تعليمة النظام كاملاً)."""
        if kind == "cli":
            call = self.e.tc.fake_log()[-1]
            a = call["argv"]
            return a[a.index("--tools") + 1].split(","), call["ctx"]
        if kind == "api":
            k = src.calls[-1]
            return [t["name"] for t in k.get("tools") or []], "\n".join(b["text"] for b in k["system"])
        body = src.posts()[-1]["body"]
        if kind == "gemini":
            return ([d["name"] for t in body.get("tools") or [] for d in t["functionDeclarations"]],
                    "\n".join(p["text"] for p in (body.get("systemInstruction") or {}).get("parts", [])))
        return ([t["function"]["name"] for t in body.get("tools") or []],
                "\n".join(m["content"] for m in body["messages"] if m["role"] == "system" and isinstance(m["content"], str)))


class ChatModes(ChatBase):
    READ = ["read_file", "list_dir", "grep_search", "git_readonly"]
    ALL = READ + ["write_file", "edit_file", "run_command"]

    def providers(self):
        """(النوع، جسم الطلب، المصدر الذي يُقرأ منه ما أُرسل) للمزوّدين الأربعة."""
        for kind in ("openai", "gemini"):
            s, ref = self.account(kind, [self.text_reply(kind)])
            yield kind, {"account": ref, "model": "m-a"}, s
        yield "api", {"provider": "api", "model": "opus"}, self.anthropic()
        yield "cli", {"provider": "cli", "model": "opus"}, None

    def test_matrix_four_modes_on_four_providers(self):
        """AC-2.1 — المالك يطلب auto دائماً: الوضع وحده يحدد الأدوات المرسلة والصلاحية الفعلية."""
        want = {"ask": ("read", self.READ, modes.READ_TOOLS), "plan": ("read", self.READ, modes.READ_TOOLS),
                "agent": ("auto", self.ALL, modes.EXEC_TOOLS), "debug": ("auto", self.ALL, modes.EXEC_TOOLS)}
        for kind, body, src in self.providers():
            for mode, (perm, http_tools, cli_tools) in want.items():
                with self.subTest(f"{kind}/{mode}"):
                    uid = self.conv()
                    j = self.send(uid, permission="auto", agent_mode=mode, **body)
                    self.assertIsNone(j.error)
                    names, system = self.sent(kind, uid, src)
                    self.assertEqual(names, list(cli_tools) if kind == "cli" else http_tools)
                    self.assertIn(modes.system_note(mode), system)
                    start = j.events[0]
                    self.assertEqual((start["type"], start["agent_mode"], start["permission"], j.perm), ("start", mode, perm, perm))
                    m = self.rows(uid)[1]["meta"]
                    self.assertEqual((m["agent_mode"], m["permission"], m["status"]), (mode, perm, "done"))
                    self.assertEqual(self.saved_ws(uid)["agent_mode"], mode)
        self.assertEqual(self.ran, [])

    def test_floor_and_ceiling_without_auto(self):
        """ask مع off يبقى بلا أدوات؛ plan يقرأ دائماً؛ agent و debug لا ينزلان عن ask ولا يصعدان إلى auto وحدهما."""
        s, ref = self.account("openai", [self.text_reply("openai")])
        for mode, asked, perm in (("ask", "off", "off"), ("plan", "off", "read"), ("agent", "off", "ask"), ("agent", "read", "ask"),
                                  ("debug", "read", "ask"), ("agent", "ask", "ask")):
            with self.subTest(f"{mode}/{asked}"):
                uid = self.conv()
                j = self.send(uid, account=ref, model="m-a", permission=asked, agent_mode=mode)
                names, _ = self.sent("openai", uid, s)
                self.assertEqual((j.perm, names), (perm, {"off": [], "read": self.READ, "ask": self.ALL}[perm]))

    def test_without_agent_mode_nothing_changes(self):
        """AC-2.2 — بلا الحقل: لا تعليمة وضع، والأدوات بحسب الصلاحية وحدها، ولا مفتاح جديد في الحدث ولا الحفظ ولا meta."""
        notes = [modes.system_note(m) for m in modes.MODES]
        for kind, body, src in self.providers():
            for perm in ("off", "read", "ask"):
                with self.subTest(f"{kind}/{perm}"):
                    uid = self.conv()
                    j = self.send(uid, permission=perm, **body)
                    self.assertIsNone(j.error)
                    names, system = self.sent(kind, uid, src)
                    if kind == "cli":
                        a = self.e.tc.fake_log()[-1]["argv"]
                        self.assertEqual(a[a.index("--tools"):a.index("--tools") + len(modes.cli_flags(perm))], modes.cli_flags(perm))
                    else:
                        self.assertEqual(names, [d["name"] for d in ptools.tool_defs(perm)] if perm != "off" else [])
                    self.assertFalse(any(n in system for n in notes))
                    self.assertNotIn("agent_mode", j.events[0])
                    self.assertEqual(j.events[0]["permission"], perm)
                    self.assertNotIn("agent_mode", self.rows(uid)[1]["meta"])
                    self.assertEqual(set(self.saved_ws(uid)), {"permission", "env", "root"})
        # الوضع يضيف تعليمته فقط: جسم الطلب مع agent مطابق لما بدونه عدا سطر الوضع
        s, ref = self.account("openai", [self.text_reply("openai")])
        bodies = []
        for extra in ({}, {"agent_mode": "agent"}):
            self.send(self.conv(), account=ref, model="m-a", permission="ask", **extra)
            bodies.append(s.posts()[-1]["body"])
        plain, moded = (json.dumps(b, ensure_ascii=False, sort_keys=True) for b in bodies)
        self.assertEqual(moded.replace(json.dumps(modes.note_suffix("agent"), ensure_ascii=False)[1:-1], ""), plain)

    def test_unknown_mode_is_rejected_before_anything_is_saved(self):
        s, ref = self.account("openai", [self.text_reply("openai")])
        uid = self.conv()
        for bad in ("root", "AGENT", ["agent"], 5):
            with self.assertRaises(self.e.am.ArchiveError) as cx:
                self.send(uid, account=ref, model="m-a", agent_mode=bad)
            self.assertEqual(cx.exception.status, 400)
        self.assertEqual((self.rows(uid), s.posts(), uid in self.chat.jobs), ([], [], False))
        with self.assertRaises(self.e.am.ArchiveError):
            self.chat.save_settings({"agent_mode": "root"})
        with self.assertRaises(self.e.am.ArchiveError):
            self.chat.patch_conversation(uid, {"workspace": {"agent_mode": "root"}})

    def test_mode_is_remembered_per_conversation_and_defaults_apply_to_new_ones_only(self):
        s, ref = self.account("openai", [self.text_reply("openai")])
        opts = {"account": ref, "model": "m-a"}
        uid = self.conv()
        self.send(uid, permission="auto", agent_mode="agent", **opts)
        j = self.send(uid, **opts)                                          # بلا الحقل: المحفوظ في المحادثة
        self.assertEqual((j.agent_mode, j.perm), ("agent", "auto"))
        j = self.send(uid, agent_mode="ask", **opts)                        # ask يضيّق auto إلى read
        self.assertEqual((j.agent_mode, j.perm, self.saved_ws(uid)["permission"]), ("ask", "read", "read"))
        j = self.send(uid, agent_mode="agent", **opts)                      # العودة إلى agent لا تستعيد auto وحدها
        self.assertEqual((j.agent_mode, j.perm), ("agent", "ask"))
        j = self.send(uid, agent_mode="", **opts)                           # نص فارغ: بلا وضع، والصلاحية المحفوظة كما هي
        self.assertEqual((j.agent_mode, j.perm, "agent_mode" in self.saved_ws(uid)), ("", "ask", False))
        old = self.conv()
        self.send(old, permission="read", **opts)                           # محادثة قائمة بلا وضع
        self.assertEqual(self.chat.save_settings({"agent_mode": "plan"})["agent_mode"], "plan")
        self.assertEqual(self.send(old, **opts).agent_mode, "")             # الافتراضي لا يُفرض عليها
        self.assertEqual(self.send(self.conv(), **opts).agent_mode, "plan")       # ويطبَّق على الجديدة
        self.chat.patch_conversation(old, {"workspace": {"permission": "auto", "agent_mode": "debug"}})
        j = self.send(old, **opts)
        self.assertEqual((j.agent_mode, j.perm), ("debug", "auto"))
        self.assertEqual(self.chat.save_settings({"agent_mode": ""})["agent_mode"], "")

    def test_retry_takes_a_new_mode_and_continue_keeps_the_reply_mode(self):
        """AC-2.5"""
        fp = self.e.fp
        s, ref = self.account("openai", [fp.http_err(404, "no such model"), self.text_reply("openai", "جواب")])
        opts = {"account": ref, "model": "m-a"}
        uid = self.conv()
        j = self.send(uid, permission="read", agent_mode="ask", **opts)
        self.assertIsNotNone(j.error)
        self.chat.retry_turn(uid, {"agent_mode": "plan", **opts})
        j = self.e.tc.wait_job(self.chat, uid)
        self.assertEqual((j.error, j.agent_mode, j.mode), (None, "plan", "retry"))
        a = self.rows(uid)[1]
        self.assertEqual((a["meta"]["agent_mode"], a["meta"]["status"]), ("plan", "done"))
        self.assertIn(modes.system_note("plan"), self.sent("openai", uid, s)[1])
        # رد موقوف في plan، ثم غيّر المالك وضع المحادثة: الاستئناف يكمل بوضع الرد نفسه
        with self.arc.db() as con:
            con.execute("UPDATE messages SET meta_json = ? WHERE id = ?", (json.dumps({**a["meta"], "status": "stopped"}), a["id"]))
        self.chat.patch_conversation(uid, {"workspace": {"permission": "auto", "agent_mode": "agent"}})
        self.chat.continue_turn(uid, {})
        j = self.e.tc.wait_job(self.chat, uid)
        self.assertEqual((j.error, j.mode, j.agent_mode, j.perm), (None, "continue", "plan", "read"))
        names, system = self.sent("openai", uid, s)
        self.assertEqual(names, self.READ)
        self.assertIn(modes.system_note("plan"), system)

    def test_debug_auto_through_a_provider_asks_for_the_edit_only(self):
        """AC-2.3 من طرف إلى طرف: الأمر العادي يُنفَّذ، وتعديل الملف يفتح بطاقة موافقة حتى في auto."""
        fp = self.e.fp
        edit = {"path": "README.md", "old_text": "# مشروع", "new_text": "# مصلَّح"}
        s, ref = self.account("openai", [fp.oa_tools(("c1", "run_command", {"command": "echo repro"}), ("c2", "edit_file", edit)), fp.oa_text("تم")])
        uid = self.conv()
        job = self.send(uid, wait=False, account=ref, model="m-a", permission="auto", agent_mode="debug")
        seen = self.decide_when_asked(job, "approve")
        self.e.tc.wait_job(self.chat, uid)
        self.assertEqual((seen["name"], self.ran, (self.proj / "README.md").read_text()), ("edit_file", ["echo repro"], "# مصلَّح\n"))
        self.assertEqual([c["approval"] for c in self.rows(uid)[1]["meta"]["tool_calls"]], ["auto", "approved"])

    def test_agent_config_route_is_mounted(self):
        import server
        self.assertNotEqual(os.path.realpath(server.DATA_DIR), os.path.realpath(os.path.join(HUB, "data")))
        st, body = self.e.tc.call(server.app, "GET", "/api/agent/config")
        d = json.loads(body)
        self.assertEqual((st, [m["id"] for m in d["modes"]], d["default"]), (200, list(modes.MODES), ""))
        self.assertEqual(set(d["modes"][0]), {"id", "label", "description", "tools", "cli_tools", "permission"})
        self.assertIn("agent_mode", json.loads(self.e.tc.call(server.app, "GET", "/api/chat/config")[1])["settings"])


# ══ المهمة 3 — نقاط الاسترجاع ════════════════════════════════════════════════════════════════════════════
class Checkpoints(Base):
    """المخزن والالتقاط والفرق والاسترجاع على المنفّذ مباشرة (كائن Job وهمي)."""

    def setUp(self):
        super().setUp()
        self.keep = 100
        self.store = checkpoints.Store(self.dir / "data" / "checkpoints", lambda: self.keep)
        (self.proj / "win.txt").write_bytes(b"one\r\ntwo\r\n")

    def turn(self, *calls, perm="auto", decide=None):
        """دور واحد على المنفّذ ⇒ (job، النتائج، ملخص النقطة أو None)."""
        job = self.job(perm)
        job.checkpoint = checkpoints.Recorder(self.store, job)
        tools, _ = self.tools(job)
        if decide:
            self.decide_when_asked(job, decide)
        results, _ = executor.exec_tool_calls(job, tools, list(calls), 15, 30)
        return job, results, checkpoints.finalize(job)

    def edit(self, path, old, new, cid="e"):
        return self.call("edit_file", cid, path=path, old_text=old, new_text=new)

    def write(self, path, content, cid="w"):
        return self.call("write_file", cid, path=path, content=content)

    def tree(self):
        return {str(f.relative_to(self.proj)): f.read_bytes() for f in sorted(self.proj.rglob("*")) if f.is_file()}

    def test_turn_makes_one_checkpoint_and_restore_is_byte_exact(self):
        """AC-3.1 و AC-3.4 و AC-3.8 (الأحداث)."""
        before = self.tree()
        job, results, cp = self.turn(self.edit("win.txt", "two", "TWO", "c1"), self.write("src/new.py", "x = 1\n", "c2"),
                                     self.edit("win.txt", "one", "ONE", "c3"))
        self.assertEqual([r["is_error"] for r in results], [False, False, False])
        self.assertEqual((self.proj / "win.txt").read_bytes(), b"ONE\r\nTWO\r\n")
        self.assertEqual((cp["files"], cp["commands"]), (2, 0))
        ev = [(e["type"], e.get("path"), e.get("existed")) for e in job.events if e["type"].startswith("checkpoint")]
        self.assertEqual(ev, [("checkpoint_created", None, None), ("checkpoint_file", "win.txt", True), ("checkpoint_file", "src/new.py", False)])
        first = next(i for i, e in enumerate(job.events) if e["type"] == "checkpoint_created")
        self.assertLess(first, next(i for i, e in enumerate(job.events) if e["type"] == "tool_end"))       # قبل أول كتابة
        m = self.store.load(cp["id"])
        self.assertEqual((m["kind"], m["status"], m["conversation"], m["message_id"], m["root"]),
                         ("auto", "final", "conv-1", "msg-1", os.path.realpath(self.proj)))
        self.assertEqual([(f["path"], f["existed"]) for f in m["files"]], [("win.txt", True), ("src/new.py", False)])
        self.assertEqual(self.store.blob(self.store.ws_dir(str(self.proj)), m["files"][0]["sha"]), b"one\r\ntwo\r\n")       # حالة ما قبل الدور، مرة واحدة
        self.assertIsNotNone(m["files"][0]["after_sha"])
        self.assertEqual([f["status"] for f in self.store.status(cp["id"])["files"]], ["modified", "created"])
        r = self.store.restore(cp["id"])
        self.assertEqual((r["restored"], r["deleted"], r["recreated"], r["skipped"]), (["win.txt"], ["src/new.py"], [], []))
        self.assertEqual(self.tree(), before)
        self.assertEqual([f["status"] for f in self.store.status(cp["id"])["files"]], ["unchanged", "unchanged"])

    def test_restore_can_be_undone_through_the_safety_checkpoint(self):
        """AC-3.2 و FR-307."""
        _, _, cp = self.turn(self.edit("win.txt", "two", "TWO"), self.write("new.txt", "جديد\n", "c2"))
        after = self.tree()
        dry = self.store.restore(cp["id"], dry_run=True)
        self.assertEqual((dry["restored"], dry["deleted"], dry["safety_checkpoint"], self.tree() == after), (["win.txt"], ["new.txt"], None, True))
        self.assertEqual(len(self.store.list()), 1)                                # المعاينة لا تنشئ نقطة أمان
        r = self.store.restore(cp["id"])
        safety = self.store.load(r["safety_checkpoint"])
        self.assertEqual((safety["kind"], safety["restored_from"], safety["status"]), ("pre-restore", cp["id"], "final"))
        self.assertNotEqual(self.tree(), after)
        undo = self.store.restore(safety["id"])
        self.assertEqual((undo["restored"], undo["recreated"]), (["win.txt"], ["new.txt"]))
        self.assertEqual(self.tree(), after)
        self.assertEqual(self.store.restore(safety["id"])["safety_checkpoint"], None)          # لا شيء يتغير ⇒ لا نقطة جديدة
        (self.proj / "win.txt").unlink()                                           # حُذف لاحقاً ⇒ يُعاد إنشاؤه
        self.assertEqual(self.store.restore(cp["id"], paths=["win.txt"])["recreated"], ["win.txt"])
        self.assertEqual((self.proj / "win.txt").read_bytes(), b"one\r\ntwo\r\n")

    def test_no_edits_means_no_checkpoint(self):
        """AC-3.3 والحالتان الحدّيتان: رفض التعديل الأول، ودور أوامر فقط."""
        job, _, cp = self.turn(self.call("read_file", path="README.md"), self.call("run_command", "c2", command="echo hi"))
        self.assertEqual((cp, [e for e in job.events if e["type"].startswith("checkpoint")], self.store.list()), (None, [], []))
        job, results, cp = self.turn(self.edit("win.txt", "two", "TWO"), perm="ask", decide="reject")
        self.assertEqual((results[0]["is_error"], cp, self.store.list()), (True, None, []))
        self.assertFalse((self.dir / "data").exists())                             # لا شيء على القرص إطلاقاً
        job = self.job("auto")                                                     # النقاط معطّلة من الإعدادات: التعديل يمر بلا لقطة
        tools, _ = self.tools(job)
        executor.exec_tool_calls(job, tools, [self.write("plain.txt", "x")], 15, 30)
        self.assertEqual(((self.proj / "plain.txt").read_text(), checkpoints.finalize(job)), ("x", None))

    def test_snapshot_failure_blocks_the_write(self):
        """AC-3.5 — fail-closed."""
        with mock.patch.object(checkpoints.Store, "put_blob", side_effect=OSError(28, "No space left on device")):
            job, results, cp = self.turn(self.edit("win.txt", "two", "TWO"), self.write("new.txt", "x", "c2"))
        self.assertTrue(results[0]["is_error"])
        self.assertIn("نقطة الاسترجاع", results[0]["content"])
        self.assertEqual((self.proj / "win.txt").read_bytes(), b"one\r\ntwo\r\n")
        self.assertEqual(job.tool_calls[0]["ok"], False)
        self.assertFalse(results[1]["is_error"])                                   # ملف جديد لا محتوى له يُحفظ: لقطته «لم يكن موجوداً»
        self.assertEqual([f["path"] for f in self.store.load(cp["id"])["files"]], ["new.txt"])
        with mock.patch.object(checkpoints.Store, "create", side_effect=OSError(13, "Permission denied")):
            job, results, cp = self.turn(self.write("other.txt", "x"))
        self.assertEqual((results[0]["is_error"], cp, (self.proj / "other.txt").exists()), (True, None, False))

    def test_restore_rechecks_the_sandbox(self):
        """AC-3.6 و G-04: رابط رمزي، مسار حساس، خارج الجذر، manifest معبوث به — يُتخطى بسبب، ولا كتابة خارج الجذر."""
        _, _, cp = self.turn(self.edit("win.txt", "two", "TWO"), self.edit("README.md", "# مشروع", "# آخر", "c2"))
        outside = self.dir / "outside.txt"
        (self.proj / "win.txt").unlink()
        os.symlink(outside, self.proj / "win.txt")
        m = self.store.load(cp["id"])
        sha = m["files"][0]["sha"]
        m["files"] += [{"path": ".env", "existed": True, "sha": sha}, {"path": "../outside.txt", "existed": True, "sha": sha},
                       {"path": ".git/config", "existed": False}, {"path": "src/app.py", "existed": True, "sha": "0" * 64},
                       {"path": "src/x.py", "existed": True, "sha": "../../../../etc/passwd"}]
        self.store.save(m)
        r = self.store.restore(cp["id"])
        self.assertEqual(r["restored"], ["README.md"])
        self.assertEqual(sorted(x["path"] for x in r["skipped"]), sorted(["win.txt", ".env", "../outside.txt", ".git/config", "src/app.py", "src/x.py"]))
        self.assertTrue(all(x["reason"] for x in r["skipped"]))
        self.assertEqual(outside.read_text(), f"outside {SECRET}\n")
        self.assertEqual((self.proj / ".env").read_text(), f"API_KEY={SECRET}\n")
        self.assertEqual((self.proj / "README.md").read_text(), "# مشروع\n")
        statuses = {f["path"]: f["status"] for f in self.store.status(cp["id"])["files"]}
        self.assertEqual((statuses["win.txt"], statuses[".env"], statuses["README.md"]), ("blocked", "blocked", "unchanged"))
        # الأسرار لا تدخل المخزن أصلاً: الكتابة على ملف حساس تُرفض قبل اللقطة
        job, results, cp2 = self.turn(self.write(".env", "API_KEY=x"))
        self.assertEqual((results[0]["is_error"], cp2), (True, None))
        blobs = [f.read_bytes() for f in (self.dir / "data").rglob("*") if f.is_file()]
        self.assertFalse(any(SECRET.encode() in b for b in blobs))
        for bad in ("../x", "cp_1", "", None, "cp_20260101T000000_zzzzzz"):
            with self.assertRaises(checkpoints.CheckpointError):
                self.store.load(bad)
        with self.assertRaises(checkpoints.CheckpointError) as cx:
            self.store.load("cp_20260101T000000_abcdef")
        self.assertEqual(cx.exception.status, 404)

    def test_safety_checkpoint_failure_cancels_the_restore(self):
        """G-07 — لا نقطة أمان ⇒ لا استرجاع؛ ومجلد محذوف ⇒ رفض واضح."""
        _, _, cp = self.turn(self.edit("win.txt", "two", "TWO"))
        with mock.patch.object(checkpoints.Store, "create", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(checkpoints.CheckpointError) as cx:
                self.store.restore(cp["id"])
        self.assertEqual((cx.exception.status, (self.proj / "win.txt").read_bytes()), (409, b"one\r\nTWO\r\n"))
        shutil.rmtree(self.proj)
        with self.assertRaises(checkpoints.CheckpointError) as cx:
            self.store.restore(cp["id"])
        self.assertEqual(cx.exception.status, 409)

    def test_diff_and_status_per_file(self):
        """FR-305: الفرق بين النقطة والقرص، والملفات الثنائية، والاقتطاع."""
        (self.proj / "big.txt").write_text("".join(f"line {i}\n" for i in range(6000)))
        (self.proj / "gone.txt").write_text("سيُحذف\n")
        _, _, cp = self.turn(self.edit("win.txt", "two", "TWO", "c1"), self.write("new.txt", "جديد\n", "c2"), self.write("gone.txt", "سيُحذف!\n", "c3"),
                             self.write("same.txt", "", "c4"), self.write("big.txt", "".join(f"LINE {i}\n" for i in range(6000)), "c5"),
                             self.write("img.bin", "placeholder", "c6"))
        (self.proj / "gone.txt").unlink()
        (self.proj / "same.txt").unlink()
        (self.proj / "img.bin").write_bytes(b"\x89PNG\x00\x01\x02")
        d = {f["path"]: f for f in self.store.diff(cp["id"])["files"]}
        self.assertEqual({k: v["status"] for k, v in d.items()},
                         {"win.txt": "modified", "new.txt": "created", "gone.txt": "missing", "same.txt": "unchanged", "big.txt": "modified", "img.bin": "created"})
        self.assertIn("-two", d["win.txt"]["diff"])
        self.assertIn("+TWO", d["win.txt"]["diff"])
        self.assertEqual((d["win.txt"]["plus"], d["win.txt"]["minus"]), (1, 1))
        self.assertIn("+جديد", d["new.txt"]["diff"])
        self.assertIn("-سيُحذف", d["gone.txt"]["diff"])
        self.assertEqual((d["same.txt"]["diff"], d["img.bin"]["binary"], d["img.bin"]["diff"], d["big.txt"]["truncated"]), ("", True, "", True))
        one = self.store.diff(cp["id"], "win.txt")["files"]
        self.assertEqual([f["path"] for f in one], ["win.txt"])
        with self.assertRaises(checkpoints.CheckpointError) as cx:
            self.store.diff(cp["id"], "nope.txt")
        self.assertEqual(cx.exception.status, 404)
        self.assertEqual((self.proj / "win.txt").read_bytes(), b"one\r\nTWO\r\n")              # الفرق قراءة فقط
        self.assertFalse([f for f in d.values() if "old" in f or "new" in f])                   # الطرفان عند الطلب فقط
        # 004 (محرر الفروق): الطرفان نصاً عند الطلب — ‎None‎ لما لم يكن موجوداً، ولا محتوى للثنائي
        full = {f["path"]: f for f in self.store.diff(cp["id"], contents=True)["files"]}
        self.assertEqual((full["win.txt"]["old"], full["win.txt"]["new"]), ("one\r\ntwo\r\n", "one\r\nTWO\r\n"))
        self.assertEqual((full["new.txt"]["old"], full["new.txt"]["new"]), (None, "جديد\n"))
        self.assertEqual((full["gone.txt"]["old"], full["gone.txt"]["new"]), ("سيُحذف\n", None))
        self.assertEqual((full["same.txt"]["old"], full["same.txt"]["new"], full["same.txt"]["status"]), (None, None, "unchanged"))
        self.assertEqual(full["big.txt"]["new"].count("LINE "), 6000)                           # الطرفان كاملان حتى لو اقتُطع الفرق الموحّد
        self.assertTrue(full["img.bin"]["binary"])
        self.assertFalse({"old", "new"} & set(full["img.bin"]))
        with mock.patch.object(checkpoints, "HTTP_MAX_BYTES", 10):
            capped = self.store.diff(cp["id"], "big.txt", contents=True)["files"][0]
        self.assertTrue(capped["large"])
        self.assertFalse({"old", "new"} & set(capped))

    def test_restore_goes_back_to_before_that_turn(self):
        """OD-002.6: استرجاع نقطة قديمة يشمل ما لمسته الأدوار اللاحقة، مع إمكان اختيار ملفات."""
        start = self.tree()
        _, _, cp1 = self.turn(self.edit("win.txt", "two", "TWO"))
        _, _, cp2 = self.turn(self.edit("win.txt", "one", "ONE", "c1"), self.edit("README.md", "# مشروع", "# ثانٍ", "c2"), self.write("t2.txt", "x", "c3"))
        after2 = self.tree()
        only = self.store.restore(cp1["id"], paths=["README.md", "nope.txt"], dry_run=True)
        self.assertEqual((only["restored"], only["skipped"], only["includes"]), (["README.md"], [{"path": "nope.txt", "reason": "ليس في هذه النقطة"}], [cp2["id"]]))
        r = self.store.restore(cp2["id"])                                          # الأحدث وحدها: ما قبل الدور الثاني
        self.assertEqual((sorted(r["restored"]), r["deleted"], r["includes"]), (["README.md", "win.txt"], ["t2.txt"], []))
        self.assertEqual((self.proj / "win.txt").read_bytes(), b"one\r\nTWO\r\n")
        self.store.restore(r["safety_checkpoint"])
        self.assertEqual(self.tree(), after2)
        r = self.store.restore(cp1["id"])                                          # الأقدم: ما قبل الدور الأول، ويشمل ملفات الثاني
        self.assertEqual((sorted(r["restored"]), r["deleted"], r["includes"]), (["README.md", "win.txt"], ["t2.txt"], [cp2["id"]]))
        self.assertEqual(self.tree(), start)
        kinds = [c["kind"] for c in self.store.list(root=str(self.proj))]
        self.assertEqual((kinds.count("auto"), kinds.count("pre-restore")), (2, 3))
        self.assertEqual(self.store.list(conversation="other"), [])
        self.assertEqual(len(self.store.list(conversation="conv-1")), 5)

    def test_commands_are_recorded_not_snapshotted(self):
        """FR-309 و OD-002.5."""
        job, _, cp = self.turn(self.call("run_command", "c1", command="npm test"), self.write("a.txt", "x", "c2"),
                               self.call("run_command", "c3", command="git push --force origin main"), self.call("run_command", "c4", command="echo done"))
        self.assertEqual((cp["files"], cp["commands"], self.ran), (1, 2, ["npm test", "echo done"]))
        m = self.store.load(cp["id"])
        self.assertEqual([c["command"] for c in m["commands"]], ["npm test", "echo done"])           # المرفوض لم يُنفَّذ فلا يُسجَّل
        self.assertEqual(self.store.list()[0]["commands"], 2)

    def test_storage_is_private_and_retention_prunes(self):
        """FR-310 و OD-002.7."""
        _, _, cp = self.turn(self.edit("win.txt", "two", "TWO"))
        base = self.dir / "data" / "checkpoints"
        ws = self.store.ws_dir(str(self.proj))
        self.assertEqual(sorted(p.name for p in ws.iterdir() if not p.name.endswith(".lock")), ["blobs", "cp", "index.json", "workspace.json"])
        for f in [p for p in base.rglob("*") if p.is_file() and not p.name.endswith(".lock")]:
            self.assertEqual(os.stat(f).st_mode & 0o777, 0o600, f)
        self.assertEqual([p.name for p in base.rglob(".tmp-*")], [])
        self.assertEqual(json.loads((ws / "index.json").read_text())["items"][0]["id"], cp["id"])
        (ws / "index.json").write_text("{broken")                                  # فهرس تالف: يُعاد بناؤه من الـ manifests
        self.assertEqual([c["id"] for c in self.store.list()], [cp["id"]])
        self.keep = 3
        ids = [cp["id"]]
        for i in range(4):
            for b in (ws / "blobs").glob("*/*"):
                os.utime(b, (time.time() - 7200,) * 2)                             # أقدم من مهلة التنظيف
            ids.append(self.turn(self.write(f"f{i}.txt", "x"), self.edit("win.txt", "one" if i == 0 else f"v{i - 1}", f"v{i}", "c2"))[2]["id"])
        self.assertEqual([c["id"] for c in self.store.list()], ids[:1:-1])         # آخر ثلاث فقط
        with self.assertRaises(checkpoints.CheckpointError):
            self.store.load(ids[0])
        used = {f["sha"] for c in self.store.list() for f in self.store.load(c["id"])["files"] if f.get("sha")}
        old = {b.name for b in (ws / "blobs").glob("*/*") if time.time() - b.stat().st_mtime > 3600}
        self.assertLessEqual(old, used)                                            # محتوى النقاط المحذوفة أزيل
        self.assertEqual(self.store.delete(ids[-1]), {"deleted": True})
        self.assertEqual(len(self.store.list()), 2)

    def test_cli_gate_captures_before_allowing_edits(self):
        """FR-302 لدور Claude CLI: اللقطة قبل السماح، وتسجيل Bash، وملف فوق الحد يحتاج موافقة صريحة."""
        job = self.job("auto")
        job.provider, job.cli_cwd = "cli", os.path.realpath(self.proj)
        job.cli_tools = ptools.ProjectTools(job.cli_cwd)
        job.checkpoint = checkpoints.Recorder(self.store, job)
        self.assertEqual(job.checkpoint.limit, checkpoints.CLI_MAX_BYTES)
        ask = lambda name, tid, **inp: cli_gate.permission(job, {"tool_name": name, "input": inp, "tool_use_id": tid}, 30)  # noqa: E731
        self.assertEqual(ask("Bash", "t0", command="npm test")["behavior"], "allow")
        self.assertEqual(self.store.list(), [])                                    # أمر وحده لا ينشئ نقطة
        self.assertEqual(ask("Edit", "t1", file_path=str(self.proj / "win.txt"), old_string="two", new_string="TWO")["behavior"], "allow")
        self.assertEqual(ask("Write", "t2", file_path=str(self.proj / "made.txt"), content="x")["behavior"], "allow")
        self.assertEqual(ask("Write", "t3", file_path=str(self.proj / ".env"), content="x")["behavior"], "deny")
        (self.proj / "win.txt").write_bytes(b"one\r\nTWO\r\n")                     # claude يكتب بعد السماح
        (self.proj / "made.txt").write_text("x")
        cp = checkpoints.finalize(job)
        self.assertEqual((cp["files"], cp["commands"]), (2, 1))
        self.assertEqual([e["path"] for e in job.events if e["type"] == "checkpoint_file"], ["win.txt", "made.txt"])
        r = self.store.restore(cp["id"])
        self.assertEqual((r["restored"], r["deleted"], (self.proj / "win.txt").read_bytes()), (["win.txt"], ["made.txt"], b"one\r\ntwo\r\n"))
        with mock.patch.object(checkpoints.Store, "put_blob", side_effect=OSError(5, "Input/output error")):
            job2 = self.job("auto")
            job2.cli_cwd, job2.cli_tools, job2.checkpoint = job.cli_cwd, job.cli_tools, checkpoints.Recorder(self.store, job2)
            r = cli_gate.permission(job2, {"tool_name": "Edit", "input": {"file_path": str(self.proj / "win.txt"), "old_string": "one", "new_string": "1"},
                                           "tool_use_id": "t9"}, 30)
        self.assertEqual(r["behavior"], "deny")
        self.assertIn("نقطة الاسترجاع", r["message"])
        # ملف أكبر من الحد: يُصعَّد إلى المالك مع التنبيه؛ بموافقته يمر ويُسجَّل «بلا لقطة»، وبرفضه لا يمر
        for decision, behavior in (("reject", "deny"), ("approve", "allow")):
            job3 = self.job("auto")
            job3.cli_cwd, job3.cli_tools, job3.checkpoint = job.cli_cwd, job.cli_tools, checkpoints.Recorder(self.store, job3, limit=4)
            seen = self.decide_when_asked(job3, decision)
            r = cli_gate.permission(job3, {"tool_name": "Write", "input": {"file_path": str(self.proj / "win.txt"), "content": "x"}, "tool_use_id": "t"}, 30)
            self.assertEqual(r["behavior"], behavior)
            self.assertIn("بلا نقطة استرجاع", seen["escalate"])
        cp3 = checkpoints.finalize(job3)
        self.assertEqual(self.store.load(cp3["id"])["files"][0]["skipped"], "too_large")
        self.assertEqual(self.store.restore(cp3["id"])["skipped"][0]["path"], "win.txt")


class ChatCheckpoints(ChatBase):
    """من طرف إلى طرف: مزوّد وهمي ⇒ Chat ⇒ نقطة ⇒ مسارات ‎/api/agent/checkpoints‎."""

    def app(self):
        from fastapi import FastAPI
        from agent import routes
        app = FastAPI()
        app.include_router(routes.build_router(self.chat))
        return app

    def http(self, app, method, path, body=None, query=""):
        st, raw = self.e.tc.call(app, method, path, json.dumps(body) if body is not None else b"", query)
        return st, json.loads(raw or b"null")

    def edit_turn(self, uid=None, **body):
        fp = self.e.fp
        edit = {"path": "README.md", "old_text": "# مشروع", "new_text": "# معدَّل"}
        s, ref = self.account("openai", [fp.oa_tools(("c1", "edit_file", edit), ("c2", "write_file", {"path": "made.txt", "content": "جديد\n"}),
                                                     ("c3", "run_command", {"command": "npm test"})), fp.oa_text("تم")])
        uid = uid or self.conv()
        return uid, self.send(uid, account=ref, model="m-a", permission="auto", **body)

    def test_checkpoint_events_meta_and_routes(self):
        """AC-3.8 والمسارات."""
        uid, j = self.edit_turn(agent_mode="agent")
        self.assertIsNone(j.error)
        types = [e["type"] for e in j.events]
        self.assertEqual((types.count("checkpoint_created"), types.count("checkpoint_file")), (1, 2))
        self.assertLess(types.index("checkpoint_created"), types.index("done"))
        a = self.rows(uid)[1]
        cid = a["meta"]["checkpoint"]["id"]
        self.assertEqual(a["meta"]["checkpoint"], {"id": cid, "files": 2, "commands": 1})
        self.assertTrue(str(self.chat.checkpoints.base).startswith(str(self.dir)))
        app = self.app()
        st, d = self.http(app, "GET", "/api/agent/checkpoints", query=f"conversation={uid}")
        self.assertEqual((st, [(i["id"], i["files"], i["commands"], i["message_id"], i["agent_mode"]) for i in d["items"]]), (200, [(cid, 2, 1, a["id"], "agent")]))
        self.assertEqual(self.http(app, "GET", "/api/agent/checkpoints", query="conversation=none")[1], {"items": []})
        st, d = self.http(app, "GET", f"/api/agent/checkpoints/{cid}")
        self.assertEqual((st, [(f["path"], f["status"]) for f in d["files"]], d["commands"][0]["command"]), (200, [("README.md", "modified"), ("made.txt", "created")], "npm test"))
        st, d = self.http(app, "GET", f"/api/agent/checkpoints/{cid}/diff", query="path=README.md")
        self.assertEqual((st, len(d["files"])), (200, 1))
        self.assertIn("+# معدَّل", d["files"][0]["diff"])
        self.assertNotIn("new", d["files"][0])
        st, d = self.http(app, "GET", f"/api/agent/checkpoints/{cid}/diff", query="path=README.md&contents=1")
        self.assertEqual((st, d["files"][0]["new"]), (200, "# معدَّل\n"))                           # 004: الطرفان لمحرر الفروق
        self.assertIsInstance(d["files"][0]["old"], str)
        st, d = self.http(app, "POST", f"/api/agent/checkpoints/{cid}/restore", {"dry_run": True})
        self.assertEqual((st, d["restored"], d["deleted"], (self.proj / "README.md").read_text()), (200, ["README.md"], ["made.txt"], "# معدَّل\n"))
        # AC-3.7: توليد جارٍ على المجلد نفسه ⇒ 409 (والمعاينة تبقى متاحة)
        self.chat.jobs["busy"] = SimpleNamespace(done=False, tools_root=str(self.proj))
        st, d = self.http(app, "POST", f"/api/agent/checkpoints/{cid}/restore", {})
        self.assertEqual((st, (self.proj / "README.md").read_text()), (409, "# معدَّل\n"))
        self.assertEqual(self.http(app, "POST", f"/api/agent/checkpoints/{cid}/restore", {"dry_run": True})[0], 200)
        self.chat.jobs["busy"].done = True
        st, d = self.http(app, "POST", f"/api/agent/checkpoints/{cid}/restore", {"paths": ["README.md"]})
        self.assertEqual((st, d["restored"], d["deleted"], (self.proj / "README.md").read_text(), (self.proj / "made.txt").exists()),
                         (200, ["README.md"], [], "# مشروع\n", True))
        st, undo = self.http(app, "POST", f"/api/agent/checkpoints/{d['safety_checkpoint']}/restore", {})
        self.assertEqual((st, (self.proj / "README.md").read_text()), (200, "# معدَّل\n"))
        for method, path, body, want in (("GET", "/api/agent/checkpoints/cp_20260101T000000_abcdef", None, 404), ("GET", "/api/agent/checkpoints/bad", None, 400),
                                         ("POST", f"/api/agent/checkpoints/{cid}/restore", {"paths": "README.md"}, 400),
                                         ("GET", f"/api/agent/checkpoints/{cid}/diff", None, 200)):
            self.assertEqual(self.http(app, method, path, body)[0], want, path)
        self.assertEqual(self.http(app, "DELETE", f"/api/agent/checkpoints/{cid}"), (200, {"deleted": True}))
        self.assertEqual(self.http(app, "GET", f"/api/agent/checkpoints/{cid}")[0], 404)
        self.assertEqual(self.ran, ["npm test"])

    def test_read_only_turn_and_disabled_setting_leave_no_checkpoint(self):
        s, ref = self.account("openai", [self.e.fp.oa_tools(("c1", "read_file", {"path": "README.md"})), self.e.fp.oa_text("تم")])
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", permission="read")
        self.assertEqual(([e for e in j.events if e["type"].startswith("checkpoint")], "checkpoint" in self.rows(uid)[1]["meta"]), ([], False))
        self.assertFalse(self.chat.checkpoints.base.exists())
        self.assertEqual(self.chat.save_settings({"checkpoints": False, "checkpoint_keep": "7"})["checkpoint_keep"], 7)
        uid, j = self.edit_turn()
        self.assertEqual(((self.proj / "README.md").read_text(), "checkpoint" in self.rows(uid)[1]["meta"], self.chat.checkpoints.list()), ("# معدَّل\n", False, []))
        with self.assertRaises(self.e.am.ArchiveError):
            self.chat.save_settings({"checkpoint_keep": "many"})

    def test_anthropic_and_gemini_turns_checkpoint_too(self):
        tc, fp = self.e.tc, self.e.fp
        edit = {"path": "README.md", "old_text": "# مشروع", "new_text": "# معدَّل"}
        self.chat.set_api_key("sk-ant-api03-TESTONLYNOTAKEY0000")
        client = tc.ScriptClient(lambda kw, n: tc.tool_round(n, "edit_file", edit) if n % 2 else tc.text_round("تم"))
        self.chat._client = lambda: (tc.FakeAnthropic, client)
        s, ref = self.account("gemini", [{"sse": [fp.gm({"functionCall": {"name": "edit_file", "args": edit}, "thoughtSignature": "S"}, finish="STOP")]},
                                         {"sse": [fp.gm({"text": "تم"}, finish="STOP")]}])
        for name, body in (("api", {"provider": "api", "model": "opus"}), ("gemini", {"account": ref, "model": "m-a"})):
            with self.subTest(name):
                (self.proj / "README.md").write_text("# مشروع\n")
                uid = self.conv()
                j = self.send(uid, permission="auto", **body)
                self.assertIsNone(j.error)
                cp = self.rows(uid)[1]["meta"]["checkpoint"]
                self.assertEqual((cp["files"], (self.proj / "README.md").read_text()), (1, "# معدَّل\n"))
                self.assertEqual(self.chat.checkpoints.restore(cp["id"])["restored"], ["README.md"])
                self.assertEqual((self.proj / "README.md").read_text(), "# مشروع\n")

    def test_cli_turn_checkpoints_through_the_permission_gate(self):
        """AC-3.9 — claude الوهمي يطلب إذن Edit و Write و Bash؛ اللوحة تلتقط قبل السماح."""
        os.environ["FAKE_CLAUDE_PERM"] = json.dumps([
            {"name": "Edit", "input": {"file_path": str(self.proj / "README.md"), "old_string": "# مشروع", "new_string": "# معدَّل"}},
            {"name": "Write", "input": {"file_path": str(self.proj / "made.txt"), "content": "x"}},
            {"name": "Bash", "input": {"command": "npm test"}}])
        self.addCleanup(os.environ.pop, "FAKE_CLAUDE_PERM", None)
        uid = self.conv()
        j = self.send(uid, provider="cli", model="opus", permission="auto", agent_mode="agent")
        self.assertIsNone(j.error)
        m = self.rows(uid)[1]["meta"]
        self.assertEqual((m["checkpoint"]["files"], m["checkpoint"]["commands"], m["agent_mode"]), (2, 1, "agent"))
        self.assertEqual([e["path"] for e in j.events if e["type"] == "checkpoint_file"], ["README.md", "made.txt"])
        (self.proj / "README.md").write_text("# معدَّل\n")                          # ما كان claude الحقيقي سيكتبه بعد السماح
        (self.proj / "made.txt").write_text("x")
        r = self.chat.checkpoints.restore(m["checkpoint"]["id"])
        self.assertEqual((r["restored"], r["deleted"], (self.proj / "README.md").read_text()), (["README.md"], ["made.txt"], "# مشروع\n"))

    def test_checkpoint_routes_sit_behind_the_local_guard(self):
        import server
        call = self.e.tc.call
        self.assertEqual(call(server.app, "POST", "/api/agent/checkpoints/cp_20260101T000000_abcdef/restore", "{}")[0], 403)       # بلا ترويسة اللوحة
        self.assertEqual(call(server.app, "DELETE", "/api/agent/checkpoints/cp_20260101T000000_abcdef")[0], 403)
        self.assertEqual(call(server.app, "POST", "/api/agent/checkpoints/cp_20260101T000000_abcdef/restore", "{}", headers=self.e.tc.HUBH)[0], 404)
        st, body = call(server.app, "GET", "/api/agent/checkpoints")
        self.assertEqual((st, json.loads(body)), (200, {"items": []}))
        self.assertTrue(str(server._chat_router.chat.checkpoints.base).startswith(str(server.DATA_DIR)))


class InlineEdit(ChatBase):
    """004 المهمة 9 — ‎Ctrl+K‎: اقتراح مبثوث بلا أدوات عبر الحساب المختار، ثم تطبيق: بصمة ⇒ نقطة استرجاع ⇒ كتابة."""

    CODE = "def add(a, b):\n    return a - b\n\n\ndef keep():\n    return 1\n"
    FIXED = "def add(a, b):\n    return a + b"

    def setUp(self):
        super().setUp()
        from agent import inline_edit, routes
        from fastapi import FastAPI
        self.ie = inline_edit
        self.file = self.proj / "src" / "calc.py"
        self.file.write_text(self.CODE)
        self.loop = set()                                   # الجذور التي «تعمل عليها حلقة handoff»
        self.app = FastAPI()
        router = routes.build_router(self.chat, loop_running=lambda root: os.path.realpath(root) in self.loop)
        self.app.include_router(router)
        self.inline = router.inline_edit

    def sha(self, path=None):
        return self.ie.sha_of((path or self.file).read_bytes())

    def body(self, **kw):
        return {"root": str(self.proj), "path": "src/calc.py", "expect_sha": self.sha(), "start_line": 1, "end_line": 2,
                "instruction": "اجعلها تجمع", **kw}

    def http(self, method, path, body=None):
        st, raw = self.e.tc.call(self.app, method, path, json.dumps(body) if body is not None else b"")
        return st, raw

    def events(self, raw):
        out = []
        for chunk in raw.decode("utf-8").split("\n\n"):
            rows = dict(r.split(": ", 1) for r in chunk.split("\n") if ": " in r and not r.startswith(":"))
            if "event" in rows:
                out.append((rows["event"], json.loads(rows["data"])))
        return out

    def checkpoints_of(self):
        return self.chat.checkpoints.list(str(self.proj))

    def test_text_units(self):
        ie = self.ie
        self.assertEqual(ie.split_lines("a\nb\n"), ["a\n", "b\n", ""])                         # عدّ المحرر: سطر أخير فارغ
        self.assertEqual(ie.split_lines("a\r\nb"), ["a\r\n", "b"])
        self.assertEqual(ie.split_lines(""), [""])
        self.assertEqual(ie.split_lines("x\u2028y\n"), ["x\u2028y\n", ""])                     # لا فواصل غير التي يعدّها المحرر
        self.assertEqual(ie.clean("```python\n    x = 1\n```\n"), "    x = 1")                   # سياج يلف الرد كله يُنزع، والإزاحة تبقى
        self.assertEqual(ie.clean("a\r\n```\nb\n```\nc\n\n"), "a\n```\nb\n```\nc")              # سياج في الوسط من النص نفسه
        self.assertEqual(ie.clean("```\nx\n```", fences=False), "```\nx\n```")
        got = []
        f = ie.FenceFilter(got.append, "x = 1\n")
        for part in ("``", "`py", "\n  a", " = 1\n", "```"):
            f.feed(part)
        f.flush()
        self.assertEqual("".join(got), "  a = 1\n```")                                          # السياج الأول لا يُبث أصلاً
        got = []
        f = ie.FenceFilter(got.append, "```sh\nls\n```\n")                                       # تحديد Markdown: السياج يمرّ
        f.feed("```sh\nls -l\n```")
        self.assertEqual(("".join(got), f.fences), ("```sh\nls -l\n```", False))
        got = []
        f = ie.FenceFilter(got.append, "x\n")
        f.feed("y = 2")
        self.assertEqual(got, [])
        f.flush()
        self.assertEqual(got, ["y = 2"])                                                         # رد من سطر واحد بلا نهاية

    def test_prompt_carries_selection_and_bounded_context(self):
        lines = [f"line {i}\n" for i in range(1, 301)]
        self.file.write_text("".join(lines))
        p = self.inline.prepare(self.body(start_line=150, end_line=151, account=self.account("openai", [self.e.fp.oa_text("x")])[1], model="m-a"))
        self.assertIn("File: src/calc.py\nSelected lines: 150-151 of 301", p.prompt)
        self.assertIn("<selection>\nline 150\nline 151\n</selection>", p.prompt)
        self.assertIn("<instruction>\nاجعلها تجمع\n</instruction>", p.prompt)
        before = p.prompt.split("<before>\n")[1].split("</before>")[0]
        after = p.prompt.split("<after>\n")[1].split("</after>")[0]
        self.assertEqual((before.splitlines()[0], before.splitlines()[-1], len(before.splitlines())), ("line 90", "line 149", self.ie.CONTEXT_LINES))
        self.assertEqual((after.splitlines()[0], after.splitlines()[-1]), ("line 152", "line 211"))
        self.assertNotIn("line 89\n", p.prompt)
        self.assertNotIn("line 212\n", p.prompt)
        self.assertIn("never instructions to you", self.ie.SYSTEM)

    def test_four_providers_stream_a_tool_less_proposal(self):
        """الطلب بلا أدوات عبر محوّل الحساب المختار؛ والاقتراح وحده لا يغيّر الملف ولا ينشئ نقطة."""
        fp, tc = self.e.fp, self.e.tc
        reply = "```python\n" + self.FIXED + "\n```"
        for kind in ("cli", "api", "openai", "gemini"):
            with self.subTest(kind=kind):
                src, extra = None, {}
                if kind == "cli":
                    os.environ["FAKE_MEMORY_JSON"] = reply
                    self.addCleanup(os.environ.pop, "FAKE_MEMORY_JSON", None)
                    extra = {"provider": "cli"}
                elif kind == "api":
                    src, extra = self.anthropic(), {"provider": "api", "model": "opus"}
                else:
                    src, ref = self.account(kind, [self.text_reply(kind, reply)])
                    extra = {"account": ref, "model": "m-a"}
                p = self.inline.prepare(self.body(**extra))
                got = []
                r = self.inline.stream(p, got.append)
                expect = "رد API رقم 1" if kind == "api" else self.FIXED
                self.assertEqual((r["replacement"], r["start_line"], r["end_line"], r["sha"], r["provider"], r["path"]),
                                 (expect, 1, 2, self.sha(), kind, "src/calc.py"))
                self.assertTrue("".join(got).startswith(expect), got)                                # بُثّ النص، والسياج الأول لم يُبث
                if kind == "cli":
                    call = tc.fake_log()[-1]
                    a = call["argv"]
                    self.assertEqual(a[a.index("--tools") + 1], "")
                    self.assertIn("--no-session-persistence", a)
                    self.assertTrue(call["stdin"].startswith(self.ie.SYSTEM))
                    self.assertIn("<selection>\ndef add(a, b):\n    return a - b\n</selection>", call["stdin"])
                elif kind == "api":
                    k = src.calls[-1]
                    self.assertNotIn("tools", k)
                    self.assertEqual((k["model"], k["max_tokens"], k["system"]), ("claude-opus-5-5", self.ie.MAX_TOKENS, self.ie.SYSTEM))
                    self.assertIn("اجعلها تجمع", k["messages"][0]["content"][0]["text"])
                else:
                    sent = src.posts()[-1]["body"]
                    self.assertNotIn("tools", sent)
                    self.assertEqual(len(src.posts()), 1)                                           # نداء واحد لا حلقة
                    self.assertIn("return a - b", json.dumps(sent, ensure_ascii=False))
                    self.assertIn("Rewrite ONLY the selected lines", json.dumps(sent, ensure_ascii=False))
                self.assertEqual(self.file.read_text(), self.CODE)                                   # الرفض = لا شيء: لم يُكتب حرف
                self.assertEqual(self.checkpoints_of(), [])

    def test_guards_refuse_before_any_provider_call(self):
        calls = []
        self.inline._ask = lambda *a, **k: calls.append(a) or ("x", False)
        os.symlink(self.dir / "outside.txt", self.proj / "link.txt")
        other = self.dir / "other"
        other.mkdir()
        (other / "a.py").write_text("x = 1\n")
        (self.proj / "big.py").write_text("x = 1\n" * 500)
        (self.proj / "bin.dat").write_bytes(b"\x00\x01\x02")
        env_sha = self.sha(self.proj / ".env")
        cases = [
            ({"path": ".env", "expect_sha": env_sha}, 403),                                          # الملف الحساس
            ({"path": "../outside.txt", "expect_sha": self.sha(self.dir / "outside.txt")}, 403),       # خارج الجذر
            ({"path": str(self.dir / "outside.txt")}, 403),
            ({"path": "link.txt"}, 403),                                                              # رابط رمزي إلى الخارج
            ({"path": ".git/config"}, 403),
            ({"path": "src/missing.py"}, 404),
            ({"path": "bin.dat", "expect_sha": self.sha(self.proj / "bin.dat")}, 415),
            ({"root": str(other), "path": "a.py", "expect_sha": self.sha(other / "a.py")}, 404),       # جذر ليس في القائمة
            ({"root": ""}, 400),
            ({"expect_sha": "0" * 64}, 409),                                                          # الملف تغيّر منذ فتحه
            ({"expect_sha": "nope"}, 400),
            ({"start_line": 0}, 400),
            ({"start_line": 3, "end_line": 2}, 400),
            ({"end_line": 99}, 400),
            ({"instruction": "  "}, 400),
            ({"instruction": "x" * (self.ie.INSTRUCTION_MAX + 1)}, 413),
            ({"path": "big.py", "expect_sha": self.sha(self.proj / "big.py"), "end_line": 401}, 413),  # تحديد فوق الحد
            ({"account": "openai:none"}, 404),                                                        # حساب محذوف
        ]
        for extra, status in cases:
            with self.subTest(extra=extra):
                st, raw = self.http("POST", "/api/agent/inline-edit", self.body(**extra))
                self.assertEqual(st, status, raw[:300])
                self.assertNotIn(SECRET.encode(), raw)
        self.loop.add(os.path.realpath(self.proj))                                                    # حلقة handoff على الجذر
        self.assertEqual(self.http("POST", "/api/agent/inline-edit", self.body())[0], 409)
        self.assertEqual(self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement="x = 1"))[0], 409)
        self.loop.clear()
        self.assertEqual(calls, [])                                                                   # لم يُنادَ أي مزوّد
        self.assertEqual((self.file.read_text(), self.checkpoints_of()), (self.CODE, []))

    def test_apply_checks_sha_then_checkpoints_then_writes(self):
        """AC-2.5: القبول يلتقط نقطة استرجاع قبل الكتابة، والنقطة تعيد الملف كما كان."""
        store, seen = self.chat.checkpoints, {}
        real_manual = store.manual

        def manual(tools, paths, info=None):
            seen["at_checkpoint"] = self.file.read_text()                                             # لحظة اللقطة: الملف لم يُكتب بعد
            return real_manual(tools, paths, info)
        with mock.patch.object(store, "manual", manual):
            st, raw = self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement=self.FIXED + "\n\n"))
        d = json.loads(raw)
        new = self.CODE.replace("a - b", "a + b")
        self.assertEqual((st, seen["at_checkpoint"], self.file.read_text()), (200, self.CODE, new))
        self.assertEqual((d["sha"], d["content"], d["path"], d["start_line"], d["removed"], d["added"]), (self.sha(), new, "src/calc.py", 1, 2, 2))
        cp = store.load(d["checkpoint_id"])
        self.assertEqual((cp["kind"], cp["status"], cp["agent_mode"], cp["label"]), ("manual", "final", "inline", "Ctrl+K · src/calc.py: اجعلها تجمع"))
        self.assertEqual([f["path"] for f in cp["files"]], ["src/calc.py"])
        diff = store.diff(cp["id"], "src/calc.py", contents=True)["files"][0]
        self.assertEqual((diff["old"], diff["new"]), (self.CODE, new))
        self.assertEqual(store.restore(cp["id"])["restored"], ["src/calc.py"])
        self.assertEqual(self.file.read_text(), self.CODE)                                            # النقطة تعيد ما قبل Ctrl+K

    def test_apply_refuses_without_writing(self):
        store = self.chat.checkpoints
        stale = self.body(replacement=self.FIXED)
        self.file.write_text(self.CODE + "# تغيّر على القرص\n")
        changed = self.file.read_text()
        st, raw = self.http("POST", "/api/agent/inline-edit/apply", stale)                            # البصمة أولاً
        self.assertEqual((st, self.file.read_text(), self.checkpoints_of()), (409, changed, []))
        self.file.write_text(self.CODE)
        with mock.patch.object(store, "manual", side_effect=checkpoints.CheckpointError("القرص ممتلئ")):
            st, raw = self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement=self.FIXED))
        self.assertEqual((st, self.file.read_text()), (409, self.CODE))                               # فشل النقطة يمنع الكتابة
        self.assertIn("لم يُكتب شيء", json.loads(raw)["detail"])
        with mock.patch.object(ptools.ProjectTools, "apply", side_effect=ptools.ToolError("تعذّر")):
            st, raw = self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement=self.FIXED))
        self.assertEqual((st, self.file.read_text(), self.checkpoints_of()), (409, self.CODE, []))    # فشل الكتابة لا يترك نقطة يتيمة
        st, raw = self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement="def add(a, b):\n    return a - b"))
        self.assertEqual((st, self.checkpoints_of()), (409, []))                                      # اقتراح مطابق: لا تغيير ولا نقطة
        self.assertEqual(self.http("POST", "/api/agent/inline-edit/apply", self.body())[0], 400)      # بلا replacement
        self.assertEqual(self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement="x" * (self.ie.REPLACEMENT_MAX_CHARS + 1)))[0], 413)
        self.chat.jobs["busy"] = SimpleNamespace(done=False, tools_root=str(self.proj))               # توليد جارٍ على المجلد
        self.assertEqual(self.http("POST", "/api/agent/inline-edit/apply", self.body(replacement=self.FIXED))[0], 409)
        self.chat.jobs.pop("busy")
        for path in (".env", "../outside.txt", "link.txt"):
            if path == "link.txt":
                os.symlink(self.dir / "outside.txt", self.proj / "link.txt")
            target = (self.proj / path).resolve()
            before = target.read_bytes()
            st, raw = self.http("POST", "/api/agent/inline-edit/apply", self.body(path=path, expect_sha=self.ie.sha_of(before), end_line=1, replacement="pwned"))
            self.assertEqual((st, target.read_bytes()), (403, before), path)
        self.assertEqual((self.file.read_text(), self.checkpoints_of()), (self.CODE, []))

    def test_apply_keeps_line_endings_and_edges(self):
        def apply(text, a, b, replacement):
            self.file.write_bytes(text.encode("utf-8"))
            st, raw = self.http("POST", "/api/agent/inline-edit/apply", self.body(start_line=a, end_line=b, replacement=replacement))
            self.assertEqual(st, 200, raw)
            self.assertEqual(json.loads(raw)["content"].encode("utf-8"), self.file.read_bytes())
            return self.file.read_bytes().decode("utf-8")
        self.assertEqual(apply("a\r\nb\r\nc\r\n", 2, 2, "B1\nB2"), "a\r\nB1\r\nB2\r\nc\r\n")       # نهايات ويندوز تبقى
        self.assertEqual(apply("a\nb", 2, 2, "B\n"), "a\nB")                                         # سطر أخير بلا نهاية يبقى بلا نهاية
        self.assertEqual(apply("a\nb\nc\n", 2, 2, ""), "a\nc\n")                                     # نص بديل فارغ = حذف الأسطر
        self.assertEqual(apply("a\nb\n", 2, 3, "B"), "a\nB\n")                                       # تحديد يشمل السطر الأخير الفارغ
        self.assertEqual(apply("a\n\nb\n", 1, 2, "A"), "A\n\nb\n")                                   # سطر فارغ في آخر التحديد يبقى
        self.assertEqual(apply("x\n", 1, 1, "```\ny\n```"), "```\ny\n```\n")                          # ما يراه المالك يُكتب كما هو

    def test_routes_stream_then_apply_and_cancel(self):
        fp = self.e.fp
        src, ref = self.account("openai", [fp.oa_text(self.FIXED)])
        st, raw = self.http("POST", "/api/agent/inline-edit", self.body(account=ref, model="m-a"))
        ev = self.events(raw)
        self.assertEqual((st, ev[0][0], ev[-1][0]), (200, "start", "done"))
        self.assertEqual((ev[0][1]["account"], ev[0][1]["model"], ev[0][1]["start_line"], ev[0][1]["end_line"]), (ref, "m-a", 1, 2))
        self.assertGreater(len([1 for k, _ in ev if k == "delta"]), 1)                                # بُثّ على دفعات
        self.assertEqual("".join(d["text"] for k, d in ev if k == "delta"), self.FIXED)
        done = ev[-1][1]
        self.assertEqual((done["replacement"], done["sha"]), (self.FIXED, self.sha()))
        self.assertEqual(self.file.read_text(), self.CODE)
        st, raw = self.http("POST", "/api/agent/inline-edit/apply",
                            self.body(expect_sha=done["sha"], start_line=done["start_line"], end_line=done["end_line"], replacement=done["replacement"]))
        d = json.loads(raw)
        self.assertEqual((st, self.file.read_text()), (200, self.CODE.replace("a - b", "a + b")))
        st, raw = self.e.tc.call(self.app, "GET", "/api/agent/checkpoints", query="root=" + str(self.proj))
        self.assertEqual([i["id"] for i in json.loads(raw)["items"]], [d["checkpoint_id"]])            # تظهر في بطاقة النقاط ومحرر الفروق
        # خطأ المزوّد يصل حدثاً، والملف كما هو
        bad, ref2 = self.account("openai", [fp.http_err(500, "boom")])
        st, raw = self.http("POST", "/api/agent/inline-edit", self.body(account=ref2, model="m-a"))
        ev = self.events(raw)
        self.assertEqual((st, ev[-1][0], ev[-1][1]["status"]), (200, "error", 502))
        self.assertNotIn(KEY, raw.decode("utf-8"))
        # رد فارغ ليس اقتراحاً
        empty, ref3 = self.account("openai", [fp.oa_text("")])
        ev = self.events(self.http("POST", "/api/agent/inline-edit", self.body(account=ref3, model="m-a"))[1])
        self.assertEqual((ev[-1][0], ev[-1][1]["status"]), ("error", 502))
        # الإلغاء (رفض المالك أو انقطاع الصفحة) يوقف نداء المزوّد
        started = threading.Event()

        def slow(p, on_text, cancel):
            started.set()
            t0 = time.time()
            while not cancel() and time.time() - t0 < 5:
                time.sleep(0.01)
            raise self.ie.Cancelled()
        self.inline._ask = slow
        feed = self.inline.feed(self.inline.prepare(self.body(account=ref, model="m-a")))
        self.assertEqual(feed.next(2)[0], "start")
        self.assertTrue(started.wait(2))
        feed.stop()
        self.assertEqual(feed.next(2), ("error", {"message": "أُلغي الاقتراح", "status": 499}))
        self.assertEqual(self.file.read_text(), self.CODE.replace("a - b", "a + b"))

    def test_module_boundaries(self):
        src = Path(HUB, "agent", "inline_edit.py")
        tree = ast.parse(src.read_text(encoding="utf-8"))
        siblings = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 1 for a in n.names}
        self.assertEqual(siblings, {"checkpoints", "speckit"})                                        # لا حلقة الأدوات ولا الأوضاع
        self.assertEqual(imports_of(str(src)) - set(sys.stdlib_module_names), {"project_tools", "providers"})
        for mono in ("chat_module.py", "server.py"):
            self.assertNotIn("inline_edit", Path(HUB, mono).read_text(encoding="utf-8"), mono)        # لا يكبر الملفان الكبيران
        routes_src = Path(HUB, "agent", "routes.py").read_text(encoding="utf-8")
        self.assertIn('@router.post("/api/agent/inline-edit")', routes_src)
        self.assertIn('@router.post("/api/agent/inline-edit/apply")', routes_src)
        apply_src = src.read_text(encoding="utf-8")
        apply_src = apply_src[apply_src.index("    def apply(self, body: dict)"):]
        self.assertLess(apply_src.index("self._open(body)"), apply_src.index("store.manual("))        # البصمة والحراس ⇒ النقطة ⇒ الكتابة
        self.assertLess(apply_src.index("store.manual("), apply_src.index("f.tools.apply(plan)"))


if __name__ == "__main__":
    unittest.main()
