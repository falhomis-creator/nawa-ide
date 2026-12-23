"""استيراد خوادم Claude Desktop (003 T8): اكتشاف ‎claude_desktop_config.json‎ وقراءته ومعاينته ثم نسخ المختار إلى مخزن Nawa.

قراءة فقط (G-07): الملف يُفتح بـ ‎rb‎ وحده، ولا يُكتب ولا يُنقل ولا يُعاد تسميته في أي مسار من هنا.
المعاينة تحمل أسماء متغيرات البيئة والترويسات دون قيمها (FR-308)؛ القيم تعبر مباشرة من الملف إلى ‎data/secrets.json‎
عند الاستيراد عبر ‎Store.add‎، والمستورد يبدأ معطّلاً وبلا ثقة (OD-003.12). إعداد من ملف ويندوز (‎/mnt/<قرص>/…‎) يُعلَّم
‎platform = windows‎ فيُشغَّل أمره عبر ‎cmd.exe /c‎."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from providers.base import redact

from .protocol import McpError
from .store import ENV_RE, HEADER_RE, Store, mask_args, slug

FILENAME = "claude_desktop_config.json"
MAX_BYTES = 1024 * 1024
MAX_FOUND = 12
_MNT_RE = re.compile(r"^/mnt/[a-z]/", re.IGNORECASE)
# نسبةً إلى مجلد مستخدم ويندوز: التثبيت العادي ثم حزمة المتجر (MSIX)
WINDOWS_TAILS = ("AppData/Roaming/Claude/" + FILENAME, "AppData/Local/Packages/*/LocalCache/Roaming/Claude/" + FILENAME)
SKIP_USERS = {"all users", "default", "default user", "public"}


def platform_of(path) -> str:
    return "windows" if _MNT_RE.match(str(path)) else "wsl"


def candidates(home: Optional[Path] = None, mnt: Optional[Path] = None) -> list:
    """المسارات المعروفة الموجودة فعلاً، بلا تكرار: لينكس/WSL ثم ماك ثم مجلدات مستخدمي ويندوز على الأقراص المركّبة."""
    home = Path(home) if home else Path.home()
    mnt = Path(mnt) if mnt else Path("/mnt")
    found = [home / ".config" / "Claude" / FILENAME, home / "Library" / "Application Support" / "Claude" / FILENAME]
    try:
        users = [u for d in sorted(mnt.glob("[a-zA-Z]")) for u in sorted((d / "Users").glob("*"))
                 if u.name.lower() not in SKIP_USERS and not u.name.lower().endswith(".ini")]
    except OSError:
        users = []
    for u in users[:40]:
        for tail in WINDOWS_TAILS:
            try:
                found += sorted(u.glob(tail))
            except OSError:
                continue
    out, seen = [], set()
    for p in found:
        try:
            key = os.path.realpath(p)
            if key not in seen and os.path.isfile(key):
                seen.add(key)
                out.append(Path(p))
        except OSError:
            continue
    return out[:MAX_FOUND]


def owner_path(raw) -> Path:
    """مسار يحدده المالك: مطلق، ملف ‎.json‎ موجود. (يُقرأ فقط، ولا يخرج منه إلى الرد إلا شكل ‎mcpServers‎.)"""
    raw = str(raw or "").strip()
    if not raw or "\x00" in raw or len(raw) > 1000:
        raise McpError("مسار ملف الإعداد غير صالح", "config")
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute() or p.suffix.lower() != ".json":
        raise McpError("مسار ملف الإعداد: مسار مطلق لملف ‎.json‎", "config")
    if not p.is_file():
        raise McpError(f"ملف الإعداد غير موجود: {p}", "config", 404)
    return p


def read(path) -> dict:
    """‎mcpServers‎ من الملف (قراءة فقط). ⇒ {"اسم": إعداد}."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError as e:
        raise McpError(f"تعذّرت قراءة ملف الإعداد ({type(e).__name__})", "config", 404)
    if len(raw) > MAX_BYTES:
        raise McpError("ملف الإعداد أكبر من 1 MiB", "config")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        raise McpError("ملف الإعداد ليس JSON صالحاً", "config")
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if servers is None:
        return {}
    if not isinstance(servers, dict):
        raise McpError("‎mcpServers‎ في ملف الإعداد ليس كائناً", "config")
    return {str(k): v for k, v in servers.items() if isinstance(v, dict)}


