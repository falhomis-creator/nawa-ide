"""مرآة Claude لـ Nawa (المواصفة 003، الركيزة 4) — تجلب ما عند Claude إلى أرشيف Nawa المحلي، ولا ترسل شيئاً إلى الخارج.

- ‎claude_code.py‎  الطبقة 1: ماسح تزايدي لجلسات Claude Code المحلية (JSONL) — قراءة فقط.
- ‎exports.py‎      الطبقة 2: مجلد التصدير المراقَب ‎data/imports/‎ (ZIP التصدير الرسمي، مع الذاكرة السحابية) والرفع من الواجهة.
- ‎endpoint.py‎     الطبقة 3: حراسة وتطبيع ‎POST /api/sync/claude‎ (إضافة المتصفح) — المهمة 10.
- ‎state.py‎        إعداد المرآة (‎data/sync.json‎)، مصادر المسح، مفاتيح حقن الذاكرة لكل مصدر، الاستطلاع الدوري الاختياري.
- ‎routes.py‎       ‎/api/sync/*‎ وملف الواجهة ‎/sync-ui.js‎.

كل شيء فوق ‎archive_module.Archive‎ وبخط استيراده التفاضلي؛ محادثات Nawa (‎origin = hub‎) لا تُمس. الاعتماد:
‎server.py → sync/ → archive_module‎ و ‎providers.store‎ (تخزين فقط)؛ لا تعرف ‎chat_module‎ ولا ‎agent/‎ (G-08: لا اتصال بـ claude.ai)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from archive_module import ArchiveError

from . import state
from .claude_code import CodeMirror
from .exports import Exports

__all__ = ["CodeMirror", "Exports", "Mirror"]


class Mirror:
    """واجهة واحدة للطبقتين المحليتين: الإعداد، المسح عند الطلب أو دورياً، والحالة."""

    def __init__(self, archive, data_dir: Path, global_memory: Optional[Path] = None, own_sessions: Optional[Callable[[], set]] = None,
                 mnt: Optional[Path] = None):
        self.arc, self.global_memory = archive, global_memory
        self.config = state.Config(data_dir)
        self.code = CodeMirror(archive, lambda: state.code_roots(self.config.read(), mnt), own_sessions or (lambda: set()))
        self.exports = Exports(archive, data_dir)
        self.poller = state.Poller(self._intervals, lambda name: self.scan(name))

    def _intervals(self) -> dict:
        cfg = self.config.read()
        return {"code": cfg["sync_code_interval_s"], "imports": cfg["sync_imports_interval_s"]}

    def scan(self, what: str = "all") -> dict:
        """what: ‎all‎ · ‎code‎ · ‎imports‎. طبقة مشغولة (409) تُذكر في نتيجتها ولا تمنع الأخرى."""
        if what not in ("all", "code", "imports"):
            raise ArchiveError("what: all أو code أو imports")
        out: dict = {}
        for name, fn in (("code", self.code.scan), ("imports", self.exports.scan)):
            if what in ("all", name):
                try:
                    out[name] = fn()
                except ArchiveError as e:
                    if e.status != 409:
                        raise
                    out[name] = {"busy": True, "error": str(e)}
        return out

    def status(self) -> dict:
        cfg = self.config.read()
        return {"config": cfg, "code": {**self.code.status(), "roots": self.code.roots()}, "imports": self.exports.status()}
