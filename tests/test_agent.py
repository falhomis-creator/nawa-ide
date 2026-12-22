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
from agent import anthropic_loop, approvals, cli_gate, executor, loop, modes  # noqa: E402

SECRET = "SECRET_TOKEN_123"


class FakeJob:
    """ما تحتاجه agent/ من كائن الدور (chat_module.Job) لا أكثر."""

    def __init__(self, perm: str, root: str):
        self.cancel, self.rounds, self.env = False, 0, "wsl"
        self.tools, self.perm, self.tools_root = perm != "off", perm, root
        self.events, self.blocks, self.tool_calls, self.approvals = [], [], [], {}
        self.cli_tools, self.cli_cwd, self.cli_calls = None, None, {}
        self.agent_mode = ""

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


if __name__ == "__main__":
    unittest.main()