def _pairs(raw, rx) -> tuple:
    """⇒ ({اسم صالح: قيمة نصية}، [أسماء مرفوضة])."""
    good, bad = {}, []
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        if rx.match(str(k)) and isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v):
            good[str(k)] = str(v)
        else:
            bad.append(str(k)[:40])
    return good, bad


def to_body(name: str, cfg: dict, platform: str) -> dict:
    """إعداد Claude Desktop لخادم واحد ⇒ جسم ‎Store.add‎ (بالقيم السرية، للاستيراد وحده)."""
    env, bad_env = _pairs(cfg.get("env"), ENV_RE)
    headers, bad_headers = _pairs(cfg.get("headers"), HEADER_RE)
    body: dict = {"label": str(name)[:60], "source": "desktop", "platform": platform}
    if isinstance(cfg.get("url"), str) and cfg["url"].strip():
        body.update(transport="http", url=cfg["url"].strip(), headers=headers)
    else:
        args = cfg.get("args")
        body.update(transport="stdio", command=str(cfg.get("command") or "").strip(),
                    args=[str(a) for a in args] if isinstance(args, list) else [], env=env)
        if isinstance(cfg.get("cwd"), str) and cfg["cwd"].strip() and platform != "windows":
            body["cwd"] = cfg["cwd"].strip()
    body["_skipped"] = bad_env + bad_headers
    return body


def _existing(store: Store) -> dict:
    return {r["label"]: r["id"] for r in store.servers() if r["source"] == "desktop"}


def preview(store: Store, path) -> dict:
    """ما في الملف بلا أي قيمة سرية: أسماء متغيرات البيئة والترويسات فقط، والوسائط منقّاة من أشباه المفاتيح."""
    platform, have, out = platform_of(path), _existing(store), []
    for name, cfg in read(path).items():
        b = to_body(name, cfg, platform)
        problem = ""
        if b["transport"] == "stdio" and not b["command"]:
            problem = "بلا أمر (command)"
        elif b["_skipped"]:
            problem = "أسماء متغيرات أو ترويسات غير صالحة تُترك: " + "، ".join(b["_skipped"][:6])
        out.append({"name": name, "id": slug(name), "transport": b["transport"], "platform": platform,
                    "command": redact(b.get("command", "")), "args": mask_args(b.get("args", []))[:40],
                    "url": redact(b.get("url", "")), "env_keys": sorted(b.get("env", {})), "header_keys": sorted(b.get("headers", {})),
                    "disabled": bool(cfg.get("disabled")), "imported": have.get(b["label"]), "problem": problem})
    return {"path": str(path), "platform": platform, "servers": out}


def discover(store: Store, path: Optional[str] = None, home: Optional[Path] = None, mnt: Optional[Path] = None) -> dict:
    """كل ملفات الإعداد المعروفة (أو مسار المالك وحده) ومعاينة كل منها. ملف معطوب يُذكر بخطئه ولا يوقف الباقي."""
    paths = [owner_path(path)] if path else candidates(home, mnt)
    files = []
    for p in paths:
        try:
            files.append(preview(store, p))
        except McpError as e:
            if path:
                raise
            files.append({"path": str(p), "platform": platform_of(p), "servers": [], "error": str(e)})
    return {"files": files, "searched": not path}


def import_servers(store: Store, path, names) -> dict:
    """ينسخ الخوادم المختارة إلى مخزن Nawa: القيم السرية إلى ‎secrets.json‎، وكل خادم معطّل حتى يفعّله المالك.
    خادم سبق استيراده بالاسم نفسه يُترك (لا تكرار)، وفشل خادم لا يوقف غيره."""
    p = owner_path(path)
    if not isinstance(names, list) or not names or len(names) > 60 or any(not isinstance(n, str) for n in names):
        raise McpError("names: قائمة بأسماء الخوادم المختارة", "config")
    servers, platform, results = read(p), platform_of(p), []
    for name in dict.fromkeys(names):
        if name not in servers:
            results.append({"name": name, "ok": False, "error": "ليس في ملف الإعداد"})
            continue
        have = _existing(store)
        body = to_body(name, servers[name], platform)
        skipped = body.pop("_skipped")
        if body["label"] in have:
            results.append({"name": name, "ok": True, "id": have[body["label"]], "existing": True})
            continue
        try:
            v = store.add(body)
        except McpError as e:
            results.append({"name": name, "ok": False, "error": str(e)})
            continue
        results.append({"name": name, "ok": True, "id": v["id"], "existing": False, "skipped": skipped})
    return {"path": str(p), "results": results, "imported": sum(1 for r in results if r["ok"] and not r.get("existing"))}
