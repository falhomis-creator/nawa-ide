"""HTTP و SSE بالمكتبة القياسية: بلا اعتماد جديد، بلا تتبع تحويلات (حتى لا يُرسل المفتاح إلى مضيف آخر)، وقابل للإغلاق من خيط آخر."""
from __future__ import annotations

import http.client
import json
import socket
import ssl
import time
import urllib.request
from typing import Callable, Iterator, Optional
from urllib.parse import urlsplit

from .base import Cancelled, ProviderError, redact

CONNECT_TIMEOUT = 15.0
READ_TIMEOUT = 600.0                    # صمت الخادم: نموذج محلي يُحمَّل، أو نموذج يفكر قبل أول حرف
RETRIES = 2
RETRY_BASE = 1.0
RETRY_MAX_WAIT = 15.0                   # Retry-After أطول من هذا ⇒ الخطأ يُعرض فوراً
ERROR_BODY_MAX = 64 * 1024
JSON_BODY_MAX = 16 * 1024 * 1024


class Handle:
    """اتصال واحد. close() من أي خيط يقطع الانتظار فوراً."""

    def __init__(self, url: str):
        u = urlsplit(url)
        self.path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        self.closed = False
        port = u.port or (443 if u.scheme == "https" else 80)
        if u.scheme == "https":
            proxy = None if urllib.request.proxy_bypass(u.hostname) else urllib.request.getproxies().get("https")
            ctx = ssl.create_default_context()
            if proxy:
                p = urlsplit(proxy if "://" in proxy else "http://" + proxy)
                self.conn = http.client.HTTPSConnection(p.hostname, p.port or 8080, timeout=CONNECT_TIMEOUT, context=ctx)
                self.conn.set_tunnel(u.hostname, port)
            else:
                self.conn = http.client.HTTPSConnection(u.hostname, port, timeout=CONNECT_TIMEOUT, context=ctx)
        else:
            self.conn = http.client.HTTPConnection(u.hostname, port, timeout=CONNECT_TIMEOUT)
        self.sock: Optional[socket.socket] = None

    def request(self, method: str, headers: dict, body: Optional[bytes], read_timeout: float):
        self.conn.connect()
        self.sock = self.conn.sock              # http.client قد يفصل conn.sock بعد الرد؛ نحتفظ به للإغلاق
        if self.closed:
            raise Cancelled()
        self.sock.settimeout(read_timeout)
        self.conn.request(method, self.path, body=body, headers=headers)
        return self.conn.getresponse()

    def close(self) -> None:
        self.closed = True
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def release(self) -> None:
        """من خيط القراءة نفسه بعد الانتهاء."""
        self.conn.close()


def _error_message(raw: bytes) -> str:
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return raw.decode("utf-8", "replace").strip()[:300]
    if isinstance(d, list) and d:
        d = d[0]
    e = d.get("error", d) if isinstance(d, dict) else d
    if isinstance(e, dict):
        msg = str(e.get("message") or e.get("msg") or e.get("detail") or json.dumps(e, ensure_ascii=False))
        meta = e.get("metadata")                # OpenRouter يلف خطأ المزوّد الأصلي
        if isinstance(meta, dict) and meta.get("raw"):
            msg += f" — {meta['raw']}"
        return msg[:600]
    return str(e)[:600]


def http_error(status: int, message: str, retry_after: Optional[float] = None, key: Optional[str] = None) -> ProviderError:
    msg = redact(message, key)
    low = msg.lower()
    if status in (401, 403) or (status == 400 and ("api key not valid" in low or "api_key_invalid" in low)):   # Gemini: ‏400
        return ProviderError(f"رفض المزوّد المفتاح أو الصلاحية ({status}): {msg}", "auth", 502, http_status=status)
    if status == 402 or (status == 429 and ("insufficient_quota" in low or "insufficient balance" in low or "billing" in low)):
        return ProviderError(f"الرصيد أو الحصة غير كافية ({status}): {msg}", "quota", 502, retry_after, status)
    if status == 429:
        return ProviderError(f"تجاوز حد الاستخدام: {msg}", "rate_limit", 502, retry_after, status)
    if status == 404:
        return ProviderError(f"غير موجود عند المزوّد (404) — راجع اسم الموديل والرابط: {msg}", "not_found", 502, http_status=status)
    if status >= 500 or status == 408:
        return ProviderError(f"خطأ مؤقت عند المزوّد ({status}): {msg}", "overloaded", 502, retry_after, status)
    if 300 <= status < 400:
        return ProviderError(f"الرابط يحوّل إلى عنوان آخر ({status})؛ استعمل العنوان النهائي في Base URL", "bad_request", 502, http_status=status)
    return ProviderError(f"خطأ من المزوّد ({status}): {msg}", "bad_request", 502, http_status=status)


