"""القائمة الموحّدة للحسابات: CLI (من ‎accounts.json‎، قراءة فقط) + مفتاح Anthropic القديم + حسابات المزوّدين."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

from .anthropic_api import AnthropicAdapter
from .base import CLI_DEFAULT, LEGACY_API, MODEL_RE, PROVIDERS, Account, Adapter, ProviderError
from .gemini_api import GeminiAdapter
from .openai_compat import OpenAICompatAdapter
from .openai_responses import OpenAIResponsesAdapter
from .presets import PRESETS, public_presets
from .store import JsonStore, Secrets

ADAPTERS = {"openai": OpenAICompatAdapter, "gemini": GeminiAdapter, "api": AnthropicAdapter}
ACCOUNT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
KEY_RE = re.compile(r"^[\x21-\x7e]{4,1000}$")           # ترويسة HTTP: ‏ASCII بلا مسافات ولا أسطر
MAX_ACCOUNTS = 60
MAX_MODELS = 3000
FIELDS = ("id", "provider", "label", "preset", "base_url", "enabled", "priority", "default_model", "models", "models_at", "last_check",
          "created", "think_tags", "api")
THINK_TAGS = ("auto", "off")            # حقل اختياري: غيابه في ملف قائم = auto
APIS = ("auto", "chat", "responses")    # حقل اختياري لحسابات OpenAI-compat: غيابه = auto


def api_of(acc: Account) -> str:
    """الواجهة الفعلية لحساب OpenAI-compat: اختيار المالك، وإلا ما يحدده الإعداد المسبق (Responses لـ OpenAI وحدها)."""
    if acc.provider != "openai":
        return ""
    return acc.api if acc.api in ("chat", "responses") else PRESETS.get(acc.preset, {}).get("api", "chat")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _is_local_host(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return "." not in host or host.endswith((".local", ".localhost", ".internal", ".lan"))


def normalize_base_url(raw: str) -> str:
    raw = str(raw or "").strip()
    try:
        u = urlsplit(raw)
        host, _ = u.hostname, u.port
    except ValueError:
        raise ProviderError("الرابط غير صالح")
    if u.scheme not in ("http", "https") or not host or len(raw) > 400 or re.search(r"[\s\x00-\x1f]", raw):
        raise ProviderError("الرابط يجب أن يبدأ بـ http:// أو https://")
    if u.username or u.password or u.query or u.fragment:
        raise ProviderError("الرابط بلا اسم مستخدم ولا معاملات (؟ أو #)؛ المفتاح يُدخل في خانته")
    if u.scheme == "http" and not _is_local_host(host):
        raise ProviderError("‏http غير مشفّر مسموح للعناوين المحلية فقط؛ استعمل https")
    path = re.sub(r"/(chat/completions|models)/*$", "", u.path.rstrip("/")).rstrip("/")
    return urlunsplit((u.scheme, u.netloc.lower(), path, "", ""))


def mask(key: Optional[str]) -> Optional[str]:
    """آخر أربعة أحرف فقط، ولا شيء من مفتاح قصير."""
    if not key:
        return None
    return "…" + key[-4:] if len(key) >= 12 else "…"


class Registry:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.cli_file = self.data_dir / "accounts.json"
        self.cli_dir = self.data_dir / "accounts"
        self.store = JsonStore(self.data_dir / "provider-accounts.json")
        self.secrets = Secrets(self.data_dir / "secrets.json")

    # ── القراءة ──────────────────────────────────────────────────────────────────────────────────────
    def _cli_accounts(self) -> list:
        try:
            rows = json.loads(self.cli_file.read_text(encoding="utf-8")).get("accounts")
        except (OSError, ValueError, AttributeError):
            rows = None
        out = []
        for a in rows if isinstance(rows, list) else []:
            if not isinstance(a, dict) or not ACCOUNT_ID_RE.match(str(a.get("id") or "")):
                continue
            out.append(Account(id=a["id"], provider="cli", label=str(a.get("label") or a["id"]), config_dir=str(a.get("config_dir") or ""),
                               enabled=bool(a.get("enabled", True)), priority=int(a.get("priority") or 0),
                               last_check=a.get("last_check"), created=a.get("created")))
        if not any(a.id == "default" for a in out):
            out.append(Account(id="default", provider="cli", label="الحساب الأساسي (~/.claude)", priority=1))
        return out

    def cli_config_dir(self, acc: Account) -> str:
        """CLAUDE_CONFIG_DIR المتحقَّق منه ("" = الأساسي). لا يُقبل إلا مجلد موجود داخل ‎data/accounts‎، كما في server.account_dir."""
        if not acc.config_dir:
            return ""
        real = os.path.realpath(os.path.expanduser(acc.config_dir))
        base = os.path.realpath(self.cli_dir)
        if not real.startswith(base + os.sep) or not ACCOUNT_ID_RE.match(os.path.basename(real)):
            raise ProviderError(f"مجلد الحساب «{acc.label}» خارج data/accounts", "account", 409)
        if not os.path.isdir(real):
            raise ProviderError(f"مجلد الحساب «{acc.label}» غير موجود", "account", 409)
        return real

    @staticmethod
    def _legacy_account(meta: dict) -> Account:
        return Account(id="anthropic", provider="api", label="Anthropic API", preset="anthropic", base_url=PRESETS["anthropic"]["base_url"],
                       priority=0, models=meta.get("models") or [], models_at=meta.get("models_at"), last_check=meta.get("last_check"))

    def accounts(self) -> list:
        d = self.store.read()
        rows = [Account(**{k: r[k] for k in FIELDS if k in r}) for r in d.get("accounts") or []
                if isinstance(r, dict) and r.get("id") and r.get("provider") in ADAPTERS]
        rank = {p: i for i, p in enumerate(PROVIDERS)}
        return sorted(self._cli_accounts() + [self._legacy_account(d.get("legacy") or {})] + rows,
                      key=lambda a: (rank[a.provider], a.priority, a.label))

    def get(self, ref: str) -> Account:
        for a in self.accounts():
            if a.ref == ref:
                return a
        raise ProviderError("الحساب غير موجود (ربما حُذف)؛ اختر حساباً آخر", "account", 404)

    def key(self, acc: Account) -> Optional[str]:
        if acc.provider == "cli":
            return None
        return self.secrets.legacy() if acc.ref == LEGACY_API else self.secrets.get(acc.id)

    def ready(self, acc: Account) -> bool:
        """قابل للاستعمال الآن: مفعّل، وله مفتاح إن كان يحتاجه."""
        if acc.provider == "cli":
            return True                     # enabled هناك يخص دور الحلقة الآلية، لا الاختيار اليدوي
        return acc.enabled and (bool(self.key(acc)) or bool(PRESETS.get(acc.preset, {}).get("key_optional")))

    def default_for(self, provider: str) -> Account:
        """الحساب حين لا يُذكر حساب: السلوك القديم لـ cli و api، وأول حساب جاهز لغيرهما."""
        if provider == "cli":
            return self.get(CLI_DEFAULT)
        rows = [a for a in self.accounts() if a.provider == provider]
        ready = next((a for a in rows if self.ready(a)), None)
        if ready is None and provider == "api":
            return self.get(LEGACY_API)
        if ready is None:
            raise ProviderError("لا حساب جاهزاً لهذا المزوّد؛ أضفه من «إدارة الحسابات»", "account", 409)
        return ready

    def adapter(self, acc: Account) -> Adapter:
        cls = ADAPTERS.get(acc.provider)
        if cls is None:
            raise ProviderError("هذا الحساب ليس حساب API", "account", 400)
        key = self.key(acc)
        if not key and not PRESETS.get(acc.preset, {}).get("key_optional"):
            raise ProviderError(f"لا مفتاح محفوظاً للحساب «{acc.label}»", "auth", 409)
        return (OpenAIResponsesAdapter if api_of(acc) == "responses" else cls)(acc, key)

    # ── العرض (بلا مفاتيح) ───────────────────────────────────────────────────────────────────────────
    def view(self, acc: Account, models: bool = False) -> dict:
        key = self.key(acc)
        out = {"ref": acc.ref, "id": acc.id, "provider": acc.provider, "label": acc.label, "preset": acc.preset, "base_url": acc.base_url,
               "enabled": acc.enabled, "priority": acc.priority, "default_model": acc.default_model, "ready": self.ready(acc),
               "think_tags": acc.think_tags, "api": acc.api, "api_effective": api_of(acc),
               "key_set": bool(key), "key_hint": mask(key), "models_count": len(acc.models), "models_at": acc.models_at,
               "last_check": acc.last_check,
               "managed_by": "accounts" if acc.provider == "cli" else ("chat-key" if acc.ref == LEGACY_API else "providers")}
        if models:
            out["models"] = acc.models
        return out

    def overview(self) -> dict:
        return {"accounts": [self.view(a) for a in self.accounts()], "presets": public_presets()}

    # ── الكتابة ──────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _find(d: dict, aid: str) -> dict:
        for r in d.get("accounts") or []:
            if r.get("id") == aid:
                return r
        raise ProviderError("الحساب غير موجود", "account", 404)

    @staticmethod
    def _label(v) -> str:
        v = re.sub(r"[\x00-\x1f]", " ", str(v or "")).strip()[:60]
        if not v:
            raise ProviderError("اسم الحساب مطلوب")
        return v

    @staticmethod
    def _model(v) -> str:
        v = str(v or "").strip()
        if v and not MODEL_RE.match(v):
            raise ProviderError("اسم الموديل غير صالح")
        return v

    @staticmethod
    def _priority(v) -> int:
        try:
            return max(0, min(999, int(v)))
        except (TypeError, ValueError):
            raise ProviderError("الأولوية: رقم غير صالح")

    @staticmethod
    def _key(v) -> str:
        v = str(v or "").strip()
        if not KEY_RE.match(v):
            raise ProviderError("المفتاح غير صالح (مسافات أو أحرف غير مسموحة)")
        return v

    @staticmethod
    def _think_tags(v) -> str:
        if v not in THINK_TAGS:
            raise ProviderError("think_tags: auto أو off")
        return v

    @staticmethod
    def _api(v, provider: str) -> str:
        if v not in APIS or (provider != "openai" and v != "auto"):
            raise ProviderError("api: auto أو chat أو responses (لحسابات OpenAI المتوافقة فقط)")
        return v

    def add(self, body: dict) -> dict:
        preset = PRESETS.get(str(body.get("preset") or ""))
        if preset is None:
            raise ProviderError("مزوّد غير معروف")
        base = preset["base_url"]
        if preset.get("editable_url") and body.get("base_url"):
            base = body["base_url"]
        if not base:
            raise ProviderError("Base URL مطلوب")
        base = normalize_base_url(base)
        key = self._key(body["key"]) if body.get("key") else None
        if not key and not preset.get("key_optional"):
            raise ProviderError("المفتاح مطلوب")
        row = {"id": "", "provider": preset["provider"], "label": self._label(body.get("label") or preset["label"]), "preset": body["preset"],
               "base_url": base, "enabled": True, "priority": self._priority(body.get("priority", 5)),
               "default_model": self._model(body.get("default_model")), "models": [], "models_at": None, "last_check": None, "created": now()}
        if "think_tags" in body:
            row["think_tags"] = self._think_tags(body["think_tags"])
        if "api" in body:
            row["api"] = self._api(body["api"], preset["provider"])

        def mutate(d):
            rows = d.setdefault("accounts", [])
            if len(rows) >= MAX_ACCOUNTS:
                raise ProviderError(f"بلغت الحد الأقصى ({MAX_ACCOUNTS} حساباً)", "account", 409)
            row["id"] = f"{body['preset']}-{uuid.uuid4().hex[:8]}"
            if key:
                self.secrets.put(row["id"], key)        # المفتاح أولاً: لا يظهر حساب بلا مفتاحه
            rows.append(row)
        self.store.update(mutate)
        return self.view(self.get(f"{row['provider']}:{row['id']}"))

    def _editable(self, ref: str) -> Account:
        acc = self.get(ref)
        if acc.provider == "cli":
            raise ProviderError("حسابات Claude CLI تُدار من «الحسابات (المحركات)»", "account", 409)
        if acc.ref == LEGACY_API:
            raise ProviderError("مفتاح Anthropic الأساسي يُدار من ⚙ إعدادات المحادثة", "account", 409)
        return acc

    def patch(self, ref: str, body: dict) -> dict:
        acc = self._editable(ref)
        key = self._key(body["key"]) if body.get("key") else None

        def mutate(d):
            r = self._find(d, acc.id)
            if "base_url" in body:
                if not PRESETS.get(acc.preset, {}).get("editable_url"):
                    raise ProviderError("رابط هذا المزوّد ثابت؛ استعمل «رابط مخصص» لغيره")
                new = normalize_base_url(body["base_url"])
                if urlsplit(new)[:2] != urlsplit(r["base_url"])[:2] and self.secrets.get(acc.id) and not key:
                    raise ProviderError("تغيّر المضيف: أدخل المفتاح من جديد حتى لا يُرسل المفتاح المحفوظ إلى خادم آخر", "account", 409)
                if new != r["base_url"]:
                    r.update(base_url=new, models=[], models_at=None, last_check=None)
            if "label" in body:
                r["label"] = self._label(body["label"])
            if "enabled" in body:
                r["enabled"] = bool(body["enabled"])
            if "priority" in body:
                r["priority"] = self._priority(body["priority"])
            if "default_model" in body:
                r["default_model"] = self._model(body["default_model"])
            if "think_tags" in body:
                r["think_tags"] = self._think_tags(body["think_tags"])
            if "api" in body:
                r["api"] = self._api(body["api"], acc.provider)
            if key:
                self.secrets.put(acc.id, key)
                r["last_check"] = None
        self.store.update(mutate)
        return self.view(self.get(ref))

    def delete_key(self, ref: str) -> dict:
        acc = self._editable(ref)
        self.secrets.put(acc.id, None)
        return self.view(self.get(ref))

    def delete(self, ref: str) -> dict:
        acc = self._editable(ref)
        self.secrets.put(acc.id, None)
        self.store.update(lambda d: d["accounts"].remove(self._find(d, acc.id)))
        return {"deleted": ref}

    # ── النماذج والفحص ───────────────────────────────────────────────────────────────────────────────
    def _record(self, acc: Account, patch: dict) -> None:
        def mutate(d):
            (d.setdefault("legacy", {}) if acc.ref == LEGACY_API else self._find(d, acc.id)).update(patch)
        self.store.update(mutate)

    def models(self, ref: str, refresh: bool = False) -> dict:
        acc = self.get(ref)
        if acc.provider == "cli":
            raise ProviderError("Claude CLI لا يتيح قائمة نماذج؛ اختر من القائمة أو اكتب الاسم", "account", 409)
        if refresh or not acc.models_at:
            rows = self.adapter(acc).list_models()[:MAX_MODELS]
            self._record(acc, {"models": rows, "models_at": now()})
            acc = self.get(ref)
        return {"ref": ref, "models": acc.models, "models_at": acc.models_at}

    def check(self, ref: str) -> dict:
        """فحص مجاني: يثبت المفتاح ويحدّث قائمة النماذج. الفشل نتيجةٌ تُحفظ، لا استثناء."""
        acc = self.get(ref)
        if acc.provider == "cli":
            raise ProviderError("افحص حساب Claude CLI من «الحسابات (المحركات)»", "account", 409)
        t0 = time.monotonic()
        rec = {"ok": False, "at": now(), "error": "", "key_verified": False}
        patch: dict = {}
        try:
            adapter = self.adapter(acc)
            rec["key_verified"] = adapter.verify_key()
            patch.update(models=adapter.list_models()[:MAX_MODELS], models_at=now())
            rec.update(ok=True, models=len(patch["models"]))
        except ProviderError as e:
            rec.update(error=str(e)[:400], kind=e.kind)
        rec["seconds"] = round(time.monotonic() - t0, 2)
        self._record(acc, {**patch, "last_check": rec})
        return {"check": rec, "account": self.view(self.get(ref))}
