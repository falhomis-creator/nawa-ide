"""بروتوكول MCP من جهة العميل: JSON-RPC 2.0 فوق نقلٍ ما — ‎initialize‎ ثم ‎tools/list‎ و ‎tools/call‎ (الأدوات وحدها، OD-003.10).

النقل (‎stdio.py‎ أو ‎http.py‎) يضع كل رسالة واردة في ‎inbox‎؛ الجلسة تطابق الرد بمعرّف طلبه، تجيب ‎ping‎، ترفض أي طلب آخر
من الخادم (لا ‎sampling‎ ولا ‎roots‎ ولا ‎elicitation‎: لم نعلن أي قدرة)، وتتجاهل الإشعارات. كل طلب له مهلة ويمكن إيقافه."""
from __future__ import annotations

import json
import queue
import threading
import time
from typing import Callable, Optional

PROTOCOL_VERSION = "2025-06-18"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
CLIENT_INFO = {"name": "nawa-ide", "version": "0.3"}
CONNECT_TIMEOUT = 20.0                  # ‎initialize‎ و ‎tools/list‎: خادم npx قد يحتاج ثواني ليقلع
CALL_TIMEOUT = 60.0
MAX_PAGES = 20
MAX_TOOLS = 300
MAX_DESCRIPTION = 2000
MAX_SCHEMA_BYTES = 32 * 1024
RESULT_LIMIT = 60_000                   # محارف نتيجة الأداة التي تصل النموذج


class McpError(Exception):
    """kind: timeout | cancelled | closed | protocol | rpc | http | config."""

    def __init__(self, message: str, kind: str = "error", code: Optional[int] = None):
        super().__init__(message)
        self.kind, self.code = kind, code


class Transport:
    """واجهة النقل: ‎start‎ ثم ‎send‎ لكل رسالة صادرة؛ الوارد (dict) أو عطل النقل (McpError) يوضع في ‎inbox‎."""

    def __init__(self):
        self.inbox: queue.Queue = queue.Queue()
        self.version: Optional[str] = None      # الإصدار المتفاوض عليه (ترويسة HTTP بعد ‎initialize‎)

    def start(self) -> None:
        raise NotImplementedError

    def send(self, msg: dict, timeout: float) -> None:
        raise NotImplementedError

    def alive(self) -> bool:
        return True

    def close(self) -> None:
        pass

    def push(self, raw) -> None:
        """رسالة JSON-RPC واحدة أو دفعة (قائمة) ⇒ ‎inbox‎."""
        for m in raw if isinstance(raw, list) else [raw]:
            if isinstance(m, dict):
                self.inbox.put(m)


def _clip(v, n: int) -> str:
    return str(v if v is not None else "")[:n]


def clean_tool(t) -> Optional[dict]:
    """تعريف أداة كما أعلنه الخادم ⇒ شكل ثابت مقيَّد الحجم، أو None إن كان غير صالح."""
    if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"].strip() or len(t["name"]) > 200:
        return None
    schema = t.get("inputSchema")
    if not isinstance(schema, dict) or schema.get("type") != "object" or len(json.dumps(schema, ensure_ascii=False)) > MAX_SCHEMA_BYTES:
        schema = {"type": "object", "properties": {}}
    ann = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
    return {"name": t["name"], "title": _clip(t.get("title") or ann.get("title"), 120), "description": _clip(t.get("description"), MAX_DESCRIPTION),
            "input_schema": schema, "read_only_hint": ann.get("readOnlyHint") is True, "destructive_hint": ann.get("destructiveHint") is not False,
            "open_world_hint": ann.get("openWorldHint") is not False}


