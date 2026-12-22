"""حلقة الأدوات الموحّدة (003 T4): جولة مبثوثة ⇒ تنفيذ الأدوات ⇒ جولة… حتى الرد النهائي — نواة واحدة لكل مزوّدي HTTP.

‎run_rounds‎ تملك تكرار الجولات وسقفها وطلب السقف الأخير والإيقاف وتنفيذ الأدوات؛ والفروق بين المزوّدين في **سائق**:
‎AdapterDriver‎ هنا (OpenAI-compat و Responses و Gemini عبر ‎providers/‎) و ‎AnthropicDriver‎ في ‎anthropic_loop.py‎ (بصمة البادئة،
إعادة المحاولة عند خطأ توقيع التفكير، البديل الخادمي، ‎tool_choice‎). لا حلقة جولات في أي ملف آخر.

لا تنفّذ أداة بنفسها: ‎exec_calls‎ تأتي من ‎agent/executor.py‎، فكل المزوّدين يمرون على ProjectTools وفحوص الجذر والملفات
الحساسة وتصنيف الأوامر وبطاقة الموافقة ذاتها. أجسام الطلبات والأحداث ونصوص الأخطاء مثبّتة بالذهبي ‎tests/test_loop.py‎."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Optional

from providers.base import Adapter, Cancelled, ProviderError, TurnRequest

TOKENS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def add_usage(acc: dict, usage: Optional[dict]) -> None:
    """يجمع حقول التوكنز من جولات دور واحد (API)."""
    for k in TOKENS:
        v = (usage or {}).get(k)
        if isinstance(v, int):
            acc[k] = acc.get(k, 0) + v


@dataclass
class Round:
    """جولة مبثوثة اكتملت: كتلها بالصيغة الداخلية (ومعها ما يلزم إعادته للمزوّد نفسه)، وسبب توقفها."""
    blocks: list
    stop_reason: Optional[str]
    model: Optional[str]
    detail: str = ""                    # يُلحق بنص الرفض (فئة الرفض عند Anthropic)


class Meter:
    """استهلاك وتكلفة دور من كل جولاته. ‎price(usage, model)‎ ⇒ تكلفة أو None.
    strict (المحوّلات): جولة بلا سعر معروف ⇒ تكلفة الدور كله مجهولة (None)؛ وإلا (Anthropic) تُحسب صفراً."""

    def __init__(self, price: Callable, strict: bool):
        self.price, self.strict = price, strict
        self.total: dict = {}
        self.cost, self.priced = 0.0, True

    def add(self, usage: Optional[dict], model, given: Optional[float] = None) -> None:
        if not self.strict:
            add_usage(self.total, usage)
            self.cost += self.price(usage, model) or 0.0
            return
        if not usage:
            return
        for k in TOKENS:
            if usage.get(k):
                self.total[k] = self.total.get(k, 0) + usage[k]
        c = given if given is not None else self.price(usage, model)
        self.priced = self.priced and c is not None
        self.cost += c or 0.0

    def close(self, job) -> None:
        if self.total:
            self.total["rounds"] = job.rounds + (1 if job.tool_limit else 0) + 1
        job.usage = self.total
        job.cost = round(self.cost, 6) if self.total and (self.priced or not self.strict) else None


class Driver:
    """ما تحتاجه النواة من مزوّد. كل سائق يبني طلبه ويحسب استهلاكه (‎meter‎) ويترجم أخطاءه."""
    CANCEL_FIRST = False                # إيقاف وصل مع اكتمال الجولة: يُتجاهل ما فيها (لا خطأ رفض)
    meter: Meter

    def round(self) -> Optional[Round]:
        """جولة مبثوثة واحدة ⇒ Round، أو None إن أُوقفت في منتصفها."""
        raise NotImplementedError

    def final(self, r: Round, calls: list) -> bool:
        return r.stop_reason != "tool_use"

    def conclude(self, r: Round) -> None:
        """عند الرد النهائي: فحوص السائق (رد بلا نص…)."""

    def blocked(self) -> Optional[str]:
        """سبب يمنع تنفيذ الأدوات المطلوبة، أو None."""
        return None

    def extend(self, r: Round, results: list) -> None:
        """إلحاق جولة الأدوات (رد النموذج ثم نتائجها) بالطلب التالي."""
        raise NotImplementedError

    def forbid_tools(self) -> None:
        """طلب السقف الأخير: الأدوات معرَّفة لكن يُمنع استدعاؤها."""
        raise NotImplementedError

    def failed(self, e: Exception) -> bool:
        """ترجمة استثناء المزوّد إلى ‎job.error‎ ⇒ True، أو False ليُرفع كما هو."""
        return False

    def settle(self) -> None:
        """عند الخروج بأي طريق: استهلاك جولة لم تكتمل."""


def run_rounds(job, driver: Driver, exec_calls: Optional[Callable], max_rounds: int) -> None:
    """exec_calls(calls) ⇒ (نتائج tool_result، بلغ السقف؟)، أو None حين لا أدوات تُنفَّذ."""
    raw_all: list = []
    try:
        while True:
            r = driver.round()
            if r is None:               # أُوقف أو انقطع في منتصف الجولة
                break
            raw_all.extend(r.blocks)
            job.stop_reason, job.real_model = r.stop_reason, r.model
            if driver.CANCEL_FIRST and job.cancel:
                break
            if r.stop_reason == "refusal":
                job.error = "رفض النموذج الإكمال" + r.detail
            calls = [b for b in r.blocks if b.get("type") == "tool_use"]
            if driver.final(r, calls) or exec_calls is None or job.cancel:
                if not job.cancel:
                    driver.conclude(r)
                    job.raw_final = raw_all
                break
            why = driver.blocked()
            if why:
                job.error = why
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
            driver.extend(r, results)
            if limit:
                job.tool_limit = True
                driver.forbid_tools()
                job.emit({"type": "status", "text": f"⚠️ بلغ سقف {max_rounds} جولة أدوات؛ طلب أخير بلا أدوات"})
            else:
                job.rounds += 1
                job.emit({"type": "status", "text": f"جولة أدوات {job.rounds}/{max_rounds}"})
    except Exception as e:      # noqa: BLE001 — السائق يترجم أخطاء مزوّده؛ غيرها يُرفع كما هو
        if not driver.failed(e):
            raise
    finally:
        driver.settle()
        driver.meter.close(job)


class AdapterDriver(Driver):
    """سائق محوّلات ‎providers/‎: الطلب ‎TurnRequest‎ يُمدّ بجولات الأدوات، والأخطاء ‎ProviderError‎ مصنّفة."""
    CANCEL_FIRST = True

    def __init__(self, job, adapter: Adapter, req: TurnRequest, price: Callable):
        self.job, self.adapter, self.req = job, adapter, req
        self.meter = Meter(price, strict=True)
        self.part: dict = {}            # استهلاك الجولة الجارية من أحداث البث (يُحسب حتى لو أُوقفت)

    def _on_open(self, handle) -> None:
        self.job.stream = handle

    def _notice(self, text: str) -> None:
        self.job.warnings.append(text)
        self.job.emit({"type": "warning", "message": text})

    def round(self) -> Round:
        job = self.job
        self.part = {}
        r = self.adapter.stream(self.req, job, self.part, lambda: job.cancel, self._on_open, self._notice)
        self.meter.add(r.usage, r.model, r.cost)
        self.part = {}
        return Round(r.blocks, r.stop_reason, r.model)

    def final(self, r: Round, calls: list) -> bool:
        return r.stop_reason != "tool_use" or not calls

    def conclude(self, r: Round) -> None:
        job = self.job
        if not job.error and not any(b.get("type") == "text" and b.get("text") for b in r.blocks):
            job.error = "بلغ الرد حد الطول قبل أن يكتب النموذج جواباً" if r.stop_reason == "max_tokens" else "أنهى النموذج الرد بلا نص"

    def blocked(self) -> Optional[str]:
        return None if self.req.tools else "طلب النموذج أداة رغم أن الأدوات غير مفعّلة"

    def extend(self, r: Round, results: list) -> None:
        self.req = replace(self.req, messages=self.req.messages + [{"role": "assistant", "content": r.blocks}, {"role": "user", "content": results}])

    def forbid_tools(self) -> None:
        self.req = replace(self.req, allow_tools=False)

    def failed(self, e: Exception) -> bool:
        job = self.job
        if isinstance(e, Cancelled):
            return True
        if isinstance(e, ProviderError):
            if not job.cancel:
                job.error, job.error_kind, job.retry_after = str(e), e.kind, e.retry_after
            return True
        return False

    def settle(self) -> None:
        self.meter.add(self.part, self.job.real_model or self.req.model)


def run_turn(job, adapter: Adapter, req: TurnRequest, exec_calls: Callable, max_rounds: int, price: Callable) -> None:
    """دور عبر محوّل. exec_calls(calls) ⇒ (نتائج tool_result، بلغ السقف؟). price(usage, model) ⇒ تكلفة أو None."""
    run_rounds(job, AdapterDriver(job, adapter, req, price), exec_calls, max_rounds)
