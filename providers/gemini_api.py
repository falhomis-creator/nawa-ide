"""محوّل Gemini المباشر: ‎models/{model}:streamGenerateContent?alt=sse‎.

توقيع التفكير (thoughtSignature) يصل على جزء functionCall الأول من كل جولة أو على آخر جزء نص، وإعادته في الجزء نفسه إلزامية داخل
الدور الحالي (وإلا 400)؛ يُحفظ في حقل signature على الكتلة المقابلة."""
from __future__ import annotations

import json
import re
import uuid
from typing import Callable, Optional
from urllib.parse import quote

from .base import Adapter, BlockWriter, ProviderError, RoundResult, TurnRequest, result_text
from .transport import get_json, http_error, post_sse

SCHEMA_KEYS = ("type", "description", "enum", "required", "minimum", "maximum", "minItems", "maxItems", "nullable", "format")
BUDGETS = {"low": 2048, "medium": 8192, "high": -1, "xhigh": 24576, "max": 24576}        # سلسلة 2.5 لا تعرف thinkingLevel
REFUSALS = ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII")
_LEARNED: dict = {}


def to_schema(s: dict) -> dict:
    """JSON Schema ⇒ المجموعة الجزئية التي يقبلها functionDeclarations (بلا additionalProperties)."""
    out = {k: s[k] for k in SCHEMA_KEYS if k in s}
    if isinstance(s.get("properties"), dict):
        out["properties"] = {k: to_schema(v) for k, v in s["properties"].items()}
    if isinstance(s.get("items"), dict):
        out["items"] = to_schema(s["items"])
    return out


def to_tools(defs: list) -> list:
    return [{"functionDeclarations": [{"name": d["name"], "description": d["description"], "parameters": to_schema(d["input_schema"])} for d in defs]}]


def to_contents(messages: list) -> list:
    out: list = []
    calls: dict = {}                    # tool_use_id ⇒ (الاسم، معرّف Gemini إن وُجد)
    for m in messages:
        parts: list = []
        for b in m["content"]:
            t, sig = b.get("type"), None
            if t == "text" and (b.get("text") or b.get("signature")):
                p, sig = {"text": b.get("text") or ""}, b.get("signature")
            elif t == "image":
                p = {"inlineData": {"mimeType": b["source"]["media_type"], "data": b["source"]["data"]}}
            elif t == "tool_use":
                calls[b.get("id")] = (b.get("name"), b.get("call_id"))
                p, sig = {"functionCall": {"name": b.get("name"), "args": b.get("input") or {}}}, b.get("signature")
                if b.get("call_id"):
                    p["functionCall"]["id"] = b["call_id"]
            elif t == "tool_result":
                name, cid = calls.get(b.get("tool_use_id"), ("unknown", None))
                p = {"functionResponse": {"name": name, "response": {"error" if b.get("is_error") else "result": result_text(b.get("content"))}}}
                if cid:
                    p["functionResponse"]["id"] = cid
            else:                       # ملخص التفكير لا يُعاد؛ التوقيع وحده يحمل السياق
                continue
            if sig and m["role"] == "assistant":
                p["thoughtSignature"] = sig
            parts.append(p)
        if parts:
            role = "model" if m["role"] == "assistant" else "user"
            if out and out[-1]["role"] == role:
                out[-1]["parts"] += parts
            else:
                out.append({"role": role, "parts": parts})
    return out


def usage_of(u: dict) -> dict:
    n = lambda k: u.get(k) if isinstance(u.get(k), int) else 0  # noqa: E731
    cached = n("cachedContentTokenCount")
    return {"input_tokens": max(0, n("promptTokenCount") + n("toolUsePromptTokenCount") - cached), "cache_read_input_tokens": cached,
            "output_tokens": n("candidatesTokenCount") + n("thoughtsTokenCount")}


