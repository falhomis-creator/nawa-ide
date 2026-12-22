#!/usr/bin/env python3
"""اختبارات providers/ وربطها بالمحادثة والخادم — كلها دون شبكة خارجية (خوادم وهمية على 127.0.0.1، و claude وهمي):
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_providers
لا يُنفَّذ أي أمر طرفية هنا: ProjectTools.run_command مستبدلة بمسجِّل (ChatBase.setUp)، فيُختبر قرار الموافقة والرفض بلا تنفيذ."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import test_chat as tc  # noqa: E402 — يضبط البيئة المؤقتة و claude الوهمي قبل استيراد الخادم
from fake_providers import FakeServer, gm, http_err, oa, oa_text, oa_tools, rs  # noqa: E402
import archive_module as am  # noqa: E402
import chat_module as cm  # noqa: E402
import project_tools as ptools  # noqa: E402
from providers import gemini_api, openai_compat, openai_responses, transport  # noqa: E402
from providers.base import Account, Cancelled, NullSink, ProviderError, TurnRequest  # noqa: E402
from providers.registry import Registry, mask, normalize_base_url  # noqa: E402

KEY = "test-key-SUPERSECRETVALUE-9876"
transport.RETRY_BASE = 0.01


def tearDownModule():
    shutil.rmtree(tc.ROOT, ignore_errors=True)          # مجلد mkdtemp الذي أنشأه test_chat لهذه العملية


def user(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


class Rec(NullSink):
    """يسجل أحداث البث كما تصل إلى Job."""

    def __init__(self):
        self.ev = []

    def on_block_start(self, i, b):
        self.ev.append(("start", i, b["type"]))

    def on_delta(self, i, d):
        self.ev.append(("delta", i, d["type"]))

    def on_block_stop(self, i):
        self.ev.append(("stop", i))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="prov-", dir=tc.ROOT))
        self.servers = []
        openai_compat._LEARNED.clear()
        openai_responses._LEARNED.clear()
        gemini_api._LEARNED.clear()
        for k in [k for k in os.environ if k.startswith("FAKE_CLAUDE_") and k not in ("FAKE_CLAUDE_LOG", "FAKE_CLAUDE_SESSIONS")]:
            os.environ.pop(k)

    def tearDown(self):
        for s in self.servers:
            s.close()

    def serve(self, script):
        """script: دالة، أو قائمة ردود POST بالترتيب (و GET ⇒ قائمة نماذج)."""
        if isinstance(script, list):
            replies = list(script)

            def fn(req):
                if req["method"] == "GET":
                    return {"json": {"data": [{"id": "m-b"}, {"id": "m-a", "name": "Model A"}]}}
                return replies.pop(0) if len(replies) > 1 else replies[0]
        else:
            fn = script
        s = FakeServer(fn)
        self.servers.append(s)
        return s


# ══ السجل والتخزين ═══════════════════════════════════════════════════════════════════════════════════════
class RegistryTest(Base):
    def setUp(self):
        super().setUp()
        self.reg = Registry(self.dir)

    def test_crud_and_secret_isolation(self):
        s = self.serve([oa_text("x")])
        a = self.reg.add({"preset": "custom", "label": "خادمي", "base_url": s.url + "/chat/completions", "key": KEY})
        self.assertEqual((a["provider"], a["base_url"], a["key_set"], a["key_hint"], a["ready"]), ("openai", s.url, True, "…9876", True))
        self.assertNotIn("SUPERSECRET", (self.dir / "provider-accounts.json").read_text())
        self.assertIn("SUPERSECRET", (self.dir / "secrets.json").read_text())
        for f in ("secrets.json", "provider-accounts.json"):
            self.assertEqual(os.stat(self.dir / f).st_mode & 0o777, 0o600, f)
        self.assertEqual([p.name for p in self.dir.glob(".tmp-*")], [])
        self.assertNotIn("SUPERSECRET", json.dumps(self.reg.overview()))
        a = self.reg.patch(a["ref"], {"label": "آخر", "default_model": "org/model-1:free", "priority": 2})
        self.assertEqual((a["label"], a["default_model"], a["priority"], a["key_hint"]), ("آخر", "org/model-1:free", 2, "…9876"))
        self.assertFalse(self.reg.patch(a["ref"], {"enabled": False})["ready"])
        self.reg.patch(a["ref"], {"enabled": True})
        self.assertEqual(self.reg.delete_key(a["ref"])["key_set"], False)
        self.reg.patch(a["ref"], {"key": KEY})
        self.reg.delete(a["ref"])
        self.assertNotIn("SUPERSECRET", (self.dir / "secrets.json").read_text())
        with self.assertRaises(ProviderError) as cx:
            self.reg.get(a["ref"])
        self.assertEqual(cx.exception.status, 404)

    def test_validation(self):
        for body, needle in (({"preset": "nope"}, "مزوّد"), ({"preset": "openai"}, "المفتاح مطلوب"), ({"preset": "custom"}, "Base URL"),
                             ({"preset": "openai", "key": "bad key\nX-Evil: 1"}, "المفتاح"),
                             ({"preset": "custom", "base_url": "ftp://x/v1"}, "http"), ({"preset": "custom", "base_url": "http://example.com/v1"}, "https"),
                             ({"preset": "custom", "base_url": "https://u:p@example.com/v1"}, "اسم مستخدم"),
                             ({"preset": "ollama", "default_model": "a b"}, "الموديل")):
            with self.assertRaises(ProviderError, msg=str(body)) as cx:
                self.reg.add(body)
            self.assertIn(needle, str(cx.exception))
        self.assertEqual(normalize_base_url("http://192.168.1.9:11434/v1/"), "http://192.168.1.9:11434/v1")
        self.assertEqual(self.reg.add({"preset": "openai", "key": KEY, "base_url": "https://evil.example/v1"})["base_url"], "https://api.openai.com/v1")
        self.assertEqual((mask("short"), mask(None)), ("…", None))

    def test_changing_host_requires_the_key_again(self):
        a = self.reg.add({"preset": "custom", "base_url": "https://one.example/v1", "key": KEY})
        with self.assertRaises(ProviderError) as cx:
            self.reg.patch(a["ref"], {"base_url": "https://two.example/v1"})
        self.assertEqual(cx.exception.status, 409)
        self.assertEqual(self.reg.get(a["ref"]).base_url, "https://one.example/v1")
        self.assertEqual(self.reg.patch(a["ref"], {"base_url": "https://one.example/v2"})["base_url"], "https://one.example/v2")
        self.assertEqual(self.reg.patch(a["ref"], {"base_url": "https://two.example/v1", "key": KEY})["base_url"], "https://two.example/v1")

    def test_legacy_key_survives_and_corrupt_secrets_are_not_overwritten(self):
        (self.dir / "secrets.json").write_text('{"anthropic_api_key": "sk-ant-api03-LEGACYLEGACY1234", "other": 1}')
        legacy = next(a for a in self.reg.overview()["accounts"] if a["ref"] == "api:anthropic")
        self.assertEqual((legacy["ready"], legacy["key_hint"], legacy["managed_by"]), (True, "…1234", "chat-key"))
        a = self.reg.add({"preset": "gemini", "key": KEY})
        d = json.loads((self.dir / "secrets.json").read_text())
        self.assertEqual((d["anthropic_api_key"], d["other"], d["provider_keys"]), ("sk-ant-api03-LEGACYLEGACY1234", 1, {a["id"]: KEY}))
        for ref in ("api:anthropic", "cli:default"):
            with self.assertRaises(ProviderError):
                self.reg.delete(ref)
        (self.dir / "secrets.json").write_text("{broken")
        with self.assertRaises(ProviderError):
            self.reg.add({"preset": "gemini", "key": KEY})
        self.assertEqual((self.dir / "secrets.json").read_text(), "{broken")

    def test_unified_listing_reads_cli_accounts_without_touching_their_file(self):
        (self.dir / "accounts" / "work").mkdir(parents=True)
        raw = json.dumps({"accounts": [{"id": "default", "label": "D", "config_dir": "", "priority": 2, "enabled": True},
                                       {"id": "work", "label": "W", "config_dir": str(self.dir / "accounts" / "work"), "priority": 1},
                                       {"id": "evil", "label": "E", "config_dir": "/etc", "priority": 9}]})
        (self.dir / "accounts.json").write_text(raw)
        self.reg.add({"preset": "ollama"})
        self.reg.add({"preset": "anthropic", "key": "sk-ant-api03-SECONDSECOND"})
        self.assertEqual(sorted(a["ref"].split(":")[0] for a in self.reg.overview()["accounts"]), ["api", "api", "cli", "cli", "cli", "openai"])
        self.assertEqual(self.reg.cli_config_dir(self.reg.get("cli:work")), os.path.realpath(self.dir / "accounts" / "work"))
        with self.assertRaises(ProviderError):
            self.reg.cli_config_dir(self.reg.get("cli:evil"))
        self.assertEqual((self.dir / "accounts.json").read_text(), raw)

    def test_check_and_models(self):
        s = self.serve(lambda r: {"json": {"data": [{"id": "z"}, {"id": "a/b", "name": "AB"}]}} if r["headers"].get("authorization") == f"Bearer {KEY}"
                       else http_err(401, f"Incorrect API key provided: {r['headers'].get('authorization', '')[7:]}"))
        a = self.reg.add({"preset": "custom", "base_url": s.url, "key": KEY})
        c = self.reg.check(a["ref"])
        self.assertEqual((c["check"]["ok"], c["check"]["models"], c["account"]["models_count"]), (True, 2, 2))
        self.assertFalse(c["check"]["key_verified"])                                  # رابط مجهول: القائمة لا تثبت المفتاح
        n = len(s.requests)
        self.assertEqual([m["id"] for m in self.reg.models(a["ref"])["models"]], ["a/b", "z"])
        self.assertEqual(len(s.requests), n)                                          # من الحفظ
        self.reg.patch(a["ref"], {"key": "wrong-key-LEAKLEAKLEAK"})
        c = self.reg.check(a["ref"])["check"]
        self.assertEqual((c["ok"], c["kind"]), (False, "auth"))
        self.assertNotIn("LEAKLEAK", (self.dir / "provider-accounts.json").read_text())       # المزوّد أعاد المفتاح في رسالته


# ══ OpenAI-compat ════════════════════════════════════════════════════════════════════════════════════════
class OpenAICompatTest(Base):
    def adapter(self, server, preset="custom", key=KEY):
        return openai_compat.OpenAICompatAdapter(Account("t", "openai", "T", preset=preset, base_url=server.url), key)

    def req(self, **kw):
        return TurnRequest(**{"model": "m", "system": "sys", "messages": [user("hi")], **kw})

    def test_stream_blocks_usage_and_events(self):
        s = self.serve([oa_text("مرحباً بك هنا", think="أفكر في الجواب")])
        rec = Rec()
        r = self.adapter(s).stream(self.req(), rec, {})
        self.assertEqual(r.blocks, [{"type": "thinking", "thinking": "أفكر في الجواب"}, {"type": "text", "text": "مرحباً بك هنا"}])
        self.assertEqual((r.stop_reason, r.model), ("end_turn", "served-model"))
        self.assertEqual(r.usage, {"input_tokens": 60, "output_tokens": 20, "cache_read_input_tokens": 40})
        self.assertEqual([e for e in rec.ev if e[0] != "delta"], [("start", 0, "thinking"), ("stop", 0), ("start", 1, "text"), ("stop", 1)])
        q = s.requests[0]
        self.assertEqual((q["path"], q["headers"]["authorization"]), ("/v1/chat/completions", f"Bearer {KEY}"))
        self.assertEqual(q["body"]["messages"], [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}])
        self.assertNotIn("tools", q["body"])

    def test_history_translation(self):
        msgs = [{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}, {"type": "text", "text": "انظر"}]},
                {"role": "assistant", "content": [{"type": "thinking", "thinking": "T"}, {"type": "text", "text": "سأقرأ"},
                                                  {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "ا.md"}},
                                                  {"type": "tool_use", "id": "c2", "name": "list_dir", "input": {}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "نص", "is_error": False},
                                             {"type": "tool_result", "tool_use_id": "c2", "content": "لا", "is_error": True}]},
                {"role": "assistant", "content": [{"type": "text", "text": "تم"}]}, user("شكراً")]
        out = openai_compat.to_messages("S", msgs, "reasoning_content", with_tools=True)
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "tool", "tool", "assistant", "user"])
        self.assertEqual(out[1]["content"][0], {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}})
        self.assertEqual(json.loads(out[2]["tool_calls"][0]["function"]["arguments"]), {"path": "ا.md"})
        self.assertEqual((out[2]["reasoning_content"], out[5]["reasoning_content"]), ("T", ""))       # DeepSeek: كل الردود السابقة
        self.assertEqual((out[3]["tool_call_id"], out[4]["content"]), ("c1", "[tool error] لا"))
        self.assertNotIn("reasoning_content", openai_compat.to_messages("S", msgs)[2])
        t = openai_compat.to_tools(ptools.tool_defs("ask"))
        self.assertEqual([x["function"]["name"] for x in t], [d["name"] for d in ptools.tool_defs("ask")])
        self.assertEqual(t[0]["function"]["parameters"], ptools.tool_defs("ask")[0]["input_schema"])

    def test_parallel_tool_calls_and_quirks(self):
        s = self.serve([oa_tools(("c1", "read_file", {"path": "a"}), ("c2", "read_file", {"path": "b"}), text="أقرأ")])
        r = self.adapter(s).stream(self.req(tools=ptools.tool_defs("read")), Rec(), {})
        self.assertEqual([(b["id"], b["input"]) for b in r.blocks[1:]], [("c1", {"path": "a"}), ("c2", {"path": "b"})])
        self.assertEqual(r.stop_reason, "tool_use")

        def call(cid, p):       # كل الاستدعاءات بالفهرس 0، وقد تأتي بلا معرّف
            return oa({"tool_calls": [{"index": 0, **({"id": cid} if cid else {}), "function": {"name": "read_file", "arguments": json.dumps({"path": p})}}]})
        s = self.serve([{"sse": [call("x1", "a"), call("x2", "b"), oa(finish="stop"), "[DONE]"]}])
        r = self.adapter(s).stream(self.req(), Rec(), {})
        self.assertEqual(([b["input"]["path"] for b in r.blocks], r.stop_reason), (["a", "b"], "tool_use"))
        s = self.serve([{"sse": [call(None, "a"), oa(finish="tool_calls"), "[DONE]"]}])
        self.assertTrue(self.adapter(s).stream(self.req(), Rec(), {}).blocks[0]["id"])
        s = self.serve([oa_tools(("c1", "read_file", '{"path": "a'))])
        b = self.adapter(s).stream(self.req(), Rec(), {}).blocks[0]
        self.assertEqual((b["input"], b["input_error"]), ({}, '{"path": "a'))

    def test_effort_fallbacks_are_learned(self):
        def script(r):
            e = r["body"].get("reasoning_effort")
            if r["body"].get("tools") and e not in (None, "none"):
                return http_err(400, "Function tools with reasoning_effort are not supported for m in /v1/chat/completions.")
            return http_err(400, "Unsupported value: 'reasoning_effort' does not support 'max'") if e == "max" else oa_text("ok")
        s = self.serve(script)
        a, notes = self.adapter(s, "openai"), []
        a.stream(self.req(effort="max"), Rec(), {}, notice=notes.append)
        self.assertEqual([p["body"].get("reasoning_effort") for p in s.posts()], ["max", "high"])
        a.stream(self.req(effort="max"), Rec(), {})
        a.stream(self.req(effort="low"), Rec(), {})
        self.assertEqual([p["body"].get("reasoning_effort") for p in s.posts()[2:]], ["high", "low"])       # السقف المتعلَّم لا يرفع low
        s.requests.clear()
        notes.clear()
        for _ in range(2):
            a.stream(self.req(effort="medium", tools=ptools.tool_defs("read")), Rec(), {}, notice=notes.append)
        self.assertEqual([p["body"].get("reasoning_effort") for p in s.posts()], ["medium", "none", "none"])
        self.assertGreaterEqual(len(notes), 1)                                         # التنازل عن التفكير يظهر للمالك
        s = self.serve(lambda r: http_err(400, "Unknown field: stream_options") if "stream_options" in r["body"] else oa_text("ok"))
        self.assertEqual(self.adapter(s).stream(self.req(), Rec(), {}).stop_reason, "end_turn")

    def test_openrouter_reasoning_details_round_trip_and_cost(self):
        def d(**k):
            return oa({"reasoning_details": [{"type": "reasoning.text", "index": 0, **k}]})
        s = self.serve([{"sse": [d(text="خطوة "), d(text="أولى", signature="SIG"), oa({"content": "جواب"}), oa(finish="stop"),
                                 oa(usage={"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.0123}), "[DONE]"]}])
        a = self.adapter(s, "openrouter")
        r = a.stream(self.req(effort="low"), Rec(), {})
        self.assertEqual((r.cost, s.posts()[0]["body"]["reasoning"]), (0.0123, {"effort": "low"}))
        want = [{"type": "reasoning.text", "index": 0, "text": "خطوة أولى", "signature": "SIG"}]
        self.assertEqual(r.blocks[0]["details"], want)
        a.stream(self.req(messages=[user("a"), {"role": "assistant", "content": r.blocks}, user("b")]), Rec(), {})
        self.assertEqual(s.posts()[1]["body"]["messages"][2]["reasoning_details"], want)

    def test_errors_retries_and_redaction(self):
        s = self.serve([http_err(429, "slow down", retry_after="0"), http_err(503, "busy", retry_after="0"), oa_text("ok")])
        self.assertEqual(self.adapter(s).stream(self.req(), Rec(), {}).blocks[0]["text"], "ok")
        self.assertEqual(len(s.posts()), 3)
        for resp, kind, n in ((http_err(429, "limit", retry_after="120"), "rate_limit", 1), (http_err(429, "insufficient_quota"), "quota", 1),
                              (http_err(402, "Insufficient Balance"), "quota", 1), (http_err(401, f"bad key {KEY} / sk-abcdef123456"), "auth", 1),
                              (http_err(404, "no such model"), "not_found", 1), (http_err(400, "m does not support tools"), "bad_request", 1),
                              ({"status": 302, "json": {}, "headers": {"location": "https://evil.example"}}, "bad_request", 1),
                              (http_err(500, "boom", retry_after="0"), "overloaded", 3), ({"json": {"error": "no stream"}}, "bad_response", 1),
                              ({"sse": [oa({"content": "نصف"}), "CUT"]}, "network", 1), ({"sse": [oa({"content": "نصف"})]}, "network", 1),
                              ({"sse": [{"error": {"message": "rate", "code": 429}}]}, "rate_limit", 1)):
            with self.subTest(str(resp)[:80]):
                s = self.serve([resp])
                with self.assertRaises(ProviderError) as cx:
                    self.adapter(s).stream(self.req(), Rec(), {})
                self.assertEqual((cx.exception.kind, len(s.posts())), (kind, n))
                self.assertNotIn(KEY, str(cx.exception))
                self.assertNotIn("sk-abcdef", str(cx.exception))
        s = self.serve([oa_text("x")])
        s.close()
        self.servers.remove(s)
        with self.assertRaises(ProviderError) as cx:
            self.adapter(s).stream(self.req(), Rec(), {})
        self.assertEqual(cx.exception.kind, "network")

    def test_cancel_before_headers_and_mid_stream(self):
        for first in ([], [oa({"content": "بداية"})]):
            gate = threading.Event()

            def script(r, first=first, gate=gate):
                if not first:
                    gate.wait(5)                # لم تصل الترويسات بعد (نموذج محلي يُحمَّل)
                return {"sse": first + ["HANG"]}
            s, handles, state = self.serve(script), [], {"cancel": False, "exc": None}

            def run(s=s, handles=handles, state=state):
                try:
                    self.adapter(s).stream(self.req(), Rec(), {}, lambda: state["cancel"], handles.append)
                except BaseException as e:  # noqa: BLE001
                    state["exc"] = e
            t = threading.Thread(target=run)
            t.start()
            time.sleep(0.3)
            t0 = time.time()
            state["cancel"] = True
            handles[-1].close()
            t.join(3)
            gate.set()
            self.assertFalse(t.is_alive())
            self.assertLess(time.time() - t0, 1)
            self.assertIsInstance(state["exc"], Cancelled)


# ══ Gemini ═══════════════════════════════════════════════════════════════════════════════════════════════
class OpenAIResponsesTest(Base):
    """003 T6 — محوّل Responses: الطلب، قراءة البث، إعادة عناصر التفكير، التنازل عن مستوى التفكير، الأخطاء."""

    def adapter(self, server, preset="openai", key=KEY):
        return openai_responses.OpenAIResponsesAdapter(Account("t", "openai", "T", preset=preset, base_url=server.url), key)

    def req(self, **kw):
        return TurnRequest(**{"model": "m", "system": "sys", "messages": [user("hi")], **kw})

    def test_request_shape_and_stream_blocks(self):
        s = self.serve([rs(("reasoning", ["أفكر في الجواب", "ثم أقرر"], "ENC-1"), ("text", "مرحباً بك هنا"))])
        rec, defs = Rec(), ptools.tool_defs("read")
        r = self.adapter(s).stream(self.req(tools=defs, effort="high"), rec, {})
        item = {"id": "rs_0", "summary": [{"type": "summary_text", "text": "أفكر في الجواب"}, {"type": "summary_text", "text": "ثم أقرر"}],
                "encrypted_content": "ENC-1"}
        self.assertEqual(r.blocks, [{"type": "thinking", "thinking": "أفكر في الجواب\n\nثم أقرر", "item": item}, {"type": "text", "text": "مرحباً بك هنا"}])
        self.assertEqual((r.stop_reason, r.model, r.cost), ("end_turn", "served-model", None))
        self.assertEqual(r.usage, {"input_tokens": 60, "output_tokens": 20, "cache_read_input_tokens": 40})
        self.assertEqual([e for e in rec.ev if e[0] != "delta"], [("start", 0, "thinking"), ("stop", 0), ("start", 1, "text"), ("stop", 1)])
        q = s.requests[0]
        self.assertEqual((q["path"], q["headers"]["authorization"]), ("/v1/responses", f"Bearer {KEY}"))
        b = q["body"]
        self.assertEqual(set(b), {"model", "input", "stream", "store", "instructions", "tools", "reasoning", "include"})
        self.assertEqual((b["model"], b["instructions"], b["stream"], b["store"]), ("m", "sys", True, False))     # بلا حالة عند المزوّد
        self.assertEqual(b["input"], [{"role": "user", "content": [{"type": "input_text", "text": "hi"}]}])
        self.assertEqual((b["reasoning"], b["include"]), ({"effort": "high", "summary": "auto"}, ["reasoning.encrypted_content"]))   # AC-2.5: أدوات مع تفكير
        self.assertEqual(b["tools"][0], {"type": "function", "name": defs[0]["name"], "description": defs[0]["description"],
                                         "parameters": defs[0]["input_schema"], "strict": False})
        self.assertEqual([t["name"] for t in b["tools"]], [d["name"] for d in defs])

    def test_tool_calls_and_encrypted_reasoning_round_trip(self):
        s = self.serve([rs(("reasoning", "خطة القراءة", "ENC-2"), ("text", "سأقرأ"), ("call", "call_1", "read_file", {"path": "ا.md"}),
                           ("call", "call_2", "read_file", '{"path": "b')), rs(("text", "تم"))])
        a, rec = self.adapter(s), Rec()
        r = a.stream(self.req(tools=ptools.tool_defs("read")), rec, {})
        self.assertEqual([b["type"] for b in r.blocks], ["thinking", "text", "tool_use", "tool_use"])
        self.assertEqual([(b["id"], b["name"], b["input"]) for b in r.blocks[2:]], [("call_1", "read_file", {"path": "ا.md"}), ("call_2", "read_file", {})])
        self.assertEqual((r.blocks[3]["input_error"], r.stop_reason), ('{"path": "b', "tool_use"))
        self.assertIn(("delta", 2, "input_json_delta"), rec.ev)
        blocks = [{k: v for k, v in b.items() if k != "input_error"} for b in r.blocks]
        results = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "نص الملف", "is_error": False},
                                               {"type": "tool_result", "tool_use_id": "call_2", "content": "وسائط تالفة", "is_error": True}]}
        a.stream(self.req(messages=[user("a"), {"role": "assistant", "content": blocks}, results], tools=ptools.tool_defs("read"), allow_tools=False),
                 Rec(), {})
        b = s.posts()[1]["body"]
        self.assertEqual(b["tool_choice"], "none")                                      # طلب السقف الأخير: الأدوات معرَّفة وممنوعة
        self.assertEqual([i.get("type", i.get("role")) for i in b["input"]],
                         ["user", "reasoning", "message", "function_call", "function_call", "function_call_output", "function_call_output"])
        self.assertEqual(b["input"][1], {"type": "reasoning", "id": "rs_0", "summary": [{"type": "summary_text", "text": "خطة القراءة"}],
                                         "encrypted_content": "ENC-2"})                    # يعود كما وصل
        self.assertEqual(b["input"][2], {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "سأقرأ"}]})
        self.assertEqual(b["input"][3], {"type": "function_call", "call_id": "call_1", "name": "read_file", "arguments": '{"path": "ا.md"}'})
        self.assertEqual(b["input"][5:], [{"type": "function_call_output", "call_id": "call_1", "output": "نص الملف"},
                                          {"type": "function_call_output", "call_id": "call_2", "output": "[tool error] وسائط تالفة"}])
        # ملخّص التفكير لا يُرسل نصاً في أي رسالة: مكانه عنصر reasoning وحده
        self.assertNotIn("خطة القراءة", json.dumps([i for i in b["input"] if i.get("type") != "reasoning"], ensure_ascii=False))

    def test_history_translation(self):
        enc = {"id": "rs_9", "summary": [], "encrypted_content": "E"}
        msgs = [{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}, {"type": "text", "text": "انظر"}]},
                {"role": "assistant", "content": [{"type": "thinking", "thinking": "من مزوّد آخر", "signature": "S"},
                                                  {"type": "thinking", "thinking": "وسم", "source": "think_tag"},
                                                  {"type": "text", "text": "جزء "}, {"type": "text", "text": "ثانٍ"},
                                                  {"type": "tool_use", "id": "c1", "name": "list_dir", "input": {}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": [{"type": "text", "text": "a.py"}]}, {"type": "text", "text": "تابع"}]},
                {"role": "assistant", "content": [{"type": "text", "text": "قُطع"}, {"type": "thinking", "thinking": "", "item": enc}]}, user("شكراً")]
        out = openai_responses.to_input(msgs)
        self.assertEqual([i.get("type", i.get("role")) for i in out], ["user", "message", "function_call", "function_call_output", "user", "message", "user"])
        self.assertEqual(out[0]["content"], [{"type": "input_image", "image_url": "data:image/png;base64,QUJD"}, {"type": "input_text", "text": "انظر"}])
        self.assertEqual((out[1]["content"][0]["text"], out[2]["arguments"], out[3]["output"]), ("جزء ثانٍ", "{}", "a.py"))
        self.assertNotIn("reasoning", [i.get("type") for i in out])        # تفكير مصدر آخر لا يُرسل، وعنصر تفكير بلا ما يليه يُسقط
        kept = openai_responses.to_input([{"role": "assistant", "content": [{"type": "thinking", "thinking": "", "item": enc}, {"type": "text", "text": "رد"}]}])
        self.assertEqual(kept[0], {"type": "reasoning", "id": "rs_9", "summary": [], "encrypted_content": "E"})

    def test_reasoning_without_summary_and_separate_items(self):
        s = self.serve([rs(("reasoning", "", "ENC-A"), ("call", "c1", "list_dir", {}), ("reasoning", "ثانٍ", "ENC-B"), ("text", "نص"))])
        r = self.adapter(s).stream(self.req(), Rec(), {})
        self.assertEqual([(b["type"], b.get("thinking"), (b.get("item") or {}).get("encrypted_content")) for b in r.blocks if b["type"] == "thinking"],
                         [("thinking", "", "ENC-A"), ("thinking", "ثانٍ", "ENC-B")])
        self.assertEqual([b["type"] for b in r.blocks], ["thinking", "tool_use", "thinking", "text"])

    def test_effort_fallbacks_are_learned(self):
        def script(q):
            e = (q["body"].get("reasoning") or {}).get("effort")
            if q["body"]["model"] == "plain" and e:
                return http_err(400, "Unsupported parameter: 'reasoning.effort' is not supported with this model.")
            return http_err(400, "Unsupported value: 'reasoning.effort' does not support 'max'") if e == "max" else rs(("text", "ok"))
        s = self.serve(script)
        a, notes = self.adapter(s), []
        a.stream(self.req(effort="max"), Rec(), {}, notice=notes.append)
        a.stream(self.req(effort="max"), Rec(), {}, notice=notes.append)
        a.stream(self.req(effort="low"), Rec(), {}, notice=notes.append)
        self.assertEqual([p["body"]["reasoning"]["effort"] for p in s.posts()], ["max", "high", "high", "low"])       # السقف المتعلَّم لا يرفع low
        self.assertEqual(notes, [])
        s.requests.clear()
        for _ in range(2):
            a.stream(self.req(model="plain", effort="medium"), Rec(), {}, notice=notes.append)
        bodies = [p["body"] for p in s.posts()]
        self.assertEqual([("reasoning" in b, "include" in b) for b in bodies], [(True, True), (False, False), (False, False)])
        self.assertEqual(len(notes), 1)                                                # التنازل يظهر للمالك مرة
        s = self.serve([http_err(400, "Invalid schema for function 'x'")])
        with self.assertRaises(ProviderError):                                         # خطأ لا يخص التفكير لا يُعاد بلا تفكير
            self.adapter(s).stream(self.req(), Rec(), {})
        self.assertEqual(len(s.posts()), 1)

    def test_stop_reasons_errors_and_redaction(self):
        for reply, stop in ((rs(("text", "نصف"), status="incomplete", reason="max_output_tokens"), "max_tokens"),
                            (rs(("text", "x"), status="incomplete", reason="content_filter"), "refusal"),
                            (rs(("call", "c1", "list_dir", {})), "tool_use"), (rs(("text", "x")), "end_turn")):
            s = self.serve([reply])
            self.assertEqual(self.adapter(s).stream(self.req(), Rec(), {}).stop_reason, stop)
        failed = {"sse": [{"type": "response.created", "response": {"model": "m"}},
                          {"type": "response.failed", "response": {"status": "failed", "error": {"code": "server_error", "message": f"boom {KEY}"}}}]}
        for resp, kind, n in ((http_err(401, f"bad key {KEY} / sk-abcdef123456"), "auth", 1), (http_err(404, "no such model"), "not_found", 1),
                              (http_err(429, "limit", retry_after="120"), "rate_limit", 1), (http_err(500, "boom", retry_after="0"), "overloaded", 3),
                              ({"sse": [{"type": "error", "code": "rate_limit_exceeded", "message": "slow down"}]}, "rate_limit", 1),
                              ({"sse": [{"type": "error", "error": {"type": "invalid_request_error", "message": "bad input"}}]}, "bad_request", 1),
                              (failed, "overloaded", 1), (rs(("text", "نصف"), done=False), "network", 1),
                              ({"json": {"error": "no stream"}}, "bad_response", 1)):
            with self.subTest(str(resp)[:80]):
                s = self.serve([resp])
                with self.assertRaises(ProviderError) as cx:
                    self.adapter(s).stream(self.req(), Rec(), {})
                self.assertEqual((cx.exception.kind, len(s.posts())), (kind, n))
                self.assertNotIn(KEY, str(cx.exception))
                self.assertNotIn("sk-abcdef", str(cx.exception))

    def test_usage_survives_a_cut_and_complete_returns_text(self):
        part = {}
        evs = rs(("text", "نصف الرد"))["sse"]
        mid = {"type": "response.in_progress", "response": {"model": "m", "usage": {"input_tokens": 9, "output_tokens": 2}}}
        s = self.serve([{"sse": evs[:4] + [mid, "CUT"]}, rs(("reasoning", "ت", "E"), ("text", "الملخّص"))])
        with self.assertRaises(ProviderError):
            self.adapter(s).stream(self.req(), Rec(), part)
        self.assertEqual(part, {"input_tokens": 9, "output_tokens": 2, "cache_read_input_tokens": 0})
        self.assertEqual(self.adapter(s).complete("لخّص", "m"), "الملخّص")
        b = s.posts()[1]["body"]
        self.assertNotIn("instructions", b)
        self.assertNotIn("tools", b)

    def test_models_and_key_check_are_shared_with_chat_completions(self):
        s = self.serve([rs(("text", "x"))])
        a = self.adapter(s)
        self.assertEqual([m["id"] for m in a.list_models()], ["m-a", "m-b"])
        self.assertTrue(a.verify_key())
        self.assertEqual(s.requests[0]["path"], "/v1/models")


class ApiSelection(Base):
    """FR-209 / AC-2.5 — حقل الحساب ‎api‎: ‏auto = Responses لإعداد OpenAI وحده، و Chat Completions لكل ما عداه كما كان."""
    COMPAT = {"deepseek": {"reasoning_effort"}, "zai": {"thinking"}, "zai-coding": {"thinking"}, "openrouter": {"reasoning"},
              "groq": {"reasoning_effort"}, "ollama": {"reasoning_effort"}, "custom": {"reasoning_effort"}}

    def setUp(self):
        super().setUp()
        self.reg = Registry(self.dir)

    def add(self, preset, server, **kw):
        a = self.reg.add({"preset": preset, "base_url": server.url, "key": KEY, **kw})
        if a["base_url"] != server.url:         # إعداد مسبق برابط ثابت: يُوجَّه إلى الخادم الوهمي في ملف الاختبار مباشرة
            self.reg.store.update(lambda d: d["accounts"][-1].__setitem__("base_url", server.url))
        return self.reg.get(a["ref"])

    def test_openai_auto_goes_to_responses_with_tools_and_effort(self):
        s = self.serve([rs(("text", "ok"))])
        acc = self.add("openai", s)
        self.assertEqual((acc.api, self.reg.view(acc)["api"], self.reg.view(acc)["api_effective"]), ("auto", "auto", "responses"))
        ad = self.reg.adapter(acc)
        self.assertIs(type(ad), openai_responses.OpenAIResponsesAdapter)
        ad.stream(TurnRequest(model="m", system="s", messages=[user("hi")], tools=ptools.tool_defs("read"), effort="medium"), Rec(), {})
        q = s.posts()[0]
        self.assertEqual((q["path"], q["body"]["reasoning"]["effort"], len(q["body"]["tools"])), ("/v1/responses", "medium", len(ptools.tool_defs("read"))))
        self.assertIs(type(self.reg.adapter(self.reg.get(self.reg.patch(acc.ref, {"api": "chat"})["ref"]))), openai_compat.OpenAICompatAdapter)

    def test_every_other_preset_keeps_the_chat_completions_body(self):
        req = TurnRequest(model="m", system="sys", messages=[user("hi")], tools=ptools.tool_defs("read"), effort="medium")
        for preset, extra in self.COMPAT.items():
            with self.subTest(preset):
                s = self.serve([oa_text("ok")])
                acc = self.add(preset, s)
                self.assertEqual(self.reg.view(acc)["api_effective"], "chat")
                ad = self.reg.adapter(acc)
                self.assertIs(type(ad), openai_compat.OpenAICompatAdapter)
                ad.stream(req, Rec(), {})
                q = s.posts()[0]
                self.assertEqual(q["path"], "/v1/chat/completions")
                self.assertEqual(set(q["body"]), {"model", "stream", "messages", "stream_options", "tools"} | extra)
                ref = openai_compat.OpenAICompatAdapter(acc, KEY)                      # الجسم كما يبنيه محوّل Chat Completions وحده
                self.assertEqual(q["body"], json.loads(json.dumps(ref._payload(req, ref._effort_steps("medium")[0], True))))
                self.assertEqual(q["body"]["messages"], [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}])
                self.assertEqual(q["body"]["tools"][0]["function"]["name"], ptools.tool_defs("read")[0]["name"])

    def test_field_validation_and_old_files(self):
        s = self.serve([rs(("text", "ok"))])
        acc = self.add("custom", s, api="responses")                                   # خادم متوافق يدعم Responses: باختيار المالك
        self.assertIs(type(self.reg.adapter(acc)), openai_responses.OpenAIResponsesAdapter)
        self.assertEqual(self.reg.patch(acc.ref, {"api": "auto"})["api_effective"], "chat")
        for body in ({"api": "nope"}, {"api": None}, {"api": ["chat"]}):
            with self.assertRaises(ProviderError):
                self.reg.patch(acc.ref, body)
        with self.assertRaises(ProviderError):
            self.reg.add({"preset": "gemini", "key": KEY, "api": "responses"})
        self.assertEqual(self.reg.add({"preset": "gemini", "key": KEY, "api": "auto"})["api_effective"], "")
        self.reg.store.update(lambda d: [r.pop("api", None) for r in d["accounts"]])       # ملف كُتب قبل 003: بلا الحقل
        self.assertEqual({a.api for a in self.reg.accounts()}, {"auto"})
        presets = {p["id"]: p["api"] for p in self.reg.overview()["presets"]}
        self.assertEqual((presets["openai"], presets["deepseek"], presets["ollama"]), ("responses", "chat", "chat"))


class GeminiTest(Base):
    def adapter(self, s):
        return gemini_api.GeminiAdapter(Account("g", "gemini", "G", preset="gemini", base_url=s.url), KEY)

    def test_stream_thinking_tools_signature_and_replay(self):
        s = self.serve([{"sse": [gm({"text": "أفكر", "thought": True}), gm({"text": "سأقرأ "}),
                                 gm({"functionCall": {"id": "fc-1", "name": "read_file", "args": {"path": "a"}}, "thoughtSignature": "SIG1"},
                                    {"functionCall": {"name": "list_dir", "args": {}}}, finish="STOP")]}])
        r = self.adapter(s).stream(TurnRequest("gemini-3-x", "sys", [user("hi")], ptools.tool_defs("ask"), "medium"), Rec(), {})
        self.assertEqual([b["type"] for b in r.blocks], ["thinking", "text", "tool_use", "tool_use"])
        self.assertEqual((r.stop_reason, r.model, r.usage), ("tool_use", "gemini-served", {"input_tokens": 70, "cache_read_input_tokens": 30, "output_tokens": 15}))
        self.assertEqual(r.blocks[2]["signature"], "SIG1")
        self.assertNotIn("signature", r.blocks[3])
        q = s.requests[0]
        self.assertEqual(q["path"], "/v1/models/gemini-3-x:streamGenerateContent?alt=sse")
        self.assertEqual(q["headers"]["x-goog-api-key"], KEY)
        self.assertEqual(q["body"]["generationConfig"]["thinkingConfig"], {"includeThoughts": True, "thinkingLevel": "medium"})
        decl = q["body"]["tools"][0]["functionDeclarations"]
        self.assertEqual([d["name"] for d in decl], [d["name"] for d in ptools.tool_defs("ask")])
        self.assertNotIn("additionalProperties", json.dumps(decl))
        res = [{"type": "tool_result", "tool_use_id": r.blocks[2]["id"], "content": "نص", "is_error": False},
               {"type": "tool_result", "tool_use_id": r.blocks[3]["id"], "content": "خطأ", "is_error": True}]
        c = gemini_api.to_contents([user("hi"), {"role": "assistant", "content": r.blocks}, {"role": "user", "content": res}])
        self.assertEqual([x["role"] for x in c], ["user", "model", "user"])
        self.assertEqual(c[1]["parts"], [{"text": "سأقرأ "}, {"functionCall": {"name": "read_file", "args": {"path": "a"}, "id": "fc-1"}, "thoughtSignature": "SIG1"},
                                         {"functionCall": {"name": "list_dir", "args": {}}}])
        self.assertEqual([(p["functionResponse"]["name"], p["functionResponse"].get("id")) for p in c[2]["parts"]], [("read_file", "fc-1"), ("list_dir", None)])
        self.assertIn("error", c[2]["parts"][1]["functionResponse"]["response"])

    def test_thinking_config_fallback_refusal_and_errors(self):
        s = self.serve(lambda r: http_err(400, "Thinking level xhigh is not supported") if "xhigh" in json.dumps(r["body"]) else
                       {"sse": [gm({"text": "ok"}), gm({"text": "", "thoughtSignature": "END"}, finish="STOP")]})
        a = self.adapter(s)
        for _ in range(2):
            r = a.stream(TurnRequest("models/gemini-3", "", [user("x")], effort="max"), Rec(), {})
        self.assertEqual(r.blocks[0]["text"], "ok")
        self.assertEqual([p["body"]["generationConfig"]["thinkingConfig"]["thinkingLevel"] for p in s.posts()], ["xhigh", "high", "high"])
        s.requests.clear()
        a.stream(TurnRequest("gemini-2.5-pro", "", [user("x")], effort="high"), Rec(), {})
        cfg = s.posts()[0]["body"]["generationConfig"]["thinkingConfig"]
        self.assertEqual(("thinkingBudget" in cfg, "thinkingLevel" in cfg), (True, False))
        s = self.serve([{"sse": [{"promptFeedback": {"blockReason": "SAFETY"}}]}])
        self.assertEqual(self.adapter(s).stream(TurnRequest("g", "", [user("x")]), Rec(), {}).stop_reason, "refusal")
        for resp, kind in ((http_err(400, "API key not valid. Please pass a valid API key."), "auth"), ({"sse": [gm({"text": "نصف"})]}, "network"),
                           ({"sse": [gm(finish="MALFORMED_FUNCTION_CALL")]}, "bad_response")):
            with self.subTest(kind), self.assertRaises(ProviderError) as cx:
                self.adapter(self.serve([resp])).stream(TurnRequest("g", "", [user("x")]), Rec(), {})
            self.assertEqual(cx.exception.kind, kind)

    def test_models_pagination(self):
        s = self.serve(lambda r: {"json": {"models": [{"name": "models/g2", "supportedGenerationMethods": ["generateContent"]}]}} if "pageToken=T" in r["path"] else
                       {"json": {"models": [{"name": "models/g1", "displayName": "G1", "supportedGenerationMethods": ["generateContent"]},
                                            {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}], "nextPageToken": "T"}})
        self.assertEqual([m["id"] for m in self.adapter(s).list_models()], ["g1", "g2"])


# ══ المحادثة كاملة عبر Chat ══════════════════════════════════════════════════════════════════════════════
class ChatBase(Base):
    def setUp(self):
        super().setUp()
        self.arc = am.Archive(self.dir)
        self.gm = self.dir / "GLOBAL_MEMORY.md"
        tc.seed(self.arc, self.gm)
        self.chat = cm.Chat(self.arc, self.dir, self.gm)
        self.proj = tc.make_project(self.dir)
        self.chat.save_settings({"api_tools_root": str(self.proj)})
        self.ran = []                           # الأوامر التي كانت ستُنفَّذ؛ لا تُفتح طرفية أبداً في هذا الملف

        def record(tools, command, timeout):
            self.ran.append(command)
            return "exit 0", False, "exit 0"
        p = mock.patch.object(ptools.ProjectTools, "run_command", record)
        p.start()
        self.addCleanup(p.stop)

    def account(self, replies, preset="custom", **kw):
        s = self.serve(replies)
        a = self.chat.registry.add({"preset": preset, "base_url": s.url, "key": KEY, **kw})
        if a["base_url"] != s.url:              # إعداد مسبق برابط ثابت: يُوجَّه إلى الخادم الوهمي في ملف الاختبار مباشرة
            self.chat.registry.store.update(lambda d: d["accounts"][-1].__setitem__("base_url", s.url))
        return s, a["ref"]

    def conv(self):
        return self.chat.create_conversation(tc.P1)["uuid"]

    def turn(self, uid, ref, text="سؤال", wait=True, **kw):
        self.chat.start_turn(uid, {"text": text, "account": ref, "model": "m-a", "permission": "off", **kw})
        return tc.wait_job(self.chat, uid) if wait else self.chat.jobs[uid]

    def rows(self, uid):
        with self.arc.db() as con:
            rs = [dict(r) for r in con.execute("SELECT * FROM messages WHERE conversation_uuid = ? ORDER BY seq", (uid,))]
        return [{**r, "meta": json.loads(r["meta_json"] or "{}"), "blocks": json.loads(r["content_json"] or "[]")} for r in rs]

    def approval(self, uid):
        t0 = time.time()
        while time.time() - t0 < 10:
            ev = [e for e in self.chat.jobs[uid].events if e["type"] == "tool_approval_required"]
            if ev and self.chat.jobs[uid].approvals:
                return ev[-1]
            time.sleep(0.02)
        raise AssertionError("no approval request")


class ChatProviders(ChatBase):
    @staticmethod
    def both(oa_replies, gm_replies):
        """الحالة نفسها على المحوّلين."""
        return (("openai", oa_replies, "custom"), ("gemini", gm_replies, "gemini"))

    def test_turn_is_saved_with_context_thinking_and_usage(self):
        for name, replies, preset in self.both([oa_text("الجواب", think="تفكير")], [{"sse": [gm({"text": "تفكير", "thought": True}), gm({"text": "الجواب"}, finish="STOP")]}]):
            with self.subTest(name):
                s, ref = self.account(replies, preset, label="حسابي")
                uid = self.conv()
                j = self.turn(uid, ref)
                self.assertIsNone(j.error)
                self.assertIn("أجب كمهندس معماري.", json.dumps(s.posts()[0]["body"], ensure_ascii=False))
                a = self.rows(uid)[1]
                self.assertEqual((a["text"], [b["type"] for b in a["blocks"]]), ("الجواب", ["thinking", "text"]))
                m = a["meta"]
                self.assertEqual((m["provider"], m["account"], m["account_label"], m["model"], m["status"], m["tools"]), (name, ref, "حسابي", "m-a", "done", False))
                self.assertGreater(m["usage"]["input_tokens"], 0)
                self.assertIsNone(m["cost_usd"])                                       # لا سعر معروفاً ⇒ لا رقم مخترع
                c = self.arc.get_conversation(uid)
                self.assertEqual((c["provider"], c["account"], c["model"]), (name, ref, "m-a"))
                self.assertLessEqual({"start", "block_start", "delta", "block_stop", "done"}, {e["type"] for e in j.events})
        self.assertEqual(self.chat.usage_summary()["api"]["by_model"], {})      # لا يُحسب على رصيد Anthropic
        self.assertEqual(len(self.chat.usage_by_account()["accounts"]), 2)

    def test_tool_loop_uses_project_tools_with_the_same_protections(self):
        calls = [("c1", "read_file", {"path": "README.md"}), ("c2", "read_file", {"path": ".env"}), ("c3", "read_file", {"path": "../outside.txt"}),
                 ("c4", "no_such_tool", {}), ("c5", "read_file", {"path": 5})]
        fcs = [{"functionCall": {"id": c, "name": n, "args": a}, **({"thoughtSignature": "S"} if i == 0 else {})} for i, (c, n, a) in enumerate(calls)]
        for name, replies, preset in self.both([oa_tools(*calls), oa_text("انتهيت")], [{"sse": [gm(*fcs, finish="STOP")]}, {"sse": [gm({"text": "انتهيت"}, finish="STOP")]}]):
            with self.subTest(name):
                s, ref = self.account(replies, preset)
                uid = self.conv()
                j = self.turn(uid, ref, permission="read")
                self.assertIsNone(j.error)
                res = [b for b in self.rows(uid)[1]["blocks"] if b["type"] == "tool_result"]
                self.assertEqual([b["is_error"] for b in res], [False, True, True, True, True])
                self.assertNotIn(tc.SECRET, json.dumps([p["body"] for p in s.posts()], ensure_ascii=False))
                self.assertNotIn('"write_file"', json.dumps(s.posts()[0]["body"].get("tools")))
                if name == "gemini":
                    self.assertEqual([p.get("thoughtSignature") for p in s.posts()[1]["body"]["contents"][-2]["parts"]], ["S", None, None, None, None])
                m = self.rows(uid)[1]["meta"]
                self.assertEqual((len(m["tool_calls"]), m["usage"]["rounds"], m["permission"]), (5, 2, "read"))
                self.assertIn("tool_start", [e["type"] for e in j.events])

    def test_ask_approval_round_trip(self):
        edit = {"path": "README.md", "old_text": "سطر جديد", "new_text": "سطر معتمد"}
        for name, mk in (("openai", lambda: ("custom", [oa_tools(("c1", "edit_file", edit)), oa_text("تم")])),
                         ("gemini", lambda: ("gemini", [{"sse": [gm({"functionCall": {"name": "edit_file", "args": edit}, "thoughtSignature": "S"}, finish="STOP")]},
                                                        {"sse": [gm({"text": "تم"}, finish="STOP")]}]))):
            for decision, label in (("reject", "rejected"), ("approve", "approved")):
                with self.subTest(f"{name}/{decision}"):
                    (self.proj / "README.md").write_text("سطر جديد\n")
                    preset, replies = mk()
                    s, ref = self.account(replies, preset)
                    uid = self.conv()
                    self.turn(uid, ref, wait=False, permission="ask")
                    ev = self.approval(uid)
                    self.assertIn("+سطر معتمد", ev["diff"])
                    self.assertEqual((self.proj / "README.md").read_text(), "سطر جديد\n")
                    self.assertEqual(len(s.posts()), 1)
                    self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": decision})
                    tc.wait_job(self.chat, uid)
                    self.assertEqual((self.proj / "README.md").read_text(), "سطر معتمد\n" if decision == "approve" else "سطر جديد\n")
                    m = self.rows(uid)[1]["meta"]
                    self.assertEqual((m["status"], m["tool_calls"][0]["approval"]), ("done", label))

    def test_auto_denies_dangerous_and_escalates_push(self):
        """قرارات classify_command نفسها لكل مزوّد: المرفوض لا يصل إلى المنفّذ، و git push ينتظر المالك، والعادي يمر."""
        s, ref = self.account([oa_tools(("c1", "run_command", {"command": "git push --force origin main"}), ("c2", "run_command", {"command": "echo ok"}),
                                        ("c3", "run_command", {"command": "git push origin main"})), oa_text("تم")])
        uid = self.conv()
        self.turn(uid, ref, wait=False, permission="auto")
        ev = self.approval(uid)
        self.assertEqual((ev["command"], bool(ev["escalate"])), ("git push origin main", True))
        self.assertEqual(self.ran, ["echo ok"])
        self.chat.approve_tool(uid, {"approval_id": ev["approval_id"], "decision": "reject"})
        tc.wait_job(self.chat, uid)
        self.assertEqual(self.ran, ["echo ok"])
        self.assertEqual([c["ok"] for c in self.rows(uid)[1]["meta"]["tool_calls"]], [False, True, False])

    def test_unavailable_or_malformed_tools_never_run(self):
        # read: أداة كتابة غير معرَّفة · وسائط مقطوعة لا تُنفَّذ بقيم ناقصة · off: أي أداة ⇒ خطأ
        s, ref = self.account([oa_tools(("c1", "write_file", {"path": "x.txt", "content": "x"}), ("c2", "write_file", '{"path": "y.txt", "content": "نص')), oa_text("تم")])
        uid = self.conv()
        self.turn(uid, ref, permission="read")
        self.assertFalse((self.proj / "x.txt").exists() or (self.proj / "y.txt").exists())
        blocks = self.rows(uid)[1]["blocks"]
        self.assertNotIn("input_error", json.dumps(blocks))
        self.assertEqual([b["is_error"] for b in blocks if b["type"] == "tool_result"], [True, True])
        s, ref = self.account([oa_tools(("c1", "write_file", {"path": "x.txt", "content": "x"}))])
        uid = self.conv()
        self.assertIsNotNone(self.turn(uid, ref).error)
        self.assertEqual((len(s.posts()), self.rows(uid)[1]["meta"]["status"]), (1, "error"))

    def test_round_cap_ends_without_infinite_loop(self):
        self.chat.save_settings({"api_tools_max_rounds": 2})
        s, ref = self.account([oa_tools(("c1", "list_dir", {}))])
        self.turn(self.conv(), ref, permission="read")
        self.assertLessEqual(len(s.posts()), 4)
        self.assertEqual(s.posts()[-1]["body"].get("tool_choice"), "none")

    def test_stop_mid_stream_then_continue_and_retry(self):
        s, ref = self.account([{"sse": [oa({"content": "بداية الرد"}), "HANG"]}, oa_text(" وتكملته"), http_err(400, "bad"), oa_text("رد جديد")])
        uid = self.conv()
        self.turn(uid, ref, wait=False)
        t0 = time.time()
        while not any(e["type"] == "delta" for e in self.chat.jobs[uid].events) and time.time() - t0 < 5:
            time.sleep(0.02)
        self.assertEqual(self.chat.stop(uid), {"stopped": True, "done": True})
        self.assertTrue(s.hung_up.wait(3))                                             # الاتصال أُغلق فعلاً عند المزوّد
        self.assertEqual((self.rows(uid)[1]["text"], self.rows(uid)[1]["meta"]["status"]), ("بداية الرد", "stopped"))
        self.chat.continue_turn(uid, {})
        tc.wait_job(self.chat, uid)
        self.assertEqual((self.rows(uid)[1]["text"], self.rows(uid)[1]["meta"]["account"]), ("بداية الرد وتكملته", ref))
        self.assertEqual([m["role"] for m in s.posts()[1]["body"]["messages"]], ["system", "user", "assistant", "user"])
        self.assertIsNotNone(self.turn(uid, ref, "ثانٍ").error)
        self.chat.retry_turn(uid, {"account": ref, "model": "m-a", "permission": "off"})
        tc.wait_job(self.chat, uid)
        self.assertEqual([r["text"] for r in self.rows(uid)][-2:], ["ثانٍ", "رد جديد"])

    def test_stop_while_waiting_for_approval(self):
        s, ref = self.account([oa_tools(("c1", "write_file", {"path": "n.txt", "content": "x"}))])
        uid = self.conv()
        self.turn(uid, ref, wait=False, permission="ask")
        self.approval(uid)
        self.assertTrue(self.chat.stop(uid)["done"])
        self.assertFalse((self.proj / "n.txt").exists())
        self.assertEqual((self.rows(uid)[1]["meta"]["status"], len(s.posts())), ("stopped", 1))

    def test_history_crosses_providers(self):
        """محادثة واحدة: DeepSeek ⇒ Gemini ⇒ Claude CLI ⇒ Anthropic ⇒ DeepSeek."""
        ds, dref = self.account([oa_tools(("c1", "read_file", {"path": "README.md"}), think="فكرة أولى"), oa_text("رد ديب", think="فكرة ثانية"), oa_text("ختام")], "deepseek")
        g, gref = self.account([{"sse": [gm({"text": "رد جيمني"}, finish="STOP")]}], "gemini")
        uid = self.conv()
        self.turn(uid, dref, "س1", permission="read")
        self.turn(uid, gref, "س2", permission="read")
        c = g.posts()[0]["body"]["contents"]
        self.assertEqual([x["role"] for x in c], ["user", "model", "user"])
        self.assertEqual(c[1]["parts"], [{"text": "رد ديب"}])                          # من مزوّد آخر ⇒ نصه وحده، بلا جولات ولا تفكير
        self.chat.start_turn(uid, {"text": "س3", "provider": "cli", "model": "opus", "permission": "off"})
        tc.wait_job(self.chat, uid)
        self.assertIn("رد جيمني", tc.fake_log()[-1]["ctx"])
        self.chat.set_api_key("sk-ant-api03-SECRETSECRETSECRET1234")
        client = tc.FakeClient()
        self.chat._client = lambda: (tc.FakeAnthropic, client)
        self.chat.start_turn(uid, {"text": "س4", "provider": "api", "model": "opus", "permission": "off"})
        self.assertIsNone(tc.wait_job(self.chat, uid).error)
        self.assertEqual({b["type"] for m in client.calls[0]["messages"] for b in m["content"]}, {"text"})
        self.assertIsNone(self.turn(uid, dref, "س5", permission="read").error)
        ms = ds.posts()[-1]["body"]["messages"]
        self.assertEqual([m["role"] for m in ms], ["system", "user", "assistant", "tool", "assistant", "user", "assistant", "user", "assistant", "user", "assistant", "user"])
        self.assertEqual([m["reasoning_content"] for m in ms if m["role"] == "assistant"], ["فكرة أولى", "فكرة ثانية", "", "", ""])

    def test_model_and_account_requirements(self):
        s, ref = self.account([oa_text("x")])
        uid = self.conv()
        for body, status in (({"account": ref}, 400), ({"account": "openai:gone", "model": "m"}, 404), ({"account": ref, "provider": "cli", "model": "m"}, 400),
                             ({"account": ref, "model": "bad model"}, 400), ({"provider": "gemini", "model": "m"}, 409), ({"provider": "nope"}, 400),
                             ({"provider": "cli", "model": "org/model"}, 400)):
            with self.subTest(str(body)), self.assertRaises(am.ArchiveError) as cx:
                self.chat.start_turn(uid, {"text": "x", **body})
            self.assertEqual(cx.exception.status, status, str(body))
        self.assertEqual(self.rows(uid), [])
        self.chat.registry.patch(ref, {"default_model": "vendor/def:free"})
        self.chat.start_turn(uid, {"text": "x", "account": ref, "permission": "off"})
        tc.wait_job(self.chat, uid)
        self.assertEqual(s.posts()[0]["body"]["model"], "vendor/def:free")
        st = self.chat.save_settings({"account": ref, "model": "vendor/def:free"})
        self.assertEqual((st["provider"], st["account"]), ("openai", ref))
        self.assertEqual(self.chat.save_settings({"provider": "cli"})["account"], "")
        self.chat.registry.patch(ref, {"enabled": False})
        with self.assertRaises(am.ArchiveError):
            self.chat.start_turn(uid, {"text": "x", "account": ref})

    def test_prices_apply_to_other_models(self):
        self.chat.save_settings({"api_prices": {"m-a": {"input": 1, "output": 10, "cache_write": 0, "cache_read": 0.5}}})
        s, ref = self.account([oa_text("x")])
        uid = self.conv()
        self.turn(uid, ref)
        self.assertAlmostEqual(self.rows(uid)[1]["meta"]["cost_usd"], (60 * 1 + 20 * 10 + 40 * 0.5) / 1e6)

    def test_memory_extraction_stays_with_the_conversation_account(self):
        reply = json.dumps({"changes": ["قرار"], "global_changed": False, "global_memory": "", "project_changed": True, "project_memory": "# جديد"}, ensure_ascii=False)
        s, ref = self.account([oa_text("جواب"), oa_text("```json\n" + reply + "\n```")])
        uid = self.conv()
        self.turn(uid, ref)
        n = len(tc.fake_log())
        p = self.chat.extract_memory(uid, source="auto")
        self.assertEqual((p["status"], p["provider"], p["model"]), ("pending", "openai", "m-a"))
        self.assertIn("# جديد", json.dumps(p, ensure_ascii=False))
        self.assertEqual(len(tc.fake_log()), n)                                        # لم تُرسل إلى claude
        self.chat.registry.delete(ref)
        with self.assertRaises(am.ArchiveError):                                       # حُذف حسابها ⇒ خطأ، لا تحويل صامت
            self.chat.extract_memory(uid, source="auto")


class ChatResponses(ChatBase):
    """003 T6 — Responses داخل حلقة الأدوات الواحدة: التفكير المشفّر يعود في الجولة التالية وفي الدور التالي، ولا يُعرض نصاً."""

    def test_tool_loop_replays_encrypted_reasoning(self):
        s, ref = self.account([rs(("reasoning", "سأقرأ الملف أولاً", "ENC-R1"), ("call", "call_1", "read_file", {"path": "README.md"})),
                               rs(("reasoning", "قرأته", "ENC-R2"), ("text", "انتهيت")), rs(("text", "رد ثانٍ"))], "custom", api="responses")
        uid = self.conv()
        j = self.turn(uid, ref, permission="read", effort="high")
        self.assertIsNone(j.error)
        posts = s.posts()
        self.assertEqual([p["path"] for p in posts], ["/v1/responses", "/v1/responses"])
        self.assertEqual((posts[0]["body"]["reasoning"]["effort"], posts[0]["body"]["store"]), ("high", False))
        self.assertIn("أجب كمهندس معماري.", posts[0]["body"]["instructions"])
        kinds = [i.get("type", i.get("role")) for i in posts[1]["body"]["input"]]
        self.assertEqual(kinds[-3:], ["reasoning", "function_call", "function_call_output"])
        self.assertEqual(posts[1]["body"]["input"][-3]["encrypted_content"], "ENC-R1")
        a = self.rows(uid)[1]
        self.assertEqual([b["type"] for b in a["blocks"]], ["thinking", "tool_use", "tool_result", "thinking", "text"])
        self.assertEqual((a["text"], a["blocks"][0]["thinking"], a["blocks"][0]["item"]["encrypted_content"]), ("انتهيت", "سأقرأ الملف أولاً", "ENC-R1"))
        m = a["meta"]
        self.assertEqual((m["provider"], m["account"], m["usage"]["rounds"], len(m["tool_calls"]), m["status"]), ("openai", ref, 2, 1, "done"))
        self.assertEqual((m["usage"]["input_tokens"], m["usage"]["cache_read_input_tokens"]), (120, 80))
        types = [e["type"] for e in j.events]
        self.assertLessEqual({"block_start", "delta", "tool_start", "tool_end", "done"}, set(types))
        self.assertNotIn("ENC-R1", json.dumps([e for e in j.events if e["type"] != "done"], ensure_ascii=False))    # المشفّر لا يُبث
        # الدور التالي على الحساب والموديل نفسيهما: الرد السابق يعود بجولاته وعناصر تفكيره
        self.assertIsNone(self.turn(uid, ref, text="تابع", permission="read", effort="high").error)
        again = s.posts()[2]["body"]["input"]
        self.assertEqual([i["encrypted_content"] for i in again if i.get("type") == "reasoning"], ["ENC-R1", "ENC-R2"])
        self.assertEqual(again[-1], {"role": "user", "content": [{"type": "input_text", "text": "تابع"}]})

    def test_switching_the_account_back_to_chat_completions(self):
        s, ref = self.account([rs(("reasoning", "ت", "ENC-X"), ("text", "عبر Responses")), oa_text("عبر Chat")], "custom", api="responses")
        uid = self.conv()
        self.assertIsNone(self.turn(uid, ref).error)
        self.chat.registry.patch(ref, {"api": "chat"})
        self.assertIsNone(self.turn(uid, ref, text="ثانٍ").error)
        q = s.posts()[1]
        self.assertEqual(q["path"], "/v1/chat/completions")
        self.assertEqual([m["role"] for m in q["body"]["messages"]], ["system", "user", "assistant", "user"])
        self.assertNotIn("ENC-X", json.dumps(q["body"]))                              # عنصر Responses لا يتسرب إلى واجهة أخرى
        self.assertEqual(self.rows(uid)[-1]["text"], "عبر Chat")


class Fallback(ChatBase):
    def test_same_endpoint_account_takes_over_only_when_enabled(self):
        def script(r):
            return http_err(429, "limit", retry_after="60") if r["headers"]["authorization"].endswith("-one1") else oa_text("من الثاني")
        s = self.serve(script)
        one = self.chat.registry.add({"preset": "custom", "label": "أول", "base_url": s.url, "key": "k-one1"})["ref"]
        two = self.chat.registry.add({"preset": "custom", "label": "ثانٍ", "base_url": s.url, "key": "k-two2"})["ref"]
        other = self.serve([oa_text("مكان آخر")])
        self.chat.registry.add({"preset": "custom", "label": "غيره", "base_url": other.url, "key": "k-three", "priority": 0})
        uid = self.conv()
        self.assertIsNotNone(self.turn(uid, one).error)                                # مطفأ افتراضياً
        self.chat.save_settings({"auto_fallback": True})
        uid = self.conv()
        j = self.turn(uid, one)
        self.assertIsNone(j.error)
        m = self.rows(uid)[1]["meta"]
        self.assertEqual((m["account"], m["status"], self.rows(uid)[1]["text"]), (two, "done", "من الثاني"))
        self.assertTrue(any("أول" in w for w in m["warnings"]))
        self.assertIn("account", [e["type"] for e in j.events])
        self.assertEqual(self.arc.get_conversation(uid)["account"], two)
        self.assertEqual(other.requests, [])                                           # رابط آخر ليس بديلاً

    def test_no_switch_after_output_started_or_for_auth_errors(self):
        self.chat.save_settings({"auto_fallback": True})
        for reply in ({"sse": [oa({"content": "نص"}), {"error": {"message": "x", "code": 429}}]}, http_err(401, "no")):
            s = self.serve([reply])
            refs = [self.chat.registry.add({"preset": "custom", "base_url": s.url, "key": k})["ref"] for k in ("k-1111", "k-2222")]
            self.assertIsNotNone(self.turn(self.conv(), refs[0]).error)
            self.assertEqual(len(s.posts()), 1)


# ══ حسابات Claude CLI ════════════════════════════════════════════════════════════════════════════════════
class CliAccounts(ChatBase):
    def setUp(self):
        super().setUp()
        self.envlog = self.dir / "env.jsonl"
        self.cfg = self.dir / "accounts" / "work"
        self.cfg.mkdir(parents=True)
        (self.cfg / ".credentials.json").write_text("{}")
        (self.dir / "accounts.json").write_text(json.dumps({"accounts": [
            {"id": "default", "label": "D", "config_dir": "", "priority": 1, "enabled": True},
            {"id": "work", "label": "W", "config_dir": str(self.cfg), "priority": 2, "enabled": True}]}))
        wrapper = self.dir / "claude"               # يسجل بيئة الحساب ثم يسلّم إلى claude الوهمي
        wrapper.write_text(f"""#!/bin/sh
