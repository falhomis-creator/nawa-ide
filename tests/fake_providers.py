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

            def handle(self):               # العميل يغلق فور آخر حدث: قطعٌ متوقَّع لا يُطبع أثره
                try:
                    super().handle()
                except ConnectionError:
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


# ── OpenAI Responses ─────────────────────────────────────────────────────────────────────────────────────
RS_USAGE = {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 40}, "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 8}, "total_tokens": 120}


def rs(*items, usage=RS_USAGE, status="completed", reason=None, done=True):
    """بث Responses لعناصر الرد بالترتيب. العنصر: ("reasoning", ملخّص أو قائمة أجزاء, encrypted) · ("text", نص) ·
    ("call", call_id, name, args) — الوسائط dict أو نص خام. الأحداث كما يبثها المزوّد: ‎type‎ داخل ‎data‎ مع ‎sequence_number‎."""
    base = {"id": "resp_1", "object": "response", "model": "served-model", "status": "in_progress", "output": []}
    out, output = [{"type": "response.created", "response": base}, {"type": "response.in_progress", "response": base}], []
    for n, it in enumerate(items):
        kind = it[0]
        if kind == "reasoning":
            rid, parts = f"rs_{n}", it[1] if isinstance(it[1], list) else ([it[1]] if it[1] else [])
            out.append({"type": "response.output_item.added", "output_index": n, "item": {"id": rid, "type": "reasoning", "summary": []}})
            for k, s in enumerate(parts):
                out.append({"type": "response.reasoning_summary_part.added", "item_id": rid, "output_index": n, "summary_index": k,
                            "part": {"type": "summary_text", "text": ""}})
                out += [{"type": "response.reasoning_summary_text.delta", "item_id": rid, "output_index": n, "summary_index": k, "delta": s[i:i + 5]}
                        for i in range(0, len(s), 5)]
                out.append({"type": "response.reasoning_summary_text.done", "item_id": rid, "output_index": n, "summary_index": k, "text": s})
            item = {"id": rid, "type": "reasoning", "summary": [{"type": "summary_text", "text": s} for s in parts],
                    **({"encrypted_content": it[2]} if len(it) > 2 and it[2] else {})}
        elif kind == "text":
            mid = f"msg_{n}"
            out.append({"type": "response.output_item.added", "output_index": n,
                        "item": {"id": mid, "type": "message", "role": "assistant", "status": "in_progress", "content": []}})
            out.append({"type": "response.content_part.added", "item_id": mid, "output_index": n, "content_index": 0,
                        "part": {"type": "output_text", "text": "", "annotations": []}})
            out += [{"type": "response.output_text.delta", "item_id": mid, "output_index": n, "content_index": 0, "delta": it[1][i:i + 7]}
                    for i in range(0, len(it[1]), 7)]
            out.append({"type": "response.output_text.done", "item_id": mid, "output_index": n, "content_index": 0, "text": it[1]})
            item = {"id": mid, "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": it[1], "annotations": []}]}
        else:
            fid, raw = f"fc_{n}", it[3] if isinstance(it[3], str) else json.dumps(it[3], ensure_ascii=False)
            out.append({"type": "response.output_item.added", "output_index": n,
                        "item": {"id": fid, "type": "function_call", "call_id": it[1], "name": it[2], "arguments": "", "status": "in_progress"}})
            out += [{"type": "response.function_call_arguments.delta", "item_id": fid, "output_index": n, "delta": raw[i:i + 6]}
                    for i in range(0, len(raw), 6)]
            out.append({"type": "response.function_call_arguments.done", "item_id": fid, "output_index": n, "arguments": raw})
            item = {"id": fid, "type": "function_call", "call_id": it[1], "name": it[2], "arguments": raw, "status": "completed"}
        out.append({"type": "response.output_item.done", "output_index": n, "item": item})
        output.append(item)
    if done:
        final = {**base, "status": status, "output": output, "usage": usage, **({"incomplete_details": {"reason": reason}} if reason else {})}
        out.append({"type": "response." + status, "response": final})
    return {"sse": [{**ev, "sequence_number": i} for i, ev in enumerate(out)]}


# ── Gemini ───────────────────────────────────────────────────────────────────────────────────────────────
GM_USAGE = {"promptTokenCount": 100, "cachedContentTokenCount": 30, "candidatesTokenCount": 10, "thoughtsTokenCount": 5}


def gm(*parts, finish=None):
    c = {"content": {"role": "model", "parts": list(parts)}, "index": 0}
    if finish:
        c["finishReason"] = finish
    return {"candidates": [c], "usageMetadata": GM_USAGE, "modelVersion": "gemini-served"}


def http_err(status, message, **headers):
    return {"status": status, "json": {"error": {"message": message, "code": status}}, "headers": {k.replace("_", "-"): v for k, v in headers.items()}}
