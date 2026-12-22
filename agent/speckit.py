"""Spec-Kit داخل Nawa IDE — قراءة فقط: اكتشاف مجلدات ‎specs/‎ في المشاريع المسموحة، وتحليل ‎spec.md‎ و ‎plan.md‎ و ‎tasks.md‎.

الصيغ المدعومة في ‎tasks.md‎:
  • العربية (Sharwa / handoff): ‎## المهمة N — عنوان‎ أو ‎## المهمة N: عنوان‎، والفرعية ‎## المهمة 16-ب‎ مهمة مستقلة مفتاحها ‎16-ب‎.
  • الإنجليزية (Spec-Kit القياسي): ‎## Task N‎ و ‎## Phase N: …‎.
  • عام: أي قسم ‎##‎ آخر فيه checkboxes يُعرض قسمَ مهام.
  البنود ‎- [ ] T001 [P] [US1] نص‎ في أول السطر فقط (المزاح ملاحظة، كما في محلّل handoff).

التطابق مع ‎bin/handoff_tool.py::tasks_progress_parse‎: لكل رأس عربي برقم غير مكرر، البنود (المعرّف، الحالة، النص) وعددها
والعنوان مطابقة، وعدد المهام = عدد الرؤوس العربية. (الفرق الوحيد المقصود: العنوان بعد ‎N:‎ يُعرض بلا النقطتين، والنص لا يُقصّ.)

الحدود: لا يُقبل مسار حر — الجذر يجب أن يكون مشروعاً مسجلاً أو مجلداً محفوظاً، وكل قراءة تمر على ‎ProjectTools.resolve‎.
لا شيء هنا يكتب على القرص، ولا يقرأ ‎HANDOFF.md‎ ولا ‎.claude/‎.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Callable, Optional

import project_tools as ptools

DOCS = ("spec", "plan", "tasks")
SPEC_ID_RE = re.compile(r"^[0-9]{3}-[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
MAX_DEPTH = 3                   # ‎specs/‎ في الجذر وحتى 3 مستويات تحته (مثل ‎apps/sharwa-front/specs‎)
MAX_DIRS = 2500                 # أقصى مجلدات تُفتح في جذر واحد
HEAD_BYTES = 4096               # ما يُقرأ من الوثيقة لاستخراج عنوانها في قائمة المواصفات
MAX_CONTAINERS = 20
MAX_SPECS = 400
MAX_DOC_BYTES = 2 * 1024 * 1024
SKIP_DIRS = {"node_modules", "venv", "dist", "build", "target", "vendor", "__pycache__", "site-packages", "coverage", "backups"}

# ‎TASK_HEAD_RE‎ و ‎ITEM_RE‎ و ‎ITEM_ID_RE‎ مطابقة لما في bin/handoff_tool.py (التطابق مثبت باختبار)
AR_HEAD_RE = re.compile(r"^##\s+المهمة\s+([0-9]+)(?![0-9])(.*)$")
AR_SUFFIX_RE = re.compile(r"^-([^\W\d_]|[0-9]{1,2})(?=\s|[:：—–]|$)")       # ‎16-ب‎ / ‎16-b‎ / ‎16-2‎
EN_HEAD_RE = re.compile(r"^##\s+(Task|Phase)\s+([0-9]+(?:\.[0-9]+)*)(?![0-9])(.*)$", re.I)
ITEM_RE = re.compile(r"^- \[( |x|X)\](.*)$")
ITEM_ID_RE = re.compile(r"^\s*(T[0-9]+)(?![0-9A-Za-z])")
MARKERS_RE = re.compile(r"^\s*((?:\[[A-Za-z0-9_.-]{1,16}\]\s*)+)")
VERIFY_RE = re.compile(r"^\W*(التحقق|Verify|Verification)\W*[:：]", re.I)
FILES_RE = re.compile(r"^\W*(الملفات|Files)\W*[:：]", re.I)
CODE_RE = re.compile(r"`([^`\n]+)`")
BULLET_RE = re.compile(r"^\s*[-*]\s+(?!\[[ xX]\])")
PATH_RE = re.compile(r"^[\w./@*-]+$")


class SpecKitError(Exception):
    """خطأ يُعرض للمستخدم (HTTP 400/404/409)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decode(data: bytes) -> str:
    """قراءة متسامحة: UTF-8 (مع BOM أو بدونه)، والبايتات غير الصالحة تُستبدل ولا تُسقط القراءة."""
    return data.decode("utf-8-sig", "replace")


