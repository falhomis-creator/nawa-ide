"""Git لمساحة العمل (المواصفة 004، FR-108 و FR-109): قراءة منظَّمة، ثم ترحيل وتراجع والتزام بطلب صريح من المالك.

كل أمر argv بلا صدفة، في الجذر (‎-C‎)، ببيئة Git النظيفة، وبمسارات حرفية (‎--literal-pathspecs‎) بعد ‎--‎.
النطاق (OD-004.7): الحالة والفرق والسجل والفروع، ثم ‎add‎ و ‎restore‎ و ‎commit‎ فقط. لا اتصال بالشبكة ولا إعادة كتابة للتاريخ
ولا تبديل فروع؛ هذه تبقى للطرفية. والملفات الحساسة لا تُرحَّل ولا يُعرض فرقها.
"""
from __future__ import annotations

import os
import subprocess
from typing import Optional

import project_tools as ptools

from .files import MAX_EDIT_BYTES, Files
from .roots import Roots, WorkspaceError, in_git_dir, tool_error

READ_TIMEOUT = 30.0
COMMIT_TIMEOUT = 120.0
MAX_DIFF_CHARS = 400_000
MAX_ENTRIES = 2000
MAX_PATHS = 500
MAX_MESSAGE = 5000
LOG_MAX = 200
NOT_REPO = {"repo": False}


