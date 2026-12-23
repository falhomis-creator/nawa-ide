"""ملفات مساحة العمل (المواصفة 004، FR-102…105): شجرة كسولة، قراءة، كتابة بفحص تعارض، إنشاء، إعادة تسمية، حذف.

كل مسار يمر على ‎ProjectTools.resolve‎ (قراءة) أو ‎resolve_write‎ (كتابة): داخل الجذر، بلا روابط رمزية تخرج، بلا ملفات حساسة.
و ‎.git/‎ لا يُفتح ولا يُكتب فيه من هنا. الكتابة ذرّية وببصمة المحتوى الذي رآه المحرر (OD-004.4).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
from typing import Optional

import project_tools as ptools

from .roots import Roots, WorkspaceError, in_git_dir, tool_error

MAX_EDIT_BYTES = ptools.WRITE_MAX_BYTES           # 2MB: حد التحرير (OD-004.5)
MAX_ENTRIES = 2000                               # مداخل المستوى الواحد في الشجرة
MAX_DELETE_ENTRIES = 20000                       # حذف مجلد أكبر من هذا يُترك للطرفية
IGNORE_TIMEOUT = 5.0
GIT_MSG = "‎.git/‎ لا يُفتح ولا يُعدَّل من مساحة العمل"


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def eol_of(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "mixed" if crlf and lf else "crlf" if crlf else "lf"


class Files:
    def __init__(self, roots: Roots):
        self.roots = roots

    # ── مساعدات ─────────────────────────────────────────────────────────────────────────────────────
    def _open(self, root, write: bool = False) -> tuple:
        r = self.roots.resolve(root)
        if write:
            self.roots.writable(r)
        return r, self.roots.tools(r)

    @staticmethod
    def _read_target(tools, path, kind: str) -> tuple:
        try:
            real, rel = tools.resolve(path, kind)
        except ptools.ToolError as e:
            raise tool_error(e)
        if in_git_dir(rel):
            raise WorkspaceError(GIT_MSG, 403)
        return real, rel

    @staticmethod
    def _write_target(tools, path) -> tuple:
        """⇒ (المسار الحقيقي، النسبي، هل هو مجلد قائم). ملف أو مجلد، قائم أو جديد؛ الجذر نفسه والروابط الرمزية مرفوضة."""
        p = str(path or "").strip()
        if not p or "\x00" in p:
            raise WorkspaceError("مسار غير صالح")
        local = ptools.local_path(p)
        cand = os.path.normpath(local if os.path.isabs(local) else os.path.join(tools.root, local))
        if os.path.islink(cand):
            raise WorkspaceError(f"الروابط الرمزية لا تُعدَّل من مساحة العمل: {path}", 403)
        try:
            if os.path.isdir(cand):
                # حارس الكتابة يقبل الملفات؛ ملف وهمي داخل المجلد يمرّر المجلد نفسه على الفحوص كلها
                probe, _ = tools.resolve_write(os.path.join(p, ".nawa-probe"))
                real = os.path.dirname(probe)
                if real == tools.root:
                    raise WorkspaceError("جذر المشروع نفسه لا يُعدَّل", 403)
                return real, os.path.relpath(real, tools.root).replace(os.sep, "/"), True
            real, rel = tools.resolve_write(p)
            return real, rel, False
        except ptools.ToolError as e:
            raise tool_error(e)

    @staticmethod
    def _ignored(tools, rels: list) -> set:
        """ما يتجاهله Git من مسارات المستوى (مطابقة Git نفسها). خارج مستودع أو عند أي تعذّر ⇒ لا شيء."""
        if not rels or not os.path.exists(os.path.join(tools.root, ".git")):
            return set()
        try:
            git, groot = tools.git_cmd()
            r = subprocess.run([git, "-C", groot, "check-ignore", "-z", "--stdin"], input="\0".join(rels).encode("utf-8", "surrogateescape"),
                               capture_output=True, timeout=IGNORE_TIMEOUT, env=ptools._git_env())
        except (ptools.ToolError, OSError, subprocess.SubprocessError):
            return set()
        if r.returncode != 0:
            return set()
        return {x for x in r.stdout.decode("utf-8", "replace").split("\0") if x}

    # ── الشجرة ──────────────────────────────────────────────────────────────────────────────────────
    def tree(self, root, path=".") -> dict:
        r, tools = self._open(root)
        real, rel = self._read_target(tools, path or ".", "dir")
        entries, truncated = [], False
        try:
            with os.scandir(real) as it:
                for e in it:
                    if len(entries) >= MAX_ENTRIES:
                        truncated = True
                        break
                    child = e.name if rel == "." else f"{rel}/{e.name}"
                    link = e.is_symlink()
                    locked = ptools.is_sensitive(child) or e.name.lower() == ".git"
                    is_dir = False
                    try:
                        if link:                         # الرابط يُعرض بنوع هدفه إن بقي داخل الجذر، وإلا مقفلاً
                            target, _ = tools.resolve(child)
                            is_dir = os.path.isdir(target)
                        else:
                            is_dir = e.is_dir(follow_symlinks=False)
                    except (ptools.ToolError, OSError):
                        locked = True
                    item = {"name": e.name, "path": child, "type": "dir" if is_dir else "file", "locked": bool(locked)}
                    if link:
                        item["symlink"] = True
                    if is_dir and e.name in ptools.NOISY_DIRS:
                        item["noisy"] = True
                    try:
                        st = e.stat(follow_symlinks=False)
                        item["mtime"] = int(st.st_mtime * 1000)
                        if not is_dir:
                            item["size"] = st.st_size
                    except OSError:
                        pass
                    entries.append(item)
        except OSError as e:
            raise WorkspaceError(f"تعذّر سرد المجلد ({e.strerror or e})", 409)
        ignored = self._ignored(tools, [x["path"] for x in entries if x["name"].lower() != ".git"])
        for x in entries:
            if x["path"] in ignored:
                x["ignored"] = True
        entries.sort(key=lambda x: (x["type"] != "dir", x["name"].casefold(), x["name"]))
        return {"root": r["root"], "path": rel, "entries": entries, "truncated": truncated}

    # ── القراءة ─────────────────────────────────────────────────────────────────────────────────────
    def read(self, root, path) -> dict:
        r, tools = self._open(root)
        real, rel = self._read_target(tools, path, "file")
        try:
            st = os.stat(real)
            out = {"root": r["root"], "path": rel, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "mode": stat.S_IMODE(st.st_mode)}
            if st.st_size > MAX_EDIT_BYTES:
                return {**out, "editable": False, "reason": "large"}
            with open(real, "rb") as fh:
                data = fh.read(MAX_EDIT_BYTES + 1)
        except OSError as e:
            raise WorkspaceError(f"تعذّرت قراءة الملف ({e.strerror or e})", 409)
        if len(data) > MAX_EDIT_BYTES:
            return {**out, "editable": False, "reason": "large"}
        if b"\x00" in data[:8192]:
            return {**out, "editable": False, "reason": "binary"}
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return {**out, "editable": False, "reason": "encoding"}
        return {**out, "editable": True, "content": text, "sha": sha_of(data), "eol": eol_of(text)}

    # ── الكتابة ─────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _atomic(real: str, data: bytes, mode: Optional[int]) -> None:
        parent = os.path.dirname(real)
        fd, tmp = tempfile.mkstemp(dir=parent, prefix=".nawa-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if mode is None:
                umask = os.umask(0)
                os.umask(umask)
                mode = 0o666 & ~umask
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass                                # أقراص ويندوز لا تحمل أذونات يونكس
            os.replace(tmp, real)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def write(self, root, path, content, expect_sha=None, create: bool = False, force: bool = False) -> dict:
        if not isinstance(content, str):
            raise WorkspaceError("content: نص الملف كاملاً")
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError:
            raise WorkspaceError("content: نص UTF-8 صالح")
        if len(data) > MAX_EDIT_BYTES:
            raise WorkspaceError(f"الملف أكبر من حد التحرير ({MAX_EDIT_BYTES // 1024 // 1024}MB)", 413)
        r, tools = self._open(root, write=True)
        real, rel, is_dir = self._write_target(tools, path)
        if is_dir:
            raise WorkspaceError(f"المسار مجلد لا ملف: {path}", 409)
        exists = os.path.lexists(real)
        mode = None
        try:
            if exists:
                if create:
                    raise WorkspaceError(f"الملف موجود من قبل: {rel}", 409)
                st = os.stat(real)
                if not stat.S_ISREG(st.st_mode):
                    raise WorkspaceError(f"ليس ملفاً عادياً: {rel}", 409)
                mode = stat.S_IMODE(st.st_mode)
                if not force:
                    if not isinstance(expect_sha, str) or not expect_sha:
                        raise WorkspaceError("expect_sha مطلوب للكتابة فوق ملف قائم (بصمة ما قرأه المحرر)")
                    with open(real, "rb") as fh:
                        current = sha_of(fh.read())
                    if current != expect_sha:
                        raise WorkspaceError("تغيّر الملف على القرص منذ قراءته", 409,
                                             {"conflict": True, "path": rel, "sha": current, "mtime_ns": st.st_mtime_ns, "size": st.st_size})
            else:
                if not create:
                    raise WorkspaceError(f"الملف غير موجود: {rel} — أرسل create لإنشائه", 404)
                os.makedirs(os.path.dirname(real), exist_ok=True)
            self._atomic(real, data, mode)
            st = os.stat(real)
        except OSError as e:
            raise WorkspaceError(f"تعذّرت الكتابة ({e.strerror or e})", 409)
        return {"root": r["root"], "path": rel, "sha": sha_of(data), "mtime_ns": st.st_mtime_ns, "size": st.st_size, "created": not exists,
                "eol": eol_of(content)}

    # ── الإنشاء وإعادة التسمية والحذف ─────────────────────────────────────────────────────────────────
    def create(self, root, path, kind="file") -> dict:
        if kind not in ("file", "dir"):
            raise WorkspaceError("kind: file أو dir")
        if kind == "file":
            return {**self.write(root, path, "", create=True), "type": "file"}
        r, tools = self._open(root, write=True)
        real, rel, is_dir = self._write_target(tools, path)
        if is_dir or os.path.lexists(real):
            raise WorkspaceError(f"المسار موجود من قبل: {rel}", 409)
        try:
            os.makedirs(real)
        except OSError as e:
            raise WorkspaceError(f"تعذّر إنشاء المجلد ({e.strerror or e})", 409)
        return {"root": r["root"], "path": rel, "type": "dir", "created": True}

    def rename(self, root, src, dst) -> dict:
        r, tools = self._open(root, write=True)
        s_real, s_rel, s_dir = self._write_target(tools, src)
        if not os.path.lexists(s_real):
            raise WorkspaceError(f"المسار غير موجود: {src}", 404)
        d_real, d_rel, d_dir = self._write_target(tools, dst)
        if d_dir or os.path.lexists(d_real):
            raise WorkspaceError(f"الهدف موجود من قبل: {d_rel}", 409)
        try:
            os.makedirs(os.path.dirname(d_real), exist_ok=True)
            os.rename(s_real, d_real)
        except OSError as e:
            raise WorkspaceError(f"تعذّرت إعادة التسمية ({e.strerror or e})", 409)
        return {"root": r["root"], "from": s_rel, "path": d_rel, "type": "dir" if s_dir else "file"}

    @staticmethod
    def _scan_for_delete(real: str, rel: str) -> int:
        """مجلد يُحذف كله: لا ‎.git‎ ولا ملف حساس بداخله، وضمن سقف المداخل. بلا اتباع روابط."""
        n = 0
        for base, dirs, files in os.walk(real, followlinks=False):
            sub = os.path.relpath(base, real).replace(os.sep, "/")
            for name in dirs + files:
                n += 1
                child = "/".join(x for x in (rel, "" if sub == "." else sub, name) if x)
                if name.lower() == ".git" or ptools.is_sensitive(child):
                    raise WorkspaceError(f"المجلد يحوي ما لا يُحذف من هنا: {child}", 403)
                if n > MAX_DELETE_ENTRIES:
                    raise WorkspaceError("المجلد أكبر من أن يُحذف من الواجهة؛ استعمل الطرفية", 409)
        return n

    def delete(self, root, path, recursive: bool = False, confirm: bool = False) -> dict:
        r, tools = self._open(root, write=True)
        real, rel, is_dir = self._write_target(tools, path)
        if not os.path.lexists(real):
            raise WorkspaceError(f"المسار غير موجود: {path}", 404)
        if confirm is not True:
            raise WorkspaceError("الحذف يحتاج تأكيداً صريحاً", 409, {"needs_confirm": True, "path": rel, "type": "dir" if is_dir else "file"})
        try:
            if not is_dir:
                os.unlink(real)
                return {"root": r["root"], "path": rel, "type": "file", "deleted": 1}
            count = self._scan_for_delete(real, rel)
            if count and recursive is not True:
                raise WorkspaceError("المجلد غير فارغ", 409, {"needs_recursive": True, "path": rel, "entries": count})
            shutil.rmtree(real)
        except OSError as e:
            raise WorkspaceError(f"تعذّر الحذف ({e.strerror or e})", 409)
        return {"root": r["root"], "path": rel, "type": "dir", "deleted": count + 1}