# ── محلّل tasks.md (خالص: نص ⇒ بنية) ───────────────────────────────────────────────────────────────────────
def _title(rest: str) -> str:
    """العنوان كما يستخرجه handoff: ما بعد أول شرطة طويلة، بمسافات مفردة. وبعد ‎N:‎ يُحذف الفاصل."""
    title = rest.strip()
    for dash in ("—", "–"):
        if dash in title:
            title = title.split(dash, 1)[1]
            break
    return " ".join(title.split()).strip(" -").lstrip(":： ").strip()


def _en_title(rest: str) -> str:
    return " ".join(re.sub(r"^\s*[:：—–-]+", "", rest).split())


def _codes(line: str) -> list:
    return [c.strip() for c in CODE_RE.findall(line) if c.strip()]


def _labelled(lines: list, start: int, end: int, label: re.Pattern) -> list:
    """ما بين علامتي ` في سطر العنوان (‎**التحقق:**‎ / ‎**الملفات:**‎) وفي النقاط العادية التي تليه مباشرة.
    سطر فارغ واحد مسموح بين عنوان بلا أوامر وأول نقطة فقط: نقاط الملاحظات بعد ذلك لا تُحسب (أوامر التحقق تُنفَّذ لاحقاً)."""
    out: list = []
    for i in range(start, end):
        if not label.match(lines[i]):
            continue
        own = _codes(lines[i])
        out += own
        j = i + 1
        if not own and j < end and not lines[j].strip():
            j += 1
        while j < end and BULLET_RE.match(lines[j]):
            out += _codes(lines[j])
            j += 1
    seen: set = set()
    return [c for c in out if not (c in seen or seen.add(c))]


def _paths(codes: list) -> list:
    return [c for c in codes if PATH_RE.match(c) and ("/" in c or re.search(r"\.[A-Za-z0-9]{1,8}$", c))]


def parse_tasks(text: str) -> dict:
    """نص tasks.md ⇒ {"tasks": [...], "warnings": [...], "progress": {...}, "next": مفتاح أول مهمة فيها بند غير منجز أو None}.
    أرقام الأسطر تبدأ من 1 وتطابق الملف (CRLF يُعامل سطراً واحداً)."""
    lines = text.replace("\r\n", "\n").split("\n")
    heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    tasks: list = []
    for n, start in enumerate(heads):
        end = heads[n + 1] if n + 1 < len(heads) else len(lines)
        ln = lines[start]
        ar, en = AR_HEAD_RE.match(ln), EN_HEAD_RE.match(ln)
        if ar:
            number, rest = int(ar.group(1)), ar.group(2)
            sfx = AR_SUFFIX_RE.match(rest)
            suffix = sfx.group(1) if sfx else ""
            head = {"kind": "task", "lang": "ar", "number": number, "suffix": suffix,
                    "key": f"{number}-{suffix}" if suffix else str(number), "title": _title(rest[sfx.end():] if sfx else rest)}
        elif en:
            kind, num = en.group(1).lower(), en.group(2)
            head = {"kind": kind, "lang": "en", "number": int(num.split(".")[0]), "suffix": num.partition(".")[2],
                    "key": f"{kind}-{num}", "title": _en_title(en.group(3))}
        else:
            head = {"kind": "section", "lang": "", "number": None, "suffix": "", "key": f"L{start + 1}", "title": ln[3:].strip()}
        items = []
        for i in range(start + 1, end):
            m = ITEM_RE.match(lines[i])                 # أول السطر فقط
            if not m:
                continue
            body = m.group(2).strip()
            idm = ITEM_ID_RE.match(body)
            txt = body[idm.end():].strip() if idm else body
            mk = MARKERS_RE.match(txt)
            items.append({"id": idm.group(1) if idm else None, "ref": idm.group(1) if idm else f"L{i + 1}", "text": txt,
                          "done": m.group(1) in ("x", "X"), "line": i + 1,
                          "markers": re.findall(r"\[([^\]]+)\]", mk.group(1)) if mk else []})
        if head["kind"] == "section" and not items:
            continue                                    # قسم عادي بلا checkboxes: ليس قسم مهام
        tasks.append({**head, "line": start + 1, "end_line": end, "items": items, "done": sum(1 for x in items if x["done"]),
                      "total": len(items), "verify": _labelled(lines, start + 1, end, VERIFY_RE),
                      "files": _paths(_labelled(lines, start + 1, end, FILES_RE)), "duplicate": False})
    warnings: list = []
    by_key: dict = {}
    for t in tasks:
        by_key.setdefault(t["key"], []).append(t)
    for key, group in by_key.items():
        if len(group) > 1:
            for t in group:
                t["duplicate"] = True
            warnings.append(f"رأس المهمة «{key}» مكرر في الأسطر {'، '.join(str(t['line']) for t in group)}؛ اختر أحدها بسطره")
    ids: dict = {}
    for t in tasks:
        for it in t["items"]:
            if it["id"]:
                ids.setdefault(it["id"], []).append(it["line"])
    dup = sorted(k for k, v in ids.items() if len(v) > 1)
    if dup:
        warnings.append("معرّفات بنود مكررة: " + "، ".join(dup[:10]))
    real = [t for t in tasks if t["kind"] != "section"]
    if not real:
        warnings.append("لا رؤوس مهام في tasks.md (‎## المهمة N‎ أو ‎## Task N‎ أو ‎## Phase N‎)؛ التشغيل معطَّل")
    todo = next((t for t in (real or tasks) if t["done"] < t["total"]), None)
    return {"tasks": tasks, "warnings": warnings,
            "progress": {"done": sum(t["done"] for t in tasks), "total": sum(t["total"] for t in tasks),
                         "tasks_done": sum(1 for t in real if t["total"] and t["done"] == t["total"]), "tasks_total": len(real)},
            "next": ({"key": todo["key"], "line": todo["line"], "title": todo["title"]} if todo else None)}


