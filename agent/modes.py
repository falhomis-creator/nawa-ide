"""أوضاع الوكيل: لكل وضع أدواته وصلاحيته وتعليمته — بالطريقة نفسها على Anthropic API و OpenAI-compat و Gemini و Claude CLI.

الوضع **يضيّق** الصلاحية التي اختارها المالك ولا يرفعها إلى ‎auto‎ أبداً: ‎resolve‎ تحصر المطلوب بين أرضية الوضع وسقفه.
غياب الوضع (نص فارغ) = السلوك السابق حرفياً: لا تعليمة ولا قيد ولا تغيير في الصلاحية.
"""
from __future__ import annotations

import json

import project_tools as ptools

READ = tuple(d["name"] for d in ptools.TOOL_DEFS)            # read_file list_dir grep_search git_readonly
WRITE = tuple(ptools.WRITE_TOOLS)                             # write_file edit_file run_command
FILE_EDITS = ("write_file", "edit_file", "Edit", "Write", "NotebookEdit")      # تعديل ملف: بأسماء أدوات HTTP وأدوات Claude Code

# Claude CLI — مجموعة أدوات لكل مستوى صلاحية (الوضع يحدد المستوى، والمستوى يحدد الأعلام).
# قراءة (read): أدوات القراءة وحدها، وكلها في ‎--allowed-tools‎ فلا يُطلب لها إذن.
READ_TOOLS = ("Read", "Grep", "Glob", "WebSearch", "WebFetch")
# CLI تنفيذي (ask / auto): أدوات Claude Code الكاملة؛ كل ما يحتاج إذناً يصل إلى Claude Hub عبر ‎--permission-prompt-tool stdio‎
# (طلبات control_request من نوع can_use_tool على stdout، والرد control_response على stdin) فيقرر هو: بطاقة موافقة أو تلقائي.
EXEC_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "NotebookEdit", "Bash", "WebSearch", "WebFetch")
EXEC_ALLOWED = ("WebSearch", "WebFetch")          # بلا سؤال؛ القراءة داخل المجلد لا تسأل أصلاً في الوضع الافتراضي
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")
# طبقة ثانية فوق فحص Claude Hub (classify_command): قواعد رفض نصية لـ Claude Code نفسه. تُلتف بسهولة (bash -c، سكربت…)،
# فالحماية الأساسية هي أن كل أمر غير قرائي يمر على Claude Hub قبل تنفيذه.
CLI_DENY_RULES = ("Bash(rm -rf /:*)", "Bash(rm -rf /*:*)", "Bash(rm -rf ~:*)", "Bash(rm -rf ~/:*)", "Bash(rm -rf .:*)",
                  "Bash(rm -rf *:*)", "Bash(git push --force:*)", "Bash(git push -f:*)", "Bash(git push --force-with-lease:*)",
                  "Bash(git push --mirror:*)", "Bash(git reset --hard:*)", "Bash(git clean -f:*)", "Bash(git clean -fd:*)",
                  "Bash(git clean -fdx:*)", "Bash(git filter-branch:*)", "Bash(mkfs:*)", "Bash(shutdown:*)", "Bash(reboot:*)")
# hooks الإعدادات تُعطَّل في التنفيذي؛ ولا يُستعمل ‎--setting-sources‎ لأنه يُسقط المهارات والإضافات (CLAUDE.md و skills تبقى).
CLI_EXEC_SETTINGS = {"disableAllHooks": True, "permissions": {"deny": list(CLI_DENY_RULES)}}

