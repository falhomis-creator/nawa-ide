"""فاصل ‎<think>…</think>‎: نماذج متوافقة ومحلية تكتب تفكيرها داخل نص الرد نفسه. آلة حالة خالصة (بلا شبكة ولا كتل):
تستقبل مقاطع النص كما تصل من البث، وتعيد مقاطع ‎("thinking", نص)‎ و ‎("text", نص)‎ بالترتيب.

القواعد:
  • الوسم يُعتبر **في بداية الرد فقط** (بعد مسافات اختيارية). ‎<think>‎ في أي موضع آخر — داخل code fence أو في شرح — نص حرفي.
  • يعمل مهما كان تقطيع الإطارات: ما قد يكون بادئة وسم يُحجز حتى يتبيّن، ولا يُحجز من النص أكثر من طول وسم (والمسافات المحيطة به).
  • المسافات قبل ‎<think>‎ وحول محتواه وبعد ‎</think>‎ تُحذف من حدود الكتلتين. ‎<think></think>‎ الفارغ لا يعطي تفكيراً.
  • وسم لم يُغلق حتى نهاية البث ⇒ كله تفكير. وسم ختامي بلا افتتاحي غير مدعوم (يبقى نصاً).
  • نص لا يبدأ بالوسم يمرّ **حرفياً** بلا أي تغيير.
"""
from __future__ import annotations

OPEN, CLOSE = "<think>", "</think>"
MAX_LEAD = 256          # مسافات بادئة أكثر من هذا ⇒ ليس رداً يبدأ بوسم؛ يمر كما هو


class ThinkSplitter:
    START, THINK, AFTER, TEXT = "start", "think", "after", "text"

    def __init__(self):
        self.state = self.START
        self.buf = ""               # محجوز: لم يتبيّن بعد أهو وسم/مسافة حدّية أم محتوى
        self.began = False          # خرج أول محرف من التفكير (المسافات البادئة تُحذف)

    def feed(self, s: str) -> list:
        """مقطع نص جديد ⇒ قائمة مقاطع جاهزة للبث (قد تكون فارغة إن حُجز كله)."""
        out: list = []
        self.buf += s
        while self.buf:
            n = len(self.buf)
            getattr(self, "_" + self.state)(out)
            if len(self.buf) == n and self.state != self.TEXT:      # لا تقدّم: ننتظر المقطع التالي
                break
        return [(k, t) for k, t in out if t]

    def flush(self) -> list:
        """نهاية البث: ما بقي محجوزاً يخرج بحسب الحالة."""
        buf, self.buf = self.buf, ""
        if self.state == self.THINK:                    # لم يُغلق: كله تفكير
            buf = buf.rstrip() if self.began else buf.strip()
            return [("thinking", buf)] if buf else []
        if self.state == self.AFTER:
            return []
        self.state = self.TEXT
        return [("text", buf)] if buf else []

    def disable(self) -> list:
        """وصل تفكير أصلي من المزوّد: الفاصل يتوقف في هذا الرد، وما حُجز يخرج نصاً كما هو."""
        buf, self.buf, self.state = self.buf, "", self.TEXT
        return [("text", buf)] if buf else []

    # ── الحالات ─────────────────────────────────────────────────────────────────────────────────────
    def _start(self, out: list) -> None:
        body = self.buf.lstrip()
        if body.lower().startswith(OPEN):
            self.buf, self.state = body[len(OPEN):], self.THINK
        elif not OPEN.startswith(body.lower()) or len(self.buf) > MAX_LEAD:     # ليس وسماً ولا بادئة وسم
            self.state = self.TEXT

    def _think(self, out: list) -> None:
        k = self.buf.lower().find(CLOSE)
        if k >= 0:
            self._emit_thought(out, self.buf[:k].rstrip())
            self.buf, self.state = self.buf[k + len(CLOSE):], self.AFTER
            return
        low = self.buf.lower()
        hold = next((n for n in range(min(len(CLOSE) - 1, len(low)), 0, -1) if low.endswith(CLOSE[:n])), 0)
        head = self.buf[:len(self.buf) - hold]
        ready = head.rstrip()               # مسافات الذيل تُحجز: إن تلاها الوسم الختامي حُذفت، وإلا خرجت مع ما بعدها
        self._emit_thought(out, ready)
        self.buf = self.buf[len(ready):]

    def _emit_thought(self, out: list, s: str) -> None:
        if not self.began:
            s = s.lstrip()
        if s:
            self.began = True
            out.append(("thinking", s))

    def _after(self, out: list) -> None:
        self.buf = self.buf.lstrip()
        if self.buf:
            self.state = self.TEXT

    def _text(self, out: list) -> None:
        out.append(("text", self.buf))
        self.buf = ""


def split_text(text: str) -> tuple:
    """نص كامل ⇒ (التفكير، النص). للردود غير المبثوثة وللاختبار."""
    sp = ThinkSplitter()
    parts = sp.feed(text) + sp.flush()
    return "".join(t for k, t in parts if k == "thinking"), "".join(t for k, t in parts if k == "text")
