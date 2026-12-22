"""بديل الحساب عند بلوغ الحد: حساب آخر يقدّم **الموديل نفسه من المكان نفسه** (حسابات Claude CLI بينها، أو مفتاح آخر للرابط نفسه).
لا يُبدَّل الموديل ولا المزوّد أبداً دون علم المالك، والميزة مطفأة حتى يفعّلها (auto_fallback)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from typing import Optional

from .base import CLI_DEFAULT, SWITCHABLE, Account, ProviderError
from .registry import Registry

COOLDOWN_S = {"rate_limit": 300, "quota": 3600, "overloaded": 60}
CLI_COOLDOWN_S = 1800


class Router:
    def __init__(self, registry: Registry):
        self.registry = registry
        self._cool: dict = {}           # (ref, model) ⇒ وقت الانتهاء

    def note_failure(self, acc: Account, model: str, kind: str, retry_after: Optional[float] = None) -> None:
        if kind in SWITCHABLE:
            wait = retry_after or (CLI_COOLDOWN_S if acc.provider == "cli" else COOLDOWN_S[kind])
            self._cool[(acc.ref, model)] = time.time() + wait

    def cooling(self, acc: Account, model: str) -> bool:
        if self._cool.get((acc.ref, model), 0) > time.time():
            return True
        return acc.provider == "cli" and self._loop_cooling(acc.id, model)

    def _loop_cooling(self, aid: str, model: str) -> bool:
        """استراحات سجّلتها حلقة handoff (‎accounts-state.json‎ يملكه السكربت: قراءة فقط)."""
        try:
            st = json.loads((self.registry.data_dir / "accounts-state.json").read_text(encoding="utf-8"))
            until = datetime.fromisoformat(st["accounts"][aid]["cooldown"][model])
            return (until if until.tzinfo else until.astimezone()).timestamp() > time.time()
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def _logged_in(self, acc: Account) -> bool:
        try:
            d = self.registry.cli_config_dir(acc) or os.path.expanduser("~/.claude")
        except ProviderError:
            return False
        return os.path.isfile(os.path.join(d, ".credentials.json"))      # وجود الملف فقط؛ لا يُقرأ

    def alternative(self, acc: Account, model: str, tried: set) -> Optional[Account]:
        for a in sorted(self.registry.accounts(), key=lambda a: a.priority):
            if a.provider != acc.provider or a.base_url != acc.base_url or a.ref in tried or not a.enabled or self.cooling(a, model):
                continue
            if a.provider == "cli":
                if a.ref != CLI_DEFAULT and not self._logged_in(a):
                    continue
            elif not self.registry.ready(a):
                continue
            return a
        return None
