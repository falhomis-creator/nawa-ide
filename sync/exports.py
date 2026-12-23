"""الطبقة 2 — مجلد التصدير المراقَب ‎data/imports/‎ (FR-403، FR-404): كل ZIP تصدير رسمي جديد يُستورد مرة واحدة ثم يُنقل إلى ‎done/‎.

- «مرة واحدة» ببصمة المحتوى (sha256) في ‎sync_files‎: إعادة وضع الملف نفسه — ولو باسم آخر — لا تستورد شيئاً.
- الاستيراد على خط الأرشيف القائم (‎Archive.import_records‎ / ‎import_export_set‎): تفاضلي بالمعرّف الطبيعي، فالمحادثات والمشاريع
  وتعليماتها والذاكرة السحابية تُحدَّث بلا تكرار، ومحادثات Nawa (‎origin = hub‎) ورسائلها لا تُمس، وذاكرة حرّرها المالك تبقى
  والوارد يُحفظ مراجعةً.
- ZIP واحد: ‎projects.json‎ و ‎conversations.json‎ و ‎memories.json‎ (تُقرأ من داخل الأرشيف، بلا استخراج إلى القرص).
  مجموعة مقسَّمة (‎<category>-<NNN>.zip‎): تُستورد معاً كما في تبويب الأرشيف.
- ملف معطوب يُنقل إلى ‎failed/‎ بسببه، فلا يعاد فشله في كل مسح. الرفع من الواجهة يكتب في المجلد نفسه ثم يمسحه."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path
from typing import Iterator, Optional

import archive_export as ax
from archive_module import ArchiveError, now_iso

SOURCE = "export"
MEMBERS = (("projects", "projects.json", "project"), ("conversations", "conversations.json", "conversation"), ("memories", "memories.json", None))
ACCOUNT_MEMORY_PATH = "/claude/conversations_memory.md"       # ذاكرة الحساب في التصدير الرسمي (‎conversations_memory‎) ملفاً واحداً
MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024
MAX_MEMBER_BYTES = 2 * 1024 * 1024 * 1024
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()\-]{0,150}\.zip$")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def memory_records(data, source: Optional[str] = None) -> Iterator[tuple]:
    """‎memories.json‎ بصيغه المعروفة ⇒ سجلات خط الاستيراد: ‎conversations_memory‎ (ذاكرة الحساب) و ‎memory_files‎ و ‎project_memories‎."""
    for d in data if isinstance(data, list) else [data]:
        if not isinstance(d, dict):
            continue
        extra = {"account_uuid": d.get("account_uuid"), **({"source": source} if source else {})}
        cm = d.get("conversations_memory")
        if isinstance(cm, str) and cm.strip():
            yield "memory_file", {"path": ACCOUNT_MEMORY_PATH, "content": cm, "updated_at": d.get("updated_at")}, extra
        for f in d.get("memory_files") or []:
            if isinstance(f, dict):
                yield "memory_file", f, extra
        pm = d.get("project_memories")
        for puid, content in (pm.items() if isinstance(pm, dict) else ()):
            if isinstance(content, (str, dict, list)):
                yield "project_memory", content, {**extra, "project_uuid": str(puid)}


class Exports:
    def __init__(self, archive, data_dir: Path):
        self.arc = archive
        self.dir = Path(data_dir) / "imports"
        self.done, self.failed = self.dir / "done", self.dir / "failed"
        self.lock = threading.Lock()
        self.last: Optional[dict] = None

    def ensure(self) -> None:
        for d in (self.dir, self.done, self.failed):
            d.mkdir(parents=True, exist_ok=True)

    def pending(self) -> list:
        """ملفات ZIP في أعلى المجلد (لا روابط رمزية ولا ملفات رفع غير مكتملة)."""
        if not self.dir.is_dir():
            return []
        return sorted(p for p in self.dir.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() == ".zip" and not p.name.startswith("."))

    # ── البصمة والنقل ────────────────────────────────────────────────────────────────────────────────
    def _known(self, sha: str) -> bool:
        with self.arc.db() as con:
            return con.execute("SELECT 1 FROM sync_files WHERE source = ? AND sha256 = ?", (SOURCE, sha)).fetchone() is not None

    def _record(self, path: Path, sha: str) -> None:
        st = path.stat()
        with self.arc.db() as con:
            con.execute("""INSERT INTO sync_files (path, source, size, mtime_ns, sha256, updated_at) VALUES (?, ?, ?, ?, ?, ?)
                           ON CONFLICT (path) DO UPDATE SET updated_at = excluded.updated_at""",
                        (f"{SOURCE}:{sha}", SOURCE, st.st_size, st.st_mtime_ns, sha, now_iso()))

    @staticmethod
    def _move(path: Path, folder: Path) -> str:
        target = folder / path.name
        if target.exists():
            target = folder / f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}{path.suffix}"
        shutil.move(str(path), str(target))
        return target.name

    # ── قراءة ZIP واحد ───────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _members(zf: zipfile.ZipFile) -> dict:
        found: dict = {}
        for info in sorted(zf.infolist(), key=lambda i: i.filename.count("/")):
            base = info.filename.replace("\\", "/").split("/")[-1]
            if not info.is_dir() and base in {m[1] for m in MEMBERS} and base not in found:
                if info.file_size > MAX_MEMBER_BYTES:
                    raise ArchiveError(f"{base} أكبر من الحد")
                found[base] = info
        return found

    def _single(self, path: Path) -> dict:
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            raise ArchiveError("الملف ليس ZIP صالحاً")
        with zf:
            found = self._members(zf)
            if not found:
                raise ArchiveError("لا projects.json ولا conversations.json ولا memories.json داخل ملف ZIP")

            def records(base: str, sub: Optional[str]):
                def gen():
                    with zf.open(found[base]) as fh:
                        kind, data = ax.open_json(fh)
                        if sub is None:
                            yield from memory_records(list(data) if kind == "list" else data)
                        elif kind == "list":
                            for rec in data:
                                yield sub, rec, {}
                        elif isinstance(data, dict) and "uuid" in data:
                            yield sub, data, {}
                return gen
            batches = [(cat, records(base, sub)) for cat, base, sub in MEMBERS if base in found]
            return self.arc.import_records(f"imports/{path.name}", batches, self.dir)

    # ── المسح ────────────────────────────────────────────────────────────────────────────────────────
    def scan(self) -> dict:
        """كل ZIP في المجلد: جديد ⇒ يُستورد ويُنقل إلى ‎done/‎ · مكرر (بصمته معروفة) ⇒ يُنقل بلا استيراد · معطوب ⇒ ‎failed/‎."""
        if not self.lock.acquire(blocking=False):
            raise ArchiveError("مسح مجلد التصدير يعمل الآن", 409)
        try:
            self.ensure()
            st = {"files": 0, "imported": 0, "duplicates": 0, "failed": 0, "results": [], "started_at": now_iso()}
            zips = self.pending()
            parts = [p for p in zips if ax.is_part(p.name)]
            for p in [z for z in zips if z not in parts]:
                st["files"] += 1
                self._one(p, st)
            if parts:
                st["files"] += len(parts)
                self._set(parts, st)
            st["finished_at"] = now_iso()
            self.last = st
            return st
        finally:
            self.lock.release()

    @staticmethod
    def _brief(run: dict) -> dict:
        cats = run.get("categories") or {}
        mem = cats.get("memories") or {}
        return {"run_id": run.get("run_id"), "conversations": run.get("conversations", 0), "conversations_new": run.get("conversations_new", 0),
                "messages": run.get("messages", 0), "projects": run.get("projects", 0), "projects_new": run.get("projects_new", 0),
                "memories": mem.get("new", 0) + mem.get("updated", 0) + mem.get("unchanged", 0), "memories_changed": mem.get("new", 0) + mem.get("updated", 0),
                "warnings": (run.get("warnings") or [])[:5]}

    def _one(self, path: Path, st: dict) -> None:
        res = {"file": path.name}
        try:
            sha = sha256_file(path)
            if self._known(sha):
                res.update(status="duplicate", moved=self._move(path, self.done))
                st["duplicates"] += 1
            else:
                run = self._single(path)
                self._record(path, sha)
                res.update(status="imported", moved=self._move(path, self.done), **self._brief(run))
                st["imported"] += 1
        except ArchiveError as e:
            if e.status == 409:                     # استيراد آخر يعمل: الملف يبقى مكانه للمسح التالي
                res.update(status="busy", error=str(e))
            else:
                res.update(status="failed", error=str(e), moved=self._move(path, self.failed))
                st["failed"] += 1
        except OSError as e:
            res.update(status="failed", error=type(e).__name__)
            st["failed"] += 1
        st["results"].append(res)

    def _set(self, parts: list, st: dict) -> None:
        """مجموعة تصدير مقسَّمة: كلها معروفة ⇒ تُنقل بلا استيراد؛ وإلا تُستورد معاً من المجلد ثم تُنقل."""
        res = {"file": f"{len(parts)} جزءاً", "set": [p.name for p in parts]}
        try:
            shas = {p: sha256_file(p) for p in parts}
            if all(self._known(s) for s in shas.values()):
                res.update(status="duplicate")
                st["duplicates"] += len(parts)
            else:
                run = self.arc.import_export_set(self.dir, "imports/set")
                for p, s in shas.items():
                    self._record(p, s)
                res.update(status="imported", **self._brief(run))
                st["imported"] += len(parts)
            for p in parts:
                self._move(p, self.done)
            manifest = self.dir / "manifest.json"
            if manifest.is_file():
                self._move(manifest, self.done)
        except ArchiveError as e:
            res.update(status="busy" if e.status == 409 else "failed", error=str(e))
            st["failed"] += 0 if e.status == 409 else len(parts)
        except OSError as e:
            res.update(status="failed", error=type(e).__name__)
            st["failed"] += len(parts)
        st["results"].append(res)

    # ── الرفع من الواجهة ─────────────────────────────────────────────────────────────────────────────
    def stage(self, filename: str) -> tuple:
        """⇒ (ملف مؤقت مخفي، الهدف النهائي) داخل ‎data/imports/‎ لاسم ZIP آمن."""
        name = os.path.basename(str(filename or "").replace("\\", "/")).strip()
        if not NAME_RE.match(name):
            raise ArchiveError("اسم الملف: ‎.zip‎ بأحرف إنجليزية وأرقام ومسافات و ‎._()-‎")
        self.ensure()
        final = self.dir / name
        if final.exists():
            final = self.dir / f"{final.stem}-{time.strftime('%Y%m%d-%H%M%S')}{final.suffix}"
        return self.dir / f".upload-{os.urandom(4).hex()}-{name}", final

    def status(self) -> dict:
        with self.arc.db() as con:
            n = con.execute("SELECT COUNT(*) FROM sync_files WHERE source = ?", (SOURCE,)).fetchone()[0]
        return {"dir": str(self.dir), "pending": [p.name for p in self.pending()], "imported_files": n, "last": self.last}
