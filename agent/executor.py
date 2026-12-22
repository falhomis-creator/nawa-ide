"""تنفيذ أدوات المشروع لمزوّدي HTTP (Anthropic API و OpenAI-compat و Gemini): المسار الوحيد من استدعاء النموذج إلى ProjectTools.

كل استدعاء يمر على فحوص ProjectTools (الجذر، الملفات الحساسة، تصنيف الأوامر)، وأدوات الكتابة والأوامر على بوابة الموافقة."""
from __future__ import annotations

from typing import Optional

import project_tools as ptools

from . import checkpoints, mcp_tools, modes, turn_context
from .approvals import APPROVAL_REJECTED, APPROVAL_TIMEOUT_MSG, await_approval

TOOLS_NOTE = ("لديك أدوات قراءة فقط لمشروع المالك المحلي (الجذر: {root}): read_file و list_dir و grep_search و git_readonly. "
              "المسارات نسبية إلى الجذر. استعملها حين يتطلب السؤال الاطلاع على الكود أو حالة git، بأقل عدد من الاستدعاءات "
              "(ابحث قبل أن تقرأ، واقرأ النطاق اللازم فقط). لا يمكنك تعديل أي ملف، وبعض الملفات محجوبة (أسرار ونسخ قواعد).")
TOOLS_NOTE_WRITE = ("لديك أدوات لمشروع المالك المحلي (الجذر: {root}): للقراءة read_file و list_dir و grep_search و git_readonly، "
                    "وللتعديل write_file و edit_file، و run_command لتشغيل أوامر في {env} داخل الجذر. المسارات نسبية إلى الجذر. "
                    "{mode} اقرأ قبل أن تعدّل، وفضّل edit_file للتعديلات الجزئية، ولا تلمس ما لم يُطلب. "
                    "الملفات الحساسة و ‎.git/‎ محجوبة، والأوامر التخريبية مرفوضة، و git push لا يتم إلا بموافقة المالك. "
                    "إن رفض المالك إجراءً فلا تكرره بالصيغة نفسها: عدّل خطتك أو اسأله.")
TOOLS_MODE = {"ask": "كل تعديل أو أمر يُعرض على المالك أولاً وينتظر موافقته.",
              "auto": "التعديلات والأوامر تُنفَّذ تلقائياً دون مراجعة مسبقة، فكن حذراً ومحدداً."}
TOOL_LIMIT_NOTE = "بلغتَ سقف جولات الأدوات ({n}) لهذه الرسالة؛ لا مزيد من الأدوات. أجب الآن بما جمعته، واذكر ما لم تتحقق منه."


def tool_target(name: Optional[str], inp) -> str:
    inp = inp if isinstance(inp, dict) else {}
    if name == "git_readonly":
        a = inp.get("args")
        return " ".join(map(str, a)) if isinstance(a, list) else str(a or "")
    if name == "run_command":
        return str(inp.get("command") or "")[:200]
    return str(inp.get("path") if name in ("read_file", "list_dir", "write_file", "edit_file") else inp.get("pattern") or "")[:200]


def project_tools(job, st: dict) -> tuple:
    """⇒ (ProjectTools للجذر المختار، تعليمة النظام التي تصف الأدوات والصلاحية)."""
    root = job.tools_root or st["api_tools_root"]
    tools = ptools.ProjectTools(root, cancel=lambda: job.cancel, env=job.env, cmd_timeout=st["api_cmd_timeout"])
    if job.perm in ("ask", "auto"):
        return tools, TOOLS_NOTE_WRITE.format(root=root, env=ptools.ENV_LABELS[job.env], mode=TOOLS_MODE[job.perm])
    return tools, TOOLS_NOTE.format(root=root)