class GeminiAdapter(Adapter):
    def _headers(self) -> dict:
        return {"x-goog-api-key": self.key or ""}       # في ترويسة لا في الرابط: الروابط تُسجَّل

    @staticmethod
    def _thinking_steps(model: str, effort: str) -> list:
        """إعدادات تفكير تُجرَّب بالترتيب إن رُفضت؛ None = الافتراضي عند النموذج."""
        if re.search(r"gemini-2\.5", model):
            return [{"includeThoughts": True, "thinkingBudget": BUDGETS.get(effort, -1)}, {"includeThoughts": True}, None]
        level = "xhigh" if effort in ("xhigh", "max") else effort
        return [{"includeThoughts": True, "thinkingLevel": level}] + \
            ([{"includeThoughts": True, "thinkingLevel": "high"}] if level == "xhigh" else []) + [{"includeThoughts": True}, None]

    def _payload(self, req: TurnRequest, thinking: Optional[dict]) -> dict:
        p: dict = {"contents": to_contents(req.messages)}
        if req.system:
            p["systemInstruction"] = {"parts": [{"text": req.system}]}
        if req.tools:
            p["tools"] = to_tools(req.tools)
            if not req.allow_tools:
                p["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
        if thinking is not None:
            p["generationConfig"] = {"thinkingConfig": thinking}
        return p

    def stream(self, req: TurnRequest, sink, part: dict, cancel: Callable[[], bool] = lambda: False, on_open=lambda h: None,
               notice=lambda t: None) -> RoundResult:
        model = req.model.removeprefix("models/")
        url = f"{self.account.base_url}/models/{quote(model, safe='')}:streamGenerateContent?alt=sse"
        steps = self._thinking_steps(model, req.effort)
        i = min(_LEARNED.get((model, req.effort), 0), len(steps) - 1)
        while True:
            events = post_sse(url, self._headers(), self._payload(req, steps[i]), self.key, cancel, on_open)
            try:
                first = next(events, None)
                break
            except ProviderError as e:
                if e.http_status != 400 or e.kind != "bad_request" or i + 1 >= len(steps) or \
                        not re.search(r"thinking|includeThoughts|include_thoughts", str(e), re.I) or re.search("signature", str(e), re.I):
                    raise
                i += 1
        if i:
            _LEARNED[(model, req.effort)] = i
        return self._consume(req, first, events, sink, part)

    def _consume(self, req: TurnRequest, first: Optional[str], events, sink, part: dict) -> RoundResult:
        w = BlockWriter(sink)
        model, finish, blocked, called = None, None, None, False
        sink.on_message_start(req.model)

        def chunks():
            if first is not None:
                yield first
            yield from events
        for data in chunks():
            try:
                d = json.loads(data)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("error"):
                e = d["error"]
                raise http_error(e.get("code") if isinstance(e.get("code"), int) else 500, str(e.get("message") or e), None, self.key)
            model = d.get("modelVersion") or model
            if isinstance(d.get("usageMetadata"), dict):
                part.update(usage_of(d["usageMetadata"]))
            blocked = (d.get("promptFeedback") or {}).get("blockReason") or blocked
            for cand in (d.get("candidates") or [])[:1]:
                finish = cand.get("finishReason") or finish
                for p in (cand.get("content") or {}).get("parts") or []:
                    sig = p.get("thoughtSignature")
                    if "functionCall" in p:
                        fc = p["functionCall"] or {}
                        args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                        block = {"type": "tool_use", "id": fc.get("id") or f"call_{uuid.uuid4().hex[:20]}", "name": str(fc.get("name") or ""), "input": args}
                        if fc.get("id"):
                            block["call_id"] = fc["id"]
                        if sig:
                            block["signature"] = sig
                        w.close_all()
                        i = w.start(block)
                        w.tool_json(i, json.dumps(args, ensure_ascii=False))
                        w.stop(i)
                        called = True
                    elif isinstance(p.get("text"), str):
                        if p.get("thought"):
                            if p["text"]:
                                w.thinking(p["text"])
                        elif p["text"] or sig:
                            b = w.text(p["text"])           # قد يصل التوقيع على جزء نص فارغ في آخر البث
                            if sig:
                                b["signature"] = sig
        events.close()
        w.close_all()
        if blocked or finish in REFUSALS:
            return RoundResult(w.blocks, "refusal", dict(part), model or req.model)
        if finish is None:
            raise ProviderError("انقطع البث قبل اكتمال الرد", "network", 502)
        if finish in ("MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL") and not called:
            raise ProviderError(f"أخرج Gemini استدعاء أداة غير صالح ({finish})؛ أعد المحاولة", "bad_response", 502)
        stop = "tool_use" if called else ("max_tokens" if finish == "MAX_TOKENS" else "end_turn")
        return RoundResult(w.blocks, stop, dict(part), model or req.model)

    def list_models(self) -> list:
        out, token = [], ""
        for _ in range(10):
            d = get_json(f"{self.account.base_url}/models?pageSize=1000" + (f"&pageToken={quote(token, safe='')}" if token else ""), self._headers(), self.key)
            for m in d.get("models") or []:
                if isinstance(m, dict) and "generateContent" in (m.get("supportedGenerationMethods") or []):
                    mid = str(m.get("name") or "").removeprefix("models/")
                    if mid:
                        out.append({"id": mid, "label": str(m.get("displayName") or mid)})
            token = str(d.get("nextPageToken") or "")
            if not token:
                break
        return out
