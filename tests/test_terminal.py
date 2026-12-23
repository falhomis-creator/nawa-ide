"""المواصفة 004 — طرفية مساحة العمل (‎workspace/terminal.py‎ و ‎guard.py‎ ومساراتهما)، offline كله.

الجلسات هنا عمليات Python صغيرة تمرّ على القفّاز نفسه الذي تمرّ عليه الصدفة، لا صدفة المالك ولا أوامره.

- Pty / Managing / Environment: FR-111 (AC-1.6): إدخال ومخرج، حجم، إشارة، إغلاق، مخزن حلقي، مشتركون، حدود، كنس، بيئة.
- TermText / Mention: FR-114 (AC-1.8): نص الطرفية النظيف، الحجب التقريبي، اختيار الجلسة والتحديد، والحقن في حالّ الإشارات.
- TicketsTest / Http / Sse / WebSocketAsgi: FR-112 و FR-113 (AC-1.7): المسارات، النقلان، ومصفوفة رفض WebSocket.
- RealSocket: دورة كاملة على مقبس حلقي مؤقت بخادم uvicorn ومكتبة ‎websockets‎ (يُتخطى إن غابت).

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_terminal‎
"""
import asyncio
import base64
import importlib.util
import json
import os
import signal
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HERE, HUB):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_workspace as tw  # noqa: E402
from workspace import guard, routes, terminal, termtext  # noqa: E402

PORT, SECRET, HUB_HEADER, asgi = tw.PORT, tw.SECRET, tw.HUB_HEADER, tw.asgi
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
T = "/api/workspace/terminals"

ECHO = r"""
import os, sys
print('ready cwd=%s tty=%s' % (os.getcwd(), os.isatty(0)), flush=True)
for line in sys.stdin:
    line = line.strip()
    print('got:%s size:%dx%d' % (line, *os.get_terminal_size(0)), flush=True)
    if line == 'quit':
        break
"""