def exec_tool_calls(job, tools, calls: list, max_rounds: int, timeout: float) -> tuple:
    """ينفّذ استدعاءات جولة واحدة بالترتيب (الكتابة والأوامر عبر run_write_tool وموافقتها) ⇒ (نتائجها، بلغ السقف؟)."""
    results: list = []
    limit = job.rounds >= max_rounds
    for b in calls:
        if job.cancel:
            break
        name, inp = b.get("name"), b.get("input") or {}
        if limit:
            out, err = TOOL_LIMIT_NOTE.format(n=max_rounds), True
        elif b.get("input_error") is not None:          # وسائط ليست JSON: لا تُنفَّذ بوسائط ناقصة
            out, err = f"وسائط الأداة ليست JSON صالحاً فلم تُنفَّذ؛ أعد الاستدعاء بوسائط صحيحة. ما وصل: {b['input_error']}", True
            job.tool_calls.append({"name": name, "target": "", "ok": False, "info": "وسائط غير صالحة"})
        elif mcp_tools.is_mcp(name):                    # أداة خادم MCP: نطاقها وموافقتها في الجسر، والسقف والإيقاف والأحداث هنا كغيرها
            mcp = getattr(job, "mcp", None)
            if mcp is None:
                out, err, summary = f"أداة MCP غير متاحة في هذا الدور: {name}", True, {"name": name, "target": "", "ok": False, "info": "غير متاحة"}
            else:
                out, err, summary = mcp.run(job, b, timeout)
            job.tool_calls.append(summary)
        elif not modes.tool_allowed(job.agent_mode, name):       # دفاع ثانٍ: خارج ملف الوضع حتى لو طلبها النموذج
            out, err = f"الأداة {name} غير متاحة في وضع {job.agent_mode}؛ لا تُنفَّذ. أكمل بأدوات هذا الوضع.", True
            job.tool_calls.append({"name": name, "target": tool_target(name, inp), "ok": False, "info": f"خارج وضع {job.agent_mode}"})
        else:
            try:
                if name in ptools.WRITE_TOOLS:
                    out, err, summary = run_write_tool(job, tools, b, timeout)
                else:
                    job.emit({"type": "tool_start", "id": b.get("id"), "name": name, "target": tool_target(name, inp)})
                    out, err, summary = tools.run(name, inp)
                    job.emit({"type": "tool_end", "id": b.get("id"), **summary})
            except (TypeError, ValueError, AttributeError) as e:        # نوع وسيط غير متوقع من النموذج
                out, err = f"وسائط غير صالحة للأداة {name}: {e}", True
                summary = {"name": name, "target": "", "ok": False, "info": "وسائط غير صالحة"}
                job.emit({"type": "tool_end", "id": b.get("id"), **summary})
            job.tool_calls.append(summary)
        item = {"type": "tool_result", "tool_use_id": b.get("id"), "content": out, "is_error": err}
        results.append(item)
        job.on_tool_result(item)
    return results, limit


def run_write_tool(job, tools, b: dict, timeout: float) -> tuple:
    """write_file / edit_file / run_command: فحص ومعاينة، ثم موافقة المالك (ask، أو تصعيد في auto)، ثم التنفيذ."""
    name, inp, tid = b.get("name"), b.get("input") or {}, b.get("id")
    summary = {"name": name, "target": tool_target(name, inp), "ok": True, "info": ""}
    job.emit({"type": "tool_start", "id": tid, "name": name, "target": summary["target"]})

    def end(out: str, err: bool, info: str) -> tuple:
        summary.update(ok=not err, info=str(info)[:300])
        job.emit({"type": "tool_end", "id": tid, **summary})
        return out, err, summary
    if job.perm not in ("ask", "auto"):        # لا تُعرَّف للنموذج في off/read؛ دفاع إضافي
        return end(f"الأداة {name} غير متاحة في مستوى الصلاحية الحالي ({job.perm})", True, "غير متاحة")
    try:
        plan = tools.prepare(name, inp)
    except ptools.ToolError as e:
        return end(str(e), True, str(e))
    except OSError as e:
        return end(f"خطأ في الملف: {e.strerror or e}", True, e.strerror or str(e))
    summary.update(ptools.plan_summary(plan))
    protected = turn_context.blocked(job, plan.get("rel"))
    if protected:                              # ملف يحميه سياق الدور (مثل tasks.md في دور Spec-Kit): لا بطاقة ولا كتابة
        return end(protected, True, "محمي في هذا الدور")
    if job.perm == "ask" or plan.get("escalate") or modes.edit_needs_approval(job.agent_mode, name):
        decision = await_approval(job, tid, plan, timeout)
        summary["approval"] = decision
        if decision == "rejected":
            return end(APPROVAL_REJECTED, True, "رفضه المالك")
        if decision == "timeout":
            return end(APPROVAL_TIMEOUT_MSG.format(m=timeout // 60), True, "انتهت مهلة الموافقة")
        if decision != "approved":
            return end("أُوقف التوليد قبل الموافقة؛ لم يُنفَّذ الإجراء", True, "أُلغي بالإيقاف")
    else:
        summary["approval"] = "auto"
    try:
        checkpoints.before_write(job, tools, plan)          # لا لقطة ⇒ لا كتابة
        out, err, info = tools.apply(plan)
    except checkpoints.CheckpointError as e:
        return end(str(e), True, "بلا نقطة استرجاع")
    except ptools.ToolError as e:
        return end(str(e), True, str(e))
    except OSError as e:
        return end(f"خطأ في الكتابة: {e.strerror or e}", True, e.strerror or str(e))
    return end(out, err, info)
