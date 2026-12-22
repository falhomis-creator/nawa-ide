"""حلقة أدوات Anthropic Messages API: جولة مبثوثة ⇒ تنفيذ الأدوات ⇒ جولة… حتى الرد النهائي، مع بصمة البادئة التي يرتبط بها توقيع التفكير.

العميل وحزمة anthropic يصلان وسيطين (الاختبارات تحقن عميلاً وهمياً)، والأدوات تُنفَّذ عبر ‎exec_calls‎ من agent/executor.py."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Callable, Optional

# رفض سلامة ⇒ يكمل نموذج بديل داخل الطلب نفسه (API وحده)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
THINKING_TYPES = ("thinking", "redacted_thinking")
_BINDING_ERR = re.compile(r"Invalid\W+signature\W+in\W+(redacted_)?thinking\W+block", re.I)


def _canon(x) -> bytes:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def prefix_head(system: list, tools: Optional[list]):
    """بداية بصمة البادئة: نصوص system ومجموعة الأدوات (مرتبة بالاسم، بلا cache_control) — كما يربطها توقيع التفكير."""
    h = hashlib.sha256()
    h.update(_canon({"system": [b.get("text") for b in system or []],
                     "tools": sorted(({k: v for k, v in t.items() if k != "cache_control"} for t in tools or []),
                                     key=lambda t: str(t.get("name")))}))
    return h


def prefix_hash(head, messages: list) -> str:
    """بصمة مختصرة لـ (system, tools, الرسائل السابقة للرد) كما أُرسلت فعلاً."""
    h = head.copy()
    for m in messages:
        h.update(_canon(m))
    return h.hexdigest()[:24]


def strip_thinking(messages: list) -> list:
    """نسخة من الرسائل بلا كتل thinking/redacted_thinking (تبقى النصوص والأدوات)؛ رسالة assistant فرغت تُحذف."""
    out = []
    for m in messages:
        if m.get("role") != "assistant" or not isinstance(m.get("content"), list):
            out.append(m)
            continue
        c = [b for b in m["content"] if b.get("type") not in THINKING_TYPES]
        if c:
            out.append({**m, "content": c})
    return out


def is_thinking_signature_error(e) -> bool:
    """400 من Anthropic: توقيع كتلة تفكير لا يطابق بادئة المحادثة (أو تالف)."""
    if getattr(e, "status_code", None) != 400:
        return False
    return bool(_BINDING_ERR.search(f"{getattr(e, 'message', '') or ''} {e}"))


def add_usage(acc: dict, usage: Optional[dict]) -> None:
    """يجمع حقول التوكنز من جولات دور واحد (API)."""
    for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        v = (usage or {}).get(k)
        if isinstance(v, int):
            acc[k] = acc.get(k, 0) + v


def api_round(anthropic, client, job, model: str, kw: dict, part: dict):
    """جولة واحدة مبثوثة ⇒ الرسالة النهائية، أو None عند الإيقاف. part يُملأ بالاستهلاك من أحداث البث."""
    if model in FALLBACK_MODELS:
        mgr = client.beta.messages.stream(betas=[FALLBACK_BETA], fallbacks="default", **kw)
    else:
        mgr = client.messages.stream(**kw)
    with mgr as s:
        job.stream = s
        if job.cancel:                  # أُوقف بين الجولات
            return None
        for ev in s:
            if job.cancel:
                break
            et = getattr(ev, "type", "")
            if et == "message_start":
                job.on_message_start(getattr(ev.message, "model", None))
                u = getattr(ev.message, "usage", None)
                if u is not None:
                    part.update({k: v for k, v in u.model_dump(mode="json", exclude_none=True).items() if isinstance(v, int)})
            elif et == "content_block_start":
                job.on_block_start(ev.index, ev.content_block.model_dump(mode="json", by_alias=True, exclude_none=True))
            elif et == "content_block_delta":
                job.on_delta(ev.index, ev.delta.model_dump(mode="json", exclude_none=True))
            elif et == "content_block_stop":
                job.on_block_stop(ev.index)
            elif et == "message_delta":
                u = getattr(ev, "usage", None)
                out = getattr(u, "output_tokens", None) if u is not None else None
                if isinstance(out, int):
                    part["output_tokens"] = out
        if job.cancel:
            return None
        return s.get_final_message()


def run_turn(job, anthropic, client, model: str, kw: dict, messages: list, head, exec_calls: Optional[Callable], max_rounds: int,
             price: Callable) -> None:
    """دور Anthropic: طلب مبثوث، وإن انتهى بـ tool_use تُنفَّذ الأدوات محلياً ويُتابَع حتى الرد النهائي.
    كتل كل جولة تُعاد كما هي (التفكير بتوقيعه)، والاستهلاك يُجمع من كل الجولات.
    kw: وسائط الطلب بلا messages · head: بصمة (system, tools) · exec_calls(calls) ⇒ (نتائج، بلغ السقف؟) أو None بلا أدوات ·
    price(usage, model) ⇒ تكلفة أو None."""
    n_prefix = len(messages)            # ما سبق هذا الرد (التاريخ + رسالة المستخدم): بصمته تُحفظ مع الرد
    job.prefix_hash = prefix_hash(head, messages)
    raw_all: list = []
    total: dict = {}
    cost = 0.0
    part: Optional[dict] = None         # استهلاك الجولة الجارية من أحداث البث (يُحسب حتى لو أُوقفت)
    try:
        while True:
            part = {}
            try:
                final = api_round(anthropic, client, job, model, dict(kw, messages=messages), part)
            except Exception as e:      # noqa: BLE001 — شبكة أمان لخطأ توقيع التفكير فقط؛ غيره يمر كما هو
                if job.binding_retry or job.cancel or not is_thinking_signature_error(e):
                    raise
                # 400 «Invalid signature in thinking block»: تُجرَّد كل كتل التفكير مما سبق رسالة المستخدم
                # (حذف كل التفكير السابق صالح للتوقيع؛ تفكير جولات هذا الدور يبقى) ويُعاد الطلب مرة واحدة
                job.binding_retry = True
                prev = strip_thinking(messages[:n_prefix])
                messages = prev + messages[n_prefix:]
                n_prefix = len(prev)
                job.prefix_hash = prefix_hash(head, prev)
                continue
            usage = final.usage.model_dump(mode="json", exclude_none=True) if final is not None and final.usage else part
            part = None
            add_usage(total, usage)
            cost += price(usage, (final.model if final is not None else None) or job.real_model or model) or 0.0
            if final is None:           # أُوقف أو انقطع في منتصف الجولة
                break
            raw = [b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in final.content]
            raw_all.extend(raw)
            job.stop_reason, job.real_model = final.stop_reason, final.model
            if final.stop_reason == "refusal":
                det = getattr(final, "stop_details", None)
                job.error = "رفض النموذج الإكمال" + (f" ({getattr(det, 'category', None)})" if det else "")
            if final.stop_reason != "tool_use" or exec_calls is None or job.cancel:
                if not job.cancel:
                    job.raw_final = raw_all
                break
            if job.tool_limit:          # طلب السقف الأخير طلب أدوات رغم tool_choice=none: لا حلقة لا نهائية
                job.error = f"بلغ سقف {max_rounds} جولة أدوات ولم يصل رد نهائي"
                break
            calls = [b for b in raw if b.get("type") == "tool_use"]
            results, limit = exec_calls(calls)
            if job.cancel:
                break
            raw_all.extend(results)
            messages = messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": results}]
            if limit:
                job.tool_limit = True
                kw["tool_choice"] = {"type": "none"}
                job.emit({"type": "status", "text": f"⚠️ بلغ سقف {max_rounds} جولة أدوات؛ طلب أخير بلا أدوات"})
            else:
                job.rounds += 1
                job.emit({"type": "status", "text": f"جولة أدوات {job.rounds}/{max_rounds}"})
    except anthropic.AuthenticationError:
        job.error = "مفتاح API غير صالح"
    except anthropic.RateLimitError as e:
        job.error = f"تجاوز حد الاستخدام: {e.message}"
        job.error_kind = "rate_limit"
    except anthropic.APIStatusError as e:
        job.error = f"خطأ API ({e.status_code}): {e.message}"
        job.error_kind = "overloaded" if e.status_code >= 500 else None
    except anthropic.APIConnectionError:
        if not job.cancel:
            job.error = "تعذّر الاتصال بـ API"
    except Exception as e:      # noqa: BLE001 — إغلاق البث عند «إيقاف» يرمي من داخل التكرار
        if not job.cancel:
            raise
    finally:
        if part:
            add_usage(total, part)
            cost += price(part, job.real_model or model) or 0.0
        if total:
            total["rounds"] = job.rounds + (1 if job.tool_limit else 0) + 1
        job.usage = total
        job.cost = round(cost, 6) if total else None
