#!/usr/bin/env python3
"""Claude Hub — لوحة تحكم محلية خفيفة لمشاريع Claude Code وحلقات handoff-loop.sh والذاكرة.

قواعد العزل عن مستودعات المشاريع:
  * git: ‎git.exe --no-optional-locks status -s‎ وحده، للقراءة، بمهلة 3ث وكاش 10ث (شريط النشاط).
    بقية أسئلة git (الوسوم والتزامات next-status) يجيب عنها handoff_tool.py.
  * اللوحة تقرأ: HANDOFF.md و .claude/logs/ وحالة العمليات من /proc و tasklist.exe.
  * الكتابة داخل المشروع محصورة في:
      .claude/MEMORY.md و .claude/STOP_LOOP، وسطر الاستثناء في .git/info/exclude الذي يسبقهما،
      و HANDOFF.md + .claude/logs/decisions.jsonl عبر ‎handoff_tool.py apply-decision --by owner‎ وحده
      (بطاقة حسم القرار، تحت قفل الحلقة، بعد نسخة احتياطية في data/backups).
  * كل ما عدا ذلك (الإعدادات، الحسابات، مخرجات التشغيل، الذاكرة العامة) يبقى في ~/claude-hub/data.
  * كل عملية خارجية تُشغَّل بقائمة وسائط (بلا shell) وبمهلة، ولا تقتل اللوحة أي عملية: عند انتهاء المهلة
    تُترك العملية تكمل ويحصدها خيط خلفي.
"""
from __future__ import annotations

import asyncio
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional, Union

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator

HUB_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ["CLAUDE_HUB_DATA"]) if os.environ.get("CLAUDE_HUB_DATA") else HUB_DIR / "data"   # override: tests only
RUNS_DIR = DATA_DIR / "runs"
VENDOR_DIR = DATA_DIR / "vendor"
STATIC_DIR = HUB_DIR / "static"
PROJECTS_FILE = DATA_DIR / "projects.json"
GLOBAL_MEMORY = DATA_DIR / "GLOBAL_MEMORY.md"
PORT = int(os.environ.get("CLAUDE_HUB_PORT", "4321"))
TAILWIND_CDN = "https://cdn.tailwindcss.com"

ACCOUNTS_FILE = DATA_DIR / "accounts.json"          # تملكه اللوحة (flock + استبدال ذري)
ACCOUNTS_STATE = DATA_DIR / "accounts-state.json"   # يملكه السكربت: قراءة فقط
ACCOUNTS_DIR = DATA_DIR / "accounts"
TRASH_DIR = DATA_DIR / "trash"
SIGNALS_DIR = DATA_DIR / "signals"
LOCKS_DIR = DATA_DIR / "locks"
BACKUPS_DIR = DATA_DIR / "backups"
TMP_DIR = DATA_DIR / "tmp"
PROBE_CWD = DATA_DIR / "probe-cwd"
MODELS_PROBE = DATA_DIR / "models-probe.json"
CHECKS_FILE = DATA_DIR / "model-checks.json"        # نتائج «فحص توفر Fable» (بلا أي حقل اعتماد)
HANDOFF_TOOL = HUB_DIR / "bin" / "handoff_tool.py"
GIT_BIN = os.environ.get("CLAUDE_HUB_GIT", "git.exe")
FABLE_CHECK_TTL = 24 * 3600

DEFAULT_SETTINGS = {
    "exec_model": "sonnet",
    "review_model": "opus",
    "max_tasks": 3,
    "max_rounds": 3,
    "allow_migrations": "off",
    "dry_run": False,
    "auto_decide": "off",
    "critical_model": "",
    "step_timeout_min": 180,
    "max_wait_hours": 6,
    "max_auto_decisions": 5,
    # v4 (--autonomous): the «متقدم» options of «تشغيل تلقائي كامل», saved per project; they never change the v3.2 form
    "autonomous": False,
    "auto_exec_model": "opus",
    "auto_review_mode": "sensitive",
    "auto_review_model": "opus",
    "auto_non_critical_model": "opus",
    "auto_critical_model": "opus",
    "auto_escalate": True,
    "auto_max_rounds": 2,
    "auto_resume_across_tasks": False,     # v4-fix3: «متقدم» — a new non-sensitive task resumes the spec's last implementer session
}
AUTO_MODEL_RE = re.compile(r"^(sonnet|opus|fable|claude-[A-Za-z0-9._-]{1,60})$")
DEFAULT_PROJECTS = [
    {"id": "sharwa", "name": "شروة", "path": "/mnt/c/sharwa-platform", "defaults": dict(DEFAULT_SETTINGS)},
]
# تُفرَّغ قبل إطلاق الحلقة حتى لا ترث جلسات claude الفرعية سياق أي جلسة أمّ.
STRIP_ENV = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_EFFORT")

MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}$")
ACCOUNT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
DECISION_ID_RE = re.compile(r"^[A-Z]+-[0-9]+(?:\.[0-9]+)?$")
RUN_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}$")
STATUSES = ("READY_FOR_CODE", "READY_FOR_REVIEW", "NEEDS_FIX", "IDLE")
LOG_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.(log|out)$")
MARK_PREFIX = r"^[\s>*_-]*"          # نفس بادئة العلامات في handoff-loop.sh
MAX_TEXT_BYTES = 2 * 1024 * 1024
TAIL_BYTES = 256 * 1024

_store_lock = threading.Lock()


