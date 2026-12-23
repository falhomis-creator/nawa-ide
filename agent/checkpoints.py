"""نقاط الاسترجاع (Checkpoints): لقطة تلقائية لكل ملف قبل أول تعديل له في الدور، ثم عرض الفرق واسترجاع يمكن التراجع عنه.

    data/checkpoints/<ws>/              ws = sha256(realpath(root))[:16]
        workspace.json                  {"root", "created_at"}
        index.json                      ملخص النقاط (يُعاد بناؤه من الـ manifests تحت قفل)
        cp/<id>.json                    manifest النقطة
        blobs/<aa>/<sha256>             محتوى خام معنون بمحتواه (بلا تكرار)، 0600

قواعد ثابتة:
  • Fail-closed: تعذّرت اللقطة ⇒ ‎CheckpointError‎ ⇒ لا يُنفَّذ التعديل.
  • كل مسار يمر على ‎ProjectTools.resolve_write‎ وقت اللقطة ووقت الفرق ووقت الاسترجاع (داخل الجذر، لا روابط رمزية، لا ملفات
    حساسة، لا ‎.git/‎) — فلا تُحفظ أسرار ولا يُكتب شيء خارج الجذر حتى لو تغيّر القرص أو عُبث بالـ manifest.
  • قبل أي استرجاع تُحفظ نقطة أمان ‎pre-restore‎ للحالة الراهنة؛ تعذّرت ⇒ لا استرجاع. استرجاعها = التراجع عن الاسترجاع.
  • آثار الأوامر (run_command / Bash) لا تُلتقط؛ تُسجَّل في النقطة ليظهر تحذيرها.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import project_tools as ptools
from providers.store import FileLock, write_private_json

from .modes import EDIT_TOOLS

HTTP_MAX_BYTES = ptools.EDIT_MAX_BYTES      # حد ملف اللقطة لأدوات HTTP (هو نفسه حد أداة التعديل)
CLI_MAX_BYTES = 20 * 1024 * 1024            # ولأدوات Claude Code، وللحالة الراهنة عند الاسترجاع والفرق
KEEP_DEFAULT = 100                          # آخر كم نقطة تبقى لكل مجلد مشروع
BLOB_GRACE_S = 3600                         # blob أحدث من هذا لا يُحذف في التنظيف (قد يكون manifest صاحبه لم يُكتب بعد)
ID_RE = re.compile(r"^cp_[0-9]{8}T[0-9]{6}_[0-9a-f]{6}$")
SUMMARY_KEYS = ("id", "kind", "status", "created_at", "seq", "conversation", "message_id", "root", "label", "restored_from",
                "agent_mode", "provider")


class CheckpointError(Exception):
    """خطأ يُعرض للمستخدم (HTTP 400/404/409)، أو يمنع التعديل حين تتعذّر اللقطة."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class TooLarge(CheckpointError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def real_root(root: str) -> str:
    return os.path.realpath(ptools.local_path(root))


def _is_binary(data: bytes) -> bool:
    if b"\x00" in data[:8192]:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


