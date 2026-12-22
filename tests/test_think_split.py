#!/usr/bin/env python3
"""اختبارات فاصل ‎<think>‎ (providers/think_split.py) وربطه بمحوّل OpenAI-compat — offline: خادم وهمي على 127.0.0.1:
    cd ~/claude-hub && .venv/bin/python -m unittest -v tests.test_think_split"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HUB, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
import test_agent as ta  # noqa: E402 — مساعدات Chat الكاملة (بيئتها المؤقتة تُضبط عند أول استعمال لا عند الاستيراد)
from fake_providers import FakeServer, oa, oa_text, oa_tools  # noqa: E402
from providers import openai_compat  # noqa: E402
from providers.base import Account, NullSink, ProviderError, TurnRequest  # noqa: E402
from providers.registry import Registry  # noqa: E402
from providers.think_split import ThinkSplitter, split_text  # noqa: E402

KEY = "test-key-NOTAREALKEY-0000"


def run(frames) -> tuple:
    """مقاطع بالترتيب ⇒ (التفكير، النص) بعد دمج المتتابع من النوع نفسه."""
    sp = ThinkSplitter()
    parts = [p for f in frames for p in sp.feed(f)] + sp.flush()
    return "".join(t for k, t in parts if k == "thinking"), "".join(t for k, t in parts if k == "text")


def kinds(frames) -> list:
    """تسلسل الأنواع بعد دمج المتتابع: التفكير لا يأتي بعد النص أبداً."""
    sp = ThinkSplitter()
    out: list = []
    for k, _ in [p for f in frames for p in sp.feed(f)] + sp.flush():
        if not out or out[-1] != k:
            out.append(k)
    return out


class Rec(NullSink):
    def __init__(self):
        self.ev = []

    def on_block_start(self, i, b):
        self.ev.append(("start", i, b["type"]))

    def on_delta(self, i, d):
        self.ev.append(("delta", i, d["type"]))

    def on_block_stop(self, i):
        self.ev.append(("stop", i))


class Machine(unittest.TestCase):
    CASES = {
        "<think>أحلل الطلب</think>الجواب": ("أحلل الطلب", "الجواب"),
        "<think>a</think>": ("a", ""),
        "  \n<think>\n  خطوة 1\n  خطوة 2\n</think>\n\nالنتيجة\n": ("خطوة 1\n  خطوة 2", "النتيجة\n"),
        "<THINK>x</Think> y": ("x", "y"),
        "<think></think>مباشرة": ("", "مباشرة"),
        "<think>  \n </think>  نص": ("", "نص"),
        "<think>لم يُغلق أبداً </thi": ("لم يُغلق أبداً </thi", ""),
        "<think>a </thinkx> b</think>c": ("a </thinkx> b", "c"),
        "<think>a</think>b<think>c</think>d": ("a", "b<think>c</think>d"),
        "نص عادي بلا وسوم": ("", "نص عادي بلا وسوم"),
        "  مسافات بادئة تبقى": ("", "  مسافات بادئة تبقى"),
        "شرح: الوسم <think>x</think> يبقى": ("", "شرح: الوسم <think>x</think> يبقى"),
        "```xml\n<think>داخل سياج</think>\n```": ("", "```xml\n<think>داخل سياج</think>\n```"),
        "<thinker>ليس وسماً</thinker>": ("", "<thinker>ليس وسماً</thinker>"),
        "</think>ختامي بلا افتتاحي": ("", "</think>ختامي بلا افتتاحي"),
        "<thi": ("", "<thi"),
        "< think>x</think>": ("", "< think>x</think>"),
        "\n\n": ("", "\n\n"),
        "": ("", ""),
    }

    def test_whole_text(self):
        for text, want in self.CASES.items():
            self.assertEqual(split_text(text), want, repr(text))
            self.assertEqual(run([text]), want, repr(text))

    def test_every_split_into_two_and_three_frames_matches_the_whole(self):
        """AC-4.1"""
        n = 0
        for text, want in self.CASES.items():
            for i in range(len(text) + 1):
                self.assertEqual(run([text[:i], text[i:]]), want, (text, i))
                for j in range(i, len(text) + 1):
                    frames = [text[:i], text[i:j], text[j:]]
                    self.assertEqual(run(frames), want, (text, i, j))
                    self.assertIn(kinds(frames), ([], ["thinking"], ["text"], ["thinking", "text"]), (text, i, j))
                    n += 1
            self.assertEqual(run(list(text)), want, repr(text))                    # محرفاً محرفاً
        self.assertGreater(n, 5000)

    def test_text_is_not_delayed_beyond_a_tag(self):
        """FR-402: النص العادي يخرج فور وصوله؛ والحجز لا يتجاوز بادئة وسم محتملة."""
        sp = ThinkSplitter()
        self.assertEqual(sp.feed("مرحباً"), [("text", "مرحباً")])
        self.assertEqual(sp.feed(" <think>"), [("text", " <think>")])
        sp = ThinkSplitter()
        self.assertEqual((sp.feed("<th"), sp.feed("ink>أف"), sp.feed("كر</th")), ([], [("thinking", "أف")], [("thinking", "كر")]))
        self.assertEqual(sp.buf, "</th")
        self.assertEqual((sp.feed("ink>\n"), sp.feed("\nجواب"), sp.feed(" ثم <think>")), ([], [("text", "جواب")], [("text", " ثم <think>")]))
        sp = ThinkSplitter()                                                       # مسافات بادئة كثيرة: ليس رداً يبدأ بوسم
        self.assertEqual(sp.feed(" " * 300), [("text", " " * 300)])

    def test_disable_releases_what_was_held(self):
        sp = ThinkSplitter()
        self.assertEqual((sp.feed(" <thi"), sp.disable(), sp.feed("nk>x</think>")), ([], [("text", " <thi")], [("text", "nk>x</think>")]))
        self.assertEqual(ThinkSplitter().disable(), [])


class Adapter(unittest.TestCase):
    def setUp(self):
        self.servers = []
        self.addCleanup(lambda: [s.close() for s in self.servers])
        openai_compat._LEARNED.clear()

    def serve(self, *replies):
        replies = list(replies)
        s = FakeServer(lambda req: replies.pop(0) if len(replies) > 1 else replies[0])
        self.servers.append(s)
        return s

    def adapter(self, s, preset="custom", **acc):
        return openai_compat.OpenAICompatAdapter(Account("t", "openai", "T", preset=preset, base_url=s.url, **acc), KEY)

    @staticmethod
    def req(**kw):
        return TurnRequest(**{"model": "m", "system": "sys", "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}], **kw})

    @staticmethod
    def frames(*chunks, finish="stop"):
        return {"sse": [oa({"role": "assistant", "content": ""})] + [oa({"content": c}) for c in chunks] + [oa(finish=finish), "[DONE]"]}

    def test_think_tag_becomes_a_thinking_block_in_stream_order(self):
        """FR-401 و AC-4.7 — الوسم مقسوم بين الإطارات."""
        s = self.serve(self.frames("<th", "ink>\nأحلل ", "الطلب\n</thi", "nk>\n\nالجواب ", "هنا"))
        rec = Rec()
        r = self.adapter(s).stream(self.req(), rec, {})
        self.assertEqual(r.blocks, [{"type": "thinking", "thinking": "أحلل الطلب", "source": "think_tag"}, {"type": "text", "text": "الجواب هنا"}])
        self.assertEqual([e for e in rec.ev if e[0] != "delta"], [("start", 0, "thinking"), ("stop", 0), ("start", 1, "text"), ("stop", 1)])
        self.assertEqual({e[2] for e in rec.ev if e[0] == "delta" and e[1] == 0}, {"thinking_delta"})
        self.assertEqual(r.stop_reason, "end_turn")

    def test_text_elsewhere_is_untouched(self):
        """AC-4.2 و FR-404."""
        for text in ("هذا شرح:\n```xml\n<think>مثال</think>\n```\nانتهى", "الوسم <think> في منتصف الجملة", "  نص عادي"):
            s = self.serve(oa_text(text))
            self.assertEqual(self.adapter(s).stream(self.req(), NullSink(), {}).blocks, [{"type": "text", "text": text}], text)

    def test_native_reasoning_turns_the_splitter_off(self):
        """AC-4.3 و FR-403 — reasoning_content و reasoning و reasoning_details."""
        text = "<think>ليس تفكيراً</think> نص"
        for field in ("reasoning_content", "reasoning"):
            s = self.serve(oa_text(text, think="تفكير أصلي", field=field))
            r = self.adapter(s).stream(self.req(), NullSink(), {})
            self.assertEqual(r.blocks, [{"type": "thinking", "thinking": "تفكير أصلي"}, {"type": "text", "text": text}], field)
        det = [{"type": "reasoning.text", "index": 0, "text": "أصلي"}]
        s = self.serve({"sse": [oa({"reasoning_details": det}), oa({"content": text}), oa(finish="stop"), "[DONE]"]})
        r = self.adapter(s, "openrouter").stream(self.req(), NullSink(), {})
        self.assertEqual(r.blocks, [{"type": "thinking", "thinking": "", "details": det}, {"type": "text", "text": text}])

    def test_unclosed_and_empty_tags(self):
        """AC-4.4 والحالتان الحدّيتان."""
        r = self.adapter(self.serve(self.frames("<think>أفكر ", "ولم أنتهِ"))).stream(self.req(), NullSink(), {})
        self.assertEqual(r.blocks, [{"type": "thinking", "thinking": "أفكر ولم أنتهِ", "source": "think_tag"}])            # بلا نص، كما اليوم
        r = self.adapter(self.serve(self.frames("<think>", "</think>", "\nجواب"))).stream(self.req(), NullSink(), {})
        self.assertEqual(r.blocks, [{"type": "text", "text": "جواب"}])

    def test_tool_calls_after_thinking_keep_their_order(self):
        s = self.serve({"sse": [oa({"role": "assistant", "content": "<think>أحتاج الملف</think>"}),
                                oa({"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a"}'}}]}),
                                oa(finish="tool_calls"), "[DONE]"]})
        rec = Rec()
        r = self.adapter(s).stream(self.req(tools=[{"name": "read_file", "description": "d", "input_schema": {"type": "object"}}]), rec, {})
        self.assertEqual([b["type"] for b in r.blocks], ["thinking", "tool_use"])
        self.assertEqual((r.blocks[1]["input"], r.stop_reason), ({"path": "a"}, "tool_use"))
        self.assertEqual([e[2] for e in rec.ev if e[0] == "start"], ["thinking", "tool_use"])
        # نص قصير يشبه بداية وسم (أو مسافة) يسبق الأداة: يبقى قبلها كما وصل، ولا يتأخر إلى نهاية البث
        call = {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]}
        for lead in ("\n", "<", "  <thi"):
            s = self.serve({"sse": [oa({"role": "assistant", "content": lead}), oa(call), oa(finish="tool_calls"), "[DONE]"]})
            r = self.adapter(s).stream(self.req(), NullSink(), {})
            self.assertEqual([(b["type"], b.get("text")) for b in r.blocks], [("text", lead), ("tool_use", None)], repr(lead))
        s = self.serve({"sse": [oa({"content": "<think>لم يُغلق"}), oa(call), oa(finish="tool_calls"), "[DONE]"]})
        self.assertEqual([b["type"] for b in self.adapter(s).stream(self.req(), NullSink(), {}).blocks], ["thinking", "tool_use"])

    def test_account_setting_off_keeps_the_text_literal(self):
        """FR-406"""
        text = "<think>يبقى</think>نص"
        r = self.adapter(self.serve(oa_text(text)), think_tags="off").stream(self.req(), NullSink(), {})
        self.assertEqual(r.blocks, [{"type": "text", "text": text}])
        r = self.adapter(self.serve(oa_text(text)), think_tags="auto").stream(self.req(), NullSink(), {})
        self.assertEqual([b["type"] for b in r.blocks], ["thinking", "text"])

    def test_complete_returns_the_answer_without_the_thought(self):
        """AC-4.5 و FR-405 — استخراج الذاكرة من نموذج يبدأ رده بـ ‎<think>‎."""
        answer = {"changes": ["قرار"], "global_changed": False}
        s = self.serve(oa_text("<think>\nسأكتب JSON فيه { و }\n</think>\n\n" + json.dumps(answer, ensure_ascii=False)))
        self.assertEqual(json.loads(self.adapter(s).complete("استخرج", "m")), answer)

    def test_split_thought_is_never_sent_back(self):
        """AC-4.6 — حتى عند مزوّد يعيد التفكير الأصلي (DeepSeek مع الأدوات، OpenRouter)."""
        tools = [{"name": "read_file", "description": "d", "input_schema": {"type": "object"}}]
        hist = [{"role": "user", "content": [{"type": "text", "text": "س"}]},
                {"role": "assistant", "content": [{"type": "thinking", "thinking": "فكرة من الوسم", "source": "think_tag"}, {"type": "text", "text": "ج"}]},
                {"role": "assistant", "content": [{"type": "thinking", "thinking": "تفكير أصلي", "details": [{"type": "reasoning.text", "text": "أصلي"}]},
                                                  {"type": "text", "text": "ج2"}]},
                {"role": "user", "content": [{"type": "text", "text": "س2"}]}]
        for preset in ("custom", "deepseek", "openrouter"):
            s = self.serve(oa_text("تم"))
            self.adapter(s, preset).stream(self.req(messages=hist, tools=tools), NullSink(), {})
            body = json.dumps(s.posts()[0]["body"], ensure_ascii=False)
            self.assertNotIn("فكرة من الوسم", body, preset)
            self.assertNotIn("<think>", body, preset)
            msgs = [m for m in s.posts()[0]["body"]["messages"] if m["role"] == "assistant"]
            self.assertEqual([m["content"] for m in msgs], ["ج", "ج2"])
            if preset == "deepseek":
                self.assertEqual([m["reasoning_content"] for m in msgs], ["", "تفكير أصلي"])
            if preset == "openrouter":
                self.assertEqual(("reasoning_details" in msgs[0], msgs[1]["reasoning_details"][0]["text"]), (False, "أصلي"))


class AccountSetting(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="think-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.reg = Registry(self.dir)

    def test_think_tags_is_optional_and_validated(self):
        a = self.reg.add({"preset": "custom", "base_url": "http://127.0.0.1:9/v1", "key": KEY})
        self.assertEqual(a["think_tags"], "auto")
        saved = json.loads((self.dir / "provider-accounts.json").read_text())["accounts"][0]
        self.assertNotIn("think_tags", saved)                                      # الافتراضي لا يُكتب: الملف كما كان
        self.assertEqual(self.reg.get(a["ref"]).think_tags, "auto")
        self.assertEqual(self.reg.patch(a["ref"], {"think_tags": "off"})["think_tags"], "off")
        self.assertEqual(self.reg.get(a["ref"]).think_tags, "off")
        self.assertEqual(self.reg.adapter(self.reg.get(a["ref"])).account.think_tags, "off")
        for bad in ("on", "", None, 1):
            with self.assertRaises(ProviderError):
                self.reg.patch(a["ref"], {"think_tags": bad})
            with self.assertRaises(ProviderError):
                self.reg.add({"preset": "custom", "base_url": "http://127.0.0.1:9/v1", "key": KEY, "think_tags": bad})
        b = self.reg.add({"preset": "ollama", "think_tags": "off"})
        self.assertEqual((b["think_tags"], len(self.reg.overview()["accounts"]) >= 2), ("off", True))
        self.assertNotIn(KEY, json.dumps(self.reg.overview()))


class ChatThink(ta.ChatBase):
    """من طرف إلى طرف عبر Chat: الرد يُحفظ بكتلتين، والتفكير المفصول لا يعود في الدور التالي."""

    def test_reply_is_saved_split_and_the_thought_is_not_replayed(self):
        fp = self.e.fp
        s, ref = self.account("openai", [fp.oa_text("<think>\nأحلل السؤال\n</think>\n\nالجواب النهائي"), fp.oa_text("جواب ثانٍ")])
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", permission="off")
        self.assertIsNone(j.error)
        a = self.rows(uid)[1]
        self.assertEqual(([b["type"] for b in a["blocks"]], a["text"], a["meta"]["status"]), (["thinking", "text"], "الجواب النهائي", "done"))
        self.assertEqual(a["blocks"][0]["thinking"], "أحلل السؤال")
        starts = [e["block"]["type"] for e in j.events if e["type"] == "block_start"]
        self.assertEqual(starts, ["thinking", "text"])
        self.assertIsNone(self.send(uid, account=ref, model="m-a", permission="off").error)
        body = json.dumps(s.posts()[1]["body"], ensure_ascii=False)
        self.assertIn("الجواب النهائي", body)
        self.assertNotIn("أحلل السؤال", body)
        self.assertNotIn("<think>", body)


if __name__ == "__main__":
    unittest.main()