def find_task(parsed: dict, task) -> dict:
    """المهمة بمفتاحها (‎3‎، ‎16-ب‎، ‎phase-2‎)، أو بسطر رأسها ‎L120‎ / ‎3@120‎ حين يتكرر المفتاح."""
    ref = str(task if task is not None else "").strip()
    key, _, at = ref.partition("@")
    line = int(at) if at.isdigit() else (int(key[1:]) if re.fullmatch(r"L[0-9]+", key) else None)
    if line is not None:
        hit = [t for t in parsed["tasks"] if t["line"] == line and (not at or t["key"] == key)]
    else:
        hit = [t for t in parsed["tasks"] if t["key"] == key]
    if not hit:
        raise SpecKitError(f"لا مهمة «{ref}» في tasks.md", 404)
    if len(hit) > 1:
        raise SpecKitError(f"رأس المهمة «{key}» مكرر؛ اختر أحدها بسطره (مثل ‎{key}@{hit[0]['line']}‎)", 409)
    return hit[0]


def section(text: str, names: tuple, level: str = "## ") -> str:
    """أول قسم عنوانه يحوي أحد الأسماء ⇒ نصه حتى العنوان التالي من المستوى نفسه (فارغ إن لم يوجد)."""
    lines = text.replace("\r\n", "\n").split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith(level) and any(n.lower() in ln.lower() for n in names):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith(level) or lines[j].startswith("# ")), len(lines))
            return "\n".join(lines[i:end]).strip()
    return ""


