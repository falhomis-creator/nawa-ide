"""حالة المرآة المشتركة: إعدادها في ‎data/sync.json‎ (بلا أسرار)، مصادر المسح، مفاتيح حقن الذاكرة لكل مصدر، والاستطلاع الدوري الاختياري.

الجداول (‎sync_files‎ و ‎memory_sources‎ وعمود ‎source‎ على جدولي الذاكرة) تُنشأ مع مخطط الأرشيف (‎archive_module‎) إضافةً بحتة.
مسارات الغير (جلسات Claude Code) تُقرأ ولا تُكتب (G-07)."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import archive_module as am
from archive_module import ArchiveError, now_iso
from providers.store import JsonStore

DEFAULTS = {"sync_code_interval_s": 0, "sync_imports_interval_s": 0, "sync_on_open": True, "code_windows": False, "code_dirs": []}
MIN_INTERVAL_S = 30
MAX_INTERVAL_S = 24 * 3600
MAX_DIRS = 8
SOURCE_LABELS = {"local": "محلي (Nawa)", "export": "تصدير Claude", "sync": "إضافة المتصفح"}
SKIP_USERS = {"all users", "default", "default user", "public"}


def claude_home() -> Path:
    """مجلد Claude Code (‎~/.claude‎). ‎NAWA_CLAUDE_CODE_DIR‎ يغيّره — للاختبارات، حتى لا يُقرأ مجلد المالك الحقيقي."""
    return Path(os.environ.get("NAWA_CLAUDE_CODE_DIR") or Path.home() / ".claude")


class Config:
    def __init__(self, data_dir: Path):
        self.file = JsonStore(Path(data_dir) / "sync.json")

    def read(self) -> dict:
        d = self.file.read()
        out = dict(DEFAULTS)
        for k, v in DEFAULTS.items():
            if k in d and type(d[k]) is type(v):
                out[k] = d[k]
        out["code_dirs"] = [str(x) for x in out["code_dirs"] if isinstance(x, str)][:MAX_DIRS]
        return out

    @staticmethod
    def _interval(v, what: str) -> int:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > MAX_INTERVAL_S:
            raise ArchiveError(f"{what}: ثوانٍ بين 0 (معطّل) و {MAX_INTERVAL_S}")
        v = int(v)
        if 0 < v < MIN_INTERVAL_S:
            raise ArchiveError(f"{what}: أقل فاصل {MIN_INTERVAL_S} ثانية (0 = معطّل)")
        return v

    def save(self, body: dict) -> dict:
        patch: dict = {}
        for k in ("sync_code_interval_s", "sync_imports_interval_s"):
            if k in body:
                patch[k] = self._interval(body[k], k)
        for k in ("sync_on_open", "code_windows"):
            if k in body:
                if not isinstance(body[k], bool):
                    raise ArchiveError(f"{k}: true أو false")
                patch[k] = body[k]
        if "code_dirs" in body:
            dirs = body["code_dirs"]
            if not isinstance(dirs, list) or len(dirs) > MAX_DIRS:
                raise ArchiveError(f"code_dirs: قائمة مسارات (حتى {MAX_DIRS})")
            clean = []
            for d in dirs:
                p = Path(os.path.expanduser(str(d).strip())) if isinstance(d, str) else None
                if p is None or "\x00" in str(d) or not p.is_absolute():
                    raise ArchiveError("code_dirs: مسارات مطلقة لمجلدات ‎projects‎ من Claude Code")
                if not p.is_dir():
                    raise ArchiveError(f"المجلد غير موجود: {p}", 404)
                clean.append(str(p))
            patch["code_dirs"] = list(dict.fromkeys(clean))
        unknown = sorted(set(body) - set(DEFAULTS))
        if unknown:
            raise ArchiveError("إعداد غير معروف: " + "، ".join(unknown[:5]))
        self.file.update(lambda d: d.update(patch))
        return self.read()


def code_roots(cfg: dict, mnt: Optional[Path] = None) -> list:
    """⇒ [{"path", "label", "exists"}]: مجلد WSL دائماً، ومجلدات مستخدمي ويندوز إن فُعّلت، وما أضافه المالك."""
    roots = [{"path": str(claude_home() / "projects"), "label": "WSL"}]
    if cfg.get("code_windows"):
        base = Path(mnt) if mnt else Path("/mnt")
        try:
            users = [u for d in sorted(base.glob("[a-zA-Z]")) for u in sorted((d / "Users").glob("*")) if u.name.lower() not in SKIP_USERS]
        except OSError:
            users = []
        roots += [{"path": str(u / ".claude" / "projects"), "label": f"Windows · {u.name}"} for u in users[:20]
                  if (u / ".claude" / "projects").is_dir()]
    roots += [{"path": d, "label": "مسار المالك"} for d in cfg.get("code_dirs") or []]
    seen, out = set(), []
    for r in roots:
        key = os.path.realpath(r["path"])
        if key not in seen:
            seen.add(key)
            out.append({**r, "exists": os.path.isdir(key)})
    return out


# ── الذاكرة بمصادرها (FR-405) ───────────────────────────────────────────────────────────────────────────────
def memory_overview(archive, global_memory: Optional[Path]) -> dict:
    """الذاكرة مجمّعة بمصدرها الفعلي، ومفتاح كل مصدر: هل تُحقن في بداية المحادثات."""
    src = am.MEMORY_SOURCE_SQL
    groups = {s: {"id": s, "label": SOURCE_LABELS[s], "inject": True, "files": 0, "chars": 0, "items": []} for s in am.MEMORY_SOURCES}
    try:
        gm = Path(global_memory).read_text(encoding="utf-8") if global_memory else ""
    except OSError:
        gm = ""
    if gm.strip():
        groups["local"]["items"].append({"scope": "global", "key": "GLOBAL_MEMORY.md", "label": "الذاكرة العامة", "chars": len(gm)})
    with archive.db() as con:
        for r in con.execute("SELECT source, inject FROM memory_sources"):
            if r["source"] in groups:
                groups[r["source"]]["inject"] = bool(r["inject"])
        for r in con.execute(f"""SELECT m.path, m.project_uuid, LENGTH(m.content) AS chars, {src} AS src,
                                        p.name AS project_name FROM memory_files m LEFT JOIN projects p ON p.uuid = m.project_uuid
                                 WHERE TRIM(m.content) != '' ORDER BY m.path"""):
            groups.get(r["src"], groups["export"])["items"].append(
                {"scope": "file", "key": r["path"], "label": r["path"], "chars": r["chars"], "project": r["project_name"]})
        for r in con.execute(f"""SELECT pm.project_uuid, LENGTH(pm.content) AS chars, {src} AS src,
                                        p.name AS project_name FROM project_memories pm LEFT JOIN projects p ON p.uuid = pm.project_uuid
                                 WHERE TRIM(pm.content) != '' ORDER BY p.name"""):
            groups.get(r["src"], groups["export"])["items"].append(
                {"scope": "project", "key": r["project_uuid"], "label": "ذاكرة مشروع: " + (r["project_name"] or r["project_uuid"][:8]),
                 "chars": r["chars"], "project": r["project_name"]})
    for g in groups.values():
        g["files"], g["chars"] = len(g["items"]), sum(i["chars"] or 0 for i in g["items"])
    return {"sources": [groups[s] for s in am.MEMORY_SOURCES]}


def set_memory_inject(archive, source: str, inject) -> dict:
    if source not in am.MEMORY_SOURCES:
        raise ArchiveError("مصدر ذاكرة غير معروف", 404)
    if not isinstance(inject, bool):
        raise ArchiveError("inject: true أو false")
    with archive.db() as con:
        con.execute("INSERT INTO memory_sources (source, inject, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (source) DO UPDATE SET inject = excluded.inject, updated_at = excluded.updated_at",
                    (source, 1 if inject else 0, now_iso()))
    return {"source": source, "inject": inject}


# ── الاستطلاع الدوري الاختياري (OD-003.14): معطّل افتراضياً، ملفات محلية فقط ──────────────────────────────────────
class Poller:
    """خيط واحد يوقظ ‎tick(name)‎ لكل مهمة حان فاصلها (‎intervals() ⇒ {name: ثوانٍ، 0 = معطّل}‎). لا يعمل شيء ما دامت الفواصل صفراً."""

    def __init__(self, intervals: Callable[[], dict], tick: Callable[[str], None], step: float = 5.0):
        self.intervals, self.tick, self.step = intervals, tick, step
        self.last: dict = {}
        self.stop = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def due(self, now: float) -> list:
        out = []
        for name, every in self.intervals().items():
            if every and every > 0:
                if now - self.last.setdefault(name, now) >= every:
                    self.last[name] = now
                    out.append(name)
            else:
                self.last.pop(name, None)
        return out

    def run_once(self, now: Optional[float] = None) -> list:
        ran = []
        for name in self.due(time.monotonic() if now is None else now):
            try:
                self.tick(name)
            except Exception:           # noqa: BLE001 — مسح دوري فشل: يُعاد في الفاصل التالي، والخيط لا يموت
                pass
            ran.append(name)
        return ran

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="nawa-sync-poller", daemon=True)
            self.thread.start()

    def _loop(self) -> None:
        while not self.stop.wait(self.step):
            self.run_once()

    def close(self) -> None:
        self.stop.set()
