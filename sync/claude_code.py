"""الطبقة 1 — مرآة جلسات Claude Code المحلية (FR-401، FR-402): ماسح تزايدي لـ ‎<projects>/<مجلد>/<sessionId>.jsonl‎.

- تزايدي: لكل ملف إزاحة بايت في ‎sync_files‎؛ يُقرأ من الإزاحة حتى آخر سطر مكتمل (‎\\n‎). سطر ناقص (جلسة تُكتب الآن) لا يُحسب
  مقروءاً ويُقرأ حين يكتمل؛ سطر تالف يُتخطى ولا يوقف المسح (AC-4.2). ملف قصُر عن إزاحته يُعاد من أوله (المعرّفات تمنع التكرار).
- عديم الأثر عند التكرار: ‎messages.id‎ = ‎uuid‎ السطر و ‎INSERT OR IGNORE‎؛ المحادثة = معرّف الجلسة (اسم الملف)، ‎origin = code‎،
  تحت مشروع باسم مجلد عملها (‎cwd‎).
- لا يمس محادثات Nawa: جلسة أنشأتها اللوحة نفسها (‎cli_session_id‎ أو دور جارٍ) تُتخطى، ومحادثة موجودة بمصدر آخر لا تُكتب.
- قراءة فقط (G-07): الملفات تُفتح بـ ‎rb‎؛ لا كتابة ولا نقل ولا حذف. لا صور ولا تواقيع تفكير تُخزَّن، ونتائج الأدوات الطويلة تُقصّ."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Callable, Optional

from archive_module import UUID_RE, ArchiveError, normalize, now_iso

SOURCE = "code"
MAX_FILES = 5000                        # سقف ملفات المسح الواحد
MAX_READ = 64 * 1024 * 1024             # ما يُقرأ من ملف واحد في مسح واحد؛ الباقي في المسح التالي
MAX_LINE = 32 * 1024 * 1024
CLIP = 20000                            # نتيجة أداة أو وسائطها أطول من هذا تُقصّ عند التخزين
TITLE_MAX = 90
TITLE_KEYS = (("summary", "summary"), ("custom-title", "customTitle"), ("ai-title", "aiTitle"))
PROJECT_NOTE = "جلسات Claude Code — "


def project_id(cwd: str) -> str:
    return "code-" + hashlib.sha1(cwd.encode("utf-8", "replace")).hexdigest()[:20]


def _clip(text: str) -> str:
    return text if len(text) <= CLIP else text[:CLIP] + f"\n… [قُصّ {len(text) - CLIP} محرفاً]"


def _result_content(content):
    """محتوى ‎tool_result‎ نصاً مقصوصاً؛ الصور وما سواها وصفاً قصيراً (لا base64 في الأرشيف)."""
    if isinstance(content, str):
        return _clip(content)
    texts, others = [], []
    for c in content if isinstance(content, list) else []:
        if isinstance(c, dict) and c.get("type") == "text":
            texts.append(str(c.get("text") or ""))
        elif isinstance(c, dict):
            others.append(f"[{c.get('type') or 'عنصر'}]")
    return "\n\n".join(x for x in [_clip("\n\n".join(texts))] + others if x)


def blocks_of(content) -> list:
    """محتوى رسالة Claude Code ⇒ كتل بصيغة تصدير claude.ai (ما تعرضه ‎archive_module.display_blocks‎)."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content.strip() else []
    out = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "text" and str(b.get("text") or "").strip():
            out.append({"type": "text", "text": str(b["text"])})
        elif t == "thinking" and str(b.get("thinking") or "").strip():
            out.append({"type": "thinking", "thinking": _clip(str(b["thinking"]))})          # بلا التوقيع
        elif t == "tool_use":
            inp = b.get("input")
            if len(json.dumps(inp, ensure_ascii=False, default=str)) > CLIP:
                inp = {"…": _clip(json.dumps(inp, ensure_ascii=False, default=str))}
            out.append({"type": "tool_use", "id": b.get("id"), "name": str(b.get("name") or ""), "input": inp})
        elif t == "tool_result":
            out.append({"type": "tool_result", "tool_use_id": b.get("tool_use_id"), "content": _result_content(b.get("content")),
                        "is_error": bool(b.get("is_error"))})
        elif t in ("image", "document"):
            out.append({"type": t, "title": "صورة" if t == "image" else "مستند"})
    return out


