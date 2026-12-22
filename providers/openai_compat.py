"""محوّل واحد لكل واجهة متوافقة مع OpenAI Chat Completions (OpenAI و DeepSeek و GLM و OpenRouter و Groq و Ollama وأي رابط مخصص)."""
from __future__ import annotations

import json
import re
import uuid
from typing import Callable, Optional

from .base import Adapter, BlockWriter, ProviderError, RoundResult, TurnRequest, redact, result_text
from .presets import PRESETS
from .think_split import ThinkSplitter
from .transport import get_json, http_error, post_sse

STOP = {"stop": "end_turn", "tool_calls": "tool_use", "function_call": "tool_use", "length": "max_tokens", "content_filter": "refusal"}
_EFFORT_ERR = re.compile(r"reasoning|effort|think", re.I)
_USAGE_ERR = re.compile(r"stream_options|include_usage", re.I)
# ما تعلّمناه من رفض الخادم: ‏(الرابط، الموديل، بأدوات؟) ⇒ {"effort": القيمة المقبولة أو None، "usage": bool}
_LEARNED: dict = {}


# ── الصيغة الداخلية ⇒ رسائل OpenAI ─────────────────────────────────────────────────────────────────────────
def to_messages(system: str, messages: list, echo: str = "", with_tools: bool = False) -> list:
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        blocks = m["content"]
        if m["role"] == "user":
            for b in blocks:                    # نتائج الأدوات أولاً: يجب أن تلي استدعاءاتها مباشرة
                if b.get("type") == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b.get("tool_use_id"),
                                "content": ("[tool error] " if b.get("is_error") else "") + result_text(b.get("content"))})
            parts: list = []
            for b in blocks:
                if b.get("type") == "text" and b.get("text"):
                    parts.append({"type": "text", "text": b["text"]})
                elif b.get("type") == "image":
                    s = b["source"]
                    parts.append({"type": "image_url", "image_url": {"url": f"data:{s['media_type']};base64,{s['data']}"}})
            if parts:
                plain = all(p["type"] == "text" for p in parts)
                out.append({"role": "user", "content": "\n\n".join(p["text"] for p in parts) if plain else parts})
            continue
        msg: dict = {"role": "assistant", "content": "".join(b.get("text") or "" for b in blocks if b.get("type") == "text")}
        calls = []
        for b in blocks:
            if b.get("type") == "tool_use":
                c = {"id": b.get("id"), "type": "function",
                     "function": {"name": b.get("name"), "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}}
                if b.get("extra_content"):
                    c["extra_content"] = b["extra_content"]
                calls.append(c)
        if calls:
            msg["tool_calls"] = calls
        # تفكير فُصل من وسم ‎<think>‎ في النص ليس تفكيراً أصلياً للمزوّد: لا يُعاد إرساله
        thinking = [b for b in blocks if b.get("type") == "thinking" and b.get("source") != "think_tag"]
        if echo == "reasoning_content" and with_tools:
            # DeepSeek: مع الأدوات يُعاد تفكير كل الردود السابقة وإلا 400؛ رد جاء من نموذج آخر لا تفكير له يُعاد ⇒ نص فارغ
            msg["reasoning_content"] = "".join(b.get("thinking") or "" for b in thinking)
        elif echo == "reasoning_details":
            details = [x for b in thinking for x in b.get("details") or []]
            if details:
                msg["reasoning_details"] = details
        out.append(msg)
    return out


def to_tools(defs: list) -> list:
    return [{"type": "function", "function": {"name": d["name"], "description": d["description"], "parameters": d["input_schema"]}} for d in defs]


def usage_of(u: dict) -> dict:
    """usage ⇒ الحقول الداخلية (input_tokens بلا المقروء من الكاش، كما عند Anthropic)."""
    n = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else 0  # noqa: E731
    cached = n((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or n(u.get("prompt_cache_hit_tokens"))
    return {"input_tokens": max(0, n(u.get("prompt_tokens")) - cached), "output_tokens": n(u.get("completion_tokens")),
            "cache_read_input_tokens": cached}


def _merge_details(acc: list, items: list) -> None:
    """أجزاء reasoning_details المبثوثة: المتتابع من النوع والفهرس نفسيهما يُلصق في عنصر واحد."""
    for x in items:
        if not isinstance(x, dict):
            continue
        last = acc[-1] if acc else None
        if last is not None and last.get("type") == x.get("type") and last.get("index") == x.get("index"):
            for k, v in x.items():
                if k in ("text", "summary", "data") and isinstance(v, str):
                    last[k] = (last.get(k) or "") + v
                elif v is not None:
                    last[k] = v
        else:
            acc.append(dict(x))


class OpenAICompatAdapter(Adapter):
    @property
    def preset(self) -> dict:
        return PRESETS.get(self.account.preset, {})

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    # ── مستوى التفكير ────────────────────────────────────────────────────────────────────────────────
    def _effort_steps(self, effort: str) -> list:
        """القيم التي تُجرَّب بالترتيب إن رفضها الخادم؛ None = لا يُرسل الحقل."""
        if not self.preset.get("effort"):
            return [None]
        steps = [effort] + (["high"] if effort in ("xhigh", "max") else [])
        return steps + (["none"] if self.preset.get("none_ok") else []) + [None]

    def _payload(self, req: TurnRequest, effort: Optional[str], usage: bool) -> dict:
        p: dict = {"model": req.model, "stream": True,
                   "messages": to_messages(req.system, req.messages, self.preset.get("echo", ""), bool(req.tools)), **self.preset.get("extra", {})}
        if usage:
            p["stream_options"] = {"include_usage": True}
        if req.tools:
            p["tools"] = to_tools(req.tools)
            if not req.allow_tools:
                p["tool_choice"] = "none"
        if effort is not None:
            if self.preset.get("effort") == "openrouter":
                p["reasoning"] = {"effort": effort}
            else:
                p["reasoning_effort"] = effort
        return p

    def stream(self, req: TurnRequest, sink, part: dict, cancel: Callable[[], bool] = lambda: False, on_open=lambda h: None,
               notice=lambda t: None) -> RoundResult:
        memo = (self.account.base_url, req.model, bool(req.tools))
        known = _LEARNED.get(memo, {})
        steps = self._effort_steps(req.effort)
        if "effort" in known and (known["effort"] != "high" or req.effort in ("xhigh", "max")):      # «high» سقفٌ لا حدّ أدنى
            steps = [known["effort"]] + [s for s in (steps[steps.index(known["effort"]) + 1:] if known["effort"] in steps else [])]
        usage, i = known.get("usage", True), 0
        while True:
            events = post_sse(self.account.base_url + "/chat/completions", self._headers(), self._payload(req, steps[i], usage),
                              self.key, cancel, on_open)
            try:
                first = next(events, None)
                break
            except ProviderError as e:
                msg = str(e)
                if e.http_status not in (400, 422):
                    raise
                if usage and _USAGE_ERR.search(msg):
                    usage = False
                elif i + 1 < len(steps) and _EFFORT_ERR.search(msg):
                    i = steps.index("none") if req.tools and re.search(r"\btools?\b", msg, re.I) and "none" in steps[i + 1:] else i + 1
                elif req.tools and re.search(r"(does not|doesn't|not) support\w* (tools|function)|tool use", msg, re.I):
                    raise ProviderError(f"الموديل {req.model} لا يدعم الأدوات؛ اختر «بدون أدوات» أو موديلاً آخر. ({msg})", "unsupported", 502,
                                        http_status=e.http_status)
                else:
                    raise
        if i or not usage:
            _LEARNED[memo] = {**known, **({"effort": steps[i]} if i else {}), "usage": usage}
            if i and steps[i] in ("none", None):
                notice(f"الموديل {req.model} رفض مستوى التفكير «{req.effort}»" + (" مع الأدوات" if req.tools else "") + "؛ أُرسل الطلب بلا تحديده"
                       + (" (بلا تفكير)" if steps[i] == "none" else ""))
        return self._consume(req, first, events, sink, part)

    # ── أحداث البث ⇒ كتل ─────────────────────────────────────────────────────────────────────────────
    def _consume(self, req: TurnRequest, first: Optional[str], events, sink, part: dict) -> RoundResult:
        w = BlockWriter(sink)
        calls: dict = {}                # مفتاح الاستدعاء ⇒ {"i": موضع الكتلة, "args": نص الوسائط}
        current: dict = {}              # index المزوّد ⇒ مفتاح الاستدعاء الحالي
        model, finish, cost, ended = None, None, None, False
        details: list = []
        split = ThinkSplitter() if self.account.think_tags != "off" else None       # ‎<think>‎ في بداية النص ⇒ كتلة تفكير

        def put(parts: list) -> None:
            for kind, s in parts:
                if kind == "thinking":
                    w.thinking(s)["source"] = "think_tag"
                else:
                    w.text(s)

        def chunks():
            if first is not None:
                yield first
            yield from events
        sink.on_message_start(req.model)
        for data in chunks():
            if data.strip() == "[DONE]":
                ended = True
                break
            try:
                d = json.loads(data)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("error"):
                e = d["error"] if isinstance(d["error"], dict) else {"message": str(d["error"])}
                code = e.get("code")
                raise http_error(code if isinstance(code, int) and code >= 400 else 500, redact(str(e.get("message") or e), self.key), None, self.key)
            model = d.get("model") or model
            u = d.get("usage")
            if isinstance(u, dict):
                part.update(usage_of(u))
                if isinstance(u.get("cost"), (int, float)):
                    cost = float(u["cost"])
            for ch in d.get("choices") or []:
                delta = ch.get("delta") or {}
                think = delta.get("reasoning_content") or delta.get("reasoning")
                if split is not None and ((isinstance(think, str) and think) or delta.get("reasoning_details")):
                    put(split.disable())                # تفكير أصلي من المزوّد: الفاصل يتوقف في هذا الرد
                    split = None
                if isinstance(think, str) and think:
                    w.thinking(think)
                if isinstance(delta.get("reasoning_details"), list):
                    _merge_details(details, delta["reasoning_details"])
                if isinstance(delta.get("content"), str) and delta["content"]:
                    if split is not None:
                        put(split.feed(delta["content"]))
                    else:
                        w.text(delta["content"])
                if split is not None and delta.get("tool_calls"):
                    put(split.flush())                  # ما حُجز من النص يخرج قبل كتلة الأداة (الترتيب كما وصل)
                for tc in delta.get("tool_calls") or []:
                    self._tool_delta(w, calls, current, tc)
                finish = ch.get("finish_reason") or finish
        events.close()
        if not ended and finish is None:
            raise ProviderError("انقطع البث قبل اكتمال الرد", "network", 502)
        if split is not None:
            put(split.flush())
        for c in calls.values():
            b = w.blocks[c["i"]]
            try:
                b["input"] = json.loads(c["args"] or "{}")
                if not isinstance(b["input"], dict):
                    raise ValueError
            except ValueError:
                b["input"], b["input_error"] = {}, c["args"][:300]
        w.close_all()
        if details:                     # تُحفظ مع التفكير وتُعاد كما هي في الجولات التالية
            t = next((b for b in w.blocks if b["type"] == "thinking" and b.get("source") != "think_tag"), None)
            if t is None:
                t = {"type": "thinking", "thinking": ""}
                w.blocks.insert(0, t)
            t["details"] = details
        stop = "tool_use" if calls and finish != "content_filter" else STOP.get(finish or "stop", "end_turn")
        return RoundResult(w.blocks, stop, dict(part), model or req.model, cost)

    @staticmethod
    def _tool_delta(w: BlockWriter, calls: dict, current: dict, tc: dict) -> None:
        fn = tc.get("function") or {}
        idx = tc.get("index", 0)
        key, tid = current.get(idx), tc.get("id")
        # بعض الخوادم ترسل كل الاستدعاءات بالفهرس 0 ومعرّفات مختلفة: معرّف جديد ⇒ استدعاء جديد
        if key is None or (tid and tid != calls[key]["id"]):
            key = tid or f"call_{uuid.uuid4().hex[:20]}"
            current[idx] = key
            i = w.start({"type": "tool_use", "id": key, "name": str(fn.get("name") or ""), "input": {}})
            calls[key] = {"i": i, "id": key, "args": ""}
        c = calls[key]
        if tc.get("extra_content"):
            w.blocks[c["i"]]["extra_content"] = tc["extra_content"]
        args = fn.get("arguments")
        if isinstance(args, dict):
            args = json.dumps(args, ensure_ascii=False)
        if args:
            c["args"] += args
            w.tool_json(c["i"], args)

    # ── النماذج والفحص ───────────────────────────────────────────────────────────────────────────────
    def list_models(self) -> list:
        d = get_json(self.account.base_url + "/models", self._headers(), self.key)
        rows = d.get("data") or d.get("models") or []
        out = [{"id": str(m["id"]), "label": str(m.get("name") or m["id"])} for m in rows if isinstance(m, dict) and m.get("id")]
        return sorted(out, key=lambda m: m["id"])

    def verify_key(self) -> bool:
        if not self.key:
            return False
        if self.preset.get("key_url"):
            get_json(self.account.base_url + self.preset["key_url"], self._headers(), self.key)
            return True
        self.list_models()
        return self.account.preset not in ("custom", "ollama")      # خادم مجهول قد يعرض القائمة بلا فحص للمفتاح
