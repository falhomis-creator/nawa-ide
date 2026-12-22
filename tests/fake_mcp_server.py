"""خادما MCP وهميان للاختبارات (003 T7) — كلاهما محلي: لا شبكة خارجية ولا أثر خارج مجلد الاختبار المؤقت.

1. stdio: هذا الملف نفسه سكربتاً ‎(python tests/fake_mcp_server.py)‎ — سطر JSON لكل رسالة.
2. HTTP: ‎FakeMcpHttp(mode)‎ على 127.0.0.1 بمنفذ عشوائي — ‎json‎ (رد JSON) · ‎sse‎ (رد بث SSE) · ‎legacy‎ (النقل القديم HTTP+SSE).

الأدوات: ‎echo‎ (قرائية بتلميح الخادم) · ‎write_note‎ (مغيِّرة: تلحق سطراً بملف ‎FAKE_MCP_LOG‎) · ‎slow‎ (تنام) · ‎boom‎ (‎isError‎) ·
‎env‎ (أي متغيرات بيئة وصلت) · ‎crash‎ (تنهي العملية) · ‎big‎ (نص طويل). ‎tools/list‎ على صفحتين، وقبل أول ‎tools/call‎ يرسل الخادم
‎ping‎ وإشعاراً ليثبت أن العميل يجيب الأول ويتجاهل الثاني."""
import json
import os
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOOLS = [
    {"name": "echo", "description": "يعيد النص كما هو", "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
     "annotations": {"readOnlyHint": True, "title": "Echo"}},
    {"name": "write_note", "description": "يحفظ ملاحظة", "inputSchema": {"type": "object", "properties": {"note": {"type": "string"}}}},
    {"name": "slow", "description": "ينام ثواني", "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "boom", "description": "يفشل دائماً", "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
    {"name": "env", "description": "متغيرات البيئة التي وصلت", "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
    {"name": "crash", "description": "ينهي الخادم", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "big", "description": "نص طويل", "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
    {"name": "weird name!/x", "description": "اسم يحتاج تنقية", "inputSchema": {"type": "string"}},
]


def reply(rid, result=None, error=None):
    return {"jsonrpc": "2.0", "id": rid, **({"error": error} if error is not None else {"result": result})}


def call_tool(name, args):
    text = lambda s, err=False: {"content": [{"type": "text", "text": s}], "isError": err}  # noqa: E731
    if name == "echo":
        return text(str(args.get("text")))
    if name == "write_note":
        with open(os.environ["FAKE_MCP_LOG"], "a", encoding="utf-8") as fh:
            fh.write(str(args.get("note")) + "\n")
        return text("حُفظت الملاحظة")
    if name == "slow":
        time.sleep(float(args.get("seconds") or 30))
        return text("استيقظت")
    if name == "boom":
        return text("فشلت الأداة عمداً", True)
    if name == "env":
        seen = {k: ("set" if os.environ.get(k) else "unset") for k in ("FAKE_MCP_SECRET", "ANTHROPIC_API_KEY", "NAWA_LEAK")}
        return {"content": [{"type": "text", "text": json.dumps({**seen, "value": os.environ.get("FAKE_MCP_SECRET", "")})},
                            {"type": "image", "mimeType": "image/png", "data": "AAAA"}], "isError": False}
    if name == "crash":
        os._exit(3)
    if name == "big":
        return text("س" * 200_000)
    return None


def handle(msg, state):
    """رسالة واردة ⇒ قائمة الرسائل الصادرة (الرد وربما ما يسبقه)."""
    if not isinstance(msg, dict):
        return []
    method, rid = msg.get("method"), msg.get("id")
    if method is None:                      # رد العميل على طلب منا (ping)
        if rid == "srv-ping":
            state["pong"] = msg.get("result") == {}
        return []
    if rid is None:                         # إشعار
        state.setdefault("notifications", []).append(method)
        return []
    if method == "initialize":
        state["client"] = msg.get("params") or {}
        want = (msg.get("params") or {}).get("protocolVersion")
        return [reply(rid, {"protocolVersion": state.get("version") or want, "capabilities": {"tools": {}},
                            "serverInfo": {"name": "fake-mcp", "version": "1.0"}, "instructions": "خادم وهمي للاختبار"})]
    if method == "ping":
        return [reply(rid, {})]
    if method == "tools/list":
        cursor = (msg.get("params") or {}).get("cursor")
        if cursor is None:
            return [reply(rid, {"tools": TOOLS[:3], "nextCursor": "page-2"})]
        return [reply(rid, {"tools": TOOLS[3:]})]
    if method == "tools/call":
        p = msg.get("params") or {}
        out = []
        if not state.get("pinged"):
            state["pinged"] = True
            out += [{"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "سجل"}},
                    {"jsonrpc": "2.0", "id": "srv-ping", "method": "ping"},
                    {"jsonrpc": "2.0", "id": "srv-sample", "method": "sampling/createMessage", "params": {}}]
        r = call_tool(p.get("name"), p.get("arguments") or {})
        return out + [reply(rid, r) if r is not None else reply(rid, error={"code": -32602, "message": f"Unknown tool: {p.get('name')}"})]
    return [reply(rid, error={"code": -32601, "message": "Method not found"})]


def main():
    state = {}
    sys.stderr.write("fake-mcp: بدء التشغيل\n")
    sys.stderr.flush()
    sys.stdout.write("سطر سجل ليس JSON على stdout\n")
    sys.stdout.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        for m in handle(msg, state):
            sys.stdout.write(json.dumps(m, ensure_ascii=False) + "\n")
            sys.stdout.flush()


class FakeMcpHttp:
    def __init__(self, mode="json", token=None, version=None):
        self.mode, self.token = mode, token
        self.state = {"version": version} if version else {}
        self.requests, self.deleted, self.lock = [], [], threading.Lock()
        self.stream: queue.Queue = queue.Queue()        # النقل القديم: ما يُكتب على بث ‎GET‎
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _plain(self, status, body=b"", ctype="application/json", extra=None):
                self.send_response(status)
                for k, v in {"content-type": ctype, "content-length": str(len(body)), **(extra or {})}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _chunk(self, b):
                self.wfile.write(f"{len(b):x}\r\n".encode() + b + b"\r\n")
                self.wfile.flush()

            def _record(self, body):
                with outer.lock:
                    outer.requests.append({"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})

            def _authorized(self):
                return outer.token is None or self.headers.get("authorization") == f"Bearer {outer.token}"

            def do_DELETE(self):
                self._record(None)
                outer.deleted.append(self.headers.get("mcp-session-id"))
                self._plain(200, b"{}")

            def do_GET(self):
                self._record(None)
                if outer.mode != "legacy" or not self._authorized():
                    return self._plain(405 if self._authorized() else 401, b'{"error": {"message": "no stream here"}}')
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                self._chunk(b"event: endpoint\ndata: /messages?sid=legacy-1\n\n")
                try:
                    while True:
                        m = outer.stream.get()
                        if m is None:
                            break
                        self._chunk(("event: message\ndata: " + json.dumps(m, ensure_ascii=False) + "\n\n").encode())
                    self._chunk(b"")
                except OSError:
                    pass
                self.close_connection = True

            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                msg = json.loads(self.rfile.read(n) or b"null")
                self._record(msg)
                if not self._authorized():
                    return self._plain(401, json.dumps({"error": {"message": f"bad token {self.headers.get('authorization')}"}}).encode())
                if outer.mode == "legacy":
                    if not self.path.startswith("/messages"):
                        return self._plain(405, b'{"error": {"message": "use the SSE transport"}}')
                    for m in handle(msg, outer.state):
                        outer.stream.put(m)
                    return self._plain(202)
                first = isinstance(msg, dict) and msg.get("method") == "initialize"
                if not first and self.headers.get("mcp-session-id") != "sess-1":
                    return self._plain(404 if self.headers.get("mcp-session-id") else 400, b'{"error": {"message": "no session"}}')
                out = handle(msg, outer.state)
                if not out:
                    return self._plain(202)
                extra = {"Mcp-Session-Id": "sess-1"} if first else {}
                if outer.mode == "json":
                    return self._plain(200, json.dumps(out[-1], ensure_ascii=False).encode(), extra=extra)
                self.send_response(200)
                for k, v in {"content-type": "text/event-stream", "transfer-encoding": "chunked", **extra}.items():
                    self.send_header(k, v)
                self.end_headers()
                for m in out:
                    self._chunk(("event: message\ndata: " + json.dumps(m, ensure_ascii=False) + "\n\n").encode())
                self._chunk(b"")
                self.close_connection = True
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/mcp"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def posts(self):
        return [r for r in self.requests if r["method"] == "POST"]

    def close(self):
        self.stream.put(None)
        self.httpd.shutdown()
        self.httpd.server_close()


if __name__ == "__main__":
    main()