# floor/ceiling: حدّا الصلاحية الفعلية · edits: none (لا تعديل) | permission (حسب الصلاحية) | approval (موافقة دائماً حتى في auto)
PROFILES = {
    "ask": {
        "label": "Ask", "description": "سؤال وشرح بقراءة المشروع — بلا تعديل ولا أوامر",
        "tools": READ, "cli_tools": READ_TOOLS, "floor": "off", "ceiling": "read", "edits": "none",
        "note": "وضع العمل: Ask (سؤال). أجب واشرح، واقرأ من المشروع ما يلزم للجواب. لا تعدّل ملفاً ولا تنفّذ أمراً في هذا الوضع؛ "
                "إن احتاج الجواب تعديلاً فاشرحه نصاً ولا تنفّذه."},
    "plan": {
        "label": "Plan", "description": "خطة مرقّمة قبل أي تنفيذ — قراءة فقط",
        "tools": READ, "cli_tools": READ_TOOLS, "floor": "read", "ceiling": "read", "edits": "none",
        "note": "وضع العمل: Plan (تخطيط). لا تنفّذ شيئاً ولا تعدّل ملفاً في هذا الوضع. اقرأ ما يلزم ثم قدّم خطة مرقّمة: الملفات التي "
                "ستتغير، الخطوات بالترتيب، المخاطر، وطريقة التحقق. انتظر موافقة المالك على الخطة قبل أي تنفيذ."},
    "agent": {
        "label": "Agent", "description": "تنفيذ: قراءة وتعديل ملفات وأوامر، بموافقة المالك أو تلقائياً كما اختار",
        "tools": READ + WRITE, "cli_tools": EXEC_TOOLS, "floor": "ask", "ceiling": "auto", "edits": "permission",
        "note": "وضع العمل: Agent (تنفيذ). نفّذ المطلوب بأصغر تغيير يحققه: اقرأ قبل أن تعدّل، وعدّل ما يلزم فقط، ثم تحقق بأمر مناسب "
                "واذكر باختصار ما تغيّر."},
    "debug": {
        "label": "Debug", "description": "تشخيص خلل: إعادة إنتاج ثم دليل ثم أصغر إصلاح — تعديل الملفات بموافقة دائماً",
        "tools": READ + WRITE, "cli_tools": EXEC_TOOLS, "floor": "ask", "ceiling": "auto", "edits": "approval",
        "note": "وضع العمل: Debug (تشخيص). أعد إنتاج الخلل أولاً، ثم اذكر فرضياتك، واجمع دليلاً لكل فرضية بالقراءة والأوامر قبل أي "
                "تعديل، ثم اقترح أصغر إصلاح. كل تعديل ملف في هذا الوضع يُعرض على المالك للموافقة. تحقق بعد الإصلاح بالأمر نفسه الذي أظهر الخلل."},
}
MODES = tuple(PROFILES)


def resolve(agent_mode: str, permission: str) -> str:
    """الصلاحية الفعلية لدور: المطلوبة محصورةً بين أرضية الوضع وسقفه. بلا وضع ⇒ كما هي. لا تصير ‎auto‎ إلا إن طُلبت."""
    if not agent_mode:
        return permission
    p, order = PROFILES[agent_mode], ptools.PERMISSIONS
    return order[min(max(order.index(permission), order.index(p["floor"])), order.index(p["ceiling"]))]


def system_note(agent_mode: str) -> str:
    return PROFILES[agent_mode]["note"] if agent_mode else ""


def note_suffix(agent_mode: str) -> str:
    """ما يُلحق بتعليمة النظام النصية (المحوّلات وملف سياق CLI): فارغ بلا وضع."""
    return ("\n\n" + PROFILES[agent_mode]["note"]) if agent_mode else ""


def tool_allowed(agent_mode: str, name) -> bool:
    """دفاع ثانٍ في المنفّذ: أداة خارج ملف الوضع تُرفض حتى لو طلبها النموذج."""
    return not agent_mode or name in PROFILES[agent_mode]["tools"]


def mcp_scope(perm: str) -> str:
    """أدوات MCP التي يراها الدور بصلاحيته الفعلية (FR-305): ‎none‎ · ‎read‎ (المصنّفة قراءةً وحدها) · ‎all‎.
    وضعا Ask و Plan سقفهما ‎read‎ فلا يريان أداة مغيِّرة؛ Agent و Debug (‎ask‎ / ‎auto‎) يريان الكل."""
    return {"read": "read", "ask": "all", "auto": "all"}.get(perm, "none")


def edit_needs_approval(agent_mode: str, name) -> bool:
    """‎debug‎: تعديل الملفات بموافقة المالك دائماً، حتى في ‎auto‎."""
    return bool(agent_mode) and PROFILES[agent_mode]["edits"] == "approval" and name in FILE_EDITS


def cli_flags(perm: str) -> list:
    """أعلام أدوات claude للصلاحية الفعلية: off بلا أدوات · read أدوات القراءة · ask/auto كاملة بموافقة عبر stdio."""
    if perm == "read":
        return ["--tools", ",".join(READ_TOOLS), "--allowed-tools", ",".join(READ_TOOLS)]
    if perm in ("ask", "auto"):
        return ["--tools", ",".join(EXEC_TOOLS), "--allowed-tools", ",".join(EXEC_ALLOWED),
                "--permission-mode", "default", "--permission-prompt-tool", "stdio",
                "--settings", json.dumps(CLI_EXEC_SETTINGS, ensure_ascii=False)]
    return ["--tools", ""]


def describe(settings: dict) -> dict:
    """ما تبني منه الواجهة منتقي الوضع (GET /api/agent/config)."""
    return {"modes": [{"id": k, "label": p["label"], "description": p["description"], "tools": list(p["tools"]),
                       "cli_tools": list(p["cli_tools"]),
                       "permission": {"floor": p["floor"], "ceiling": p["ceiling"], "edits": p["edits"]}} for k, p in PROFILES.items()],
            "default": settings.get("agent_mode") or "",
            "checkpoints": {"enabled": bool(settings.get("checkpoints", True)), "keep": int(settings.get("checkpoint_keep") or 100)}}
