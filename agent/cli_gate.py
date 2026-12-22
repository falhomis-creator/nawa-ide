"""حارس Claude CLI: كل طلب إذن من claude (‎can_use_tool‎ عبر stdio) يُفحص هنا بقواعد أدوات API نفسها ثم يُسمح أو يُرفض أو يُعرض على المالك."""
from __future__ import annotations

import json
import os
from typing import Optional

import project_tools as ptools

from . import checkpoints, mcp_tools, modes, turn_context
from .approvals import APPROVAL_REJECTED, APPROVAL_TIMEOUT_MSG, await_approval
from .modes import EDIT_TOOLS, EXEC_ALLOWED


def cli_target(name: Optional[str], inp, root_local: Optional[str] = None) -> str:
    """الهدف المعروض لأداة Claude Code (المسار نسبياً إلى الجذر إن كان داخله)."""
    inp = inp if isinstance(inp, dict) else {}
    if name == "Bash":
        return str(inp.get("command") or "")[:200]
    if mcp_tools.is_mcp(name):
        return mcp_tools.target_of(inp)
    p = inp.get("file_path") or inp.get("notebook_path") or inp.get("path")
    if name in ("Grep", "Glob"):
        pat = str(inp.get("pattern") or "")
        return (pat + (f"  ({p})" if p else ""))[:200]
    if name == "WebFetch":
        return str(inp.get("url") or "")[:200]
    if name == "WebSearch":
        return str(inp.get("query") or "")[:200]
    p = str(p or "")
    if root_local and p.startswith(root_local.rstrip("/") + "/"):
        p = p[len(root_local.rstrip("/")) + 1:]
    return p[:200]


def build_plan(job, name: str, inp: dict) -> tuple:
    """طلب إذن من claude ⇒ (خطة للعرض/الموافقة، سبب الرفض أو None). نفس قواعد أدوات API: الجذر والملفات الحساسة و ‎.git/‎
    والأوامر التخريبية (رفض) و git push أو ذكر ملف حساس (موافقة يدوية حتى في auto)."""
    tools = job.cli_tools
    inp = inp if isinstance(inp, dict) else {}
    if mcp_tools.is_mcp(name):                  # خوادم Nawa الممرَّرة بـ ‎--mcp-config‎: التصنيف والنطاق في الجسر (FR-306)
        return mcp_tools.cli_plan(job, name, inp)
    if name in EDIT_TOOLS:
        path = inp.get("file_path") or inp.get("notebook_path")
        try:
            real, rel = tools.resolve_write(path)
        except ptools.ToolError as e:
            return None, f"{e} (رفضه Claude Hub)"
        protected = turn_context.blocked(job, rel)
        if protected:
            return None, protected
        plan = {"name": name, "target": rel, "escalate": None, "info": "", "diff": None}
        try:
            old = tools._read_text(real, rel, ptools.EDIT_MAX_BYTES) if os.path.isfile(real) else None
            new = None
            if name == "Write" and isinstance(inp.get("content"), str):
                new = inp["content"]
            elif name == "Edit" and old is not None and isinstance(inp.get("old_string"), str) and inp["old_string"] in old:
                new = old.replace(inp["old_string"], str(inp.get("new_string") or ""), -1 if inp.get("replace_all") else 1)
            if new is not None:
                plan["diff"], plus, minus = ptools.make_diff(rel, old, new)
                plan["info"] = ("ملف جديد · " if old is None else "") + f"+{plus} −{minus}"
        except (ptools.ToolError, OSError):
            pass
        return plan, None
    if name == "Bash":
        cmd = str(inp.get("command") or "")
        kind, why = ptools.classify_command(cmd)
        if kind == "deny":
            return None, f"أمر محظور ({why}) — رفضه Claude Hub في كل المستويات. اختر طريقة أخرى أو اطلب من المالك تنفيذه بنفسه."
        try:
            timeout = int(inp.get("timeout") or 0) // 1000 or None
        except (TypeError, ValueError):
            timeout = None
        return {"name": "Bash", "command": cmd, "target": cmd[:200], "env": "wsl", "cwd": job.cli_cwd, "timeout": timeout,
                "escalate": why if kind == "escalate" else None, "info": ""}, None
    target = cli_target(name, inp)
    if name in ("Read", "Grep", "Glob"):          # داخل المجلد لا يسأل claude أصلاً ⇒ هذا خارج الجذر
        if job.perm == "auto":
            return None, f"القراءة خارج مجلد المشروع ({target}) غير مسموحة في الوضع التلقائي (Claude Hub)."
        return {"name": name, "target": target, "command": f"{name} {target}", "env": "wsl", "cwd": job.cli_cwd,
                "escalate": "قراءة خارج مجلد المشروع", "info": ""}, None
    if name in EXEC_ALLOWED:
        return {"name": name, "target": target, "escalate": None, "info": ""}, None
    return {"name": name, "target": target, "command": f"{name} {json.dumps(inp, ensure_ascii=False)[:500]}", "env": "wsl",
            "cwd": job.cli_cwd, "escalate": f"أداة غير معتادة ({name})", "info": ""}, None


def permission(job, req: dict, timeout: float) -> dict:
    """can_use_tool ⇒ {"behavior": "allow", "updatedInput"} أو {"behavior": "deny", "message"}."""
    name, inp, tid = req.get("tool_name") or "", req.get("input") or {}, req.get("tool_use_id")
    s = job.cli_calls.get(tid) or {}
    if job.perm not in ("ask", "auto") or job.cli_tools is None:
        return {"behavior": "deny", "message": f"الأداة {name} غير متاحة في مستوى الصلاحية الحالي ({job.perm})"}
    plan, deny = build_plan(job, name, inp)
    if deny:
        s.update(ok=False, info=deny[:300])
        return {"behavior": "deny", "message": deny}
    s.update({k: v for k, v in (("diff", plan.get("diff")), ("info", plan.get("info"))) if v})
    if plan.get("command") and name != "Bash":
        s.setdefault("command", plan["command"])
    unsaved = checkpoints.cli_warning(job, name, plan)           # ملف فوق حد اللقطة: موافقة صريحة مع التنبيه
    if unsaved:
        plan["escalate"] = unsaved
    if (job.perm == "ask" and not plan.get("auto_ok")) or plan.get("escalate") or modes.edit_needs_approval(job.agent_mode, name):
        if s:
            job.emit({"type": "tool_start", **s, "pending": True})
        decision = await_approval(job, tid, plan, timeout)
        s["approval"] = decision
        if decision == "rejected":
            s.update(ok=False, info="رفضه المالك")
            return {"behavior": "deny", "message": APPROVAL_REJECTED}
        if decision == "timeout":
            s.update(ok=False, info="انتهت مهلة الموافقة")
            return {"behavior": "deny", "message": APPROVAL_TIMEOUT_MSG.format(m=timeout // 60)}
        if decision != "approved":
            s.update(ok=False, info="أُلغي بالإيقاف")
            return {"behavior": "deny", "message": "أُوقف التوليد قبل الموافقة؛ لم يُنفَّذ الإجراء", "interrupt": True}
    else:
        s["approval"] = "auto"
    try:
        checkpoints.before_cli_edit(job, name, plan, approved=bool(unsaved))       # لا لقطة ⇒ لا سماح بالتعديل
    except checkpoints.CheckpointError as e:
        s.update(ok=False, info="بلا نقطة استرجاع")
        return {"behavior": "deny", "message": str(e)}
    return {"behavior": "allow", "updatedInput": inp}