class Store:
    """مخزن النقاط تحت مجلد واحد. keep: دالة تعيد حد الاحتفاظ الحالي (من الإعدادات)."""

    def __init__(self, base: Path, keep: Optional[Callable[[], int]] = None):
        self.base = Path(base)
        self._keep = keep or (lambda: KEEP_DEFAULT)

    # ── المسارات والتخزين الخام ─────────────────────────────────────────────────────────────────────
    def ws_dir(self, root: str) -> Path:
        return self.base / _sha(real_root(root).encode("utf-8"))[:16]

    @staticmethod
    def _blob_path(ws: Path, sha: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", str(sha or "")):
            raise CheckpointError("مرجع محتوى غير صالح في النقطة")
        return ws / "blobs" / sha[:2] / sha

    def put_blob(self, ws: Path, data: bytes) -> str:
        sha = _sha(data)
        path = self._blob_path(ws, sha)
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))        # 0600 منذ إنشائه
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
        return sha

    def blob(self, ws: Path, sha: str) -> Optional[bytes]:
        try:
            data = self._blob_path(ws, sha).read_bytes()
        except (OSError, CheckpointError):       # مفقود، أو مرجع غير صالح في manifest معبوث به
            return None
        return data if _sha(data) == sha else None          # محتوى تالف يعامَل كمفقود

    def _manifests(self, ws: Path) -> list:
        out = []
        for f in (ws / "cp").glob("cp_*.json") if (ws / "cp").is_dir() else []:
            try:
                cp = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(cp, dict) and cp.get("id") == f.stem and isinstance(cp.get("files"), list):
                out.append(cp)
        return sorted(out, key=lambda c: c.get("seq") or 0)

    @staticmethod
    def summary(cp: dict) -> dict:
        return {**{k: cp.get(k) for k in SUMMARY_KEYS}, "files": len(cp["files"]), "commands": len(cp.get("commands") or [])}

    def _reindex(self, ws: Path) -> list:
        items = [self.summary(c) for c in reversed(self._manifests(ws))]
        write_private_json(ws / "index.json", {"items": items})
        return items

    def save(self, cp: dict) -> None:
        ws = self.base / cp["ws"]
        with FileLock(ws / "index.json"):
            write_private_json(ws / "cp" / f"{cp['id']}.json", cp)
            self._reindex(ws)

    def create(self, root: str, kind: str, info: Optional[dict] = None, restored_from: Optional[str] = None) -> dict:
        root = real_root(root)
        ws = self.ws_dir(root)
        if not (ws / "workspace.json").is_file():
            write_private_json(ws / "workspace.json", {"root": root, "created_at": _now()})
        cp = {"id": f"cp_{datetime.now():%Y%m%dT%H%M%S}_{secrets.token_hex(3)}", "kind": kind, "status": "open", "root": root,
              "ws": ws.name, "seq": time.time_ns(), "created_at": _now(), "finalized_at": None, "label": "",
              "restored_from": restored_from, "conversation": None, "message_id": None, "agent_mode": "", "provider": None,
              "account": None, "model": None, **(info or {}), "files": [], "commands": []}
        self.save(cp)
        self.prune(ws)
        return cp

    def manual(self, tools, paths: list, info: Optional[dict] = None) -> dict:
        """نقطة يدوية قبل كتابة خارج دور محادثة (مثل تعليم بنود Spec-Kit): حالة الملفات المحددة الآن. اللقطة تسبق الإنشاء،
        فتعذّرها يرفع الخطأ بلا نقطة فارغة. المنادي يكتب ثم يختمها بـ ‎seal‎."""
        files = [self.snapshot(tools.root, tools, p, CLI_MAX_BYTES) for p in paths]
        cp = self.create(tools.root, "manual", info)
        cp["files"] = files
        self.save(cp)
        return cp

    def load(self, cid: str) -> dict:
        if not ID_RE.match(str(cid or "")):
            raise CheckpointError("معرّف نقطة غير صالح")
        for f in self.base.glob(f"*/cp/{cid}.json"):
            try:
                cp = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                break
            if isinstance(cp, dict) and cp.get("id") == cid and cp.get("ws") == f.parent.parent.name and isinstance(cp.get("files"), list):
                return cp
            break
        raise CheckpointError("نقطة الاسترجاع غير موجودة", 404)

    def list(self, root: Optional[str] = None, conversation: Optional[str] = None, limit: int = 50) -> list:
        dirs = [self.ws_dir(root)] if root else ([d for d in self.base.iterdir() if d.is_dir()] if self.base.is_dir() else [])
        items: list = []
        for ws in dirs:
            try:
                got = json.loads((ws / "index.json").read_text(encoding="utf-8"))["items"]
            except (OSError, ValueError, KeyError, TypeError):
                got = [self.summary(c) for c in reversed(self._manifests(ws))]
            items += [i for i in got if isinstance(i, dict)]
        if conversation:
            items = [i for i in items if i.get("conversation") == conversation]
        items.sort(key=lambda i: i.get("seq") or 0, reverse=True)
        return items[:max(1, min(500, int(limit or 50)))]

    def delete(self, cid: str) -> dict:
        cp = self.load(cid)
        ws = self.base / cp["ws"]
        with FileLock(ws / "index.json"):
            (ws / "cp" / f"{cid}.json").unlink(missing_ok=True)
            self._reindex(ws)
            self._gc(ws)
        return {"deleted": True}

    def prune(self, ws: Path) -> None:
        """يبقي آخر keep نقطة في المجلد، ثم يحذف المحتوى الذي لم يعد يشير إليه شيء."""
        keep = max(1, int(self._keep() or KEEP_DEFAULT))
        with FileLock(ws / "index.json"):
            old = self._manifests(ws)[:-keep]
            if not old:
                return
            for cp in old:
                (ws / "cp" / f"{cp['id']}.json").unlink(missing_ok=True)
            self._reindex(ws)
            self._gc(ws)

    def _gc(self, ws: Path) -> None:
        used = {f.get("sha") for cp in self._manifests(ws) for f in cp["files"]}
        for f in (ws / "blobs").glob("*/*") if (ws / "blobs").is_dir() else []:
            try:
                if f.name not in used and time.time() - f.stat().st_mtime > BLOB_GRACE_S:
                    f.unlink()
            except OSError:
                pass

    # ── حالة ملف: لقطة، وقراءة الراهن ───────────────────────────────────────────────────────────────
    @staticmethod
    def current(tools, path, limit: int = CLI_MAX_BYTES) -> tuple:
        """⇒ (المسار الحقيقي، النسبي، بايتات الملف الآن أو None إن لم يوجد). يرفع ToolError إن فشل فحص المسار."""
        real, rel = tools.resolve_write(path)
        if not os.path.lexists(real):
            return real, rel, None
        st = os.stat(real)
        if not stat.S_ISREG(st.st_mode):
            raise ptools.ToolError(f"ليس ملفاً عادياً: {rel}")
        if st.st_size > limit:
            raise TooLarge(f"الملف أكبر من حد نقطة الاسترجاع ({limit // 1024 // 1024}MB): {rel}")
        with open(real, "rb") as fh:
            return real, rel, fh.read()

    def snapshot(self, root: str, tools, path, limit: int) -> dict:
        """حالة ملف واحد الآن ⇒ مدخل manifest (ومحتواه في blobs إن كان موجوداً)."""
        real, rel, data = self.current(tools, path, limit)
        if data is None:
            return {"path": rel, "existed": False}
        return {"path": rel, "existed": True, "sha": self.put_blob(self.ws_dir(root), data), "size": len(data),
                "mode": stat.S_IMODE(os.stat(real).st_mode)}

    # ── الحالة والفرق ───────────────────────────────────────────────────────────────────────────────
    def _tools(self, cp: dict):
        if not os.path.isdir(cp["root"]):
            raise CheckpointError(f"مجلد المشروع لم يعد موجوداً: {cp['root']}", 409)
        return ptools.ProjectTools(cp["root"])

    def _compare(self, cp: dict, tools, entry: dict) -> dict:
        """مدخل النقطة مقابل القرص ⇒ {path, status, action, reason?, old, new} — old/new بايتات (داخلية)."""
        out = {"path": entry.get("path"), "status": "blocked", "action": None, "old": None, "new": None}
        try:
            _, rel, new = self.current(tools, entry.get("path"))
        except (ptools.ToolError, CheckpointError, OSError, TypeError, ValueError) as e:
            return {**out, "reason": str(getattr(e, "strerror", None) or e)}
        out.update(path=rel, new=new)
        if entry.get("skipped"):
            return {**out, "reason": "لم تُحفظ لهذا الملف نقطة (أكبر من الحد)"}
        if not entry.get("existed"):
            return {**out, "status": "created" if new is not None else "unchanged", "action": "delete" if new is not None else None}
        old = self.blob(self.base / cp["ws"], entry.get("sha"))
        if old is None:
            return {**out, "reason": "محتوى النقطة مفقود أو تالف"}
        out["old"] = old
        if new is None:
            return {**out, "status": "missing", "action": "recreate"}
        same = new == old
        return {**out, "status": "unchanged" if same else "modified", "action": None if same else "restore"}

    def status(self, cid: str) -> dict:
        cp = self.load(cid)
        tools = self._tools(cp)
        files = []
        for f in cp["files"]:
            c = self._compare(cp, tools, f)
            files.append({**f, "status": c["status"], **({"reason": c["reason"]} if c.get("reason") else {})})
        return {**cp, "files": files}

    def diff(self, cid: str, path: Optional[str] = None, contents: bool = False) -> dict:
        """unified diff بين محتوى النقطة (قبل الدور) والقرص الآن، لكل ملف أو لملف واحد.

        contents (المواصفة 004، محرر الفروق): يضيف الطرفين نصاً ‎old‎/‎new‎ (‎None‎ = لم يكن موجوداً) للملفات النصية التي
        لا يتجاوز طرفها ‎HTTP_MAX_BYTES‎؛ الأكبر يحمل ‎large‎ بدل النص. المحجوب والثنائي بلا محتوى كما في الفرق."""
        cp = self.load(cid)
        tools = self._tools(cp)
        entries = [f for f in cp["files"] if path in (None, "", f.get("path"))]
        if path and not entries:
            raise CheckpointError("الملف ليس في هذه النقطة", 404)
        files = []
        for f in entries:
            c = self._compare(cp, tools, f)
            item = {"path": c["path"], "status": c["status"], "diff": "", "plus": 0, "minus": 0, "binary": False, "truncated": False}
            if c.get("reason"):
                item["reason"] = c["reason"]
            elif c["status"] != "unchanged":
                old, new = c["old"], c["new"]
                if any(_is_binary(x) for x in (old, new) if x is not None):
                    item["binary"] = True
                else:
                    text, item["plus"], item["minus"] = ptools.make_diff(
                        c["path"], None if old is None else old.decode("utf-8"), "" if new is None else new.decode("utf-8"))
                    item["diff"], item["truncated"] = text, len(text) > ptools.DIFF_MAX_CHARS
            if contents and not c.get("reason") and not item["binary"]:
                sides = (c["old"], c["new"])
                if any(_is_binary(x) for x in sides if x is not None):
                    item["binary"] = True
                elif any(len(x) > HTTP_MAX_BYTES for x in sides if x is not None):
                    item["large"] = True
                else:
                    item["old"], item["new"] = (None if x is None else x.decode("utf-8") for x in sides)
            files.append(item)
        return {"id": cid, "files": files}

    # ── الاسترجاع ───────────────────────────────────────────────────────────────────────────────────
    def targets(self, cp: dict) -> tuple:
        """الحالة المطلوبة لكل مسار ⇒ ({path: entry}, معرّفات النقاط الأحدث المشمولة).
        نقطة دور (auto): العودة إلى ما قبل ذلك الدور تشمل ما لمسته الأدوار اللاحقة على المجلد نفسه؛ لكل ملف أقدم حالة محفوظة
        له منذ هذه النقطة. نقطة الأمان (pre-restore): ملفاتها وحدها."""
        out = {f.get("path"): f for f in cp["files"]}
        included = []
        if cp.get("kind") == "auto":
            for later in self._manifests(self.base / cp["ws"]):
                if later.get("kind") == "auto" and (later.get("seq") or 0) > (cp.get("seq") or 0):
                    new = [f for f in later["files"] if f.get("path") not in out]
                    out.update({f.get("path"): f for f in new})
                    if new:
                        included.append(later["id"])
        return out, included

    def restore(self, cid: str, paths: Optional[list] = None, dry_run: bool = False) -> dict:
        cp = self.load(cid)
        tools = self._tools(cp)
        targets, included = self.targets(cp)
        res = {"restored": [], "deleted": [], "recreated": [], "unchanged": [], "skipped": [], "includes": included,
               "safety_checkpoint": None, "dry_run": bool(dry_run)}
        if paths is not None:
            if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
                raise CheckpointError("paths: قائمة مسارات نصية")
            res["skipped"] += [{"path": p, "reason": "ليس في هذه النقطة"} for p in paths if p not in targets]
            targets = {p: e for p, e in targets.items() if p in paths}
        todo = []
        for entry in targets.values():
            c = self._compare(cp, tools, entry)
            if c.get("reason"):
                res["skipped"].append({"path": c["path"], "reason": c["reason"]})
            elif c["action"] is None:
                res["unchanged"].append(c["path"])
            else:
                todo.append((entry, c))
        bucket = {"restore": "restored", "delete": "deleted", "recreate": "recreated"}
        if dry_run or not todo:
            for _, c in todo:
                res[bucket[c["action"]]].append(c["path"])
            return res
        # نقطة الأمان أولاً: الحالة الراهنة للملفات التي ستتغير. تعذّرت ⇒ لا يُسترجع شيء.
        try:
            saved = [self.snapshot(cp["root"], tools, c["path"], CLI_MAX_BYTES) for _, c in todo]
            safety = self.create(cp["root"], "pre-restore", {"conversation": cp.get("conversation")}, restored_from=cid)
            safety["files"] = saved
            self.save(safety)
        except (ptools.ToolError, CheckpointError, OSError) as e:
            raise CheckpointError(f"تعذّر حفظ نقطة الأمان قبل الاسترجاع فلم يُسترجع شيء: {getattr(e, 'strerror', None) or e}", 409)
        res["safety_checkpoint"] = safety["id"]
        for entry, c in todo:
            try:
                real, rel = tools.resolve_write(c["path"])          # يُعاد الفحص لحظة الكتابة
                if c["action"] == "delete":
                    os.unlink(real)
                else:
                    self._write(real, c["old"], entry.get("mode"))
                res[bucket[c["action"]]].append(rel)
            except (ptools.ToolError, OSError) as e:
                res["skipped"].append({"path": c["path"], "reason": str(getattr(e, "strerror", None) or e)})
        self.seal(safety, tools)
        return res

    @staticmethod
    def _write(real: str, data: bytes, mode) -> None:
        os.makedirs(os.path.dirname(real), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".hub-restore-", dir=os.path.dirname(real))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.chmod(tmp, mode if isinstance(mode, int) and mode else 0o644)
            os.replace(tmp, real)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def seal(self, cp: dict, tools, commands: Optional[list] = None) -> None:
        """ختم النقطة: بصمة كل ملف بعد الدور (after_sha) ليظهر لاحقاً إن تغيّر بعده."""
        for f in cp["files"]:
            try:
                data = self.current(tools, f["path"])[2]
                f["after_sha"] = _sha(data) if data is not None else None
            except (ptools.ToolError, CheckpointError, OSError):
                f["after_sha"] = None
        if commands is not None:
            cp["commands"] = commands
        cp.update(status="final", finalized_at=_now())
        self.save(cp)


