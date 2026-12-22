"""Anthropic: قائمة النماذج وفحص المفتاح. بث المحادثة يبقى في ‎chat_module._run_api‎ بحزمة anthropic، لأنه مرتبط بتوقيع
التفكير وبصمة البادئة والكاش؛ نقله هنا مخاطرة بلا فائدة للمالك."""
from __future__ import annotations

from .base import Adapter, ProviderError
from .transport import get_json


class AnthropicAdapter(Adapter):
    def stream(self, req, sink, part, cancel=lambda: False, on_open=lambda h: None, notice=lambda t: None):
        raise ProviderError("بث Anthropic يمر عبر chat_module", "bad_request", 500)

    def list_models(self) -> list:
        d = get_json(self.account.base_url + "/v1/models?limit=1000", {"x-api-key": self.key or "", "anthropic-version": "2023-06-01"}, self.key)
        return [{"id": str(m["id"]), "label": str(m.get("display_name") or m["id"])} for m in d.get("data") or [] if isinstance(m, dict) and m.get("id")]
