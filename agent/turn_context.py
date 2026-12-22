"""خطّاف سياق الدور: نص يُلحق بسياق دور واحد لكل المزوّدين (CLI و Anthropic API و OpenAI-compat و Gemini)، مع وسوم تُحفظ في
meta رسالة المستخدم ليُعاد بناء السياق نفسه في «إعادة المحاولة» و«الاستئناف». يُمرَّر داخلياً إلى ‎Chat.start_turn‎ فقط — ليس حقلاً
في جسم HTTP العام. يستعمله جسر Spec-Kit (agent/speckit_run.py) ومحرك الإشارات ‎@mentions‎ (agent/mentions.py).

الشكل: ‎{"text": نص السياق، "checkpoint": فرض نقطة الاسترجاع، "protect": مسارات لا يعدّلها النموذج في هذا الدور، ...وسوم}‎.
الوسوم (مثل ‎"speckit": {...}‎) تظهر في حدث ‎start‎ وتُنسخ إلى meta الرد؛ ولكل وسم معالج اختياري عند نهاية الدور.
"""
from __future__ import annotations

import json
from typing import Callable, Optional

INTERNAL = ("text", "checkpoint", "protect")
FINISHERS: dict = {}            # وسم ⇒ fn(قيمة الوسم، نص الرد) ⇒ القيمة التي تُحفظ في meta الرد


def on_finish(tag: str, fn: Callable) -> None:
    FINISHERS[tag] = fn


def make(text: str, checkpoint: bool = False, protect: Optional[list] = None, **tags) -> dict:
    return {"text": str(text or ""), "checkpoint": bool(checkpoint), "protect": list(protect or []), **tags}


def merge(tc: Optional[dict], text: str, **tags) -> dict:
    """يلحق نصاً ووسوماً بسياق دور قائم أو ينشئه: سياقان في دور واحد (مهمة Spec-Kit مع إشارات) يمران على الخطّاف نفسه."""
    if not tc:
        return make(text, **tags)
    return {**tc, "text": (tc.get("text") or "") + ("\n\n" if tc.get("text") else "") + str(text or ""), **tags}


def user_meta(tc: Optional[dict]) -> dict:
    """ما يُضاف إلى meta رسالة المستخدم."""
    return {"turn_context": tc} if tc else {}


def saved(user_row: dict) -> Optional[dict]:
    """سياق الدور المحفوظ مع رسالة المستخدم (لإعادة المحاولة والاستئناف)، أو None."""
    try:
        tc = (json.loads(user_row.get("meta_json") or "null") or {}).get("turn_context")
    except (ValueError, AttributeError):
        return None
    return tc if isinstance(tc, dict) and isinstance(tc.get("text"), str) else None


def apply(ctx: dict, tc: Optional[dict]) -> dict:
    """سياق المحادثة مع نص الدور ملحقاً بنهايته (السياق الأصلي لا يتغير)."""
    if not tc or not tc.get("text"):
        return ctx
    return {**ctx, "text": (ctx.get("text") or "") + "\n\n" + tc["text"]}


def tags(tc: Optional[dict]) -> dict:
    """الوسوم العامة: تُضاف إلى حدث ‎start‎."""
    return {k: v for k, v in (tc or {}).items() if k not in INTERNAL}


def finish(tc: Optional[dict], text: str, meta: dict) -> None:
    """نهاية الدور: الوسوم إلى meta الرد، بعد معالج كل وسم إن وُجد (مثل تحليل سطر النتيجة). لا يُسقط حفظ الرد أبداً."""
    for k, v in tags(tc).items():
        try:
            meta[k] = FINISHERS[k](v, text) if k in FINISHERS else v
        except Exception:        # noqa: BLE001
            meta[k] = v


def blocked(job, rel: Optional[str]) -> Optional[str]:
    """سبب منع تعديل ملف في هذا الدور (مسار محمي بسياق الدور) أو None. المقارنة بلا حساسية لحالة الأحرف (أقراص ويندوز)."""
    tc = getattr(job, "turn_context", None) or {}
    path = str(rel or "").replace("\\", "/").strip("/").casefold()
    for p in tc.get("protect") or []:
        q = str(p).replace("\\", "/").casefold()
        if path and (path == q.strip("/") or (q.endswith("/") and (path + "/").startswith(q.lstrip("/")))):
            return f"الملف «{rel}» محمي في هذا الدور: لا يعدّله النموذج (المالك يديره من اللوحة). أكمل بقية العمل دونه."
    return None
