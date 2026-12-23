"""مخزن خوادم MCP: الإعداد في ‎data/mcp-servers.json‎ بلا أي سر، وقيم متغيرات البيئة وترويسات المصادقة في ‎data/secrets.json‎
تحت المفتاح ‎mcp‎ (FR-307). ما يخرج من ‎view‎ يحوي أسماء المتغيرات والترويسات دون قيمها.

خادم جديد أو مستورد يبدأ معطّلاً: خادم stdio = تشغيل أمر على الجهاز، فلا يعمل قبل أن يفعّله المالك."""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from providers.base import ProviderError, redact
from providers.store import JsonStore

from .http import RESERVED_HEADERS, check_url
from .protocol import CALL_TIMEOUT, McpError

ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")       # بلا «_»: فاصل مساحة الأسماء ‎mcp__<server>__<tool>‎
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,100}$")
TOOL_NAME_MAX = 200
MAX_SERVERS = 40
TRANSPORTS = ("stdio", "http")
PLATFORMS = ("wsl", "windows")
FIELDS = ("id", "label", "transport", "command", "args", "cwd", "url", "platform", "enabled", "trusted", "always_ask", "read_tools",
          "timeout", "source", "env_keys", "header_keys", "created", "last_check")


SECRET_FLAG_RE = re.compile(r"(?i)^--?[a-z0-9_.-]*(?:key|token|secret|password|passwd|pwd|auth|credential)[a-z0-9_.-]*$")
_SECRET_ARG_RES = (re.compile(r"(?i)(--?[a-z0-9_.-]*(?:key|token|secret|password|passwd|pwd|auth|credential)[a-z0-9_.-]*=).+"),
                   re.compile(r"(://)[^/@\s:]+:[^/@\s]+@"),
                   re.compile(r"\b(?:ghp_|gho_|github_pat_|glpat-|xox[abprs]-|ya29\.)[A-Za-z0-9_\-.]{6,}"))


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def mask_args(args) -> list:
    """وسائط سطر الأوامر للعرض: ما يشبه مفتاحاً يُحجب (قيمة خيار ‎--token‎، ‎user:pass@‎ في رابط، بادئات الرموز المعروفة).
    الوسائط نفسها تبقى في الإعداد لتشغيل الخادم؛ الحجب للردود والمعاينة وحدها."""
    out, hide = [], False
    for a in args or []:
        a = str(a)
        if hide and not a.startswith("-"):
            out.append("•••")
            hide = False
            continue
        hide = bool(SECRET_FLAG_RE.match(a))
        a = redact(a)
        a = _SECRET_ARG_RES[0].sub(lambda m: m.group(1) + "•••", a)
        a = _SECRET_ARG_RES[1].sub(lambda m: m.group(1) + "•••@", a)
        out.append(_SECRET_ARG_RES[2].sub("•••", a))
    return out


def slug(name: str) -> str:
    """اسم حر (من Claude Desktop مثلاً) ⇒ معرّف خادم صالح."""
    s = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:32].strip("-")
    return s if ID_RE.match(s or "") else "server"


def _text(v, n: int, what: str, required: bool = False) -> str:
    v = str(v if v is not None else "").strip()
    if len(v) > n or re.search(r"[\x00-\x1f]", v):
        raise McpError(f"{what}: قيمة غير صالحة", "config")
    if required and not v:
        raise McpError(f"{what} مطلوب", "config")
    return v


