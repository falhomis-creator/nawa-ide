"""عميل MCP لـ Nawa (المواصفة 003، الركيزة 3) — بالمكتبة القياسية، أدوات فقط (OD-003.10).

- ‎protocol.py‎  JSON-RPC 2.0: ‎initialize‎ و ‎tools/list‎ و ‎tools/call‎ بمهلة وإيقاف.
- ‎stdio.py‎     نقل العملية الفرعية (سطر JSON لكل رسالة)، بيئة دنيا، إنهاء مجموعة العملية.
- ‎http.py‎      Streamable HTTP (رد JSON أو SSE، ‎Mcp-Session-Id‎) مع توافق خلفي مع HTTP+SSE القديم.
- ‎store.py‎     ‎data/mcp-servers.json‎ (بلا أسرار) + قيم البيئة والترويسات في ‎data/secrets.json‎.
- ‎registry.py‎  جلسات الخوادم المفعّلة وكاش أدواتها.
- ‎desktop.py‎   اكتشاف ‎claude_desktop_config.json‎ ومعاينته واستيراد المختار — قراءة فقط (T8).
- ‎routes.py‎    ‎/api/mcp/*‎ وملف الواجهة ‎/connectors-ui.js‎ (الطبقة الوحيدة التي تعرف إطار الويب).

لا تعرف شيئاً عن المحادثات ولا الأوضاع ولا الموافقات: الجسر إلى المحرك في ‎agent/mcp_tools.py‎، والتنفيذ يمر من
‎agent/executor.py‎ وبوابة ‎agent/approvals.py‎ نفسها. الاعتماد: ‎agent → mcp_client → providers.store‎ (تخزين فقط)، ولا عكس."""
from .protocol import McpError, Session
from .registry import Registry
from .store import Store

__all__ = ["McpError", "Registry", "Session", "Store"]
