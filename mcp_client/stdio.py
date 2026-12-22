"""نقل stdio: خادم MCP عملية فرعية، رسالة JSON في كل سطر على stdin/stdout، و stderr سجلٌّ يُحتفظ بذيله للتشخيص.

بلا صدفة (‎shell=False‎)، ببيئة دنيا لا ترث أسرار اللوحة (المتغيرات الأساسية + ما حدده المالك لهذا الخادم)، وفي مجموعة
عمليات مستقلة تُنهى كلها عند الإغلاق. خوادم ويندوز (‎npx.cmd‎، ‎C:\\…‎) تُشغَّل من WSL عبر ‎cmd.exe /c‎ (OD-003.12)."""
from __future__ import annotations

import collections
import json
import os
import shutil
import signal
import subprocess
import threading
from typing import Optional

from .protocol import McpError, Transport

# ما يلزم ليجد الخادم مفسّره ومجلداته؛ لا شيء من مفاتيح اللوحة أو مزوّديها يمر
BASE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR", "TZ", "XDG_RUNTIME_DIR",
            "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "NVM_DIR", "WSL_DISTRO_NAME", "WSL_INTEROP")
MAX_LINE = 8 * 1024 * 1024
STDERR_TAIL = 2000


def child_env(extra: Optional[dict], windows: bool = False) -> dict:
    env = {k: os.environ[k] for k in BASE_ENV if k in os.environ}
    extra = {str(k): str(v) for k, v in (extra or {}).items()}
    env.update(extra)
    if windows and extra:               # WSL ⇒ ويندوز: المتغيرات المسماة في WSLENV وحدها تعبر
        env["WSLENV"] = ":".join(extra)
    return env


def scrub(text: str, secrets) -> str:
    for s in secrets or ():
        if s and len(str(s)) >= 4:
            text = text.replace(str(s), "•••")
    return text


class StdioTransport(Transport):
    def __init__(self, command: str, args=(), env: Optional[dict] = None, cwd: Optional[str] = None, windows: bool = False):
        super().__init__()
        self.argv = (["cmd.exe", "/c"] if windows else []) + [str(command)] + [str(a) for a in args or ()]
        self.env, self.cwd = child_env(env, windows), cwd or None
        self.secrets = [v for v in (env or {}).values()]
        self.proc: Optional[subprocess.Popen] = None
        self.wlock = threading.Lock()
        self.err: collections.deque = collections.deque(maxlen=40)
        self.closing = False

    def start(self) -> None:
        exe = shutil.which(self.argv[0], path=self.env.get("PATH"))
        if exe is None:
            raise McpError(f"أمر خادم MCP غير موجود في PATH: {self.argv[0]}", "config")
        if self.cwd and not os.path.isdir(self.cwd):
            raise McpError(f"مجلد عمل خادم MCP غير موجود: {self.cwd}", "config")
        try:
            self.proc = subprocess.Popen([exe] + self.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         env=self.env, cwd=self.cwd, shell=False, start_new_session=True)
        except OSError as e:
            raise McpError(f"تعذّر تشغيل خادم MCP ({self.argv[0]}): {e.strerror or e}", "config")
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _tail(self) -> str:
        text = scrub(b"".join(self.err).decode("utf-8", "replace").strip()[-STDERR_TAIL:], self.secrets)
        return f" — آخر ما كتبه: {text}" if text else ""

    def _read_out(self) -> None:
        p = self.proc
        try:
            while True:
                line = p.stdout.readline(MAX_LINE + 1)
                if not line:
                    break
                if len(line) > MAX_LINE and not line.endswith(b"\n"):
                    self.inbox.put(McpError("رسالة من خادم MCP تجاوزت الحد الأقصى للحجم", "protocol"))
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    self.push(json.loads(line.decode("utf-8", "replace")))
                except ValueError:
                    continue                    # سطر ليس JSON (خادم يطبع سجلاً على stdout): يُتجاهل
        except (OSError, ValueError):
            pass
        if not self.closing:
            code = p.poll()
            self.inbox.put(McpError(f"انتهت عملية خادم MCP{'' if code is None else f' (خروج {code})'}{self._tail()}", "closed"))

    def _read_err(self) -> None:
        try:
            for line in iter(self.proc.stderr.readline, b""):
                self.err.append(line[-STDERR_TAIL:])
        except (OSError, ValueError):
            pass

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def send(self, msg: dict, timeout: float) -> None:
        data = (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with self.wlock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError, AttributeError):
                raise McpError(f"عملية خادم MCP لا تستقبل (انتهت؟){self._tail()}", "closed")

    def close(self) -> None:
        p, self.closing = self.proc, True
        if p is None:
            return
        try:
            p.stdin.close()
        except (OSError, ValueError):
            pass
        for sig in (None, signal.SIGTERM, signal.SIGKILL):      # مهلة للخروج بإغلاق stdin، ثم إنهاء المجموعة كلها
            if sig is not None:
                try:
                    os.killpg(p.pid, sig)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            try:
                p.wait(1.5)
                break
            except subprocess.TimeoutExpired:
                continue
        try:                                    # أحفاد بقوا بعد خروج القائد (npx ⇒ node)
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        for f in (p.stdout, p.stderr):
            try:
                f.close()
            except (OSError, ValueError):
                pass