def alive(pid: int) -> bool:
    """العملية حية فعلاً (الزومبي ليس حياً)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


class PtyBase(tw.Base):
    def setUp(self):
        super().setUp()
        self.term = self.ws.terminals
        self.addCleanup(self.term.close_all)
        p = mock.patch.object(terminal, "CLOSE_GRACE", 0.4)
        p.start()
        self.addCleanup(p.stop)

    def script(self, code: str) -> None:
        self.term.argv = [sys.executable, "-I", "-S", "-c", terminal.TRAMPOLINE, sys.executable, "-u", "-c", code]

    def start(self, code: str = ECHO, **kw) -> terminal.Session:
        self.script(code)
        return self.term.get(self.term.create(self.root, **kw)["id"])

    def text(self, s) -> str:
        return s.snapshot().decode("utf-8", "replace")

    def wait(self, s, needle: str, timeout: float = 8.0) -> str:
        end = time.time() + timeout
        while time.time() < end:
            out = self.text(s)
            if needle in out:
                return out
            time.sleep(0.02)
        self.fail(f"لم يظهر {needle!r} في مخرج الطرفية: {self.text(s)[-400:]!r}")

    def wait_exit(self, s, timeout: float = 8.0) -> int:
        end = time.time() + timeout
        while time.time() < end and s.exit_code is None:
            time.sleep(0.02)
        self.assertIsNotNone(s.exit_code, "الجلسة لم تنتهِ")
        return s.exit_code

    def wait_dead(self, *pids, timeout: float = 6.0) -> None:
        end = time.time() + timeout
        while time.time() < end and any(alive(p) for p in pids):
            time.sleep(0.03)
        self.assertEqual([p for p in pids if alive(p)], [], "عملية بقيت حية بعد الإغلاق")


class Pty(PtyBase):
    def test_input_is_executed_and_output_returns(self):
        s = self.start()
        out = self.wait(s, "ready")
        self.assertIn(f"cwd={self.root} tty=True", out)                                   # PTY حقيقي في جذر المشروع
        s.write(b"hello\n")
        self.wait(s, "got:hello size:80x24")
        s.write("مرحبا\n".encode())
        self.wait(s, "got:مرحبا")
        info = s.info()
        self.assertEqual((info["alive"], info["exit_code"], info["root"], info["title"], info["clients"]), (True, None, self.root, "proj", 0))
        s.write(b"quit\n")
        self.assertEqual(self.wait_exit(s), 0)
        self.assertEqual((s.info()["alive"], s.master), (False, -1))
        for call in (lambda: s.write(b"x"), lambda: s.resize(10, 10), lambda: s.signal("INT")):
            with self.assertRaises(tw.WorkspaceError) as cm:
                call()
            self.assertEqual(cm.exception.status, 409)
        self.assertIn("got:quit", self.text(s))                                          # المخزن يبقى بعد الخروج

    def test_the_trampoline_gives_a_controlling_terminal(self):
        s = self.start("import os\nfd = os.open('/dev/tty', os.O_RDWR)\nprint('ctty', os.getsid(0) == os.getpid(), os.tcgetpgrp(fd) == os.getpgrp(), flush=True)\n")
        self.wait(s, "ctty True True")
        self.assertEqual(self.wait_exit(s), 0)
        self.term.argv = None
        argv = self.term._argv()
        self.assertEqual((argv[:4], argv[4], argv[6:]), ([sys.executable, "-I", "-S", "-c"], terminal.TRAMPOLINE, ["-l"]))
        self.assertTrue(os.path.isabs(argv[5]) and os.access(argv[5], os.X_OK))
        src = Path(HUB, "workspace", "terminal.py").read_text(encoding="utf-8")
        for banned in ("pty.fork(", "preexec_fn=", "shell=True", "os.system", "forkpty"):           # OD-004.8 و G-05
            self.assertNotIn(banned, src, banned)

    def test_resize_reaches_the_process(self):
        s = self.start("import os, signal, time\n"
                       "show = lambda *a: print('size:%dx%d' % tuple(os.get_terminal_size(0)), flush=True)\n"
                       "signal.signal(signal.SIGWINCH, show)\nshow()\n"
                       "while True:\n    time.sleep(0.05)\n", cols=100, rows=30)
        self.wait(s, "size:100x30")
        self.assertEqual(s.resize(120, 40), {"cols": 120, "rows": 40})
        self.wait(s, "size:120x40")
        self.assertEqual(s.resize(99999, 0), {"cols": 500, "rows": 1})                    # مقيَّد بالحدود
        self.assertEqual(s.resize("x", None), {"cols": 500, "rows": 1})                   # غير رقمي ⇒ يبقى الحجم
        self.assertEqual((s.info()["cols"], s.info()["rows"]), (500, 1))

    def test_signals_go_to_the_foreground_process(self):
        s = self.start("import time\n"
                       "print('waiting', flush=True)\n"
                       "while True:\n"
                       "    try:\n        time.sleep(0.05)\n"
                       "    except KeyboardInterrupt:\n        print('interrupted', flush=True)\n")
        self.wait(s, "waiting")
        self.assertEqual(s.signal("int"), {"signal": "INT"})
        self.wait(s, "interrupted")
        self.assertIsNone(s.exit_code)                                                   # ‎INT‎ أوقف العمل لا الجلسة
        for bad in ("STOP", "", None, "9", "SIGKILL; rm"):
            with self.assertRaises(tw.WorkspaceError) as cm:
                s.signal(bad)
            self.assertEqual(cm.exception.status, 400)
        s.signal("TERM")
        self.assertEqual(self.wait_exit(s), -signal.SIGTERM)

    def test_close_leaves_no_process_alive(self):
        s = self.start("import os, signal, subprocess, sys, time\n"
                       "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"                                   # يتجاهل ‎HUP‎ ⇒ يحتاج ‎KILL‎
                       "kid = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGHUP, signal.SIG_IGN); time.sleep(600)'],"
                       " process_group=0)\n"                                                               # ابن في مجموعة عمليات أخرى
                       "print('pids %d %d' % (os.getpid(), kid.pid), flush=True)\n"
                       "while True:\n    time.sleep(0.05)\n")
        out = self.wait(s, "pids ")
        leader, kid = (int(x) for x in out.split("pids ")[1].split()[:2])
        self.assertEqual((leader, alive(leader), alive(kid)), (s.proc.pid, True, True))
        self.assertEqual(self.term.close(s.id), {"closed": True, "id": s.id})
        self.wait_dead(leader, kid)
        self.assertEqual((s.exit_code, s.reason, s.master), (-signal.SIGKILL, "closed", -1))
        self.assertEqual(self.term.list()["terminals"], [])
        with self.assertRaises(tw.WorkspaceError) as cm:
            self.term.close(s.id)
        self.assertEqual(cm.exception.status, 404)

    def test_the_ring_buffer_is_bounded_and_replayed(self):
        with mock.patch.object(terminal, "RING_MAX", 1000):
            s = self.start("import sys\nfor i in range(200):\n    print('line-%04d' % i + 'x' * 40)\nprint('THE-END', flush=True)\nsys.stdin.readline()\n")
            self.wait(s, "THE-END")
        buf = self.term.buffer(s.id)
        self.assertEqual((len(buf["data"]), buf["total"] > 9000, buf["offset"], buf["alive"]), (1000, True, buf["total"] - 1000, True))
        self.assertTrue(buf["data"].rstrip().endswith(b"THE-END"))
        self.assertNotIn(b"line-0000", buf["data"])                                      # الأقدم سقط
        sub = terminal.Subscriber()
        state = s.subscribe(sub)                                                         # إعادة اتصال: المخزن نفسه
        self.assertEqual((state["snapshot"], state["offset"], state["total"], state["alive"]), (buf["data"], buf["offset"], buf["total"], True))

    def test_subscribers_get_the_snapshot_then_live_output_without_gaps(self):
        s = self.start()
        self.wait(s, "ready")
        woke = threading.Event()
        sub = terminal.Subscriber(wake=woke.set)
        state = s.subscribe(sub)
        self.assertEqual(s.info()["clients"], 1)
        s.write(b"one\n")
        self.wait(s, "got:one")
        s.write(b"two\n")
        self.wait(s, "got:two")
        self.assertTrue(woke.wait(2))
        live = sub.drain()
        self.assertEqual({k for k, _ in live}, {"output"})
        self.assertEqual(state["snapshot"] + b"".join(d for _, d in live), s.snapshot())    # لا فجوة ولا تكرار
        slow = terminal.Subscriber(limit=64)                                             # مشترك لا يقرأ: يُفصل
        s.subscribe(slow)
        s.write(b"x" * 200 + b"\n")
        self.wait(s, "got:" + "x" * 200)
        self.assertEqual((slow.closed, slow.drain(), slow in s.subs, sub in s.subs), (True, [("lagged", b"")], False, True))
        s.unsubscribe(sub)
        self.assertEqual(s.info()["clients"], 0)
        last = terminal.Subscriber()
        s.subscribe(last)
        s.write(b"quit\n")
        self.assertEqual(self.wait_exit(s), 0)
        self.assertEqual(last.drain()[-1], ("exit", 0))
        late = terminal.Subscriber()                                                     # اشتراك في جلسة منتهية: المخزن ثم الخروج فوراً
        state = s.subscribe(late)
        self.assertEqual((state["alive"], state["exit_code"], b"got:quit" in state["snapshot"], late.drain(), s.subs), (False, 0, True, [("exit", 0)], []))

    def test_a_process_that_exits_while_a_child_holds_the_terminal_still_ends_the_session(self):
        s = self.start("import subprocess, sys\n"
                       "kid = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGHUP, signal.SIG_IGN); print(1, flush=True);"
                       " time.sleep(600)'], stdout=subprocess.PIPE)\n"
                       "kid.stdout.readline()\n"                                                          # الابن تجاهل ‎HUP‎ فعلاً قبل خروج الأب
                       "print('kid %d' % kid.pid, flush=True)\n")
        out = self.wait(s, "kid ")
        kid = int(out.split("kid ")[1].split()[0])
        self.assertEqual(self.wait_exit(s), 0)                                           # لا ينتظر ابناً في الخلفية
        self.assertTrue(alive(kid))
        os.kill(kid, signal.SIGKILL)

    def test_input_limits(self):
        s = self.start("import time, tty\ntty.setraw(0)\nprint('deaf', flush=True)\ntime.sleep(600)\n")      # لا يقرأ إدخاله (وضع خام: النواة تحجز الكاتب)
        self.wait(s, "deaf")
        for bad, status in ((b"", 400), ("نص", 400), (None, 400), (b"x" * (terminal.INPUT_MAX + 1), 413)):
            with self.assertRaises(tw.WorkspaceError) as cm:
                s.write(bad)
            self.assertEqual(cm.exception.status, status)
        with mock.patch.object(terminal, "WRITE_TIMEOUT", 0.3):                          # مخزن النواة يمتلئ ⇒ رفض لا تعليق
            with self.assertRaises(tw.WorkspaceError) as cm:
                for _ in range(40):
                    s.write(b"y" * terminal.INPUT_MAX)
        self.assertEqual(cm.exception.status, 409)


class Managing(PtyBase):
    def test_the_session_limit_counts_live_sessions_only(self):
        self.script(ECHO)
        with mock.patch.object(terminal, "MAX_SESSIONS", 2):
            a = self.term.create(self.root, title="أولى")
            b = self.term.create(self.root)
            with self.assertRaises(tw.WorkspaceError) as cm:
                self.term.create(self.root)
            self.assertEqual((cm.exception.status, "حد الجلسات" in str(cm.exception)), (409, True))
            self.term.get(b["id"]).write(b"quit\n")
            self.wait_exit(self.term.get(b["id"]))
            c = self.term.create(self.root)                                              # المنتهية لا تُحسب
            listing = self.term.list()
            self.assertEqual(([t["id"] for t in listing["terminals"]], listing["limit"]), ([a["id"], b["id"], c["id"]], 2))
            self.assertEqual([t["alive"] for t in listing["terminals"]], [True, False, True])
            self.assertEqual((listing["terminals"][0]["title"], listing["transports"]["sse"], isinstance(listing["transports"]["websocket"], bool)), ("أولى", True, True))
        self.assertEqual(len({a["id"], b["id"], c["id"]}), 3)
        self.assertRegex(a["id"], r"^[0-9a-f]{16}$")

    def test_only_registered_roots_and_clean_titles(self):
        self.script(ECHO)
        for root, status in ((str(self.other), 404), ("/", 404), ("", 400), (None, 400), (str(self.proj / "src"), 404), (str(self.proj / ".." / "proj" / ".."), 404)):
            with self.assertRaises(tw.WorkspaceError) as cm:
                self.term.create(root)
            self.assertEqual(cm.exception.status, status, root)
        for title in ("x" * 81, "a\nb", "\x1b[31m", 5):
            with self.assertRaises(tw.WorkspaceError):
                self.term.create(self.root, title=title)
        self.assertEqual(self.term.sessions, {})
        self.registered.append({"root": str(self.other), "source": "folder"})
        one, two = self.term.create(self.root), self.term.create(str(self.other))
        self.assertEqual([t["id"] for t in self.term.list(self.root)["terminals"]], [one["id"]])           # القائمة تُرشَّح بالجذر
        self.assertEqual([t["id"] for t in self.term.list(str(self.other))["terminals"]], [two["id"]])
        with self.assertRaises(tw.WorkspaceError):
            self.term.list("/etc")

    def test_sweep_closes_idle_sessions_and_forgets_exited_ones(self):
        busy, idle, watched = self.start(), self.start(), self.start()
        for s in (busy, idle, watched):
            self.wait(s, "ready")
        sub = terminal.Subscriber()
        watched.subscribe(sub)
        now = time.time()
        idle.last_active = watched.last_active = now - terminal.IDLE_SECONDS - 5
        self.assertEqual(self.term.sweep(now), {"idle": [idle.id], "removed": []})       # الخاملة بلا متصل فقط
        self.assertEqual((idle.exit_code is not None, idle.reason, busy.exit_code, watched.exit_code), (True, "idle", None, None))
        self.wait_dead(idle.proc.pid)
        self.assertEqual([(t["id"], t.get("reason")) for t in self.term.list()["terminals"] if not t["alive"]], [(idle.id, "idle")])
        self.assertEqual(self.term.sweep(idle.exited_at + terminal.EXITED_KEEP - 1), {"idle": [], "removed": []})
        self.assertEqual(self.term.sweep(idle.exited_at + terminal.EXITED_KEEP + 1)["removed"], [idle.id])      # المنتهية تُنسى بعد مهلتها
        self.assertEqual(sorted(self.term.sessions), sorted([busy.id, watched.id]))

    def test_close_all_kills_everything_and_stops_the_sweeper(self):
        a, b = self.start(), self.start()
        self.wait(a, "ready")
        self.wait(b, "ready")
        sweeper = self.term._sweeper
        self.assertTrue(sweeper.is_alive())
        self.term.close_all()
        self.wait_dead(a.proc.pid, b.proc.pid)
        sweeper.join(3)
        self.assertEqual((self.term.sessions, sweeper.is_alive(), a.reason), ({}, False, "shutdown"))


class Environment(PtyBase):
    def test_the_shell_environment_carries_no_server_secrets(self):
        fake = {"ANTHROPIC_API_KEY": SECRET, "OPENAI_API_KEY": SECRET, "MY_TOKEN": SECRET, "DB_PASSWORD": SECRET, "CLAUDE_HUB_DATA": "/x", "CLAUDE_CONFIG_DIR": "/y",
                "AWS_SECRET_ACCESS_KEY": SECRET, "PLAIN_VAR": "kept", "PAGER": "less"}
        with mock.patch.dict(os.environ, fake):
            os.environ.pop("NO_COLOR", None)
            env = terminal.shell_env()
            s = self.start("import json, os\nprint('ENV' + json.dumps(dict(os.environ)) + 'END', flush=True)\n")
            out = self.wait(s, "END")
        seen = json.loads(out.split("ENV", 1)[1].split("END")[0].replace("\r\n", ""))
        for e in (env, seen):
            self.assertNotIn(SECRET, json.dumps(e))
            self.assertFalse({"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "MY_TOKEN", "DB_PASSWORD", "CLAUDE_HUB_DATA", "CLAUDE_CONFIG_DIR", "AWS_SECRET_ACCESS_KEY"} & set(e))
            self.assertEqual((e["PLAIN_VAR"], e["TERM"], e["PAGER"], e["NAWA_TERMINAL"], "NO_COLOR" in e, "GIT_TERMINAL_PROMPT" in e),
                             ("kept", "xterm-256color", "less", "1", False, False))       # طرفية تفاعلية: لا إعدادات الأوامر الصامتة

    def test_the_shell_comes_from_etc_shells_never_from_the_client(self):
        with mock.patch.dict(os.environ, {"SHELL": str(self.dir / "evil-shell")}):
            (self.dir / "evil-shell").write_text("#!/bin/sh\n")
            (self.dir / "evil-shell").chmod(0o755)
            self.assertIn(terminal.shell_path(), ("/bin/bash", "/bin/sh"))                # غير مدرج في ‎/etc/shells‎
        with open("/etc/shells", encoding="utf-8") as fh:
            listed = [ln.strip() for ln in fh if ln.strip().startswith("/") and os.access(ln.strip(), os.X_OK)]
        if listed:
            with mock.patch.dict(os.environ, {"SHELL": listed[-1]}):
                self.assertEqual(terminal.shell_path(), listed[-1])
        with mock.patch.dict(os.environ, {"SHELL": ""}):
            self.assertIn(terminal.shell_path(), ("/bin/bash", "/bin/sh"))


class TermText(unittest.TestCase):
    def test_escape_sequences_carriage_returns_and_erases_are_rendered_away(self):
        raw = ("\x1b]0;window title\x07\x1b[1;32mgreen\x1b[0m ok\r\n"
               "progress 10%\rprogress 100%\r\x1b[Kdone\r\n"                      # شريط تقدم ثم مسح السطر
               "abc\b\bXY\r\n"
               "\x1b[2Kwiped\x1b[1;1H\x1b[?25l\r\n"
               "tab\there\x07\x00\r\n"
               "\x1b(B\x1b=plain\x1bPdcs payload\x1b\\ after\r\n"
               "عربي \x1b[31mأحمر\x1b[m\r\n"
               "overwrite me\rnew\r\n")
        rows, cut = termtext.clean(raw, 50)
        self.assertEqual((rows, cut), (["green ok", "done", "aXY", "wiped", "tab\there", "plain after", "عربي أحمر", "newrwrite me"], False))
        self.assertNotIn("\x1b", "\n".join(rows))
        self.assertEqual(termtext.clean("\x1b[31", 5)[0], [])                            # تسلسل مبتور في آخر المخزن
        self.assertEqual(termtext.clean("", 5), ([], False))

    def test_only_the_tail_is_kept(self):
        raw = "\r\n\r\n" + "".join(f"line {i}\r\n" for i in range(1000)) + "\r\n\r\n"
        rows, cut = termtext.clean(raw, 200)
        self.assertEqual((len(rows), rows[0], rows[-1], cut), (200, "line 800", "line 999", True))
        self.assertEqual(termtext.clean("a\nb\nc\n", 2), (["b", "c"], True))
        self.assertEqual(termtext.clean("\n\na\nb\n\n", 5), (["a", "b"], False))

    def test_known_key_shapes_are_masked_and_ordinary_text_is_not(self):
        # العيّنات تُركَّب وقت التشغيل: شكلها شكل مفاتيح حقيقية، فلا تُكتب حرفياً في المستودع (فاحص الأسرار في ‎test_e2e‎ يمسح ما أُضيف)
        secrets_ = ["sk-" + "ant-api03-AbCdEfGhIjKlMnOpQrStUv", "sk-" + "proj-0123456789abcdefghij", "ghp" + "_abcdefghijklmnopqrstuvwxyz0123456789",
                    "github" + "_pat_11ABCDEFG0abcdefghijkl", "xox" + "b-123456789012-abcdefghij", "AKIA" + "IOSFODNN7EXAMPLE",
                    "AIza" + "SyA-abcdefghijklmnopqrstuvwxyz012", "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpM"]
        pem = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA " + "PRIVATE KEY-----"
        text = "\n".join(f"value {i}: {s}" for i, s in enumerate(secrets_))
        text += ("\nexport OPENAI_API_KEY=plain-value-123\nDB_PASSWORD: \"with spaces inside\"\ncurl -H 'Authorization: Bearer abcdefghijklmnop.1234'"
                 "\ngit clone https://user:hunter22@example.com/repo.git\n" + pem + "\nafter key")
        out, n = termtext.redact(text)
        for s in secrets_ + ["plain-value-123", "with spaces inside", "abcdefghijklmnop.1234", "hunter22", "MIIEow"]:
            self.assertNotIn(s, out, s)
        self.assertEqual(n, len(secrets_) + 5)
        for kept in ("export OPENAI_API_KEY=" + termtext.MASK, "DB_PASSWORD: " + termtext.MASK, "Bearer " + termtext.MASK, "https://user:" + termtext.MASK + "@example.com/repo.git",
                     "after key"):
            self.assertIn(kept, out, kept)
        plain = "total tokens: 15230\npassword: \nTOKEN_COUNT=42\nRan 31 tests in 5.868s\nsha 0f3a9c1d2e4b5a69788796a5b4c3d2e1f0a9b8c7\nmasked token=" + termtext.MASK
        self.assertEqual(termtext.redact(plain), (plain, 0))                             # أرقام وبصمات ونص عادي: كما هي


class Mention(PtyBase):
    NOISY = ("import sys\n"
             "print('\\x1b]0;title\\x07\\x1b[32m$ make test\\x1b[0m')\n"
             "print('progress 1/2\\rprogress 2/2')\n"
             "print('API_KEY=%s')\n"
             "print('FAILED tests/test_x.py::test_y', flush=True)\n"
             "sys.stdin.readline()\n") % SECRET

    def test_the_last_active_session_of_the_root_as_clean_text(self):
        s = self.start(self.NOISY)
        self.wait(s, "FAILED")
        m = self.term.mention("", self.root)
        self.assertEqual((m["id"], m["title"], m["root"], m["selection"], m["alive"], m["truncated"], m["redacted"], m["lines"]), (s.id, "proj", self.root, False, True, False, 1, 4))
        self.assertEqual(m["text"], "$ make test\nprogress 2/2\nAPI_KEY=" + termtext.MASK + "\nFAILED tests/test_x.py::test_y")
        self.assertNotIn(SECRET, json.dumps(m, ensure_ascii=False))
        self.assertEqual(self.term.mention(s.id)["text"], m["text"])                     # بالمعرّف، بلا جذر
        self.assertEqual(self.term.mention(s.id.upper(), "/anything")["id"], s.id)
        self.assertEqual((self.term.mention("", self.root, lines=2)["text"], self.term.mention("", self.root, lines=2)["truncated"]),
                         ("API_KEY=" + termtext.MASK + "\nFAILED tests/test_x.py::test_y", True))
        s.write(b"\n")
        self.wait_exit(s)
        m = self.term.mention("", self.root)                                             # المنتهية تبقى مشاراً إليها ما دامت في القائمة
        self.assertEqual((m["id"], m["alive"]), (s.id, False))

    def test_which_session_is_picked(self):
        self.registered.append({"root": str(self.other), "source": "folder"})
        self.script(ECHO)
        first, elsewhere = self.term.get(self.term.create(self.root, title="أولى")["id"]), self.term.get(self.term.create(str(self.other), title="أخرى")["id"])
        second = self.term.get(self.term.create(self.root, title="ثانية")["id"])
        for s in (first, elsewhere, second):
            self.wait(s, "ready")
        second.last_active = second.last_output = time.time() + 5
        self.assertEqual(self.term.mention("", self.root)["title"], "ثانية")              # الأحدث نشاطاً في جذر الدور
        first.write(b"x\n")
        self.wait(first, "got:x")
        first.last_output = time.time() + 10
        self.assertEqual(self.term.mention("", self.root)["title"], "أولى")
        self.assertEqual(self.term.mention("", str(self.other))["title"], "أخرى")          # جذر آخر: جلسته هو
        self.assertEqual(self.term.mention("")["title"], "أولى")                          # بلا جذر: الأحدث في الكل
        first.write(b"quit\n")
        self.wait_exit(first)
        self.assertEqual(self.term.mention("", self.root)["title"], "ثانية")              # الحية قبل المنتهية
        for value, root, status in (("", str(self.dir / "third"), 404), ("ffffffffffffffff", self.root, 404), ("nope", self.root, 400), ("../x", self.root, 400),
                                    ("sel", self.root, 404), (second.id + ":sel", self.root, 404), ("a:b:sel", self.root, 400)):
            with self.assertRaises(tw.WorkspaceError) as cm:
                self.term.mention(value, root)
            self.assertEqual(cm.exception.status, status, value)

    def test_the_selection_is_deposited_by_the_ui_and_mentioned_as_sel(self):
        a, b = self.start(), self.start()
        self.wait(a, "ready")
        picked = "\x1b[31mTraceback\x1b[0m line 3\r\nTOKEN=abcdef123456\r\n"
        st, r, _ = asgi(self.app, "POST", f"{T}/{a.id}/selection", {"text": picked}, headers=HUB_HEADER)
        self.assertEqual((st, r), (200, {"id": a.id, "selection": True, "chars": len(picked)}))
        b.last_output = time.time() + 10                                                 # الأحدث بلا تحديد: ‎sel‎ تأخذ صاحبة التحديد
        m = self.term.mention("sel", self.root)
        self.assertEqual((m["id"], m["selection"], m["text"], m["redacted"]), (a.id, True, "Traceback line 3\nTOKEN=" + termtext.MASK, 1))
        self.assertEqual(self.term.mention(a.id + ":sel")["text"], m["text"])
        self.assertTrue(a.info()["selection"] and not b.info()["selection"])
        self.assertEqual([x["value"] for x in self.term.suggestions(self.root)], [b.id, a.id, a.id + ":sel"])
        self.assertEqual(self.term.suggestions(str(self.other)), [])
        self.assertEqual(asgi(self.app, "POST", f"{T}/{a.id}/selection", {"text": "x" * (terminal.SELECTION_MAX + 1)}, headers=HUB_HEADER)[0], 413)
        self.assertEqual(asgi(self.app, "POST", f"{T}/{a.id}/selection", {"text": 5}, headers=HUB_HEADER)[0], 400)
        self.assertEqual(asgi(self.app, "POST", f"{T}/nope/selection", {"text": "x"}, headers=HUB_HEADER)[0], 404)
        self.assertEqual(asgi(self.app, "POST", f"{T}/{a.id}/selection", {"text": "x"}, headers=HUB_HEADER, client="192.168.1.9")[0], 403)
        self.assertEqual(asgi(self.app, "POST", f"{T}/{a.id}/selection", {"text": ""}, headers=HUB_HEADER)[1]["selection"], False)       # نص فارغ يمسحه
        with self.assertRaises(tw.WorkspaceError):
            self.term.mention("sel", self.root)

    def test_the_real_manager_plugs_into_the_agent_resolver(self):
        """الحقن كما في ‎server.py‎: ‎Resolver.terminals = Manager‎ — الواجهتان متطابقتان، والنص يصل الوسم نظيفاً ومحجوب المفاتيح."""
        from types import SimpleNamespace
        from agent import mentions
        s = self.start(self.NOISY)
        self.wait(s, "FAILED")
        r = mentions.Resolver(SimpleNamespace(arc=None, read_global=lambda: ""))
        r.terminals = self.term
        st = {"mention_budget": 60000, "api_tools_root": self.root}
        res = r.resolve(mentions.parse(f"@terminal @terminal:{s.id} @terminal:sel @terminal:ffffffffffffffff")[0], self.root, st)
        self.assertEqual([bool(i.get("error")) for i in res["items"]], [False, False, True, True])
        self.assertIn(f'<mention ref="@terminal" kind="terminal" id="{s.id}" title="proj" lines="4" state="live">\n$ make test\nprogress 2/2\nAPI_KEY={termtext.MASK}\nFAILED', res["text"])
        self.assertEqual((res["items"][2]["error"], res["items"][3]["error"]), ("لا تحديد مودَع من الطرفية لهذا المشروع", "جلسة طرفية غير موجودة"))
        self.assertNotIn(SECRET, res["text"])
        self.assertNotIn("\x1b", res["text"])
        self.assertEqual([i["value"] for i in r.suggest("terminal", "", self.root)], [s.id])
        server_src = Path(HUB, "server.py").read_text(encoding="utf-8")
        self.assertIn("_chat_router.chat.mentions.terminals = _ws_router.workspace.terminals", server_src)


class TicketsTest(unittest.TestCase):
    def test_single_use_short_lived_and_bound_to_one_session(self):
        now = [1000.0]
        t = guard.Tickets(clock=lambda: now[0])
        a = t.issue("s1")
        self.assertEqual((t.redeem(a, "s1"), t.redeem(a, "s1")), (True, False))          # مرة واحدة
        b = t.issue("s1")
        self.assertEqual((t.redeem(b, "s2"), t.redeem(b, "s1")), (False, False))         # لجلسة أخرى ⇒ رفض، وتُحرق
        c = t.issue("s1")
        now[0] += guard.TICKET_TTL - 0.5
        d = t.issue("s1")
        self.assertTrue(t.redeem(c, "s1"))
        now[0] += 1.0
        self.assertFalse(t.redeem(d[:-1] + ("A" if d[-1] != "A" else "B"), "s1"))        # رمز مختلف بحرف
        now[0] += guard.TICKET_TTL
        self.assertFalse(t.redeem(d, "s1"))                                              # منتهية
        for junk in (None, "", 5, "x" * 500, b"bytes", "\ud800"):
            self.assertFalse(t.redeem(junk, "s1"))
        self.assertGreaterEqual(len(a), 40)
        self.assertNotIn(a, json.dumps(list(t.items)))                                   # يُحفظ تجزئة الرمز لا الرمز

    def test_the_store_is_bounded_and_prunes_expired_entries(self):
        now = [0.0]
        t = guard.Tickets(clock=lambda: now[0])
        first = t.issue("s")
        rest = [t.issue("s") for _ in range(guard.MAX_TICKETS)]
        self.assertEqual((len(t.items), t.redeem(first, "s"), t.redeem(rest[-1], "s")), (guard.MAX_TICKETS, False, True))
        now[0] += guard.TICKET_TTL + 1
        t.issue("s")
        self.assertEqual(len(t.items), 1)

    def test_loopback_detection(self):
        for host, want in (("127.0.0.1", True), ("127.8.9.1", True), ("::1", True), ("::ffff:127.0.0.1", True), ("192.168.1.5", False), ("10.0.0.1", False),
                           ("0.0.0.0", False), ("localhost", False), ("", False), (None, False), ("::ffff:192.168.1.5", False), ("fe80::1%eth0", False)):
            self.assertEqual(guard.is_loopback(host), want, host)
        self.assertFalse(guard.client_is_local({"client": None}))
        self.assertFalse(guard.client_is_local({}))


class Http(PtyBase):
    def call(self, method, path, body=None, **kw):
        st, data, _ = asgi(self.app, method, path, body, headers=kw.pop("headers", HUB_HEADER), **kw)
        return st, data

    def test_the_session_routes(self):
        self.script(ECHO)
        st, s = self.post(T, cols=90, rows=20, title="بناء", argv=["/bin/sh", "-c", "touch pwned"], env={"EVIL": "1"}, cwd="/", shell="/bin/sh", command="touch pwned")
        self.assertEqual((st, s["cols"], s["rows"], s["title"], s["alive"], s["root"]), (200, 90, 20, "بناء", True, self.root))
        sid = s["id"]
        session = self.term.get(sid)
        self.assertIn(f"cwd={self.root}", self.wait(session, "ready"))                    # ما أرسله العميل من argv ومجلد وبيئة لم يُقرأ
        self.assertEqual(self.call("POST", f"{T}/{sid}/input", {"data": "hi\n"}), (200, {"written": 3}))
        self.wait(session, "got:hi size:90x20")
        self.assertEqual(self.call("POST", f"{T}/{sid}/resize", {"cols": 70, "rows": 10}), (200, {"cols": 70, "rows": 10}))
        self.call("POST", f"{T}/{sid}/input", {"data": "again\n"})
        self.wait(session, "got:again size:70x10")
        st, buf = self.call("GET", f"{T}/{sid}/buffer")
        self.assertEqual((st, base64.b64decode(buf["data"]), buf["alive"], buf["offset"]), (200, session.snapshot(), True, 0))
        self.assertEqual(self.call("GET", f"{T}/{sid}/buffer", headers={})[0], 403)       # مخرج الطرفية ليس لطلب GET عارٍ
        st, listing = self.get(T)
        self.assertEqual((st, [t["id"] for t in listing["terminals"]], listing["limit"]), (200, [sid], terminal.MAX_SESSIONS))
        self.assertEqual(self.call("POST", f"{T}/{sid}/signal", {"name": "TERM"}), (200, {"signal": "TERM"}))
        self.wait_exit(session)
        self.assertEqual(self.call("POST", f"{T}/{sid}/input", {"data": "x"})[0], 409)
        self.assertEqual(self.call("DELETE", f"{T}/{sid}"), (200, {"closed": True, "id": sid}))
        self.assertEqual(self.get(T)[1]["terminals"], [])
        self.assertFalse((self.proj / "pwned").exists() or os.path.exists("/pwned"))

    def test_bad_requests(self):
        self.script(ECHO)
        sid = self.post(T)[1]["id"]
        for body, status in (({"data": ""}, 400), ({"data": 5}, 400), ({}, 400), ({"data": "x" * (terminal.INPUT_MAX + 1)}, 413)):
            self.assertEqual(self.call("POST", f"{T}/{sid}/input", body)[0], status, str(body)[:30])
        self.assertEqual(self.call("POST", f"{T}/{sid}/signal", {"name": "STOP"})[0], 400)
        self.assertEqual(self.call("POST", f"{T}/{sid}/input", b"not json")[0], 400)
        for method, path, body in (("POST", "/input", {"data": "x"}), ("POST", "/resize", {"cols": 1, "rows": 1}), ("POST", "/signal", {"name": "INT"}),
                                   ("POST", "/ticket", {}), ("GET", "/buffer", None), ("DELETE", "", None)):
            self.assertEqual(self.call(method, f"{T}/nope{path}", body)[0], 404, path)
        self.assertEqual(self.call("POST", T, {"root": str(self.other)})[0], 404)
        self.assertEqual(self.call("POST", T, {"root": "/"})[0], 404)
        self.assertEqual(len(self.term.sessions), 1)

    def test_every_workspace_route_refuses_a_non_local_client(self):
        """G-07 — ولو رُبط الخادم على واجهة الشبكة: لا طرفية ولا ملفات ولا Git لعميل غير محلي."""
        self.script(ECHO)
        sid = self.post(T)[1]["id"]
        before = self.snapshot()
        cases = [("POST", T, {"root": self.root}), ("GET", T, None), ("POST", f"{T}/{sid}/input", {"data": "REMOTE\n"}), ("POST", f"{T}/{sid}/ticket", {}),
                 ("GET", f"{T}/{sid}/buffer", None), ("GET", f"{T}/{sid}/stream", None), ("DELETE", f"{T}/{sid}", None),
                 ("GET", "/api/workspace/roots", None), ("GET", "/api/workspace/file", None),
                 ("PUT", "/api/workspace/file", {"root": self.root, "path": "remote.txt", "content": "x", "create": True}),
                 ("POST", "/api/workspace/fs/delete", {"root": self.root, "path": "README.md", "confirm": True}),
                 ("POST", "/api/workspace/search", {"root": self.root, "query": "x"}), ("GET", "/api/workspace/git/status", None),
                 ("POST", "/api/workspace/git/stage", {"root": self.root, "all": True})]
        for client in ("192.168.1.20", "10.0.0.7", "203.0.113.9", "::ffff:192.168.1.20"):
            for method, path, body in cases:
                st, data, _ = asgi(self.app, method, path, body, query={"root": self.root, "path": "README.md"}, headers=HUB_HEADER, client=client)
                self.assertEqual(st, 403, (client, method, path))
        self.assertEqual((self.snapshot(), len(self.term.sessions), self.router.tickets.items), (before, 1, {}))
        time.sleep(0.2)
        self.assertNotIn("REMOTE", self.text(self.term.get(sid)))

    def test_routes_never_read_a_command_from_the_request(self):
        src = Path(HUB, "workspace", "routes.py").read_text(encoding="utf-8")
        for key in ('"argv"', '"env"', '"cwd"', '"shell"', '"command"', '"cmd"'):
            self.assertNotIn(key, src, key)
        self.assertIn('dependencies=[Depends(only_local)]', src)


class Sse(PtyBase):
    def ticket(self, sid):
        st, body, _ = asgi(self.app, "POST", f"{T}/{sid}/ticket", {}, headers=HUB_HEADER)
        self.assertEqual(st, 200, body)
        return body

    def events(self, raw: bytes) -> list:
        out = []
        for block in raw.decode("utf-8").split("\n\n"):
            lines = [ln for ln in block.split("\n") if ln and not ln.startswith(":")]
            if lines:
                out.append((lines[0].split(": ", 1)[1], json.loads(lines[1].split(": ", 1)[1])))
        return out

    def test_the_stream_replays_the_buffer_then_follows_until_exit(self):
        s = self.start()
        self.wait(s, "ready")
        t = self.ticket(s.id)
        self.assertEqual((t["expires_in"], t["ws"], t["stream"], t["transports"]["sse"]), (30, f"{T}/{s.id}/ws", f"{T}/{s.id}/stream", True))
        threading.Timer(0.3, lambda: (s.write(b"live\n"), s.write(b"quit\n"))).start()
        st, raw, headers = asgi(self.app, "GET", f"{T}/{s.id}/stream", query={"ticket": t["ticket"]}, headers={"origin": ORIGIN})
        self.assertEqual((st, headers["content-type"].split(";")[0], headers["cache-control"]), (200, "text/event-stream", "no-store"))
        ev = self.events(raw)
        self.assertEqual((ev[0][0], ev[-1]), ("snapshot", ("exit", {"code": 0})))
        self.assertIn(b"ready", base64.b64decode(ev[0][1]["data"]))
        self.assertEqual((ev[0][1]["alive"], ev[0][1]["offset"], ev[0][1]["cols"]), (True, 0, 80))
        stream = b"".join(base64.b64decode(p["data"]) for k, p in ev if k in ("snapshot", "output"))
        self.assertEqual(stream, s.snapshot())                                           # اللقطة + الحي = المخزن كله
        self.assertIn(b"got:live", stream)
        self.assertEqual(s.subs, [])

    def test_the_stream_needs_a_fresh_ticket_for_this_session(self):
        a, b = self.start(), self.start()
        self.wait(a, "ready")
        used = self.ticket(a.id)["ticket"]
        self.assertTrue(self.router.tickets.redeem(used, a.id))
        other = self.ticket(b.id)["ticket"]
        cases = [("", {}), (used, {}), (other, {}), ("garbage", {})]
        for ticket, headers in cases:
            st, body, _ = asgi(self.app, "GET", f"{T}/{a.id}/stream", query={"ticket": ticket}, headers=headers)
            self.assertEqual(st, 403, ticket[:8])
        good = self.ticket(a.id)["ticket"]
        for headers, host in (({"origin": "https://evil.example"}, HOST), ({}, "evil.example"), ({"origin": ORIGIN}, f"127.0.0.1:{PORT + 1}")):
            self.assertEqual(asgi(self.app, "GET", f"{T}/{a.id}/stream", query={"ticket": good}, headers=headers, host=host)[0], 403)
        self.assertEqual(asgi(self.app, "GET", f"{T}/nope/stream", query={"ticket": self.router.tickets.issue("nope")})[0], 404)
        self.assertEqual((a.subs, b.subs), ([], []))
        with mock.patch.object(routes, "HEARTBEAT", 0.05):                               # التذكرة لم يحرقها رفض الأصل؛ والنبض يُرسل في السكون
            threading.Timer(0.4, lambda: a.write(b"quit\n")).start()
            st, raw, _ = asgi(self.app, "GET", f"{T}/{a.id}/stream", query={"ticket": good})
        self.assertEqual((st, b": ping\n\n" in raw, self.events(raw)[-1]), (200, True, ("exit", {"code": 0})))

    def test_a_slow_stream_is_dropped_with_a_lagged_event(self):
        s = self.start()
        self.wait(s, "ready")
        good = self.ticket(s.id)["ticket"]
        with mock.patch.object(terminal, "SUB_MAX", 64):
            threading.Timer(0.3, lambda: s.write(b"z" * 300 + b"\n")).start()
            st, raw, _ = asgi(self.app, "GET", f"{T}/{s.id}/stream", query={"ticket": good})
        self.assertEqual((st, self.events(raw)[-1], s.subs, s.exit_code), (200, ("lagged", {}), [], None))


def ws_asgi(app, path, query="", origin=ORIGIN, host=HOST, client="127.0.0.1", incoming=(), timeout=15.0) -> list:
    """ترقية WebSocket واحدة على تطبيق ASGI بلا مقبس ⇒ كل ما أرسله التطبيق. ‎incoming‎: إطارات العميل بعد الاتصال."""
    headers = [(b"host", host.encode())] + ([(b"origin", origin.encode())] if origin is not None else [])
    scope = {"type": "websocket", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "ws", "path": path, "raw_path": path.encode(),
             "query_string": query.encode(), "root_path": "", "client": (client, 5555) if client else None, "server": ("127.0.0.1", PORT),
             "headers": headers, "subprotocols": []}
    sent = []

    async def run():
        queue = asyncio.Queue()
        await queue.put({"type": "websocket.connect"})
        for m in incoming:
            await queue.put({"type": "websocket.receive", **({"bytes": m} if isinstance(m, bytes) else {"text": m if isinstance(m, str) else json.dumps(m)})})

        async def send(msg):
            sent.append(msg)
        await asyncio.wait_for(app(scope, queue.get, send), timeout)
    asyncio.run(run())
    return sent


class WebSocketAsgi(PtyBase):
    def path(self, s):
        return f"{T}/{s.id}/ws"

    def ticket(self, s) -> str:
        return "ticket=" + self.router.tickets.issue(s.id)

    def test_output_is_binary_and_control_is_json(self):
        s = self.start()
        self.wait(s, "ready")
        sent = ws_asgi(self.app, self.path(s), self.ticket(s), incoming=[b"hello\n", {"type": "resize", "cols": 90, "rows": 20}, {"type": "ping"}, "not json",
                                                                         {"type": "bogus"}, {"type": "signal", "name": "NOPE"}, [1, 2],
                                                                         {"type": "input", "data": "quit\n"}])
        self.assertEqual((sent[0]["type"], sent[-1]), ("websocket.accept", {"type": "websocket.close", "code": 1000, "reason": ""}))
        texts = [json.loads(m["text"]) for m in sent if m.get("text")]
        self.assertEqual((texts[0]["type"], texts[0]["alive"], texts[0]["offset"], texts[0]["cols"], "snapshot" in texts[0]), ("snapshot", True, 0, 80, False))
        self.assertEqual([t["type"] for t in texts[1:]], ["pong", "error", "error", "error", "error", "exit"])
        self.assertEqual(texts[-1], {"type": "exit", "code": 0})
        stream = b"".join(m["bytes"] for m in sent if m.get("bytes"))
        self.assertEqual(stream, s.snapshot())                                           # اللقطة ثم الحي: المخزن كله بلا فجوة
        self.assertIn(b"got:hello size:", stream)                                        # حجمه يتبع توقيت قراءة العملية لإدخالها؛ لا يُفترض
        self.assertIn(b"got:quit size:90x20", stream)                                    # المضمون: تغيير الحجم وصل قبل الإدخال الذي تلاه
        self.assertEqual(s.subs, [])

    def test_the_refusal_matrix(self):
        """AC-1.7 — كل رفض قبل القبول، ولا يصل الجلسة بايت."""
        s, other = self.start(), self.start()
        self.wait(s, "ready")
        now = [5000.0]
        self.router.tickets.clock = lambda: now[0]
        tickets = self.router.tickets
        used = tickets.issue(s.id)
        self.assertTrue(tickets.redeem(used, s.id))
        expired = tickets.issue(s.id)
        now[0] += guard.TICKET_TTL + 1
        poison = [b"SHOULD-NOT-ARRIVE\n", {"type": "input", "data": "SHOULD-NOT-ARRIVE\n"}, {"type": "signal", "name": "KILL"}]
        cases = {
            "بلا تذكرة": dict(query=""),
            "تذكرة مستعملة": dict(query="ticket=" + used),
            "تذكرة منتهية": dict(query="ticket=" + expired),
            "تذكرة لجلسة أخرى": dict(query="ticket=" + tickets.issue(other.id)),
            "تذكرة مختلَقة": dict(query="ticket=" + "A" * 43),
            "بلا Origin": dict(query=self.ticket(s), origin=None),
            "أصل غريب": dict(query=self.ticket(s), origin="https://evil.example"),
            "أصل بمنفذ آخر": dict(query=self.ticket(s), origin=f"http://127.0.0.1:{PORT + 1}"),
            "أصل null": dict(query=self.ticket(s), origin="null"),
            "Host غير محلي": dict(query=self.ticket(s), host="evil.example"),
            "Host معاد ربطه": dict(query=self.ticket(s), host=f"attacker.test:{PORT}"),
            "عميل غير محلي": dict(query=self.ticket(s), client="192.168.1.20"),
            "عميل مجهول": dict(query=self.ticket(s), client=None),
        }
        for name, kw in cases.items():
            sent = ws_asgi(self.app, self.path(s), incoming=poison, **kw)
            self.assertEqual([m["type"] for m in sent], ["websocket.close"], name)
            self.assertEqual(sent[0]["code"], 1008, name)
        sent = ws_asgi(self.app, f"{T}/nope/ws", "ticket=" + tickets.issue("nope"), incoming=poison)       # جلسة غير موجودة
        self.assertEqual([m["type"] for m in sent], ["websocket.close"])
        time.sleep(0.3)
        self.assertEqual((s.subs, s.exit_code, other.exit_code), ([], None, None))
        self.assertNotIn("SHOULD-NOT-ARRIVE", self.text(s) + self.text(other))

    def test_a_ticket_survives_a_refused_origin_but_is_burned_by_one_good_connection(self):
        s = self.start()
        self.wait(s, "ready")
        q = self.ticket(s)
        self.assertEqual([m["type"] for m in ws_asgi(self.app, self.path(s), q, origin="https://evil.example")], ["websocket.close"])
        sent = ws_asgi(self.app, self.path(s), q, incoming=[b"quit\n"])
        self.assertEqual((sent[0]["type"], sent[-1]["code"]), ("websocket.accept", 1000))
        self.assertEqual([m["type"] for m in ws_asgi(self.app, self.path(s), q)], ["websocket.close"])        # مرة واحدة

    def test_a_slow_client_is_disconnected_and_can_reconnect_from_the_buffer(self):
        s = self.start()
        self.wait(s, "ready")
        with mock.patch.object(terminal, "SUB_MAX", 64):
            threading.Timer(0.3, lambda: s.write(b"z" * 300 + b"\n")).start()
            sent = ws_asgi(self.app, self.path(s), self.ticket(s))
        self.assertEqual((json.loads(sent[-2]["text"]), sent[-1]["code"], s.subs, s.exit_code), ({"type": "lagged"}, 1013, [], None))
        sent = ws_asgi(self.app, self.path(s), self.ticket(s), incoming=[b"quit\n"])
        self.assertIn(b"z" * 300, b"".join(m["bytes"] for m in sent if m.get("bytes")))        # ما فاته في المخزن

    def test_a_client_that_disconnects_is_unsubscribed_and_the_session_lives(self):
        s = self.start()
        self.wait(s, "ready")
        scope_sent = []

        async def run():
            queue = asyncio.Queue()
            await queue.put({"type": "websocket.connect"})
            await queue.put({"type": "websocket.receive", "bytes": b"before\n"})
            await queue.put({"type": "websocket.disconnect", "code": 1001})
            scope = {"type": "websocket", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "ws", "path": self.path(s), "raw_path": self.path(s).encode(),
                     "query_string": self.ticket(s).encode(), "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", PORT),
                     "headers": [(b"host", HOST.encode()), (b"origin", ORIGIN.encode())], "subprotocols": []}

            async def send(msg):
                scope_sent.append(msg)
            await asyncio.wait_for(self.app(scope, queue.get, send), 10)
        asyncio.run(run())
        self.assertEqual(scope_sent[0]["type"], "websocket.accept")
        self.wait(s, "got:before")
        self.assertEqual((s.subs, s.exit_code), ([], None))


@unittest.skipUnless(importlib.util.find_spec("websockets") and importlib.util.find_spec("uvicorn"), "مكتبة websockets غير مثبتة")
class RealSocket(PtyBase):
    """دورة كاملة على مقبس حلقي مؤقت (منفذ يختاره النظام، لا 4321 ولا 4400): ترقية حقيقية، تذكرة، إدخال ومخرج."""

    def test_round_trip_and_refusals_over_a_real_websocket(self):
        import socket

        import uvicorn
        from fastapi import FastAPI
        from websockets.exceptions import InvalidStatus
        from websockets.sync.client import connect
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = FastAPI()
        router = routes.build_router(lambda: self.registered, None, port)
        app.include_router(router)
        self.addCleanup(router.workspace.terminals.close_all)
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="off", ws="websockets"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()

        def stop():
            server.should_exit = True
            thread.join(8)
            sock.close()
        self.addCleanup(stop)
        end = time.time() + 8
        while not server.started and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(server.started)
        term = router.workspace.terminals
        term.argv = [sys.executable, "-I", "-S", "-c", terminal.TRAMPOLINE, sys.executable, "-u", "-c", ECHO]
        sid = term.create(self.root)["id"]
        url = f"ws://127.0.0.1:{port}{T}/{sid}/ws?ticket="
        origin = f"http://127.0.0.1:{port}"
        for kw, ticket in (({"origin": origin}, "missing"), ({}, router.tickets.issue(sid)), ({"origin": "https://evil.example"}, router.tickets.issue(sid))):
            with self.assertRaises(InvalidStatus) as cm:
                connect(url + ticket, open_timeout=5, **kw).close()
            self.assertEqual(cm.exception.response.status_code, 403)
        with connect(url + router.tickets.issue(sid), origin=origin, open_timeout=5) as ws:
            first = json.loads(ws.recv(timeout=5))
            self.assertEqual((first["type"], first["alive"]), ("snapshot", True))
            ws.send(b"real\n")
            ws.send(json.dumps({"type": "input", "data": "quit\n"}))
            seen, last = b"", None
            while last is None:
                m = ws.recv(timeout=5)
                if isinstance(m, bytes):
                    seen += m
                elif json.loads(m).get("type") == "exit":
                    last = json.loads(m)
            self.assertIn(b"got:real", seen)
            self.assertEqual(last, {"type": "exit", "code": 0})
        self.assertEqual(term.get(sid).subs, [])


if __name__ == "__main__":
    unittest.main()