# ── تخزين المشاريع ───────────────────────────────────────────────────────────────────────────────────────
def _atomic_write(path: Path, text: str) -> None:
    """كتابة ذرّية — لملفات اللوحة نفسها فقط (لا تُستعمل داخل مجلدات المشاريع)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_projects() -> list[dict]:
    with _store_lock:
        if not PROJECTS_FILE.exists():
            _atomic_write(PROJECTS_FILE, json.dumps({"projects": DEFAULT_PROJECTS}, ensure_ascii=False, indent=2) + "\n")
        try:
            data = json.loads(PROJECTS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HTTPException(500, f"تعذّرت قراءة projects.json: {exc}")
        projects = data.get("projects", []) if isinstance(data, dict) else []
        for p in projects:
            d = {**DEFAULT_SETTINGS, **(p.get("defaults") or {})}
            if isinstance(d.get("allow_migrations"), bool):        # الصيغة القديمة: true/false
                d["allow_migrations"] = "on" if d["allow_migrations"] else "off"
            p["defaults"] = d
        return projects


def save_projects(projects: list[dict]) -> None:
    with _store_lock:
        _atomic_write(PROJECTS_FILE, json.dumps({"projects": projects}, ensure_ascii=False, indent=2) + "\n")


def get_project(pid: str) -> dict:
    for p in load_projects():
        if p["id"] == pid:
            return p
    raise HTTPException(404, "المشروع غير موجود في القائمة")


def normalize_path(raw: str) -> str:
    """يقبل مسار WSL، ويحوّل مسار ويندوز (C:\\x) إلى /mnt/c/x تسهيلاً."""
    s = raw.strip().strip('"').strip("'")
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", s)
    if m:
        s = f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")
    if s.startswith("~"):
        s = os.path.expanduser(s)
    if not s.startswith("/"):
        raise HTTPException(400, "المسار يجب أن يكون مطلقاً داخل WSL، مثل ‎/mnt/c/my-project")
    return os.path.normpath(s)


# ── قراءة الملفات ────────────────────────────────────────────────────────────────────────────────────────
def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")


def write_text_checked(path: Path, content: str) -> None:
    if len(content.encode("utf-8")) > MAX_TEXT_BYTES:
        raise HTTPException(413, "النص أكبر من 2MB")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def parse_handoff(text: str) -> dict:
    lines = text.split("\n")
    task_key = lines[0].strip() if lines else ""
    title = re.sub(r"^#+\s*", "", task_key)
    title = re.sub(r"^HANDOFF\s*[—–-]\s*", "", title)
    m = re.search(r"^STATUS:\s*([A-Z_]+)", text, re.M)
    status = m.group(1) if m else ""
    m = re.search(r"^الجولة:\s*(\d+)", text, re.M)
    rnd = int(m.group(1)) if m else None

    meta = []
    for ln in lines[1:12]:
        s = ln.strip()
        if s.startswith("## "):
            break
        if s and not s.startswith(("STATUS:", ">", "#")):
            meta.append(s[:300])

    sections: dict[int, list[str]] = {}
    current = None
    for ln in lines:
        hm = re.match(r"^## (\d+)\.", ln)
        if hm:
            current = int(hm.group(1))
            sections[current] = []
        elif current is not None:
            sections[current].append(ln)

    def marks(sec: int, word: str) -> list[str]:
        rx = re.compile(MARK_PREFIX + word)
        return [ln.strip()[:400] for ln in sections.get(sec, []) if rx.search(ln)]

    flags = {
        "blocked": marks(3, "BLOCKED"),
        "stop_point": marks(3, "STOP-POINT"),
        "owner_decision": marks(4, "OWNER-DECISION"),
    }
    effective = "BLOCKED" if flags["blocked"] else (status or "UNKNOWN")
    return {
        "task_key": task_key, "title": title, "status": status, "effective": effective,
        "round": rnd, "meta": meta, "flags": flags, "sections": sorted(sections),
    }


# ── استثناء git (بلا تنفيذ git) ──────────────────────────────────────────────────────────────────────────
def git_exclude_file(project: Path) -> Optional[Path]:
    dotgit = project / ".git"
    if dotgit.is_dir():
        return dotgit / "info" / "exclude"
    if dotgit.is_file():                      # worktree أو submodule
        m = re.match(r"gitdir:\s*(.+)", read_text(dotgit).strip())
        if not m:
            return None
        gitdir = Path(m.group(1).strip())
        if not gitdir.is_absolute():
            gitdir = project / gitdir
        if not gitdir.is_dir():
            return None
        common = gitdir / "commondir"
        if common.is_file():
            gitdir = (gitdir / read_text(common).strip()).resolve()
        return gitdir / "info" / "exclude"
    return None


def exclude_state(project: Path, line: str) -> Optional[bool]:
    f = git_exclude_file(project)
    if f is None:
        return None
    if not f.exists():
        return False
    return line in read_text(f).split("\n")


def ensure_excluded(project: Path, line: str) -> dict:
    """يضمن وجود السطر في .git/info/exclude قبل إنشاء أي ملف محلي، ويحافظ على نهايات الأسطر القائمة."""
    f = git_exclude_file(project)
    if f is None:
        return {"git": False, "excluded": False, "added": False}
    raw = f.read_bytes() if f.exists() else b""
    if line.encode() in raw.replace(b"\r\n", b"\n").split(b"\n"):
        return {"git": True, "excluded": True, "added": False}
    eol = b"\r\n" if b"\r\n" in raw else b"\n"
    prefix = b"" if (not raw or raw.endswith(b"\n")) else eol
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "ab") as fh:
        fh.write(prefix + line.encode() + eol)
    return {"git": True, "excluded": True, "added": True}


# ── عمليات الحلقة ────────────────────────────────────────────────────────────────────────────────────────
def _proc_stat(pid: str) -> Optional[tuple[int, int]]:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        rest = stat[stat.rindex(")") + 2:].split()
        return int(rest[1]), int(rest[19])            # ppid, starttime (clock ticks)
    except (OSError, ValueError, IndexError):
        return None


def find_loop(project: Path) -> Optional[dict]:
    """يبحث في /proc عن bash يشغّل ‎.claude/handoff-loop.sh لهذا المشروع ويعيد العملية الأصل."""
    target = os.path.realpath(project / ".claude" / "handoff-loop.sh")
    matches: dict[int, dict] = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            continue
        if b"handoff-loop.sh" not in raw:
            continue
        argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        if not argv or os.path.basename(argv[0]) not in ("bash", "sh", "dash"):
            continue
        idx = next((i for i, a in enumerate(argv) if i >= 1 and a.endswith("handoff-loop.sh") and not re.search(r"\s", a)), None)
        if idx is None or any(re.fullmatch(r"-[A-Za-z]*c", a) for a in argv[1:idx]):
            continue
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            continue
        script = argv[idx] if os.path.isabs(argv[idx]) else os.path.join(cwd, argv[idx])
        if os.path.realpath(script) != target:
            continue
        st = _proc_stat(pid)
        if st is None:
            continue
        matches[int(pid)] = {"ppid": st[0], "start": st[1], "args": argv[idx + 1:]}
    roots = [(pid, m) for pid, m in matches.items() if m["ppid"] not in matches]
    if not roots:
        return None
    pid, m = min(roots, key=lambda x: x[1]["start"])
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        elapsed = max(0.0, uptime - m["start"] / os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError):
        elapsed = 0.0
    return {
        "pid": pid,
        "uptime_seconds": int(elapsed),
        "started_at": datetime.fromtimestamp(time.time() - elapsed).strftime("%Y-%m-%d %H:%M:%S"),
        "args": m["args"],
    }


def claude_bin_dir() -> Optional[str]:
    """الخادم قد يُشغَّل من صدفة غير تفاعلية لا تحمّل nvm؛ نجد claude ونضيف مجلده إلى PATH."""
    if shutil.which("claude"):
        return None
    home = Path.home()
    nvm = sorted(glob.glob(str(home / ".nvm/versions/node/*/bin/claude")), key=os.path.getmtime, reverse=True)
    for cand in nvm + [str(home / p) for p in (".local/bin/claude", ".claude/local/claude", ".npm-global/bin/claude")] + ["/usr/local/bin/claude"]:
        if os.access(cand, os.X_OK):
            return os.path.dirname(cand)
    return None


class LoopSettings(BaseModel):
    exec_model: str = "sonnet"
    review_model: str = "opus"
    max_tasks: int = Field(3, ge=1, le=99)
    max_rounds: int = Field(3, ge=1, le=99)
    allow_migrations: Literal["off", "spec", "on"] = "off"
    dry_run: bool = False
    auto_decide: Literal["off", "non-critical", "all"] = "off"
    critical_model: str = ""
    step_timeout_min: int = Field(180, ge=1, le=1440)
    max_wait_hours: int = Field(6, ge=0, le=72)
    max_auto_decisions: int = Field(5, ge=0, le=99)
    # v4
    autonomous: bool = False
    auto_exec_model: str = "opus"
    auto_review_mode: Literal["sensitive", "on", "off"] = "sensitive"
    auto_review_model: str = "opus"
    auto_non_critical_model: str = "opus"
    auto_critical_model: str = "opus"
    auto_escalate: bool = True
    auto_max_rounds: int = Field(2, ge=1, le=9)
    auto_resume_across_tasks: bool = False    # v4-fix3

    @field_validator("allow_migrations", mode="before")
    @classmethod
    def _old_bool(cls, v):
        if isinstance(v, bool):
            return "on" if v else "off"
        return v

    def checked(self, features: Optional[dict] = None) -> "LoopSettings":
        for label, value in (("المنفّذ (تلقائي)", self.auto_exec_model), ("المراجع (تلقائي)", self.auto_review_model),
                             ("مفوَّض غير الحرج", self.auto_non_critical_model), ("مفوَّض الحرج", self.auto_critical_model)):
            if not AUTO_MODEL_RE.match(value.strip()):
                raise HTTPException(400, f"{label}: sonnet أو opus أو fable")
        if self.autonomous:
            f = features or {}
            if f and not f.get("autonomous"):
                raise HTTPException(400, "هذا الإصدار من handoff-loop.sh لا يدعم ‎--autonomous")
            return self                      # v4: no Fable check here — the loop's preflight checks every model it may use
        for label, value in (("نموذج التنفيذ", self.exec_model), ("نموذج المراجعة", self.review_model)):
            if not MODEL_RE.match(value.strip()):
                raise HTTPException(400, f"{label}: اسم نموذج غير صالح")
        self.exec_model, self.review_model = self.exec_model.strip(), self.review_model.strip()
        self.critical_model = self.critical_model.strip()
        if self.critical_model and not MODEL_RE.match(self.critical_model):
            raise HTTPException(400, "‎--critical-model: اسم نموذج غير صالح")
        f = features or {}
        if f:
            if self.allow_migrations == "spec" and not f.get("migrations_modes"):
                raise HTTPException(400, "هذا الإصدار من handoff-loop.sh لا يدعم ‎--allow-migrations spec")
            if self.auto_decide != "off" and not f.get("auto_decide"):
                raise HTTPException(400, "هذا الإصدار من handoff-loop.sh لا يدعم ‎--auto-decide")
        if self.auto_decide == "all":
            model = self.critical_model or probe_critical_model()
            chk = fable_check_for(model)
            if not chk:
                raise HTTPException(409, f"وضع all يتطلب نجاح «فحص توفر Fable» للمعرّف {model or '؟'} خلال آخر 24 ساعة")
        return self

    def argv(self, features: dict) -> list[str]:
        if self.autonomous:                  # v4: «تشغيل تلقائي كامل» = --autonomous with the «متقدم» options
            args = ["--autonomous", "--max-tasks", str(self.max_tasks), "--exec-model", self.auto_exec_model.strip(),
                    "--review", self.auto_review_mode, "--review-model", self.auto_review_model.strip(),
                    "--non-critical-model", self.auto_non_critical_model.strip(), "--critical-model", self.auto_critical_model.strip(),
                    "--escalate-exec", "on" if self.auto_escalate else "off", "--max-rounds", str(self.auto_max_rounds)]
            if features.get("resume_across_tasks"):          # v4-fix3: only when this handoff-loop.sh knows the flag
                args += ["--resume-across-tasks", "on" if self.auto_resume_across_tasks else "off"]
            return args + (["--dry-run"] if self.dry_run else [])
        args = ["--exec-model", self.exec_model, "--review-model", self.review_model,
                "--max-tasks", str(self.max_tasks), "--max-rounds", str(self.max_rounds)]
        if features.get("migrations_modes"):
            args += ["--allow-migrations", self.allow_migrations]
        elif self.allow_migrations == "on":
            args.append("--allow-migrations")                      # v1: الصيغة المجردة = on
        if features.get("auto_decide"):
            args += ["--auto-decide", self.auto_decide]
        if features.get("critical_model") and self.critical_model:
            args += ["--critical-model", self.critical_model]
        if features.get("step_timeout"):
            args += ["--step-timeout-min", str(self.step_timeout_min)]
        if features.get("max_wait"):
            args += ["--max-wait-hours", str(self.max_wait_hours)]
        if features.get("max_auto_decisions"):
            args += ["--max-auto-decisions", str(self.max_auto_decisions)]
        if self.dry_run:
            args.append("--dry-run")
        return args


class ProjectIn(BaseModel):
    name: str
    path: str


class TextIn(BaseModel):
    content: str


def _tail(path: Path, limit: int = 4000) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return data[-limit:].decode("utf-8", errors="replace")


def _prune_runs(keep: int = 40) -> None:
    files = sorted(RUNS_DIR.glob("*.out"), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files[keep:]:
        try:
            f.unlink()
        except OSError:
            pass


# ── السجلات ──────────────────────────────────────────────────────────────────────────────────────────────
def logs_dir(project: Path) -> Path:
    return project / ".claude" / "logs"


def log_kind(name: str) -> str:
    for suffix, kind in (("_loop.log", "loop"), ("_exec.log", "exec"), ("_review.log", "review")):
        if name.endswith(suffix):
            return kind
    return "other"


def list_logs(project: Path) -> list[dict]:
    d = logs_dir(project)
    out = []
    if d.is_dir():
        for f in d.iterdir():
            if not LOG_NAME_RE.match(f.name) or not f.is_file():
                continue
            st = f.stat()
            out.append({"name": f.name, "kind": log_kind(f.name), "size": st.st_size,
                        "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")})
    out.sort(key=lambda x: x["name"], reverse=True)
    return out


def latest_loop_log(project: Path) -> Optional[str]:
    names = [x["name"] for x in list_logs(project) if x["kind"] == "loop"]
    return names[0] if names else None


def sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


# ── التطبيق ──────────────────────────────────────────────────────────────────────────────────────────────
class LocalGuard:
    """اللوحة تُطلق عمليات، فلا تقبل إلا طلبات صفحتها هي: Host محلي، و Origin مطابق، وترويسة خاصة لكل طلب يغيّر شيئاً."""

    def __init__(self, app):
        self.app = app
        self.hosts = {f"localhost:{PORT}", f"127.0.0.1:{PORT}", f"[::1]:{PORT}"}
        self.origins = {f"http://{h}" for h in self.hosts}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            problem = None
            if headers.get("host", "").lower() not in self.hosts:
                problem = "Host غير مسموح"
            elif scope["method"] not in ("GET", "HEAD", "OPTIONS") and scope["path"] != "/api/sync/claude":
                # ↑ نقطة مزامنة إضافة المتصفح: لا ترسل X-Claude-Hub؛ حراستها (loopback + رمز + أصل الإضافة) في sync/endpoint.py
                origin = headers.get("origin")
                if origin and origin.lower() not in self.origins:
                    problem = "Origin غير مسموح"
                elif headers.get("x-claude-hub") != "1":
                    problem = "الترويسة X-Claude-Hub مفقودة"
            if problem:
                await JSONResponse({"detail": problem}, status_code=403)(scope, receive, send)
                return
        elif scope["type"] == "websocket":                   # ترقية WebSocket (طرفية 004): Host محلي و Origin حاضر ومطابق، والتذكرة في مسارها
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            if headers.get("host", "").lower() not in self.hosts or (headers.get("origin") or "").lower() not in self.origins:
                await send({"type": "websocket.close", "code": 1008})
                return
        await self.app(scope, receive, send)


app = FastAPI(title="Nawa IDE", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(LocalGuard)
import archive_module  # noqa: E402 — تبويب «أرشيف كلود»: كوده كله في archive_module.py
import chat_module  # noqa: E402 — «المحادثة»: كودها كله في chat_module.py، فوق قاعدة الأرشيف نفسها
from agent import routes as agent_routes  # noqa: E402 — أوضاع الوكيل ونقاط الاسترجاع و Spec-Kit: حزمة agent/
from providers import routes as provider_routes  # noqa: E402 — حسابات ونماذج كل المزوّدين: حزمة providers/
from mcp_client import routes as mcp_routes  # noqa: E402 — خوادم MCP واستيراد Claude Desktop: حزمة mcp_client/
from sync import routes as sync_routes  # noqa: E402 — مرآة Claude (جلسات Code، مجلد التصدير، نقطة المزامنة): حزمة sync/
from workspace import routes as workspace_routes  # noqa: E402 — مساحة عمل IDE (ملفات، بحث، Git، طرفية): حزمة workspace/
from providers.registry import Registry  # noqa: E402
_registry = Registry(DATA_DIR)
_archive_router = archive_module.build_router(DATA_DIR, HUB_DIR)
app.include_router(_archive_router)
_chat_router = chat_module.build_router(_archive_router.archive, DATA_DIR, HUB_DIR, GLOBAL_MEMORY,
                                        claude_finder=lambda: claude_path(), registry=_registry)
app.include_router(_chat_router)
_loop_on = lambda root: bool(find_loop(Path(root))) or loop_lock_held(Path(root))  # noqa: E731 — حلقة handoff تعمل على الجذر (قراءة فقط)
app.include_router(agent_routes.build_router(_chat_router.chat, list_projects=lambda: load_projects(), loop_running=_loop_on))
# مساحة العمل: الجذور نفسها التي يراها Spec-Kit (المشاريع المسجلة ثم مجلدات المحادثة المحفوظة)؛ لا مسار حر من العميل
_ws_router = workspace_routes.build_router(lambda: [{"root": p.get("path"), "label": p.get("name") or p.get("id"), "source": "project"} for p in load_projects()]
                                           + [{"root": f, "source": "folder"} for f in _chat_router.chat.folders()], loop_running=_loop_on, port=PORT)
app.include_router(_ws_router)
app.include_router(provider_routes.build_router(_registry, HUB_DIR))
app.include_router(mcp_routes.build_router(_chat_router.chat.mcp.store, _chat_router.chat.mcp.registry))
app.include_router(sync_routes.build_router(_archive_router.archive, DATA_DIR, GLOBAL_MEMORY, poll=not os.environ.get("CLAUDE_HUB_DATA"), port=PORT,
                                            own_sessions=lambda: {j.session_id for j in list(_chat_router.chat.jobs.values()) if j.session_id}))


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/vendor/tailwind.js")
def tailwind():
    """نسخة محلية من Tailwind CDN إن نزّلها start.sh (تعمل اللوحة بلا إنترنت)، وإلا تحويل إلى الـ CDN."""
    local = VENDOR_DIR / "tailwind.js"
    if local.is_file() and local.stat().st_size > 10_000:
        return FileResponse(local, media_type="application/javascript", headers={"Cache-Control": "max-age=86400"})
    return RedirectResponse(TAILWIND_CDN, status_code=302)


@app.get("/api/health")
def health():
    return {"ok": True, "app": "claude-hub", "port": PORT, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


@app.get("/api/projects")
def projects_list():
    return {"projects": load_projects(), "default_settings": DEFAULT_SETTINGS}


@app.post("/api/projects")
def projects_add(body: ProjectIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "اسم المشروع مطلوب")
    path = normalize_path(body.path)
    if not os.path.isdir(path):
        raise HTTPException(400, f"المجلد غير موجود داخل WSL: {path}")
    projects = load_projects()
    if any(os.path.realpath(p["path"]) == os.path.realpath(path) for p in projects):
        raise HTTPException(409, "هذا المسار مسجَّل من قبل")
    project = {"id": uuid.uuid4().hex[:8], "name": name[:80], "path": path, "defaults": dict(DEFAULT_SETTINGS)}
    projects.append(project)
    save_projects(projects)
    return project


@app.delete("/api/projects/{pid}")
def projects_delete(pid: str):
    """يحذف المشروع من قائمة اللوحة فقط؛ لا يلمس مجلده."""
    projects = load_projects()
    remaining = [p for p in projects if p["id"] != pid]
    if len(remaining) == len(projects):
        raise HTTPException(404, "المشروع غير موجود في القائمة")
    save_projects(remaining)
    return {"ok": True}


@app.put("/api/projects/{pid}/defaults")
def projects_defaults(pid: str, body: LoopSettings):
    body.checked(script_features(Path(get_project(pid)["path"])))
    projects = load_projects()
    for p in projects:
        if p["id"] == pid:
            p["defaults"] = body.model_dump()
            save_projects(projects)
            return p
    raise HTTPException(404, "المشروع غير موجود في القائمة")


@app.get("/api/projects/{pid}/status")
def project_status(pid: str):
    p = get_project(pid)
    root = Path(p["path"])
    handoff_file = root / "HANDOFF.md"
    exists = {
        "path": root.is_dir(),
        "handoff": handoff_file.is_file(),
        "script": (root / ".claude" / "handoff-loop.sh").is_file(),
        "git": git_exclude_file(root) is not None if root.is_dir() else False,
    }
    handoff = None
    if exists["handoff"]:
        try:
            handoff = parse_handoff(read_text(handoff_file))
            st = handoff_file.stat()
            handoff["mtime"] = st.st_mtime
            handoff["mtime_text"] = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError as exc:
            handoff = {"error": str(exc)}
    last_loop = None
    name = latest_loop_log(root) if exists["path"] else None
    if name:
        tail = [ln for ln in _tail(logs_dir(root) / name, 3000).replace("\r", "").split("\n") if ln.strip()]
        last_loop = {"file": name, "last_lines": tail[-3:]}
    return {
        "project": p,
        "exists": exists,
        "handoff": handoff,
        "loop": find_loop(root) if exists["path"] else None,
        "stop_file": (root / ".claude" / "STOP_LOOP").exists(),
        "last_loop": last_loop,
        "claude_on_path": bool(shutil.which("claude") or claude_bin_dir()),
        "features": script_features(root) if exists["script"] else {},
        "loop_state": read_loop_state(root) if exists["path"] else None,
        "server_time": datetime.now().strftime("%H:%M:%S"),
    }


@app.post("/api/projects/{pid}/loop/start")
def loop_start(pid: str, body: LoopSettings):
    return start_loop(get_project(pid), body)


def start_loop(p: dict, body: LoopSettings) -> dict:
    pid = p["id"]
    root = Path(p["path"])
    features = script_features(root)
    body.checked(features)
    if not (root / ".claude" / "handoff-loop.sh").is_file():
        raise HTTPException(409, "لا يوجد ‎.claude/handoff-loop.sh في هذا المشروع")
    if not (root / "HANDOFF.md").is_file():
        raise HTTPException(409, "لا يوجد HANDOFF.md في هذا المشروع")
    running = find_loop(root)
    if running:
        raise HTTPException(409, f"توجد حلقة شغّالة لهذا المشروع (PID {running['pid']})")
    if loop_lock_held(root):
        raise HTTPException(409, "قفل الحلقة مأخوذ (حلقة أخرى أو حسم قرار جارٍ)")
    if (root / ".claude" / "STOP_LOOP").exists():
        raise HTTPException(409, "ملف STOP_LOOP موجود؛ احذفه أولاً وإلا توقفت الحلقة فور بدئها")

    env = os.environ.copy()
    for key in STRIP_ENV:
        env.pop(key, None)
    extra = claude_bin_dir()
    if extra:
        env["PATH"] = extra + os.pathsep + env.get("PATH", "")
    # v3: the script pins claude itself; when the server can resolve it, hand over the absolute path (the script
    # still resolves symlinks with readlink -f and puts this folder — nvm's node folder — first on PATH).
    found = claude_path()
    if found and os.path.isabs(found) and os.access(found, os.X_OK):
        env["CLAUDE_BIN"] = found
    else:
        env.pop("CLAUDE_BIN", None)

    cmd = ["bash", ".claude/handoff-loop.sh", *body.argv(features)]
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RUNS_DIR / f"{pid}_{datetime.now().strftime('%Y%m%d-%H%M%S')}.out"
    with open(out_path, "wb") as out:
        proc = subprocess.Popen(cmd, cwd=str(root), env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
    threading.Thread(target=proc.wait, daemon=True).start()      # يحصد العملية إن انتهت واللوحة ما زالت تعمل
    _prune_runs()

    deadline = time.time() + 1.5
    while time.time() < deadline and proc.poll() is None:
        time.sleep(0.1)
    code = proc.poll()
    return {
        "pid": proc.pid,
        "running": code is None,
        "exit_code": code,
        "command": " ".join(cmd),
        "output": _tail(out_path) if code is not None else "",
        "output_file": str(out_path),
    }


@app.post("/api/projects/{pid}/stop-file")
def stop_file_create(pid: str):
    root = Path(get_project(pid)["path"])
    if not (root / ".claude").is_dir():
        raise HTTPException(409, "لا يوجد مجلد ‎.claude في هذا المشروع")
    info = ensure_excluded(root, "/.claude/STOP_LOOP")
    (root / ".claude" / "STOP_LOOP").touch()
    return {"stop_file": True, **info}


@app.delete("/api/projects/{pid}/stop-file")
def stop_file_delete(pid: str):
    root = Path(get_project(pid)["path"])
    try:
        (root / ".claude" / "STOP_LOOP").unlink()
    except FileNotFoundError:
        pass
    return {"stop_file": False}


@app.get("/api/projects/{pid}/handoff")
def handoff_get(pid: str):
    f = Path(get_project(pid)["path"]) / "HANDOFF.md"
    if not f.is_file():
        return {"exists": False, "content": "", "mtime": None}
    return {"exists": True, "content": read_text(f), "mtime": f.stat().st_mtime}


@app.get("/api/projects/{pid}/logs")
def logs_list(pid: str):
    root = Path(get_project(pid)["path"])
    return {"logs": list_logs(root), "latest_loop": latest_loop_log(root)}


@app.get("/api/projects/{pid}/logs/stream")
async def logs_stream(pid: str, request: Request, file: str = "latest"):
    """SSE: يرسل ذيل الملف ثم يتابعه. مع file=latest ينتقل تلقائياً إلى أحدث ‎*_loop.log عند ظهوره.
    الملف يُفتح ويُغلق في كل قراءة (لا مقبض مفتوح على ملفات /mnt/c)."""
    root = Path(get_project(pid)["path"])
    follow_live = file == "live"
    follow_latest = file in ("latest", "live")
    if not follow_latest and not LOG_NAME_RE.match(file):
        raise HTTPException(400, "اسم ملف سجل غير صالح")
    directory = logs_dir(root)
    newest_of = (lambda r: latest_live_log(r) or latest_loop_log(r)) if follow_live else latest_loop_log

    async def gen():
        name = None if follow_latest else file
        pos = 0
        opened = False            # أُرسل ذيل الملف الحالي
        missing_sent = False      # أُبلغت الواجهة أن الملف غير موجود بعد
        last_ping = last_scan = 0.0
        while True:
            if await request.is_disconnected():
                return
            now = time.monotonic()
            if follow_latest and now - last_scan >= 2.0:
                last_scan = now
                newest = await asyncio.to_thread(newest_of, root)
                if newest != name:
                    name, pos, opened, missing_sent = newest, 0, False, False
            path = directory / name if name else None
            if path is None or not path.is_file():
                opened = False
                if not missing_sent:
                    missing_sent = True
                    yield sse("meta", {"file": name, "kind": log_kind(name) if name else None, "missing": True})
            else:
                try:
                    size = path.stat().st_size
                    first = not opened or size < pos
                    if first:
                        pos = max(0, size - TAIL_BYTES)
                    chunk = b""
                    if size > pos:
                        with open(path, "rb") as fh:
                            fh.seek(pos)
                            chunk = fh.read(size - pos)
                    if first:
                        truncated = pos > 0
                        if truncated and b"\n" in chunk:      # نبدأ من أول سطر كامل
                            cut = chunk.index(b"\n") + 1
                            pos += cut
                            chunk = chunk[cut:]
                        if follow_live:                       # السجل الحي: آخر 200 سطر فقط
                            body = chunk[:chunk.rfind(b"\n") + 1]
                            idx = len(body)
                            for _ in range(201):
                                idx = body.rfind(b"\n", 0, idx)
                                if idx < 0:
                                    break
                            if idx >= 0:
                                pos += idx + 1
                                chunk = chunk[idx + 1:]
                                truncated = True
                        opened, missing_sent = True, False
                        yield sse("meta", {"file": name, "kind": log_kind(name), "size": size, "truncated": truncated, "missing": False})
                    cut = chunk.rfind(b"\n") + 1
                    if cut == 0 and len(chunk) > 65536:      # سطر طويل جداً بلا نهاية: نرسله كما هو
                        cut = len(chunk)
                    if cut:
                        lines = chunk[:cut].decode("utf-8", errors="replace").replace("\r", "").split("\n")
                        if lines and lines[-1] == "":
                            lines.pop()
                        pos += cut
                        for i in range(0, len(lines), 400):
                            yield sse("lines", {"lines": lines[i:i + 400], "initial": first})
                    if first:
                        yield sse("ready", {"file": name})
                except OSError as exc:
                    yield sse("error", {"message": str(exc)})
            if now - last_ping >= 15:
                last_ping = now
                yield ": ping\n\n"
            await asyncio.sleep(0.7)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/projects/{pid}/memory")
def memory_get(pid: str):
    root = Path(get_project(pid)["path"])
    f = root / ".claude" / "MEMORY.md"
    return {
        "exists": f.is_file(),
        "content": read_text(f) if f.is_file() else "",
        "path": str(f),
        "excluded": exclude_state(root, "/.claude/MEMORY.md") if root.is_dir() else None,
    }


@app.put("/api/projects/{pid}/memory")
def memory_put(pid: str, body: TextIn):
    root = Path(get_project(pid)["path"])
    if not root.is_dir():
        raise HTTPException(409, "مجلد المشروع غير موجود")
    try:
        info = ensure_excluded(root, "/.claude/MEMORY.md")      # الاستثناء أولاً، ثم الملف
    except OSError as exc:
        raise HTTPException(500, f"تعذّر تحديث ‎.git/info/exclude فلم تُحفظ الذاكرة: {exc}")
    write_text_checked(root / ".claude" / "MEMORY.md", body.content)
    return {"ok": True, "saved_at": datetime.now().strftime("%H:%M:%S"), **info}


@app.get("/api/memory/global")
def global_memory_get():
    return {"exists": GLOBAL_MEMORY.is_file(), "content": read_text(GLOBAL_MEMORY) if GLOBAL_MEMORY.is_file() else "",
            "path": str(GLOBAL_MEMORY)}


@app.put("/api/memory/global")
def global_memory_put(body: TextIn):
    if len(body.content.encode("utf-8")) > MAX_TEXT_BYTES:
        raise HTTPException(413, "النص أكبر من 2MB")
    _atomic_write(GLOBAL_MEMORY, body.content)
    return {"ok": True, "saved_at": datetime.now().strftime("%H:%M:%S")}



# ══ v2: أدوات مشتركة ═════════════════════════════════════════════════════════════════════════════════════
def run_bounded(argv: list[str], timeout: float, cwd: Optional[str] = None, env: Optional[dict] = None) -> dict:
    """تشغيل بقائمة وسائط وبمهلة، بلا shell. عند انتهاء المهلة لا تُقتل العملية: يحصدها خيط خلفي."""
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True, close_fds=True)
    except (FileNotFoundError, PermissionError, OSError) as exc:
        return {"rc": None, "out": "", "err": str(exc), "timeout": False, "missing": True}
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        threading.Thread(target=proc.communicate, daemon=True).start()
        return {"rc": None, "out": "", "err": f"timeout after {timeout:g}s", "timeout": True, "missing": False}
    return {"rc": proc.returncode, "out": out.decode("utf-8", "replace").replace("\r", ""),
            "err": err.decode("utf-8", "replace").replace("\r", ""), "timeout": False, "missing": False}


def clean_env() -> dict:
    env = os.environ.copy()
    for key in STRIP_ENV + ("CLAUDE_CONFIG_DIR",):
        env.pop(key, None)
    extra = claude_bin_dir()
    if extra:
        env["PATH"] = extra + os.pathsep + env.get("PATH", "")
    return env


def claude_path() -> Optional[str]:
    found = shutil.which("claude")
    if found:
        return found
    d = claude_bin_dir()
    return os.path.join(d, "claude") if d else None


def ht(root: Path, *args: str, timeout: int = 30, handoff: Optional[Path] = None) -> dict:
    """يستدعي handoff_tool.py (المنطق كله هناك) ويعيد JSON. الخطأ يعود {"error": ...} ولا يرفع."""
    argv = [sys.executable, "-I", str(HANDOFF_TOOL), "--repo", str(root), "--git", GIT_BIN,
            "--timeout", str(max(5, timeout - 5))]
    if handoff is not None:
        argv += ["--handoff", str(handoff)]
    r = run_bounded(argv + list(args), timeout, cwd=str(root))
    if r["timeout"] or r["missing"]:
        return {"error": r["err"]}
    try:
        data = json.loads(r["out"].strip().splitlines()[-1]) if r["out"].strip() else {}
    except (ValueError, IndexError):
        data = {}
    if r["rc"] != 0 and "error" not in data:
        data = {"error": (r["err"] or r["out"]).strip()[-400:] or f"exit {r['rc']}"}
    return data


def read_json_file(path: Path, default=None):
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        return default


def atomic_json(path: Path, obj, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class FileLock:
    """flock على <path>.lock (نفس عُرف handoff_tool.Locked)."""

    def __init__(self, path: Path):
        self.path = Path(str(path) + ".lock")
        self.fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+")
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


# ── قفل الحلقة (نفس اسم الملف في handoff-loop.sh) ────────────────────────────────────────────────────────
def repo_slug(root: Path) -> str:
    raw = str(root).encode("utf-8")
    ok = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")
    return "".join(chr(b) if b in ok else "_" for b in raw)


def loop_lock_path(root: Path) -> Path:
    return LOCKS_DIR / f"handoff-loop.{repo_slug(root)}.lock"


def _flock_inodes() -> set:
    """inode لكل قفل FLOCK من /proc/locks — فحص بلا أخذ القفل (لا سباق مع حلقة تبدأ)."""
    out = set()
    try:
        for ln in Path("/proc/locks").read_text().splitlines():
            parts = ln.split()
            if len(parts) >= 6 and parts[1] == "FLOCK":
                dev_inode = parts[5].split(":")
                if len(dev_inode) == 3:
                    out.add(int(dev_inode[2]))
    except (OSError, ValueError):
        pass
    return out


def loop_lock_held(root: Path) -> bool:
    f = loop_lock_path(root)
    try:
        ino = f.stat().st_ino
    except OSError:
        return False
    return ino in _flock_inodes()


def any_loop_running() -> bool:
    held = _flock_inodes()
    for f in LOCKS_DIR.glob("handoff-loop.*.lock"):
        try:
            if f.stat().st_ino in held:
                return True
        except OSError:
            continue
    return False


class LoopLock:
    """يأخذ قفل الحلقة بلا انتظار طوال كتابة القرار؛ يُرفض إن كانت الحلقة تعمل."""

    def __init__(self, root: Path):
        self.path = loop_lock_path(root)
        self.fh = None

    def __enter__(self):
        LOCKS_DIR.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a")
        try:
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.fh.close()
            raise HTTPException(409, "الحلقة تعمل الآن (القفل مأخوذ) — لا يُكتب القرار أثناء التشغيل")
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


def read_loop_state(root: Path) -> Optional[dict]:
    st = read_json_file(logs_dir(root) / "loop-state.json")
    return st if isinstance(st, dict) else None


# ── خيارات السكربت من --help ─────────────────────────────────────────────────────────────────────────────
_features_cache: dict = {}


def script_features(root: Path) -> dict:
    script = root / ".claude" / "handoff-loop.sh"
    try:
        st = script.stat()
    except OSError:
        return {}
    key = (str(script), st.st_mtime_ns, st.st_size)
    hit = _features_cache.get(str(script))
    if hit and hit[0] == key:
        return hit[1]
    r = run_bounded(["bash", str(script), "--help"], 10, cwd=str(root), env=clean_env())
    text = r["out"] + r["err"]
    f = {
        "help_ok": r["rc"] == 0,
        "v2": "v2" in text.split("\n", 1)[0],
        "migrations_modes": "--allow-migrations off|spec|on" in text,
        "auto_decide": "--auto-decide" in text,
        "critical_model": "--critical-model" in text,
        "step_timeout": "--step-timeout-min" in text,
        "max_wait": "--max-wait-hours" in text,
        "max_auto_decisions": "--max-auto-decisions" in text,
        "resume_signal": "resume-now" in text,
        # v4
        "autonomous": "--autonomous" in text,
        "review_modes": "--review on|sensitive|off" in text,
        "preflight": "--preflight on|off" in text,
        # v4-fix3
        "resume_across_tasks": "--resume-across-tasks on|off" in text,
    }
    _features_cache[str(script)] = (key, f)
    return f


# ══ 1. الحسابات ══════════════════════════════════════════════════════════════════════════════════════════
DEFAULT_ACCOUNT = {"id": "default", "label": "الحساب الأساسي (~/.claude)", "config_dir": "", "enabled": True, "priority": 1}


def _accounts_load_unlocked() -> dict:
    data = read_json_file(ACCOUNTS_FILE)
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        data = {"accounts": [dict(DEFAULT_ACCOUNT, created=datetime.now().isoformat(timespec="seconds"))]}
        atomic_json(ACCOUNTS_FILE, data)
    return data


def accounts_read() -> list[dict]:
    with FileLock(ACCOUNTS_FILE):
        return _accounts_load_unlocked()["accounts"]


def accounts_update(mutate) -> list[dict]:
    with FileLock(ACCOUNTS_FILE):
        data = _accounts_load_unlocked()
        result = mutate(data["accounts"])
        atomic_json(ACCOUNTS_FILE, data)
        return result if result is not None else data["accounts"]


def find_account(accts: list[dict], aid: str) -> dict:
    if not ACCOUNT_ID_RE.match(aid or ""):
        raise HTTPException(400, "معرّف حساب غير صالح")
    for a in accts:
        if a.get("id") == aid:
            return a
    raise HTTPException(404, "الحساب غير موجود")


def account_dir(acc: dict) -> str:
    """مجلد CLAUDE_CONFIG_DIR للحساب ("" = ‎~/.claude كما هو). لا يُقبل إلا مجلد داخل data/accounts."""
    cfg = str(acc.get("config_dir") or "")
    if not cfg:
        return ""
    real = os.path.realpath(os.path.expanduser(cfg))
    base = os.path.realpath(ACCOUNTS_DIR)
    if not real.startswith(base + os.sep) or not ACCOUNT_ID_RE.match(os.path.basename(real)):
        raise HTTPException(400, "مجلد الحساب خارج data/accounts")
    return real


def ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)


def account_active_now(aid: str, state: dict) -> bool:
    return any_loop_running() and state.get("active") == aid


def account_view(acc: dict, state: dict, running_any: bool) -> dict:
    now = datetime.now().astimezone()
    rec = (state.get("accounts") or {}).get(acc["id"]) or {}
    cooling = {}
    for model, until in (rec.get("cooldown") or {}).items():
        try:
            u = datetime.fromisoformat(until)
            if u.tzinfo is None:
                u = u.astimezone()
        except (TypeError, ValueError):
            continue
        if u > now:
            cooling[model] = {"until": u.isoformat(timespec="seconds"), "hhmm": u.strftime("%H:%M"),
                              "seconds": int((u - now).total_seconds())}
    running = running_any and state.get("active") == acc["id"]
    try:
        cfg = account_dir(acc)
    except HTTPException:
        cfg = None
    logged = None
    if cfg is not None:
        d = Path(cfg) if cfg else Path.home() / ".claude"
        logged = (d / ".credentials.json").is_file()            # وجود الملف فقط؛ لا يُقرأ ولا يُرجع
    return {
        "id": acc["id"], "label": acc.get("label") or acc["id"], "priority": acc.get("priority", 0),
        "enabled": bool(acc.get("enabled", True)), "config_dir": acc.get("config_dir") or "",
        "is_default": acc["id"] == "default", "dir_ok": cfg is not None and (cfg == "" or os.path.isdir(cfg)),
        "has_credentials_file": logged, "status": "running" if running else ("cooling" if cooling else "available"),
        "cooling": cooling, "last_used": rec.get("last_used"), "last_check": acc.get("last_check"),
    }


class AccountIn(BaseModel):
    label: str
    priority: int = Field(5, ge=0, le=999)


class AccountPatch(BaseModel):
    label: Optional[str] = None
    priority: Optional[int] = Field(None, ge=0, le=999)
    enabled: Optional[bool] = None


@app.get("/api/accounts")
def accounts_list():
    accts = accounts_read()
    state = read_json_file(ACCOUNTS_STATE, {}) or {}
    running_any = any_loop_running()
    views = sorted((account_view(a, state, running_any) for a in accts), key=lambda v: (v["priority"], v["id"]))
    return {
        "accounts": views, "active": state.get("active"), "state_updated": state.get("updated"),
        "loop_running": running_any, "login_capture": False,
        "login_capture_reason": "claude --help لا يُظهر أمر دخول غير تفاعلي (claude auth login يفتح المتصفح ويطلب لصق الرمز في طرفية)",
        "resume_pending": (SIGNALS_DIR / "resume-now").exists(),
        "now": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


@app.post("/api/accounts")
def accounts_add(body: AccountIn):
    label = body.label.strip()[:60]
    if not label:
        raise HTTPException(400, "اسم الحساب مطلوب")

    def mutate(accts):
        taken = {a.get("id") for a in accts}
        slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:24]
        aid = slug if ACCOUNT_ID_RE.match(slug or "") and slug not in taken and slug != "default" else ""
        while not aid or aid in taken:
            aid = "acc-" + uuid.uuid4().hex[:6]
        ensure_private_dir(ACCOUNTS_DIR)
        d = ACCOUNTS_DIR / aid
        ensure_private_dir(d)
        copied = False
        src = Path.home() / ".claude" / "settings.json"          # الإعدادات فقط — لا ملفات اعتماد
        if src.is_file():
            shutil.copyfile(src, d / "settings.json")
            os.chmod(d / "settings.json", 0o600)
            copied = True
        acc = {"id": aid, "label": label, "config_dir": str(d), "enabled": True, "priority": body.priority,
               "created": datetime.now().isoformat(timespec="seconds")}
        accts.append(acc)
        return {"account": acc, "settings_copied": copied}

    return accounts_update(mutate)


@app.patch("/api/accounts/{aid}")
def accounts_patch(aid: str, body: AccountPatch):
    def mutate(accts):
        acc = find_account(accts, aid)
        if body.label is not None and body.label.strip():
            acc["label"] = body.label.strip()[:60]
        if body.priority is not None:
            acc["priority"] = body.priority
        if body.enabled is not None:
            acc["enabled"] = body.enabled
        return {"account": acc}

    return accounts_update(mutate)


@app.delete("/api/accounts/{aid}")
def accounts_delete(aid: str):
    if aid == "default":
        raise HTTPException(409, "لا يُحذف الحساب الأساسي")
    state = read_json_file(ACCOUNTS_STATE, {}) or {}
    if account_active_now(aid, state):
        raise HTTPException(409, "هذا الحساب يعمل الآن في حلقة جارية")

    def mutate(accts):
        acc = find_account(accts, aid)
        cfg = account_dir(acc)
        moved = None
        if cfg and os.path.isdir(cfg):
            ensure_private_dir(TRASH_DIR)
            dest = TRASH_DIR / f"{aid}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            os.replace(cfg, dest)                                  # نقل (نفس نظام الملفات)، لا نسخ
            moved = str(dest)
        accts.remove(acc)
        return {"ok": True, "moved_to": moved}

    return accounts_update(mutate)


def _login_inner(acc: dict) -> list[str]:
    claude = claude_path()
    if not claude:
        raise HTTPException(409, "claude غير موجود على PATH")
    distro = os.environ.get("WSL_DISTRO_NAME", "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", distro):
        raise HTTPException(409, "WSL_DISTRO_NAME غير معروف")
    cfg = account_dir(acc)
    path = os.path.dirname(claude) + ":/usr/local/bin:/usr/bin:/bin"
    envpart = [f"CLAUDE_CONFIG_DIR={cfg}"] if cfg else ["-u", "CLAUDE_CONFIG_DIR"]
    return ["wsl.exe", "-d", distro, "--cd", "~", "--exec", "/usr/bin/env", *envpart, f"PATH={path}", claude]


@app.post("/api/accounts/{aid}/login")
def accounts_login(aid: str):
    acc = find_account(accounts_read(), aid)
    inner = _login_inner(acc)
    title = f"Claude login - {aid}"
    tried = []
    for argv in (["wt.exe", "new-tab", "--title", title, *inner], ["cmd.exe", "/c", "start", title, *inner]):
        r = run_bounded(argv, 6, cwd="/mnt/c")
        tried.append({"launcher": argv[0], "rc": r["rc"], "timeout": r["timeout"], "err": r["err"][-200:]})
        if r["timeout"] or r["rc"] == 0:
            return {"ok": True, "launcher": argv[0], "command": " ".join(inner[6:]), "tried": tried}
    raise HTTPException(502, "تعذّر فتح نافذة الدخول: " + "; ".join(f"{t['launcher']} rc={t['rc']} {t['err']}" for t in tried))


def claude_ok_probe(cfg: str, model: str) -> dict:
    """claude -p "ok" --model <m> --output-format json بمتغير الحساب ومهلة 60ث. لا يُحفظ ولا يُرجع أي حقل اعتماد."""
    if not MODEL_RE.match(model):
        raise HTTPException(400, "اسم نموذج غير صالح")
    claude = claude_path()
    if not claude:
        return {"ok": False, "error": "claude غير موجود على PATH", "at": datetime.now().isoformat(timespec="seconds")}
    env = clean_env()
    if cfg:
        env["CLAUDE_CONFIG_DIR"] = cfg
    ensure_private_dir(PROBE_CWD)
    started = time.monotonic()
    r = run_bounded([claude, "-p", "ok", "--model", model, "--output-format", "json"], 60, cwd=str(PROBE_CWD), env=env)
    res = {"ok": False, "model": model, "actual_model": "", "at": datetime.now().isoformat(timespec="seconds"),
           "seconds": round(time.monotonic() - started, 1), "error": ""}
    if r["timeout"]:
        res["error"] = "انتهت المهلة (60ث)"
        return res
    try:
        d = json.loads(r["out"].strip().splitlines()[-1]) if r["out"].strip() else {}
    except (ValueError, IndexError):
        d = {}
    usage = d.get("modelUsage") if isinstance(d, dict) else None
    res["actual_model"] = next(iter(usage), "") if isinstance(usage, dict) and usage else ""
    is_error = bool(d.get("is_error")) if isinstance(d, dict) else True
    res["ok"] = r["rc"] == 0 and not is_error and bool(res["actual_model"])
    if not res["ok"]:
        msg = (d.get("result") if isinstance(d, dict) else "") or r["err"] or f"exit {r['rc']}"
        res["error"] = str(msg).strip()[-300:]
    return res


@app.post("/api/accounts/{aid}/check")
def accounts_check(aid: str):
    acc = find_account(accounts_read(), aid)
    res = claude_ok_probe(account_dir(acc), "haiku")

    def mutate(accts):
        a = find_account(accts, aid)
        a["last_check"] = {k: res[k] for k in ("ok", "model", "actual_model", "at", "seconds", "error")}
        return {"check": a["last_check"]}

    return accounts_update(mutate)


class ResumeIn(BaseModel):
    account: Optional[str] = None
    model: Optional[str] = None


@app.post("/api/accounts/resume-now")
def accounts_resume_now(body: Optional[ResumeIn] = None):
    """v3: one path only — handoff_tool.py accounts-resume clears the cooldown under the script's flock and writes the
    signal atomically. The dashboard never writes accounts-state.json or the signal file itself."""
    body = body or ResumeIn()
    args = ["accounts-resume", "--state", str(ACCOUNTS_STATE), "--signal", str(SIGNALS_DIR / "resume-now")]
    if body.account:
        if not ACCOUNT_ID_RE.match(body.account):
            raise HTTPException(400, "معرّف حساب غير صالح")
        args += ["--account", body.account]
    if body.model:
        if not MODEL_RE.match(body.model):
            raise HTTPException(400, "اسم نموذج غير صالح")
        args += ["--model", body.model]
    ensure_private_dir(SIGNALS_DIR)
    res = ht(HUB_DIR, *args, timeout=15)
    if "error" in res:
        raise HTTPException(409, f"accounts-resume رفض الطلب: {res['error']}")
    return res


# ── فحص توفر Fable ───────────────────────────────────────────────────────────────────────────────────────
def probe_critical_model() -> str:
    d = read_json_file(MODELS_PROBE, {}) or {}
    v = str(d.get("critical_model") or d.get("fable_model_id") or "")
    return v if MODEL_RE.match(v or "-") else ""


def fable_check_for(model: str) -> Optional[dict]:
    if not model:
        return None
    rec = ((read_json_file(CHECKS_FILE, {}) or {}).get("fable") or {}).get(model)
    if not rec or not rec.get("ok"):
        return None
    try:
        age = time.time() - datetime.fromisoformat(rec["at"]).timestamp()
    except (KeyError, ValueError):
        return None
    return rec if age <= FABLE_CHECK_TTL else None


@app.get("/api/models")
def models_info():
    d = read_json_file(MODELS_PROBE, {}) or {}
    fable = []
    for key, m in (d.get("models") or {}).items():
        actual = str((m or {}).get("actual_model") or "")
        if "fable" in actual and (m or {}).get("exit_code") == 0:
            for v in (key, actual):
                if MODEL_RE.match(v) and v not in fable:
                    fable.append(v)
    checks = (read_json_file(CHECKS_FILE, {}) or {}).get("fable") or {}
    return {"critical_default": probe_critical_model(), "fable_ids": fable, "probed_at": d.get("probed_at"),
            "claude_version": d.get("claude_version"),
            "checks": {k: dict(v, valid=bool(fable_check_for(k))) for k, v in checks.items()}}


class ModelIn(BaseModel):
    model: str


@app.post("/api/models/fable-check")
def models_fable_check(body: ModelIn):
    model = body.model.strip() or probe_critical_model()
    if not MODEL_RE.match(model or ""):
        raise HTTPException(400, "اسم نموذج غير صالح")
    accts = accounts_read()
    state = read_json_file(ACCOUNTS_STATE, {}) or {}
    acc = next((a for a in accts if a.get("id") == state.get("active") and a.get("enabled", True)), None)
    if acc is None:
        pick = ht(HUB_DIR, "accounts-pick", "--accounts", str(ACCOUNTS_FILE), "--state", str(ACCOUNTS_STATE), "--model", model)
        acc = next((a for a in accts if a.get("id") == pick.get("id")), None)
    if acc is None:
        raise HTTPException(409, "لا يوجد حساب مفعّل متاح لهذا النموذج الآن")
    res = claude_ok_probe(account_dir(acc), model)
    actual = res.get("actual_model", "")
    match = actual == model if model.startswith("claude-") else ("fable" in actual and "fable" in model)
    res["account"] = acc["id"]
    res["match"] = bool(res["ok"] and match and "fable" in actual)
    rec = {k: res[k] for k in ("model", "actual_model", "at", "seconds", "error", "account")}
    rec["ok"] = res["match"]
    if res["ok"] and not res["match"]:
        rec["error"] = f"النموذج الفعلي {actual} لا يطابق {model}"
    with FileLock(CHECKS_FILE):
        data = read_json_file(CHECKS_FILE, {}) or {}
        data.setdefault("fable", {})[model] = rec
        atomic_json(CHECKS_FILE, data)
    return rec


# ══ 2. شريط النشاط الحي ══════════════════════════════════════════════════════════════════════════════════
class BgCache:
    """قيمة تُحدَّث في خيط خلفي (عملية واحدة في الطيران)، مع TTL. الطالب ينتظر حتى مهلة ثم يأخذ آخر قيمة."""

    def __init__(self, ttl: float, fn):
        self.ttl, self.fn = ttl, fn
        self.items: dict = {}
        self.lock = threading.Lock()

    def get(self, key, wait: float):
        with self.lock:
            it = self.items.setdefault(key, {"value": None, "ts": 0.0, "busy": False, "event": threading.Event()})
            fresh = it["value"] is not None and time.monotonic() - it["ts"] < self.ttl
            if not fresh and not it["busy"]:
                it["busy"] = True
                it["event"] = threading.Event()
                threading.Thread(target=self._work, args=(key, it), daemon=True).start()
            ev = it["event"]
        if not fresh and wait > 0:
            ev.wait(wait)
        with self.lock:
            age = time.monotonic() - it["ts"] if it["ts"] else None
            return it["value"], {"age_s": round(age, 1) if age is not None else None,
                                 "pending": it["busy"], "stale": age is None or age >= self.ttl}

    def _work(self, key, it):
        try:
            val = self.fn(key)
        except Exception as exc:                    # noqa: BLE001 — يُرجع للواجهة كعلامة
            val = {"error": str(exc)[:200]}
        with self.lock:
            it["value"], it["ts"] = val, time.monotonic()
            it["event"].set()
        busy_until = val.get("_reap") if isinstance(val, dict) else None
        if busy_until:                              # عملية تجاوزت المهلة: لا نطلق غيرها حتى تُحصد
            busy_until.wait()
            val.pop("_reap", None)
        with self.lock:
            it["busy"] = False


def _run_reaped(argv, timeout, cwd):
    """مثل run_bounded لكن يُعيد حدث الحصاد حتى لا تتراكم عمليات git.exe/tasklist.exe بطيئة."""
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True, close_fds=True)
    except OSError as exc:
        return {"error": str(exc)[:200]}
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        done = threading.Event()

        def reap():
            try:
                proc.communicate()
            finally:
                done.set()
        threading.Thread(target=reap, daemon=True).start()
        return {"error": f"timeout {timeout:g}s", "_reap": done}
    return {"rc": proc.returncode, "out": out.decode("utf-8", "replace").replace("\r", ""),
            "err": err.decode("utf-8", "replace").replace("\r", "")[-300:]}


def _git_status(root: str) -> dict:
    r = _run_reaped([GIT_BIN, "--no-optional-locks", "status", "-s"], 3, root)
    if "error" in r:
        return r
    if r["rc"] != 0:
        return {"error": r["err"].strip()[:200] or f"exit {r['rc']}"}
    files = []
    for ln in r["out"].splitlines():
        if len(ln) > 3:
            files.append({"code": ln[:2], "path": ln[3:].strip().strip('"')})
    return {"files": files[:200], "count": len(files)}


def _tasklist(_key) -> dict:
    r = _run_reaped(["tasklist.exe", "/FI", "IMAGENAME eq python.exe", "/FO", "CSV", "/NH"], 3, "/mnt/c")
    if "error" in r:
        return r
    procs = []
    for ln in r["out"].splitlines():
        cells = [c.strip('"') for c in ln.split('","')]
        if len(cells) >= 2 and cells[0].lower().strip('"') == "python.exe":
            procs.append({"pid": cells[1], "mem": cells[4].strip('"') if len(cells) > 4 else ""})
    return {"python": procs, "count": len(procs)}


GIT_CACHE = BgCache(10, _git_status)
TASKLIST_CACHE = BgCache(10, _tasklist)
_cpu_samples: dict = {}
_activity_locks: dict = {}
_activity_last: dict = {}


def _proc_children() -> dict:
    kids: dict = {}
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            st = _proc_stat(pid)
            if st:
                kids.setdefault(st[0], []).append(int(pid))
    return kids


def claude_pulse(loop_pid: int, claude_bin: str = "") -> Optional[dict]:
    """أحدث عملية claude بين ذرية الحلقة: CPU (منذ آخر عيّنة) ومدة التشغيل.
    v3: الحلقة تثبّت المسار المطلق (readlink -f)، فقد يكون اسم الملف claude.exe أو رقم إصدار: يُطابق claude_bin أيضاً."""
    kids = _proc_children()
    stack, desc = [loop_pid], []
    while stack:
        for c in kids.get(stack.pop(), []):
            desc.append(c)
            stack.append(c)
    best = None
    for pid in desc:
        try:
            argv = [a.decode("utf-8", "replace") for a in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if a]
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            continue
        if not argv or not any(os.path.basename(a) in ("claude", "claude.exe") or (claude_bin and a == claude_bin)
                               for a in argv[:2]):
            continue
        if "-p" not in argv:
            continue
        rest = stat[stat.rindex(")") + 2:].split()
        start = int(rest[19])
        if best is None or start > best[1]:
            best = (pid, start, int(rest[11]) + int(rest[12]), rest[0])
    if best is None:
        return None
    pid, start, ticks, state = best
    hz = os.sysconf("SC_CLK_TCK")
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    elapsed = max(0.0, uptime - start / hz)
    now = time.monotonic()
    prev = _cpu_samples.get(pid)
    _cpu_samples[pid] = (ticks, now)
    if prev and now > prev[1]:
        cpu = 100.0 * (ticks - prev[0]) / hz / (now - prev[1])
    else:
        cpu = 100.0 * ticks / hz / elapsed if elapsed > 0 else 0.0
    try:
        rss_kb = int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
    except (OSError, ValueError, IndexError):
        rss_kb = None
    return {"pid": pid, "cpu_percent": round(cpu, 1), "uptime_seconds": int(elapsed), "state": state,
            "rss_mb": round(rss_kb / 1024, 1) if rss_kb else None, "cpu_seconds": round(ticks / hz, 1)}


STATE_KEYS = ("run_id", "pid", "task", "task_slug", "spec", "status", "step", "phase", "account", "model",
              "tasks_done", "runs", "limit_hits", "auto_decisions", "wait_seconds", "cooldown_until", "stop_reason",
              "exit_code", "ended", "updated", "decision_id", "decision_class", "migration_report", "auto_decide",
              "allow_migrations", "dry_run", "started", "claude_bin", "claude_version", "node_version",
              "regression", "autonomous", "review_mode", "cur_exec_model", "escalate_exec", "sensitivity", "db_backups",
              "battery_status", "max_tasks")


def pid_alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True


@app.get("/api/projects/{pid}/activity")
def project_activity(pid: str):
    t0 = time.monotonic()
    deadline = t0 + 2.6                                          # المهلة الكلية 3ث مع هامش
    lk = _activity_locks.setdefault(pid, threading.Lock())
    if not lk.acquire(blocking=False):                           # طلب واحد في كل مرة
        return dict(_activity_last.get(pid) or {"ok": True}, busy=True)
    try:
        out: dict = {"ok": True, "partial": False, "errors": {}}
        try:
            root = Path(get_project(pid)["path"])
        except HTTPException:
            raise
        try:
            st = read_loop_state(root) or {}
            out["state"] = {k: st.get(k) for k in STATE_KEYS if k in st}
            out["state"]["pid_alive"] = pid_alive(st.get("pid")) if st.get("pid") else False
            latest = latest_loop_log(root)
            out["latest_run"] = latest[:-len("_loop.log")] if latest else None
            cu = st.get("cooldown_until")
            if cu:
                try:
                    u = datetime.fromisoformat(cu)
                    out["state"]["cooldown_seconds"] = max(0, int(u.timestamp() - time.time()))
                    out["state"]["cooldown_hhmm"] = u.astimezone().strftime("%H:%M")
                except ValueError:
                    pass
        except Exception as exc:                               # noqa: BLE001
            out["errors"]["state"] = str(exc)[:200]
        try:
            loop = find_loop(root)
            out["loop"] = loop
        except Exception as exc:                               # noqa: BLE001
            loop = None
            out["errors"]["loop"] = str(exc)[:200]
        try:
            lp = loop["pid"] if loop else None
            out["claude"] = claude_pulse(lp, str((out.get("state") or {}).get("claude_bin") or "")) if lp else None
        except Exception as exc:                               # noqa: BLE001
            out["errors"]["claude"] = str(exc)[:200]
        try:                                                     # v3: بطاقة التقدّم في الطلب نفسه (كاش)
            out["progress"] = tasks_progress(root, max(0.5, min(1.5, deadline - time.monotonic())))
        except Exception as exc:                               # noqa: BLE001
            out["progress"] = {"available": False, "reason": str(exc)[:200]}
        for name, cache, key in (("python_tests", TASKLIST_CACHE, "all"), ("git", GIT_CACHE, str(root))):
            try:
                val, meta = cache.get(key, max(0.0, deadline - time.monotonic()))
                if val is None:
                    out[name] = None
                    out["errors"][name] = "pending"
                elif "error" in val:
                    out[name] = None
                    out["errors"][name] = val["error"]
                else:
                    out[name] = dict(val, **meta)
            except Exception as exc:                           # noqa: BLE001
                out["errors"][name] = str(exc)[:200]
        out["partial"] = bool(out["errors"])
        out["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
        _activity_last[pid] = out
        return out
    finally:
        lk.release()


# ══ v3: تقدّم بنود المهمة الحالية ════════════════════════════════════════════════════════════════════════
# المنطق كله في handoff_tool.py tasks-progress؛ هنا كاش في الذاكرة بمفتاح (المسار، mtime) لـ HANDOFF.md و tasks.md،
# فلا يُعاد التحليل كل 5ث. نتيجة available=false تُكاش 30ث فقط (قد يظهر الملف لاحقاً).
_progress_cache: dict = {}
_progress_lock = threading.Lock()
PROGRESS_FAIL_TTL = 30.0


def _mtime(path) -> Optional[float]:
    try:
        return os.stat(path).st_mtime
    except (OSError, TypeError, ValueError):
        return None


def tasks_progress(root: Path, timeout: float = 3.0) -> dict:
    """لا ترفع أبداً: أي فشل (مهلة، خطأ) ⇒ available=false بسبب عربي."""
    try:
        key = str(root)
        h_mtime = _mtime(root / "HANDOFF.md")
        with _progress_lock:
            hit = _progress_cache.get(key)
        if hit:
            val, hm, tpath, tm, ts = hit
            if hm == h_mtime and (val.get("available") or time.monotonic() - ts < PROGRESS_FAIL_TTL):
                if not tpath or _mtime(tpath) == tm:
                    return dict(val, cached=True)
        res = ht(root, "tasks-progress", "--project", str(root), timeout=max(0.5, timeout))
        if "error" in res or "available" not in res:
            why = str(res.get("error") or "مخرج غير متوقع")
            return {"available": False, "reason": "تعذّرت قراءة تقدّم البنود: " + ("انتهت المهلة" if "timeout" in why else why[:160])}
        with _progress_lock:
            _progress_cache[key] = (res, h_mtime, res.get("path"), res.get("mtime"), time.monotonic())
        return dict(res, cached=False)
    except Exception as exc:                                       # noqa: BLE001 — لا 500 أبداً
        return {"available": False, "reason": f"خطأ داخلي في قراءة التقدّم: {exc.__class__.__name__}"}


@app.get("/api/projects/{pid}/tasks-progress")
def project_tasks_progress(pid: str):
    try:
        root = Path(get_project(pid)["path"])
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        return {"available": False, "reason": f"تعذّرت قراءة قائمة المشاريع: {exc.detail}"}
    return tasks_progress(root, 3.0)


def latest_live_log(project: Path) -> Optional[str]:
    names = [x["name"] for x in list_logs(project) if x["name"].endswith("_live.log")]
    return names[0] if names else None


# ══ 3. بطاقة حسم القرار ══════════════════════════════════════════════════════════════════════════════════
ARBITER_RE = re.compile(r"arbiter verdict for (\S+) is (\S+) — goes to the owner[^:]*:\s*(.*)$", re.S)


def migration_report(root: Path, rel: str) -> Optional[dict]:
    if not rel or not re.fullmatch(r"\.claude/logs/[A-Za-z0-9._-]+_migscan\.json", rel):
        return None
    d = read_json_file(root / rel)
    if not isinstance(d, dict):
        return {"file": rel, "error": "تعذّرت قراءة التقرير"}
    keep = {k: d.get(k) for k in ("allowed", "mode", "files", "actual", "declared", "reasons", "operations",
                                  "sql_problems", "sqlmigrate", "free_code") if k in d}
    return {"file": rel, **keep}


@app.get("/api/projects/{pid}/decision")
def decision_card(pid: str):
    p = get_project(pid)
    root = Path(p["path"])
    hf = root / "HANDOFF.md"
    if not hf.is_file():
        return {"show": False, "reason": "no HANDOFF.md"}
    running = bool(find_loop(root)) or loop_lock_held(root)
    m3 = ht(root, "markers", "--section", "3", handoff=hf)
    m4 = ht(root, "markers", "--section", "4", handoff=hf)
    errors = {k: v["error"] for k, v in (("markers3", m3), ("markers4", m4)) if "error" in v}
    items = []
    for sec, m in ((3, m3), (4, m4)):
        for mk in m.get("markers") or []:
            item = {"section": sec, "kind": mk["kind"], "id": mk.get("id") or "", "line": mk["line"], "text": mk["text"]}
            if mk["kind"] == "OWNER-DECISION" and item["id"]:
                t = ht(root, "decision-text", "--id", item["id"], handoff=hf)
                item["full_text"] = t.get("text") or ""
            items.append(item)
    state = read_loop_state(root) or {}
    reason = str(state.get("stop_reason") or "")
    arb = None
    am = ARBITER_RE.search(reason)
    if am:
        arb = {"id": am.group(1), "verdict": am.group(2), "why": am.group(3).strip()}
    mig = None
    if "migration" in reason.lower() or "P-5" in reason:
        mig = migration_report(root, str(state.get("migration_report") or ""))
        if mig is None:
            mm = re.search(r"(\.claude/logs/[A-Za-z0-9._-]+_migscan\.json)", reason)
            mig = migration_report(root, mm.group(1)) if mm else None
    suggestion = None
    if any(i["kind"] == "OWNER-DECISION" for i in items):
        ns = ht(root, "next-status", handoff=hf, timeout=25)
        suggestion = ns if "error" in ns else {k: ns.get(k) for k in ("status", "before_tag", "before_tag_exists",
                                                                         "commits_since_before", "base", "commits_since_base")}
    info = ht(root, "read", handoff=hf)
    return {
        "show": bool(items) and not running, "running": running, "items": items, "errors": errors,
        "status": info.get("status"), "spec": info.get("spec"), "task_key": info.get("task_key"),
        "stop_reason": reason, "arbiter": arb, "migration": mig, "suggestion": suggestion,
        "resume_settings": p["defaults"], "statuses": list(STATUSES),
    }


class DecisionIn(BaseModel):
    line: int = Field(..., ge=1)
    kind: Literal["OWNER-DECISION", "BLOCKED", "STOP-POINT"]
    id: str
    text: str = Field(..., min_length=1, max_length=20000)
    status: Literal["READY_FOR_CODE", "READY_FOR_REVIEW", "NEEDS_FIX", "IDLE"]
    resume: bool = False


@app.post("/api/projects/{pid}/decision")
def decision_apply(pid: str, body: DecisionIn):
    p = get_project(pid)
    root = Path(p["path"])
    hf = root / "HANDOFF.md"
    did = body.id.strip()
    if not DECISION_ID_RE.match(did):
        raise HTTPException(400, "المعرّف يجب أن يكون بالشكل ‎<حروف>-<رقم>[.<رقم>]‎ مثل E-8.1")
    if not body.text.strip():
        raise HTTPException(400, "رد المالك فارغ")
    if not hf.is_file():
        raise HTTPException(409, "لا يوجد HANDOFF.md")
    if find_loop(root):
        raise HTTPException(409, "الحلقة تعمل الآن — لا يُكتب القرار أثناء التشغيل")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    ensure_private_dir(TMP_DIR)
    txt = TMP_DIR / f"owner-{pid}-{stamp}.txt"
    nsf = TMP_DIR / f"next-{pid}-{stamp}.json"
    with LoopLock(root):
        if find_loop(root):
            raise HTTPException(409, "الحلقة تعمل الآن — لا يُكتب القرار أثناء التشغيل")
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        backup = BACKUPS_DIR / f"HANDOFF.{pid}.{stamp}.md"
        backup.write_bytes(hf.read_bytes())
        try:
            txt.write_text(body.text, encoding="utf-8")
            args = ["apply-decision", "--by", "owner", "--id", did, "--line", str(body.line), "--status", body.status,
                    "--text-file", str(txt), "--decisions-log", str(logs_dir(root) / "decisions.jsonl"),
                    "--run-id", f"hub-{stamp}"]
            if body.kind == "OWNER-DECISION":
                ns = ht(root, "next-status", handoff=hf, timeout=25)
                if "error" not in ns:
                    nsf.write_text(json.dumps(ns, ensure_ascii=False), encoding="utf-8")
                    args += ["--next-status-json", str(nsf)]
            res = ht(root, *args, handoff=hf, timeout=30)
        finally:
            for f in (txt, nsf):
                try:
                    f.unlink()
                except OSError:
                    pass
    if "error" in res:
        raise HTTPException(409, f"handoff_tool رفض القرار: {res['error']}")
    out = {"applied": res, "backup": str(backup), "resumed": False}
    if body.resume:
        left = [mk for sec in (3, 4) for mk in (ht(root, "markers", "--section", str(sec), handoff=hf).get("markers") or [])]
        if left:
            out["resume_skipped"] = f"بقيت علامات مفتوحة ({', '.join(m['kind'] + ((' ' + m['id']) if m.get('id') else '') for m in left)}) — لم تُستأنف الحلقة"
        else:
            try:
                settings = LoopSettings(**p["defaults"])
                out["loop"] = start_loop(p, settings)
                out["resumed"] = True
            except HTTPException as exc:
                out["resume_skipped"] = f"لم تُستأنف الحلقة: {exc.detail}"
    return out


# ══ v4: فحص الإقلاع، الأرقام، اعتماد الهجرات من المالك ══════════════════════════════════════════════════════
@app.post("/api/projects/{pid}/preflight")
def project_preflight(pid: str):
    """§7 — the loop's start-up check, read-only, run before «تشغيل تلقائي كامل» (no model, at most 300 s)."""
    p = get_project(pid)
    root = Path(p["path"])
    d = {**DEFAULT_SETTINGS, **(p.get("defaults") or {})}
    models = ",".join(dict.fromkeys(m for m in (d.get("auto_exec_model"), d.get("auto_review_model"), d.get("auto_non_critical_model"),
                                                 d.get("auto_critical_model"), "claude-fable-5-2" if d.get("auto_escalate", True) else "") if m))
    args = ["preflight", "--allow-migrations", "auto", "--models", models, "--models-probe", str(MODELS_PROBE),
            "--model-checks", str(CHECKS_FILE), "--lock-file", str(loop_lock_path(root))]
    res = ht(root, *args, handoff=root / "HANDOFF.md", timeout=300)
    return res


