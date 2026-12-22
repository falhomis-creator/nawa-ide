"""خريطة المستودع الخفيفة (Repo Map): فهرس ملفات ورموز لجذر مشروع، بالمكتبة القياسية وحدها — المواصفة 003 (الركيزة 1).

  • المشي: ‎os.scandir‎ بلا تتبع روابط رمزية؛ مجلدات التخطي والمجلدات الحساسة لا تُفتح؛ كل ملف يمر على ‎is_sensitive‎؛
    و ‎.gitignore‎ في الجذر وفي كل مجلد فرعي يُطبَّق على ما تحته (تعليقات، نفي، مجلد فقط، مثبّت، ‎**‎).
  • الرموز: بايثون بـ ‎ast‎ (مع سقوط نمطي عند خطأ الصياغة)، و JS/TS وملفات الإعداد والوثائق بتعابير نمطية سطرية.
  • الكاش: في الذاكرة لكل جذر؛ الملف يُعاد تحليله فقط إن تغيّر ‎mtime‎ أو حجمه، والمشي يُعاد بعد ‎ttl‎ ثانية.
  • الإخراج: نص ضمن ميزانية محارف صارمة بأعلى مستوى تفصيل يسعه الحد (رموز ← أسماء ← ملفات ← مجلدات).

كل قراءة تبدأ من ‎ProjectTools‎ للجذر: ما هو خارج الجذر أو حساس لا يُسرد ولا يُفتح. ‎tree-sitter‎ وترتيب الرموز بالمراجع في 005.
"""
from __future__ import annotations

import ast
import json
import os
import re
import threading
import time
from typing import Optional

import project_tools as ptools