class Recorder:
    """لقطة دور واحد: لا شيء على القرص حتى أول تعديل ملف؛ وكل ملف تُحفظ حالته قبل الدور مرة واحدة."""

    def __init__(self, store: Store, job, limit: Optional[int] = None):
        self.store, self.job = store, job
        self.limit = limit or (CLI_MAX_BYTES if getattr(job, "provider", None) == "cli" else HTTP_MAX_BYTES)
        self.cp: Optional[dict] = None
        self.tools = None
        self.seen: set = set()
        self.commands: list = []
        self.lock = threading.Lock()

    def command(self, command: str) -> None:
        self.commands.append({"command": str(command or "")[:2000], "at": _now()})

    def too_large(self, tools, path) -> bool:
        try:
            self.store.current(tools, path, self.limit)
        except TooLarge:
            return True
        except (ptools.ToolError, OSError):
            pass
        return False

    def capture(self, tools, path, allow_skip: bool = False) -> None:
        """قبل تعديل ملف. يرفع CheckpointError إن تعذّرت اللقطة (fail-closed). allow_skip: ملف فوق الحد يُسجَّل بلا محتوى
        (لمسار وافق عليه المالك صراحةً بعد تنبيهه)."""
        job = self.job
        with self.lock:
            try:
                rel = tools.resolve_write(path)[1]
                if rel in self.seen:
                    return
                try:
                    entry = self.store.snapshot(tools.root, tools, rel, self.limit)
                except TooLarge:
                    if not allow_skip:
                        raise
                    entry = {"path": rel, "existed": True, "skipped": "too_large"}
                if self.cp is None:
                    self.cp = self.store.create(tools.root, "auto", {
                        "conversation": getattr(job, "conv", None), "message_id": getattr(job, "asst_mid", None),
                        "agent_mode": getattr(job, "agent_mode", ""), "provider": getattr(job, "provider", None),
                        "account": getattr(job, "account", None), "model": getattr(job, "model", None)})
                    self.tools = tools
                    job.emit({"type": "checkpoint_created", "checkpoint_id": self.cp["id"], "root": self.cp["root"],
                              "created_at": self.cp["created_at"]})
                self.cp["files"].append(entry)
                self.cp["commands"] = list(self.commands)
                self.store.save(self.cp)
            except (ptools.ToolError, CheckpointError, OSError) as e:
                why = getattr(e, "strerror", None) or e
                raise CheckpointError(f"تعذّر حفظ نقطة الاسترجاع قبل التعديل فلم يُنفَّذ ({why}). لا تعدّل هذا الملف في هذا الدور.")
            self.seen.add(rel)
            job.emit({"type": "checkpoint_file", "checkpoint_id": self.cp["id"], "path": rel, "existed": entry["existed"]})

    def finalize(self) -> Optional[dict]:
        if self.cp is None:
            return None
        try:
            self.store.seal(self.cp, self.tools, list(self.commands))
        except Exception:        # noqa: BLE001 — ختم النقطة لا يُسقط حفظ الرد؛ النقطة تبقى صالحة بحالة open
            pass
        return {"id": self.cp["id"], "files": len(self.cp["files"]), "commands": len(self.commands)}


