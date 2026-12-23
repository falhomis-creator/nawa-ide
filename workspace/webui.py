"""خدمة بناء واجهة مساحة الكود (‎web/dist‎) على ‎/ide/‎ (المواصفة 004، الجولة 2).

ملفات ثابتة فقط: مسار مُعقَّم داخل مجلد البناء، ‎index.html‎ لكل مسار داخلي بلا امتداد، وصفحة إرشاد حين لا بناء.
لا منطق هنا عن الجذور أو الملفات؛ الحراسة في ‎routes.py‎ (عميل محلي) وفي ‎LocalGuard‎ (‎Host‎ و ‎Origin‎).
"""
from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Optional

BUILD_COMMAND = "bash bin/build_ide.sh"
DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json", ".map": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
    ".wasm": "application/wasm", ".txt": "text/plain; charset=utf-8",
}
IMMUTABLE = "public, max-age=31536000, immutable"      # ملفات ‎assets/‎ تحمل بصمة المحتوى في اسمها
REVALIDATE = "no-cache"


def has_build(dist: Path) -> bool:
    return (dist / "index.html").is_file()


def resolve(dist: Path, rel: str) -> Optional[tuple]:
    """(المسار، النوع، سياسة التخزين) لملف داخل البناء، أو ‎None‎ إن لم يكن موجوداً أو خرج المسار عن المجلد.

    مسار بلا امتداد (‎/ide/‎ أو مسار داخلي للتطبيق) ⇒ ‎index.html‎؛ ملف مفقود بامتداد ⇒ ‎None‎ (404) لا صفحة التطبيق.
    """
    parts = [p for p in str(rel or "").split("/") if p]
    if any(p in (".", "..") or p.startswith(".") or "\\" in p or "\0" in p or ":" in p for p in parts):
        return None
    name = parts[-1] if parts else ""
    if "." not in name:
        parts = ["index.html"]
    try:
        base = dist.resolve(strict=True)
        path = base.joinpath(*parts).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if base not in path.parents or not path.is_file():
        return None
    kind = TYPES.get(path.suffix.lower(), "application/octet-stream")
    return path, kind, IMMUTABLE if parts[0] == "assets" else REVALIDATE


def guide_page(command: str = BUILD_COMMAND, npm: Optional[bool] = None) -> str:
    """صفحة قصيرة باللغتين حين لا يوجد بناء: أمر البناء ورابط العودة. لا تكشف مسارات من القرص."""
    if npm is None:
        npm = any(os.access(os.path.join(d, "npm"), os.X_OK) for d in os.environ.get("PATH", "").split(os.pathsep) if d)
    need_ar = "" if npm else "<p>لم يُعثر على <code>npm</code> في المسار: ثبّت Node.js (الإصدار 20.19 أو أحدث) أولاً.</p>"
    need_en = "" if npm else "<p><code>npm</code> was not found on the path: install Node.js (20.19 or newer) first.</p>"
    cmd = html.escape(command)
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Nawa IDE</title>
<style>
  :root {{ --bg: #FAF9F5; --card: #FFFFFF; --border: #E6E4DD; --text: #1C1B18; --text-2: #6E6C65; --accent: #D97757; --sunken: #F5F4EE; }}
  @media (prefers-color-scheme: dark) {{ :root {{ --bg: #1F1E1B; --card: #282724; --border: #3B3A36; --text: #F3F1EA; --text-2: #ACA99F; --sunken: #1A1917; }} }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: var(--bg); color: var(--text);
         font: 15px/1.9 "Segoe UI", Tahoma, "Noto Sans Arabic", system-ui, sans-serif; }}
  main {{ width: min(560px, 92vw); background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 26px 28px; }}
  h1 {{ margin: 0 0 6px; font-size: 18px; }} p {{ margin: 6px 0; color: var(--text-2); }}
  pre {{ direction: ltr; text-align: left; background: var(--sunken); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin: 10px 0; }}
  code {{ font-family: "Cascadia Mono", Consolas, monospace; }} a {{ color: var(--accent); font-weight: 600; text-decoration: none; }}
  section + section {{ margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--border); }}
</style></head>
<body><main>
<section><h1>مساحة الكود لم تُبنَ بعد</h1>
<p>واجهة المحرر تُبنى مرة واحدة ثم تُخدَم من هنا. شغّل من مجلد المشروع:</p>
<pre><code>{cmd}</code></pre>{need_ar}
<p><a href="/">العودة إلى المحادثة</a></p></section>
<section dir="ltr" lang="en"><h1>The code workspace has not been built yet</h1>
<p>The editor interface is built once, then served from here. From the project folder, run:</p>
<pre><code>{cmd}</code></pre>{need_en}
<p><a href="/">Back to chat</a></p></section>
</main></body></html>
"""