class Git:
    def __init__(self, roots: Roots, files: Files):
        self.roots, self.files = roots, files

    # ── التشغيل ─────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _run(tools, args: list, timeout: float = READ_TIMEOUT, data: Optional[bytes] = None) -> subprocess.CompletedProcess:
        try:
            git, groot = tools.git_cmd()
            return subprocess.run([git, "-C", groot, "-c", "core.quotepath=off", "--literal-pathspecs", *args], input=data,
                                  stdin=subprocess.DEVNULL if data is None else None, capture_output=True, timeout=timeout, env=ptools._git_env())
        except ptools.ToolError as e:
            raise WorkspaceError(str(e), 409)
        except subprocess.TimeoutExpired:
            raise WorkspaceError(f"git: انقضت المهلة ({int(timeout)}ث)", 409)
        except OSError as e:
            raise WorkspaceError(f"تعذّر تشغيل git ({e.strerror or e})", 409)

    def _ok(self, tools, args: list, timeout: float = READ_TIMEOUT, data: Optional[bytes] = None) -> bytes:
        r = self._run(tools, args, timeout, data)
        if r.returncode != 0:
            msg = r.stderr.decode("utf-8", "replace").strip() or r.stdout.decode("utf-8", "replace").strip()
            raise WorkspaceError("git: " + (msg[-1200:] or f"انتهى بالرمز {r.returncode}"), 409)
        return r.stdout

    def _open(self, root, write: bool = False) -> tuple:
        """⇒ (الجذر، الأدوات، بادئة الجذر داخل مستودعه) أو البادئة None إن لم يكن مستودعاً."""
        r = self.roots.resolve(root)
        if write:
            self.roots.writable(r)
        tools = self.roots.tools(r)
        probe = self._run(tools, ["rev-parse", "--is-inside-work-tree", "--show-prefix"])
        lines = probe.stdout.decode("utf-8", "replace").split("\n")
        if probe.returncode != 0 or lines[0].strip() != "true":
            if write:
                raise WorkspaceError("المجلد ليس مستودع Git", 409)
            return r, tools, None
        return r, tools, (lines[1].strip() if len(lines) > 1 else "")

    @staticmethod
    def _rel(tools, path, sensitive_ok: bool = False) -> str:
        """مسار نسبي نظيف داخل الجذر لاستعماله pathspec حرفياً. Git لا يتبع الروابط في المسارات، فالفحص هنا معجمي."""
        p = str(path or "").strip()
        if not p or "\x00" in p:
            raise WorkspaceError("مسار غير صالح")
        local = ptools.local_path(p)
        cand = os.path.normpath(local if os.path.isabs(local) else os.path.join(tools.root, local))
        try:
            inside = os.path.commonpath([cand, tools.root]) == tools.root
        except ValueError:
            inside = False
        if not inside or cand == tools.root:
            raise WorkspaceError(f"المسار خارج جذر المشروع: {path}", 403)
        rel = os.path.relpath(cand, tools.root).replace(os.sep, "/")
        if in_git_dir(rel):
            raise WorkspaceError("‎.git/‎ لا يُعدَّل من مساحة العمل", 403)
        if not sensitive_ok and ptools.is_sensitive(rel):
            raise WorkspaceError(f"ملف محجوب (أسرار/مفاتيح/نسخ قواعد): {path}", 403)
        return rel

    def _rels(self, tools, paths, sensitive_ok: bool = False) -> list:
        if not isinstance(paths, list) or not paths or len(paths) > MAX_PATHS:
            raise WorkspaceError(f"paths: قائمة مسارات (1 إلى {MAX_PATHS})")
        out = []
        for p in paths:
            rel = self._rel(tools, p, sensitive_ok)
            if rel not in out:
                out.append(rel)
        return out

    def _has_head(self, tools) -> bool:
        return self._run(tools, ["rev-parse", "--verify", "-q", "HEAD"]).returncode == 0

    # ── القراءة ─────────────────────────────────────────────────────────────────────────────────────
    def status(self, root) -> dict:
        r, tools, prefix = self._open(root)
        if prefix is None:
            return {"root": r["root"], **NOT_REPO}
        raw = self._ok(tools, ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all", "--", "."])
        out = {"root": r["root"], "repo": True, "branch": None, "detached": False, "upstream": None, "ahead": 0, "behind": 0, "initial": False,
               "staged": [], "unstaged": [], "untracked": [], "conflicted": [], "truncated": False}
        if prefix:
            out["prefix"] = prefix
        fields = raw.decode("utf-8", "replace").split("\0")
        count, i = 0, 0

        def local(p: str) -> Optional[str]:
            if prefix and not p.startswith(prefix):
                return None
            return p[len(prefix):] if prefix else p

        def add(group: str, path: str, status: str, old: Optional[str] = None) -> None:
            nonlocal count
            rel = local(path)
            if rel is None:
                return
            if count >= MAX_ENTRIES:
                out["truncated"] = True
                return
            count += 1
            item = {"path": rel, "status": status}
            if old is not None and local(old) is not None:
                item["old_path"] = local(old)
            if ptools.is_sensitive(rel):
                item["locked"] = True
            out[group].append(item)

        while i < len(fields):
            f = fields[i]
            i += 1
            if not f:
                continue
            if f.startswith("# "):
                key, _, val = f[2:].partition(" ")
                if key == "branch.head":
                    out["detached"] = val == "(detached)"
                    out["branch"] = None if out["detached"] else val
                elif key == "branch.oid":
                    out["initial"] = val == "(initial)"
                elif key == "branch.upstream":
                    out["upstream"] = val
                elif key == "branch.ab":
                    a, _, b = val.partition(" ")
                    out["ahead"], out["behind"] = int(a.lstrip("+") or 0), int(b.lstrip("-") or 0)
                continue
            kind = f[0]
            if kind == "1":
                parts = f.split(" ", 8)
                xy, path, old = parts[1], parts[8], None
            elif kind == "2":
                parts = f.split(" ", 9)
                xy, path = parts[1], parts[9]
                old = fields[i] if i < len(fields) else None
                i += 1
            elif kind == "u":
                parts = f.split(" ", 10)
                add("conflicted", parts[10], parts[1])
                continue
            elif kind == "?":
                add("untracked", f[2:], "?")
                continue
            else:
                continue
            if xy[0] != ".":
                add("staged", path, xy[0], old)
            if xy[1] != ".":
                add("unstaged", path, xy[1], old if xy[0] == "." else None)
        return out

    def _blob(self, tools, spec: str) -> Optional[bytes]:
        r = self._run(tools, ["show", "--no-ext-diff", "--no-textconv", spec])
        return r.stdout if r.returncode == 0 else None

    @staticmethod
    def _side(data: Optional[bytes]) -> dict:
        if data is None:
            return {"exists": False, "content": ""}
        if len(data) > MAX_EDIT_BYTES:
            return {"exists": True, "content": "", "skipped": "large"}
        if b"\x00" in data[:8192]:
            return {"exists": True, "content": "", "skipped": "binary"}
        try:
            return {"exists": True, "content": data.decode("utf-8")}
        except UnicodeDecodeError:
            return {"exists": True, "content": "", "skipped": "encoding"}

    def diff(self, root, path, staged: bool = False) -> dict:
        r, tools, prefix = self._open(root)
        if prefix is None:
            raise WorkspaceError("المجلد ليس مستودع Git", 409)
        rel = self._rel(tools, path)
        text = self._ok(tools, ["diff", "--no-ext-diff", "--no-textconv", "--no-color"] + (["--cached"] if staged else []) + ["--", rel])
        text = text.decode("utf-8", "replace")
        clipped = len(text) > MAX_DIFF_CHARS
        if staged:
            old, new = self._blob(tools, "HEAD:./" + rel), self._blob(tools, ":./" + rel)
        else:
            old, new = self._blob(tools, ":./" + rel), None
            try:                                         # طرف القرص عبر حارس القراءة (رابط يخرج من الجذر ⇒ رفض)
                real, _ = tools.resolve(rel)
                if os.path.isfile(real):
                    with open(real, "rb") as fh:
                        new = fh.read(MAX_EDIT_BYTES + 1)
            except ptools.ToolError as e:
                raise tool_error(e)
            except OSError:
                new = None
        return {"root": r["root"], "path": rel, "staged": bool(staged), "diff": text[:MAX_DIFF_CHARS], "clipped": clipped,
                "old": self._side(old), "new": self._side(new)}

    def log(self, root, n=30, path=None) -> dict:
        r, tools, prefix = self._open(root)
        if prefix is None:
            return {"root": r["root"], **NOT_REPO, "commits": []}
        try:
            n = max(1, min(LOG_MAX, int(n or 30)))
        except (TypeError, ValueError):
            raise WorkspaceError("n: عدد الالتزامات")
        args = ["log", f"-n{n}", "--no-color", "--pretty=format:%H%x1f%h%x1f%an%x1f%aI%x1f%s%x1e", "--", self._rel(tools, path) if path else "."]
        res = self._run(tools, args)
        if res.returncode != 0:                          # مستودع بلا التزام بعد
            return {"root": r["root"], "repo": True, "commits": []}
        commits = []
        for rec in res.stdout.decode("utf-8", "replace").split("\x1e"):
            p = rec.strip("\n").split("\x1f")
            if len(p) == 5:
                commits.append({"id": p[0], "short": p[1], "author": p[2], "date": p[3], "subject": p[4]})
        return {"root": r["root"], "repo": True, "commits": commits}

    def branches(self, root) -> dict:
        r, tools, prefix = self._open(root)
        if prefix is None:
            return {"root": r["root"], **NOT_REPO, "branches": []}
        fmt = "%(refname:short)%1f%(objectname:short)%1f%(HEAD)%1f%(upstream:short)%1f%(committerdate:iso-strict)%1f%(subject)"
        raw = self._ok(tools, ["for-each-ref", "--format=" + fmt, "--sort=-committerdate", "refs/heads"]).decode("utf-8", "replace")
        out = []
        for line in raw.splitlines():
            p = line.split("\x1f")
            if len(p) == 6:
                out.append({"name": p[0], "commit": p[1], "current": p[2] == "*", "upstream": p[3] or None, "date": p[4], "subject": p[5]})
        return {"root": r["root"], "repo": True, "branches": out, "current": next((b["name"] for b in out if b["current"]), None)}

    # ── الكتابة (بطلب صريح) ──────────────────────────────────────────────────────────────────────────
    def stage(self, root, paths=None, all_: bool = False) -> dict:
        """كل مسار يُرحَّل يُفحص منفرداً: مجلد (أو «الكل») يُفكّ إلى ملفاته المتغيرة أولاً، فلا يدخل الفهرس ملف حساس ضمن مجلده."""
        r, tools, _ = self._open(root, write=True)
        targets = ["."] if all_ else self._rels(tools, paths)
        raw = self._ok(tools, ["ls-files", "-z", "-m", "-o", "-d", "--exclude-standard", "--", *targets]).decode("utf-8", "replace")
        cands = sorted({x for x in raw.split("\0") if x})
        ok = [c for c in cands if not ptools.is_sensitive(c) and not in_git_dir(c)]
        if ok:
            self._ok(tools, ["add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"], data="\0".join(ok).encode("utf-8", "surrogateescape"))
        return {**self.status(root), "changed": len(ok), "skipped": [c for c in cands if c not in ok]}

    def unstage(self, root, paths=None, all_: bool = False) -> dict:
        r, tools, _ = self._open(root, write=True)
        targets = ["."] if all_ else self._rels(tools, paths, sensitive_ok=True)       # إخراج ملف حساس من الفهرس مسموح: لا يكشف محتواه
        if self._has_head(tools):
            self._ok(tools, ["restore", "--staged", "--", *targets])
        else:
            self._ok(tools, ["rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", *targets])
        return {**self.status(root), "changed": len(targets)}

    def discard(self, root, paths, confirm: bool = False, untracked: bool = False) -> dict:
        r, tools, _ = self._open(root, write=True)
        rels = self._rels(tools, paths)
        tracked = [p for p in rels if self._run(tools, ["ls-files", "--error-unmatch", "--", p]).returncode == 0]
        loose = [p for p in rels if p not in tracked]
        if confirm is not True:
            raise WorkspaceError("التراجع عن التعديلات يحتاج تأكيداً صريحاً", 409, {"needs_confirm": True, "tracked": tracked, "untracked": loose})
        if loose and untracked is not True:
            raise WorkspaceError("ملفات غير متتبَّعة: حذفها يحتاج طلباً صريحاً", 409, {"needs_untracked": True, "untracked": loose})
        if tracked:
            self._ok(tools, ["restore", "--worktree", "--", *tracked])
        for p in loose:
            if os.path.lexists(os.path.join(tools.root, p)):
                self.files.delete(root, p, recursive=True, confirm=True)
        return {**self.status(root), "changed": len(rels)}

    def commit(self, root, message) -> dict:
        if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE or "\x00" in message:
            raise WorkspaceError(f"message: رسالة الالتزام (1 إلى {MAX_MESSAGE} محرف)")
        r, tools, prefix = self._open(root, write=True)
        names = [x for x in self._ok(tools, ["diff", "--cached", "--name-only", "-z"]).decode("utf-8", "replace").split("\0") if x]
        if not names:
            raise WorkspaceError("لا شيء مرحلي للالتزام", 409)
        if prefix and any(not n.startswith(prefix) for n in names):
            raise WorkspaceError("في فهرس المستودع ملفات مرحلية خارج هذا المجلد؛ التزم من جذر المستودع أو من الطرفية", 409)
        res = self._run(tools, ["commit", "-q", "-m", message.strip()], COMMIT_TIMEOUT)
        if res.returncode != 0:
            msg = (res.stderr.decode("utf-8", "replace").strip() or res.stdout.decode("utf-8", "replace").strip())[-1500:]
            raise WorkspaceError("git commit: " + (msg or f"انتهى بالرمز {res.returncode}"), 409)
        head = self._ok(tools, ["log", "-n1", "--pretty=format:%H%x1f%h%x1f%s"]).decode("utf-8", "replace").split("\x1f")
        return {**self.status(root), "commit": {"id": head[0], "short": head[1], "subject": head[2] if len(head) > 2 else ""}, "files": len(names)}