def result_text(result: dict, limit: int = RESULT_LIMIT) -> str:
    """نتيجة ‎tools/call‎ نصاً للنموذج: النصوص كما هي، وغيرها (صورة، ملف ثنائي) بوصف قصير بلا بياناته."""
    parts = []
    for c in result.get("content") if isinstance(result.get("content"), list) else []:
        if not isinstance(c, dict):
            continue
        kind = c.get("type")
        if kind == "text":
            parts.append(str(c.get("text") or ""))
        elif kind in ("image", "audio"):
            parts.append(f"[{kind} {_clip(c.get('mimeType'), 60)} — {len(str(c.get('data') or '')) * 3 // 4} بايت، لم تُدرج بياناته]")
        elif kind == "resource" and isinstance(c.get("resource"), dict):
            r = c["resource"]
            parts.append(str(r["text"]) if isinstance(r.get("text"), str) else f"[مورد {_clip(r.get('uri'), 300)} — بيانات ثنائية لم تُدرج]")
        elif kind == "resource_link":
            parts.append(f"[رابط مورد: {_clip(c.get('uri'), 300)}]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    text = "\n".join(p for p in parts if p)
    if len(text) > limit:
        text = text[:limit] + f"\n[… اقتُطعت نتيجة الأداة عند {limit} محرفاً من {len(text)}]"
    return text


class Session:
    def __init__(self, transport: Transport, timeout: float = CONNECT_TIMEOUT):
        self.transport, self.timeout = transport, timeout
        self.lock = threading.Lock()
        self.seq = 0
        self.closed = False
        self.version: Optional[str] = None
        self.server: dict = {}
        self.instructions = ""

    # ── JSON-RPC ─────────────────────────────────────────────────────────────────────────────────────
    def _send_quiet(self, msg: dict) -> None:
        try:
            self.transport.send(msg, 5.0)
        except McpError:
            pass

    def notify(self, method: str, params: Optional[dict] = None) -> None:
        self._send_quiet({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def _answer(self, m: dict) -> None:
        """طلب من الخادم: ‎ping‎ يُجاب، وغيره «غير مدعوم» (لم نعلن أي قدرة)."""
        if m.get("method") == "ping":
            self._send_quiet({"jsonrpc": "2.0", "id": m["id"], "result": {}})
        else:
            self._send_quiet({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": f"Method not supported by this client: {_clip(m.get('method'), 80)}"}})

    def _drain(self) -> None:
        """ما وصل بين طلبين (ردود متأخرة لطلبات انتهت مهلتها، إشعارات): يُصرف، وطلبات الخادم تُجاب."""
        while True:
            try:
                m = self.transport.inbox.get_nowait()
            except queue.Empty:
                return
            if isinstance(m, dict) and "method" in m and "id" in m:
                self._answer(m)

    def request(self, method: str, params: Optional[dict] = None, timeout: Optional[float] = None,
                cancel: Callable[[], bool] = lambda: False) -> dict:
        timeout = float(timeout or self.timeout)
        with self.lock:
            if self.closed or not self.transport.alive():
                raise McpError("جلسة خادم MCP مغلقة", "closed")
            self._drain()
            self.seq += 1
            rid = self.seq
            deadline = time.monotonic() + timeout
            self.transport.send({"jsonrpc": "2.0", "id": rid, "method": method, **({"params": params} if params is not None else {})}, timeout)
            while True:
                if cancel():
                    self.notify("notifications/cancelled", {"requestId": rid, "reason": "cancelled by user"})
                    raise McpError("أُوقف قبل أن يردّ خادم MCP", "cancelled")
                left = deadline - time.monotonic()
                if left <= 0:
                    self.notify("notifications/cancelled", {"requestId": rid, "reason": "timeout"})
                    raise McpError(f"لم يردّ خادم MCP على {method} خلال {timeout:g} ثانية", "timeout")
                try:
                    m = self.transport.inbox.get(timeout=min(0.2, left))
                except queue.Empty:
                    continue
                if isinstance(m, McpError):
                    raise m
                if not isinstance(m, dict):
                    continue
                if "method" in m:
                    if "id" in m:
                        self._answer(m)
                    continue
                if m.get("id") != rid:
                    continue
                if m.get("error") is not None:
                    e = m["error"] if isinstance(m["error"], dict) else {"message": m["error"]}
                    code = e.get("code") if isinstance(e.get("code"), int) else None
                    raise McpError(_clip(e.get("message") or "خطأ من خادم MCP", 600), "rpc", code)
                return m["result"] if isinstance(m.get("result"), dict) else {}

    # ── دورة الحياة والأدوات ─────────────────────────────────────────────────────────────────────────
    def open(self, cancel: Callable[[], bool] = lambda: False) -> "Session":
        self.transport.start()
        try:
            r = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO}, cancel=cancel)
            v = r.get("protocolVersion")
            if v not in SUPPORTED:
                raise McpError(f"إصدار بروتوكول MCP غير مدعوم: {_clip(v, 40)}", "protocol")
            info = r.get("serverInfo") if isinstance(r.get("serverInfo"), dict) else {}
            self.version = self.transport.version = v
            self.server = {"name": _clip(info.get("name"), 120), "version": _clip(info.get("version"), 60)}
            self.instructions = _clip(r.get("instructions"), 4000)
            self.notify("notifications/initialized")
        except BaseException:
            self.close()
            raise
        return self

    def list_tools(self, cancel: Callable[[], bool] = lambda: False) -> list:
        out, cursor, seen = [], None, set()
        for _ in range(MAX_PAGES):
            r = self.request("tools/list", {"cursor": cursor} if cursor else {}, cancel=cancel)
            for t in r.get("tools") if isinstance(r.get("tools"), list) else []:
                c = clean_tool(t)
                if c is not None and c["name"] not in seen and len(out) < MAX_TOOLS:
                    seen.add(c["name"])
                    out.append(c)
            cursor = r.get("nextCursor")
            if not isinstance(cursor, str) or not cursor or len(out) >= MAX_TOOLS:
                break
        return out

    def call_tool(self, name: str, arguments: Optional[dict] = None, timeout: float = CALL_TIMEOUT,
                  cancel: Callable[[], bool] = lambda: False) -> dict:
        r = self.request("tools/call", {"name": name, "arguments": arguments if isinstance(arguments, dict) else {}}, timeout, cancel)
        return {"text": result_text(r), "is_error": r.get("isError") is True}

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.transport.close()
