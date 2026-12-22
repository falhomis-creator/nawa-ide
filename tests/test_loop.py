"""حلقتا الأدوات (003 T4) — اختبار ذهبي: أجسام الطلبات والأحداث وحالة الدور النهائية لأدوار مرجعية.

سُجّل ‎tests/golden/loops.json‎ من الحلقتين كما كانتا في 002 (‎agent/loop.py‎ و ‎agent/anthropic_loop.py‎ قبل التوحيد)، ويُقارن
به بعد التوحيد حرفياً: لا تغيير في جسم طلب، ولا في حدث، ولا في نص خطأ، ولا في حساب الاستهلاك والتكلفة.
كله offline: محوّل وعميل Anthropic مكتوبان بسيناريو، ومنفّذ أدوات وهمي — لا شبكة ولا أوامر.

إعادة التسجيل (عند تغيير مقصود فقط):  NAWA_GOLDEN=write .venv/bin/python -m unittest tests.test_loop"""
import copy
import dataclasses
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chat_module as cm                                    # noqa: E402
from agent import anthropic_loop, loop                      # noqa: E402
from providers.base import Adapter, Account, BlockWriter, Cancelled, ProviderError, RoundResult, TurnRequest   # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "golden" / "loops.json"
TOOLS = [{"name": "read_file", "description": "قراءة ملف", "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}},
         {"name": "edit_file", "description": "تعديل ملف", "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}}]
USER = [{"role": "user", "content": [{"type": "text", "text": "اقرأ الملف ثم لخّصه"}]}]
U = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 40}


def text(s):
    return {"type": "text", "text": s}


def use(i, name="read_file", **inp):
    return {"type": "tool_use", "id": f"call_{i}", "name": name, "input": inp or {"path": f"f{i}.py"}}


def think(sig, s="تفكير"):
    return {"type": "thinking", "thinking": s, "signature": sig}


def new_job(provider="openai", model="m-1"):
    return cm.Job("conv", provider, model, "high", "u1", "a1", 2)


def make_exec(job, max_rounds, cancel_on=None):
    """منفّذ وهمي بعقد ‎executor.exec_tool_calls‎: ⇒ (نتائج، بلغ السقف؟)؛ cancel_on: رقم النداء الذي «يوقف» المالك عنده."""
    n = {"calls": 0}

    def exec_calls(calls):
        n["calls"] += 1
        if cancel_on == n["calls"]:
            job.cancel = True
        results = [{"type": "tool_result", "tool_use_id": c["id"], "content": f"نتيجة {c['name']} #{n['calls']}", "is_error": False} for c in calls]
        for r in results:
            job.on_tool_result(r)
        return results, n["calls"] >= max_rounds
    return exec_calls


def state(job):
    return {k: getattr(job, k) for k in ("error", "error_kind", "retry_after", "stop_reason", "real_model", "raw_final", "tool_limit", "rounds",
                                         "usage", "cost", "prefix_hash", "binding_retry", "warnings", "blocks", "cancel")}


def snap(requests, job, raised=None):
    return json.loads(json.dumps({"requests": requests, "events": job.events, "job": state(job), "raised": raised}, ensure_ascii=False))


# ── محوّل بسيناريو ───────────────────────────────────────────────────────────────────────────────────
class ScriptAdapter(Adapter):
    """كل نداء ‎stream‎ يستهلك خطوة: ‎blocks/stop/usage/model/cost‎ · ‎part‎ (استهلاك جزئي) · ‎raise‎ · ‎notice‎ · ‎cancel‎."""

    def __init__(self, job, steps):
        super().__init__(Account(id="x", provider="openai", label="وهمي"), "k")
        self.job, self.steps, self.requests = job, list(steps), []

    def list_models(self):
        return []

    def stream(self, req, sink, part, cancel=lambda: False, on_open=lambda h: None, notice=lambda t: None):
        self.requests.append(copy.deepcopy(dataclasses.asdict(req)))
        st = self.steps.pop(0)
        on_open(SimpleNamespace(close=lambda: None))
        sink.on_message_start(st.get("model", "served-1"))
        if st.get("notice"):
            notice(st["notice"])
        part.update(st.get("part") or {})
        if st.get("cancel"):
            self.job.cancel = True
        if st.get("raise"):
            raise st["raise"]
        w = BlockWriter(sink)
        for b in st["blocks"]:
            if b["type"] == "text":
                w.text(b["text"])
            elif b["type"] == "thinking":
                w.thinking(b["thinking"])
            else:
                w.stop(w.start(dict(b)))
        w.close_all()
        return RoundResult(blocks=copy.deepcopy(st["blocks"]), stop_reason=st.get("stop", "end_turn"), usage=dict(st.get("usage", U)),
                           model=st.get("model", "served-1"), cost=st.get("cost"))


def adapter_turn(steps, tools=TOOLS, max_rounds=3, cancel_on=None, price=lambda usage, model: 0.001, expect_raise=None):
    job = new_job()
    ad = ScriptAdapter(job, steps)
    req = TurnRequest(model="m-1", system="نظام", messages=copy.deepcopy(USER), tools=copy.deepcopy(tools), effort="high")
    raised = None
    try:
        loop.run_turn(job, ad, req, make_exec(job, max_rounds, cancel_on), max_rounds, price)
    except Exception as e:      # noqa: BLE001 — يُسجَّل نوعه في الذهبي
        raised = type(e).__name__
    return snap(ad.requests, job, raised)


# ── عميل Anthropic بسيناريو ──────────────────────────────────────────────────────────────────────────
class D(dict):
    __getattr__ = dict.get

    def model_dump(self, **kw):
        return {k: v for k, v in self.items() if v is not None}


class FakeAnthropic:
    class AuthenticationError(Exception):
        pass

    class RateLimitError(Exception):
        def __init__(self, message):
            super().__init__(message)
            self.message = message

    class APIStatusError(Exception):
        def __init__(self, message, status_code=400):
            super().__init__(message)
            self.status_code, self.message = status_code, message

    class APIConnectionError(Exception):
        pass


SIG_ERR = "messages.1.content.0: Invalid `signature` in `thinking` block. The block is bound to a different conversation."


class ScriptStream:
    def __init__(self, job, st, kw):
        self.job, self.st, self.model = job, st, st.get("model", kw["model"])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        pass

    def __iter__(self):
        S, st = SimpleNamespace, self.st
        if st.get("cancel_before"):
            return
        yield S(type="message_start", message=S(model=self.model, usage=D(st.get("start_usage") or {"input_tokens": 100, "output_tokens": 1})))
        for i, b in enumerate(st["blocks"]):
            if st.get("cancel_at") == i:
                self.job.cancel = True
            if st.get("raise_at") == i:
                raise st["raise_exc"]
            start = {"type": b["type"]} if b["type"] != "tool_use" else {"type": "tool_use", "id": b["id"], "name": b["name"]}
            yield S(type="content_block_start", index=i, content_block=D(start))
            if b["type"] == "text":
                yield S(type="content_block_delta", index=i, delta=D(type="text_delta", text=b["text"]))
            elif b["type"] == "thinking":
                yield S(type="content_block_delta", index=i, delta=D(type="thinking_delta", thinking=b["thinking"]))
                yield S(type="content_block_delta", index=i, delta=D(type="signature_delta", signature=b["signature"]))
            elif b["type"] == "tool_use":
                yield S(type="content_block_delta", index=i, delta=D(type="input_json_delta", partial_json=json.dumps(b["input"], ensure_ascii=False)))
            yield S(type="content_block_stop", index=i)
        yield S(type="message_delta", usage=S(output_tokens=(st.get("usage") or U)["output_tokens"]))

    def get_final_message(self):
        st = self.st
        usage = st.get("usage", U)
        return D(content=[D(copy.deepcopy(b)) for b in st["blocks"]], usage=D(usage) if usage else None, stop_reason=st.get("stop", "end_turn"),
                 model=self.model, stop_details=D(category=st["category"]) if st.get("category") else None)


class ScriptClient:
    def __init__(self, job, steps):
        self.job, self.steps, self.requests = job, list(steps), []
        self.messages = SimpleNamespace(stream=lambda **kw: self._open("messages", kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: self._open("beta", kw)))

    def _open(self, channel, kw):
        self.requests.append({"channel": channel, **copy.deepcopy(kw)})
        st = self.steps.pop(0)
        if st.get("cancel_open"):
            self.job.cancel = True
        if st.get("raise"):
            raise st["raise"]
        return ScriptStream(self.job, st, kw)


def anthropic_turn(steps, tools=TOOLS, model="claude-sonnet-4-5", max_rounds=3, cancel_on=None, history=None, with_exec=True,
                   price=lambda usage, model: 0.002):
    job = new_job("api", model)
    client = ScriptClient(job, steps)
    system = [{"type": "text", "text": "نظام", "cache_control": {"type": "ephemeral"}}]
    kw = dict(model=model, max_tokens=1000, system=system, thinking={"type": "adaptive", "display": "summarized"})
    if tools:
        kw["tools"] = copy.deepcopy(tools)
    head = anthropic_loop.prefix_head(system, kw.get("tools"))
    messages = copy.deepcopy(history or []) + copy.deepcopy(USER)
    raised = None
    try:
        anthropic_loop.run_turn(job, FakeAnthropic, client, model, kw, messages, head, make_exec(job, max_rounds, cancel_on) if with_exec else None,
                                max_rounds, price)
    except Exception as e:      # noqa: BLE001 — يُسجَّل نوعه في الذهبي
        raised = type(e).__name__
    return snap(client.requests, job, raised)


HISTORY = [{"role": "user", "content": [text("سؤال سابق")]}, {"role": "assistant", "content": [think("sig-old"), text("جواب سابق")]}]

SCENARIOS = {
    # ── المحوّلات (OpenAI-compat و Gemini) ───────────────────────────────────────────────────────────
    "adapter/text": lambda: adapter_turn([{"blocks": [think("", "أفكر"), text("الجواب")]}]),
    "adapter/two-tool-rounds": lambda: adapter_turn([
        {"blocks": [text("سأقرأ"), use(1)], "stop": "tool_use"},
        {"blocks": [use(2), use(3, "edit_file")], "stop": "tool_use", "usage": {"input_tokens": 300, "output_tokens": 30}},
        {"blocks": [text("الخلاصة")]}], max_rounds=5),
    "adapter/limit-then-final": lambda: adapter_turn([
        {"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [use(2)], "stop": "tool_use"}, {"blocks": [text("ما وصلت إليه")]}], max_rounds=2),
    "adapter/limit-ignored": lambda: adapter_turn([
        {"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [use(2)], "stop": "tool_use"}], max_rounds=1),
    "adapter/cancel-during-tools": lambda: adapter_turn([{"blocks": [text("سأقرأ"), use(1)], "stop": "tool_use"}], cancel_on=1),
    "adapter/cancel-mid-round": lambda: adapter_turn([
        {"blocks": [use(1)], "stop": "tool_use"},
        {"part": {"input_tokens": 50, "output_tokens": 3}, "cancel": True, "raise": Cancelled()}]),
    "adapter/cancel-returned": lambda: adapter_turn([{"blocks": [text("جزء")], "cancel": True, "stop": "refusal"}]),
    "adapter/refusal": lambda: adapter_turn([{"blocks": [text("لا أستطيع")], "stop": "refusal"}]),
    "adapter/refusal-empty": lambda: adapter_turn([{"blocks": [], "stop": "refusal"}]),
    "adapter/empty": lambda: adapter_turn([{"blocks": [think("", "فكّرت فقط")]}]),
    "adapter/max-tokens": lambda: adapter_turn([{"blocks": [think("", "طويل")], "stop": "max_tokens"}]),
    "adapter/tool-without-tools": lambda: adapter_turn([{"blocks": [use(1)], "stop": "tool_use"}], tools=[]),
    "adapter/tool-use-without-calls": lambda: adapter_turn([{"blocks": [text("انتهيت")], "stop": "tool_use"}]),
    "adapter/provider-error": lambda: adapter_turn([
        {"blocks": [use(1)], "stop": "tool_use"},
        {"part": {"input_tokens": 70}, "raise": ProviderError("تجاوز الحد", kind="rate_limit", status=429, retry_after=12.5)}]),
    "adapter/provider-error-after-cancel": lambda: adapter_turn([{"cancel": True, "raise": ProviderError("انقطع", kind="network")}]),
    "adapter/unpriced": lambda: adapter_turn([{"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [text("تم")]}],
                                             price=lambda usage, model: None if usage.get("input_tokens") == 100 else 0.5),
    "adapter/given-cost": lambda: adapter_turn([{"blocks": [use(1)], "stop": "tool_use", "cost": 0.0123}, {"blocks": [text("تم")], "cost": 0.0077}],
                                               price=lambda usage, model: None),
    "adapter/no-usage": lambda: adapter_turn([{"blocks": [text("بلا استهلاك")], "usage": {}}]),
    "adapter/notice": lambda: adapter_turn([{"blocks": [text("تم")], "notice": "تجاهل المزوّد مستوى التفكير"}]),
    "adapter/unexpected-exception": lambda: adapter_turn([{"part": {"input_tokens": 9}, "raise": ValueError("خلل")}]),
    "adapter/input-error-popped": lambda: adapter_turn([
        {"blocks": [{**use(1), "input_error": "JSON تالف"}], "stop": "tool_use"}, {"blocks": [text("تم")]}]),
    # ── Anthropic ────────────────────────────────────────────────────────────────────────────────────
    "anthropic/text": lambda: anthropic_turn([{"blocks": [think("sig-1"), text("الجواب")]}], history=HISTORY),
    "anthropic/two-tool-rounds": lambda: anthropic_turn([
        {"blocks": [think("sig-1"), text("سأقرأ"), use(1)], "stop": "tool_use"},
        {"blocks": [use(2), use(3, "edit_file")], "stop": "tool_use", "usage": {"input_tokens": 300, "output_tokens": 30, "cache_creation_input_tokens": 7}},
        {"blocks": [text("الخلاصة")]}], max_rounds=5),
    "anthropic/limit-then-final": lambda: anthropic_turn([
        {"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [use(2)], "stop": "tool_use"}, {"blocks": [text("ما وصلت إليه")]}], max_rounds=2),
    "anthropic/limit-ignored": lambda: anthropic_turn([
        {"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [use(2)], "stop": "tool_use"}], max_rounds=1),
    "anthropic/cancel-during-tools": lambda: anthropic_turn([{"blocks": [text("سأقرأ"), use(1)], "stop": "tool_use"}], cancel_on=1),
    "anthropic/cancel-mid-round": lambda: anthropic_turn([
        {"blocks": [use(1)], "stop": "tool_use"},
        {"blocks": [text("جزء"), text("لن يصل")], "cancel_at": 1, "start_usage": {"input_tokens": 222, "output_tokens": 2}}]),
    "anthropic/cancel-between-rounds": lambda: anthropic_turn([
        {"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [text("لن يصل")], "cancel_open": True}]),
    "anthropic/refusal": lambda: anthropic_turn([{"blocks": [text("لا أستطيع")], "stop": "refusal", "category": "cyber"}]),
    "anthropic/refusal-plain": lambda: anthropic_turn([{"blocks": [], "stop": "refusal"}]),
    "anthropic/tool-use-without-exec": lambda: anthropic_turn([{"blocks": [use(1)], "stop": "tool_use"}], tools=None, with_exec=False),
    "anthropic/fallback-model": lambda: anthropic_turn([{"blocks": [text("من البديل")], "model": "claude-opus-5-5"}], model="claude-fable-5-2"),
    "anthropic/signature-retry": lambda: anthropic_turn([
        {"raise": FakeAnthropic.APIStatusError(SIG_ERR, 400)}, {"blocks": [think("sig-2"), text("بعد التجريد"), use(1)], "stop": "tool_use"},
        {"blocks": [text("تم")]}], history=HISTORY),
    "anthropic/signature-twice": lambda: anthropic_turn([
        {"raise": FakeAnthropic.APIStatusError(SIG_ERR, 400)}, {"raise": FakeAnthropic.APIStatusError(SIG_ERR, 400)}], history=HISTORY),
    "anthropic/auth": lambda: anthropic_turn([{"raise": FakeAnthropic.AuthenticationError("401")}]),
    "anthropic/rate-limit": lambda: anthropic_turn([
        {"blocks": [use(1)], "stop": "tool_use"}, {"raise": FakeAnthropic.RateLimitError("حد الدقيقة")}]),
    "anthropic/overloaded": lambda: anthropic_turn([{"raise": FakeAnthropic.APIStatusError("Overloaded", 529)}]),
    "anthropic/bad-request": lambda: anthropic_turn([{"raise": FakeAnthropic.APIStatusError("max_tokens too large", 400)}]),
    "anthropic/connection": lambda: anthropic_turn([{"raise": FakeAnthropic.APIConnectionError("net")}]),
    "anthropic/connection-after-cancel": lambda: anthropic_turn([{"cancel_open": True, "raise": FakeAnthropic.APIConnectionError("net")}]),
    "anthropic/unexpected-exception": lambda: anthropic_turn([
        {"blocks": [text("جزء"), text("x")], "raise_at": 1, "raise_exc": ValueError("خلل"), "start_usage": {"input_tokens": 31, "output_tokens": 4}}]),
    "anthropic/exception-after-cancel": lambda: anthropic_turn([
        {"blocks": [text("جزء"), text("x")], "cancel_at": 0, "raise_at": 1, "raise_exc": RuntimeError("أُغلق البث")}]),
    "anthropic/no-final-usage": lambda: anthropic_turn([{"blocks": [text("تم")], "usage": None, "start_usage": {"input_tokens": 64, "output_tokens": 5}}]),
    "anthropic/unpriced": lambda: anthropic_turn([{"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [text("تم")]}], price=lambda usage, model: None),
}


class Golden(unittest.TestCase):
    maxDiff = None

    def test_reference_turns_match_the_recording(self):
        got = {name: run() for name, run in SCENARIOS.items()}
        if os.environ.get("NAWA_GOLDEN") == "write":
            GOLDEN.parent.mkdir(exist_ok=True)
            GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        want = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(sorted(got), sorted(want))
        for name in sorted(got):
            with self.subTest(name):
                self.assertEqual(got[name], want[name])

    def test_recording_covers_what_matters(self):
        """الذهبي نفسه: كل سيناريو سجّل طلباً، ومنها ما يثبت السقف والإيقاف وخطأ التوقيع والاستهلاك الجزئي."""
        g = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertTrue(all(s["requests"] for s in g.values()))
        self.assertEqual(g["adapter/limit-then-final"]["requests"][-1]["allow_tools"], False)
        self.assertEqual(g["anthropic/limit-then-final"]["requests"][-1]["tool_choice"], {"type": "none"})
        self.assertEqual(g["anthropic/fallback-model"]["requests"][0]["channel"], "beta")
        self.assertEqual(g["anthropic/text"]["requests"][0]["channel"], "messages")
        retry = g["anthropic/signature-retry"]
        self.assertTrue(retry["job"]["binding_retry"])
        self.assertIn("thinking", json.dumps(retry["requests"][0]["messages"][:2]))
        self.assertNotIn("sig-old", json.dumps(retry["requests"][1]["messages"]))
        self.assertIn("sig-2", json.dumps(retry["requests"][2]["messages"]))             # تفكير جولات هذا الدور يبقى
        self.assertEqual(g["anthropic/signature-twice"]["job"]["error"][:14], "خطأ API (400):")
        self.assertEqual(g["adapter/cancel-mid-round"]["job"]["usage"], {"input_tokens": 150, "output_tokens": 23, "cache_read_input_tokens": 40, "rounds": 2})
        self.assertEqual(g["anthropic/cancel-mid-round"]["job"]["usage"]["input_tokens"], 322)
        self.assertIsNone(g["adapter/unpriced"]["job"]["cost"])
        self.assertEqual(g["anthropic/unpriced"]["job"]["cost"], 0.0)
        self.assertEqual(g["adapter/unexpected-exception"]["raised"], "ValueError")
        self.assertEqual(g["anthropic/unexpected-exception"]["raised"], "ValueError")
        self.assertIsNone(g["anthropic/exception-after-cancel"]["raised"])
        self.assertEqual(g["adapter/provider-error"]["job"]["retry_after"], 12.5)
        self.assertIn("(cyber)", g["anthropic/refusal"]["job"]["error"])


class Shape(unittest.TestCase):
    """AC-2.2 و FR-202: حلقة الجولات في ملف واحد، والتواقيع العامة باقية أغلفةً."""

    def test_only_the_core_loops_over_rounds(self):
        import ast
        import inspect
        core, drv = inspect.getsource(loop), inspect.getsource(anthropic_loop)
        whiles = lambda src: [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.While)]  # noqa: E731
        self.assertEqual(len(whiles(core)), 1)                     # run_rounds وحدها
        self.assertEqual(whiles(drv), [])                          # سائق Anthropic بلا حلقة جولات
        runs = lambda src: [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "exec_calls"]  # noqa: E731
        self.assertEqual((len(runs(core)), len(runs(drv))), (1, 0))                # الأدوات تُنفَّذ من موضع واحد
        self.assertTrue(issubclass(anthropic_loop.AnthropicDriver, loop.Driver) and issubclass(loop.AdapterDriver, loop.Driver))

    def test_public_signatures_are_unchanged(self):
        import inspect
        self.assertEqual(list(inspect.signature(loop.run_turn).parameters), ["job", "adapter", "req", "exec_calls", "max_rounds", "price"])
        self.assertEqual(list(inspect.signature(anthropic_loop.run_turn).parameters),
                         ["job", "anthropic", "client", "model", "kw", "messages", "head", "exec_calls", "max_rounds", "price"])
        for name in ("prefix_head", "prefix_hash", "strip_thinking", "is_thinking_signature_error", "add_usage", "api_round", "_canon",
                     "FALLBACK_MODELS", "FALLBACK_BETA", "THINKING_TYPES"):
            self.assertTrue(hasattr(anthropic_loop, name), name)
        self.assertIs(anthropic_loop.add_usage, loop.add_usage)

    def test_caller_kw_is_not_copied(self):
        """طلب السقف الأخير يضع ‎tool_choice‎ في قاموس المنادي نفسه (كما قبل التوحيد)، و ‎cache_control‎ لا يُمسّ."""
        job = new_job("api", "claude-sonnet-4-5")
        client = ScriptClient(job, [{"blocks": [use(1)], "stop": "tool_use"}, {"blocks": [text("تم")]}])
        system = [{"type": "text", "text": "نظام", "cache_control": {"type": "ephemeral"}}]
        kw = dict(model="claude-sonnet-4-5", max_tokens=10, system=system, tools=copy.deepcopy(TOOLS), cache_control={"type": "ephemeral"})
        anthropic_loop.run_turn(job, FakeAnthropic, client, "claude-sonnet-4-5", kw, copy.deepcopy(USER), anthropic_loop.prefix_head(system, kw["tools"]),
                                make_exec(job, 1), 1, lambda u, m: 0.0)
        self.assertEqual(kw["tool_choice"], {"type": "none"})
        for req in client.requests:
            self.assertEqual(req["cache_control"], {"type": "ephemeral"})
            self.assertEqual(req["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("tool_choice", client.requests[0])


if __name__ == "__main__":
    unittest.main()
