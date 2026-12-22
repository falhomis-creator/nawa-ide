"""الأنواع المشتركة بين المزوّدين."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

# cli: ‏claude على الجهاز · api: ‏Anthropic · openai: كل متوافق مع OpenAI · gemini: ‏Google مباشرة
PROVIDERS = ("cli", "api", "openai", "gemini")
CLI_DEFAULT = "cli:default"
LEGACY_API = "api:anthropic"            # المفتاح المحفوظ من قبل في secrets.json (‎/api/chat/api-key‎)
# معرّفات النماذج عند المزوّدين تحوي / و ~ (مثل ‎deepseek/deepseek-chat‎)؛ لا مسافات ولا بداية بـ «-»
MODEL_RE = re.compile(r"^[A-Za-z0-9~][A-Za-z0-9._:/@+~\[\]-]{0,159}$")
SWITCHABLE = ("rate_limit", "quota", "overloaded")      # أخطاء يفيد معها حساب آخر

_SECRET_RE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{6,}|gsk_[A-Za-z0-9]{6,}|AIza[A-Za-z0-9_\-]{10,})")


def redact(text: str, *secrets: Optional[str]) -> str:
    """يحذف المفاتيح من نص خطأ قادم من مزوّد (بعضهم يعيد المفتاح في رسالته)."""
    text = str(text or "")
    for s in secrets:
        if s and len(s) >= 4:
            text = text.replace(s, "•••")
    return _SECRET_RE.sub("•••", text)


class ProviderError(Exception):
    """خطأ مزوّد مصنَّف. status: رمز HTTP الذي تعيده اللوحة إن وصل الخطأ إلى مسار."""

    def __init__(self, message: str, kind: str = "bad_request", status: int = 400, retry_after: Optional[float] = None,
                 http_status: Optional[int] = None):
        super().__init__(message)
        self.kind, self.status, self.retry_after, self.http_status = kind, status, retry_after, http_status


class Cancelled(Exception):
    """أوقف المالك التوليد."""


@dataclass
class Account:
    id: str
    provider: str
    label: str
    preset: str = ""
    base_url: str = ""
    enabled: bool = True
    priority: int = 5
    default_model: str = ""
    config_dir: str = ""                # حسابات CLI: قيمة CLAUDE_CONFIG_DIR ("" = ‎~/.claude)
    think_tags: str = "auto"            # OpenAI-compat: فصل ‎<think>‎ في بداية النص إلى كتلة تفكير — auto | off
    api: str = "auto"                   # OpenAI-compat: الواجهة — auto (بحسب الإعداد المسبق) | chat | responses
    models: list = field(default_factory=list)
    models_at: Optional[str] = None
    last_check: Optional[dict] = None
    created: Optional[str] = None

    @property
    def ref(self) -> str:
        return f"{self.provider}:{self.id}"


@dataclass
class TurnRequest:
    """طلب جولة واحدة بالصيغة الداخلية."""
    model: str
    system: str
    messages: list
    tools: list = field(default_factory=list)       # بصيغة project_tools.tool_defs
    effort: str = "high"
    allow_tools: bool = True                        # False: الأدوات معرَّفة لكن يُمنع استدعاؤها (طلب السقف الأخير)


@dataclass
class RoundResult:
    blocks: list                        # كتل الرد بالصيغة الداخلية، ومعها ما يلزم إعادته للمزوّد نفسه (signature وغيره)
    stop_reason: str
    usage: dict
    model: Optional[str] = None
    cost: Optional[float] = None        # إن أعاده المزوّد بنفسه (OpenRouter)


class Sink(Protocol):
    """ما يستقبل أحداث البث؛ chat_module.Job يحققه."""

    def on_message_start(self, model: Optional[str]) -> None: ...
    def on_block_start(self, index: int, block: dict) -> None: ...
    def on_delta(self, index: int, delta: dict) -> None: ...
    def on_block_stop(self, index: int) -> None: ...


class NullSink:
    def on_message_start(self, model): pass
    def on_block_start(self, index, block): pass
    def on_delta(self, index, delta): pass
    def on_block_stop(self, index): pass


class Adapter(ABC):
    """محوّل مزوّد HTTP. لا يعرف شيئاً عن قاعدة المحادثات ولا عن تنفيذ الأدوات."""

    def __init__(self, account: Account, key: Optional[str]):
        self.account, self.key = account, key

    @abstractmethod
    def stream(self, req: TurnRequest, sink: Sink, part: dict, cancel: Callable[[], bool] = lambda: False,
               on_open: Callable = lambda handle: None, notice: Callable[[str], None] = lambda text: None) -> RoundResult:
        """جولة مبثوثة. part يُملأ بالاستهلاك أثناء البث (يُحسب حتى لو أُوقفت). on_open يستلم مقبض الاتصال
        (له close) قبل انتظار الرد. يرفع Cancelled عند الإيقاف و ProviderError عند الفشل."""

    @abstractmethod
    def list_models(self) -> list:
        """⇒ [{"id", "label"}]"""

    def verify_key(self) -> bool:
        """طلب مجاني يثبت صلاحية المفتاح ⇒ True، أو False إن كان المزوّد لا يتيح إثباتها. يرفع ProviderError إن رُفض."""
        self.list_models()
        return True

    def complete(self, prompt: str, model: str, effort: str = "medium") -> str:
        """سؤال واحد بلا أدوات ⇒ نص الرد (استخراج الذاكرة)."""
        r = self.stream(TurnRequest(model=model, system="", effort=effort,
                                    messages=[{"role": "user", "content": [{"type": "text", "text": prompt}]}]), NullSink(), {})
        return "".join(b.get("text") or "" for b in r.blocks if b.get("type") == "text")


class BlockWriter:
    """يبني كتل الرد ويبث أحداثها معاً: كتلة نص أو تفكير مفتوحة واحدة، وأي عدد من كتل الأدوات."""

    def __init__(self, sink: Sink):
        self.sink, self.blocks, self.open = sink, [], set()

    def start(self, block: dict) -> int:
        self.blocks.append(block)
        i = len(self.blocks) - 1
        self.open.add(i)
        self.sink.on_block_start(i, {**block, **({"input": {}} if block["type"] == "tool_use" else {})})
        return i

    def stop(self, i: int) -> None:
        if i in self.open:
            self.open.discard(i)
            self.sink.on_block_stop(i)

    def close_all(self) -> None:
        for i in sorted(self.open):
            self.stop(i)

    def _flow(self, kind: str) -> int:
        """آخر كتلة إن كانت مفتوحة من النوع نفسه، وإلا كتلة جديدة بعد إغلاق ما قبلها."""
        last = len(self.blocks) - 1
        if last in self.open and self.blocks[last]["type"] == kind:
            return last
        for i in sorted(self.open):
            if self.blocks[i]["type"] in ("text", "thinking"):
                self.stop(i)
        return self.start({"type": kind, "thinking" if kind == "thinking" else "text": ""})

    def text(self, s: str) -> dict:
        i = self._flow("text")
        self.blocks[i]["text"] += s
        self.sink.on_delta(i, {"type": "text_delta", "text": s})
        return self.blocks[i]

    def thinking(self, s: str) -> dict:
        i = self._flow("thinking")
        self.blocks[i]["thinking"] += s
        if s:
            self.sink.on_delta(i, {"type": "thinking_delta", "thinking": s})
        return self.blocks[i]

    def tool_json(self, i: int, s: str) -> None:
        self.sink.on_delta(i, {"type": "input_json_delta", "partial_json": s})


def canonical_only(blocks: list) -> list:
    """نسخة بلا تفكير ولا حقول تخص مزوّداً بعينه: لإعادة جولات رد جاء من حساب أو نموذج آخر."""
    keep = {"text": ("type", "text"), "tool_use": ("type", "id", "name", "input"),
            "tool_result": ("type", "tool_use_id", "content", "is_error")}
    return [{k: b[k] for k in keep[b["type"]] if k in b} for b in blocks if b.get("type") in keep]


def result_text(content) -> str:
    """محتوى tool_result نصاً."""
    if isinstance(content, str):
        return content
    return "\n".join(str(b.get("text") or "") for b in content or [] if isinstance(b, dict))