SKIP_DIRS = set(ptools.NOISY_DIRS) | {"build", "target", "vendor", "site-packages", "coverage", "backups", ".idea", ".vscode",
                                      ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", ".tox", ".turbo", ".parcel-cache"}
MAX_FILES = 5000
MAX_DEPTH = 12
MAX_PARSE_BYTES = 512 * 1024
MAX_JSON_BYTES = 256 * 1024
MAX_SYMBOLS = 150               # لكل ملف
SIG_MAX = 90
BUDGET_DEFAULT = 12000
BUDGET_MIN, BUDGET_MAX = 500, 200000
TTL_S = 15.0
LEVELS = ("رموز بتواقيعها", "أسماء الرموز", "الملفات", "المجلدات")
JS_EXT = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")


# ── ‎.gitignore‎ ─────────────────────────────────────────────────────────────────────────────────────────────
def _glob_rx(pat: str, anchored: bool) -> re.Pattern:
    """نمط ‎.gitignore‎ ⇒ تعبير يطابق المسار النسبي إلى مجلد الملف. غير المثبّت يطابق الاسم على أي عمق."""
    out, i = [], 0
    while i < len(pat):
        c = pat[i]
        if c == "*":
            if pat[i:i + 2] == "**":
                if pat[i + 2:i + 3] == "/":             # ‎**/‎ = صفر مجلدات أو أكثر
                    out.append("(?:.*/)?")
                    i += 3
                    continue
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pat.find("]", i + 2)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = pat[i + 1:j]
                out.append("[" + ("^" + body[1:] if body[:1] in "!^" else body).replace("\\", "\\\\") + "]")
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile(("" if anchored else "(?:.*/)?") + "".join(out) + r"\Z")


class Ignore:
    """قواعد ملف ‎.gitignore‎ واحد؛ ‎base‎ مجلده نسبةً إلى الجذر ("" للجذر)."""

    def __init__(self, base: str, text: str):
        self.base = base
        self.rules: list = []           # (تعبير، نفي؟، مجلد فقط؟)
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            neg = line.startswith("!")
            line = line[1:] if neg or line.startswith("\\") else line
            dir_only = line.endswith("/")
            line = line.rstrip("/")
            if not line:
                continue
            try:
                self.rules.append((_glob_rx(line.lstrip("/"), "/" in line), neg, dir_only))
            except re.error:
                continue

    def verdict(self, rel: str, is_dir: bool) -> Optional[bool]:
        """True متجاهَل · False أُعيد بنفي · None لا قاعدة تخصّه. آخر قاعدة مطابقة تحسم."""
        if self.base:
            if not rel.startswith(self.base + "/"):
                return None
            rel = rel[len(self.base) + 1:]
        out = None
        for rx, neg, dir_only in self.rules:
            if (is_dir or not dir_only) and rx.match(rel):
                out = not neg
        return out


def ignored(stack: list, rel: str, is_dir: bool) -> bool:
    """الملفات الأعمق تغلب الأعلى (كما في git)."""
    out = False
    for ig in stack:
        v = ig.verdict(rel, is_dir)
        if v is not None:
            out = v
    return out


# ── مستخرجات الرموز ⇒ ‎[{kind, name, line, sig, depth}]‎ ─────────────────────────────────────────────────────
def _sym(kind: str, name: str, line: int, sig: str = "", depth: int = 0) -> dict:
    sig = re.sub(r"\s+", " ", sig or "")
    return {"kind": kind, "name": str(name)[:120], "line": int(line), "sig": sig if len(sig) <= SIG_MAX else sig[:SIG_MAX - 1] + "…",
            "depth": depth}


def _lines(text: str, rules: list, cap: int = MAX_SYMBOLS) -> list:
    """قواعد سطرية ‎(تعبير، النوع أو None = المجموعة 1، رقم مجموعة الاسم، رقم مجموعة التوقيع)‎."""
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        if len(line) > 400:
            continue
        for rx, kind, g_name, g_sig in rules:
            m = rx.match(line)
            if m:
                out.append(_sym(kind or m.group(1), m.group(g_name), n, (m.group(g_sig) or "") if g_sig else ""))
                break
        if len(out) >= cap:
            break
    return out


PY_FALLBACK = [(re.compile(r"^(class|def)\s+([A-Za-z_]\w*)\s*(\([^)]*\)?)?"), None, 2, 3),
               (re.compile(r"^async\s+(def)\s+([A-Za-z_]\w*)\s*(\([^)]*\)?)?"), None, 2, 3)]
_ID = r"([A-Za-z_$][\w$]*)"
JS_RULES = [
    (re.compile(r"^\s{0,2}(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*" + _ID + r"\s*(\([^)]*\)?)?"), "function", 1, 2),
    (re.compile(r"^\s{0,2}(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+" + _ID), "class", 1, 0),
    (re.compile(r"^\s{0,2}(?:export\s+)?(?:const|let|var)\s+" + _ID +
                r"\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b|(\([^)]*\))\s*(?::[^=]+)?=>|[A-Za-z_$][\w$]*\s*=>)"), "function", 1, 2),
    (re.compile(r"^(?:export\s+)?(?:declare\s+)?(interface|type|enum)\s+" + _ID), None, 2, 0),
]
SECTION_RULES = [(re.compile(r"^\[{1,2}\s*([^\]\n]+?)\s*\]{1,2}\s*(?:[#;].*)?$"), "section", 1, 0)]
YAML_RULES = [(re.compile(r"^([A-Za-z_][\w.-]*)\s*:(?:\s|$)"), "key", 1, 0)]
SH_RULES = [(re.compile(r"^(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)"), "function", 1, 0),
            (re.compile(r"^function\s+([A-Za-z_][\w-]*)\b"), "function", 1, 0)]


def _py_sig(node) -> str:
    try:
        return "(" + ast.unparse(node.args) + ")"
    except Exception:           # noqa: BLE001 — توقيع غريب لا يُسقط الفهرسة
        return "(…)"


def py_symbols(text: str) -> list:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return _lines(text, PY_FALLBACK)
    out = []
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    for n in tree.body:
        if isinstance(n, funcs):
            out.append(_sym("def", n.name, n.lineno, _py_sig(n)))
        elif isinstance(n, ast.ClassDef):
            try:
                bases = ", ".join(ast.unparse(b) for b in n.bases)
            except Exception:       # noqa: BLE001
                bases = ""
            out.append(_sym("class", n.name, n.lineno, f"({bases})" if bases else ""))
            out += [_sym("def", m.name, m.lineno, _py_sig(m), 1) for m in n.body if isinstance(m, funcs)]
        elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and \
                re.fullmatch(r"[A-Z][A-Z0-9_]+", n.targets[0].id):
            out.append(_sym("const", n.targets[0].id, n.lineno))
    return out[:MAX_SYMBOLS]


def json_symbols(text: str, name: str) -> list:
    if len(text) > MAX_JSON_BYTES:
        return []
    try:
        d = json.loads(text)
    except ValueError:
        return []
    if not isinstance(d, dict):
        return []
    out = [_sym("key", k, 1) for k in list(d)[:20]]
    if name == "package.json" and isinstance(d.get("scripts"), dict):
        out += [_sym("script", k, 1, depth=1) for k in list(d["scripts"])[:30]]
    return out


def md_symbols(text: str) -> list:
    out, fenced = [], False
    for n, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            m = re.match(r"^(#{1,2})\s+(.+?)\s*#*\s*$", line)
            if m:
                out.append(_sym("heading", m.group(2), n, depth=len(m.group(1)) - 1))
                if len(out) >= 30:
                    break
    return out


def symbols_of(rel: str, text: str) -> list:
    name = rel.rsplit("/", 1)[-1].lower()
    ext = os.path.splitext(name)[1]
    if ext in (".py", ".pyi"):
        return py_symbols(text)
    if ext in JS_EXT:
        return _lines(text, JS_RULES)
    if ext == ".json":
        return json_symbols(text, name)
    if ext in (".toml", ".ini", ".cfg"):
        return _lines(text, SECTION_RULES, 40)
    if ext in (".yml", ".yaml"):
        return _lines(text, YAML_RULES, 40)
    if ext in (".md", ".markdown"):
        return md_symbols(text)
    if ext in (".sh", ".bash", ".zsh"):
        return _lines(text, SH_RULES)
    return []


PARSED_EXT = (".py", ".pyi", ".json", ".toml", ".ini", ".cfg", ".yml", ".yaml", ".md", ".markdown", ".sh", ".bash", ".zsh") + JS_EXT


# ── الفهرس والكاش ───────────────────────────────────────────────────────────────────────────────────────────
class RepoMap:
    def __init__(self, max_roots: int = 8, ttl: float = TTL_S):
        self.max_roots, self.ttl = max_roots, ttl
        self.cache: dict = {}           # الجذر الحقيقي ⇒ {"at", "files": {rel: entry}, "truncated"}
        self.lock = threading.Lock()
        self.parsed = 0                 # كم ملفاً حُلِّل فعلاً (للاختبار: الكاش يعمل)

    def index(self, tools, refresh: bool = False) -> dict:
        """⇒ {"root", "files": {rel: {path, size, mtime, lines, symbols}}, "truncated"} — مرتبة بالمسار."""
        with self.lock:
            hit = self.cache.get(tools.root)
            if hit is not None and not refresh and time.monotonic() - hit["at"] < self.ttl:
                return hit
            old = hit["files"] if hit else {}
            files, truncated = self._walk(tools, old)
            out = {"root": tools.root, "files": files, "truncated": truncated, "at": time.monotonic()}
            self.cache.pop(tools.root, None)
            self.cache[tools.root] = out
            while len(self.cache) > self.max_roots:
                self.cache.pop(next(iter(self.cache)))
            return out

    def _entry(self, real: str, rel: str, st, old: dict) -> dict:
        prev = old.get(rel)
        if prev is not None and prev["mtime"] == st.st_mtime_ns and prev["size"] == st.st_size:
            return prev
        e = {"path": rel, "size": st.st_size, "mtime": st.st_mtime_ns, "lines": None, "symbols": []}
        if rel.lower().endswith(PARSED_EXT) and st.st_size <= MAX_PARSE_BYTES:
            try:
                with open(real, "rb") as fh:
                    raw = fh.read(MAX_PARSE_BYTES + 1)
            except OSError:
                return e
            if b"\x00" not in raw[:8192]:
                text = raw.decode("utf-8", "replace")
                e["lines"] = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
                e["symbols"] = symbols_of(rel, text)
                self.parsed += 1
        return e

    def _walk(self, tools, old: dict) -> tuple:
        files: dict = {}
        truncated = False

        def read_ignore(d: str, base: str) -> Optional[Ignore]:
            try:
                with open(os.path.join(d, ".gitignore"), encoding="utf-8", errors="replace") as fh:
                    ig = Ignore(base, fh.read(200000))
                return ig if ig.rules else None
            except OSError:
                return None

        def walk(d: str, base: str, depth: int, stack: list) -> None:
            nonlocal truncated
            ig = read_ignore(d, base)
            stack = stack + [ig] if ig else stack
            try:
                entries = sorted(os.scandir(d), key=lambda x: x.name)
            except OSError:
                return
            dirs = []
            for x in entries:
                if truncated or tools.cancel():
                    return
                rel = f"{base}/{x.name}" if base else x.name
                if x.is_symlink():                      # لا رابط رمزي: قد يخرج من الجذر أو يشير إلى حساس
                    continue
                if x.is_dir(follow_symlinks=False):
                    if x.name in SKIP_DIRS or x.name.lower() in ptools.SENSITIVE_DIRS or ignored(stack, rel, True):
                        continue
                    dirs.append((x.path, rel))
                elif x.is_file(follow_symlinks=False):
                    if ptools.is_sensitive(rel) or ignored(stack, rel, False):
                        continue
                    if len(files) >= MAX_FILES:
                        truncated = True
                        return
                    try:
                        files[rel] = self._entry(x.path, rel, x.stat(follow_symlinks=False), old)
                    except OSError:
                        continue
            if depth < MAX_DEPTH:
                for path, rel in dirs:
                    walk(path, rel, depth + 1, stack)
        walk(tools.root, "", 1, [])
        return dict(sorted(files.items())), truncated

    # ── الإخراج ─────────────────────────────────────────────────────────────────────────────────────
    def scope(self, tools, path: str = ".") -> tuple:
        """⇒ (الفهرس، المسار النسبي للنطاق أو ""، ملفات النطاق). المسار يمر على فحوص الجذر والملفات الحساسة."""
        idx = self.index(tools)
        real, rel = tools.resolve(path or ".")
        if rel == ".":
            return idx, "", list(idx["files"].values())
        if os.path.isdir(real):
            return idx, rel, [f for p, f in idx["files"].items() if p.startswith(rel + "/")]
        f = idx["files"].get(rel)
        if f is None:
            raise ptools.ToolError(f"ليس في خريطة المستودع (غير موجود أو متجاهَل): {path}")
        return idx, rel, [f]

    def render(self, tools, path: str = ".", budget: int = BUDGET_DEFAULT) -> dict:
        """⇒ {text, chars, tokens_est, files, symbols, level, truncated}. ‎len(text) ≤ budget‎ دائماً."""
        budget = max(BUDGET_MIN, min(BUDGET_MAX, int(budget or BUDGET_DEFAULT)))
        idx, rel, files = self.scope(tools, path)
        n_sym = sum(len(f["symbols"]) for f in files)
        label = os.path.basename(tools.root) + ("/" + rel if rel else "")
        note = " · اكتمل عند سقف %d ملف" % MAX_FILES if idx["truncated"] else ""
        text, level, cut = "", 0, False
        for level in range(len(LEVELS)):
            head = f"# خريطة المستودع — {label} · {len(files)} ملفاً · {n_sym} رمزاً · التفصيل: {LEVELS[level]}{note}"
            if level:
                head += "\n(اختُصرت لتسعها الميزانية؛ للتفصيل ضيّق النطاق بمسار: ‎@map:<مجلد>‎)"
            text = head + "\n" + "\n".join(_body(files, level))
            if len(text) <= budget:
                break
        else:
            mark = "\n[… اقتُطعت الخريطة عند الميزانية؛ ضيّق النطاق بمسار]"
            text, cut = text[:max(0, budget - len(mark))].rstrip() + mark, True
        text = text[:budget]
        return {"text": text, "chars": len(text), "tokens_est": len(text) // 4, "files": len(files), "symbols": n_sym, "level": level,
                "truncated": cut or level > 0 or idx["truncated"], "path": rel or "."}

    def suggest(self, tools, q: str = "", kind: str = "file", limit: int = 30) -> list:
        """مسارات للإكمال التلقائي (ملفات أو مجلدات): كل كلمات البحث في المسار، والأقرب لبداية الاسم والأقصر أولاً."""
        paths = list(self.index(tools)["files"])
        if kind == "folder":
            paths = sorted({p.rsplit("/", i)[0] for p in paths for i in range(1, p.count("/") + 1)})
        terms = [t for t in str(q or "").replace("\\", "/").casefold().split() if t]
        out = []
        for p in paths:
            low = p.casefold()
            if not all(t in low for t in terms):
                continue
            base = low.rsplit("/", 1)[-1]
            first = terms[0] if terms else ""
            out.append((not base.startswith(first), first not in base, p.count("/"), len(p), p))
        return [t[-1] for t in sorted(out)[:max(1, min(100, int(limit or 30)))]]


def _symbol_line(s: dict) -> str:
    pad = "  " * (s["depth"] + 1)
    kind = s["kind"]
    if kind == "heading":
        return f"{pad}# {s['name']}  :{s['line']}"
    if kind == "section":
        return f"{pad}[{s['name']}]  :{s['line']}"
    if kind in ("key", "const"):
        return f"{pad}{s['name']}" + (f"  :{s['line']}" if kind == "const" else "")
    return f"{pad}{kind} {s['name']}{s['sig']}  :{s['line']}"


def _body(files: list, level: int) -> list:
    if level == 0:
        out = []
        for f in files:
            out.append(f["path"] + (f" ({f['lines']}L)" if f["lines"] else ""))
            out += [_symbol_line(s) for s in f["symbols"]]
        return out
    if level == 1:
        out = []
        for f in files:
            names = ", ".join(s["name"] for s in f["symbols"] if s["depth"] == 0 and s["kind"] not in ("const", "key"))
            out.append(f["path"] + (": " + (names if len(names) <= 160 else names[:159] + "…") if names else ""))
        return out
    dirs: dict = {}
    for f in files:
        d, _, name = f["path"].rpartition("/")
        dirs.setdefault(d, []).append(name)
    if level == 2:
        return [(d + "/" if d else "./") + " — " + ", ".join(names) for d, names in dirs.items()]
    return [(d + "/" if d else "./") + f" ({len(names)} ملفاً)" for d, names in dirs.items()]


DEFAULT = RepoMap()             # كاش واحد للعملية: المسارات ومحرك الإشارات يشتركان فيه
