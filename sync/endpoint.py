"""الطبقة 3 — نقطة المزامنة ‎POST /api/sync/claude‎ (FR-406): تستقبل من إضافة المتصفح محادثة أو مشروعاً أو ذاكرة وتحفظها بـ upsert.

الحراسة هنا لا في ‎LocalGuard‎ (الإضافة لا ترسل ‎X-Claude-Hub‎؛ OD-003.15)، وبالترتيب:
1. عنوان العميل loopback.   2. ‎Host‎ محلي بمنفذ اللوحة.   3. ‎Origin‎: غائب (سكربت محلي) أو ‎chrome-extension://…‎ — أي أصل ويب
   (ومنه ‎https://claude.ai‎) مرفوض، فلا صفحة تستطيع النداء.   4. الرمز ‎X-Nawa-Sync-Token‎ مطابق لما في ‎data/secrets.json‎
   (مقارنة بزمن ثابت).   5. حد الحجم.   6. شكل الحمولة.
الطلب المرفوض لا يقرأ ولا يكتب شيئاً. الرمز لا يخرج في رد ولا خطأ إلا من ‎TokenStore.reveal‎ / ‎rotate‎ بطلب صريح من صفحة اللوحة.

الحفظ: المحتوى بيانات تُخزَّن ولا يُنفَّذ منها شيء. المطابقة بالمعرّف الطبيعي (uuid المحادثة): الحمولة نفسها مرتين ⇒ ‎unchanged‎،
ومحادثات Nawa (‎hub‎) وجلسات Code لا تُمس، ونسخة التصدير الرسمي الأكمل لا تُستبدل بنسخة DOM أقصر — والتصدير اللاحق يصحّح نسخة الإضافة."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
from pathlib import Path
from typing import Optional

from archive_module import UUID_RE, ArchiveError, canonical, now_iso
from providers.store import JsonStore

from .exports import ACCOUNT_MEMORY_PATH, memory_records

PATH = "/api/sync/claude"
TOKEN_HEADER = "x-nawa-sync-token"
SECRET_KEY = "sync_token"
MAX_BODY = 8 * 1024 * 1024
MAX_MESSAGES = 5000
MAX_TEXT = 1024 * 1024
MAX_TITLE = 300
EXTENSION_ORIGIN_RE = re.compile(r"^chrome-extension://[a-p]{32}$")
KINDS = ("ping", "conversation", "project", "memory")
SENDERS = {"human": "human", "user": "human", "assistant": "assistant"}
SOURCE = "sync"


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ── الرمز ────────────────────────────────────────────────────────────────────────────────────────────────
class TokenStore:
    """رمز المزامنة في ‎data/secrets.json‎ تحت ‎sync_token‎ (الملف 0600 وخارج Git). لا يُكتب في سجل ولا في ‎sync.json‎."""

    def __init__(self, data_dir: Path):
        self.file = JsonStore(Path(data_dir) / "secrets.json")

    def _entry(self) -> dict:
        v = self.file.read().get(SECRET_KEY)
        return v if isinstance(v, dict) and isinstance(v.get("value"), str) and len(v["value"]) >= 32 else {}

    def get(self) -> str:
        return self._entry().get("value", "")

    def info(self) -> dict:
        e = self._entry()
        return {"set": bool(e), "created": e.get("created")}

    def rotate(self) -> str:
        token = secrets.token_urlsafe(32)
        self.file.update(lambda d: d.__setitem__(SECRET_KEY, {"value": token, "created": now_iso()}))
        return token

    def reveal(self) -> str:
        token = self.get()
        if not token:
            raise ArchiveError("لا رمز مزامنة بعد؛ ولّد واحداً", 404)
        return token

    def clear(self) -> dict:
        self.file.update(lambda d: d.pop(SECRET_KEY, None))
        return {"set": False}

    def matches(self, given) -> bool:
        want = self.get()
        return bool(want) and isinstance(given, str) and hmac.compare_digest(want.encode("utf-8"), given.encode("utf-8", "replace"))


# ── الحراسة ──────────────────────────────────────────────────────────────────────────────────────────────
def is_loopback(host) -> bool:
    try:
        return ipaddress.ip_address(str(host or "").split("%")[0]).is_loopback
    except ValueError:
        return False


def local_hosts(port: int) -> set:
    return {f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"}


def allowed_origin(origin: Optional[str]) -> Optional[str]:
    """⇒ أصل الإضافة إن كان الطلب منها، None إن غاب الأصل. أصل ويب ⇒ Refused 403."""
    if origin is None or origin == "":
        return None
    if EXTENSION_ORIGIN_RE.match(origin):
        return origin
    raise Refused(403, "Origin غير مسموح: النقطة لإضافة Nawa وحدها، لا لصفحات الويب")


def check(headers: dict, client_host, port: int, tokens: TokenStore) -> Optional[str]:
    """كل فحوص ما قبل القراءة. ⇒ أصل الإضافة (لترويسات CORS) أو None. يرفع Refused."""
    if not is_loopback(client_host):
        raise Refused(403, "النقطة محلية فقط")
    if headers.get("host", "").lower() not in local_hosts(port):
        raise Refused(403, "Host غير مسموح")
    origin = allowed_origin(headers.get("origin"))
    if not tokens.matches(headers.get(TOKEN_HEADER)):
        raise Refused(401, "رمز المزامنة مفقود أو غير صحيح")
    length = headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY:
        raise Refused(413, "الحمولة أكبر من الحد")
    return origin


def cors_headers(origin: Optional[str]) -> dict:
    """CORS لأصل الإضافة وحده (لا ‎*‎ ولا أصل ويب)."""
    if not origin:
        return {}
    return {"Access-Control-Allow-Origin": origin, "Vary": "Origin", "Access-Control-Allow-Methods": "POST",
            "Access-Control-Allow-Headers": "content-type, x-nawa-sync-token", "Access-Control-Allow-Private-Network": "true",
            "Access-Control-Max-Age": "600"}


def preflight(headers: dict, client_host, port: int) -> dict:
    """طلب ‎OPTIONS‎ السابق: بلا رمز (المتصفح لا يرسله فيه)، لكنه لا يجيب إلا أصل إضافة من عميل وعنوان محليين."""
    if not is_loopback(client_host) or headers.get("host", "").lower() not in local_hosts(port):
        raise Refused(403, "النقطة محلية فقط")
    origin = allowed_origin(headers.get("origin"))
    if origin is None:
        raise Refused(403, "Origin مطلوب")
    return cors_headers(origin)


# ── التطبيع ──────────────────────────────────────────────────────────────────────────────────────────────
def _str(v, limit: int, what: str, required: bool = False) -> str:
    if v is None and not required:
        return ""
    if not isinstance(v, str) or len(v) > limit:
        raise Refused(400, f"{what}: نص حتى {limit} محرف")
    if required and not v.strip():
        raise Refused(400, f"{what} مطلوب")
    return v


def _uuid(v, what: str) -> str:
    if not isinstance(v, str) or not UUID_RE.match(v) or len(v) > 64:
        raise Refused(400, f"{what}: معرّف غير صالح")
    return v


def parse(raw: bytes) -> dict:
    if len(raw) > MAX_BODY:
        raise Refused(413, "الحمولة أكبر من الحد")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Refused(400, "JSON غير صالح")
    if not isinstance(data, dict):
        raise Refused(400, "المتوقع كائن JSON")
    return normalize(data)


def normalize(p: dict) -> dict:
    """الحمولة الموحّدة بحقولها المعروفة وحدها (ما عداها يُهمل)؛ الشكل الخاطئ ⇒ Refused 400."""
    kind = p.get("kind")
    if kind not in KINDS:
        raise Refused(400, "kind: conversation أو project أو memory")
    if kind == "ping":
        return {"kind": "ping"}
    if kind == "project":
        return {"kind": kind, "uuid": _uuid(p.get("uuid"), "uuid"), "name": _str(p.get("name"), MAX_TITLE, "name", True).strip(),
                "description": _str(p.get("description"), 4000, "description"), "instructions": _str(p.get("instructions"), MAX_TEXT, "instructions")}
    if kind == "memory":
        scope = p.get("scope") or "account"
        if scope not in ("account", "project"):
            raise Refused(400, "scope: account أو project")
        out = {"kind": kind, "scope": scope, "content": _str(p.get("content"), MAX_TEXT, "content", True)}
        if scope == "project":
            out["project_uuid"] = _uuid(p.get("project_uuid"), "project_uuid")
        return out
    msgs = p.get("messages")
    if not isinstance(msgs, list) or not msgs or len(msgs) > MAX_MESSAGES:
        raise Refused(400, f"messages: قائمة من 1 إلى {MAX_MESSAGES} رسالة")
    out_msgs = []
    for m in msgs:
        if not isinstance(m, dict) or m.get("sender") not in SENDERS:
            raise Refused(400, "رسالة: sender = human أو assistant")
        text = _str(m.get("text"), MAX_TEXT, "نص الرسالة", True)
        item = {"sender": SENDERS[m["sender"]], "text": text}
        if isinstance(m.get("uuid"), str) and UUID_RE.match(m["uuid"]) and len(m["uuid"]) <= 64:
            item["uuid"] = m["uuid"]
        out_msgs.append(item)
    out = {"kind": kind, "uuid": _uuid(p.get("uuid"), "uuid"), "title": _str(p.get("title"), MAX_TITLE, "title").strip(), "messages": out_msgs}
    proj = p.get("project")
    if isinstance(proj, dict) and proj.get("uuid"):
        out["project"] = {"uuid": _uuid(proj.get("uuid"), "project.uuid"), "name": _str(proj.get("name"), MAX_TITLE, "project.name").strip()}
    return out


# ── الحفظ (upsert بالمعرّف الطبيعي) ──────────────────────────────────────────────────────────────────────────
def _seen(con, key: str, sha: str) -> bool:
    row = con.execute("SELECT sha256 FROM sync_files WHERE path = ?", (key,)).fetchone()
    return row is not None and row[0] == sha


def _remember(con, key: str, sha: str, uid: Optional[str] = None) -> None:
    con.execute("""INSERT INTO sync_files (path, source, sha256, conversation_uuid, updated_at) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (path) DO UPDATE SET sha256 = excluded.sha256, updated_at = excluded.updated_at""",
                (key, SOURCE, sha, uid, now_iso()))


def apply(archive, p: dict) -> dict:
    if p["kind"] == "ping":
        return {"ok": True, "kind": "ping", "app": "nawa"}
    fn = {"conversation": _conversation, "project": _project, "memory": _memory}[p["kind"]]
    return {"ok": True, "kind": p["kind"], **fn(archive, p)}


def _conversation(archive, p: dict) -> dict:
    uid, sha, key = p["uuid"], hashlib.sha256(canonical(p).encode("utf-8")).hexdigest(), f"sync:conversation:{p['uuid']}"
    with archive.db() as con:
        row = con.execute("SELECT origin, name, created_at FROM conversations WHERE uuid = ?", (uid,)).fetchone()
        stored = con.execute("SELECT COUNT(*) FROM messages WHERE conversation_uuid = ? AND meta_json IS NULL", (uid,)).fetchone()[0]
        base = {"uuid": uid, "messages": stored}
        if row is not None and row["origin"] in ("hub", "code"):
            return {**base, "status": "skipped", "reason": "محادثة من Nawa نفسها أو من جلسات Code: لا تُكتب من الإضافة"}
        if row is not None and row["origin"] == SOURCE and _seen(con, key, sha):
            return {**base, "status": "unchanged"}          # النسخة المخزَّنة هي هذه الحمولة نفسها
        if row is not None and row["origin"] == "export" and len(p["messages"]) <= stored:
            _remember(con, key, sha, uid)
            return {**base, "status": "unchanged", "reason": "نسخة التصدير الرسمي مكتملة: لا تُستبدل بنسخة الصفحة"}
        now = now_iso()
        rec = {"uuid": uid, "name": p["title"] or (row["name"] if row is not None else ""), "created_at": (row["created_at"] if row is not None else None) or now,
               "updated_at": now, "chat_messages": [{"uuid": m.get("uuid") or f"{uid}:{i}", "sender": m["sender"], "text": m["text"]}
                                                    for i, m in enumerate(p["messages"])]}
        if p.get("project"):
            rec["project"] = {"uuid": p["project"]["uuid"], "name": p["project"]["name"]}
        st: dict = {}
        archive._write_conversation(con, rec, st)           # الخط نفسه: يعيد بناء رسائل غير اللوحة ويبقي ما أُضيف في اللوحة بعدها
        con.execute("UPDATE conversations SET origin = ? WHERE uuid = ?", (SOURCE, uid))
        _remember(con, key, sha, uid)
        return {"uuid": uid, "messages": st.get("messages", 0), "status": "new" if row is None else "updated"}


def _project(archive, p: dict) -> dict:
    uid, sha, key = p["uuid"], hashlib.sha256(canonical(p).encode("utf-8")).hexdigest(), f"sync:project:{p['uuid']}"
    with archive.db() as con:
        row = con.execute("SELECT name, description, prompt_template, stub FROM projects WHERE uuid = ?", (uid,)).fetchone()
        if row is not None and _seen(con, key, sha):
            return {"uuid": uid, "status": "unchanged"}
        now = now_iso()
        if row is None:
            con.execute("INSERT INTO projects (uuid, name, description, prompt_template, created_at, updated_at, stub) VALUES (?, ?, ?, ?, ?, ?, 0)",
                        (uid, p["name"], p["description"], p["instructions"], now, now))
        else:                                               # حقل غائب في الحمولة لا يمحو ما في الأرشيف
            con.execute("UPDATE projects SET name = ?, description = ?, prompt_template = ?, updated_at = ?, stub = 0 WHERE uuid = ?",
                        (p["name"], p["description"] or row["description"], p["instructions"] or row["prompt_template"], now, uid))
        _remember(con, key, sha)
        return {"uuid": uid, "status": "new" if row is None else "updated"}


def _memory(archive, p: dict) -> dict:
    """الذاكرة على خط الاستيراد نفسه بمصدر ‎sync‎: ما حرّره المالك محلياً يبقى والوارد يُحفظ مراجعةً؛ والمطابق لا يُكتب."""
    data = {"conversations_memory": p["content"]} if p["scope"] == "account" else {"project_memories": {p["project_uuid"]: p["content"]}}
    run = archive.import_records("sync/claude.ai", [("memories", lambda: memory_records(data, SOURCE))])
    st = (run.get("categories") or {}).get("memories") or {}
    status = "new" if st.get("new") else "updated" if st.get("updated") else "unchanged"
    return {"status": status, "scope": p["scope"], "path": ACCOUNT_MEMORY_PATH if p["scope"] == "account" else None}
