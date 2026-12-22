#!/usr/bin/env python3
"""أرشيف كلود — قراءة «مجموعة التصدير» المقسَّمة (manifest.json + <category>-<NNN>.zip).

المكتبة القياسية وحدها. لا يكتب شيئاً ولا يستخرج إلى القرص: كل ZIP يُفتح من مساره وكل عضو تيّاراً عبر zf.open().
القائمة الكبيرة (conversations.json) تُقرأ عنصراً عنصراً بـ JSONDecoder.raw_decode على مخزن يكبر عند الحاجة،
فالذاكرة القصوى ≈ أكبر عنصر واحد + كتلة قراءة.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Iterator

PART_RE = re.compile(r"^([a-z_]+)-([0-9]{3})\.zip$")
CATEGORY_ORDER = ("projects", "conversations", "memories", "claude_code_cloud", "frames", "feedback", "light_metadata")
CHUNK = 1 << 20                          # 1 MB من النص المفكوك
MAX_ITEM_CHARS = 512 * 1024 * 1024       # عنصر واحد أكبر من هذا ⇒ JSON معطوب (لا نحمّل الملف كله بحثاً عن نهايته)
_WS = " \t\r\n"


def is_part(name: str) -> bool:
    return bool(PART_RE.match(name))


def has_export_set(folder: Path) -> bool:
    return folder.is_dir() and any(p.is_file() and PART_RE.match(p.name) for p in folder.iterdir())


def discover(folder: Path) -> dict:
    """الأجزاء لكل فئة مرتبة بـ part، ومطابقتها مع manifest.json إن وُجد (تحذيرات فقط، لا رفض)."""
    parts: dict = {}
    for p in sorted(folder.iterdir()):
        m = PART_RE.match(p.name)
        if m and p.is_file():
            parts.setdefault(m.group(1), []).append((int(m.group(2)), p))
    for v in parts.values():
        v.sort()
    warnings: list = []
    manifest = None
    mp = folder / "manifest.json"
    if mp.is_file():
        try:
            manifest = json.loads(mp.read_text(encoding="utf-8-sig"))
            if not isinstance(manifest, dict):
                warnings.append("manifest.json: المتوقع كائن JSON؛ تُرك")
                manifest = None
        except (ValueError, UnicodeDecodeError, OSError) as e:
            warnings.append(f"manifest.json غير صالح ({type(e).__name__})؛ يمضي الاستيراد بلا مطابقة")
    present = {p.name: (cat, n) for cat, v in parts.items() for n, p in v}
    if manifest is not None:
        listed = {}
        for f in manifest.get("data_files") or []:
            if isinstance(f, dict) and f.get("filename"):
                listed[str(f["filename"])] = f
        for name in sorted(set(listed) - set(present)):
            warnings.append(f"manifest يذكر {name} وهو غائب")
        for name in sorted(set(present) - set(listed)):
            warnings.append(f"{name} غير مذكور في manifest")
        for name in sorted(set(listed) & set(present)):
            f, (cat, n) = listed[name], present[name]
            if (f.get("category") not in (None, cat)) or (f.get("part") is not None and f.get("part") != n):
                warnings.append(f"{name}: الفئة/الجزء في manifest ({f.get('category')}/{f.get('part')}) يخالف اسم الملف")
        total = manifest.get("total_files")
        if total is not None and total != len(present):
            warnings.append(f"manifest: total_files={total} والملفات الموجودة {len(present)}")
    files = [{"filename": p.name, "category": cat, "part": n, "size": p.stat().st_size}
             for cat in ordered_categories(parts) for n, p in parts[cat]]
    return {"parts": parts, "manifest": manifest, "manifest_created_at": (manifest or {}).get("created_at"),
            "warnings": warnings, "files": files}


def ordered_categories(parts) -> list:
    known = [c for c in CATEGORY_ORDER if c in parts]
    return known + sorted(c for c in parts if c not in CATEGORY_ORDER)


# ── JSON متدفق ────────────────────────────────────────────────────────────────────────────────────────────
def open_json(binary) -> tuple:
    """("list", مولّد العناصر) إن كان الجذر قائمة، وإلا ("object", القيمة) بـ json.loads (الملفات ذات الجذر الكائن صغيرة)."""
    text = io.TextIOWrapper(binary, encoding="utf-8-sig")
    head = text.read(CHUNK)
    s = head.lstrip(_WS)
    if s.startswith("["):
        return "list", _iter_array(text, s[1:])
    return "object", json.loads(head + text.read())


def iter_jsonl(binary) -> Iterator:
    for line in io.TextIOWrapper(binary, encoding="utf-8-sig"):
        if line.strip():
            yield json.loads(line)


def _iter_array(text, buf: str) -> Iterator:
    dec = json.JSONDecoder()
    pos, eof = 0, False

    def refill(want: int) -> None:
        nonlocal buf, pos, eof
        more = text.read(want)
        if not more:
            eof = True
        buf = buf[pos:] + more
        pos = 0
        if len(buf) > MAX_ITEM_CHARS:
            raise ValueError("عنصر JSON أكبر من الحد أو الملف معطوب")

    while True:
        while True:                                   # تخطَّ المسافات والفواصل
            n = len(buf)
            while pos < n and (buf[pos] in _WS or buf[pos] == ","):
                pos += 1
            if pos < n:
                break
            if eof:
                raise ValueError("JSON ناقص: لا ] ختامية")
            refill(CHUNK)
        if buf[pos] == "]":
            return
        try:
            obj, end = dec.raw_decode(buf, pos)
            if end >= len(buf) and not eof:            # قيمة قد تكون مقطوعة عند حد الكتلة
                raise ValueError("partial")
        except ValueError:
            if eof:
                raise
            refill(max(CHUNK, len(buf) - pos))      # المخزن يتضاعف ⇒ إعادة المحاولة لوغاريتمية
            continue
        yield obj
        buf = buf[end:]
        pos = 0
