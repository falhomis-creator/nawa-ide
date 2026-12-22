"""محوّل OpenAI Responses API ‏(‎POST {base}/responses‎): نماذج التفكير الحديثة تجمع فيه التفكير ونداءات الأدوات.

بلا حالة عند المزوّد (‎store: false‎): كل جولة ترسل التاريخ كاملاً، وعناصر التفكير تعود كما وصلت (‎id‎ + ‎encrypted_content‎)
حتى يكمل النموذج تفكيره بين جولات الأدوات. ملخّص التفكير يُعرض ككتلة ‎thinking‎، والمحتوى المشفّر يُحفظ على الكتلة في
‎item‎ ولا يُعرض. Chat Completions يبقى في ‎openai_compat.py‎ كما هو؛ اختيار الواجهة في ‎Registry.adapter‎ (حقل الحساب ‎api‎).
العقد (الحقول وأسماء الأحداث) مثبَّت في ‎specs/003-context-mcp-compaction/plan.md‎ §5.3.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from .base import BlockWriter, ProviderError, RoundResult, TurnRequest, redact, result_text
from .openai_compat import OpenAICompatAdapter
from .transport import http_error, post_sse

INCOMPLETE = {"max_output_tokens": "max_tokens", "content_filter": "refusal"}
TERMINAL = ("response.completed", "response.incomplete", "response.failed")
_EFFORT_ERR = re.compile(r"reasoning|effort|encrypted_content|summary", re.I)
# ما تعلّمناه من رفض الخادم: ‏(الرابط، الموديل) ⇒ خطوة التفكير المقبولة (قيمة effort أو None = بلا حقل reasoning)
_LEARNED: dict = {}


# ── الصيغة الداخلية ⇒ عناصر input ──────────────────────────────────────────────────────────────────────────
def to_input(messages: list) -> list:
    out: list = []
    for m in messages:
        blocks = m["content"]
        if m["role"] == "user":
            for b in blocks:                    # نتائج الأدوات أولاً: تلي نداءاتها مباشرة
                if b.get("type") == "tool_result":
                    out.append({"type": "function_call_output", "call_id": b.get("tool_use_id"),
                                "output": ("[tool error] " if b.get("is_error") else "") + result_text(b.get("content"))})
            parts: list = []
            for b in blocks:
                if b.get("type") == "text" and b.get("text"):
                    parts.append({"type": "input_text", "text": b["text"]})
                elif b.get("type") == "image":
                    s = b["source"]
                    parts.append({"type": "input_image", "image_url": f"data:{s['media_type']};base64,{s['data']}"})
            if parts:
                out.append({"role": "user", "content": parts})
            continue
        items: list = []
        for b in blocks:
            t = b.get("type")
            if t == "thinking" and isinstance(b.get("item"), dict) and b["item"].get("encrypted_content"):
                it = b["item"]                  # عنصر تفكير من Responses نفسه: يعود كما وصل؛ تفكير أي مصدر آخر لا يُرسل
                items.append({"type": "reasoning", **({"id": it["id"]} if it.get("id") else {}),
                              "summary": it.get("summary") or [], "encrypted_content": it["encrypted_content"]})
            elif t == "text" and b.get("text"):
                if items and items[-1].get("type") == "message":
                    items[-1]["content"][0]["text"] += b["text"]
                else:
                    items.append({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": b["text"]}]})
            elif t == "tool_use":
                items.append({"type": "function_call", "call_id": b.get("id"), "name": b.get("name"),
                              "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)})
        while items and items[-1]["type"] == "reasoning":      # رد قُطع بعد التفكير: عنصر تفكير بلا ما يليه يرفضه الخادم
            items.pop()
        out.extend(items)
    return out


def to_tools(defs: list) -> list:
    """الدوال مسطّحة (لا غلاف ‎function‎). ‎strict: false‎ صريحة: مخططات أدواتنا ليست كلها بصيغة المخرجات الصارمة."""
    return [{"type": "function", "name": d["name"], "description": d["description"], "parameters": d["input_schema"], "strict": False}
            for d in defs]


def usage_of(u: dict) -> dict:
    """usage ⇒ الحقول الداخلية (input_tokens بلا المقروء من الكاش، كما عند Anthropic). output_tokens يشمل توكنز التفكير."""
    n = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else 0  # noqa: E731
    cached = n((u.get("input_tokens_details") or {}).get("cached_tokens"))
    return {"input_tokens": max(0, n(u.get("input_tokens")) - cached), "output_tokens": n(u.get("output_tokens")),
            "cache_read_input_tokens": cached}


def _error_of(d: dict) -> tuple:
    """حدث ‎error‎ أو ‎response.failed‎ ⇒ (رمز HTTP تقريبي، الرسالة). الشكلان: حقول في الجذر أو داخل ‎error‎."""
    e = d.get("error") if isinstance(d.get("error"), dict) else ((d.get("response") or {}).get("error") or d)
    code = str(e.get("code") or e.get("type") or "")
    status = 429 if "rate_limit" in code or "quota" in code else 500 if "server" in code else 400
    return status, f"{e.get('message') or code or 'فشل الطلب'}" + (f" ({code})" if code and e.get("message") else "")


class OpenAIResponsesAdapter(OpenAICompatAdapter):
    """يرث ما لا يختلف (الترويسات، ‎/models‎، فحص المفتاح) ويستبدل الطلب وقراءة البث."""

    def _effort_steps(self, effort: str) -> list:
        return [effort] + (["high"] if effort in ("xhigh", "max") else []) + [None]

    def _payload(self, req: TurnRequest, effort: Optional[str], usage: bool = True) -> dict:
        p: dict = {"model": req.model, "input": to_input(req.messages), "stream": True, "store": False}
        if req.system:
            p["instructions"] = req.system
        if req.tools:
            p["tools"] = to_tools(req.tools)
            if not req.allow_tools:
                p["tool_choice"] = "none"
        if effort is not None:
            p["reasoning"] = {"effort": effort, "summary": "auto"}
            p["include"] = ["reasoning.encrypted_content"]
        return p

    def stream(self, req: TurnRequest, sink, part: dict, cancel: Callable[[], bool] = lambda: False, on_open=lambda h: None,
               notice=lambda t: None) -> RoundResult:
        memo = (self.account.base_url, req.model)
        steps = self._effort_steps(req.effort)
        if memo in _LEARNED and (_LEARNED[memo] != "high" or req.effort in ("xhigh", "max")):      # «high» سقفٌ لا حدّ أدنى
            steps = steps[steps.index(_LEARNED[memo]):] if _LEARNED[memo] in steps else [_LEARNED[memo], None]
        i = 0
        while True:
            events = post_sse(self.account.base_url + "/responses", self._headers(), self._payload(req, steps[i]), self.key, cancel, on_open)
            try:
                first = next(events, None)
                break
            except ProviderError as e:
                if e.http_status not in (400, 422) or i + 1 >= len(steps) or not _EFFORT_ERR.search(str(e)):
                    raise
                i += 1
        if i:
            _LEARNED[memo] = steps[i]
            if steps[i] is None:
                notice(f"الموديل {req.model} رفض مستوى التفكير «{req.effort}»؛ أُرسل الطلب بلا تحديده")
        return self._consume(req, first, events, sink, part)

    # ── أحداث البث ⇒ كتل ─────────────────────────────────────────────────────────────────────────────
    def _consume(self, req: TurnRequest, first: Optional[str], events, sink, part: dict) -> RoundResult:
        w = BlockWriter(sink)
        calls: dict = {}                # معرّف العنصر ⇒ {"i": موضع الكتلة, "args": نص الوسائط}
        thinks: dict = {}               # معرّف عنصر التفكير ⇒ كتلته
        model, final = None, None

        def chunks():
            if first is not None:
                yield first
            yield from events

        def call_of(d: dict) -> Optional[dict]:
            return calls.get(d.get("item_id")) or calls.get(f"#{d.get('output_index')}")

        def think_of(d: dict) -> dict:
            key = d.get("item_id") or f"#{d.get('output_index')}"
            if key not in thinks:
                thinks[key] = w.thinking("")
            return thinks[key]
        sink.on_message_start(req.model)
        for data in chunks():
            if data.strip() == "[DONE]":
                break
            try:
                d = json.loads(data)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            t = d.get("type")
            resp = d.get("response") if isinstance(d.get("response"), dict) else {}
            model = resp.get("model") or model
            if isinstance(resp.get("usage"), dict):
                part.update(usage_of(resp["usage"]))
            if t == "error" or t == "response.failed":
                status, msg = _error_of(d)
                raise http_error(status, redact(msg, self.key), None, self.key)
            if t in TERMINAL:
                final = resp
                break
            item = d.get("item") if isinstance(d.get("item"), dict) else {}
            if t == "response.output_item.added" and item.get("type") == "function_call":
                i = w.start({"type": "tool_use", "id": str(item.get("call_id") or item.get("id") or ""), "name": str(item.get("name") or ""),
                             "input": {}})
                c = {"i": i, "args": ""}
                calls[item.get("id") or f"#{d.get('output_index')}"] = calls[f"#{d.get('output_index')}"] = c
                if item.get("arguments"):
                    c["args"] = str(item["arguments"])
                    w.tool_json(i, c["args"])
            elif t == "response.output_text.delta" or t == "response.refusal.delta":
                if isinstance(d.get("delta"), str) and d["delta"]:
                    w.text(d["delta"])
            elif t == "response.reasoning_summary_part.added":
                b = think_of(d)
                if b["thinking"]:               # جزء ملخّص ثانٍ للعنصر نفسه: فقرة جديدة
                    w.thinking("\n\n")
            elif t in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
                if isinstance(d.get("delta"), str) and d["delta"]:
                    think_of(d)
                    w.thinking(d["delta"])
            elif t == "response.function_call_arguments.delta":
                c = call_of(d)
                if c is not None and isinstance(d.get("delta"), str) and d["delta"]:
                    c["args"] += d["delta"]
                    w.tool_json(c["i"], d["delta"])
            elif t == "response.function_call_arguments.done":
                c = call_of(d)
                if c is not None and isinstance(d.get("arguments"), str) and d["arguments"]:
                    c["args"] = d["arguments"]
            elif t == "response.output_item.done":
                if item.get("type") == "reasoning":
                    b = think_of({"item_id": item.get("id"), "output_index": d.get("output_index")})
                    if item.get("encrypted_content"):       # يعود في الجولات التالية كما وصل، ولا يُعرض
                        b["item"] = {"id": item.get("id"), "summary": item.get("summary") or [], "encrypted_content": item["encrypted_content"]}
                    for i in sorted(w.open):                # العنصر اكتمل: تفكير عنصر تالٍ كتلةٌ مستقلة
                        if w.blocks[i] is b:
                            w.stop(i)
                elif item.get("type") == "function_call":
                    c = call_of({"item_id": item.get("id"), "output_index": d.get("output_index")})
                    if c is not None:
                        if isinstance(item.get("arguments"), str) and item["arguments"]:
                            c["args"] = item["arguments"]
                        w.stop(c["i"])
        events.close()
        if final is None:
            raise ProviderError("انقطع البث قبل اكتمال الرد", "network", 502)
        seen = set()
        for c in calls.values():
            if id(c) in seen:
                continue
            seen.add(id(c))
            b = w.blocks[c["i"]]
            try:
                b["input"] = json.loads(c["args"] or "{}")
                if not isinstance(b["input"], dict):
                    raise ValueError
            except ValueError:
                b["input"], b["input_error"] = {}, c["args"][:300]
        w.close_all()
        reason = (final.get("incomplete_details") or {}).get("reason") if final.get("status") == "incomplete" else None
        stop = INCOMPLETE.get(reason, "end_turn") if reason else "end_turn"
        if calls and stop != "refusal":
            stop = "tool_use"
        return RoundResult(w.blocks, stop, dict(part), model or req.model, None)
