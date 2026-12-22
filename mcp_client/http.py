"""نقل Streamable HTTP لخوادم MCP البعيدة أو المحلية، بالمكتبة القياسية، مع توافق خلفي مع نقل HTTP+SSE القديم.

كل رسالة ‎POST‎ إلى عنوان الخادم بـ ‎Accept: application/json, text/event-stream‎؛ الرد إما JSON واحد أو بث SSE ينتهي بالرد.
‎Mcp-Session-Id‎ الذي يعيده ‎initialize‎ يُرسل مع كل طلب بعده، ومعه ‎MCP-Protocol-Version‎. إن رفض الخادم ‎initialize‎ بـ
400/404/405 جُرّب النقل القديم: ‎GET‎ يفتح بث SSE أول أحداثه ‎endpoint‎ (عنوان الإرسال، من الأصل نفسه)، والردود تصل على البث.
لا تتبّع للتحويلات (حتى لا تُرسل ترويسة المصادقة إلى مضيف آخر)، و ‎http://‎ غير المشفّر للعناوين المحلية وحدها."""
from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import threading
import urllib.request
from typing import Iterator, Optional
from urllib.parse import urljoin, urlsplit

from .protocol import McpError, Transport
from .stdio import scrub

BODY_MAX = 16 * 1024 * 1024
ERROR_MAX = 8 * 1024
CONNECT_TIMEOUT = 15.0
RESERVED_HEADERS = ("host", "content-length", "content-type", "accept", "mcp-session-id", "mcp-protocol-version", "transfer-encoding", "connection")


