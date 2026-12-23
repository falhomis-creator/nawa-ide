"""طرفية مساحة العمل (المواصفة 004، FR-111): جلسات PTY حقيقية في جذر مسموح، بمخزن حلقي ومشتركين وحدود وكنس.

- التوليد (OD-004.8): ‎pty.openpty‎ ثم ‎subprocess.Popen‎ بجلسة جديدة وقفّاز صغير يثبّت الطرفية الحاكمة ثم ‎exec‎.
  لا ‎pty.fork‎ ولا ‎preexec_fn‎: الخادم متعدد الخيوط.
- خيط قارئ واحد لكل جلسة يغذّي المخزن الحلقي والمشتركين؛ النقلان (WebSocket و SSE) في ‎routes.py‎ مشتركان عاديان هنا.
- الصدفة وبيئتها (OD-004.11) من الخادم وحده: لا argv ولا متغيرات بيئة من العميل. البيئة منزوعة أسرار الخادم.
- هذه الوحدة لا تعرف الشبكة ولا الحراسة: من يصل إليها مرّ على ‎guard.py‎ في المسارات.
"""
from __future__ import annotations

import fcntl
import importlib.util
import os
import pty
import re
import secrets
import select
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
from collections import deque
from typing import Callable, Optional

import project_tools as ptools

from . import termtext
from .roots import Roots, WorkspaceError

MAX_SESSIONS = 8
RING_MAX = 256 * 1024            # آخر ما يُحفظ من مخرج الجلسة
INPUT_MAX = 64 * 1024            # رسالة إدخال واحدة
SUB_MAX = 1024 * 1024            # ما ينتظر مشتركاً واحداً قبل فصله (يعيد الاتصال من المخزن)
IDLE_SECONDS = 60 * 60           # بلا متصل وبلا إدخال
EXITED_KEEP = 10 * 60            # بقاء الجلسة المنتهية في القائمة
WRITE_TIMEOUT = 2.0
CLOSE_GRACE = 1.5                # بين ‎HUP‎ و ‎KILL‎
DRAIN = 0.3                      # قراءة ما بقي بعد خروج الصدفة
SWEEP_EVERY = 30.0
MENTION_LINES = 200              # آخر أسطر ‎@terminal‎
SELECTION_MAX = 64 * 1024        # محارف التحديد المودَع
SID_RE = re.compile(r"[0-9a-f]{16}")
COLS, ROWS = (2, 500), (1, 300)
SIGNALS = {"INT": signal.SIGINT, "TERM": signal.SIGTERM, "KILL": signal.SIGKILL, "HUP": signal.SIGHUP}
INTERACTIVE_KEYS = ("GIT_TERMINAL_PROMPT", "GIT_PAGER", "PAGER", "NO_COLOR", "WSLENV")   # ما يضبطه ‎_cmd_env‎ للأوامر غير التفاعلية
TRAMPOLINE = ("import fcntl, os, sys, termios\n"
              "try:\n"
              "    fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
              "except OSError:\n"
              "    pass\n"
              "os.execvp(sys.argv[1], sys.argv[1:])\n")


def websocket_available() -> bool:
    """هل في البيئة مكتبة يخدم بها uvicorn ترقية WebSocket؟ (غيابها ⇒ نقل SSE وحده)."""
    return any(importlib.util.find_spec(m) is not None for m in ("websockets", "wsproto"))


def clamp(value, bounds: tuple, default: int) -> int:
    try:
        return max(bounds[0], min(bounds[1], int(value)))
    except (TypeError, ValueError):
        return default


def shell_path() -> str:
    """‎$SHELL‎ إن ورد في ‎/etc/shells‎ وكان قابلاً للتنفيذ، وإلا ‎/bin/bash‎ ثم ‎/bin/sh‎."""
    want = os.environ.get("SHELL", "")
    try:
        with open("/etc/shells", encoding="utf-8") as fh:
            listed = {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}
    except OSError:
        listed = set()
    for cand in ([want] if want in listed else []) + ["/bin/bash", "/bin/sh"]:
        if os.path.isabs(cand) and os.access(cand, os.X_OK):
            return cand
    return "/bin/sh"


def shell_env() -> dict:
    """بيئة الصدفة: قاعدة نزع الأسرار القائمة (‎_cmd_env‎)، ثم إعادة ما عطّلته تلك للأوامر غير التفاعلية."""
    env = ptools._cmd_env()
    for k in INTERACTIVE_KEYS:
        env.pop(k, None)
        if k in os.environ:
            env[k] = os.environ[k]
    env.update(TERM="xterm-256color", COLORTERM="truecolor", NAWA_TERMINAL="1")
    return env