def to_message(d: dict) -> Optional[dict]:
    """سطر JSONL ⇒ رسالة أرشيف أو None (سطور الحالة، السلاسل الجانبية، وما لا معرّف له)."""
    if d.get("type") not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
        return None
    msg, uid = d.get("message"), str(d.get("uuid") or "")
    if not isinstance(msg, dict) or not UUID_RE.match(uid):
        return None
    blocks = blocks_of(msg.get("content"))
    if not blocks:
        return None
    text = "\n\n".join(b["text"] for b in blocks if b["type"] == "text")
    only_results = all(b["type"] == "tool_result" for b in blocks)
    sender = "assistant" if d["type"] == "assistant" or only_results else "human"      # نتائج الأدوات في مجرى المساعد كتصدير claude.ai
    return {"id": uid, "sender": sender, "text": text, "created_at": d.get("timestamp") if isinstance(d.get("timestamp"), str) else None,
            "blocks": blocks, "parent": d.get("parentUuid") if isinstance(d.get("parentUuid"), str) else None,
            "model": msg.get("model") if isinstance(msg.get("model"), str) else None, "prompt": sender == "human"}


def read_new(path: Path, offset: int) -> tuple:
    """⇒ (الأسطر المكتملة بعد الإزاحة، الإزاحة الجديدة، بقي في الملف ما لم يُقرأ؟). قراءة فقط."""
    with open(path, "rb") as fh:
        fh.seek(offset)
        data = fh.read(MAX_READ + 1)
    more = len(data) > MAX_READ
    data = data[:MAX_READ]
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset if len(data) < MAX_LINE else offset + len(data), more          # سطر أطول من الحد: يُتخطى ولا يعلق المسح
    return data[:end].split(b"\n"), offset + end + 1, more