# ── نقاط الربط (المنفّذ، حارس CLI، نهاية الدور) — كلها لا تفعل شيئاً إن لم تكن النقاط مفعّلة للدور ──────────────
def before_write(job, tools, plan: dict) -> None:
    """مزوّدو HTTP: قبل ‎tools.apply(plan)‎."""
    rec = job.checkpoint
    if rec is None:
        return
    if plan["name"] == "run_command":
        rec.command(plan["command"])
    else:
        rec.capture(tools, plan["rel"])


def cli_warning(job, name: str, plan: dict) -> Optional[str]:
    """Claude CLI: ملف فوق حد اللقطة ⇒ سبب تصعيد يُعرض على المالك (التعديل يحتاج موافقة صريحة)."""
    rec = job.checkpoint
    if rec is not None and name in EDIT_TOOLS and rec.too_large(job.cli_tools, plan["target"]):
        return f"بلا نقطة استرجاع لهذا الملف (أكبر من {rec.limit // 1024 // 1024}MB)"
    return None


def before_cli_edit(job, name: str, plan: dict, approved: bool = False) -> None:
    """Claude CLI: قبل السماح لـ Edit / Write / NotebookEdit، وتسجيل أوامر Bash المسموحة."""
    rec = job.checkpoint
    if rec is None:
        return
    if name in EDIT_TOOLS:
        rec.capture(job.cli_tools, plan["target"], allow_skip=approved)
    elif name == "Bash":
        rec.command(plan.get("command"))


def finalize(job) -> Optional[dict]:
    rec = job.checkpoint
    return rec.finalize() if rec is not None else None