class Subscriber:
    """طابور مشترك واحد. ‎push‎ من الخيط القارئ، و ‎drain‎ من النقل؛ ‎wake‎ ينبّه النقل (آمن بين الخيوط)."""

    def __init__(self, wake: Optional[Callable[[], None]] = None, limit: Optional[int] = None):
        self.items: deque = deque()
        self.pending = 0
        self.limit = limit or SUB_MAX
        self.lock = threading.Lock()
        self.wake = wake
        self.closed = False

    def push(self, kind: str, data=b"") -> bool:
        """⇒ False إن فُصل المشترك (بطيء: تراكم فوق الحد) فيُزال من الجلسة."""
        with self.lock:
            if self.closed:
                return False
            if kind == "output" and self.pending + len(data) > self.limit:
                self.items.clear()
                self.items.append(("lagged", b""))
                self.pending, self.closed = 0, True
            else:
                self.items.append((kind, data))
                if kind == "output":
                    self.pending += len(data)
                elif kind == "exit":
                    self.closed = True
            alive = not self.closed or kind == "exit"
        if self.wake:
            try:
                self.wake()
            except Exception:        # noqa: BLE001 — حلقة النقل أُغلقت؛ الفصل يتولاه النقل نفسه
                pass
        return alive

    def drain(self) -> list:
        with self.lock:
            out = list(self.items)
            self.items.clear()
            self.pending = 0
        return out


