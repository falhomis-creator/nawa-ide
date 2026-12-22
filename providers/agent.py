"""حلقة الأدوات للمحوّلات (OpenAI-compat و Gemini): جولة مبثوثة ⇒ تنفيذ الأدوات ⇒ جولة… حتى الرد النهائي.

لا تنفّذ أداة بنفسها: ‎exec_calls‎ تأتي من ‎chat_module.Chat._exec_tool_calls‎، وهي نفسها التي تستعملها حلقة Anthropic، فكل المزوّدين
يمرون على ProjectTools وفحوص الجذر والملفات الحساسة وتصنيف الأوامر وبطاقة الموافقة ذاتها."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from .base import Adapter, Cancelled, ProviderError, TurnRequest

TOKENS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def run_turn(job, adapter: Adapter, req: TurnRequest, exec_calls: Callable, max_rounds: int, price: Callable) -> None:
    """exec_calls(calls) ⇒ (نتائج tool_result، بلغ السقف؟). price(usage, model) ⇒ تكلفة أو None."""
    raw_all: list = []
    total: dict = {}
    cost, priced = 0.0, True

    def account_for(usage: dict, model, given=None) -> None:
        nonlocal cost, priced
        if not usage:
            return
        for k in TOKENS:
            if usage.get(k):
                total[k] = total.get(k, 0) + usage[k]
        c = given if given is not None else price(usage, model)
        priced = priced and c is not None
        cost += c or 0.0

    def on_open(handle) -> None:
        job.stream = handle

    def notice(text: str) -> None:
        job.warnings.append(text)
        job.emit({"type": "warning", "message": text})

    part: dict = {}
    try:
        while True:
            part = {}
            r = adapter.stream(req, job, part, lambda: job.cancel, on_open, notice)
            account_for(r.usage, r.model, r.cost)
            part = {}
            raw_all.extend(r.blocks)
            job.stop_reason, job.real_model = r.stop_reason, r.model
            if job.cancel:
                break
            if r.stop_reason == "refusal":
                job.error = "رفض النموذج الإكمال"
            calls = [b for b in r.blocks if b.get("type") == "tool_use"]
            if r.stop_reason != "tool_use" or not calls:
                if not job.error and not any(b.get("type") == "text" and b.get("text") for b in r.blocks):
                    job.error = "بلغ الرد حد الطول قبل أن يكتب النموذج جواباً" if r.stop_reason == "max_tokens" else "أنهى النموذج الرد بلا نص"
                job.raw_final = raw_all
                break
            if not req.tools:
                job.error = "طلب النموذج أداة رغم أن الأدوات غير مفعّلة"
                break
            if job.tool_limit:          # تجاهل المنع في طلب السقف الأخير: لا حلقة لا نهائية
                job.error = f"بلغ سقف {max_rounds} جولة أدوات ولم يصل رد نهائي"
                break
            results, limit = exec_calls(calls)
            if job.cancel:
                break
            for b in calls:
                b.pop("input_error", None)
            raw_all.extend(results)
            req = replace(req, messages=req.messages + [{"role": "assistant", "content": r.blocks}, {"role": "user", "content": results}])
            if limit:
                job.tool_limit = True
                req = replace(req, allow_tools=False)
                job.emit({"type": "status", "text": f"⚠️ بلغ سقف {max_rounds} جولة أدوات؛ طلب أخير بلا أدوات"})
            else:
                job.rounds += 1
                job.emit({"type": "status", "text": f"جولة أدوات {job.rounds}/{max_rounds}"})
    except Cancelled:
        pass
    except ProviderError as e:
        if not job.cancel:
            job.error, job.error_kind, job.retry_after = str(e), e.kind, e.retry_after
    finally:
        account_for(part, job.real_model or req.model)
        if total:
            total["rounds"] = job.rounds + (1 if job.tool_limit else 0) + 1
        job.usage = total
        job.cost = round(cost, 6) if total and priced else None