def is_local_host(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return "." not in host or host.endswith((".local", ".localhost", ".internal", ".lan"))


def check_url(url: str) -> str:
    url = str(url or "").strip()
    try:
        u = urlsplit(url)
        host, _ = u.hostname, u.port
    except ValueError:
        raise McpError("رابط خادم MCP غير صالح", "config")
    if u.scheme not in ("http", "https") or not host or len(url) > 600 or any(ord(c) < 33 for c in url):
        raise McpError("رابط خادم MCP يجب أن يبدأ بـ http:// أو https://", "config")
    if u.username or u.password or u.fragment:
        raise McpError("رابط خادم MCP بلا اسم مستخدم ولا #؛ المصادقة تُدخل ترويسةً", "config")
    if u.scheme == "http" and not is_local_host(host):
        raise McpError("‏http غير المشفّر مسموح لخوادم MCP المحلية فقط؛ استعمل https", "config")
    return url


def origin(url: str) -> tuple:
    u = urlsplit(url)
    return u.scheme, (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80)


def sse_events(resp) -> Iterator[tuple]:
    """⇒ (اسم الحدث، بياناته) لكل حدث SSE."""
    event, data = "message", []
    while True:
        line = resp.readline(BODY_MAX)
        if not line:
            break
        line = line.rstrip(b"\r\n")
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data = "message", []
        elif line.startswith(b"data:"):
            data.append(line[5:].lstrip(b" ").decode("utf-8", "replace"))
        elif line.startswith(b"event:"):
            event = line[6:].strip().decode("utf-8", "replace") or "message"
    if data:
        yield event, "\n".join(data)


class HttpTransport(Transport):
    def __init__(self, url: str, headers: Optional[dict] = None):
        super().__init__()
        self.url = check_url(url)
        self.headers = {str(k): str(v) for k, v in (headers or {}).items() if str(k).lower() not in RESERVED_HEADERS}
        self.secrets = list(self.headers.values())
        self.session_id: Optional[str] = None
        self.legacy_post: Optional[str] = None  # عنوان الإرسال في النقل القديم (بعد حدث ‎endpoint‎)
        self.legacy_up = False
        self.open_socks: set = set()
        self.closed = False
        self.lock = threading.Lock()

    def start(self) -> None:
        pass                                    # الاتصال عند أول رسالة

    def alive(self) -> bool:
        return not self.closed and (self.legacy_post is None or self.legacy_up)

    # ── HTTP ─────────────────────────────────────────────────────────────────────────────────────────
    def _connect(self, url: str, timeout: float):
        u = urlsplit(url)
        port = u.port or (443 if u.scheme == "https" else 80)
        if u.scheme == "https":
            proxy = None if urllib.request.proxy_bypass(u.hostname) else urllib.request.getproxies().get("https")
            ctx = ssl.create_default_context()
            if proxy:
                p = urlsplit(proxy if "://" in proxy else "http://" + proxy)
                conn = http.client.HTTPSConnection(p.hostname, p.port or 8080, timeout=CONNECT_TIMEOUT, context=ctx)
                conn.set_tunnel(u.hostname, port)
            else:
                conn = http.client.HTTPSConnection(u.hostname, port, timeout=CONNECT_TIMEOUT, context=ctx)
        else:
            conn = http.client.HTTPConnection(u.hostname, port, timeout=CONNECT_TIMEOUT)
        conn.connect()
        conn.sock.settimeout(timeout)
        conn.nawa_sock = conn.sock              # http.client قد يفصل conn.sock بعد الرد؛ نحتفظ به للإغلاق من خيط آخر
        with self.lock:
            self.open_socks.add(conn.nawa_sock)
        return conn, (u.path or "/") + (f"?{u.query}" if u.query else "")

    def _release(self, conn) -> None:
        with self.lock:
            self.open_socks.discard(getattr(conn, "nawa_sock", None))
        try:
            conn.close()
        except OSError:
            pass

    def _base_headers(self) -> dict:
        h = {"Accept": "application/json, text/event-stream", "Accept-Encoding": "identity", "User-Agent": "nawa-ide-mcp", **self.headers}
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        if self.version:
            h["MCP-Protocol-Version"] = self.version
        return h

    def _fail(self, what: str, kind: str = "http") -> McpError:
        return McpError(scrub(what, self.secrets)[:700], kind)

    def _error_body(self, resp) -> str:
        try:
            raw = resp.read(ERROR_MAX).decode("utf-8", "replace").strip()
        except (OSError, http.client.HTTPException):
            return ""
        try:
            d = json.loads(raw)
            e = d.get("error", d) if isinstance(d, dict) else d
            return str(e.get("message") if isinstance(e, dict) and e.get("message") else e)[:300]
        except ValueError:
            return raw[:300]

    # ── الإرسال ──────────────────────────────────────────────────────────────────────────────────────
    def send(self, msg: dict, timeout: float) -> None:
        if self.closed:
            raise McpError("اتصال خادم MCP مغلق", "closed")
        if self.legacy_post is not None:
            return self._legacy_send(msg, timeout)
        if "method" in msg and "id" in msg:     # طلب: رده (JSON أو بث) يُقرأ في خيط، والجلسة تنتظره من ‎inbox‎ بمهلتها وإيقافها
            threading.Thread(target=self._exchange, args=(msg, timeout), daemon=True).start()
        else:                                   # إشعار أو رد على طلب الخادم: ‎202‎ بلا جسم
            self._exchange(msg, min(timeout, 10.0), quiet=True)

    def _exchange(self, msg: dict, timeout: float, quiet: bool = False) -> None:
        conn = None
        try:
            conn, path = self._connect(self.url, timeout)
            body = json.dumps(msg, ensure_ascii=False).encode("utf-8")
            conn.request("POST", path, body=body, headers={**self._base_headers(), "Content-Type": "application/json"})
            resp = conn.getresponse()
            first = msg.get("method") == "initialize"
            if first and self.session_id is None and resp.status in (400, 404, 405):
                self._release(conn)
                conn = None
                self._legacy_open(timeout)      # خادم بالنقل القديم (2024-11-05)
                return self._legacy_send(msg, timeout)
            if resp.status in (202, 204):
                return
            if resp.status == 404 and self.session_id:
                raise self._fail("انتهت جلسة خادم MCP عند الخادم (404)", "closed")
            if resp.status in (401, 403):
                raise self._fail(f"رفض خادم MCP المصادقة ({resp.status}): {self._error_body(resp)}")
            if 300 <= resp.status < 400:
                raise self._fail(f"خادم MCP يحوّل إلى عنوان آخر ({resp.status})؛ استعمل العنوان النهائي")
            if resp.status != 200:
                raise self._fail(f"خطأ HTTP {resp.status} من خادم MCP: {self._error_body(resp)}")
            sid = resp.getheader("Mcp-Session-Id")
            if first and sid and all(33 <= ord(c) < 127 for c in sid) and len(sid) <= 400:
                self.session_id = sid
            ctype = (resp.getheader("content-type") or "").lower()
            answered = False
            if "text/event-stream" in ctype:
                for _, data in sse_events(resp):
                    try:
                        d = json.loads(data)
                    except ValueError:
                        continue
                    answered = answered or any(isinstance(m, dict) and "method" not in m and m.get("id") == msg.get("id")
                                               for m in (d if isinstance(d, list) else [d]))
                    self.push(d)
            elif "json" in ctype:
                raw = resp.read(BODY_MAX + 1)
                if len(raw) > BODY_MAX:
                    raise self._fail("رد خادم MCP تجاوز الحد الأقصى للحجم", "protocol")
                self.push(json.loads(raw.decode("utf-8", "replace")))
                answered = True
            else:
                raise self._fail(f"نوع رد غير متوقع من خادم MCP: {ctype[:60] or 'بلا نوع'}", "protocol")
            if not answered and not quiet:
                raise self._fail("انتهى بث خادم MCP قبل وصول الرد", "closed")
        except McpError as e:
            if not quiet:
                self.inbox.put(e)
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            if not quiet and not self.closed:
                what = "انتهت مهلة الاتصال" if isinstance(e, (TimeoutError, socket.timeout)) else (str(e) or type(e).__name__)
                self.inbox.put(self._fail(f"تعذّر الاتصال بخادم MCP ({urlsplit(self.url).netloc}): {what}"))
        finally:
            if conn is not None:
                self._release(conn)

    # ── النقل القديم (HTTP+SSE) ──────────────────────────────────────────────────────────────────────
    def _legacy_open(self, timeout: float) -> None:
        ready = threading.Event()
        fail: list = []

        def reader() -> None:
            conn = None
            try:
                conn, path = self._connect(self.url, timeout)
                conn.request("GET", path, headers={**self._base_headers(), "Accept": "text/event-stream"})
                resp = conn.getresponse()
                if resp.status != 200 or "text/event-stream" not in (resp.getheader("content-type") or "").lower():
                    raise self._fail(f"خادم MCP لا يدعم Streamable HTTP ولا النقل القديم (HTTP {resp.status})")
                conn.nawa_sock.settimeout(None) # بث طويل العمر: الصمت بين الرسائل طبيعي
                for event, data in sse_events(resp):
                    if event == "endpoint" and self.legacy_post is None:
                        target = urljoin(self.url, data.strip())
                        if origin(target) != origin(self.url):
                            raise self._fail("خادم MCP أعلن عنوان إرسال من أصل آخر؛ رُفض", "protocol")
                        self.legacy_post, self.legacy_up = target, True
                        ready.set()
                    elif event == "message":
                        try:
                            self.push(json.loads(data))
                        except ValueError:
                            continue
                raise self._fail("أغلق خادم MCP بث SSE", "closed")
            except McpError as e:
                fail.append(e)
            except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
                fail.append(self._fail(f"انقطع بث خادم MCP: {str(e) or type(e).__name__}", "closed"))
            finally:
                self.legacy_up = False
                if conn is not None:
                    self._release(conn)
                if fail and ready.is_set() and not self.closed:
                    self.inbox.put(fail[-1])
                ready.set()
        threading.Thread(target=reader, daemon=True).start()
        if not ready.wait(timeout) or self.legacy_post is None:
            raise fail[-1] if fail else self._fail("لم يعلن خادم MCP عنوان الإرسال (endpoint) في المهلة", "timeout")

    def _legacy_send(self, msg: dict, timeout: float) -> None:
        conn = None
        try:
            conn, path = self._connect(self.legacy_post, min(timeout, 30.0))
            conn.request("POST", path, body=json.dumps(msg, ensure_ascii=False).encode("utf-8"),
                         headers={**self._base_headers(), "Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status not in (200, 202, 204):
                raise self._fail(f"خطأ HTTP {resp.status} من خادم MCP: {self._error_body(resp)}")
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            raise self._fail(f"تعذّر الإرسال إلى خادم MCP: {str(e) or type(e).__name__}")
        finally:
            if conn is not None:
                self._release(conn)

    def close(self) -> None:
        if self.closed:
            return
        if self.session_id and self.legacy_post is None:       # إنهاء الجلسة عند الخادم: أفضل جهد
            conn = None
            try:
                conn, path = self._connect(self.url, 3.0)
                conn.request("DELETE", path, headers=self._base_headers())
                conn.getresponse().read(1024)
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                pass
            finally:
                if conn is not None:
                    self._release(conn)
        self.closed = True
        with self.lock:
            socks = list(self.open_socks)
        for s in socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
