#!/usr/bin/env python3
"""أرشيف كلود — نسخة محلية منظمة من مشاريع ومحادثات Claude Desktop داخل Claude Hub.

معزول عن بقية اللوحة: لا يستورد server.py ولا يلمس مستودعات المشاريع ولا ملفات الحلقات.
كل ما يكتبه يبقى تحت مجلد البيانات:
    <data>/archive.db                       SQLite: projects · project_files · conversations · messages + FTS5
                                            raw_records (كل سجل خاماً) · memory_files · project_memories · code_* ·
                                            artifacts · reflections · feedback_items · import_runs
                                            account_profile · login_events (معزولان: لا بحث ولا raw_records)
    <data>/project_files/<project_uuid>/    ملفات المعرفة (المستخرجة من docs أو المرفوعة)
    <data>/tmp/archive-context/             ملفات سياق «استكمال عبر Claude CLI»
    <data>/tmp/archive-upload/<batch>/      ملفات الرفع المتعدد قبل الاستيراد (تُنقل بعده إلى <data>/trash)
    <data>/locks/archive-import.lock        قفل الاستيراد (fcntl.flock)
ويقرأ:
    • التصدير المقسَّم: manifest.json + <category>-<NNN>.zip (archive_export.py) — قراءة متدفقة من القرص.
    • التصدير القديم: projects.json + conversations.json من ملف ZIP واحد أو مباشرة.

الربط في server.py سطران: import archive_module ثم app.include_router(archive_module.build_router(DATA_DIR, HUB_DIR)).
المكتبة القياسية وحدها (والرفع جسم خام، بلا python-multipart).
"""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import time
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import archive_export as ax

try:                       # على مستوى الملف: التعليقات النوعية المؤجلة (Request) تُحلّ من هنا
    from fastapi import APIRouter, HTTPException, Request
    from fastapi.responses import FileResponse, PlainTextResponse
except ImportError:        # الصنف Archive يعمل بالمكتبة القياسية وحدها
    APIRouter = None

GENERAL = "general"                                   # المعرّف الوهمي لـ«محادثات عامة» (project_uuid IS NULL)
GENERAL_NAME = "محادثات عامة"
ALLOWED_EXT = {".md", ".txt", ".pdf", ".json", ".py", ".ts"}
TEXT_EXT = ALLOWED_EXT - {".pdf"}
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 1024 * 1024 * 1024                    # للرفع القديم في الذاكرة وحده؛ المجموعة المقسَّمة تُقرأ من القرص بلا حد
MAX_JSON_BYTES = 2 * 1024 * 1024 * 1024
MAX_STAGE_BYTES = 4 * 1024 * 1024 * 1024
UUID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")
BATCH_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
MEMORY_PROJECT_RE = re.compile(r"^/?projects/([^/]+)/")
# ملف ربط المحادثات بمشاريعها (claude-project-mapping.json): يُقرأ من مجلد الاستيراد أو دفعة الرفع،
# ويُحفظ في conversation_project_map فيبقى الربط قائماً في كل استيراد لاحق ولو غاب الملف.
MAPPING_RE = re.compile(r"project[-_]mapping[^/]*\.json$", re.IGNORECASE)
STRICT_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
MAPPING_STAT_KEYS = ("files", "records", "new", "updated", "unchanged", "invalid", "relinked", "linked", "pending", "from_general")
STUB_NAME = "مشروع {} (غير موجود في التصدير)"

STAT_KEYS = ("records", "new", "updated", "unchanged", "skipped_older", "invalid", "parts", "errors")
STATUS_KEY = {"new": "new", "updated": "updated", "unchanged": "unchanged", "older": "skipped_older"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    uuid TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
    prompt_template TEXT NOT NULL DEFAULT '', created_at TEXT, updated_at TEXT, starred INTEGER NOT NULL DEFAULT 0,
    stub INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS project_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT, project_uuid TEXT NOT NULL, filename TEXT NOT NULL, file_path TEXT NOT NULL,
    content_text TEXT NOT NULL DEFAULT '', created_at TEXT, source TEXT NOT NULL DEFAULT 'export', size INTEGER NOT NULL DEFAULT 0,
    UNIQUE (project_uuid, filename));