class Store:
    def __init__(self, data_dir: Path):
        self.file = JsonStore(Path(data_dir) / "mcp-servers.json")
        self.secrets = JsonStore(Path(data_dir) / "secrets.json")

    # ── القراءة ──────────────────────────────────────────────────────────────────────────────────────
    def servers(self) -> list:
        rows = self.file.read().get("servers")
        out = []
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and ID_RE.match(str(r.get("id") or "")) and r.get("transport") in TRANSPORTS:
                out.append({"label": r["id"], "command": "", "args": [], "cwd": "", "url": "", "platform": "wsl", "enabled": False,
                            "trusted": False, "always_ask": False, "read_tools": [], "timeout": CALL_TIMEOUT, "source": "manual",
                            "env_keys": [], "header_keys": [], "created": None, "last_check": None, **{k: r[k] for k in FIELDS if k in r}})
        return out

    def get(self, sid: str) -> dict:
        for r in self.servers():
            if r["id"] == sid:
                return r
        raise McpError("خادم MCP غير موجود (ربما حُذف)", "config", 404)

    def secret(self, sid: str) -> dict:
        """{"env": {...}, "headers": {...}} — للنقل وحده؛ لا يخرج في رد ولا حدث."""
        m = self.secrets.read().get("mcp")
        s = m.get(sid) if isinstance(m, dict) and isinstance(m.get(sid), dict) else {}
        pick = lambda k: {str(a): str(b) for a, b in s[k].items()} if isinstance(s.get(k), dict) else {}  # noqa: E731
        return {"env": pick("env"), "headers": pick("headers")}

    def secret_values(self, sid: str) -> list:
        """كل ما يجب ألا يظهر في نص خارج: قيم البيئة والترويسات، وجزء الترويسة بعد مخططها (‎Bearer <token>‎)."""
        s = self.secret(sid)
        parts = [p for v in s["headers"].values() for p in v.split() if len(p) >= 8]
        return [*s["env"].values(), *s["headers"].values(), *parts]

    @staticmethod
    def view(r: dict) -> dict:
        return {**{k: r[k] for k in FIELDS}, "args": mask_args(r["args"]), "name": f"mcp__{r['id']}"}

    def overview(self) -> dict:
        return {"servers": [self.view(r) for r in self.servers()]}

    # ── التحقق ───────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _pairs(body: dict, key: str, rx, what: str) -> dict:
        """‎{اسم: قيمة أو None للحذف}‎ بعد التحقق من الأسماء والقيم."""
        raw = body.get(key)
        if raw is None:
            return {}
        if not isinstance(raw, dict) or len(raw) > 40:
            raise McpError(f"{what}: كائن ‎{{اسم: قيمة}}‎", "config")
        out = {}
        for k, v in raw.items():
            if not rx.match(str(k)) or (key == "headers" and str(k).lower() in RESERVED_HEADERS):
                raise McpError(f"{what}: اسم غير مسموح ({str(k)[:40]})", "config")
            if v is not None and (not isinstance(v, str) or not v or len(v) > 8000 or re.search(r"[\x00-\x08\x0a-\x1f]", v)
                                  or (key == "headers" and not all(32 <= ord(c) < 127 for c in v))):
                raise McpError(f"{what}: قيمة «{k}» غير صالحة", "config")
            out[str(k)] = v
        return out

    @staticmethod
    def _apply(r: dict, body: dict) -> None:
        """حقول الإعداد غير السرية من جسم الطلب إلى الصف (ما ورد منها فقط)."""
        if "label" in body:
            r["label"] = _text(body["label"], 60, "الاسم") or r["id"]
        if "transport" in body:
            if body["transport"] not in TRANSPORTS:
                raise McpError("transport: stdio أو http", "config")
            r["transport"] = body["transport"]
        if "command" in body:
            r["command"] = _text(body["command"], 400, "الأمر")
        if "args" in body:
            a = body["args"]
            if not isinstance(a, list) or len(a) > 100 or any(not isinstance(x, str) or len(x) > 2000 or "\x00" in x for x in a):
                raise McpError("args: قائمة نصوص", "config")
            r["args"] = list(a)
        if "cwd" in body:
            cwd = _text(body["cwd"], 400, "مجلد العمل")
            if cwd and not os.path.isabs(os.path.expanduser(cwd)):
                raise McpError("مجلد العمل: مسار مطلق", "config")
            r["cwd"] = cwd
        if "url" in body:
            r["url"] = check_url(body["url"]) if body["url"] else ""
        if "platform" in body:
            if body["platform"] not in PLATFORMS:
                raise McpError("platform: wsl أو windows", "config")
            r["platform"] = body["platform"]
        for k in ("enabled", "trusted", "always_ask"):
            if k in body:
                r[k] = bool(body[k])
        if "read_tools" in body:
            t = body["read_tools"]
            if not isinstance(t, list) or len(t) > 300 or any(not isinstance(x, str) or not x or len(x) > TOOL_NAME_MAX for x in t):
                raise McpError("read_tools: قائمة أسماء أدوات", "config")
            r["read_tools"] = sorted(set(t))
        if "timeout" in body:
            try:
                r["timeout"] = float(max(5, min(600, float(body["timeout"]))))
            except (TypeError, ValueError):
                raise McpError("timeout: رقم بالثواني", "config")
        if r["transport"] == "stdio" and not r["command"]:
            raise McpError("خادم stdio يحتاج أمراً (command)", "config")
        if r["transport"] == "http" and not r["url"]:
            raise McpError("خادم http يحتاج رابطاً (url)", "config")

    def _write_secret(self, sid: str, env: dict, headers: dict, drop: bool = False) -> tuple:
        """⇒ (أسماء env، أسماء الترويسات) بعد الدمج. القيمة None تحذف الاسم."""
        keys: list = [[], []]

        def mutate(d):
            m = d.setdefault("mcp", {})
            if drop:
                m.pop(sid, None)
                return
            s = m.setdefault(sid, {})
            for i, (k, patch) in enumerate((("env", env), ("headers", headers))):
                cur = s[k] if isinstance(s.get(k), dict) else {}
                for name, v in patch.items():
                    if v is None:
                        cur.pop(name, None)
                    else:
                        cur[name] = v
                s[k] = cur
                keys[i] = sorted(cur)
            if not s["env"] and not s["headers"]:
                m.pop(sid, None)
        self._update(self.secrets, mutate)
        return keys[0], keys[1]

    @staticmethod
    def _update(store: JsonStore, mutate):
        try:
            return store.update(mutate)
        except ProviderError as e:
            raise McpError(str(e), "config", 500)

    # ── الكتابة ──────────────────────────────────────────────────────────────────────────────────────
    def add(self, body: dict) -> dict:
        sid = str(body.get("id") or "") or slug(body.get("label") or body.get("command") or "server")
        if not ID_RE.match(sid):
            raise McpError("معرّف الخادم: أحرف إنجليزية صغيرة وأرقام و «-» (حتى 32)", "config")
        env, headers = self._pairs(body, "env", ENV_RE, "متغيرات البيئة"), self._pairs(body, "headers", HEADER_RE, "الترويسات")
        row = {"id": sid, "label": sid, "transport": "stdio", "command": "", "args": [], "cwd": "", "url": "", "platform": "wsl",
               "enabled": False, "trusted": False, "always_ask": False, "read_tools": [], "timeout": CALL_TIMEOUT,
               "source": "desktop" if body.get("source") == "desktop" else "manual", "env_keys": [], "header_keys": [], "created": now(),
               "last_check": None}
        self._apply(row, {k: v for k, v in body.items() if k not in ("enabled", "trusted")})      # يبدأ معطّلاً وبلا ثقة دائماً

        def reserve(d):
            rows = d.setdefault("servers", [])
            if len(rows) >= MAX_SERVERS:
                raise McpError(f"بلغت الحد الأقصى ({MAX_SERVERS} خادماً)", "config", 409)
            taken = {r.get("id") for r in rows if isinstance(r, dict)}
            if row["id"] in taken:
                if body.get("id"):
                    raise McpError(f"يوجد خادم بالمعرّف «{row['id']}»", "config", 409)
                n = 2
                while f"{sid[:29]}-{n}" in taken:
                    n += 1
                row["id"] = f"{sid[:29]}-{n}"
                if row["label"] == sid:
                    row["label"] = row["id"]
            rows.append(row)
        self._update(self.file, reserve)
        if any(v is not None for v in (*env.values(), *headers.values())):
            row["env_keys"], row["header_keys"] = self._write_secret(row["id"], env, headers)
            self._update(self.file, lambda d: next(r for r in d["servers"] if r.get("id") == row["id"]).update(
                env_keys=row["env_keys"], header_keys=row["header_keys"]))
        return self.view(self.get(row["id"]))

    def patch(self, sid: str, body: dict) -> dict:
        self.get(sid)
        env, headers = self._pairs(body, "env", ENV_RE, "متغيرات البيئة"), self._pairs(body, "headers", HEADER_RE, "الترويسات")
        keys = self._write_secret(sid, env, headers) if env or headers else None

        def mutate(d):
            r = next((x for x in d.get("servers") or [] if isinstance(x, dict) and x.get("id") == sid), None)
            if r is None:
                raise McpError("خادم MCP غير موجود", "config", 404)
            full = {**self.get(sid), **r}
            before = (full["transport"], full["command"], full["args"], full["url"], full["platform"])
            self._apply(full, body)
            if keys is not None:
                full["env_keys"], full["header_keys"] = keys
            if before != (full["transport"], full["command"], full["args"], full["url"], full["platform"]):
                full["last_check"] = None       # ما فُحص لم يعد ما سيُشغَّل
            r.clear()
            r.update({k: full[k] for k in FIELDS})
        self._update(self.file, mutate)
        return self.view(self.get(sid))

    def record_check(self, sid: str, rec: dict) -> None:
        def mutate(d):
            for r in d.get("servers") or []:
                if isinstance(r, dict) and r.get("id") == sid:
                    r["last_check"] = rec
        self._update(self.file, mutate)

    def delete(self, sid: str) -> dict:
        self.get(sid)
        self._write_secret(sid, {}, {}, drop=True)
        self._update(self.file, lambda d: d.__setitem__("servers", [r for r in d.get("servers") or [] if not (isinstance(r, dict) and r.get("id") == sid)]))
        return {"deleted": sid}
