"""نص الطرفية للقراءة (المواصفة 004، FR-114): مخرج PTY خام ⇒ أسطر نظيفة بلا تسلسلات تحكم، مع حجب تقريبي للمفاتيح.

التنظيف محاكاة سطرية صغيرة لا طرفية كاملة: ‎\\r‎ يعيد المؤشر لأول السطر، ‎\\b‎ يرجعه خانة، و «امسح السطر» (‎CSI K‎) يُنفَّذ؛
وما عدا ذلك من التسلسلات (ألوان، تحريك المؤشر، عناوين النافذة) يُحذف. يكفي ذلك لمخرج الأوامر وأشرطة التقدم، لا لتطبيق
يرسم الشاشة كلها. والحجب تقريبي ومعلن كذلك: يلتقط أشكال المفاتيح المعروفة، ولا يضمن غياب كل سر.
"""
from __future__ import annotations

import re

MASK = "[محجوب]"
# OSC (عنوان النافذة وما شابه) · DCS/SOS/PM/APC · CSI (ومبتوراً في آخر المخزن) · اختيار طقم المحارف · تسلسلات من محرفين
ESCAPE_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[PX^_][^\x1b]*(?:\x1b\\)?|\x1b\[([0-?]*)[ -/]*([@-~])|\x1b\[[0-?]*[ -/]*\Z|\x1b[()*+#][0-9A-Za-z]|\x1b[ -~]?")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
SECRET_RES = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
)
BEARER_RE = re.compile(r"(?i)\b(bearer|basic)(\s+)[A-Za-z0-9._~+/=-]{16,}")
ASSIGN_RE = re.compile(r"(?i)\b([A-Z0-9_.-]*(?:api[_-]?key|token|secret|password|passwd|credential)[A-Z0-9_.-]*)([ \t]*[=:][ \t]*)(?![0-9.,%]+(?:\s|$))(\"[^\"\n]{4,}\"|'[^'\n]{4,}'|[^\s\"']{4,})")
URL_AUTH_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]{3,}(@)")


def render_line(raw: str) -> str:
    """سطر خام واحد ⇒ ما يبقى ظاهراً منه بعد ‎\\r‎ و ‎\\b‎ ومسح السطر."""
    buf: list = []
    col, pos = 0, 0
    for m in ESCAPE_RE.finditer(raw):
        col = _put(buf, col, raw[pos:m.start()])
        pos = m.end()
        if m.group(2) == "K":                            # امسح السطر: 0 من المؤشر، 1 إلى المؤشر، 2 كله
            mode = m.group(1) or "0"
            if mode == "0":
                del buf[col:]
            elif mode == "1":
                buf[:col] = [" "] * min(col, len(buf))
            elif mode == "2":
                buf[:] = []
    _put(buf, col, raw[pos:])
    return CONTROL_RE.sub("", "".join(buf)).rstrip()


def _put(buf: list, col: int, text: str) -> int:
    for ch in text:
        if ch == "\r":
            col = 0
        elif ch == "\b":
            col = max(0, col - 1)
        else:
            if col < len(buf):
                buf[col] = ch
            else:
                buf.extend(" " * (col - len(buf)))
                buf.append(ch)
            col += 1
    return col


def clean(raw: str, lines: int) -> tuple:
    """⇒ (آخر ‎lines‎ سطراً نظيفاً غير فارغ الطرفين، هل اقتُطع ما قبلها)."""
    rows = raw.replace("\r\n", "\n").split("\n")
    extra = max(0, len(rows) - lines * 2 - 20)           # لا يُنظَّف إلا ذيل يكفي بعد حذف الفارغ
    out = [render_line(r) for r in rows[extra:]]
    while out and not out[-1]:
        out.pop()
    while out and not out[0]:
        out.pop(0)
    cut = extra > 0 or len(out) > lines
    return out[-lines:], cut


def redact(text: str) -> tuple:
    """⇒ (النص بعد الحجب، عدد المواضع المحجوبة)."""
    count = 0

    def hide(_m) -> str:
        nonlocal count
        count += 1
        return MASK

    def keep_name(m) -> str:
        nonlocal count
        if m.group(3) == MASK:
            return m.group(0)
        count += 1
        return m.group(1) + m.group(2) + MASK

    def keep_scheme(m) -> str:
        nonlocal count
        count += 1
        return m.group(1) + m.group(2) + MASK

    def keep_host(m) -> str:
        nonlocal count
        count += 1
        return m.group(1) + MASK + m.group(2)
    for rx in SECRET_RES:
        text = rx.sub(hide, text)
    text = BEARER_RE.sub(keep_scheme, text)
    text = URL_AUTH_RE.sub(keep_host, text)
    text = ASSIGN_RE.sub(keep_name, text)
    return text, count