def _retry_after(resp) -> Optional[float]:
    try:
        return max(0.0, float(resp.getheader("retry-after") or ""))
    except ValueError:
        return None


def _open(method: str, url: str, headers: dict, body: Optional[bytes], key: Optional[str], cancel: Callable[[], bool],
          on_open: Callable, read_timeout: float):
    """⇒ (Handle, response) برمز 200، مع إعادة محاولة قصيرة للأخطاء المؤقتة قبل بدء أي بث."""
    for attempt in range(RETRIES + 1):
        if cancel():
            raise Cancelled()
        h = Handle(url)
        on_open(h)
        try:
            resp = h.request(method, headers, body, read_timeout)
            if resp.status == 200:
                return h, resp
            err = http_error(resp.status, _error_message(resp.read(ERROR_BODY_MAX)), _retry_after(resp), key)
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            if h.closed or cancel():
                h.release()
                raise Cancelled()
            what = "انتهت مهلة الاتصال" if isinstance(e, TimeoutError) else redact(str(e) or type(e).__name__, key)
            err = ProviderError(f"تعذّر الاتصال بـ {urlsplit(url).netloc}: {what}", "network", 502)
            if h.sock is not None:              # أُرسل الطلب فعلاً: إعادته قد تُحسب مرتين
                h.release()
                raise err
        except BaseException:
            h.release()
            raise
        h.release()
        wait = err.retry_after if err.retry_after is not None else RETRY_BASE * (2 ** attempt)
        if attempt == RETRIES or err.kind not in ("rate_limit", "overloaded", "network") or wait > RETRY_MAX_WAIT:
            raise err
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if cancel():
                raise Cancelled()
            time.sleep(min(0.1, wait))
    raise AssertionError("unreachable")


def get_json(url: str, headers: dict, key: Optional[str], timeout: float = 30.0) -> dict:
    h, resp = _open("GET", url, {"Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "nawa-ide", **headers},
                    None, key, lambda: False, lambda _h: None, timeout)
    try:
        d = json.loads(resp.read(JSON_BODY_MAX).decode("utf-8", "replace"))
    except (ValueError, OSError, http.client.HTTPException) as e:
        raise ProviderError(f"رد غير مفهوم من {urlsplit(url).netloc} ({type(e).__name__})", "bad_response", 502)
    finally:
        h.release()
    return d if isinstance(d, dict) else {"data": d}


def post_sse(url: str, headers: dict, payload: dict, key: Optional[str], cancel: Callable[[], bool], on_open: Callable,
             read_timeout: Optional[float] = None) -> Iterator[str]:
    """POST ثم حقل data لكل حدث SSE."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    h, resp = _open("POST", url, {"Content-Type": "application/json", "Accept": "text/event-stream", "Accept-Encoding": "identity",
                                  "User-Agent": "nawa-ide", **headers}, body, key, cancel, on_open, read_timeout or READ_TIMEOUT)
    try:
        if "event-stream" not in (resp.getheader("content-type") or ""):
            raw = resp.read(ERROR_BODY_MAX)
            raise ProviderError("الخادم لم يُرجع بثاً (SSE): " + redact(_error_message(raw), key)[:300], "bad_response", 502)
        data: list = []
        while True:
            line = resp.readline()
            if cancel():
                raise Cancelled()
            if not line:
                break
            line = line.rstrip(b"\r\n")
            if not line:
                if data:
                    yield "\n".join(data)
                    data = []
            elif line.startswith(b"data:"):
                data.append(line[5:].lstrip(b" ").decode("utf-8", "replace"))
        if data:
            yield "\n".join(data)
    except (OSError, http.client.HTTPException, ValueError, AttributeError) as e:
        # إغلاق المقبس من خيط «إيقاف» يظهر هنا بأشكال مختلفة بحسب لحظته
        if h.closed or cancel():
            raise Cancelled()
        raise ProviderError(f"انقطع البث: {redact(str(e) or type(e).__name__, key)}", "network", 502)
    finally:
        h.release()
