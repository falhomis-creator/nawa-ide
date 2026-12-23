"""حراسة مساحة العمل (المواصفة 004، FR-113 و G-07): العميل المحلي، وتذاكر نقل الطرفية، وفحص ترقية WebSocket.

المتصفح لا يرسل ترويسات مخصّصة في ترقية WebSocket ولا في ‎EventSource‎، فلا تصلح ‎X-Claude-Hub‎ هناك. البديل:
تذكرة قصيرة العمر تُطلب بـ ‎POST‎ يمرّ على الحارس العادي (فيحمل الترويسة والأصل)، تُرسل في الاستعلام، وتُستعمل مرة واحدة
لجلسة واحدة. ومعها يُفحص في الترقية نفسها: عميل محلي، ‎Host‎ محلي، و ‎Origin‎ **حاضر** ومطابق لأصل اللوحة.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import threading
import time
import urllib.parse
from typing import Callable, Optional

TICKET_TTL = 30.0
MAX_TICKETS = 64


def is_loopback(host) -> bool:
    try:
        ip = ipaddress.ip_address(str(host or "").split("%")[0])
    except ValueError:
        return False
    return ip.is_loopback or bool(getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback)


def local_hosts(port: int) -> set:
    return {f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"}


def client_is_local(scope: dict) -> bool:
    client = scope.get("client")
    return bool(client) and is_loopback(client[0])


class Tickets:
    """رمز ⇒ (جلسة، انتهاء). يُحفظ تجزئة الرمز لا الرمز، ويُحذف عند أول محاولة استعمال أياً كانت نتيجتها."""

    def __init__(self, ttl: float = TICKET_TTL, clock: Callable[[], float] = time.monotonic):
        self.ttl, self.clock = ttl, clock
        self.lock = threading.Lock()
        self.items: dict = {}

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()

    def issue(self, session_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self.lock:
            for k in [k for k, (_, exp) in self.items.items() if exp <= now]:
                del self.items[k]
            while len(self.items) >= MAX_TICKETS:                # الأقدم يُسقط: لا تراكم بلا حد
                del self.items[next(iter(self.items))]
            self.items[self._key(token)] = (str(session_id), now + self.ttl)
        return token

    def redeem(self, token, session_id) -> bool:
        if not isinstance(token, str) or not token or len(token) > 200:
            return False
        with self.lock:
            entry = self.items.pop(self._key(token), None)
        if entry is None:
            return False
        bound, expires = entry
        return hmac.compare_digest(bound.encode(), str(session_id).encode()) and self.clock() < expires


def _headers(scope: dict) -> dict:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}


def check_origin(scope: dict, port: int, required: bool = True) -> Optional[str]:
    """‎Host‎ محلي و ‎Origin‎ مطابق لأصل اللوحة ⇒ None، وإلا سبب الرفض. ‎required‎: غياب ‎Origin‎ رفض (ترقية WebSocket)."""
    h, hosts = _headers(scope), local_hosts(port)
    if h.get("host", "").lower() not in hosts:
        return "Host غير مسموح"
    origin = h.get("origin")
    if origin is None:
        return "Origin مفقود" if required else None
    if origin.lower() not in {f"http://{x}" for x in hosts}:
        return "Origin غير مسموح"
    return None


def check_ws(scope: dict, port: int, tickets: Tickets, session_id: str) -> Optional[str]:
    """ترقية WebSocket لجلسة طرفية ⇒ None إن جازت، وإلا سبب الرفض. التذكرة تُستهلك آخراً، فلا يحرقها طلب مرفوض لسبب آخر."""
    if not client_is_local(scope):
        return "عميل غير محلي"
    problem = check_origin(scope, port, required=True)
    if problem:
        return problem
    query = urllib.parse.parse_qs((scope.get("query_string") or b"").decode("latin-1"))
    token = (query.get("ticket") or [""])[0]
    if not tickets.redeem(token, session_id):
        return "تذكرة غير صالحة أو منتهية"
    return None
