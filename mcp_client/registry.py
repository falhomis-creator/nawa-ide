"""سجلّ خوادم MCP الفعّالة: جلسة لكل خادم تُفتح عند أول استعمال وتُغلق عند الخمول أو تغيّر الإعداد، وكاش لقائمة أدواته.

عطل خادم لا يعطّل غيره ولا الدور: ‎tools‎ تعيد قائمة فارغة وتسجّل السبب في ‎errors‎، و ‎call‎ ترفع McpError يحوّلها الجسر
(‎agent/mcp_tools.py‎) إلى خطأ أداة مفهوم للنموذج. جلسة انتهت مهلتها أو انقطعت تُسقط، فيبدأ النداء التالي بجلسة جديدة."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from typing import Callable, Optional

from .http import HttpTransport
from .protocol import CONNECT_TIMEOUT, McpError, Session
from .stdio import StdioTransport, scrub
from .store import Store, now

IDLE_CLOSE_S = 600.0                    # جلسة لم تُستعمل هذه المدة تُغلق (عملية stdio لا تبقى بلا داعٍ)
TOOLS_TTL_S = 300.0
ERROR_TTL_S = 30.0                      # خادم فشل: لا تُعاد المحاولة قبل هذه المدة (لا عاصفة إعادة داخل دور واحد)


class Registry:
    def __init__(self, store: Store):
        self.store = store
        self.lock = threading.Lock()
        self.sessions: dict = {}        # id ⇒ {"session", "sig", "used"}
        self.cache: dict = {}           # id ⇒ {"sig", "at", "tools"}
        self.errors: dict = {}          # id ⇒ {"sig", "at", "error"}

    # ── الجلسات ──────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _sig(row: dict, secret: dict) -> str:
        """بصمة ما يحدد الاتصال: تغيّرها يغلق الجلسة ويبطل الكاش."""
        raw = json.dumps([row["transport"], row["command"], row["args"], row["cwd"], row["url"], row["platform"], secret], sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]

    @staticmethod
    def transport(row: dict, secret: dict):
        if row["transport"] == "http":
            return HttpTransport(row["url"], secret["headers"])
        return StdioTransport(row["command"], row["args"], secret["env"], os.path.expanduser(row["cwd"]) if row["cwd"] else None,
                              windows=row["platform"] == "windows")

    def _drop(self, sid: str) -> None:
        with self.lock:
            e = self.sessions.pop(sid, None)
        if e is not None:
            e["session"].close()

    def reap(self) -> None:
        """يغلق الجلسات الخاملة وجلسات خوادم حُذفت أو عُطّلت."""
        live = {r["id"] for r in self.store.servers() if r["enabled"]}
        t = time.monotonic()
        with self.lock:
            stale = [sid for sid, e in self.sessions.items() if sid not in live or t - e["used"] > IDLE_CLOSE_S]
        for sid in stale:
            self._drop(sid)

    def _session(self, row: dict, cancel: Callable[[], bool]) -> Session:
        secret = self.store.secret(row["id"])
        sig = self._sig(row, secret)
        with self.lock:
            e = self.sessions.get(row["id"])
            if e is not None and e["sig"] == sig and not e["session"].closed and e["session"].transport.alive():
                e["used"] = time.monotonic()
                return e["session"]
        self._drop(row["id"])
        try:
            s = Session(self.transport(row, secret), CONNECT_TIMEOUT).open(cancel)
        except McpError as err:
            raise McpError(scrub(str(err), self.store.secret_values(row["id"])), err.kind, err.code)
        with self.lock:
            self.sessions[row["id"]] = {"session": s, "sig": sig, "used": time.monotonic()}
        return s

    # ── الأدوات ──────────────────────────────────────────────────────────────────────────────────────
    def tools(self, sid: str, refresh: bool = False, cancel: Callable[[], bool] = lambda: False) -> list:
        """أدوات خادم مفعّل (من الكاش ما دام صالحاً). الفشل ⇒ قائمة فارغة وسبب في ‎errors‎."""
        row = self.store.get(sid)
        sig, t = self._sig(row, self.store.secret(sid)), time.monotonic()
        c, bad = self.cache.get(sid), self.errors.get(sid)
        if not refresh:
            if c is not None and c["sig"] == sig and t - c["at"] < TOOLS_TTL_S:
                return c["tools"]
            if bad is not None and bad["sig"] == sig and t - bad["at"] < ERROR_TTL_S:
                return []
        try:
            tools = self._session(row, cancel).list_tools(cancel)
        except McpError as e:
            self._drop(sid)
            if e.kind != "cancelled":
                self.errors[sid] = {"sig": sig, "at": t, "error": str(e)[:400], "kind": e.kind}
            return []
        self.errors.pop(sid, None)
        self.cache[sid] = {"sig": sig, "at": t, "tools": tools}
        return tools

    def enabled(self, cancel: Callable[[], bool] = lambda: False) -> list:
        """⇒ [(صف الخادم، أدواته)] لكل خادم مفعّل، بترتيب المعرّف (ترتيب ثابت: بادئة الطلب لا تتغير بين الأدوار)."""
        self.reap()
        return [(r, self.tools(r["id"], cancel=cancel)) for r in sorted(self.store.servers(), key=lambda r: r["id"]) if r["enabled"]]

    def call(self, sid: str, tool: str, arguments: dict, cancel: Callable[[], bool] = lambda: False) -> dict:
        """⇒ {"text", "is_error"}. يرفع McpError (مهلة، انقطاع، خطأ بروتوكول) بعد إسقاط الجلسة المعطوبة."""
        row = self.store.get(sid)
        if not row["enabled"]:
            raise McpError(f"خادم MCP «{row['label']}» معطّل", "config")
        try:
            return self._session(row, cancel).call_tool(tool, arguments, row["timeout"], cancel)
        except McpError as e:
            if e.kind != "rpc":                 # خطأ JSON-RPC من الخادم: الجلسة سليمة
                self._drop(sid)
            raise

    def test(self, sid: str) -> dict:
        """اختبار اتصال من الواجهة: جلسة جديدة، ‎initialize‎ و ‎tools/list‎، والنتيجة تُحفظ في ‎last_check‎ (الفشل نتيجة لا استثناء)."""
        row = self.store.get(sid)
        t0 = time.monotonic()
        rec: dict = {"ok": False, "at": now(), "error": ""}
        self._drop(sid)
        try:
            s = self._session(row, lambda: False)
            tools = s.list_tools()
            self.cache[sid] = {"sig": self._sig(row, self.store.secret(sid)), "at": time.monotonic(), "tools": tools}
            self.errors.pop(sid, None)
            rec.update(ok=True, tools=len(tools), server=s.server, protocol=s.version)
        except McpError as e:
            self._drop(sid)
            rec.update(error=str(e)[:400], kind=e.kind)
        rec["seconds"] = round(time.monotonic() - t0, 2)
        if not row["enabled"]:
            self._drop(sid)                     # خادم معطّل: لا تبقى عمليته بعد الاختبار
        self.store.record_check(sid, rec)
        return {"check": rec, "server": self.store.view(self.store.get(sid)),
                "tools": [{"name": t["name"], "title": t["title"], "description": t["description"][:300], "read_only_hint": t["read_only_hint"]}
                          for t in (self.cache.get(sid) or {}).get("tools", [])] if rec["ok"] else []}

    def status(self) -> dict:
        """حالة كل خادم للواجهة: متصل؟ عدد أدواته المعروفة، وآخر خطأ."""
        with self.lock:
            live = {sid for sid, e in self.sessions.items() if not e["session"].closed and e["session"].transport.alive()}
        return {r["id"]: {"connected": r["id"] in live, "tools": len((self.cache.get(r["id"]) or {}).get("tools", [])),
                          "error": (self.errors.get(r["id"]) or {}).get("error", "")} for r in self.store.servers()}

    def close(self, sid: Optional[str] = None) -> None:
        with self.lock:
            ids = [sid] if sid else list(self.sessions)
        for i in ids:
            self._drop(i)