class Session:
    def __init__(self, sid: str, root: str, argv: list, env: dict, cols: int, rows: int, title: str, ring_max: Optional[int] = None):
        self.id, self.root, self.title = sid, root, title
        self.cols, self.rows = cols, rows
        self.ring_max = ring_max or RING_MAX
        self.created = self.last_active = self.last_output = time.time()
        self.lock = threading.Lock()             # المخزن والمشتركون والحالة
        self.io = threading.Lock()               # الواصف الرئيس: كتابة وتحكم وإغلاق (فلا يُستعمل رقم واصف أُعيد تدويره)
        self.chunks: deque = deque()
        self.size = 0                            # بايتات المخزن الآن
        self.total = 0                           # كل ما خرج منذ البدء
        self.subs: list = []
        self.exit_code: Optional[int] = None
        self.exited_at: Optional[float] = None
        self.reason: Optional[str] = None        # سبب الإغلاق إن أغلقها الخادم (‎closed‎ / ‎idle‎ / ‎shutdown‎)
        self.selection: Optional[str] = None     # تحديد أودعته الواجهة للإشارة ‎@terminal:sel‎
        self._closing = False
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            self.proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, cwd=root, env=env, start_new_session=True, close_fds=True)
        except OSError:
            os.close(master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        self.master = master
        self.reader = threading.Thread(target=self._read_loop, daemon=True, name=f"nawa-term-{sid}")
        self.reader.start()

    # ── القراءة والنشر ──────────────────────────────────────────────────────────────────────────────
    def _read_loop(self) -> None:
        fd, drain_until = self.master, None
        while True:
            if drain_until is None and self.proc.poll() is not None:
                drain_until = time.monotonic() + DRAIN       # خرجت الصدفة: يُقرأ ما بقي ولا يُنتظر ابن في الخلفية
            wait = 0.25 if drain_until is None else max(0.0, min(0.05, drain_until - time.monotonic()))
            try:
                ready, _, _ = select.select([fd], [], [], wait)
            except (OSError, ValueError):
                break
            if ready:
                try:
                    data = os.read(fd, 65536)
                except BlockingIOError:
                    continue
                except OSError:                              # EIO: أُغلقت كل أطراف الطرفية
                    break
                if not data:
                    break
                self._publish(data)
            elif drain_until is not None:
                break
            if drain_until is not None and time.monotonic() >= drain_until:
                break
        if self.proc.poll() is None:                         # طرفية بلا أطراف مفتوحة وصدفتها حية: لا فائدة من بقائها
            self._kill(signal.SIGHUP)
            try:
                self.proc.wait(timeout=CLOSE_GRACE)
            except subprocess.TimeoutExpired:
                self._kill(signal.SIGKILL)
        code = self.proc.wait()
        with self.io:
            try:
                os.close(self.master)
            except OSError:
                pass
            self.master = -1
        with self.lock:
            self.exit_code, self.exited_at = code, time.time()
            subs, self.subs = self.subs, []
            for s in subs:
                s.push("exit", code)

    def _publish(self, data: bytes) -> None:
        with self.lock:
            self.chunks.append(data)
            self.size += len(data)
            self.total += len(data)
            self.last_output = time.time()
            while self.size > self.ring_max:
                over = self.size - self.ring_max
                head = self.chunks[0]
                if len(head) <= over:
                    self.chunks.popleft()
                    self.size -= len(head)
                else:
                    self.chunks[0] = head[over:]
                    self.size -= over
            self.subs = [s for s in self.subs if s.push("output", data)]

    def snapshot(self) -> bytes:
        with self.lock:
            return b"".join(self.chunks)

    def subscribe(self, sub: Subscriber) -> dict:
        """لقطة المخزن والاشتراك في خطوة واحدة: لا بايت يضيع بينهما ولا يتكرر."""
        with self.lock:
            snap = b"".join(self.chunks)
            state = {"snapshot": snap, "offset": self.total - self.size, "total": self.total, **self._state()}
            if self.exit_code is None:
                self.subs.append(sub)
            else:
                sub.push("exit", self.exit_code)
            self.last_active = time.time()
        return state

    def unsubscribe(self, sub: Subscriber) -> None:
        with self.lock:
            if sub in self.subs:
                self.subs.remove(sub)
            self.last_active = time.time()

    def _state(self) -> dict:
        return {"alive": self.exit_code is None, "exit_code": self.exit_code, "cols": self.cols, "rows": self.rows}

    def info(self) -> dict:
        with self.lock:
            out = {"id": self.id, "root": self.root, "title": self.title, "created": self.created, "last_active": self.last_active,
                   "clients": len(self.subs), "bytes": self.total, "selection": self.selection is not None, **self._state()}
            if self.reason:
                out["reason"] = self.reason
        return out

    # ── الإدخال والتحكم ─────────────────────────────────────────────────────────────────────────────
    def _gone(self) -> WorkspaceError:
        return WorkspaceError("الجلسة منتهية", 409)

    def write(self, data: bytes) -> int:
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise WorkspaceError("إدخال فارغ")
        if len(data) > INPUT_MAX:
            raise WorkspaceError(f"الإدخال أكبر من {INPUT_MAX // 1024}KB للرسالة الواحدة", 413)
        view, deadline = memoryview(bytes(data)), time.monotonic() + WRITE_TIMEOUT
        with self.io:
            if self.master < 0:
                raise self._gone()
            self.last_active = time.time()
            while view:
                try:
                    view = view[os.write(self.master, view):]
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise WorkspaceError("الطرفية لا تقرأ الإدخال (المخزن ممتلئ)", 409)
                    select.select([], [self.master], [], 0.1)
                except OSError:
                    raise self._gone()
        return len(data)

    def resize(self, cols, rows) -> dict:
        cols, rows = clamp(cols, COLS, self.cols), clamp(rows, ROWS, self.rows)
        with self.io:
            if self.master < 0:
                raise self._gone()
            try:
                fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))    # النواة ترسل ‎SIGWINCH‎
            except OSError:
                raise self._gone()
            self.cols, self.rows = cols, rows
        return {"cols": cols, "rows": rows}

    def signal(self, name) -> dict:
        """الإشارة إلى مجموعة عمليات الواجهة (ما يعمل الآن في الطرفية)، وإلا إلى مجموعة الصدفة."""
        sig = SIGNALS.get(str(name or "").upper())
        if sig is None:
            raise WorkspaceError("signal: " + " أو ".join(SIGNALS))
        with self.io:
            if self.master < 0 or self.proc.poll() is not None:
                raise self._gone()
            try:
                pgid = os.tcgetpgrp(self.master)
            except OSError:
                pgid = 0
            try:
                os.killpg(pgid if pgid > 1 else self.proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                raise self._gone()
        return {"signal": str(name).upper()}

    def _members(self) -> list:
        """عمليات جلسة الطرفية (كل ما تفرّع من الصدفة ولم يغادر جلستها)، من ‎/proc‎."""
        sid, out = self.proc.pid, []
        try:
            names = os.listdir("/proc")
        except OSError:
            return out
        for n in names:
            if n.isdigit():
                try:
                    if os.getsid(int(n)) == sid:
                        out.append(int(n))
                except (ProcessLookupError, PermissionError, OSError):
                    continue
        return out

    def _kill(self, sig) -> None:
        pids = self._members()
        if not pids and self.proc.poll() is None:
            pids = [self.proc.pid]
        for pid in pids:
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                continue

    def close(self, reason: str = "closed", grace: Optional[float] = None) -> None:
        """‎HUP‎ لكل عمليات الجلسة، ثم ‎KILL‎ لما بقي بعد المهلة. لا تبقى عملية حية من الجلسة."""
        if self.exit_code is None and not self._closing:
            self.reason = reason
        self._closing = True
        grace = CLOSE_GRACE if grace is None else grace
        self._kill(signal.SIGHUP)
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline and self._members():
            time.sleep(0.02)
        self._kill(signal.SIGKILL)
        self.reader.join(timeout=grace + 2)


class Manager:
    def __init__(self, roots: Roots, argv: Optional[list] = None):
        self.roots = roots
        self.argv = argv                         # للاختبار وحده (عملية Python بدل صدفة المالك)؛ لا يصل إليه أي مسار
        self.sessions: dict = {}
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._sweeper: Optional[threading.Thread] = None

    def _argv(self) -> list:
        return list(self.argv) if self.argv else [sys.executable, "-I", "-S", "-c", TRAMPOLINE, shell_path(), "-l"]

    def transports(self) -> dict:
        return {"websocket": websocket_available(), "sse": True}

    # ── الجلسات ─────────────────────────────────────────────────────────────────────────────────────
    def create(self, root, cols=80, rows=24, title=None) -> dict:
        r = self.roots.resolve(root)
        if title is not None and (not isinstance(title, str) or len(title) > 80 or any(ord(c) < 32 for c in title)):
            raise WorkspaceError("title: نص قصير (حتى 80 محرفاً)")
        self.sweep()
        with self.lock:
            if sum(1 for s in self.sessions.values() if s.exit_code is None) >= MAX_SESSIONS:
                raise WorkspaceError(f"بلغت حد الجلسات ({MAX_SESSIONS})؛ أغلق جلسة أولاً", 409)
            sid = secrets.token_hex(8)
            try:
                s = Session(sid, r["real"], self._argv(), shell_env(), clamp(cols, COLS, 80), clamp(rows, ROWS, 24),
                            (title or "").strip() or os.path.basename(r["real"]) or "terminal")
            except OSError as e:
                raise WorkspaceError(f"تعذّر فتح الطرفية ({e.strerror or e})", 409)
            self.sessions[sid] = s
            if self._sweeper is None or not self._sweeper.is_alive():
                self._stop.clear()
                self._sweeper = threading.Thread(target=self._sweep_loop, daemon=True, name="nawa-term-sweeper")
                self._sweeper.start()
        return s.info()

    def get(self, sid) -> Session:
        s = self.sessions.get(str(sid or ""))
        if s is None:
            raise WorkspaceError("جلسة طرفية غير موجودة", 404)
        return s

    def list(self, root=None) -> dict:
        self.sweep()
        real = self.roots.resolve(root)["real"] if root else None
        with self.lock:
            items = [s for s in self.sessions.values() if real is None or s.root == real]
        return {"terminals": [s.info() for s in items], "limit": MAX_SESSIONS, "transports": self.transports()}

    def write(self, sid, data: bytes) -> dict:
        return {"written": self.get(sid).write(data)}

    def resize(self, sid, cols, rows) -> dict:
        return self.get(sid).resize(cols, rows)

    def signal(self, sid, name) -> dict:
        return self.get(sid).signal(name)

    def buffer(self, sid) -> dict:
        s = self.get(sid)
        with s.lock:
            return {"id": s.id, "data": b"".join(s.chunks), "offset": s.total - s.size, "total": s.total, **s._state()}

    def subscribe(self, sid, sub: Subscriber) -> dict:
        return self.get(sid).subscribe(sub)

    def unsubscribe(self, sid, sub: Subscriber) -> None:
        s = self.sessions.get(str(sid or ""))
        if s is not None:
            s.unsubscribe(sub)

    def close(self, sid) -> dict:
        s = self.get(sid)
        s.close()
        with self.lock:
            self.sessions.pop(s.id, None)
        return {"closed": True, "id": s.id}

    # ── ‎@terminal‎: نص الجلسة للوكيل (FR-114) ─────────────────────────────────────────────────────────
    def select(self, sid, text) -> dict:
        """الواجهة تودع ما حدّده المالك في الطرفية؛ نص فارغ يمسحه."""
        s = self.get(sid)
        if text is not None and (not isinstance(text, str) or len(text) > SELECTION_MAX):
            raise WorkspaceError(f"text: نص التحديد (حتى {SELECTION_MAX // 1024}KB)", 413 if isinstance(text, str) else 400)
        s.selection = text or None
        return {"id": s.id, "selection": s.selection is not None, "chars": len(text or "")}

    def _pick(self, root, need_selection: bool) -> Session:
        real = os.path.realpath(ptools.local_path(str(root))) if root else None
        with self.lock:
            pool = [s for s in self.sessions.values() if (real is None or s.root == real) and (s.selection is not None or not need_selection)]
        if not pool:
            raise WorkspaceError("لا تحديد مودَع من الطرفية لهذا المشروع" if need_selection else "لا جلسة طرفية مفتوحة لهذا المشروع", 404)
        return max(pool, key=lambda s: (s.exit_code is None, max(s.last_active, s.last_output)))        # الحية أولاً ثم الأحدث نشاطاً

    def mention(self, value="", root=None, lines: int = MENTION_LINES) -> dict:
        """‎@terminal‎ (آخر جلسة نشطة للجذر) · ‎@terminal:<id>‎ · ‎@terminal:sel‎ · ‎@terminal:<id>:sel‎ ⇒ نص نظيف محجوب المفاتيح."""
        parts = [p for p in str(value or "").strip().lower().split(":") if p]
        want_sel = bool(parts) and parts[-1] == "sel"
        sid = ":".join(parts[:-1] if want_sel else parts)
        if sid and not SID_RE.fullmatch(sid):
            raise WorkspaceError("‎@terminal‎ تقبل: معرّف جلسة، أو sel، أو <id>:sel (أو بلا قيمة لآخر جلسة)")
        s = self.get(sid) if sid else self._pick(root, want_sel)
        if want_sel and s.selection is None:
            raise WorkspaceError("لا تحديد مودَع من هذه الطرفية", 404)
        raw = s.selection if want_sel else s.snapshot().decode("utf-8", "replace")
        rows, cut = termtext.clean(raw, max(1, int(lines or MENTION_LINES)))
        text, hidden = termtext.redact("\n".join(rows))
        return {"id": s.id, "title": s.title, "root": s.root, "text": text, "lines": len(rows), "truncated": cut, "selection": want_sel,
                "alive": s.exit_code is None, "redacted": hidden}

    def suggestions(self, root=None) -> list:
        """جلسات الجذر (الحية أولاً)، ومعها تحديداتها المودَعة ⇒ ‎[{value, label, hint}]‎."""
        real = os.path.realpath(ptools.local_path(str(root))) if root else None
        with self.lock:
            items = [s for s in self.sessions.values() if real is None or s.root == real]
        out = []
        for s in sorted(items, key=lambda s: (s.exit_code is not None, -max(s.last_active, s.last_output))):
            state = "حية" if s.exit_code is None else "منتهية"
            out.append({"value": s.id, "label": s.title, "hint": f"{state} · آخر {MENTION_LINES} سطراً"})
            if s.selection is not None:
                out.append({"value": s.id + ":sel", "label": s.title + " — التحديد", "hint": f"{len(s.selection):,} محرفاً"})
        return out

    # ── الكنس والإنهاء ──────────────────────────────────────────────────────────────────────────────
    def sweep(self, now: Optional[float] = None) -> dict:
        """الخاملة (بلا متصل وبلا إدخال) تُغلق، والمنتهية تُزال بعد مهلة بقائها."""
        now = time.time() if now is None else now
        with self.lock:
            items = list(self.sessions.values())
        idle, removed = [], []
        for s in items:
            with s.lock:
                exited, clients, last, since = s.exit_code is not None, len(s.subs), s.last_active, s.exited_at
            if exited and now - (since or now) >= EXITED_KEEP:
                removed.append(s.id)
            elif not exited and not clients and now - last >= IDLE_SECONDS:
                idle.append(s)
        for s in idle:
            s.close("idle")
        if removed:
            with self.lock:
                for sid in removed:
                    self.sessions.pop(sid, None)
        return {"idle": [s.id for s in idle], "removed": removed}

    def _sweep_loop(self) -> None:
        while not self._stop.wait(SWEEP_EVERY):
            self.sweep()
            with self.lock:
                if not self.sessions:
                    self._sweeper = None
                    return

    def close_all(self) -> None:
        self._stop.set()
        with self.lock:
            items, self.sessions = list(self.sessions.values()), {}
        for s in items:
            s.close("shutdown", grace=0.5)