printf '{{"cfg":"%s","tok":"%s","key":"%s"}}\\n' "$CLAUDE_CONFIG_DIR" "$CLAUDE_CODE_OAUTH_TOKEN" "$ANTHROPIC_API_KEY" >> '{self.envlog}'
if [ -n "$LIMIT_DEFAULT" ] && [ -z "$CLAUDE_CONFIG_DIR" ]; then export FAKE_CLAUDE_LIMIT=1; fi
exec '{sys.executable}' '{os.path.join(HERE, "fake_claude_stream.py")}' "$@"
""")
        wrapper.chmod(0o755)
        p = mock.patch.dict(os.environ, CLAUDE_HUB_CHAT_CLAUDE=str(wrapper), CLAUDE_CONFIG_DIR="/leaked", CLAUDE_CODE_OAUTH_TOKEN="fake-main-token")
        p.start()
        self.addCleanup(p.stop)

    def envs(self):
        return [json.loads(x) for x in self.envlog.read_text().splitlines()]

    def cli(self, uid, ref=None, text="س", **kw):
        self.chat.start_turn(uid, {"text": text, "provider": "cli", "model": "opus", "permission": "off", **({"account": ref} if ref else {}), **kw})
        return tc.wait_job(self.chat, uid)

    def test_each_account_runs_in_its_own_config_dir_and_session(self):
        uid = self.conv()
        self.assertIsNone(self.cli(uid, text="أول").error)
        self.assertEqual(self.envs()[-1], {"cfg": "", "tok": "fake-main-token", "key": ""})
        self.assertIsNone(self.cli(uid, "cli:work", "ثانٍ").error)
        self.assertEqual(self.envs()[-1], {"cfg": os.path.realpath(self.cfg), "tok": "", "key": ""})      # رمز الحساب الأساسي لا يتسرّب
        call = tc.fake_log()[-1]
        self.assertNotIn("--resume", call["argv"])                                     # لا --resume بين حسابين
        self.assertIn("أول", call["ctx"])                                              # والتاريخ محقون
        self.cli(uid, "cli:work", "ثالث")
        self.assertIn("--resume", tc.fake_log()[-1]["argv"])
        self.assertEqual(self.rows(uid)[-1]["meta"]["account"], "cli:work")
        rl = json.loads((self.dir / "cli-rate-limit.json").read_text())
        self.assertIn("info", rl["accounts"]["cli:work"])
        with self.assertRaises(am.ArchiveError):
            self.cli(uid, "cli:gone")

    def test_config_dir_outside_accounts_is_refused(self):
        (self.dir / "accounts.json").write_text(json.dumps({"accounts": [{"id": "work", "label": "W", "config_dir": "/etc", "enabled": True}]}))
        with self.assertRaises(am.ArchiveError):
            self.cli(self.conv(), "cli:work")
        self.assertFalse(self.envlog.exists())

    def test_allow_rule_warning_reads_the_account_settings(self):
        (self.cfg / "settings.json").write_text('{"permissions": {"allow": ["Bash(npm:*)"]}}')
        j = self.cli(self.conv(), "cli:work", permission="ask")
        self.assertTrue(any(str(self.cfg) in w or os.path.realpath(self.cfg) in w for w in j.warnings), j.warnings)

    def test_limit_switches_to_the_next_logged_in_account(self):
        with mock.patch.dict(os.environ, LIMIT_DEFAULT="1"):
            self.assertIsNotNone(self.cli(self.conv()).error)
            self.chat.save_settings({"auto_fallback": True})
            uid = self.conv()
            self.assertIsNone(self.cli(uid).error)
            self.assertEqual([bool(e["cfg"]) for e in self.envs()], [False, False, True])
            self.assertEqual(self.rows(uid)[1]["meta"]["account"], "cli:work")
            (self.cfg / ".credentials.json").unlink()                                  # غير مسجَّل الدخول ⇒ ليس بديلاً
            self.assertIsNotNone(self.cli(self.conv()).error)


# ══ HTTP ═════════════════════════════════════════════════════════════════════════════════════════════════
class Http(Base):
    @classmethod
    def setUpClass(cls):
        import server
        # عدة ملفات اختبار في عملية واحدة: آخرها استيراداً يحدد المجلد؛ المهم أنه مؤقت لا data/ الحقيقي
        assert str(server.DATA_DIR) == os.environ["CLAUDE_HUB_DATA"] and server.DATA_DIR != server.HUB_DIR / "data"
        cls.app = server.app

    def req(self, method, path, body=None, headers=tc.HUBH):
        st, raw = tc.call(self.app, method, path, json.dumps(body) if body is not None else "", headers=headers)
        return st, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw)

    def test_routes_guard_masking_and_stream(self):
        self.assertEqual(self.req("POST", "/api/providers/accounts", {"preset": "ollama"}, headers=())[0], 403)
        self.assertIn(b"HubProviders", self.req("GET", "/providers-ui.js")[1])
        self.assertIn(b"/providers-ui.js", self.req("GET", "/")[1])
        s = self.serve([oa_text("عبر HTTP")])
        st, a = self.req("POST", "/api/providers/accounts", {"preset": "custom", "label": "H", "base_url": s.url, "key": KEY})
        self.assertEqual((st, a["key_hint"]), (200, "…9876"))
        p = "/api/providers/accounts/" + a["ref"]
        self.assertTrue(self.req("POST", p + "/check")[1]["check"]["ok"])
        self.assertEqual([m["id"] for m in self.req("GET", p + "/models")[1]["models"]], ["m-a", "m-b"])
        self.assertEqual(self.req("POST", p + "/models/refresh")[0], 200)
        self.assertEqual(self.req("PATCH", p, {"label": "H2"})[1]["label"], "H2")
        for path in ("/api/providers", "/api/chat/config", p + "/models"):
            self.assertNotIn("SUPERSECRET", json.dumps(self.req("GET", path)[1]))
        self.assertIn(a["ref"], [x["ref"] for x in self.req("GET", "/api/chat/config")[1]["accounts"]])
        uid = self.req("POST", "/api/chat/conversations", {})[1]["uuid"]
        self.addCleanup(lambda: self.assertEqual(self.req("DELETE", f"/api/chat/conversations/{uid}")[0], 200))      # القاعدة المؤقتة مشتركة
        st, raw = tc.call(self.app, "POST", f"/api/chat/conversations/{uid}/messages",
                          json.dumps({"text": "س", "account": a["ref"], "model": "m-a", "permission": "off"}), headers=tc.HUBH)
        evs = tc.sse_events(raw)
        self.assertEqual((evs[0]["account"], evs[-1]["status"], evs[-1]["message"]["text"]), (a["ref"], "done", "عبر HTTP"))
        self.assertIn(a["ref"], self.req("GET", "/api/chat/usage/accounts")[1]["accounts"])
        self.assertEqual(self.req("DELETE", p + "/key")[1]["key_set"], False)
        self.assertEqual(self.req("DELETE", p)[0], 200)
        self.assertEqual(self.req("DELETE", p)[0], 404)
        self.assertGreaterEqual(self.req("PATCH", "/api/providers/accounts/cli:default", {"label": "x"})[0], 400)
        self.assertEqual([x["id"] for x in self.req("GET", "/api/accounts")[1]["accounts"]], ["default"])       # حسابات الحلقة كما هي


if __name__ == "__main__":
    unittest.main()