CREATE TABLE IF NOT EXISTS conversations (
    uuid TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', project_uuid TEXT, created_at TEXT, updated_at TEXT,
    starred INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS conversations_project ON conversations (project_uuid, updated_at);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY, conversation_uuid TEXT NOT NULL, sender TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
    created_at TEXT, seq INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS messages_conversation ON messages (conversation_uuid, seq);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5 (
    text, message_id UNINDEXED, conversation_uuid UNINDEXED, tokenize = 'trigram');
"""

# ترحيل إضافي فقط: أعمدة جديدة على الجداول القائمة (بفحص PRAGMA table_info)، ثم جداول وفهارس IF NOT EXISTS
MIGRATIONS = {
    "projects": [("is_private", "INTEGER"), ("is_starter_project", "INTEGER"), ("creator_name", "TEXT")],
    "project_files": [("doc_uuid", "TEXT")],
    "conversations": [("summary", "TEXT NOT NULL DEFAULT ''"), ("account_uuid", "TEXT")],
    "messages": [("content_json", "TEXT"), ("parent_uuid", "TEXT"), ("updated_at", "TEXT")],
}
# المحادثة داخل اللوحة (chat_module.py): أعمدة على جداول SCHEMA و SCHEMA_V2 — تُطبَّق بعد SCHEMA_V2
MIGRATIONS_CHAT = {
    "conversations": [("origin", "TEXT NOT NULL DEFAULT 'export'"), ("cli_session_id", "TEXT"), ("cli_synced_seq", "INTEGER"),
                      ("provider", "TEXT"), ("model", "TEXT"), ("effort", "TEXT"), ("context_json", "TEXT"),
                      ("memory_synced_at", "TEXT"), ("workspace_json", "TEXT"),
                      ("cli_cwd", "TEXT"),           # مجلد عمل جلسة CLI (--resume مرتبط بالمجلد)
                      ("account", "TEXT"),           # مرجع الحساب المختار: ‎provider:id‎ (providers/registry.py)
                      ("cli_account", "TEXT")],      # حساب جلسة CLI (الجلسات محفوظة داخل CLAUDE_CONFIG_DIR الحساب)
    "messages": [("meta_json", "TEXT")],
    "project_memories": [("edited_at", "TEXT"),           # مُعدَّلة يدوياً/تلقائياً ⇒ الاستيراد لا يكتب فوقها
                         ("source", "TEXT NOT NULL DEFAULT 'export'")],
    "memory_files": [("edited_at", "TEXT"), ("source", "TEXT NOT NULL DEFAULT 'export'")],
}

SCHEMA_V2 = """
CREATE UNIQUE INDEX IF NOT EXISTS project_files_doc ON project_files (project_uuid, doc_uuid) WHERE doc_uuid IS NOT NULL;
CREATE TABLE IF NOT EXISTS raw_records (
    category TEXT NOT NULL, record_key TEXT NOT NULL, sha256 TEXT NOT NULL, json TEXT NOT NULL, source_file TEXT, part INTEGER,
    first_seen TEXT, last_seen TEXT, PRIMARY KEY (category, record_key));
CREATE TABLE IF NOT EXISTS memory_files (
    path TEXT PRIMARY KEY, content TEXT NOT NULL DEFAULT '', updated_at TEXT, account_uuid TEXT, project_uuid TEXT);
CREATE INDEX IF NOT EXISTS memory_files_project ON memory_files (project_uuid);
CREATE TABLE IF NOT EXISTS project_memories (project_uuid TEXT PRIMARY KEY, content TEXT NOT NULL DEFAULT '', account_uuid TEXT);
CREATE TABLE IF NOT EXISTS code_agents (
    agent_id TEXT PRIMARY KEY, name TEXT, description TEXT, instructions TEXT, instructions_withheld INTEGER,
    instructions_app_text_left_out INTEGER, created_at TEXT, updated_at TEXT, deleted_at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS code_routines (
    routine_id TEXT PRIMARY KEY, agent_id TEXT, name TEXT, prompt TEXT, prompt_withheld INTEGER, enabled INTEGER,
    cron TEXT, run_once_at TEXT, created_at TEXT, updated_at TEXT, ended_at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS code_routine_runs (
    run_key TEXT PRIMARY KEY, routine_id TEXT, session_id TEXT, status TEXT, scheduled_for TEXT, started_at TEXT,
    finished_at TEXT, json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS code_routine_runs_routine ON code_routine_runs (routine_id, started_at);
CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY, title TEXT, description TEXT, type TEXT, kind TEXT, visibility TEXT, link TEXT, created_at TEXT,
    updated_at TEXT, last_used_on TEXT, view_count INTEGER, unique_viewer_count INTEGER, public_view_count INTEGER);
CREATE TABLE IF NOT EXISTS reflections (
    account_uuid TEXT NOT NULL, period TEXT NOT NULL, content_json TEXT NOT NULL, created_at TEXT, updated_at TEXT,
    PRIMARY KEY (account_uuid, period));
CREATE TABLE IF NOT EXISTS feedback_items (item_key TEXT PRIMARY KEY, account_uuid TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS account_profile (
    uuid TEXT PRIMARY KEY, full_name TEXT, email_address TEXT, verified_phone_number TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_events (
    event_key TEXT PRIMARY KEY, account_uuid TEXT, timestamp TEXT, ip_address TEXT, method TEXT, country TEXT, region TEXT,
    city TEXT, user_agent_json TEXT);
CREATE TABLE IF NOT EXISTS conversation_project_map (
    conversation_uuid TEXT PRIMARY KEY, project_uuid TEXT NOT NULL, project_name TEXT, conversation_name TEXT,
    source TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS chat_attachments (
    id TEXT PRIMARY KEY, conversation_uuid TEXT NOT NULL, message_id TEXT, filename TEXT NOT NULL, mime TEXT NOT NULL,
    kind TEXT NOT NULL, size INTEGER NOT NULL, path TEXT NOT NULL, content_text TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS chat_attachments_conv ON chat_attachments (conversation_uuid);
CREATE TABLE IF NOT EXISTS memory_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, key TEXT NOT NULL, content TEXT NOT NULL, source TEXT NOT NULL,
    created_at TEXT);
CREATE INDEX IF NOT EXISTS memory_revisions_key ON memory_revisions (scope, key, id);
CREATE TABLE IF NOT EXISTS memory_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_uuid TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT,
    upto TEXT, json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS memory_proposals_conv ON memory_proposals (conversation_uuid, id);
CREATE TABLE IF NOT EXISTS import_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, finished_at TEXT, source TEXT, manifest_created_at TEXT,
    files_json TEXT, stats_json TEXT, warnings_json TEXT);
CREATE TABLE IF NOT EXISTS sync_files (
    path TEXT PRIMARY KEY, source TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0, mtime_ns INTEGER NOT NULL DEFAULT 0,
    read_offset INTEGER NOT NULL DEFAULT 0, conversation_uuid TEXT, sha256 TEXT, lines INTEGER NOT NULL DEFAULT 0, updated_at TEXT);
CREATE INDEX IF NOT EXISTS sync_files_sha ON sync_files (source, sha256);
CREATE TABLE IF NOT EXISTS memory_sources (source TEXT PRIMARY KEY, inject INTEGER NOT NULL DEFAULT 1, updated_at TEXT);
"""
# مرآة Claude (حزمة sync/، المواصفة 003): مصدر كل ذاكرة مستوردة، ومفتاح «تُحقن في الأدوار؟» لكل مصدر في memory_sources.
# المصدر الفعلي: ما حرّره المالك في اللوحة (edited_at) محلي مهما كان أصله؛ وإلا فمصدر الاستيراد (export · sync).
MEMORY_SOURCES = ("local", "export", "sync")
MEMORY_SOURCE_SQL = "CASE WHEN edited_at IS NOT NULL THEN 'local' ELSE COALESCE(source, 'export') END"

# ── نص البحث: تطبيع عربي (التشكيل والتطويل وصور الألف والياء والتاء المربوطة) + أحرف صغيرة ──────────────
_AR_MARKS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"})


def normalize(text: str) -> str:
    return _AR_MARKS.sub("", text or "").translate(_AR_MAP).lower()


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def as_text(value) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


def as_int(value):
    return None if value is None else (1 if value is True else 0 if value is False else value if isinstance(value, int) else None)


def mask_email(email) -> Optional[str]:
    if not email:
        return email
    local, _, domain = str(email).partition("@")
    return (local[:1] + "***@" + domain) if domain else local[:1] + "***"


def mask_ip(ip) -> Optional[str]:
    if not ip:
        return ip
    ip = str(ip)
    if ":" in ip:
        return ip.rsplit(":", 1)[0] + ":x"
    return ip.rsplit(".", 1)[0] + ".x" if "." in ip else "x"


def mask_phone(phone) -> Optional[str]:
    return phone if not phone else "***" + str(phone)[-2:]


def add_memory_revision(con, scope: str, key: str, content: str, source: str, force: bool = False) -> None:
    """مراجعة ذاكرة (scope: global | file | project). لا تُكرَّر مراجعة مطابقة لآخر مراجعة للمفتاح نفسه (إلا force)."""
    last = con.execute("SELECT content FROM memory_revisions WHERE scope = ? AND key = ? ORDER BY id DESC LIMIT 1",
                       (scope, key)).fetchone()
    if last is not None and last[0] == content and not force:
        return
    con.execute("INSERT INTO memory_revisions (scope, key, content, source, created_at) VALUES (?, ?, ?, ?, ?)",
                (scope, key, content, source, now_iso()))


class ArchiveError(Exception):
    """خطأ يُعرض للمستخدم (HTTP 400/404/409)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def safe_filename(name: str) -> str:
    """اسم ملف بلا مسار ولا محارف تحكم؛ يحفظ العربية."""
    name = str(name or "").replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "_", name).strip(". ")
    if not name:
        raise ArchiveError("اسم الملف فارغ")
    return name[:180]


def message_text(msg: dict) -> str:
    """نص الرسالة من التصدير: الحقل text، وإلا أجزاء content النصية؛ وتُذكر أسماء المرفقات في سطر،
    ثم يُلحق محتوى المرفقات المستخرج (attachments[].extracted_content) إن وُجد."""
    text = msg.get("text") or ""
    if not str(text).strip():
        parts = [str(c.get("text") or "") for c in (msg.get("content") or []) if isinstance(c, dict) and c.get("type") == "text"]
        text = "\n\n".join(p for p in parts if p)
    text = strip_unsupported(str(text))
    names = []
    for key in ("attachments", "files"):
        for a in msg.get(key) or []:
            if isinstance(a, dict) and (a.get("file_name") or a.get("filename")):
                names.append(str(a.get("file_name") or a.get("filename")))
    if names:
        text = (str(text) + "\n\n" if text else "") + "[مرفقات: " + "، ".join(dict.fromkeys(names)) + "]"
    for a in msg.get("attachments") or []:
        if isinstance(a, dict) and isinstance(a.get("extracted_content"), str) and a["extracted_content"].strip():
            name = str(a.get("file_name") or a.get("filename") or "مرفق")
            text = (str(text) + "\n\n" if text else "") + f"**📎 محتوى المرفق: {name}**\n\n~~~~\n{a['extracted_content'].rstrip()}\n~~~~"
    return str(text)


# ── كتل المحتوى (content_json) ────────────────────────────────────────────────────────────────────────
# كلود يضع في حقل text جملة احتياطية مكان كل كتلة لا يعرضها (thinking / tool_use / tool_result)؛
# المحتوى الفعلي في content. نُعيد الكتل مطبَّعة ومقصوصة لتعرضها الواجهة بدل الجملة.
UNSUPPORTED_BLOCK = "This block is not supported on your current device yet."
_UNSUPPORTED_RE = re.compile(r"(?:```[^\n]*\n)?[ \t]*" + re.escape(UNSUPPORTED_BLOCK) + r"[ \t]*(?:\n```)?")
_ATTACH_MARKERS = ("[مرفقات: ", "**📎 محتوى المرفق: ")
BLOCK_CLIP = 6000


def strip_unsupported(text: str) -> str:
    """يحذف الجملة الاحتياطية (وسياجها ```) ويضغط الأسطر الفارغة التي تخلّفها."""
    if UNSUPPORTED_BLOCK not in (text or ""):
        return text or ""
    return re.sub(r"\n{3,}", "\n\n", _UNSUPPORTED_RE.sub("", text)).strip()


def _clip(s: str, limit: int = BLOCK_CLIP) -> tuple[str, bool]:
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False, indent=2)
    return (s, False) if len(s) <= limit else (s[:limit], True)


def _result_text(content) -> str:
    """نص tool_result: أجزاؤه النصية، ووصف قصير لما سواها (صور، معرفة، …)."""
    if isinstance(content, str):
        return content
    out = []
    for c in content if isinstance(content, list) else [content]:
        if isinstance(c, dict) and c.get("type") == "text":
            t = str(c.get("text") or "")
            try:                                    # JSON مضغوط في سطر واحد → منسّق للقراءة
                if t.lstrip()[:1] in "{[":
                    t = json.dumps(json.loads(t), ensure_ascii=False, indent=2)
            except ValueError:
                pass
            out.append(t)
        elif isinstance(c, dict):
            label = c.get("title") or c.get("name") or c.get("url") or ""
            out.append(f"[{c.get('type') or 'عنصر'}{': ' + str(label) if label else ''}]")
        elif c is not None:
            out.append(str(c))
    return "\n\n".join(out)


def display_blocks(content_json) -> list:
    """كتل الرسالة جاهزة للعرض: text / thinking / tool_use / tool_result / file. يُقصّ الطويل منها."""
    try:
        blocks = json.loads(content_json) if isinstance(content_json, str) else content_json
    except ValueError:
        return []
    out = []
    for b in blocks if isinstance(blocks, list) else []:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "text":
            text = strip_unsupported(str(b.get("text") or ""))
            if text.strip():
                out.append({"type": "text", "text": text})
        elif t == "thinking":
            text = str(b.get("thinking") or "").strip()
            sums = [str(s.get("summary") or "") for s in b.get("summaries") or [] if isinstance(s, dict) and s.get("summary")]
            if text or sums:
                body, cut = _clip(text)
                out.append({"type": "thinking", "text": body, "summary": sums[-1] if sums else "", "clipped": cut})
        elif t == "tool_use":
            inp = b.get("input")
            body, cut = _clip(inp if inp not in (None, {}) else "")
            out.append({"type": "tool_use", "id": b.get("id"), "name": str(b.get("name") or "أداة"),
                        "integration": b.get("integration_name") or "", "message": b.get("message") or "",
                        "input": body, "clipped": cut})
        elif t == "tool_result":
            body, cut = _clip(_result_text(b.get("content")))
            out.append({"type": "tool_result", "tool_use_id": b.get("tool_use_id"), "name": str(b.get("name") or ""),
                        "is_error": bool(b.get("is_error")), "text": body, "clipped": cut})
        elif t in ("document", "image"):
            out.append({"type": "file", "kind": t, "title": str(b.get("title") or b.get("file_uuid") or t),
                        "attachment_id": b.get("attachment_id")})
    return out


def attachments_tail(text: str) -> str:
    """ذيل المرفقات الذي يُلحقه message_text بالنص (لا يوجد في content)."""
    idx = [i for i in (text.find("\n\n" + m) for m in _ATTACH_MARKERS) if i >= 0]
    if idx:
        return text[min(idx):].strip()
    return text.strip() if text.startswith(_ATTACH_MARKERS) else ""


def blocks_markdown(blocks: list, tools: bool = True) -> str:
    """نص مقروء من الكتل (للتصدير Markdown وسياق CLI): النص كما هو، والأدوات سطراً موجزاً."""
    out = []
    for b in blocks:
        if b["type"] == "text":
            out.append(b["text"].rstrip())
        elif tools and b["type"] == "tool_use":
            out.append(f"> 🔧 {b['name']}" + (f" — {b['message']}" if b.get("message") else ""))
        elif tools and b["type"] == "tool_result" and b.get("is_error"):
            out.append("> ⚠️ فشلت الأداة")
        elif b["type"] == "file":
            out.append(f"> 📎 {b['title']}")
    return "\n\n".join(x for x in out if x)


def natural_key(rec) -> Optional[str]:
    """المعرّف الطبيعي لسجل عام: uuid/id/run_id ثم أول حقل *_id، وإلا None (⇒ sha256)."""
    if not isinstance(rec, dict):
        return None
    for k in ("uuid", "id", "run_id"):
        if isinstance(rec.get(k), (str, int)) and str(rec[k]):
            return str(rec[k])
    for k, v in rec.items():
        if k.endswith("_id") and isinstance(v, (str, int)) and str(v):
            return str(v)
    return None


def new_stats() -> dict:
    return {k: 0 for k in STAT_KEYS}


class Archive:
    def __init__(self, data_dir: Path, imports_dir: Optional[Path] = None):
        self.data_dir = Path(data_dir)
        self.db_path = self.data_dir / "archive.db"
        self.files_dir = self.data_dir / "project_files"
        self.context_dir = self.data_dir / "tmp" / "archive-context"
        self.upload_dir = self.data_dir / "tmp" / "archive-upload"
        self.trash_dir = self.data_dir / "trash"
        self.lock_path = self.data_dir / "locks" / "archive-import.lock"
        self.imports_dir = Path(imports_dir) if imports_dir else self.data_dir.parent / "imports"
        self._ready = False

    # ── القاعدة ────────────────────────────────────────────────────────────────────────────────────────
    def _connect(self, autocommit: bool = False) -> sqlite3.Connection:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.db_path, timeout=30, isolation_level=None if autocommit else "")
        con.row_factory = sqlite3.Row
        if not self._ready:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
            for table, cols in MIGRATIONS.items():
                have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
                for name, decl in cols:
                    if name not in have:
                        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            con.executescript(SCHEMA_V2)
            for table, cols in MIGRATIONS_CHAT.items():
                have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
                for name, decl in cols:
                    if name not in have:
                        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            con.commit()
            self._ready = True
        return con

    @contextmanager
    def db(self):
        con = self._connect()
        try:
            with con:
                yield con
        finally:
            con.close()

    @contextmanager
    def import_lock(self):
        """استيراد واحد في وقت واحد (عبر العمليات والخيوط): الثاني يُرد بـ 409."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            raise ArchiveError("استيراد آخر يعمل الآن؛ انتظر حتى ينتهي", 409)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()

    # ── الاستيراد القديم: projects.json + conversations.json ─────────────────────────────────────────
    @staticmethod
    def _load_json(raw: bytes, name: str) -> list:
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as e:
            raise ArchiveError(f"{name}: ليس JSON صالحاً ({e})")
        if not isinstance(data, list):
            raise ArchiveError(f"{name}: المتوقع قائمة")
        return data

    def read_zip(self, blob: bytes) -> dict:
        """يقرأ projects.json و conversations.json من الأرشيف في الذاكرة (لا استخراج إلى القرص ⇒ لا مسارات خبيثة)."""
        if len(blob) > MAX_ZIP_BYTES:
            raise ArchiveError("ملف ZIP أكبر من 1 GB")
        try:
            zf = zipfile.ZipFile(io.BytesIO(blob))
        except zipfile.BadZipFile:
            raise ArchiveError("الملف ليس ZIP صالحاً")
        found: dict = {}
        with zf:
            for info in sorted(zf.infolist(), key=lambda i: i.filename.count("/")):
                base = info.filename.replace("\\", "/").split("/")[-1]
                if base in ("projects.json", "conversations.json") and base not in found and not info.is_dir():
                    if info.file_size > MAX_JSON_BYTES:
                        raise ArchiveError(f"{base} أكبر من الحد")
                    found[base] = self._load_json(zf.read(info), base)
        if not found:
            raise ArchiveError("لا projects.json ولا conversations.json داخل ملف ZIP")
        return found

    def read_folder(self, folder: Optional[Path] = None) -> tuple[dict, str]:
        """مجلد بالتصدير القديم: ملفا JSON مباشرة، وإلا أحدث ملف ZIP فيه."""
        d = Path(folder) if folder else self.imports_dir
        if not d.is_dir():
            raise ArchiveError(f"المجلد غير موجود: {d}", 404)
        found = {}
        for base in ("projects.json", "conversations.json"):
            if (d / base).is_file():
                found[base] = self._load_json((d / base).read_bytes(), base)
        if found:
            return found, str(d)
        zips = sorted(d.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not zips:
            raise ArchiveError(f"لا projects.json ولا conversations.json ولا ملف ZIP في {d}", 404)
        return self.read_zip(zips[0].read_bytes()), str(zips[0])

    def import_zip(self, blob: bytes) -> dict:          # ZIP واحد بلا مجلد: يُطبَّق الربط المحفوظ فقط
        return self.import_data(self.read_zip(blob), "zip")

    def import_folder(self) -> dict:
        return self.import_dir(self.imports_dir)

    def import_dir(self, folder: Path, source: Optional[str] = None) -> dict:
        """مجلد فيه ملفات <category>-<NNN>.zip ⇒ مجموعة تصدير؛ وإلا السلوك القديم."""
        folder = Path(folder)
        if not folder.is_dir():
            raise ArchiveError(f"المجلد غير موجود: {folder}", 404)
        if ax.has_export_set(folder):
            return self.import_export_set(folder, source)
        try:
            found, src = self.read_folder(folder)
        except ArchiveError:
            if not self._mapping_files(folder):
                raise
            found, src = {}, str(folder)           # ملف الربط وحده: يُحفظ ويُطبَّق على المحادثات الموجودة
        return self.import_data(found, source or src, folder)

    def import_data(self, found: dict, source: str = "", mapping_dir: Optional[Path] = None) -> dict:
        with self.import_lock():
            started, warnings, cats = now_iso(), [], {}
            mapping = self._load_mappings(mapping_dir, warnings)
            for cat, base, sub in (("projects", "projects.json", "project"), ("conversations", "conversations.json", "conversation")):
                if base in found:
                    items = found.get(base) or []
                    cats[cat] = self._import_category(cat, [(base, 0, base, lambda items=items, sub=sub: ((sub, x, {}) for x in items))],
                                                      warnings)
            self._apply_mappings(mapping, warnings)
            self._mapping_result(cats, mapping)
            return self._finish_run(started, source, None, [], cats, warnings)

    def import_records(self, source: str, batches: list, mapping_dir: Optional[Path] = None) -> dict:
        """سجلات جاهزة من حزمة ‎sync/‎ على خط الاستيراد نفسه (raw_records ثم الجداول المشتقة وسجل التشغيل).
        batches = ‎[(الفئة، دالة تولّد (sub, rec, extra))]‎. تفاضلي كأي استيراد: المطابق لا يُكتب، والأقدم يُترك."""
        with self.import_lock():
            started, warnings, cats = now_iso(), [], {}
            mapping = self._load_mappings(mapping_dir, warnings)
            for cat, factory in batches:
                cats[cat] = self._import_category(cat, [(source, 0, "", None), (source, 0, source, factory)], warnings)
            self._apply_mappings(mapping, warnings)
            self._mapping_result(cats, mapping)
            return self._finish_run(started, source, None, [], cats, warnings)

    # ── الاستيراد المقسَّم ─────────────────────────────────────────────────────────────────────────────
    def import_export_set(self, folder: Path, source: Optional[str] = None) -> dict:
        with self.import_lock():
            started = now_iso()
            disc = ax.discover(Path(folder))
            warnings = list(disc["warnings"])
            mapping = self._load_mappings(Path(folder), warnings)
            cats = {}
            for cat in ax.ordered_categories(disc["parts"]):
                if cat not in ax.CATEGORY_ORDER:
                    warnings.append(f"فئة غير معروفة «{cat}»: تُحفظ سجلاتها خاماً في raw_records")
                cats[cat] = self._import_category(cat, self._zip_sources(cat, disc["parts"][cat], warnings), warnings)
            self._apply_mappings(mapping, warnings)
            self._mapping_result(cats, mapping)
            return self._finish_run(started, source or str(folder), disc["manifest_created_at"], disc["files"], cats, warnings)

    # ── ربط المحادثات بالمشاريع (claude-project-mapping.json) ────────────────────────────────────────────
    @staticmethod
    def _mapping_files(folder: Optional[Path]) -> list:
        """ملفات الربط في المجلد، الأقدم أولاً (فالأحدث يغلب عند تعارض محادثة واحدة)."""
        if folder is None or not Path(folder).is_dir():
            return []
        return sorted((p for p in Path(folder).iterdir() if p.is_file() and MAPPING_RE.search(p.name)),
                      key=lambda p: (p.stat().st_mtime, p.name))

    @staticmethod
    def _mapping_entries(data) -> list:
        """الصيغ المقبولة: [{conversation_uuid, project_uuid, ...}] أو {"mappings": [...]} أو {conversation_uuid: project_uuid}."""
        if isinstance(data, dict) and isinstance(data.get("mappings"), list):
            data = data["mappings"]
        if isinstance(data, dict):
            return [{"conversation_uuid": k, "project_uuid": v} for k, v in data.items()]
        if isinstance(data, list):
            return data
        raise ValueError("المتوقع قائمة")

    def _load_mappings(self, folder: Optional[Path], warnings: list) -> dict:
        """يحفظ كل ملف ربط في conversation_project_map (upsert). الملف الغائب لا يمحو ربطاً محفوظاً."""
        st = {k: 0 for k in MAPPING_STAT_KEYS}
        for path in self._mapping_files(folder):
            try:
                if path.stat().st_size > MAX_JSON_BYTES:
                    raise ValueError("أكبر من الحد")
                entries = self._mapping_entries(json.loads(path.read_text(encoding="utf-8-sig")))
            except (ValueError, UnicodeDecodeError, OSError) as e:
                warnings.append(f"{path.name}: ملف ربط غير صالح ({type(e).__name__}: {e})؛ تُرك")
                continue
            st["files"] += 1
            now = now_iso()
            with self.db() as con:
                for e in entries:
                    st["records"] += 1
                    d = e if isinstance(e, dict) else {}
                    cuid, puid = str(d.get("conversation_uuid") or ""), str(d.get("project_uuid") or "")
                    if not (STRICT_UUID_RE.match(cuid) and STRICT_UUID_RE.match(puid)):
                        st["invalid"] += 1
                        warnings.append(f"{path.name}: سطر ربط بلا conversation_uuid/project_uuid صالحين: {str(d.get('conversation_name'))[:60]}")
                        continue
                    pname = str(d.get("project_name") or "").strip() or None
                    cname = str(d.get("conversation_name") or "").strip() or None
                    old = con.execute("SELECT project_uuid, project_name, conversation_name FROM conversation_project_map "
                                      "WHERE conversation_uuid = ?", (cuid,)).fetchone()
                    if old is not None and (old["project_uuid"], old["project_name"], old["conversation_name"]) == (puid, pname, cname):
                        st["unchanged"] += 1
                        continue
                    st["updated" if old is not None else "new"] += 1
                    con.execute("""INSERT INTO conversation_project_map (conversation_uuid, project_uuid, project_name, conversation_name,
                                       source, updated_at) VALUES (?, ?, ?, ?, ?, ?)
                                   ON CONFLICT (conversation_uuid) DO UPDATE SET project_uuid = excluded.project_uuid,
                                       project_name = COALESCE(excluded.project_name, conversation_project_map.project_name),
                                       conversation_name = COALESCE(excluded.conversation_name, conversation_project_map.conversation_name),
                                       source = excluded.source, updated_at = excluded.updated_at""",
                                (cuid, puid, pname, cname, path.name, now))
        return st

    @staticmethod
    def _mapping_result(cats: dict, mapping: dict) -> None:
        """«عامة» في نتيجة الاستيراد تُنقَص بما ربطه ملف الربط بعد بناء المحادثات (السجلات unchanged)."""
        c = cats.get("conversations")
        if c is not None and "general" in c:
            c["general"] = max(0, c["general"] - mapping["from_general"])
        if any(mapping.values()):                  # لا ملف ولا ربط محفوظ ⇒ لا قسم (نتيجة الاستيراد كما كانت)
            cats["project_mapping"] = {k: v for k, v in mapping.items() if k != "from_general"}

    def _apply_mappings(self, st: dict, warnings: list) -> None:
        """بعد الفئات كلها: كل ربط محفوظ يُفرض على المحادثات الموجودة (ومنها ما بقي «unchanged» فلم يُعَد بناؤه).
        محادثة لم تُستورد بعد ⇒ pending، وتُربط حين تصل في استيراد لاحق."""
        with self.db() as con:
            rows = con.execute("SELECT m.conversation_uuid, m.project_uuid, m.project_name, c.project_uuid AS current, "
                               "c.uuid IS NOT NULL AS present FROM conversation_project_map m "
                               "LEFT JOIN conversations c ON c.uuid = m.conversation_uuid").fetchall()
            for r in rows:
                if not r["present"]:
                    st["pending"] += 1
                    continue
                puid = r["project_uuid"]
                con.execute("INSERT OR IGNORE INTO projects (uuid, name, stub) VALUES (?, ?, 1)",
                            (puid, r["project_name"] or STUB_NAME.format(puid[:8])))
                if r["project_name"]:              # سطر بديل باسم مؤقت يأخذ الاسم الحقيقي من ملف الربط
                    con.execute("UPDATE projects SET name = ? WHERE uuid = ? AND stub = 1 AND name = ?",
                                (r["project_name"], puid, STUB_NAME.format(puid[:8])))
                st["from_general"] += 1 if r["current"] is None else 0
                if r["current"] == puid:
                    st["linked"] += 1
                    continue
                con.execute("UPDATE conversations SET project_uuid = ? WHERE uuid = ?", (puid, r["conversation_uuid"]))
                st["relinked"] += 1
        if st["pending"]:
            warnings.append(f"ملف الربط: {st['pending']} محادثة غير موجودة بعد في الأرشيف؛ ستُربط عند استيرادها")

    def _zip_sources(self, cat: str, parts: list, warnings: list):
        """(ملف المصدر، الجزء، اسم العضو، مولّد السجلات) لكل عضو JSON في كل جزء؛ كل ZIP يُفتح من مساره."""
        for part, path in parts:
            try:
                zf = zipfile.ZipFile(path)
            except (zipfile.BadZipFile, OSError) as e:
                warnings.append(f"{path.name}: ليس ZIP صالحاً ({type(e).__name__})؛ تُرك")
                yield path.name, part, None, None
                continue
            with zf:
                yield path.name, part, "", None          # علامة: جزء فُتح
                for info in zf.infolist():
                    name = info.filename.replace("\\", "/")
                    if info.is_dir():
                        continue
                    if not name.lower().endswith((".json", ".jsonl")):
                        warnings.append(f"{path.name}: عضو ليس JSON تُرك: {name}")
                        continue
                    yield path.name, part, name, (lambda info=info, name=name: self._member_records(cat, zf, info, name, warnings))

    def _member_records(self, cat: str, zf, info, name: str, warnings: list):
        base = name.split("/")[-1]
        stem = base.rsplit(".", 1)[0]
        with zf.open(info) as fh:
            if base.lower().endswith(".jsonl"):
                kind, data = "list", ax.iter_jsonl(fh)
            else:
                kind, data = ax.open_json(fh)
            items = data if kind == "list" else None

            if cat == "conversations" and (kind == "list" or isinstance(data, dict) and "uuid" in data):
                for c in (items if items is not None else [data]):
                    yield "conversation", c, {}
            elif cat == "projects" and (kind == "list" or isinstance(data, dict) and "uuid" in data):
                for p in (items if items is not None else [data]):
                    yield "project", p, {}
            elif cat == "memories" and isinstance(data, dict) and ("memory_files" in data or "project_memories" in data):
                acct = data.get("account_uuid")
                extra = sorted(set(data) - {"account_uuid", "memory_files", "project_memories"})
                if extra:
                    warnings.append(f"memories/{base}: مفاتيح غير معروفة حُفظت خاماً: {', '.join(extra)}")
                for f in data.get("memory_files") or []:
                    yield "memory_file", f, {"account_uuid": acct}
                for puid, content in (data.get("project_memories") or {}).items():
                    yield "project_memory", content, {"account_uuid": acct, "project_uuid": str(puid)}
                for k in extra:
                    yield "generic", {k: data[k]}, {"raw_category": f"{cat}/{name}", "key": k}
            elif cat == "claude_code_cloud" and stem in ("agents", "routines", "routine_runs"):
                rows = items if items is not None else (data.get("claude_code_cloud") if isinstance(data, dict) else None)
                if not isinstance(rows, list):
                    raise ValueError(f"{name}: المتوقع {{\"claude_code_cloud\": [...]}}")
                for r in rows:
                    yield stem, r, {}
            elif cat == "frames" and isinstance(data, dict) and isinstance(data.get("artifacts"), list):
                for a in data["artifacts"]:
                    yield "artifact", a, {}
            elif cat == "feedback" and isinstance(data, dict) and ("reflections" in data or "feedback" in data):
                acct = data.get("account_uuid")
                for r in data.get("reflections") or []:
                    yield "reflection", r, {"account_uuid": acct}
                for f in data.get("feedback") or []:
                    yield "feedback_item", f, {"account_uuid": acct}
            elif cat == "light_metadata":
                if base == "users.json":
                    for u in (items if items is not None else [data]):
                        yield "profile", u, {}
                elif base == "login_history.json":
                    events = items if items is not None else (data.get("login_events") if isinstance(data, dict) else None)
                    for e in events or []:
                        yield "login", e, {}
                else:                                  # بيانات شخصية محتملة: لا تُحفظ خاماً ولا يُذكر محتواها
                    warnings.append(f"light_metadata: عضو غير معروف تُرك: {base}")
                    if items is not None:
                        for _ in items:
                            pass
            else:
                known = cat in ax.CATEGORY_ORDER
                if known:
                    warnings.append(f"{cat}: عضو غير معروف حُفظ خاماً في raw_records: {name}")
                raw_cat = f"{cat}/{name}" if known else cat
                if items is None and isinstance(data, dict):
                    lists = [v for v in data.values() if isinstance(v, list)]
                    items = lists[0] if len(data) == 1 and lists else [data]
                elif items is None:
                    items = [data]
                for r in items:
                    yield "generic", r, {"raw_category": raw_cat, "member": name}

    def _import_category(self, cat: str, sources, warnings: list) -> dict:
        """معاملة واحدة للفئة؛ نقطة حفظ لكل عضو ولكل سجل: عضو معطوب أو سجل شاذ لا يُسقط الباقي."""
        st = new_stats()
        if cat == "conversations":
            st.update(messages=0, general=0)
        if cat == "projects":
            st["files"] = 0
        con = None
        try:
            con = self._connect(autocommit=True)
            con.execute("BEGIN")
            for source_file, part, member, factory in sources:
                if member is None or member == "":
                    st["parts"] += 1
                    if member is None:
                        st["errors"] += 1
                    continue
                local = {k: 0 for k in st}
                ctx = {"source_file": source_file if not member or member == source_file else f"{source_file}:{member}", "part": part}
                con.execute("SAVEPOINT member")
                try:
                    for sub, rec, extra in factory():
                        con.execute("SAVEPOINT rec")
                        try:
                            self._apply(con, cat, sub, rec, extra, local, ctx, warnings)
                            con.execute("RELEASE rec")
                        except (TypeError, AttributeError, KeyError, ValueError, ArchiveError, OSError) as e:
                            con.execute("ROLLBACK TO rec")
                            con.execute("RELEASE rec")
                            local["errors"] += 1
                            warnings.append(f"{cat}: سجل تُرك ({type(e).__name__})")
                    con.execute("RELEASE member")
                    for k, v in local.items():
                        st[k] += v
                except (ValueError, UnicodeDecodeError, zipfile.BadZipFile, zlib.error, EOFError, OSError) as e:
                    con.execute("ROLLBACK TO member")
                    con.execute("RELEASE member")
                    st["errors"] += 1
                    warnings.append(f"{source_file}: {member or ''} معطوب ({type(e).__name__})؛ تُرك وبقية الاستيراد تمضي")
            con.execute("COMMIT")
        except sqlite3.Error as e:
            if con is not None and con.in_transaction:
                con.execute("ROLLBACK")
            st["errors"] += 1
            warnings.append(f"{cat}: فشلت الفئة كلها وتراجعت ({type(e).__name__}: {e})")
        finally:
            if con is not None:
                con.close()
        return st

    def _apply(self, con, cat: str, sub: str, rec, extra: dict, st: dict, ctx: dict, warnings: list) -> None:
        st["records"] += 1
        if sub in ("profile", "login"):
            status = self._apply_private(con, sub, rec)
        else:
            raw_cat, key, derive = self._plan(con, cat, sub, rec, extra, st, warnings)
            status = self._raw(con, raw_cat, key, rec, ctx, derive)
            if derive is None and sub != "generic":
                st["invalid"] += 1
                return
        st[STATUS_KEY[status]] += 1
        if sub == "conversation" and status != "older":
            row = con.execute("SELECT project_uuid FROM conversations WHERE uuid = ?", (str(rec.get("uuid")),)).fetchone()
            st["general"] += 1 if row is not None and row[0] is None else 0

    def _plan(self, con, cat: str, sub: str, rec, extra: dict, st: dict, warnings: list) -> tuple:
        """(فئة raw_records، المفتاح الطبيعي أو None، دالة بناء الجداول المشتقة أو None للسجل غير الصالح)."""
        d = rec if isinstance(rec, dict) else {}
        if sub == "conversation":
            uid = str(d.get("uuid") or "")
            if not UUID_RE.match(uid):
                warnings.append(f"محادثة بلا uuid صالح: {str(d.get('name'))[:60]}")
                return cat, None, None
            return cat, uid, lambda status: self._write_conversation(con, rec, st)
        if sub == "project":
            uid = str(d.get("uuid") or "")
            if not UUID_RE.match(uid):
                warnings.append(f"مشروع بلا uuid صالح: {str(d.get('name'))[:60]}")
                return cat, None, None
            return cat, uid, lambda status: self._write_project(con, rec, st)
        if sub == "memory_file":
            path = str(d.get("path") or "")
            if not path:
                warnings.append("ملف ذاكرة بلا path")
                return cat, None, None
            return cat, path, lambda status: self._write_memory_file(con, rec, extra)
        if sub == "project_memory":
            puid = extra["project_uuid"]
            return cat, "project_memory:" + puid, lambda status: self._write_project_memory(con, puid, as_text(rec), extra)
        if sub in ("agents", "routines", "routine_runs"):
            raw_cat = f"{cat}/{sub}"
            if sub == "routine_runs":
                key = None
                for k in ("run_id", "session_id", "id"):
                    if d.get(k):
                        key = str(d[k])
                        break
                if key is None and d.get("routine_id"):
                    key = f"{d['routine_id']}|{d.get('started_at') or d.get('scheduled_for') or ''}"
                return raw_cat, key, lambda status: self._write_code(con, sub, rec, key or sha256_text(canonical(rec)))
            field = "agent_id" if sub == "agents" else "routine_id"
            if not d.get(field):
                warnings.append(f"{raw_cat}: سجل بلا {field}")
                return raw_cat, None, None
            return raw_cat, str(d[field]), lambda status: self._write_code(con, sub, rec, str(d[field]))
        if sub == "artifact":
            if not d.get("id"):
                warnings.append("إطار بلا id")
                return cat, None, None
            return cat, str(d["id"]), lambda status: self._write_artifact(con, rec)
        if sub == "reflection":
            acct = str(extra.get("account_uuid") or "")
            period = str(d.get("period") or "")
            if not period:
                warnings.append("تأمل بلا period")
                return f"{cat}/reflections", None, None
            return f"{cat}/reflections", f"{acct}|{period}", lambda status: con.execute(
                """INSERT OR REPLACE INTO reflections (account_uuid, period, content_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)""",
                (acct, period, json.dumps(d.get("content"), ensure_ascii=False), d.get("created_at"), d.get("updated_at")))
        if sub == "feedback_item":
            key = natural_key(rec) or "sha256:" + sha256_text(canonical(rec))
            return f"{cat}/feedback", key, lambda status: con.execute(
                "INSERT OR REPLACE INTO feedback_items (item_key, account_uuid, json) VALUES (?, ?, ?)",
                (key, extra.get("account_uuid"), canonical(rec)))
        # generic: فئة أو عضو غير معروف ⇒ raw_records وحده
        key = extra.get("key") or natural_key(rec)
        if key and extra.get("member"):
            key = f"{extra['member']}#{key}"
        return extra.get("raw_category") or cat, key, None

    def _raw(self, con, raw_cat: str, key: Optional[str], rec, ctx: dict, derive) -> str:
        """raw_records: مطابق ⇒ unchanged (لا كتابة إطلاقاً)، أقدم ⇒ older (يُترك)، وإلا new/updated وتُبنى الجداول المشتقة."""
        text = canonical(rec)
        sha = sha256_text(text)
        key = key or "sha256:" + sha
        row = con.execute("SELECT sha256 FROM raw_records WHERE category = ? AND record_key = ?", (raw_cat, key)).fetchone()
        if row is not None and row[0] == sha:
            return "unchanged"
        if row is not None and isinstance(rec, dict):
            old = con.execute("SELECT COALESCE(json_extract(json, '$.updated_at'), json_extract(json, '$.created_at')) "
                              "FROM raw_records WHERE category = ? AND record_key = ?", (raw_cat, key)).fetchone()[0]
            new = rec.get("updated_at") or rec.get("created_at")
            if old and new and str(new) < str(old):
                return "older"
        status = "updated" if row is not None else "new"
        if derive is not None and derive(status) == "older":
            return "older"
        now = now_iso()
        con.execute("""INSERT INTO raw_records (category, record_key, sha256, json, source_file, part, first_seen, last_seen)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (category, record_key) DO UPDATE SET sha256 = excluded.sha256, json = excluded.json,
                           source_file = excluded.source_file, part = excluded.part, last_seen = excluded.last_seen""",
                    (raw_cat, key, sha, text, ctx.get("source_file"), ctx.get("part"), now, now))
        return status

    def _apply_private(self, con, sub: str, rec) -> str:
        """light_metadata: جدولان معزولان وحدهما؛ لا raw_records ولا FTS ولا بحث."""
        d = rec if isinstance(rec, dict) else {}
        if sub == "profile":
            text = canonical(rec)
            uid = str(d.get("uuid") or "") or "sha256:" + sha256_text(text)
            row = con.execute("SELECT json FROM account_profile WHERE uuid = ?", (uid,)).fetchone()
            if row is not None and row[0] == text:
                return "unchanged"
            con.execute("""INSERT OR REPLACE INTO account_profile (uuid, full_name, email_address, verified_phone_number, json)
                           VALUES (?, ?, ?, ?, ?)""",
                        (uid, d.get("full_name"), d.get("email_address"), d.get("verified_phone_number"), text))
            return "updated" if row is not None else "new"
        loc = d.get("location_info") if isinstance(d.get("location_info"), dict) else {}
        key = sha256_text(f"{d.get('account_uuid')}|{d.get('timestamp')}|{d.get('ip_address')}|{d.get('method')}")
        cur = con.execute("""INSERT OR IGNORE INTO login_events (event_key, account_uuid, timestamp, ip_address, method, country, region,
                                 city, user_agent_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                          (key, d.get("account_uuid"), d.get("timestamp"), d.get("ip_address"), d.get("method"), loc.get("country"),
                           loc.get("region"), loc.get("city"), json.dumps(d.get("user_agent"), ensure_ascii=False)))
        return "new" if cur.rowcount else "unchanged"

    # ── بناء الجداول المشتقة ─────────────────────────────────────────────────────────────────────────────
    def _write_project(self, con, p: dict, st: dict) -> None:
        uid = str(p["uuid"])
        creator = p.get("creator") if isinstance(p.get("creator"), dict) else {}
        con.execute(
            """INSERT INTO projects (uuid, name, description, prompt_template, created_at, updated_at, starred, stub,
                                     is_private, is_starter_project, creator_name)
               VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
               ON CONFLICT (uuid) DO UPDATE SET name = excluded.name, description = excluded.description,
                   prompt_template = excluded.prompt_template, created_at = excluded.created_at,
                   updated_at = excluded.updated_at, starred = MAX(projects.starred, excluded.starred), stub = 0,
                   is_private = excluded.is_private, is_starter_project = excluded.is_starter_project,
                   creator_name = excluded.creator_name""",
            (uid, str(p.get("name") or ""), str(p.get("description") or ""), str(p.get("prompt_template") or ""),
             p.get("created_at"), p.get("updated_at"), 1 if p.get("is_starred") or p.get("starred") else 0,
             as_int(p.get("is_private")), as_int(p.get("is_starter_project")), creator.get("full_name")))
        for doc in p.get("docs") or []:
            if not isinstance(doc, dict):
                continue
            try:
                name = self._doc_filename(con, uid, doc)
            except ArchiveError:
                continue
            content = as_text(doc.get("content"))
            self._store_file(con, uid, name, content.encode("utf-8"), content, doc.get("created_at") or now_iso(), "export",
                             str(doc.get("uuid") or "") or None)
            st["files"] = st.get("files", 0) + 1

    def _doc_filename(self, con, project_uuid: str, doc: dict) -> str:
        """اسم الوثيقة على القرص: مربوط بـ doc_uuid؛ وثيقتان بالاسم نفسه ⇒ الثانية «<stem> (<uuid[:8]>)<ext>»،
        والملفات المرفوعة يدوياً لا يكتب فوقها الاستيراد."""
        base = safe_filename(doc.get("filename") or doc.get("file_name") or (str(doc.get("uuid") or "doc") + ".md"))
        duid = str(doc.get("uuid") or "") or None
        taken = lambda n: con.execute("SELECT doc_uuid, source FROM project_files WHERE project_uuid = ? AND filename = ?",
                                      (project_uuid, n)).fetchone()
        if duid:
            row = con.execute("SELECT id, filename, file_path FROM project_files WHERE project_uuid = ? AND doc_uuid = ?",
                              (project_uuid, duid)).fetchone()
            if row is not None:
                if row["filename"] != base and taken(base) is None:          # أُعيدت تسميتها في Claude: نقل لا حذف
                    old = Path(row["file_path"])
                    new = self.files_dir / project_uuid / base
                    if old.is_file() and old.parent == new.parent:
                        os.replace(old, new)
                    con.execute("UPDATE project_files SET filename = ?, file_path = ? WHERE id = ?", (base, str(new), row["id"]))
                    return base
                return row["filename"]
        t = taken(base)
        if t is None or (t["source"] == "export" and t["doc_uuid"] is None):  # حر، أو سطر قديم بلا doc_uuid يُتبنّى
            return base
        stem, ext = os.path.splitext(base)
        tag = re.sub(r"[^A-Za-z0-9-]", "", duid or sha256_text(canonical(doc)))
        for n in (8, 16, len(tag)):
            alt = safe_filename(f"{stem} ({tag[:n]}){ext}")
            if taken(alt) is None:
                return alt
        raise ArchiveError("لا اسم حر للوثيقة")

    def _store_file(self, con, project_uuid: str, name: str, raw: bytes, text: str, created_at: str, source: str,
                    doc_uuid: Optional[str] = None) -> int:
        folder = self.files_dir / project_uuid
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        tmp = folder / f".{name}.tmp"
        tmp.write_bytes(raw)
        tmp.replace(path)
        con.execute(
            """INSERT INTO project_files (project_uuid, filename, file_path, content_text, created_at, source, size, doc_uuid)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (project_uuid, filename) DO UPDATE SET file_path = excluded.file_path,
                   content_text = excluded.content_text, source = excluded.source, size = excluded.size,
                   doc_uuid = COALESCE(excluded.doc_uuid, project_files.doc_uuid)""",
            (project_uuid, name, str(path), text, created_at, source, len(raw), doc_uuid))
        return con.execute("SELECT id FROM project_files WHERE project_uuid = ? AND filename = ?", (project_uuid, name)).fetchone()["id"]

    def _write_conversation(self, con, c: dict, st: dict):
        uid = str(c["uuid"])
        proj = c.get("project") if isinstance(c.get("project"), dict) else {}
        puid = str(c.get("project_uuid") or proj.get("uuid") or "") or None
        if puid and not UUID_RE.match(puid):
            puid = None
        pname = None
        mapped = con.execute("SELECT project_uuid, project_name FROM conversation_project_map WHERE conversation_uuid = ?",
                             (uid,)).fetchone()
        if mapped is not None:                     # ملف الربط هو المرجع: يتقدّم على حقل المشروع في التصدير
            puid, pname = mapped["project_uuid"], mapped["project_name"]
        old = con.execute("SELECT updated_at, project_uuid, origin FROM conversations WHERE uuid = ?", (uid,)).fetchone()
        updated = c.get("updated_at") or c.get("created_at")
        # نسخة أرسلتها إضافة المتصفح (origin = sync) مختومة بوقت الإرسال لا بوقت المحادثة: التصدير الرسمي يصحّحها دائماً
        if old is not None and old["origin"] != "sync" and old["updated_at"] and updated and str(updated) < str(old["updated_at"]):
            return "older"
        if puid:   # مشروع لم يرد في projects.json: سطر بديل لا يمحو بيانات حقيقية لاحقة
            con.execute("INSERT OR IGNORE INTO projects (uuid, name, stub) VALUES (?, ?, 1)",
                        (puid, pname or str(proj.get("name") or STUB_NAME.format(puid[:8]))))
        if old is not None and puid is None:
            puid = old["project_uuid"]             # تصدير لاحق بلا حقل المشروع لا يفكّ ربطاً قائماً
        acct = c.get("account") if isinstance(c.get("account"), dict) else {}
        con.execute(
            """INSERT INTO conversations (uuid, name, project_uuid, created_at, updated_at, starred, summary, account_uuid)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (uuid) DO UPDATE SET name = excluded.name, project_uuid = excluded.project_uuid,
                   created_at = excluded.created_at, updated_at = excluded.updated_at,
                   starred = MAX(conversations.starred, excluded.starred), summary = excluded.summary,
                   account_uuid = COALESCE(excluded.account_uuid, conversations.account_uuid),
                   origin = CASE WHEN conversations.origin = 'sync' THEN 'export' ELSE conversations.origin END""",
            (uid, str(c.get("name") or ""), puid, c.get("created_at"), updated, 1 if c.get("is_starred") or c.get("starred") else 0,
             str(c.get("summary") or ""), acct.get("uuid") or c.get("account_uuid")))
        # رسائل أُضيفت في اللوحة (meta_json) تبقى: يُعاد بناء رسائل التصدير وحدها، وتُرقَّم رسائل اللوحة بعدها
        con.execute("DELETE FROM messages_fts WHERE message_id IN (SELECT id FROM messages WHERE conversation_uuid = ? "
                    "AND meta_json IS NULL)", (uid,))
        con.execute("DELETE FROM messages WHERE conversation_uuid = ? AND meta_json IS NULL", (uid,))
        hub_msgs = con.execute("SELECT COUNT(*) FROM messages WHERE conversation_uuid = ?", (uid,)).fetchone()[0]
        seen = set()
        for seq, m in enumerate(c.get("chat_messages") or c.get("messages") or []):
            if not isinstance(m, dict):
                continue
            mid = str(m.get("uuid") or "") or f"{uid}:{seq}"
            if mid in seen:
                continue
            seen.add(mid)
            text = message_text(m)
            content = m.get("content")
            con.execute("""INSERT OR REPLACE INTO messages (id, conversation_uuid, sender, text, created_at, seq, content_json, parent_uuid,
                                                         updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (mid, uid, str(m.get("sender") or m.get("role") or ""), text, m.get("created_at"), seq,
                         json.dumps(content, ensure_ascii=False) if content is not None else None,
                         m.get("parent_message_uuid"), m.get("updated_at")))
            con.execute("INSERT INTO messages_fts (text, message_id, conversation_uuid) VALUES (?, ?, ?)", (normalize(text), mid, uid))
            st["messages"] = st.get("messages", 0) + 1
        if hub_msgs:
            con.execute("UPDATE messages SET seq = seq + ? WHERE conversation_uuid = ? AND meta_json IS NOT NULL",
                        (len(seen) + 1000000, uid))
        return None

    @staticmethod
    def _write_project_memory(con, puid: str, content: str, extra: dict) -> None:
        """ذاكرة عُدّلت في اللوحة لا يكتب فوقها الاستيراد؛ النسخة الواردة تُحفظ مراجعةً (source=import) لمن أرادها."""
        row = con.execute("SELECT content, edited_at FROM project_memories WHERE project_uuid = ?", (puid,)).fetchone()
        if row is not None and row["edited_at"]:
            if row["content"] != content:
                add_memory_revision(con, "project", puid, content, "import")
            return
        con.execute("INSERT OR REPLACE INTO project_memories (project_uuid, content, account_uuid, edited_at, source) VALUES (?, ?, ?, NULL, ?)",
                    (puid, content, extra.get("account_uuid"), extra.get("source") or "export"))

    def _write_memory_file(self, con, rec: dict, extra: dict) -> None:
        path = str(rec["path"])
        m = MEMORY_PROJECT_RE.match(path)
        row = con.execute("SELECT content, edited_at FROM memory_files WHERE path = ?", (path,)).fetchone()
        if row is not None and row["edited_at"]:
            if row["content"] != as_text(rec.get("content")):
                add_memory_revision(con, "file", path, as_text(rec.get("content")), "import")
            return
        con.execute("INSERT OR REPLACE INTO memory_files (path, content, updated_at, account_uuid, project_uuid, source) VALUES (?, ?, ?, ?, ?, ?)",
                    (path, as_text(rec.get("content")), rec.get("updated_at"), extra.get("account_uuid"), m.group(1) if m else None,
                     extra.get("source") or "export"))

    def _write_code(self, con, sub: str, r: dict, key: str) -> None:
        g = r.get
        if sub == "agents":
            con.execute("""INSERT OR REPLACE INTO code_agents (agent_id, name, description, instructions, instructions_withheld,
                               instructions_app_text_left_out, created_at, updated_at, deleted_at, json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (key, g("name"), g("description"), g("instructions"), as_int(g("instructions_withheld")),
                         as_int(g("instructions_app_text_left_out")), g("created_at"), g("updated_at"), g("deleted_at"), canonical(r)))
        elif sub == "routines":
            sched = g("schedule") if isinstance(g("schedule"), dict) else {}
            con.execute("""INSERT OR REPLACE INTO code_routines (routine_id, agent_id, name, prompt, prompt_withheld, enabled, cron,
                               run_once_at, created_at, updated_at, ended_at, json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (key, g("agent_id"), g("name"), g("prompt"), as_int(g("prompt_withheld")), as_int(g("enabled")),
                         sched.get("cron"), sched.get("run_once_at"), g("created_at"), g("updated_at"), g("ended_at"), canonical(r)))
        else:
            con.execute("""INSERT OR REPLACE INTO code_routine_runs (run_key, routine_id, session_id, status, scheduled_for, started_at,
                               finished_at, json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (key, g("routine_id"), g("session_id"), g("status"), g("scheduled_for"), g("started_at"), g("finished_at"),
                         canonical(r)))

    def _write_artifact(self, con, a: dict) -> None:
        g = a.get
        con.execute("""INSERT OR REPLACE INTO artifacts (id, title, description, type, kind, visibility, link, created_at, updated_at,
                           last_used_on, view_count, unique_viewer_count, public_view_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (str(g("id")), g("title"), g("description"), g("type"), g("kind"), g("visibility"), g("link"), g("created_at"),
                     g("updated_at"), g("last_used_on"), g("view_count"), g("unique_viewer_count"), g("public_view_count")))

    def _finish_run(self, started: str, source: str, manifest_created_at, files: list, cats: dict, warnings: list) -> dict:
        finished = now_iso()
        with self.db() as con:
            run_id = con.execute(
                """INSERT INTO import_runs (started_at, finished_at, source, manifest_created_at, files_json, stats_json, warnings_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (started, finished, source, manifest_created_at, json.dumps(files, ensure_ascii=False),
                 json.dumps(cats, ensure_ascii=False), json.dumps(warnings[:500], ensure_ascii=False))).lastrowid
        p, c = cats.get("projects") or new_stats(), cats.get("conversations") or new_stats()
        return {"source": source, "run_id": run_id, "started_at": started, "finished_at": finished, "categories": cats,
                "parts": files, "warnings": warnings[:50], "warnings_total": len(warnings),
                "projects": p["new"] + p["updated"] + p["unchanged"], "projects_new": p["new"], "files": p.get("files", 0),
                "conversations": c["new"] + c["updated"] + c["unchanged"], "conversations_new": c["new"],
                "conversations_skipped_older": c["skipped_older"], "messages": c.get("messages", 0), "general": c.get("general", 0),
                "project_mapping": cats.get("project_mapping")}

    # ── الرفع المتعدد: stage ثم commit ──────────────────────────────────────────────────────────────────
    def stage_target(self, batch: str, filename: str) -> tuple[Path, Path]:
        if not BATCH_RE.match(batch or ""):
            raise ArchiveError("معرّف الدفعة غير صالح")
        name = safe_filename(filename)
        if not name.lower().endswith((".zip", ".json")):
            raise ArchiveError("المقبول: ملفات ZIP و manifest.json")
        folder = self.upload_dir / batch
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f".{name}.part", folder / name

    def discard_partial(self, tmp: Path, batch: str) -> None:
        """ملف رفع ناقص يُنقل إلى trash (لا حذف)."""
        if tmp.is_file():
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp), str(self.trash_dir / f"archive-upload-partial-{time.strftime('%Y%m%d-%H%M%S')}-{batch}-{tmp.name.lstrip('.')}"))

    def commit_batch(self, batch: str) -> dict:
        if not BATCH_RE.match(batch or ""):
            raise ArchiveError("معرّف الدفعة غير صالح")
        folder = self.upload_dir / batch
        if not folder.is_dir() or not any(p.is_file() and not p.name.startswith(".") for p in folder.iterdir()):
            raise ArchiveError("لا ملفات مرفوعة في هذه الدفعة", 404)
        res = self.import_dir(folder, f"upload:{batch}")
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        dest = self.trash_dir / f"archive-upload-{time.strftime('%Y%m%d-%H%M%S')}-{batch}"
        shutil.move(str(folder), str(dest))
        res["batch_trash"] = str(dest)
        return res

    # ── القراءة ────────────────────────────────────────────────────────────────────────────────────────
    def summary(self) -> dict:
        with self.db() as con:
            one = lambda q: con.execute(q).fetchone()[0]
            last = con.execute("SELECT id, started_at, finished_at, source, stats_json FROM import_runs ORDER BY id DESC LIMIT 1").fetchone()
            return {"projects": one("SELECT COUNT(*) FROM projects"), "files": one("SELECT COUNT(*) FROM project_files"),
                    "conversations": one("SELECT COUNT(*) FROM conversations"), "messages": one("SELECT COUNT(*) FROM messages"),
                    "general": one("SELECT COUNT(*) FROM conversations WHERE project_uuid IS NULL"),
                    "starred": one("SELECT COUNT(*) FROM conversations WHERE starred = 1"),
                    "memory_files": one("SELECT COUNT(*) FROM memory_files"), "project_memories": one("SELECT COUNT(*) FROM project_memories"),
                    "code_agents": one("SELECT COUNT(*) FROM code_agents"), "code_routines": one("SELECT COUNT(*) FROM code_routines"),
                    "code_routine_runs": one("SELECT COUNT(*) FROM code_routine_runs"), "artifacts": one("SELECT COUNT(*) FROM artifacts"),
                    "reflections": one("SELECT COUNT(*) FROM reflections"), "feedback_items": one("SELECT COUNT(*) FROM feedback_items"),
                    "login_events": one("SELECT COUNT(*) FROM login_events"), "raw_records": one("SELECT COUNT(*) FROM raw_records"),
                    "last_import": ({"id": last["id"], "started_at": last["started_at"], "finished_at": last["finished_at"],
                                     "source": last["source"], "stats": json.loads(last["stats_json"] or "{}")} if last else None),
                    "imports_dir": str(self.imports_dir), "db": str(self.db_path)}

    def import_runs(self, limit: int = 20) -> list:
        with self.db() as con:
            rows = con.execute("SELECT * FROM import_runs ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 200)),)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("files_json", "stats_json", "warnings_json"):
                d[k[:-5]] = json.loads(d.pop(k) or "null")
            out.append(d)
        return out

    def list_projects(self) -> list:
        with self.db() as con:
            rows = con.execute(
                """SELECT p.uuid, p.name, p.description, p.created_at, p.updated_at, p.starred, p.stub,
                          LENGTH(p.prompt_template) AS prompt_chars,
                          (SELECT COUNT(*) FROM conversations c WHERE c.project_uuid = p.uuid) AS conversations,
                          (SELECT COUNT(*) FROM project_files f WHERE f.project_uuid = p.uuid) AS files
                   FROM projects p ORDER BY p.starred DESC, COALESCE(p.updated_at, '') DESC, p.name""").fetchall()
            general = con.execute("SELECT COUNT(*) FROM conversations WHERE project_uuid IS NULL").fetchone()[0]
        out = [dict(r) for r in rows]
        out.append({"uuid": GENERAL, "name": GENERAL_NAME, "description": "محادثات غير مرتبطة بمشروع", "created_at": None,
                    "updated_at": None, "starred": 0, "stub": 0, "prompt_chars": 0, "conversations": general, "files": 0, "virtual": True})
        return out

    def _project_row(self, con, uid: str):
        row = con.execute("SELECT * FROM projects WHERE uuid = ?", (uid,)).fetchone()
        if row is None:
            raise ArchiveError("المشروع غير موجود", 404)
        return row

    def get_project(self, uid: str) -> dict:
        with self.db() as con:
            p = dict(self._project_row(con, uid))
            p["files"] = [dict(r) for r in con.execute(
                "SELECT id, filename, file_path, created_at, source, size, LENGTH(content_text) AS text_chars "
                "FROM project_files WHERE project_uuid = ? ORDER BY filename", (uid,))]
            p["conversations"] = con.execute("SELECT COUNT(*) FROM conversations WHERE project_uuid = ?", (uid,)).fetchone()[0]
            mem = con.execute("SELECT content FROM project_memories WHERE project_uuid = ?", (uid,)).fetchone()
            p["memory"] = mem[0] if mem else None
            p["memory_files"] = [dict(r) for r in con.execute(
                "SELECT path, updated_at, LENGTH(content) AS chars FROM memory_files WHERE project_uuid = ? ORDER BY path", (uid,))]
        p["files_dir"] = str(self.files_dir / uid)
        return p

    def get_file(self, project_uuid: str, file_id: int) -> dict:
        with self.db() as con:
            row = con.execute("SELECT * FROM project_files WHERE id = ? AND project_uuid = ?", (file_id, project_uuid)).fetchone()
        if row is None:
            raise ArchiveError("الملف غير موجود", 404)
        return dict(row)

    def add_file(self, project_uuid: str, filename: str, raw: bytes) -> dict:
        name = safe_filename(filename)
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise ArchiveError("الامتدادات المقبولة: " + " ".join(sorted(e.lstrip(".") for e in ALLOWED_EXT)))
        if not raw:
            raise ArchiveError("الملف فارغ")
        if len(raw) > MAX_FILE_BYTES:
            raise ArchiveError("الملف أكبر من 20 MB")
        text = raw.decode("utf-8", errors="replace") if ext in TEXT_EXT else self._pdf_text(raw)
        with self.db() as con:
            self._project_row(con, project_uuid)
            fid = self._store_file(con, project_uuid, name, raw, text, now_iso(), "upload")
        return self.get_file(project_uuid, fid)

    @staticmethod
    def _pdf_text(raw: bytes) -> str:
        """نص PDF عبر pdftotext إن وُجد على الجهاز؛ وإلا يبقى الملف محفوظاً بلا نص مستخرج."""
        exe = shutil.which("pdftotext")
        if not exe:
            return ""
        try:
            r = subprocess.run([exe, "-q", "-enc", "UTF-8", "-", "-"], input=raw, capture_output=True, timeout=60)
            return r.stdout.decode("utf-8", errors="replace") if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def delete_file(self, project_uuid: str, file_id: int) -> dict:
        row = self.get_file(project_uuid, file_id)
        path = Path(row["file_path"])
        moved = None
        root = (self.files_dir / project_uuid).resolve()
        if path.is_file() and path.resolve().parent == root:          # لا يُمسّ إلا ملف داخل مجلد المشروع في الأرشيف
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            moved = self.trash_dir / f"archive-{time.strftime('%Y%m%d-%H%M%S')}-{project_uuid[:8]}-{path.name}"
            shutil.move(str(path), str(moved))
        with self.db() as con:
            con.execute("DELETE FROM project_files WHERE id = ?", (file_id,))
        return {"deleted": row["filename"], "trash": str(moved) if moved else None}

    def search_terms(self, q: str) -> list:
        return [t for t in normalize(q).split() if t][:8]

    def list_conversations(self, q: str = "", project: str = "", starred: bool = False, limit: int = 200, offset: int = 0,
                           origin: str = "") -> dict:
        where, args = [], []
        if origin in ("hub", "export", "code", "sync"):
            where.append("c.origin = ?")
            args.append(origin)
        if project == GENERAL:
            where.append("c.project_uuid IS NULL")
        elif project:
            where.append("c.project_uuid = ?")
            args.append(project)
        if starred:
            where.append("c.starred = 1")
        terms = self.search_terms(q)
        snippet = "NULL"
        if terms:
            long = [t for t in terms if len(t) >= 3]
            short = [t for t in terms if len(t) < 3]
            conds, margs = [], []
            if long:      # trigram: كل كلمة عبارة مقتبسة، والكل مطلوب في الرسالة نفسها
                conds.append("messages_fts MATCH ?")
                margs.append(" AND ".join('"' + t.replace('"', '""') + '"' for t in long))
            for t in short:
                conds.append("messages_fts.text LIKE ? ESCAPE '\\'")
                margs.append("%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
            name_conds = " AND ".join("c.name LIKE ? ESCAPE '\\'" for _ in terms)
            name_args = ["%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for t in terms]
            where.append(f"(c.uuid IN (SELECT conversation_uuid FROM messages_fts WHERE {' AND '.join(conds)}) OR ({name_conds}))")
            args += margs + name_args
            snippet = (f"(SELECT m.text FROM messages m WHERE m.id = (SELECT message_id FROM messages_fts "
                       f"WHERE {' AND '.join(conds)} AND conversation_uuid = c.uuid LIMIT 1))")
        sql_where = ("WHERE " + " AND ".join(where)) if where else ""
        limit = max(1, min(int(limit), 500))
        with self.db() as con:
            total = con.execute(f"SELECT COUNT(*) FROM conversations c {sql_where}", args).fetchone()[0]
            rows = con.execute(
                f"""SELECT c.uuid, c.name, c.project_uuid, c.created_at, c.updated_at, c.starred, c.origin, p.name AS project_name,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_uuid = c.uuid) AS messages,
                           {snippet} AS snippet
                    FROM conversations c LEFT JOIN projects p ON p.uuid = c.project_uuid {sql_where}
                    ORDER BY COALESCE(c.updated_at, c.created_at, '') DESC, c.uuid LIMIT ? OFFSET ?""",
                (margs if terms else []) + args + [limit, max(0, int(offset))]).fetchall()
        items = [dict(r) for r in rows]
        for it in items:
            it["project_name"] = it["project_name"] or GENERAL_NAME
            it["snippet"] = self._snippet(it["snippet"], terms) if it["snippet"] else None
        return {"total": total, "items": items, "terms": terms}

    @staticmethod
    def _snippet(text: str, terms: list, width: int = 70) -> str:
        """مقطع من النص الأصلي حول أول كلمة بحث (الموضع يُحسب على النص المطبَّع ثم يُردّ إلى الأصل)."""
        norm, back = [], []
        for i, ch in enumerate(text):
            for n in normalize(ch):
                norm.append(n)
                back.append(i)
        joined = "".join(norm)
        hits = [i for i in (joined.find(t) for t in terms) if i >= 0]
        pos = back[min(hits)] if hits else 0
        a, b = max(0, pos - width), min(len(text), pos + width)
        return ("…" if a else "") + " ".join(text[a:b].split()) + ("…" if b < len(text) else "")

    def get_conversation(self, uid: str) -> dict:
        with self.db() as con:
            row = con.execute("SELECT c.*, p.name AS project_name FROM conversations c LEFT JOIN projects p ON p.uuid = c.project_uuid "
                              "WHERE c.uuid = ?", (uid,)).fetchone()
            if row is None:
                raise ArchiveError("المحادثة غير موجودة", 404)
            conv = dict(row)
            rows = con.execute("SELECT id, sender, text, created_at, content_json, meta_json FROM messages WHERE conversation_uuid = ? "
                               "ORDER BY seq", (uid,)).fetchall()
        conv["has_context"] = bool(conv.pop("context_json", None))
        try:
            conv["workspace"] = json.loads(conv.pop("workspace_json", None) or "null")
        except ValueError:
            conv["workspace"] = None
        conv["messages"] = []
        for r in rows:
            m = dict(r)
            m["meta"] = json.loads(m.pop("meta_json") or "null")
            blocks = display_blocks(m.pop("content_json")) if m["content_json"] else []
            if blocks:                  # الكتل الفعلية تُغني عن text (وفيه الجملة الاحتياطية)؛ يبقى ذيل المرفقات فقط
                m["blocks"] = blocks
                m["attachments"] = attachments_tail(m["text"])
                m["text"] = (blocks_markdown(blocks, tools=False) + ("\n\n" + m["attachments"] if m["attachments"] else "")).strip()
            else:
                m["text"] = strip_unsupported(m["text"])
            conv["messages"].append(m)
        conv["project_name"] = conv["project_name"] or GENERAL_NAME
        return conv

    def set_star(self, uid: str, starred: bool) -> dict:
        with self.db() as con:
            cur = con.execute("UPDATE conversations SET starred = ? WHERE uuid = ?", (1 if starred else 0, uid))
            if cur.rowcount == 0:
                raise ArchiveError("المحادثة غير موجودة", 404)
        return {"uuid": uid, "starred": 1 if starred else 0}

    # ── الأقسام الجديدة ───────────────────────────────────────────────────────────────────────────────
    def list_memory(self, q: str = "") -> dict:
        where, args = "", []
        terms = [t for t in str(q or "").lower().split() if t][:8]
        if terms:
            esc = lambda t: "%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where = "WHERE " + " AND ".join("(LOWER(m.path) LIKE ? ESCAPE '\\' OR LOWER(m.content) LIKE ? ESCAPE '\\')" for _ in terms)
            for t in terms:
                args += [esc(t), esc(t)]
        with self.db() as con:
            rows = con.execute(f"""SELECT m.path, m.updated_at, m.project_uuid, LENGTH(m.content) AS chars, p.name AS project_name
                                   FROM memory_files m LEFT JOIN projects p ON p.uuid = m.project_uuid {where} ORDER BY m.path""",
                               args).fetchall()
            pm = con.execute("""SELECT pm.project_uuid, LENGTH(pm.content) AS chars, p.name AS project_name FROM project_memories pm
                                LEFT JOIN projects p ON p.uuid = pm.project_uuid ORDER BY p.name""").fetchall()
        return {"files": [dict(r) for r in rows], "project_memories": [dict(r) for r in pm], "q": q}

    def get_memory(self, path: str) -> dict:
        with self.db() as con:
            row = con.execute("SELECT * FROM memory_files WHERE path = ?", (path,)).fetchone()
        if row is None:
            raise ArchiveError("ملف الذاكرة غير موجود", 404)
        return dict(row)

    def get_project_memory(self, uid: str) -> dict:
        with self.db() as con:
            row = con.execute("SELECT pm.*, p.name AS project_name FROM project_memories pm LEFT JOIN projects p ON p.uuid = pm.project_uuid "
                              "WHERE pm.project_uuid = ?", (uid,)).fetchone()
        if row is None:
            raise ArchiveError("لا ذاكرة لهذا المشروع", 404)
        return dict(row)

    def code_cloud(self) -> dict:
        with self.db() as con:
            agents = [dict(r) for r in con.execute("SELECT * FROM code_agents ORDER BY COALESCE(updated_at, '') DESC")]
            routines = [dict(r) for r in con.execute("SELECT * FROM code_routines ORDER BY COALESCE(updated_at, '') DESC")]
            runs = [dict(r) for r in con.execute("SELECT * FROM code_routine_runs ORDER BY COALESCE(started_at, scheduled_for, '') DESC")]
        for x in agents + routines + runs:
            x.pop("json", None)
        ids = {r["routine_id"] for r in routines}
        for r in routines:
            r["runs"] = [x for x in runs if x["routine_id"] == r["routine_id"]]
        return {"agents": agents, "routines": routines, "orphan_runs": [x for x in runs if x["routine_id"] not in ids]}

    def list_artifacts(self) -> list:
        with self.db() as con:
            return [dict(r) for r in con.execute("SELECT * FROM artifacts ORDER BY COALESCE(updated_at, created_at, '') DESC")]

    def list_reflections(self) -> dict:
        with self.db() as con:
            refl = [dict(r) for r in con.execute("SELECT * FROM reflections ORDER BY COALESCE(created_at, period) DESC")]
            fb = [dict(r) for r in con.execute("SELECT * FROM feedback_items ORDER BY item_key")]
        for r in refl:
            r["content"] = json.loads(r.pop("content_json") or "null")
        for f in fb:
            f["data"] = json.loads(f.pop("json") or "null")
        return {"reflections": refl, "feedback": fb}

    def private_account(self, reveal: bool = False) -> list:
        with self.db() as con:
            rows = [dict(r) for r in con.execute("SELECT uuid, full_name, email_address, verified_phone_number FROM account_profile")]
        if not reveal:
            for r in rows:
                r["email_address"], r["verified_phone_number"] = mask_email(r["email_address"]), mask_phone(r["verified_phone_number"])
        return rows

    def private_logins(self, reveal: bool = False, limit: int = 500) -> dict:
        with self.db() as con:
            total = con.execute("SELECT COUNT(*) FROM login_events").fetchone()[0]
            rows = [dict(r) for r in con.execute(
                "SELECT timestamp, ip_address, method, country, region, city, user_agent_json FROM login_events "
                "ORDER BY COALESCE(timestamp, '') DESC LIMIT ?", (max(1, min(int(limit), 5000)),))]
        for r in rows:
            r["user_agent"] = json.loads(r.pop("user_agent_json") or "null")
            if not reveal:
                r["ip_address"] = mask_ip(r["ip_address"])
        return {"total": total, "items": rows}

    # ── Markdown و سياق CLI ────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _who(sender: str) -> str:
        return {"human": "أنا", "user": "أنا", "assistant": "Claude"}.get(sender, sender or "؟")

    def markdown(self, uid: str) -> str:
        conv = self.get_conversation(uid)
        out = [f"# {conv['name'] or 'محادثة بلا عنوان'}", "",
               f"- المشروع: {conv['project_name']}", f"- أُنشئت: {conv['created_at'] or '—'} · آخر تحديث: {conv['updated_at'] or '—'}",
               f"- المعرّف: `{conv['uuid']}`", ""]
        for m in conv["messages"]:
            body = (blocks_markdown(m["blocks"]) + ("\n\n" + m["attachments"] if m["attachments"] else "")) if m.get("blocks") else m["text"]
            out += [f"## {self._who(m['sender'])}" + (f" — {m['created_at']}" if m["created_at"] else ""), "", body.rstrip(), ""]
        return "\n".join(out).rstrip() + "\n"

    def cli_context(self, uid: str, last: int = 12, max_chars: int = 4000) -> dict:
        """ملف سياق مؤقت + أمر claude جاهز. لا يُشغَّل شيء هنا: الأمر يشغّله المالك بنفسه على اشتراكه."""
        conv = self.get_conversation(uid)
        project = self.get_project(conv["project_uuid"]) if conv["project_uuid"] else None
        msgs = conv["messages"]
        last = max(1, min(int(last), 60))
        tail = msgs[-last:]
        clip = lambda s: s if len(s) <= max_chars else s[:max_chars] + f"\n… [اختُصر: {len(s) - max_chars} محرفاً]"
        first_human = next((m["text"] for m in msgs if m["sender"] in ("human", "user") and m["text"].strip()), "")
        lines = ["# سياق استكمال محادثة من أرشيف كلود", "",
                 "هذا سياق محادثة سابقة من Claude Desktop. اقرأه ثم أكمل من حيث انتهت المحادثة؛ لا تُعِد ما سبق.", "",
                 "## المشروع", "", f"- الاسم: {conv['project_name']}"]
        files = []
        if project:
            if project["description"]:
                lines.append(f"- الوصف: {project['description']}")
            lines += ["", "### تعليمات المشروع (prompt_template)", "", project["prompt_template"].strip() or "(لا تعليمات)", ""]
            files = [f for f in project["files"] if Path(f["file_path"]).is_file()]
            lines += ["### ملفات المعرفة (اقرأ منها ما تحتاجه)", ""]
            lines += [f"- `{f['file_path']}` ({f['size']} بايت)" for f in files] or ["(لا ملفات)"]
        lines += ["", "## ملخص المحادثة", "", f"- العنوان: {conv['name'] or '—'}",
                  f"- الرسائل: {len(msgs)} (من {conv['created_at'] or '—'} إلى {conv['updated_at'] or '—'})",
                  f"- أول طلب: {clip(first_human.strip())[:600] or '—'}", "",
                  f"## آخر {len(tail)} رسالة" + (f" (من {len(msgs)})" if len(msgs) > len(tail) else ""), ""]
        for m in tail:
            lines += [f"### {self._who(m['sender'])}", "", clip(m["text"].rstrip()), ""]
        self.context_dir.mkdir(parents=True, exist_ok=True)
        path = self.context_dir / f"{uid}.md"
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        cmd = ["claude"]
        if files:
            cmd += ["--add-dir", str(self.files_dir / conv["project_uuid"])]
        command = (" ".join(shlex.quote(x) for x in cmd) + f' --append-system-prompt "$(cat {shlex.quote(str(path))})" '
                   + shlex.quote("اقرأ سياق المحادثة السابقة ولخّص في ثلاثة أسطر أين توقفنا، ثم انتظر طلبي."))
        return {"context_file": str(path), "command": command, "messages_total": len(msgs), "messages_included": len(tail),
                "knowledge_files": [f["file_path"] for f in files], "bytes": path.stat().st_size,
                "note": "الأمر يستعمل تسجيل دخول claude الحالي (الاشتراك). إن كان ANTHROPIC_API_KEY معرَّفاً في الصدفة فاحذفه أولاً: unset ANTHROPIC_API_KEY"}


# ── FastAPI ──────────────────────────────────────────────────────────────────────────────────────────────
def build_router(data_dir: Path, hub_dir: Path, imports_dir: Optional[Path] = None):
    if APIRouter is None:
        raise RuntimeError("build_router needs fastapi")
    arc = Archive(Path(data_dir), imports_dir or Path(hub_dir) / "imports")
    router = APIRouter()
    ui_file = Path(hub_dir) / "static" / "archive.js"

    def run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ArchiveError as e:
            raise HTTPException(e.status, str(e))
        except sqlite3.Error as e:
            raise HTTPException(500, f"archive.db: {e}")

    @router.get("/archive-ui.js")
    def archive_ui():
        return FileResponse(ui_file, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @router.get("/api/archive/summary")
    def a_summary():
        return run(arc.summary)

    @router.get("/api/archive/import-runs")
    def a_import_runs(limit: int = 20):
        return run(arc.import_runs, limit)

    @router.post("/api/archive/import/upload")
    async def a_import_upload(request: Request):
        blob = await request.body()
        return await asyncio.to_thread(run, arc.import_zip, blob)

    @router.post("/api/archive/import/stage")
    async def a_import_stage(request: Request, batch: str = "", filename: str = ""):
        tmp, final = run(arc.stage_target, batch, filename)
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_STAGE_BYTES:
            raise HTTPException(413, "الملف أكبر من 4 GB")
        size = 0
        try:
            with open(tmp, "wb") as fh:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_STAGE_BYTES:
                        raise HTTPException(413, "الملف أكبر من 4 GB")
                    fh.write(chunk)
        except BaseException:
            arc.discard_partial(tmp, batch)
            raise
        if size == 0:
            arc.discard_partial(tmp, batch)
            raise HTTPException(400, "الملف فارغ")
        os.replace(tmp, final)
        return {"batch": batch, "filename": final.name, "size": size}

    @router.post("/api/archive/import/commit")
    async def a_import_commit(batch: str = ""):
        return await asyncio.to_thread(run, arc.commit_batch, batch)

    @router.post("/api/archive/import/folder")
    async def a_import_folder():
        return await asyncio.to_thread(run, arc.import_folder)

    @router.get("/api/archive/projects")
    def a_projects():
        return run(arc.list_projects)

    @router.get("/api/archive/projects/{uid}")
    def a_project(uid: str):
        return run(arc.get_project, uid)

    @router.get("/api/archive/projects/{uid}/files/{fid}")
    def a_file(uid: str, fid: int, raw: int = 0):
        row = run(arc.get_file, uid, fid)
        if raw:
            if not Path(row["file_path"]).is_file():
                raise HTTPException(404, "الملف غير موجود على القرص")
            return FileResponse(row["file_path"], filename=row["filename"])
        return row

    @router.post("/api/archive/projects/{uid}/files")
    async def a_file_add(uid: str, filename: str, request: Request):
        blob = await request.body()
        return await asyncio.to_thread(run, arc.add_file, uid, filename, blob)

    @router.delete("/api/archive/projects/{uid}/files/{fid}")
    def a_file_delete(uid: str, fid: int):
        return run(arc.delete_file, uid, fid)

    @router.get("/api/archive/conversations")
    def a_conversations(q: str = "", project: str = "", starred: int = 0, limit: int = 200, offset: int = 0, origin: str = ""):
        return run(arc.list_conversations, q, project, bool(starred), limit, offset, origin)

    @router.get("/api/archive/conversations/{uid}")
    def a_conversation(uid: str):
        return run(arc.get_conversation, uid)

    @router.post("/api/archive/conversations/{uid}/star")
    async def a_star(uid: str, request: Request):
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        return run(arc.set_star, uid, bool(body.get("starred")))

    @router.get("/api/archive/conversations/{uid}/markdown")
    def a_markdown(uid: str):
        return PlainTextResponse(run(arc.markdown, uid), media_type="text/markdown; charset=utf-8")

    @router.post("/api/archive/conversations/{uid}/cli-context")
    def a_cli(uid: str, last: int = 12):
        return run(arc.cli_context, uid, last)

    @router.get("/api/archive/memory")
    def a_memory(q: str = ""):
        return run(arc.list_memory, q)

    @router.get("/api/archive/memory/file")
    def a_memory_file(path: str):
        return run(arc.get_memory, path)

    @router.get("/api/archive/memory/project/{uid}")
    def a_memory_project(uid: str):
        return run(arc.get_project_memory, uid)

    @router.get("/api/archive/code")
    def a_code():
        return run(arc.code_cloud)

    @router.get("/api/archive/artifacts")
    def a_artifacts():
        return run(arc.list_artifacts)

    @router.get("/api/archive/reflections")
    def a_reflections():
        return run(arc.list_reflections)

    @router.get("/api/archive/private/account")
    def a_private_account(reveal: int = 0):
        return run(arc.private_account, bool(reveal))

    @router.get("/api/archive/private/logins")
    def a_private_logins(reveal: int = 0, limit: int = 500):
        return run(arc.private_logins, bool(reveal), limit)

    router.archive = arc          # للاختبارات
    return router