class CodeMirror:
    def __init__(self, archive, roots: Callable[[], list], own_sessions: Callable[[], set] = lambda: set()):
        """roots() ⇒ [{"path", "label", "exists"}] · own_sessions() ⇒ معرّفات جلسات CLI التي تديرها اللوحة الآن (أدوار جارية)."""
        self.arc, self.roots, self.own_sessions = archive, roots, own_sessions
        self.lock = threading.Lock()
        self.last: Optional[dict] = None

    def _own(self) -> set:
        """جلسات أنشأتها Nawa نفسها: محادثاتها موجودة أصلاً (origin = hub) فلا تُكرَّر مرآةً."""
        with self.arc.db() as con:
            ids = {r[0] for r in con.execute("SELECT cli_session_id FROM conversations WHERE cli_session_id IS NOT NULL")}
            ids |= {r[0] for r in con.execute("SELECT DISTINCT json_extract(meta_json, '$.session_id') FROM messages "
                                              "WHERE meta_json IS NOT NULL AND json_extract(meta_json, '$.session_id') IS NOT NULL")}
        return ids | {str(x) for x in (self.own_sessions() or ()) if x}

    def files(self) -> list:
        out = []
        for root in self.roots():
            base = Path(root["path"])
            if not root.get("exists") or not base.is_dir():
                continue
            try:
                dirs = sorted(d for d in base.iterdir() if d.is_dir())
            except OSError:
                continue
            for d in dirs:
                try:
                    out += [(f, d.name) for f in sorted(d.glob("*.jsonl")) if f.is_file()]
                except OSError:
                    continue
        return out[:MAX_FILES]

    def scan(self) -> dict:
        """مسح كل المصادر. ⇒ إحصاءات؛ خطأ ملف واحد لا يوقف غيره. مسح ثانٍ في الوقت نفسه ⇒ 409."""
        if not self.lock.acquire(blocking=False):
            raise ArchiveError("مسح جلسات Claude Code يعمل الآن", 409)
        try:
            st = {"files": 0, "unchanged": 0, "scanned": 0, "own": 0, "foreign": 0, "conversations_new": 0, "messages": 0,
                  "bad_lines": 0, "partial": 0, "errors": [], "started_at": now_iso()}
            own = self._own()
            for path, folder in self.files():
                st["files"] += 1
                if not UUID_RE.match(path.stem):
                    continue
                if path.stem in own:
                    st["own"] += 1
                    continue
                try:
                    self._file(path, folder, st)
                except (OSError, ValueError) as e:
                    st["errors"].append(f"{path.name}: {type(e).__name__}")
            st["errors"], st["finished_at"] = st["errors"][:20], now_iso()
            self.last = st
            return st
        finally:
            self.lock.release()

    def _file(self, path: Path, folder: str, st: dict) -> None:
        key, stat = str(path), path.stat()
        with self.arc.db() as con:
            row = con.execute("SELECT size, mtime_ns, read_offset, lines FROM sync_files WHERE path = ?", (key,)).fetchone()
        if row is not None and row["size"] == stat.st_size and row["mtime_ns"] == stat.st_mtime_ns:
            st["unchanged"] += 1
            return
        offset = row["read_offset"] if row is not None and stat.st_size >= row["read_offset"] else 0
        raw, new_offset, more = read_new(path, offset)
        st["scanned"] += 1
        st["partial"] += 1 if more else 0
        msgs, title, cwd, model, good = [], None, None, None, 0
        for line in raw:
            if not line.strip():
                continue
            try:
                d = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                st["bad_lines"] += 1                                    # سطر تالف: يُتخطى ولا يُحسب مقروءاً
                continue
            if not isinstance(d, dict):
                st["bad_lines"] += 1
                continue
            good += 1
            if cwd is None and isinstance(d.get("cwd"), str) and d["cwd"].strip():
                cwd = d["cwd"].strip()
            for kind, field in TITLE_KEYS:
                if d.get("type") == kind and isinstance(d.get(field), str) and d[field].strip():
                    title = d[field].strip()
            m = to_message(d)
            if m is not None:
                msgs.append(m)
                model = m["model"] or model
        uid = path.stem
        with self.arc.db() as con:
            conv = con.execute("SELECT origin, name, project_uuid FROM conversations WHERE uuid = ?", (uid,)).fetchone()
            if conv is not None and conv["origin"] != SOURCE:
                st["foreign"] += 1                                      # المعرّف نفسه لمحادثة من مصدر آخر: لا تُمس
            elif msgs or conv is not None:
                stamps = [m["created_at"] for m in msgs if m["created_at"]]
                if conv is None:
                    first = next((m["text"] for m in msgs if m["prompt"] and m["text"].strip()), "")
                    name = (title or first.strip().splitlines()[0] if (title or first.strip()) else f"جلسة Claude Code {uid[:8]}")[:TITLE_MAX]
                    puid = project_id(cwd or folder)
                    con.execute("INSERT OR IGNORE INTO projects (uuid, name, description, created_at, updated_at, stub) VALUES (?, ?, ?, ?, ?, 0)",
                                (puid, re.split(r"[\\/]", (cwd or "").rstrip("/\\"))[-1] or folder, PROJECT_NOTE + (cwd or folder),
                                 stamps[0] if stamps else now_iso(), stamps[0] if stamps else now_iso()))
                    con.execute("INSERT INTO conversations (uuid, name, project_uuid, created_at, updated_at, origin, model) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (uid, name, puid, stamps[0] if stamps else now_iso(), stamps[-1] if stamps else now_iso(), SOURCE, model))
                    st["conversations_new"] += 1
                elif title and not conv["name"]:
                    con.execute("UPDATE conversations SET name = ? WHERE uuid = ?", (title[:TITLE_MAX], uid))
                seq = con.execute("SELECT COALESCE(MAX(seq), -1) + 1 FROM messages WHERE conversation_uuid = ?", (uid,)).fetchone()[0]
                added = 0
                for m in msgs:
                    cur = con.execute("INSERT OR IGNORE INTO messages (id, conversation_uuid, sender, text, created_at, seq, content_json, parent_uuid) "
                                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                      (m["id"], uid, m["sender"], m["text"], m["created_at"], seq, json.dumps(m["blocks"], ensure_ascii=False), m["parent"]))
                    if cur.rowcount:
                        seq += 1
                        added += 1
                        if m["text"].strip():
                            con.execute("INSERT INTO messages_fts (text, message_id, conversation_uuid) VALUES (?, ?, ?)", (normalize(m["text"]), m["id"], uid))
                if added and stamps:
                    con.execute("UPDATE conversations SET updated_at = MAX(COALESCE(updated_at, ''), ?) WHERE uuid = ?", (stamps[-1], uid))
                st["messages"] += added
            # ملف لم يُستنفد (أكبر من سقف القراءة): وقت التعديل 0 فيُكمل المسح التالي من الإزاحة
            con.execute("""INSERT INTO sync_files (path, source, size, mtime_ns, read_offset, conversation_uuid, lines, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT (path) DO UPDATE SET size = excluded.size, mtime_ns = excluded.mtime_ns, read_offset = excluded.read_offset,
                               conversation_uuid = excluded.conversation_uuid, lines = excluded.lines, updated_at = excluded.updated_at""",
                        (key, SOURCE, stat.st_size, 0 if more else stat.st_mtime_ns, new_offset, uid,
                         (row["lines"] if row is not None and offset else 0) + good, now_iso()))

    def status(self) -> dict:
        with self.arc.db() as con:
            n = con.execute("SELECT COUNT(*), COALESCE(SUM(lines), 0) FROM sync_files WHERE source = ?", (SOURCE,)).fetchone()
            convs = con.execute("SELECT COUNT(*) FROM conversations WHERE origin = ?", (SOURCE,)).fetchone()[0]
        return {"files": n[0], "lines": n[1], "conversations": convs, "last": self.last}