# ── الجذور والاكتشاف والقراءة ───────────────────────────────────────────────────────────────────────────────
class SpecKit:
    """roots(): قائمة ‎[{"root", "label", "source"}]‎ من المشاريع المسجلة والمجلدات المحفوظة (تُقرأ عند كل طلب).
    loop_running(root): هل تعمل حلقة handoff على الجذر الآن (قراءة فقط؛ يحدد إتاحة التشغيل والتعليم والتحقق)."""

    def __init__(self, roots: Callable[[], list], loop_running: Callable[[str], bool] = lambda root: False):
        self._roots, self._loop_running = roots, loop_running

    # ── الجذور ──────────────────────────────────────────────────────────────────────────────────────
    def allowed(self) -> list:
        out, seen = [], set()
        for r in self._roots() or []:
            raw = str((r or {}).get("root") or "").strip()
            if not raw or "\x00" in raw:
                continue
            real = os.path.realpath(ptools.local_path(raw))
            if real in seen or real == "/":
                continue
            seen.add(real)
            out.append({"root": raw, "real": real, "label": str(r.get("label") or os.path.basename(real) or raw), "source": r.get("source") or "folder"})
        return out

    def root(self, root) -> dict:
        """الجذر المطلوب يجب أن يكون أحد الجذور المسموحة (بمساره الحقيقي). غير ذلك ⇒ رفض بلا أي قراءة."""
        raw = str(root or "").strip()
        if not raw or "\x00" in raw:
            raise SpecKitError("root مطلوب")
        real = os.path.realpath(ptools.local_path(raw))
        for r in self.allowed():
            if r["real"] == real:
                if not os.path.isdir(real):
                    raise SpecKitError(f"مجلد المشروع غير موجود: {r['root']}", 404)
                return r
        raise SpecKitError("المجلد ليس مشروعاً مسجلاً ولا مجلداً محفوظاً", 404)

    def loop_running(self, real: str) -> bool:
        try:
            return bool(self._loop_running(real))
        except Exception:        # noqa: BLE001 — فحص قراءة فقط؛ تعذّره لا يُسقط اللوحة
            return False

    def roots(self) -> dict:
        out = []
        for r in self.allowed():
            exists = os.path.isdir(r["real"])
            out.append({"root": r["root"], "label": r["label"], "source": r["source"], "exists": exists,
                        "has_specs": bool(exists and self.containers(r["real"])),
                        "handoff_running": bool(exists and self.loop_running(r["real"]))})
        return {"roots": out}

    # ── الاكتشاف ────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def containers(real: str) -> list:
        """مجلدات ‎specs/‎ (نسبية إلى الجذر) في الجذر وحتى MAX_DEPTH مستويات تحته. لا تُتبع الروابط الرمزية."""
        found, budget, level = [], MAX_DIRS, [""]
        for depth in range(MAX_DEPTH + 1):
            nxt: list = []
            for rel in level:
                budget -= 1
                if budget < 0:
                    return found
                try:
                    entries = sorted(os.scandir(os.path.join(real, rel) if rel else real), key=lambda e: e.name)
                except OSError:
                    continue
                for e in entries:
                    if len(found) >= MAX_CONTAINERS:
                        return found
                    try:
                        if not e.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    sub = f"{rel}/{e.name}" if rel else e.name
                    if e.name == "specs":
                        found.append(sub)
                    elif not e.name.startswith(".") and e.name.lower() not in SKIP_DIRS and depth < MAX_DEPTH:
                        nxt.append(sub)
            level = nxt
        return found

    def _tools(self, r: dict):
        try:
            return ptools.ProjectTools(r["real"])
        except ptools.ToolError as e:
            raise SpecKitError(str(e), 404)

    @staticmethod
    def _read(tools, rel: str, limit: int = MAX_DOC_BYTES) -> Optional[tuple]:
        """⇒ (المسار النسبي، البايتات، مقتطع؟، mtime) أو None إن لم يوجد الملف أو حُجب. كل قراءة عبر ProjectTools.resolve
        (داخل الجذر بعد حل الروابط، وليس ملفاً حساساً)."""
        try:
            real, rel = tools.resolve(rel, "file")
            with open(real, "rb") as fh:
                data = fh.read(limit + 1)
            return rel, data[:limit], len(data) > limit, os.path.getmtime(real)
        except (ptools.ToolError, OSError):
            return None

    def spec_dir(self, r: dict, spec) -> str:
        """اسم المواصفة (‎002-x‎) أو مسارها النسبي (‎apps/web/specs/002-x‎) ⇒ مسارها النسبي المؤكد. لا ‎..‎ ولا مسار مطلق."""
        raw = str(spec or "").strip().replace("\\", "/")
        s = raw.strip("/")
        parts = s.split("/") if s else []
        if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw) or not parts or any(p in ("", ".", "..") or p.startswith(".") for p in parts) or not SPEC_ID_RE.match(parts[-1]) or "\x00" in s:
            raise SpecKitError("اسم المواصفة غير صالح")
        if len(parts) == 1:
            conts = self.containers(r["real"])
            hits = [f"{c}/{s}" for c in conts if os.path.isdir(os.path.join(r["real"], c, s))]
            if len(hits) > 1:
                raise SpecKitError(f"المواصفة «{s}» موجودة في أكثر من مجلد specs؛ اذكر مسارها ({'، '.join(hits)})", 409)
            if not hits:
                raise SpecKitError(f"المواصفة غير موجودة: {s}", 404)
            s = hits[0]
        elif parts[-2] != "specs" or len(parts) - 2 > MAX_DEPTH or any(p.lower() in SKIP_DIRS for p in parts[:-2]):
            raise SpecKitError(f"المواصفة غير موجودة: {s}", 404)        # المسار الكامل: شروط الاكتشاف نفسها بلا مسح للمجلدات
        try:
            self._tools(r).resolve(s, "dir")
        except ptools.ToolError:
            raise SpecKitError(f"المواصفة غير موجودة: {s}", 404)
        return s

    # ── القراءة ─────────────────────────────────────────────────────────────────────────────────────
    def specs(self, root) -> dict:
        r = self.root(root)
        tools, conts, out = self._tools(r), self.containers(r["real"]), []
        for c in conts:
            try:
                names = sorted(e.name for e in os.scandir(os.path.join(r["real"], c)) if e.is_dir(follow_symlinks=False))
            except OSError:
                continue
            for name in names:
                if not SPEC_ID_RE.match(name) or len(out) >= MAX_SPECS:
                    continue
                d = f"{c}/{name}"
                tasks = self._read(tools, f"{d}/tasks.md")
                docs = {"spec": self._read(tools, f"{d}/spec.md", HEAD_BYTES), "plan": self._read(tools, f"{d}/plan.md", HEAD_BYTES), "tasks": tasks}
                if not any(docs.values()):
                    continue                            # مجلد NNN-slug بلا أي وثيقة ليس مواصفة
                parsed = parse_tasks(decode(tasks[1])) if tasks and not tasks[2] else None
                first = next((decode(docs[n][1][:HEAD_BYTES]) for n in DOCS if docs[n]), "")
                title = next((ln[2:].strip() for ln in first.splitlines() if ln.startswith("# ")), name)
                out.append({"id": name, "title": title[:200], "dir": d, "files": {n: bool(docs[n]) for n in DOCS},
                            "progress": parsed["progress"] if parsed else None, "next": parsed["next"] if parsed else None,
                            "warnings": len(parsed["warnings"]) if parsed else 0})
        return {"root": r["root"], "label": r["label"], "containers": conts, "specs": out,
                "handoff_running": self.loop_running(r["real"])}

    def load_tasks(self, root, spec) -> tuple:
        """⇒ (الجذر، مسار المواصفة، مسار tasks.md النسبي، بايتاته، التحليل). يرفع 404 إن لم يوجد tasks.md."""
        r = self.root(root)
        d = self.spec_dir(r, spec)
        got = self._read(self._tools(r), f"{d}/tasks.md")
        if got is None:
            raise SpecKitError(f"لا يوجد tasks.md في المواصفة {d}", 404)
        if got[2]:
            raise SpecKitError(f"tasks.md أكبر من {MAX_DOC_BYTES // 1024 // 1024}MB", 409)
        return r, d, got[0], got[1], parse_tasks(decode(got[1]))

    def spec(self, root, spec) -> dict:
        r, d, path, data, parsed = self.load_tasks(root, spec)
        return {"id": d.rsplit("/", 1)[-1], "dir": d, "path": path, "sha": sha_of(data), "root": r["root"], **parsed,
                "handoff_running": self.loop_running(r["real"])}

    def doc(self, root, spec, name) -> dict:
        if name not in DOCS:
            raise SpecKitError("name: spec أو plan أو tasks")
        r = self.root(root)
        d = self.spec_dir(r, spec)
        got = self._read(self._tools(r), f"{d}/{name}.md")
        if got is None:
            raise SpecKitError(f"لا يوجد {name}.md في المواصفة {d}", 404)
        rel, data, truncated, mtime = got
        return {"name": name, "path": rel, "text": decode(data), "sha": sha_of(data), "mtime": mtime, "truncated": truncated}
