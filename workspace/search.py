"""بحث نصي في ملفات المشروع (المواصفة 004، FR-106 و FR-107): محرّكان بشكل نتيجة واحد.

- ‎rg‎: ‎ripgrep --json‎ إن وُجد على ‎PATH‎ (argv بلا صدفة، وقطع عند الحد أو المهلة).
- ‎python‎: بديل بالمكتبة القياسية: الملفات من ‎git ls-files‎ داخل مستودع (فيُحترم ‎.gitignore‎ بمطابقة Git نفسها)، أو بمشي خارجه.

المحرّكان يعيدان أسطر التطابق وحدها؛ أسطر السياق والقص وترشيح الملفات الحساسة والحدود تُطبَّق هنا مرة واحدة على ناتجيهما،
فالنتيجة واحدة أياً كان المحرّك. الفرق الباقي في لهجة التعابير النمطية (Rust عند ‎rg‎ و ‎re‎ عند البديل).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from typing import Iterator, Optional

import project_tools as ptools

from .roots import Roots, WorkspaceError, in_git_dir, tool_error

LIMIT_DEFAULT = 500              # أسطر تطابق
LIMIT_MAX = 2000
MAX_LINE = 400                   # محارف السطر المعاد
MAX_FILE_BYTES = 5 * 1024 * 1024
TIME_LIMIT = 10.0
MAX_CONTEXT = 5
MAX_QUERY = 1000
MAX_GLOBS = 20
LIST_TIMEOUT = 10.0
ENGINES = ("rg", "python")


def glob_re(pattern: str) -> re.Pattern:
    """نمط بأسلوب ‎.gitignore‎ ⇒ تعبير على المسار النسبي: ‎**‎ يعبر المجلدات، ‎*‎ و ‎?‎ لا يعبرانها."""
    out, i, pat = [], 0, pattern.strip("/")
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("".join(out) + r"\Z")


class Globs:
    """أنماط التضمين والاستثناء. بلا ‎/‎: يطابق اسم الملف (والاستثناء يطابق أي مكوّن من المسار). مع ‎/‎: مسار من الجذر."""

    def __init__(self, include, exclude):
        self.include = [(p, glob_re(p)) for p in self._clean(include, "include")]
        self.exclude = [(p, glob_re(p)) for p in self._clean(exclude, "exclude")]

    @staticmethod
    def _clean(v, name: str) -> list:
        if v in (None, ""):
            return []
        if isinstance(v, str):
            v = [x.strip() for x in v.split(",")]
        if not isinstance(v, list) or len(v) > MAX_GLOBS or any(not isinstance(x, str) or len(x) > 200 or "\x00" in x or x.startswith("!") for x in v):
            raise WorkspaceError(f"{name}: قائمة أنماط (حتى {MAX_GLOBS})")
        return [x for x in (y.strip() for y in v) if x.strip("/")]

    def allows(self, rel: str) -> bool:
        parts = rel.split("/")
        for pat, rx in self.exclude:
            if ("/" in pat.strip("/") and (rx.match(rel) or any(rx.match("/".join(parts[:i])) for i in range(1, len(parts))))) or \
                    ("/" not in pat.strip("/") and any(rx.match(x) for x in parts)):
                return False
        if not self.include:
            return True
        return any(rx.match(rel) if "/" in pat.strip("/") else rx.match(parts[-1]) for pat, rx in self.include)

    def rg_args(self) -> list:
        out = []
        for pat, _ in self.include:
            out += ["-g", pat if "/" not in pat.strip("/") else "/" + pat.strip("/")]
        for pat, _ in self.exclude:
            out += ["-g", "!" + (pat if "/" not in pat.strip("/") else "/" + pat.strip("/"))]
        return out


def clip(line: str, ranges: list) -> dict:
    """سطر التطابق مقصوصاً عند ‎MAX_LINE‎ حول أول موضع، والمواضع مزاحة معه."""
    if len(line) <= MAX_LINE:
        return {"text": line, "ranges": ranges}
    start = max(0, min(ranges[0][0] - 80, len(line) - MAX_LINE)) if ranges else 0
    kept = [[max(a - start, 0), min(b - start, MAX_LINE)] for a, b in ranges if a - start < MAX_LINE and b > start]
    return {"text": line[start:start + MAX_LINE], "ranges": kept, "clipped": True, "offset": start}


class Search:
    def __init__(self, roots: Roots, rg: Optional[str] = None):
        self.roots = roots
        self._rg = rg                         # مسار ثابت (للاختبار)؛ None ⇒ يُبحث عنه في PATH عند كل طلب

    def rg_path(self) -> Optional[str]:
        return self._rg or shutil.which("rg")

    def engine(self) -> str:
        return "rg" if self.rg_path() else "python"

    # ── المدخل ──────────────────────────────────────────────────────────────────────────────────────
    def search(self, root, query, regex=False, case=False, word=False, include=None, exclude=None, context=0, limit=None,
               path=".", engine=None) -> dict:
        if not isinstance(query, str) or not query or len(query) > MAX_QUERY or "\x00" in query or "\n" in query or "\r" in query:
            raise WorkspaceError(f"query: نص البحث في سطر واحد (حتى {MAX_QUERY} محرف)")
        try:
            context = max(0, min(MAX_CONTEXT, int(context or 0)))
            limit = max(1, min(LIMIT_MAX, int(limit or LIMIT_DEFAULT)))
        except (TypeError, ValueError):
            raise WorkspaceError("context و limit: أرقام")
        globs = Globs(include, exclude)
        r = self.roots.resolve(root)
        tools = self.roots.tools(r)
        try:
            base_real, base = tools.resolve(path or ".", "dir")
        except ptools.ToolError as e:
            raise tool_error(e)
        if in_git_dir(base):
            raise WorkspaceError("‎.git/‎ لا يُبحث فيه", 403)
        engine = engine or self.engine()
        if engine not in ENGINES or (engine == "rg" and not self.rg_path()):
            raise WorkspaceError("engine: rg (إن كان مثبتاً) أو python")
        opts = {"regex": bool(regex), "case": bool(case), "word": bool(word)}
        t0 = time.time()
        deadline = t0 + TIME_LIMIT
        state = {"timeout": False}
        hits = (self._rg_hits if engine == "rg" else self._py_hits)(tools, base, query, opts, globs, deadline, state)
        files, total, truncated = [], 0, False
        try:
            for rel, line_no, text, ranges in hits:
                if ptools.is_sensitive(rel) or in_git_dir(rel) or not globs.allows(rel):
                    continue                             # الترشيح هنا مرجعي للمحرّكين
                if total >= limit:
                    truncated = True
                    break
                if not files or files[-1]["path"] != rel:
                    files.append({"path": rel, "matches": []})
                files[-1]["matches"].append({"line": line_no, "col": (ranges[0][0] + 1) if ranges else 1, **clip(text, ranges)})
                total += 1
        finally:
            hits.close()
        if context:
            for f in files:
                self._context(os.path.join(tools.root, f["path"]), f["matches"], context)
        out = {"root": r["root"], "engine": engine, "query": query, **opts, "files": files, "total": total, "files_count": len(files),
               "truncated": truncated or state["timeout"], "elapsed_ms": int((time.time() - t0) * 1000)}
        if out["truncated"]:
            out["reason"] = "timeout" if state["timeout"] and not truncated else "limit"
        return out

    # ── السياق (مشترك) ───────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _context(real: str, matches: list, n: int) -> None:
        try:
            with open(real, "rb") as fh:
                lines = fh.read(MAX_FILE_BYTES).decode("utf-8", "replace").splitlines()
        except OSError:
            return
        for m in matches:
            i = m["line"] - 1
            m["before"] = [{"line": k + 1, "text": lines[k][:MAX_LINE]} for k in range(max(0, i - n), min(i, len(lines)))]
            m["after"] = [{"line": k + 1, "text": lines[k][:MAX_LINE]} for k in range(i + 1, min(len(lines), i + 1 + n))]

    # ── المحرّك القياسي ──────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _pattern(query: str, opts: dict) -> re.Pattern:
        src = query if opts["regex"] else re.escape(query)
        if opts["word"]:
            src = r"\b(?:" + src + r")\b"
        try:
            return re.compile(src, 0 if opts["case"] else re.IGNORECASE)
        except re.error as e:
            raise WorkspaceError(f"تعبير نمطي غير صالح: {e}")

    @staticmethod
    def _git_files(tools) -> Optional[list]:
        """ملفات المستودع غير المتجاهَلة (متتبَّعة وغير متتبَّعة) بمطابقة Git نفسها؛ None خارج مستودع أو عند التعذّر."""
        if not os.path.exists(os.path.join(tools.root, ".git")):
            return None
        try:
            git, groot = tools.git_cmd()
            base = [git, "-C", groot, "-c", "core.quotepath=off", "ls-files", "-z", "--exclude-standard"]
            kw = {"capture_output": True, "timeout": LIST_TIMEOUT, "env": ptools._git_env(), "stdin": subprocess.DEVNULL}
            listed = subprocess.run(base + ["-c", "-o"], **kw)
            if listed.returncode != 0:
                return None
            dropped = subprocess.run(base + ["-c", "-i"], **kw)        # متتبَّع لكنه مطابق لقاعدة تجاهل: ‎rg‎ يتخطاه أيضاً
            skip = set(dropped.stdout.decode("utf-8", "replace").split("\0")) if dropped.returncode == 0 else set()
            return sorted({x for x in listed.stdout.decode("utf-8", "replace").split("\0") if x and x not in skip})
        except (ptools.ToolError, OSError, subprocess.SubprocessError):
            return None

    @staticmethod
    def _walk_files(root: str) -> Iterator[str]:
        for base, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in ptools.NOISY_DIRS and not os.path.islink(os.path.join(base, d)))
            sub = os.path.relpath(base, root).replace(os.sep, "/")
            for n in sorted(names):
                yield n if sub == "." else f"{sub}/{n}"

    def _py_hits(self, tools, base: str, query: str, opts: dict, globs: Globs, deadline: float, state: dict):
        rx = self._pattern(query, opts)
        listed = self._git_files(tools)
        rels = listed if listed is not None else sorted(self._walk_files(tools.root))
        prefix = "" if base == "." else base + "/"
        for rel in rels:
            if time.time() > deadline:
                state["timeout"] = True
                return
            if (prefix and not rel.startswith(prefix)) or any(p in ptools.NOISY_DIRS for p in rel.split("/")[:-1]):
                continue
            if ptools.is_sensitive(rel) or not globs.allows(rel):
                continue                                 # لا يُفتح أصلاً
            real = os.path.join(tools.root, rel)
            try:
                if os.path.islink(real) or not os.path.isfile(real) or os.path.getsize(real) > MAX_FILE_BYTES:
                    continue
                with open(real, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            if b"\x00" in data[:8192]:
                continue
            for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
                ranges = [[m.start(), m.end()] for m in rx.finditer(line) if m.end() > m.start()]
                if ranges:
                    yield rel, i, line, ranges

    # ── محرّك ripgrep ────────────────────────────────────────────────────────────────────────────────
    def rg_argv(self, tools, base: str, query: str, opts: dict, globs: Globs) -> list:
        argv = [self.rg_path(), "--json", "--no-config", "--no-messages", "--hidden", "--no-ignore-dot", "--sort", "path", "--max-filesize", str(MAX_FILE_BYTES)]
        if not os.path.exists(os.path.join(tools.root, ".git")):
            argv.append("--no-ignore")                   # خارج مستودع: لا قواعد تجاهل (كما في البديل)، ومجلدات الضجيج تُستثنى أدناه
        argv.append("-s" if opts["case"] else "-i")
        if not opts["regex"]:
            argv.append("-F")
        if opts["word"]:
            argv.append("-w")
        for d in sorted(ptools.NOISY_DIRS):
            argv += ["-g", f"!**/{d}/**"]
        for name in (".env",) + tuple(ptools.SENSITIVE_NAMES):       # ما لا لبس فيه يُستثنى قبل القراءة؛ والبقية تُرشَّح بعدها
            argv += ["-g", "!" + name]
        argv += globs.rg_args()
        return argv + ["-e", query, "--", "./" if base == "." else "./" + base]

    def _rg_hits(self, tools, base: str, query: str, opts: dict, globs: Globs, deadline: float, state: dict):
        argv = self.rg_argv(tools, base, query, opts, globs)
        try:
            proc = subprocess.Popen(argv, cwd=tools.root, env=ptools._git_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, start_new_session=True, close_fds=True)
        except OSError as e:
            raise WorkspaceError(f"تعذّر تشغيل rg ({e.strerror or e})", 409)
        finished = False
        try:
            for raw in proc.stdout:
                if time.time() > deadline:
                    state["timeout"] = True
                    return
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if msg.get("type") != "match":
                    continue
                d = msg["data"]
                rel = (d.get("path") or {}).get("text")
                raw_line = (d.get("lines") or {}).get("text")
                if rel is None or raw_line is None:      # مسار أو سطر ليس UTF-8 (يأتي bytes مرمّزاً): يُتخطى
                    continue
                rel = rel[2:] if rel.startswith("./") else rel
                data = raw_line.encode("utf-8")
                line = raw_line.rstrip("\r\n")
                ranges = []
                for sm in d.get("submatches") or []:     # إزاحات ‎rg‎ بالبايت ⇒ بالمحرف
                    a, b = len(data[:sm["start"]].decode("utf-8", "replace")), len(data[:sm["end"]].decode("utf-8", "replace"))
                    if b > a and a < len(line):
                        ranges.append([a, min(b, len(line))])
                if ranges:
                    yield rel, int(d.get("line_number") or 0), line, ranges
            finished = True
        finally:
            if proc.poll() is None:
                ptools._killpg(proc)
            proc.stdout.close()
            err = proc.stderr.read().decode("utf-8", "replace").strip() if finished else ""
            proc.stderr.close()
            proc.wait()
        if finished and proc.returncode not in (0, 1):   # 1 = لا نتائج
            if "regex parse error" in err or "error parsing" in err.lower():
                raise WorkspaceError("تعبير نمطي غير صالح: " + err.splitlines()[-1][:300])
            raise WorkspaceError("rg: " + (err[-600:] or f"انتهى بالرمز {proc.returncode}"), 409)
