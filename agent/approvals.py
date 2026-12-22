"""بوابة موافقة المالك: الحلقة تتوقف عند إجراء يحتاج إذناً حتى يقرر المالك من الصفحة، أو تنتهي المهلة، أو يُوقَف الدور.

تعمل على كائن الدور (Job) بواجهته فقط: ‎approvals‎ و ‎emit‎ و ‎cancel‎ و ‎env‎ و ‎perm‎ و ‎tools_root‎."""
from __future__ import annotations

import threading
import time
import uuid
from typing import Optional

import project_tools as ptools

APPROVAL_TIMEOUT_S = 1800             # انتظار موافقة المالك (Ask) ثم يُعدّ رفضاً
APPROVAL_REJECTED = "رفض المالك هذا الإجراء فلم يُنفَّذ. لا تكرره بالصيغة نفسها؛ عدّل خطتك أو اسأل المالك عمّا يريد."
APPROVAL_TIMEOUT_MSG = "لم يردّ المالك على طلب الموافقة خلال {m} دقيقة فعُدّ مرفوضاً ولم يُنفَّذ. أكمل بدونه أو اسأل المالك."


class ApprovalError(Exception):
    """خطأ يُعرض للمستخدم (HTTP 400/409)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def await_approval(job, tool_use_id: Optional[str], plan: dict, timeout: float) -> str:
    """يوقف الحلقة حتى يقرر المالك ⇒ approved | rejected | timeout | cancelled."""
    aid = uuid.uuid4().hex[:16]
    slot = {"event": threading.Event(), "decision": None}
    job.approvals[aid] = slot
    deadline = time.time() + timeout
    job.emit({"type": "tool_approval_required", "approval_id": aid, "tool_use_id": tool_use_id, "name": plan["name"],
              "target": plan.get("target"), "diff": plan.get("diff"), "info": plan.get("info"), "command": plan.get("command"),
              "env": plan.get("env") or job.env, "env_label": ptools.ENV_LABELS.get(plan.get("env") or job.env),
              "cwd": plan.get("cwd"), "root": job.tools_root, "escalate": plan.get("escalate"), "permission": job.perm,
              "timeout_s": plan.get("timeout"), "expires_at": int(deadline * 1000)})
    job.emit({"type": "status", "text": "⏸ بانتظار موافقتك…"})
    decision = None
    try:
        while not slot["event"].wait(0.2):
            if job.cancel:
                break
            if time.time() > deadline:
                decision = "timeout"
                break
        if decision is None:
            decision = "cancelled" if job.cancel or slot["decision"] is None else slot["decision"]
    finally:
        job.approvals.pop(aid, None)
    job.emit({"type": "tool_approval_resolved", "approval_id": aid, "tool_use_id": tool_use_id, "decision": decision})
    if decision in ("approved", "rejected", "timeout"):
        job.emit({"type": "status", "text": {"approved": "✓ وافقتَ؛ يُنفَّذ…", "rejected": "✕ رفضتَ؛ يُبلَّغ Claude",
                                              "timeout": "انتهت مهلة الموافقة"}[decision]})
    return decision


def decide(job, body: dict) -> dict:
    """قرار المالك على طلب موافقة قائم في دور جارٍ ⇒ يوقظ الحلقة المنتظرة."""
    d = (body or {}).get("decision")
    if d not in ("approve", "reject"):
        raise ApprovalError("decision: approve أو reject")
    slot = job.approvals.get(str((body or {}).get("approval_id") or ""))
    if slot is None or slot["decision"] is not None:
        raise ApprovalError("طلب الموافقة لم يعد قائماً (حُسم أو انتهت مهلته)", 409)
    slot["decision"] = "approved" if d == "approve" else "rejected"
    slot["event"].set()
    return {"ok": True, "decision": slot["decision"]}
