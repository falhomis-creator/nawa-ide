"""خوادم مزوّدين وهمية على 127.0.0.1 (منفذ عشوائي) لاختبارات providers/: بلا شبكة خارجية ولا مفاتيح حقيقية.

    fake = FakeServer(script)      script(req) ⇒ رد واحد؛ req فيه method و path و headers و body و n (رقم الطلب من 1)
الرد: dict بمفاتيح status و headers و json أو sse (قائمة أحداث) — وداخل sse: رقم = توقّف بالثواني، "HANG" = صمت حتى يُغلق الاتصال،
"CUT" = قطع البث."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeServer:
    def __init__(self, script):
        self.script, self.requests, self.lock = script, [], threading.Lock()
        self.hung_up = threading.Event()        # العميل أغلق الاتصال أثناء HANG
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _serve(self):
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n) if n else b""
                req = {"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                       "body": json.loads(raw) if raw else None}
                with outer.lock:
                    outer.requests.append(req)
                    req["n"] = len(outer.requests)
                r = outer.script(req)
                if "sse" not in r:
                    data = json.dumps(r.get("json", {})).encode()
                    self.send_response(r.get("status", 200))
                    for k, v in {"content-type": "application/json", "content-length": str(len(data)), **r.get("headers", {})}.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                for ev in r["sse"]:
                    if isinstance(ev, (int, float)):
                        time.sleep(ev)
                    elif ev == "HANG":
                        self.connection.settimeout(20)
                        try:
                            if self.connection.recv(1) == b"":
                                outer.hung_up.set()
                        except OSError:
                            outer.hung_up.set()
                        self.close_connection = True
                        return
                    elif ev == "CUT":
                        self.close_connection = True
                        return
                    else:
                        self._chunk(("data: " + (ev if isinstance(ev, str) else json.dumps(ev, ensure_ascii=False)) + "\n\n").encode())
                self._chunk(b"")

            def _chunk(self, b):
                self.wfile.write(f"{len(b):x}\r\n".encode() + b + b"\r\n")
                self.wfile.flush()

            do_GET = do_POST = _serve
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def posts(self):
        return [r for r in self.requests if r["method"] == "POST"]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


# ── OpenAI ───────────────────────────────────────────────────────────────────────────────────────────────
def oa(delta=None, finish=None, usage=None, **kw):
    d = {"id": "x", "object": "chat.completion.chunk", "model": "served-model", "choices": [], **kw}
    if delta is not None or finish:
        d["choices"] = [{"index": 0, "delta": delta or {}, "finish_reason": finish}]
    if usage:
        d["usage"] = usage
    return d


OA_USAGE = {"prompt_tokens": 100, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 40}}


def oa_text(text, think=None, field="reasoning_content", usage=OA_USAGE):
    out = [oa({"role": "assistant", "content": ""})]
    for i in range(0, len(think or ""), 5):
        out.append(oa({field: think[i:i + 5]}))
    for i in range(0, len(text), 7):
        out.append(oa({"content": text[i:i + 7]}))
    return {"sse": out + [oa(finish="stop"), oa(usage=usage), "[DONE]"]}


def oa_tools(*calls, think=None, text="", finish="tool_calls"):
    """calls: (id, name, args) — الوسائط dict أو نص خام، وتُجزّأ أحرفاً كما يفعل المزوّدون."""
    out = [oa({"role": "assistant", "content": None})]
    if think:
        out.append(oa({"reasoning_content": think}))
    if text:
        out.append(oa({"content": text}))
    for i, (cid, name, args) in enumerate(calls):
        raw = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        out.append(oa({"tool_calls": [{"index": i, "id": cid, "type": "function", "function": {"name": name, "arguments": ""}}]}))
        for k in range(0, len(raw), 6):
            out.append(oa({"tool_calls": [{"index": i, "function": {"arguments": raw[k:k + 6]}}]}))
    return {"sse": out + [oa(finish=finish), oa(usage=OA_USAGE), "[DONE]"]}


# ── Gemini ───────────────────────────────────────────────────────────────────────────────────────────────
GM_USAGE = {"promptTokenCount": 100, "cachedContentTokenCount": 30, "candidatesTokenCount": 10, "thoughtsTokenCount": 5}


def gm(*parts, finish=None):
    c = {"content": {"role": "model", "parts": list(parts)}, "index": 0}
    if finish:
        c["finishReason"] = finish
    return {"candidates": [c], "usageMetadata": GM_USAGE, "modelVersion": "gemini-served"}


def http_err(status, message, **headers):
    return {"status": status, "json": {"error": {"message": message, "code": status}}, "headers": {k.replace("_", "-"): v for k, v in headers.items()}}