def _metrics_rows() -> list[dict]:
    f = DATA_DIR / "metrics.jsonl"
    rows = []
    if f.is_file():
        for raw in f.read_bytes()[-MAX_TEXT_BYTES:].split(b"\n"):
            try:
                d = json.loads(raw.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(d, dict):
                rows.append(d)
    return rows


@app.get("/api/metrics")
def metrics_table():
    """§9.3 «الأرقام»: data/metrics.jsonl grouped by (implementer model, review mode) — no charts."""
    groups: dict = {}
    for r in _metrics_rows():
        k = (str(r.get("exec_model") or "—"), str(r.get("review_mode") or "—"))
        g = groups.setdefault(k, {"exec_model": k[0], "review_mode": k[1], "tasks": 0, "minutes": 0.0, "rounds": 0, "escalated": 0, "accepted": 0})
        g["tasks"] += 1
        g["minutes"] += float(r.get("minutes") or 0)
        g["rounds"] += int(r.get("rounds") or 0)
        g["escalated"] += 1 if r.get("escalations") else 0
        g["accepted"] += 1 if r.get("accepted_by") else 0
    out = []
    for g in groups.values():
        n = g["tasks"] or 1
        out.append({**g, "avg_minutes": round(g["minutes"] / n, 1), "avg_rounds": round(g["rounds"] / n, 2),
                    "escalated_pct": round(100.0 * g["escalated"] / n, 1)})
    out.sort(key=lambda x: (-x["tasks"], x["exec_model"]))
    return {"groups": out, "rows": len(_metrics_rows())}


class P5In(BaseModel):
    resume: bool = False


@app.get("/api/projects/{pid}/p5-files")
def p5_files(pid: str):
    root = Path(get_project(pid)["path"])
    return ht(root, "p5-files", handoff=root / "HANDOFF.md", timeout=30)


@app.post("/api/projects/{pid}/p5-approve")
def p5_approve(pid: str, body: P5In):
    """§4.1-6: the owner approves the migration files of the open P-5 stop point exactly as they are now (sha256[:12]).
    The loop then gives the P-5 step its token; a file that changes afterwards voids the approval."""
    p = get_project(pid)
    root = Path(p["path"])
    hf = root / "HANDOFF.md"
    if not hf.is_file():
        raise HTTPException(409, "لا يوجد HANDOFF.md")
    if find_loop(root):
        raise HTTPException(409, "الحلقة تعمل الآن — لا يُكتب الاعتماد أثناء التشغيل")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    with LoopLock(root):
        if find_loop(root):
            raise HTTPException(409, "الحلقة تعمل الآن")
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        backup = BACKUPS_DIR / f"HANDOFF.{pid}.{stamp}.md"
        backup.write_bytes(hf.read_bytes())
        res = ht(root, "p5-approve", "--by", "owner", "--status", "READY_FOR_REVIEW", "--decisions-log",
                 str(logs_dir(root) / "decisions.jsonl"), "--run-id", f"hub-{stamp}", handoff=hf, timeout=60)
    if "error" in res:
        raise HTTPException(409, f"handoff_tool رفض الاعتماد: {res['error']}")
    out = {"applied": res, "backup": str(backup), "resumed": False}
    if body.resume:
        try:
            settings = LoopSettings(**{**(p.get("defaults") or {}), "autonomous": False})
            out["loop"] = start_loop(p, settings)
            out["resumed"] = True
        except HTTPException as exc:
            out["resume_skipped"] = f"لم تُستأنف الحلقة: {exc.detail}"
    return out


# ══ 5. سجل القرارات التلقائية ════════════════════════════════════════════════════════════════════════════
@app.get("/api/projects/{pid}/decisions")
def decisions_list(pid: str):
    root = Path(get_project(pid)["path"])
    f = logs_dir(root) / "decisions.jsonl"
    rows, bad = [], 0
    if f.is_file():
        data = f.read_bytes()[-MAX_TEXT_BYTES:]
        for raw in data.split(b"\n"):
            raw = raw.strip()
            if not raw:
                continue
            try:
                d = json.loads(raw.decode("utf-8"))
            except ValueError:
                bad += 1
                continue
            if isinstance(d, dict):
                rows.append({k: d.get(k) for k in ("ts", "run_id", "spec", "id", "key", "by", "model", "model_tag", "class",
                                                   "verdict", "decision_ar", "rationale_ar", "evidence", "constraints",
                                                   "next_status", "task_key", "marker", "suggested_status")})
    rows.reverse()
    state = read_loop_state(root) or {}
    last_run = state.get("run_id")
    running = bool(find_loop(root))
    summaries = sorted((x.name[:-len("_summary.md")] for x in logs_dir(root).glob("*_summary.md")
                        if RUN_ID_RE.match(x.name[:-len("_summary.md")])), reverse=True) if logs_dir(root).is_dir() else []
    last_run_auto = sum(1 for r in rows if r.get("run_id") == last_run and r.get("by") != "owner")
    return {"decisions": rows, "bad_lines": bad, "last_run": last_run, "running": running,
            "last_run_auto": last_run_auto, "summaries": summaries[:30]}


@app.get("/api/projects/{pid}/summary/{run}")
def run_summary(pid: str, run: str):
    if not RUN_ID_RE.match(run):
        raise HTTPException(400, "معرّف تشغيل غير صالح")
    f = logs_dir(Path(get_project(pid)["path"])) / f"{run}_summary.md"
    if not f.is_file():
        raise HTTPException(404, "لا يوجد ملخص لهذا التشغيل")
    return {"run": run, "content": read_text(f)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")
