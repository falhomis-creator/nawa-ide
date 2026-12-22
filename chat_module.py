#!/usr/bin/env python3
"""المحادثة داخل Claude Hub — بديل Claude Desktop للنقاش اليومي، فوق قاعدة «أرشيف كلود» نفسها (archive.db).

المزوّدون (الحسابات والمحوّلات في حزمة providers/؛ والمرجع ‎account = provider:id‎):
  • openai و gemini: أي واجهة متوافقة مع OpenAI، و Gemini مباشرة — عبر providers/agent.py بأدوات هذا الملف وموافقاته نفسها.
  • cli (الافتراضي): ‎claude -p --input-format/--output-format stream-json --include-partial-messages‎ على الاشتراك الحالي
    (ANTHROPIC_API_KEY يُحذف من بيئته)، ومجلد عمله (cwd) هو مجلد المشروع المختار مترجماً إلى مسار WSL (أو ‎data/chat-cwd‎
    المحايد إن لم يوجد)، و --strict-mcp-config. مستوى الصلاحية من مساحة عمل المحادثة نفسها (workspace_json، مشتركة مع API):
    off ‎--tools ""‎ · read أدوات القراءة · ask/auto أدوات Claude Code الكاملة، وكل طلب إذن يصل عبر
    ‎--permission-prompt-tool stdio‎ فيقرره Claude Hub (بطاقة الموافقة، أو تلقائياً مع رفض التخريبي وتصعيد git push).
  • api: حزمة anthropic بمفتاح يُحفظ في ‎data/secrets.json‎ (0600) ولا يُعاد إلى الصفحة أبداً.

يُحقن السياق (الذاكرة العامة + ذاكرة الحساب المستوردة + تعليمات المشروع + ذاكرة المشروع + ملفات المعرفة) مرة عند أول رسالة،
ويُحفظ لقطةً في conversations.context_json حتى يبقى ثابتاً (والكاش صالحاً) حتى «تحديث السياق».
كل رسالة تُحفظ فوراً في messages بكتلها (content_json) بالشكل الذي يعرضه الأرشيف، ومعها meta_json.

الذاكرة: GLOBAL_MEMORY.md و memory_files و project_memories تُحرَّر من الواجهة، وكل كتابة تُحفظ مراجعةً في memory_revisions.
«تحديث الذاكرة»: نموذج (Sonnet افتراضياً، عبر المزوّد المختار) يقترح نصاً جديداً، ولا يُكتب شيء إلا بموافقة المالك.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

import archive_module as am
import project_tools as ptools
from archive_module import ArchiveError, add_memory_revision, normalize, now_iso, safe_filename
from providers import agent
from providers.base import (CLI_DEFAULT, LEGACY_API, MODEL_RE as ANY_MODEL_RE, PROVIDERS, SWITCHABLE, Account, ProviderError,
                            TurnRequest, canonical_only)
from providers.registry import Registry
from providers.router import Router

try:
    from fastapi import APIRouter, HTTPException, Request
    from fastapi.responses import FileResponse, StreamingResponse
except ImportError:          # الصنف Chat يعمل بلا fastapi (للاختبار المباشر)
    APIRouter = None

MODEL_ALIASES = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5", "fable": "claude-fable-5-2"}
MODEL_LABELS = [("opus", "Opus 5.5"), ("sonnet", "Sonnet 5.5"), ("haiku", "Haiku 5.5"), ("fable", "Fable 5.2")]
# رفض سلامة ⇒ يكمل نموذج بديل داخل الطلب نفسه (API وحده)
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}$")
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
CLI_START_TIMEOUT_S = 120             # لا سطر واحد من claude خلال هذه المدة ⇒ يُقتل برسالة واضحة بدل التعليق الصامت
CLI_EXIT_GRACE_S = 30                 # بعد النتيجة وإغلاق stdin
CLI_TOOL_ICON_NAMES = {"Read": "read_file", "Grep": "grep_search", "Glob": "list_dir", "Edit": "edit_file", "Write": "write_file",
                       "NotebookEdit": "edit_file", "Bash": "run_command"}
MEMORY_PATH_RE = re.compile(r"^/[^\x00-\x1f\\]{1,250}\.md$")
GLOBAL_KEY = "GLOBAL_MEMORY.md"
MAX_TEXT_ATTACH = 2 * 1024 * 1024
MAX_IMAGE_ATTACH = 5 * 1024 * 1024
MAX_MEMORY_BYTES = 2 * 1024 * 1024
API_MAX_TOKENS = 64000
STRIP_ENV = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_EFFORT", "CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY",
             "ANTHROPIC_AUTH_TOKEN")
STRIP_ENV_ACCOUNT = ("CLAUDE_CODE_OAUTH_TOKEN",)      # يتقدم على ملف اعتماد المجلد: يُحذف لحساب إضافي وإلا عمل بحساب آخر
DEFAULT_SETTINGS = {
    "provider": "cli", "account": "",  # account: ‎provider:id‎، أو فارغ = الحساب الأساسي للمزوّد
    "auto_fallback": False,           # عند بلوغ الحد: إعادة الطلب بحساب آخر يقدّم الموديل نفسه من المكان نفسه
    "model": "opus", "effort": "high", "tools": False,
    "knowledge_budget": 120000,       # محارف ملفات المعرفة المحقونة نصاً؛ الباقي يُذكر بمساره
    "history_budget": 400000,         # محارف تاريخ المحادثة المُرسل (API) أو المحقون في جلسة CLI جديدة
    "memory_model": "sonnet", "auto_memory": True, "auto_memory_idle_min": 10,
    "api_budget_usd": 0.0,            # رصيد API الابتدائي بالدولار (0 = غير مضبوط)
    "api_budget_set_at": None,        # وقت ضبطه (محلي ISO مثل created_at)؛ المصروف يُحسب من بعده
    "api_prices": None,               # None ⇒ DEFAULT_PRICES
    "api_tools": False,               # أدوات قراءة المشروع في وضع API (افتراضي المفتاح في شريط المحادثة)
    "api_tools_root": "C:\\sharwa-platform",   # جذر المشروع (مسار ويندوز يُحوَّل إلى /mnt/c/... داخل WSL)
    "api_tools_max_rounds": 15,       # أقصى جولات أدوات لكل رسالة؛ بعدها طلب أخير بلا أدوات
    "api_permission": "read",         # مستوى الصلاحية الافتراضي للمحادثات الجديدة: off | read | ask | auto
    "api_env": "wsl",                 # بيئة run_command الافتراضية: wsl | windows
    "api_folders": ["C:\\sharwa-platform"],   # المجلدات المحفوظة في منتقي المجلد (api_tools_root يُضاف إليها دائماً)
    "api_cmd_timeout": 60,            # مهلة run_command الافتراضية بالثواني (أقصاها 300)
}
APPROVAL_TIMEOUT_S = 1800             # انتظار موافقة المالك (Ask) ثم يُعدّ رفضاً
RETRYABLE = ("stopped", "error", "interrupted")
CONTINUABLE = ("stopped", "interrupted")
CONTINUE_PROMPT = ("[تعليمة من Claude Hub، لا من المالك] انقطع ردك السابق قبل أن يكتمل. أكمله من النقطة التي توقف عندها بالضبط: "
                   "ابدأ بالكلمة التالية مباشرة، بلا تمهيد ولا اعتذار، ولا تكرر شيئاً مما كتبته. آخر ما كتبته كان:\n«…{tail}»")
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
APPROVAL_REJECTED = "رفض المالك هذا الإجراء فلم يُنفَّذ. لا تكرره بالصيغة نفسها؛ عدّل خطتك أو اسأل المالك عمّا يريد."
APPROVAL_TIMEOUT_MSG = "لم يردّ المالك على طلب الموافقة خلال {m} دقيقة فعُدّ مرفوضاً ولم يُنفَّذ. أكمل بدونه أو اسأل المالك."
TOOL_LIMIT_NOTE = "بلغتَ سقف جولات الأدوات ({n}) لهذه الرسالة؛ لا مزيد من الأدوات. أجب الآن بما جمعته، واذكر ما لم تتحقق منه."
# أسعار تقريبية بالدولار لكل مليون توكن؛ تُعدَّل من الإعدادات. كتابة الكاش بسعر الـ 5 دقائق (تقريب مقبول).
PRICE_KEYS = ("input", "output", "cache_write", "cache_read")
DEFAULT_PRICES = {
    "claude-opus-5-5":   {"input": 4.0, "output": 20.0, "cache_write": 5.0, "cache_read": 0.40},
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_write": 2.5, "cache_read": 0.10},
    "claude-haiku-5-5":  {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01},
    "claude-fable-5-2":  {"input": 8.0, "output": 40.0, "cache_write": 10.0, "cache_read": 0.20},
}


def message_cost(usage: Optional[dict], model: Optional[str], prices: dict) -> Optional[float]:
    """تكلفة رد API من usage وأسعار الموديل الذي أكمله (real_model). None إن لم يُعرف السعر أو لا usage."""
    if not usage:
        return None
    p = prices.get(MODEL_ALIASES.get(model or "", model or ""))
    if not p:
        return None
    tok = lambda k: float(usage.get(k) or 0)  # noqa: E731
    c = (tok("input_tokens") * p["input"] + tok("output_tokens") * p["output"]
         + tok("cache_creation_input_tokens") * p["cache_write"] + tok("cache_read_input_tokens") * p["cache_read"]) / 1e6
    return round(c, 6)


def _add(acc: dict, tk: dict) -> None:
    for k, v in tk.items():
        acc[k] = acc.get(k, 0) + v


def _add_usage(acc: dict, usage: Optional[dict]) -> None:
    """يجمع حقول التوكنز من جولات دور واحد (API)."""
    for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        v = (usage or {}).get(k)
        if isinstance(v, int):
            acc[k] = acc.get(k, 0) + v


def _tool_target(name: Optional[str], inp) -> str:
    inp = inp if isinstance(inp, dict) else {}
    if name == "git_readonly":
        a = inp.get("args")
        return " ".join(map(str, a)) if isinstance(a, list) else str(a or "")
    if name == "run_command":
        return str(inp.get("command") or "")[:200]
    return str(inp.get("path") if name in ("read_file", "list_dir", "write_file", "edit_file") else inp.get("pattern") or "")[:200]


def _cli_target(name: Optional[str], inp, root_local: Optional[str] = None) -> str:
    """الهدف المعروض لأداة Claude Code (المسار نسبياً إلى الجذر إن كان داخله)."""
    inp = inp if isinstance(inp, dict) else {}
    if name == "Bash":
        return str(inp.get("command") or "")[:200]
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


def _proc_table() -> dict:
    """pid ⇒ (ppid, starttime) من /proc."""
    out: dict = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        try:
            with open(f"/proc/{n}/stat", "rb") as fh:
                st = fh.read().decode("utf-8", "replace")
            f = st[st.rindex(")") + 2:].split()
            out[int(n)] = (int(f[1]), f[19])
        except (OSError, ValueError, IndexError):
            continue
    return out


def proc_descendants(pid: int) -> list:
    """⇒ [(pid, starttime)] لكل أبناء العملية وأحفادها (Claude Code يشغّل Bash في جلسة ومجموعة عمليات مستقلة)."""
    table = _proc_table()
    kids: dict = {}
    for p, (pp, _) in table.items():
        kids.setdefault(pp, []).append(p)
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            out.append((c, table[c][1]))
            todo.append(c)
    return out


def kill_tree(proc, sig: int, known: Optional[list] = None) -> list:
    """إشارة لمجموعة عمليات claude ولكل أحفاده (ومجموعاتهم)، ولمن جُمع سابقاً إن بقي حياً بالهوية نفسها ⇒ القائمة المجمّعة."""
    found = proc_descendants(proc.pid) if proc.poll() is None else []
    allp = list(dict.fromkeys(list(known or []) + found))
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    me = os.getpgrp()
    table = _proc_table()
    for p, start in allp:
        if table.get(p, (None, None))[1] != start:      # انتهت، أو رقم أُعيد استعماله لعملية أخرى
            continue
        try:
            pg = os.getpgid(p)
            if pg not in (me, 0, 1):
                os.killpg(pg, sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            os.kill(p, sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    return allp


def _ws_ev(ws: Optional[dict]) -> dict:
    return {"permission": ws["permission"], "env": ws["env"], "root": ws["root"]} if ws else {}


def _reply_tool_names(raw: list) -> set:
    return {b.get("name") for b in raw if b.get("type") == "tool_use"}


REPLAY_TYPES = ("text", "thinking", "redacted_thinking", "fallback", "tool_use", "tool_result")


def _split_tool_rounds(raw: list) -> list:
    """كتل رد API بجولات أدوات ⇒ رسائل assistant / user(tool_result) متتابعة كما أُرسلت أثناء الدور."""
    out: list = []
    for b in raw:
        role = "user" if b.get("type") == "tool_result" else "assistant"
        if b.get("type") == "tool_result":
            b = {k: v for k, v in b.items() if k in ("type", "tool_use_id", "content", "is_error")}
        if out and out[-1]["role"] == role:
            out[-1]["content"].append(b)
        else:
            out.append({"role": role, "content": [b]})
    return out


THINKING_TYPES = ("thinking", "redacted_thinking")


def _canon(x) -> bytes:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def prefix_head(system: list, tools: Optional[list]):
    """بداية بصمة البادئة: نصوص system ومجموعة الأدوات (مرتبة بالاسم، بلا cache_control) — كما يربطها توقيع التفكير."""
    h = hashlib.sha256()
    h.update(_canon({"system": [b.get("text") for b in system or []],
                     "tools": sorted(({k: v for k, v in t.items() if k != "cache_control"} for t in tools or []),
                                     key=lambda t: str(t.get("name")))}))
    return h


def prefix_hash(head, messages: list) -> str:
    """بصمة مختصرة لـ (system, tools, الرسائل السابقة للرد) كما أُرسلت فعلاً."""
    h = head.copy()
    for m in messages:
        h.update(_canon(m))
    return h.hexdigest()[:24]


def strip_thinking(messages: list) -> list:
    """نسخة من الرسائل بلا كتل thinking/redacted_thinking (تبقى النصوص والأدوات)؛ رسالة assistant فرغت تُحذف."""
    out = []
    for m in messages:
        if m.get("role") != "assistant" or not isinstance(m.get("content"), list):
            out.append(m)
            continue
        c = [b for b in m["content"] if b.get("type") not in THINKING_TYPES]
        if c:
            out.append({**m, "content": c})
    return out


_BINDING_ERR = re.compile(r"Invalid\W+signature\W+in\W+(redacted_)?thinking\W+block", re.I)


def is_thinking_signature_error(e) -> bool:
    """400 من Anthropic: توقيع كتلة تفكير لا يطابق بادئة المحادثة (أو تالف)."""
    if getattr(e, "status_code", None) != 400:
        return False
    return bool(_BINDING_ERR.search(f"{getattr(e, 'message', '') or ''} {e}"))


def merge_continuation(prev: list, new: list) -> list:
    """الاستئناف: النص الجديد يُلحق بآخر كتلة نص في الرد نفسه؛ تفكير جولة الإكمال لا يُعرض وسط النص."""
    out = [dict(b) for b in prev or []]
    first = True
    for b in new or []:
        t = b.get("type")
        if t in ("thinking", "redacted_thinking"):
            continue
        if t == "text" and first and out and out[-1].get("type") == "text":
            out[-1]["text"] = (out[-1].get("text") or "") + (b.get("text") or "")
            first = False
            continue
        out.append(b)
        if t == "text":
            first = False
    return out


def usage_tokens(usage: Optional[dict]) -> dict:
    u = usage or {}
    g = lambda k: int(u.get(k) or 0)  # noqa: E731
    return {"input": g("input_tokens"), "output": g("output_tokens"),
            "cache_write": g("cache_creation_input_tokens"), "cache_read": g("cache_read_input_tokens")}

CONTEXT_HEAD = """# سياق Claude Hub
أنت تتحدث مع المالك داخل Claude Hub (بديله المحلي لـ Claude Desktop). ما يلي معلومات محفوظة عنه وعن مشاريعه:
ذاكرته، وتعليمات المشروع، وملفات المعرفة. اعتمد عليها بصمت حين تفيد، واتبع تعليمات المشروع، ولا تقتبسها حرفياً بلا داعٍ.
تاريخ بدء هذه المحادثة: {date}."""

MEMORY_PROMPT = """أنت مدير ذاكرة طويلة المدى لمساعد اسمه Claude. اقرأ المحادثة أدناه والذاكرة الحالية، ثم أعد كتابة الذاكرة
بحيث تضيف القرارات والمعلومات الدائمة الجديدة التي ظهرت في المحادثة، حتى يتذكرها Claude في الجلسات القادمة.

القواعد:
- احتفظ بكل ما في الذاكرة الحالية كما هو، إلا ما نقضته المحادثة صراحةً (فحدّثه) أو ما صار مكرراً.
- أضف: القرارات المعمارية والتقنية وأسبابها، التفضيلات وطرق العمل، الحقائق الدائمة عن المشاريع، المهام المؤجلة المهمة.
- لا تضف: التفاصيل العابرة، الأسئلة العامة التي لا تخص المالك، نصوص الكود الطويلة، أو ما هو موجود أصلاً.
- اكتب بلغة الذاكرة الحالية وأسلوبها وبنيتها (Markdown)، موجزاً ومنظماً تحت عناوين.
- ما يخص المشروع المحدد يذهب إلى «ذاكرة المشروع»، وما يخص المالك عموماً يذهب إلى «الذاكرة العامة».
- {project_rule}
- إن لم يتغير شيء فاجعل global_changed و project_changed كليهما false وأعد النصين كما هما.

أعد JSON فقط بهذه المفاتيح (بلا أي نص قبله أو بعده):
{{"changes": ["سطر موجز لكل إضافة أو تعديل"], "global_changed": true|false, "global_memory": "النص الكامل الجديد",
  "project_changed": true|false, "project_memory": "النص الكامل الجديد"}}

<global_memory>
{global_memory}
</global_memory>

<project_memory project="{project_name}">
{project_memory}
</project_memory>

<conversation title="{title}">
{transcript}
</conversation>"""

MEMORY_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["changes", "global_changed", "global_memory", "project_changed", "project_memory"],
    "properties": {"changes": {"type": "array", "items": {"type": "string"}}, "global_changed": {"type": "boolean"},
                   "global_memory": {"type": "string"}, "project_changed": {"type": "boolean"}, "project_memory": {"type": "string"}},
}


def now_ms() -> str:
    """وقت محلي بالأجزاء من الألف: تحديثات المحادثة ومقارنات «ما بعد آخر استخراج للذاكرة» لا تتصادم في الثانية نفسها."""
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) + f".{int(t * 1000) % 1000:03d}"


def _atomic_write(path: Path, text: str, mode: Optional[int] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def image_mime(raw: bytes) -> Optional[str]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def _clip_tail(items: list, budget: int, size) -> tuple[list, int]:
    """آخر العناصر التي يتسع لها budget (بالمحارف)، وعدد ما حُذف من أولها."""
    total, keep = 0, []
    for it in reversed(items):
        n = size(it)
        if keep and total + n > budget:
            break
        keep.append(it)
        total += n
    keep.reverse()
    return keep, len(items) - len(keep)


def format_message(row: dict) -> dict:
    """رسالة بالشكل الذي يرجعه Archive.get_conversation (للعرض)."""
    m = {k: row[k] for k in ("id", "sender", "text", "created_at")}
    m["meta"] = json.loads(row.get("meta_json") or "null")
    blocks = am.display_blocks(row["content_json"]) if row.get("content_json") else []
    if blocks:
        m["blocks"] = blocks
        m["attachments"] = am.attachments_tail(m["text"])
        m["text"] = (am.blocks_markdown(blocks, tools=False) + ("\n\n" + m["attachments"] if m["attachments"] else "")).strip()
    else:
        m["text"] = am.strip_unsupported(m["text"])
    return m


class Job:
    """توليد رد واحد يعمل في خيط مستقل عن اتصال الصفحة: الصفحة تشترك في أحداثه، وإغلاقها لا يوقفه."""

    def __init__(self, conv: str, provider: str, model: str, effort: str, user_mid: str, asst_mid: str, asst_seq: int):
        self.conv, self.provider, self.model, self.effort = conv, provider, model, effort
        self.user_mid, self.asst_mid, self.asst_seq = user_mid, asst_mid, asst_seq
        self.events: list = []
        self.done = False
        self.cancel = False
        self.proc: Optional[subprocess.Popen] = None
        self.stream = None
        self.blocks: list = []          # content_json الرد (الشكل الخام: text/thinking/tool_use/tool_result)
        self.partial_json: dict = {}
        self.index_map: dict = {}       # (رقم رسالة API داخل الدور، index) → موضع في blocks
        self.api_msg = -1
        self.saw_stream = False
        self.usage: dict = {}
        self.cost = None
        self.stop_reason = None
        self.error: Optional[str] = None
        self.session_id: Optional[str] = None
        self.real_model: Optional[str] = None
        self.started = time.time()
        self.finished_at: Optional[float] = None
        self.raw_final: Optional[list] = None
        self.mode = "new"               # new | retry | continue
        self.tools = False
        self.tools_root: Optional[str] = None
        self.tool_calls: list = []      # ملخص الأدوات للعرض (يُحفظ في meta.tool_calls)
        self.tool_limit = False
        self.rounds = 0
        self.prefix_hash: Optional[str] = None  # بصمة (system, tools, ما سبق الرد) لطلب API الفعلي
        self.binding_retry = False      # أُعيد الطلب مرة بعد تجريد التفكير (خطأ توقيع)
        self.api_tail: list = []        # رسائل تُلحق بعد رسالة المستخدم (الاستئناف: الرد الجزئي + تعليمة خفية)
        self.cli_resume: Optional[str] = None   # استئناف جلسة CLI بعينها
        self.cli_new = False            # إعادة المحاولة: جلسة CLI جديدة دائماً
        self.prev_blocks: Optional[list] = None  # الاستئناف: كتل الرد الجزئي ومعلوماته
        self.prev_meta: Optional[dict] = None
        self.perm = "off"               # مستوى صلاحية أدوات API: off | read | ask | auto
        self.env = "wsl"                # بيئة run_command
        self.approvals: dict = {}       # approval_id ⇒ {"event", "decision"} (Ask: انتظار المالك)
        self.cli_cwd: Optional[str] = None      # مجلد عمل عملية claude
        self.cli_calls: dict = {}       # tool_use_id ⇒ ملخص الشارة (نفس الكائن في tool_calls)
        self.cli_open: set = set()      # أدوات بدأت ولم تصل نتيجتها
        self.cli_tools = None           # ProjectTools للجذر (فحص مسارات الكتابة في ask/auto)
        self.kill_known: list = []      # أحفاد claude المجمّعون عند الإيقاف
        self.warnings: list = []
        self.account = ""               # مرجع الحساب (provider:id) واسمه المعروض
        self.account_label = ""
        self.error_kind: Optional[str] = None   # rate_limit | quota | overloaded | auth | … (يقرر تبديل الحساب)
        self.retry_after: Optional[float] = None

    def reset_reply(self) -> None:
        """قبل إعادة الدور بحساب آخر: لا شيء من المحاولة الفاشلة يبقى في الرد."""
        self.blocks, self.partial_json, self.index_map = [], {}, {}
        self.api_msg, self.saw_stream = -1, False
        self.usage, self.cost, self.stop_reason = {}, None, None
        self.error = self.error_kind = self.retry_after = None
        self.proc = self.stream = None
        self.session_id = self.real_model = None

    def emit(self, ev: dict) -> None:
        ev["i"] = len(self.events)
        self.events.append(ev)

    # ── كتل الرد: من أحداث البث (CLI و API بالشكل نفسه) ──────────────────────────────────────────────
    def on_message_start(self, model: Optional[str]) -> None:
        self.api_msg += 1
        if model:
            self.real_model = model

    def on_block_start(self, index: int, block: dict) -> None:
        t = block.get("type")
        if t == "text":
            b = {"type": "text", "text": block.get("text") or ""}
        elif t == "thinking":
            b = {"type": "thinking", "thinking": block.get("thinking") or ""}
        elif t == "redacted_thinking":
            b = {"type": "redacted_thinking", "data": block.get("data")}
        elif t in ("tool_use", "server_tool_use"):
            b = {"type": "tool_use", "id": block.get("id"), "name": block.get("name") or "أداة", "input": {}}
        else:
            b = {"type": t or "unknown"}
        self.blocks.append(b)
        gi = len(self.blocks) - 1
        self.index_map[(self.api_msg, index)] = gi
        self.emit({"type": "block_start", "index": gi, "block": {"type": b["type"], "name": b.get("name")}})

    def on_delta(self, index: int, delta: dict) -> None:
        gi = self.index_map.get((self.api_msg, index))
        if gi is None:
            return
        b, t = self.blocks[gi], delta.get("type")
        if t == "text_delta":
            b["text"] = b.get("text", "") + (delta.get("text") or "")
            self.emit({"type": "delta", "index": gi, "kind": "text", "text": delta.get("text") or ""})
        elif t == "thinking_delta":
            b["thinking"] = b.get("thinking", "") + (delta.get("thinking") or "")
            self.emit({"type": "delta", "index": gi, "kind": "thinking", "text": delta.get("thinking") or ""})
        elif t == "signature_delta":
            b["signature"] = b.get("signature", "") + (delta.get("signature") or "")
        elif t == "input_json_delta":
            self.partial_json[gi] = self.partial_json.get(gi, "") + (delta.get("partial_json") or "")
            self.emit({"type": "delta", "index": gi, "kind": "input", "text": delta.get("partial_json") or ""})

    def on_block_stop(self, index: int) -> None:
        gi = self.index_map.get((self.api_msg, index))
        if gi is None:
            return
        if gi in self.partial_json:
            try:
                self.blocks[gi]["input"] = json.loads(self.partial_json.pop(gi) or "{}")
            except ValueError:
                pass
        self.emit({"type": "block_stop", "index": gi})

    def on_tool_result(self, item: dict) -> None:
        b = {"type": "tool_result", "tool_use_id": item.get("tool_use_id"), "content": item.get("content"),
             "is_error": bool(item.get("is_error"))}
        self.blocks.append(b)
        text, _ = am._clip(am._result_text(item.get("content")), 4000)
        self.emit({"type": "tool_result", "index": len(self.blocks) - 1, "tool_use_id": b["tool_use_id"], "text": text,
                   "is_error": b["is_error"]})


class Chat:
    def __init__(self, arc: am.Archive, data_dir: Path, global_memory: Path,
                 claude_finder: Optional[Callable[[], Optional[str]]] = None, registry: Optional[Registry] = None):
        self.registry = registry or Registry(data_dir)
        self.router = Router(self.registry)
        self.arc = arc
        self.data_dir = Path(data_dir)
        self.global_memory = Path(global_memory)
        self.settings_path = self.data_dir / "chat-settings.json"
        self.secrets_path = self.data_dir / "secrets.json"
        self.attach_dir = self.data_dir / "chat_attachments"
        self.ctx_dir = self.data_dir / "tmp" / "chat-context"
        self.cwd = self.data_dir / "chat-cwd"
        self.trash_dir = self.data_dir / "trash"
        self.claude_finder = claude_finder
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.memory_lock = threading.Lock()
        self.extracting: set = set()
        self._cli_version = None
        self._cleaned = False
        self.cli_start_timeout = CLI_START_TIMEOUT_S

    # ── الإعدادات والمفتاح ───────────────────────────────────────────────────────────────────────────────
    def settings(self) -> dict:
        try:
            saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        st = {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}
        if "api_permission" not in saved and "api_tools" in saved:      # إعدادات المرحلة 1: مفتاح تشغيل/إيقاف
            st["api_permission"] = "read" if saved["api_tools"] else "off"
        return st

    def folders(self, st: Optional[dict] = None) -> list:
        """مجلدات المنتقي: المحفوظة + الجذر الافتراضي، بلا تكرار."""
        st = st or self.settings()
        out: list = []
        for f in list(st.get("api_folders") or []) + [st.get("api_tools_root")]:
            if f and f not in out:
                out.append(f)
        return out

    def prices(self) -> dict:
        """الأسعار الافتراضية مع ما عُدِّل منها في الإعدادات."""
        out = {m: dict(p) for m, p in DEFAULT_PRICES.items()}
        for m, p in (self.settings().get("api_prices") or {}).items():
            out[m] = {**out.get(m, {k: 0.0 for k in PRICE_KEYS}), **p}
        return out

    def save_settings(self, patch: dict) -> dict:
        cur = self.settings()
        for k, v in (patch or {}).items():
            if k not in DEFAULT_SETTINGS:
                continue
            if k == "provider" and v not in PROVIDERS:
                raise ArchiveError("مزوّد غير معروف")
            if k == "account":
                v = str(v or "")
                if v:
                    cur["provider"] = self._get_account(v).provider
            if k == "model":
                self.check_model(v, any_provider=True)
            if k == "memory_model":
                self.check_model(v)
            if k == "effort" and v not in EFFORTS:
                raise ArchiveError("مستوى جهد غير معروف")
            if k in ("tools", "auto_memory", "api_tools", "auto_fallback"):
                v = bool(v)
            if k == "api_tools_root":
                v = str(v or "").strip().strip('"')
                if not v or len(v) > 400 or "\x00" in v:
                    raise ArchiveError("مسار المشروع غير صالح")
            if k == "api_permission" and v not in ptools.PERMISSIONS:
                raise ArchiveError("مستوى صلاحية غير معروف")
            if k == "api_env" and v not in ptools.ENVS:
                raise ArchiveError("بيئة غير معروفة")
            if k == "api_cmd_timeout":
                try:
                    v = max(1, min(ptools.CMD_TIMEOUT_MAX, int(v)))
                except (TypeError, ValueError):
                    raise ArchiveError("api_cmd_timeout: رقم غير صالح")
            if k == "api_folders":
                v = self._check_folders(v, self.folders(cur))
            if k == "api_tools_max_rounds":
                try:
                    v = max(1, min(50, int(v)))
                except (TypeError, ValueError):
                    raise ArchiveError("api_tools_max_rounds: رقم غير صالح")
            if k == "api_budget_usd":
                try:
                    v = round(max(0.0, float(v)), 2)
                except (TypeError, ValueError):
                    raise ArchiveError("الرصيد: رقم غير صالح")
                cur["api_budget_set_at"] = now_ms()
            if k == "api_budget_set_at":
                continue          # يُضبط تلقائياً مع الرصيد
            if k == "api_prices":
                v = self._check_prices(v)
            if k in ("knowledge_budget", "history_budget", "auto_memory_idle_min"):
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ArchiveError(f"{k}: رقم غير صالح")
                lo, hi = {"knowledge_budget": (0, 2000000), "history_budget": (20000, 4000000),
                          "auto_memory_idle_min": (1, 1440)}[k]
                v = max(lo, min(hi, v))
            cur[k] = v
        if cur["account"] and cur["account"].split(":", 1)[0] != cur["provider"]:      # غُيِّر المزوّد وحده
            cur["account"] = ""
        _atomic_write(self.settings_path, json.dumps(cur, ensure_ascii=False, indent=2) + "\n")
        return cur

    @staticmethod
    def _check_folders(v, old: list) -> list:
        """قائمة مجلدات: نصوص مسارات بلا تكرار؛ المضاف حديثاً يجب أن يكون موجوداً (الحذف حر)."""
        if not isinstance(v, list) or len(v) > 40:
            raise ArchiveError("api_folders: قائمة مسارات (حتى 40)")
        out: list = []
        for f in v:
            f = str(f or "").strip().strip('"')
            if not f or len(f) > 400 or "\x00" in f:
                raise ArchiveError("مسار مجلد غير صالح")
            if f not in old and not os.path.isdir(ptools.local_path(f)):
                raise ArchiveError(f"المجلد غير موجود: {f}")
            if f not in out:
                out.append(f)
        return out

    @staticmethod
    def _check_prices(v) -> Optional[dict]:
        if v is None:
            return None
        if not isinstance(v, dict) or len(v) > 40:
            raise ArchiveError("جدول الأسعار غير صالح")
        out = {}
        for m, p in v.items():
            if not ANY_MODEL_RE.match(str(m)) or not isinstance(p, dict):
                raise ArchiveError(f"سعر غير صالح: {m}")
            row = {}
            for k in PRICE_KEYS:
                try:
                    x = float(p.get(k, 0))
                except (TypeError, ValueError):
                    raise ArchiveError(f"سعر غير صالح: {m}.{k}")
                if not 0 <= x <= 10000:
                    raise ArchiveError(f"سعر خارج النطاق: {m}.{k}")
                row[k] = x
            out[str(m)] = row
        return out

    @staticmethod
    def check_model(m, any_provider: bool = False) -> str:
        m = str(m or "").strip()
        if not (ANY_MODEL_RE if any_provider else MODEL_RE).match(m):
            raise ArchiveError("اسم الموديل غير صالح")
        return m

    # ── الحسابات ─────────────────────────────────────────────────────────────────────────────────────────
    def _get_account(self, ref: str) -> Account:
        try:
            return self.registry.get(ref)
        except ProviderError as e:
            raise ArchiveError(str(e), e.status)

    def _resolve_account(self, body: dict, st: dict) -> Account:
        """حساب الدور: المذكور في الطلب، وإلا حساب الإعدادات إن وافق المزوّد، وإلا الحساب الأساسي للمزوّد (السلوك القديم)."""
        provider = body.get("provider")
        if provider is not None and provider not in PROVIDERS:
            raise ArchiveError("مزوّد غير معروف")
        if body.get("account"):
            acc = self._get_account(str(body["account"]))
            if provider and provider != acc.provider:
                raise ArchiveError("الحساب المختار لا يتبع هذا المزوّد")
            return acc
        provider = provider or st["provider"]
        try:
            if st.get("account", "").startswith(provider + ":"):
                try:
                    return self.registry.get(st["account"])
                except ProviderError:
                    pass                        # حساب الإعدادات حُذف ⇒ الأساسي
            return self.registry.default_for(provider)
        except ProviderError as e:
            raise ArchiveError(str(e), e.status)

    def api_key(self) -> Optional[str]:
        return self.registry.secrets.legacy()

    def set_api_key(self, key: str) -> dict:
        key = str(key or "").strip()
        if not re.match(r"^sk-ant-[A-Za-z0-9_\-]{10,300}$", key):
            raise ArchiveError("المفتاح لا يشبه مفتاح Anthropic (sk-ant-…)")
        return self._store_api_key(key)

    def delete_api_key(self) -> dict:
        return self._store_api_key(None)

    def _store_api_key(self, key: Optional[str]) -> dict:
        try:
            self.registry.secrets.set_legacy(key)
        except ProviderError as e:
            raise ArchiveError(str(e), e.status)
        return self.key_info()

    def key_info(self) -> dict:
        k = self.api_key()
        return {"key_set": bool(k), "key_hint": ("sk-ant-…" + k[-4:]) if k else None}

    def claude_bin(self) -> Optional[str]:
        override = os.environ.get("CLAUDE_HUB_CHAT_CLAUDE")
        if override:
            return override
        found = shutil.which("claude")
        if found:
            return found
        return self.claude_finder() if self.claude_finder else None

    def cli_env(self, account: str = "") -> dict:
        """بيئة claude. حساب إضافي ⇒ CLAUDE_CONFIG_DIR مجلده، فاعتماده وجلساته وإعداداته معزولة عن غيره."""
        env = os.environ.copy()
        cfg = self._cli_config_dir(account)
        for k in STRIP_ENV + (STRIP_ENV_ACCOUNT if cfg else ()):
            env.pop(k, None)
        if cfg:
            env["CLAUDE_CONFIG_DIR"] = cfg
        exe = self.claude_bin()
        if exe and os.path.dirname(exe):
            env["PATH"] = os.path.dirname(exe) + os.pathsep + env.get("PATH", "")
        return env

    def _cli_config_dir(self, account: str) -> str:
        if not account or account == CLI_DEFAULT:
            return ""
        try:
            return self.registry.cli_config_dir(self.registry.get(account))
        except ProviderError as e:
            raise ArchiveError(str(e), e.status)

    def config(self) -> dict:
        self._cleanup_interrupted()
        exe = self.claude_bin()
        if exe and self._cli_version is None:
            try:
                r = subprocess.run([exe, "--version"], capture_output=True, timeout=15, env=self.cli_env(), stdin=subprocess.DEVNULL)
                self._cli_version = r.stdout.decode("utf-8", "replace").strip() or "?"
            except (OSError, subprocess.SubprocessError):
                self._cli_version = ""
        try:
            import anthropic  # noqa: F401
            sdk = getattr(anthropic, "__version__", "?")
        except ImportError:
            sdk = None
        return {"settings": self.settings(), "cli": {"path": exe, "version": self._cli_version if exe else None},
                "api": {**self.key_info(), "sdk": sdk}, "models": [{"id": i, "label": l, "api_id": MODEL_ALIASES[i]} for i, l in MODEL_LABELS],
                "efforts": list(EFFORTS), "read_tools": list(READ_TOOLS), "running": self.running(),
                "api_tools": self.tools_root_info(), "accounts": self.registry.overview()["accounts"]}

    def tools_root_info(self, root: Optional[str] = None) -> dict:
        st = self.settings()
        root = root or st["api_tools_root"]
        local = ptools.local_path(root)
        folders = [{"path": f, "local": ptools.local_path(f), "exists": os.path.isdir(ptools.local_path(f)),
                    "windows_ok": ptools.local_path(f).startswith("/mnt/")} for f in self.folders(st)]
        return {"root": root, "local": local, "exists": os.path.isdir(local), "tools": [t["name"] for t in ptools.TOOL_DEFS],
                "write_tools": list(ptools.WRITE_TOOLS), "max_rounds": st["api_tools_max_rounds"], "folders": folders,
                "permissions": list(ptools.PERMISSIONS), "envs": [{"id": k, "label": v} for k, v in ptools.ENV_LABELS.items()],
                "permission": st["api_permission"], "env": st["api_env"], "cmd_timeout": st["api_cmd_timeout"],
                "approval_timeout_min": APPROVAL_TIMEOUT_S // 60}

    # ── الاستهلاك والرصيد ───────────────────────────────────────────────────────────────────────────
    @property
    def rate_limit_path(self) -> Path:
        return self.data_dir / "cli-rate-limit.json"

    def _save_rate_limit(self, rec: dict, account: str = CLI_DEFAULT) -> None:
        """آخر حالة حد من Claude CLI (حدث rate_limit_event أو رسالة «hit your limit»). الحساب الأساسي في أعلى الملف كما كان،
        والحسابات الإضافية تحت accounts."""
        try:
            whole = json.loads(self.rate_limit_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            whole = {}
        cur = whole if account in ("", CLI_DEFAULT) else whole.setdefault("accounts", {}).setdefault(account, {})
        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        if "info" in rec:
            cur.update(info=rec["info"], info_at=now, info_model=rec.get("model"))
        if "limit_error" in rec:
            cur.update(limit_error=rec["limit_error"], limit_error_at=now, limit_model=rec.get("model"))
        try:
            _atomic_write(self.rate_limit_path, json.dumps(whole, ensure_ascii=False, indent=2) + "\n")
        except OSError:
            pass

    def usage_summary(self, now: Optional[datetime] = None) -> dict:
        now = now or datetime.now()
        st, prices = self.settings(), self.prices()
        today = now.strftime("%Y-%m-%d")
        week_start = (now - timedelta(days=6)).strftime("%Y-%m-%d")
        set_at = st.get("api_budget_set_at")
        lo = min(x for x in (week_start, set_at or week_start) if x)
        with self.arc.db() as con:
            rows = con.execute(
                "SELECT id, created_at, meta_json FROM messages WHERE sender = 'assistant' AND created_at >= ? "
                "AND json_extract(meta_json, '$.origin') = 'hub' AND json_extract(meta_json, '$.usage') IS NOT NULL",
                (lo,)).fetchall()
        zero = lambda: {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}  # noqa: E731
        api = {"today_usd": 0.0, "spent_usd": 0.0, "tokens_today": zero(), "tokens_since": zero(), "by_model": {}, "unpriced": 0}
        cli = {"today": zero(), "week": zero(), "by_model": {}}
        for r in rows:
            r = dict(r)
            meta = json.loads(r["meta_json"] or "null") or {}
            created, usage = r["created_at"] or "", meta.get("usage")
            tk = usage_tokens(usage)
            model = meta.get("real_model") or MODEL_ALIASES.get(meta.get("model") or "", meta.get("model")) or "?"
            if meta.get("provider") == "api" and meta.get("account") in (None, "", LEGACY_API):     # الرصيد يخص المفتاح الأساسي
                cost = meta.get("cost_usd")
                if cost is None:
                    cost = message_cost(usage, model, prices)
                since = bool(set_at) and created >= set_at
                if cost is None:
                    api["unpriced"] += 1
                    cost = 0.0
                if created.startswith(today):
                    api["today_usd"] += cost
                    _add(api["tokens_today"], tk)
                if since or not set_at:
                    if since:
                        api["spent_usd"] += cost
                    _add(api["tokens_since"], tk)
                    bm = api["by_model"].setdefault(model, {"usd": 0.0, "messages": 0, **zero()})
                    bm["usd"] += cost
                    bm["messages"] += 1
                    _add(bm, tk)
            elif meta.get("provider") == "cli" and created >= week_start:
                _add(cli["week"], tk)
                bm = cli["by_model"].setdefault(model, {"messages": 0, **zero()})
                bm["messages"] += 1
                _add(bm, tk)
                if created.startswith(today):
                    _add(cli["today"], tk)
        budget = float(st.get("api_budget_usd") or 0)
        api.update(today_usd=round(api["today_usd"], 4), spent_usd=round(api["spent_usd"], 4),
                   budget_usd=budget or None, budget_set_at=set_at,
                   remaining_usd=round(budget - api["spent_usd"], 4) if budget else None,
                   remaining_pct=round(100 * (budget - api["spent_usd"]) / budget, 1) if budget else None)
        for bm in api["by_model"].values():
            bm["usd"] = round(bm["usd"], 4)
        for k in ("today", "week"):
            t = cli[k]
            total_in = t["input"] + t["cache_write"] + t["cache_read"]
            t["total"] = total_in + t["output"]
            t["cache_pct"] = round(100 * t["cache_read"] / total_in, 1) if total_in else None
        try:
            cli["rate_limit"] = json.loads(self.rate_limit_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cli["rate_limit"] = None
        return {"api": api, "cli": cli, "prices": prices, "today": today, "week_start": week_start,
                "billing_url": "https://platform.claude.com/settings/billing"}

    def usage_by_account(self, days: int = 7) -> dict:
        """استهلاك كل حساب منذ days يوماً (ومنه اليوم). التكلفة لما يُعرف سعره وحده؛ unpriced عدد الباقي."""
        now = datetime.now()
        start, today = (now - timedelta(days=max(1, min(90, days)) - 1)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")
        with self.arc.db() as con:
            rows = con.execute("SELECT created_at, meta_json FROM messages WHERE sender = 'assistant' AND created_at >= ? AND "
                               "json_extract(meta_json, '$.origin') = 'hub' AND json_extract(meta_json, '$.usage') IS NOT NULL", (start,)).fetchall()
        out: dict = {}
        for r in rows:
            meta = json.loads(r["meta_json"])
            ref = meta.get("account") or {"cli": CLI_DEFAULT, "api": LEGACY_API}.get(meta.get("provider"), "?")
            a = out.setdefault(ref, {"label": "", "messages": 0, "today_tokens": 0, "usd": 0.0, "unpriced": 0,
                                     "input": 0, "output": 0, "cache_write": 0, "cache_read": 0})
            tk = usage_tokens(meta["usage"])
            _add(a, tk)
            a["messages"] += 1
            a["label"] = meta.get("account_label") or a["label"]
            if (r["created_at"] or "").startswith(today):
                a["today_tokens"] += sum(tk.values())
            if meta.get("provider") != "cli":
                if meta.get("cost_usd") is None:
                    a["unpriced"] += 1
                else:
                    a["usd"] = round(a["usd"] + meta["cost_usd"], 6)
        return {"since": start, "today": today, "accounts": out}

    def running(self) -> list:
        return [c for c, j in self.jobs.items() if not j.done]

    # ── المحادثات ────────────────────────────────────────────────────────────────────────────────────
    def _cleanup_interrupted(self) -> None:
        """رسائل بقيت «streaming» بعد توقف اللوحة فجأة ⇒ interrupted (مرة واحدة)."""
        if self._cleaned:
            return
        self._cleaned = True
        with self.arc.db() as con:
            con.execute("UPDATE messages SET meta_json = json_set(meta_json, '$.status', 'interrupted') "
                        "WHERE meta_json IS NOT NULL AND json_extract(meta_json, '$.status') = 'streaming'")

    def _conv(self, con, uid: str):
        row = con.execute("SELECT * FROM conversations WHERE uuid = ?", (uid,)).fetchone()
        if row is None:
            raise ArchiveError("المحادثة غير موجودة", 404)
        return row

    def _project_uuid(self, con, project) -> Optional[str]:
        project = str(project or "")
        if project in ("", am.GENERAL):
            return None
        if con.execute("SELECT 1 FROM projects WHERE uuid = ?", (project,)).fetchone() is None:
            raise ArchiveError("المشروع غير موجود", 404)
        return project

    def create_conversation(self, project: str = "", name: str = "") -> dict:
        self._cleanup_interrupted()
        uid, now = str(uuid.uuid4()), now_ms()
        with self.arc.db() as con:
            puid = self._project_uuid(con, project)
            con.execute("INSERT INTO conversations (uuid, name, project_uuid, created_at, updated_at, origin) VALUES (?, ?, ?, ?, ?, 'hub')",
                        (uid, str(name or "")[:200], puid, now, now))
        return self.arc.get_conversation(uid)

    def patch_conversation(self, uid: str, body: dict) -> dict:
        with self.arc.db() as con:
            row = self._conv(con, uid)
            if "name" in body:
                con.execute("UPDATE conversations SET name = ? WHERE uuid = ?", (str(body["name"] or "")[:200], uid))
            if "workspace" in body:
                ws = self._check_workspace(body["workspace"] or {}, self.settings())
                con.execute("UPDATE conversations SET workspace_json = ? WHERE uuid = ?", (json.dumps(ws, ensure_ascii=False), uid))
            if "project" in body:
                puid = self._project_uuid(con, body["project"])
                if puid != row["project_uuid"]:           # مشروع آخر ⇒ سياق آخر يُبنى عند الرسالة التالية
                    con.execute("UPDATE conversations SET project_uuid = ?, context_json = NULL WHERE uuid = ?", (puid, uid))
                    con.execute("INSERT OR REPLACE INTO conversation_project_map (conversation_uuid, project_uuid, project_name, "
                                "conversation_name, source, updated_at) SELECT ?, ?, NULL, NULL, 'hub', ? WHERE ? IS NOT NULL",
                                (uid, puid, now_iso(), puid))
                    if puid is None:
                        con.execute("DELETE FROM conversation_project_map WHERE conversation_uuid = ?", (uid,))
        return self.arc.get_conversation(uid)

    def delete_conversation(self, uid: str) -> dict:
        with self.arc.db() as con:
            row = self._conv(con, uid)
            if row["origin"] != "hub":
                raise ArchiveError("تُحذف من هنا المحادثات التي بدأت في اللوحة وحدها", 409)
            if uid in self.running():
                raise ArchiveError("المحادثة تولّد رداً الآن؛ أوقفه أولاً", 409)
            con.execute("DELETE FROM messages_fts WHERE conversation_uuid = ?", (uid,))
            con.execute("DELETE FROM messages WHERE conversation_uuid = ?", (uid,))
            con.execute("DELETE FROM chat_attachments WHERE conversation_uuid = ?", (uid,))
            con.execute("DELETE FROM memory_proposals WHERE conversation_uuid = ?", (uid,))
            con.execute("DELETE FROM conversations WHERE uuid = ?", (uid,))
        moved = None
        folder = self.attach_dir / uid
        if folder.is_dir():
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            moved = self.trash_dir / f"chat-{time.strftime('%Y%m%d-%H%M%S')}-{uid}"
            shutil.move(str(folder), str(moved))
        return {"deleted": uid, "attachments_trash": str(moved) if moved else None}

    # ── السياق ───────────────────────────────────────────────────────────────────────────────────────
    def read_global(self) -> str:
        try:
            return self.global_memory.read_text(encoding="utf-8")
        except OSError:
            return ""

    def build_context(self, con, puid: Optional[str]) -> dict:
        st = self.settings()
        out = [CONTEXT_HEAD.format(date=time.strftime("%Y-%m-%d"))]
        parts = {"global_memory": 0, "account_memory_files": 0, "project_instructions": 0, "project_memory": 0,
                 "project_memory_files": 0, "knowledge_files": 0, "knowledge_omitted": []}
        gm = self.read_global().strip()
        if gm:
            out.append(f'<memory scope="global" source="{GLOBAL_KEY}">\n{gm}\n</memory>')
            parts["global_memory"] = len(gm)
        for r in con.execute("SELECT path, content FROM memory_files WHERE project_uuid IS NULL ORDER BY path"):
            if (r["content"] or "").strip():
                out.append(f'<memory scope="account" path="{r["path"]}">\n{r["content"].strip()}\n</memory>')
                parts["account_memory_files"] += 1
        files_dir = None
        if puid:
            p = con.execute("SELECT * FROM projects WHERE uuid = ?", (puid,)).fetchone()
            if p is not None:
                out.append(f'<project name="{p["name"]}">' + (f"\nالوصف: {p['description']}" if p["description"] else ""))
                if (p["prompt_template"] or "").strip():
                    out.append(f"<project_instructions>\n{p['prompt_template'].strip()}\n</project_instructions>")
                    parts["project_instructions"] = len(p["prompt_template"])
                pm = con.execute("SELECT content FROM project_memories WHERE project_uuid = ?", (puid,)).fetchone()
                if pm is not None and (pm[0] or "").strip():
                    out.append(f'<memory scope="project">\n{pm[0].strip()}\n</memory>')
                    parts["project_memory"] = len(pm[0])
                for r in con.execute("SELECT path, content FROM memory_files WHERE project_uuid = ? ORDER BY path", (puid,)):
                    if (r["content"] or "").strip():
                        out.append(f'<memory scope="project" path="{r["path"]}">\n{r["content"].strip()}\n</memory>')
                        parts["project_memory_files"] += 1
                budget = int(st["knowledge_budget"])
                for f in con.execute("SELECT filename, file_path, content_text FROM project_files WHERE project_uuid = ? "
                                     "ORDER BY LENGTH(content_text), filename", (puid,)):
                    body = (f["content_text"] or "").strip()
                    if body and len(body) <= budget:
                        out.append(f'<knowledge_file name="{f["filename"]}">\n{body}\n</knowledge_file>')
                        budget -= len(body)
                        parts["knowledge_files"] += 1
                    else:
                        parts["knowledge_omitted"].append({"filename": f["filename"], "path": f["file_path"], "chars": len(body)})
                if parts["knowledge_omitted"]:
                    out.append("<knowledge_files_not_included>\nملفات معرفة لم تُحقن نصاً لكبر حجمها؛ إن احتجت أحدها فاطلب من "
                               "المالك تفعيل أدوات القراءة أو إرفاقه:\n" +
                               "\n".join(f"- {x['filename']} ({x['chars']} محرفاً): {x['path']}" for x in parts["knowledge_omitted"]) +
                               "\n</knowledge_files_not_included>")
                out.append("</project>")
                files_dir = str(self.arc.files_dir / puid)
        text = "\n\n".join(out) + "\n"
        return {"text": text, "parts": parts, "chars": len(text), "built_at": now_iso(), "project_uuid": puid, "files_dir": files_dir}

    def get_context(self, uid: str, refresh: bool = False) -> dict:
        with self.arc.db() as con:
            row = self._conv(con, uid)
            if row["context_json"] and not refresh:
                ctx = json.loads(row["context_json"])
                if ctx.get("project_uuid") == row["project_uuid"]:
                    return ctx
            ctx = self.build_context(con, row["project_uuid"])
            con.execute("UPDATE conversations SET context_json = ? WHERE uuid = ?", (json.dumps(ctx, ensure_ascii=False), uid))
        return ctx

    # ── المرفقات ─────────────────────────────────────────────────────────────────────────────────────
    def add_attachment(self, uid: str, filename: str, raw: bytes) -> dict:
        name = safe_filename(filename)
        if not raw:
            raise ArchiveError("الملف فارغ")
        mime = image_mime(raw[:16])
        text = None
        if mime:
            if len(raw) > MAX_IMAGE_ATTACH:
                raise ArchiveError("الصورة أكبر من 5 MB")
            kind = "image"
        else:
            if len(raw) > MAX_TEXT_ATTACH and not name.lower().endswith(".pdf"):
                raise ArchiveError("الملف النصي أكبر من 2 MB")
            if name.lower().endswith(".pdf") or raw.startswith(b"%PDF"):
                if len(raw) > am.MAX_FILE_BYTES:
                    raise ArchiveError("ملف PDF أكبر من 20 MB")
                text = self.arc._pdf_text(raw)
                if not text.strip():
                    raise ArchiveError("تعذّر استخراج نص PDF (ثبّت pdftotext: sudo apt install poppler-utils)")
                kind, mime = "text", "application/pdf"
            else:
                if b"\x00" in raw[:8192]:
                    raise ArchiveError("الملف ثنائي؛ المقبول: ملفات نصية/كود و PDF وصور png/jpg/gif/webp")
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise ArchiveError("الملف ليس نصاً بترميز UTF-8")
                kind, mime = "text", "text/plain"
        aid = uuid.uuid4().hex
        with self.arc.db() as con:
            self._conv(con, uid)
            folder = self.attach_dir / uid
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{aid}-{name}"
            path.write_bytes(raw)
            con.execute("INSERT INTO chat_attachments (id, conversation_uuid, filename, mime, kind, size, path, content_text, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (aid, uid, name, mime, kind, len(raw), str(path), text, now_iso()))
        return {"id": aid, "filename": name, "mime": mime, "kind": kind, "size": len(raw), "chars": len(text) if text else 0}

    def attachment(self, aid: str) -> dict:
        with self.arc.db() as con:
            row = con.execute("SELECT * FROM chat_attachments WHERE id = ?", (aid,)).fetchone()
        if row is None:
            raise ArchiveError("المرفق غير موجود", 404)
        return dict(row)

    def delete_attachment(self, aid: str) -> dict:
        a = self.attachment(aid)
        if a["message_id"]:
            raise ArchiveError("المرفق جزء من رسالة مُرسلة", 409)
        p = Path(a["path"])
        if p.is_file() and p.resolve().parent == (self.attach_dir / a["conversation_uuid"]).resolve():
            p.unlink()
        with self.arc.db() as con:
            con.execute("DELETE FROM chat_attachments WHERE id = ?", (aid,))
        return {"deleted": aid}

    @staticmethod
    def model_content(text: str, atts: list) -> list:
        """محتوى رسالة المستخدم للنموذج: الصور كتلاً، والملفات النصية داخل وسوم قبل نص الرسالة."""
        blocks, docs = [], []
        for a in atts:
            if a["kind"] == "image":
                try:
                    data = base64.standard_b64encode(Path(a["path"]).read_bytes()).decode("ascii")
                except OSError:
                    docs.append(f'<attachment filename="{a["filename"]}">(الصورة لم تعد موجودة على القرص)</attachment>')
                    continue
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": a["mime"], "data": data}})
            else:
                docs.append(f'<attachment filename="{a["filename"]}">\n{a["content_text"] or ""}\n</attachment>')
        body = "\n\n".join(docs + ([text] if text else []))
        blocks.append({"type": "text", "text": body or "(مرفقات بلا نص)"})
        return blocks

    # ── التاريخ ──────────────────────────────────────────────────────────────────────────────────────
    def _history_rows(self, con, uid: str, before_seq: int) -> list:
        rows = [dict(r) for r in con.execute(
            "SELECT id, sender, text, created_at, content_json, meta_json, seq FROM messages WHERE conversation_uuid = ? AND seq < ? "
            "ORDER BY seq", (uid, before_seq))]
        atts: dict = {}
        for a in con.execute("SELECT * FROM chat_attachments WHERE conversation_uuid = ? AND message_id IS NOT NULL ORDER BY created_at",
                             (uid,)):
            atts.setdefault(a["message_id"], []).append(dict(a))
        for r in rows:
            r["atts"] = atts.get(r["id"], [])
            if len(r["atts"]) > 1:      # ترتيب الإرسال الأول (ترتيب content_json) لا وقت الرفع: البادئة لا تتغير
                try:
                    order = [b.get("attachment_id") for b in json.loads(r.get("content_json") or "[]")]
                except ValueError:
                    order = []
                r["atts"].sort(key=lambda a: order.index(a["id"]) if a["id"] in order else len(order))
        return rows

    @staticmethod
    def _user_text(r: dict) -> str:
        meta = json.loads(r.get("meta_json") or "null") or {}
        if meta.get("origin") == "hub":
            try:
                for b in json.loads(r["content_json"] or "[]"):
                    if b.get("type") == "text":
                        return b.get("text") or ""
            except ValueError:
                pass
            return ""
        return format_message(r)["text"]

    def api_messages(self, rows: list, budget: int, tool_names=None, head=None,
                     replay: Callable[[dict], Optional[str]] = lambda meta: "full" if meta.get("provider") == "api" else None) -> list:
        """تاريخ المحادثة بصيغة Messages API. ردود API الكاملة تُعاد كتلها كما هي (التفكير بتوقيعه)؛ غيرها نصاً.
        رد بجولات أدوات يُعاد بجولاته فقط إن كانت أدواته كلها معرَّفة في الطلب الحالي (tool_names)، وإلا نصاً.
        replay(meta) لكل رد سابق: full كتله كما هي · plain جولاته بلا تفكير ولا حقول مزوّد · None نصه وحده.
        head (prefix_head للطلب الحالي): رد لا تطابق بصمته المحفوظة بادئتَه في هذا الطلب تُجرَّد منه كتل التفكير."""
        out, own = [], []               # own[i]: (meta الرد, أول رسالة منه؟) لرسائل ردود API المعادة بكتلها
        for r in rows:
            meta = json.loads(r.get("meta_json") or "null") or {}
            if r["sender"] in ("human", "user"):
                content = self.model_content(self._user_text(r), r["atts"])
                out.append({"role": "user", "content": content})
            else:
                if meta.get("status") == "streaming":
                    continue
                content = None
                how = replay(meta)
                if how and meta.get("status") == "done" and not meta.get("continued") and r.get("content_json"):
                    raw = [b for b in json.loads(r["content_json"]) if b.get("type") in REPLAY_TYPES]
                    if how == "plain":
                        raw = canonical_only(raw)
                    if any(b.get("type") == "text" and b.get("text") for b in raw):
                        if any(b.get("type") == "tool_result" for b in raw):
                            if tool_names is None or _reply_tool_names(raw) <= set(tool_names):
                                rounds = _split_tool_rounds(raw)     # جولات الأدوات كما أُرسلت: لا تعديل للتاريخ
                                out.extend(rounds)
                                own.extend((meta, i == 0) for i in range(len(rounds)))
                                continue
                        else:
                            content = [b for b in raw if b.get("type") not in ("tool_use", "tool_result")]
                tag = (meta, True) if content is not None else None
                if content is None:
                    text = format_message(r)["text"].strip()
                    if not text:
                        continue
                    content = [{"type": "text", "text": text}]
                out.append({"role": "assistant", "content": content})
                own.append(tag)
                continue
            own.append(None)
        while out and out[0]["role"] != "user":
            out.pop(0)
            own.pop(0)
        size = lambda m: sum(len(b.get("text") or b.get("thinking") or "") + (2000 if b.get("type") == "image" else 0)
                             + (len(json.dumps(b.get("input"), ensure_ascii=False)) if b.get("type") == "tool_use" else 0)
                             + (len(str(b.get("content") or "")) if b.get("type") == "tool_result" else 0)
                             for b in m["content"])
        kept, dropped = _clip_tail(out, budget, size)
        own = own[len(out) - len(kept):]
        # لا يبدأ التاريخ برد Claude ولا بنتيجة أداة انقطعت عن استدعائها
        while kept and (kept[0]["role"] != "user" or any(b.get("type") == "tool_result" for b in kept[0]["content"])):
            kept.pop(0)
            own.pop(0)
            dropped += 1
        if dropped and kept:
            note = {"type": "text", "text": f"[ملاحظة: حُذفت {dropped} رسالة أقدم من هذه المحادثة لطولها]"}
            kept[0] = {"role": "user", "content": [note] + kept[0]["content"]}
        if head is not None:
            kept = self._bind_thinking(kept, own, head)
        return kept

    @staticmethod
    def _bind_thinking(msgs: list, own: list, head) -> list:
        """توقيع التفكير مربوط ببادئته (system + tools + كل ما سبقه). تُقارن بصمة كل رد محفوظة (prefix_hash)
        ببادئته في هذا الطلب كما ستُرسل فعلاً؛ عند الاختلاف (قصّ التاريخ وملاحظته، تغيّر السياق أو الأدوات، رد قديم
        بلا بصمة) تُجرَّد كتل التفكير من الرد كله — ومن ثَم من كل ما بعده، لأن بصمته تشمل ما جُرِّد."""
        # رد أُرسل بعد شبكة الأمان (thinking_stripped) أُرسل كل ما قبله بلا تفكير: يُعاد بناؤه كذلك، فلا يتكرر الـ 400
        floor = max((i for i, o in enumerate(own) if o is not None and o[1] and o[0].get("thinking_stripped")), default=-1)
        h = head.copy()
        out, keep = [], True
        for i, (m, o) in enumerate(zip(msgs, own)):
            if o is not None:
                if o[1]:
                    keep = i >= floor and o[0].get("prefix_hash") == h.hexdigest()[:24]
                if not keep:
                    s = strip_thinking([m])
                    if not s:
                        continue
                    m = s[0]
            out.append(m)
            h.update(_canon(m))
        return out

    def transcript(self, rows: list, budget: int, tools: bool = False) -> str:
        items = []
        for r in rows:
            meta = json.loads(r.get("meta_json") or "null") or {}
            if meta.get("status") == "streaming":
                continue
            if r["sender"] in ("human", "user"):
                text = self._user_text(r)
                if r["atts"]:
                    text = (text + "\n\n" if text else "") + "📎 " + "، ".join(a["filename"] for a in r["atts"])
                role = "user"
            else:
                text, role = format_message(r)["text"], "assistant"
            if text.strip():
                items.append(f"<message role=\"{role}\">\n{text.strip()}\n</message>")
        kept, dropped = _clip_tail(items, budget, len)
        head = f"[حُذفت {dropped} رسالة أقدم لطولها]\n" if dropped else ""
        return head + "\n".join(kept)

    # ── إرسال رسالة ──────────────────────────────────────────────────────────────────────────────────
    def _check_workspace(self, ws: dict, st: dict) -> dict:
        """{permission, env, root} للمحادثة (API و CLI معاً): قيم معروفة، والمجلد من القائمة المحفوظة."""
        if not isinstance(ws, dict):
            raise ArchiveError("workspace غير صالح")
        perm = ws.get("permission") or st["api_permission"]
        env = ws.get("env") or st["api_env"]
        root = str(ws.get("root") or st["api_tools_root"]).strip()
        if perm not in ptools.PERMISSIONS:
            raise ArchiveError("مستوى صلاحية غير معروف")
        if env not in ptools.ENVS:
            raise ArchiveError("بيئة غير معروفة")
        if root not in self.folders(st):
            raise ArchiveError(f"المجلد ليس في قائمة المجلدات المحفوظة: {root} — أضفه أولاً", 409)
        return {"permission": perm, "env": env, "root": root}

    def _conv_workspace(self, con, uid: str) -> dict:
        r = con.execute("SELECT workspace_json FROM conversations WHERE uuid = ?", (uid,)).fetchone()
        try:
            return json.loads(r["workspace_json"]) if r and r["workspace_json"] else {}
        except ValueError:
            return {}

    def _workspace(self, body: dict, st: dict, saved: Optional[dict] = None) -> dict:
        """مساحة العمل لدور (API أو CLI): من الطلب، ثم المحفوظ في المحادثة، ثم الإعدادات. tools القديمة ⇒ read/off."""
        saved = saved or {}
        perm = body.get("permission")
        if perm is None and "tools" in body:
            perm = "read" if body.get("tools") else "off"
        root = body.get("root") or (saved.get("root") if saved.get("root") in self.folders(st) else None)
        ws = {"permission": perm or saved.get("permission"), "env": body.get("env") or saved.get("env"), "root": root}
        return self._check_workspace(ws, st)

    def _turn_opts(self, body: dict, st: dict, provider: Optional[str] = None, model: Optional[str] = None,
                   effort: Optional[str] = None, tools=None, ws: Optional[dict] = None, account: Optional[str] = None) -> tuple:
        """الحساب و المزوّد والموديل والجهد والأدوات (ومساحة عمل API) لدور جديد، مع فحص المتطلبات (المفتاح، claude، المجلد)."""
        acc = self._resolve_account({"provider": provider or body.get("provider"), "account": account or body.get("account")}, st)
        provider = acc.provider
        model = model or body.get("model")
        if not model:                               # الموديل الافتراضي للإعدادات يخص مزوّدها وحده
            model = acc.default_model or (st["model"] if provider == st["provider"] or provider in ("cli", "api") else "")
            if not model:
                raise ArchiveError(f"اختر موديلاً للحساب «{acc.label}»")
        model = self.check_model(model, any_provider=provider != "cli")
        effort = effort or body.get("effort") or st["effort"]
        if effort not in EFFORTS:
            raise ArchiveError("مستوى جهد غير معروف")
        ws = ws or self._workspace(body, st)        # مساحة عمل واحدة للمحادثة مهما كان المزوّد
        if tools is not None and not tools:
            ws = {**ws, "permission": "off"}
        tools = ws["permission"] != "off"
        if acc.ref == LEGACY_API and not self.api_key():
            raise ArchiveError("لا مفتاح API محفوظ؛ أضفه من ⚙ الإعدادات أو اختر Claude CLI", 409)
        if not self.registry.ready(acc):
            raise ArchiveError(f"الحساب «{acc.label}» معطّل أو بلا مفتاح", 409)
        if provider == "cli":
            if not self.claude_bin():
                raise ArchiveError("لم يُعثر على claude على هذا الجهاز", 409)
            self._cli_config_dir(acc.ref)
        if tools:
            local = ptools.local_path(ws["root"])
            if not os.path.isdir(local):
                raise ArchiveError(f"مجلد المشروع غير موجود: {ws['root']} — اختر مجلداً آخر من الشريط أسفل خانة الإرسال", 409)
            if provider != "cli" and ws["env"] == "windows" and ws["permission"] in ("ask", "auto") and not local.startswith("/mnt/"):
                raise ArchiveError("بيئة Windows تتطلب مجلداً على قرص ويندوز (مثل C:\\…)", 409)
        return acc, model, effort, tools, ws

    def _claim(self, uid: str) -> None:
        """تحت self.lock: لا توليدين في محادثة واحدة، وتنظيف المهام المنتهية القديمة."""
        j = self.jobs.get(uid)
        if j is not None and not j.done:
            raise ArchiveError("تُولَّد إجابة الآن في هذه المحادثة؛ انتظر أو أوقفها", 409)
        for c in [c for c, j in self.jobs.items() if j.done and time.time() - (j.finished_at or 0) > 600]:
            self.jobs.pop(c, None)

    def start_turn(self, uid: str, body: dict) -> Job:
        self._cleanup_interrupted()
        st = self.settings()
        with self.arc.db() as con:
            saved_ws = self._conv_workspace(con, uid) if con.execute("SELECT 1 FROM conversations WHERE uuid = ?", (uid,)).fetchone() else {}
        acc, model, effort, tools, ws = self._turn_opts(body, st, ws=self._workspace(body, st, saved_ws))
        provider = acc.provider
        text = str(body.get("text") or "").strip()
        att_ids = [str(a) for a in body.get("attachment_ids") or []][:20]
        if not text and not att_ids:
            raise ArchiveError("الرسالة فارغة")
        with self.lock:
            self._claim(uid)
            ctx = self.get_context(uid)
            now = now_ms()
            with self.arc.db() as con:
                conv = self._conv(con, uid)
                atts = []
                if att_ids:
                    q = ",".join("?" * len(att_ids))
                    atts = [dict(r) for r in con.execute(f"SELECT * FROM chat_attachments WHERE conversation_uuid = ? AND "
                                                         f"message_id IS NULL AND id IN ({q})", [uid] + att_ids)]
                    if len(atts) != len(att_ids):
                        raise ArchiveError("مرفق غير موجود أو أُرسل من قبل")
                    atts.sort(key=lambda a: att_ids.index(a["id"]))
                seq = (con.execute("SELECT MAX(seq) FROM messages WHERE conversation_uuid = ?", (uid,)).fetchone()[0] or 0) + 1
                user_mid, asst_mid = str(uuid.uuid4()), str(uuid.uuid4())
                content = [{"type": "text", "text": text}] if text else []
                content += [{"type": "image" if a["kind"] == "image" else "document", "title": a["filename"], "attachment_id": a["id"]}
                            for a in atts]
                ftext = text + (("\n\n📎 " + "، ".join(a["filename"] for a in atts)) if atts else "")
                umeta = {"origin": "hub", "provider": provider}
                con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq, content_json, meta_json) "
                            "VALUES (?, ?, 'human', ?, ?, ?, ?, ?)",
                            (user_mid, uid, ftext, now, seq, json.dumps(content, ensure_ascii=False), json.dumps(umeta)))
                index_text = ftext + "".join("\n\n" + (a["content_text"] or "") for a in atts if a["kind"] == "text")
                con.execute("INSERT INTO messages_fts (text, message_id, conversation_uuid) VALUES (?, ?, ?)",
                            (normalize(index_text), user_mid, uid))
                for a in atts:
                    con.execute("UPDATE chat_attachments SET message_id = ? WHERE id = ?", (user_mid, a["id"]))
                self._insert_streaming(con, uid, asst_mid, now, seq + 1, acc, model, effort, tools)
                name = conv["name"] or (text or (atts[0]["filename"] if atts else ""))[:80].replace("\n", " ")
                con.execute("UPDATE conversations SET updated_at = ?, provider = ?, account = ?, model = ?, effort = ?, name = ? WHERE uuid = ?",
                            (now, provider, acc.ref, model, effort, name, uid))
                self._save_ws(con, uid, ws)
                rows = self._history_rows(con, uid, seq)
            job = Job(uid, provider, model, effort, user_mid, asst_mid, seq + 1)
            job.account, job.account_label = acc.ref, acc.label
            self.jobs[uid] = job
        job.emit({"type": "start", "conversation": uid, "user_message_id": user_mid, "assistant_message_id": asst_mid,
                  "provider": provider, "account": acc.ref, "account_label": acc.label, "model": model, "effort": effort, "name": name, "tools": tools, "mode": "new", **_ws_ev(ws)})
        return self._launch(job, conv, ctx, rows, self.model_content(text, atts), tools, st, ws)

    @staticmethod
    def _save_ws(con, uid: str, ws: Optional[dict]) -> None:
        if ws:
            con.execute("UPDATE conversations SET workspace_json = ? WHERE uuid = ?", (json.dumps(ws, ensure_ascii=False), uid))

    @staticmethod
    def _insert_streaming(con, uid: str, mid: str, now: str, seq: int, acc: Account, model: str, effort: str, tools: bool) -> None:
        ameta = {"origin": "hub", "provider": acc.provider, "account": acc.ref, "account_label": acc.label, "model": model, "effort": effort, "status": "streaming", "tools": tools}
        con.execute("INSERT INTO messages (id, conversation_uuid, sender, text, created_at, seq, content_json, meta_json) "
                    "VALUES (?, ?, 'assistant', '', ?, ?, '[]', ?)", (mid, uid, now, seq, json.dumps(ameta)))

    def _launch(self, job: Job, conv, ctx: dict, rows: list, user_content: list, tools: bool, st: dict,
                ws: Optional[dict] = None) -> Job:
        job.tools = tools
        if job.provider == "cli":
            ws = ws or {"permission": "read" if tools else "off", "env": "wsl", "root": st["api_tools_root"]}
            job.perm = ws["permission"] if tools else "off"
            job.env = "wsl"                         # claude يعمل دائماً داخل WSL
            job.tools_root = ws["root"]             # مجلد العمل حتى في off (لا تنكسر الجلسة بتغيير الصلاحية)
            target, args = self._run_cli, (job, conv, ctx, rows, user_content, tools, st)
        else:
            ws = ws or {"permission": "read" if tools else "off", "env": st["api_env"], "root": st["api_tools_root"]}
            job.perm = ws["permission"] if tools else "off"
            job.env = ws["env"]
            job.tools_root = ws["root"] if tools else None
            target, args = (self._run_api if job.provider == "api" else self._run_adapter), (job, ctx, rows, user_content, st)
        threading.Thread(target=self._guard, args=(job, target, args), daemon=True).start()
        return job

    def _last_pair(self, con, uid: str) -> tuple:
        """آخر رسالتين (رسالة المستخدم ثم رد Claude) لإعادة المحاولة والاستئناف."""
        rows = [dict(r) for r in con.execute(
            "SELECT id, sender, text, created_at, content_json, meta_json, seq FROM messages WHERE conversation_uuid = ? "
            "ORDER BY seq DESC LIMIT 2", (uid,))]
        if len(rows) < 2 or rows[0]["sender"] != "assistant" or rows[1]["sender"] not in ("human", "user"):
            raise ArchiveError("لا رد أخير لإعادته أو استئنافه", 409)
        a, u = rows
        a["meta"] = json.loads(a.get("meta_json") or "null") or {}
        return u, a

    # ── إعادة المحاولة: رد جديد لرسالة المستخدم نفسها (بلا تكرارها) ─────────────────────────────────────
    def retry_turn(self, uid: str, body: dict) -> Job:
        self._cleanup_interrupted()
        st = self.settings()
        with self.arc.db() as con:
            saved_ws = self._conv_workspace(con, uid)
        acc, model, effort, tools, ws = self._turn_opts(body, st, ws=self._workspace(body, st, saved_ws))
        provider = acc.provider
        with self.lock:
            self._claim(uid)
            ctx = self.get_context(uid)
            now = now_ms()
            with self.arc.db() as con:
                conv = self._conv(con, uid)
                u, a = self._last_pair(con, uid)
                if a["meta"].get("status") not in RETRYABLE:
                    raise ArchiveError("إعادة المحاولة متاحة فقط لرد موقوف أو فاشل", 409)
                con.execute("DELETE FROM messages WHERE id = ?", (a["id"],))
                con.execute("DELETE FROM messages_fts WHERE message_id = ?", (a["id"],))
                asst_mid = str(uuid.uuid4())
                self._insert_streaming(con, uid, asst_mid, now, a["seq"], acc, model, effort, tools)
                con.execute("UPDATE conversations SET updated_at = ?, provider = ?, account = ?, model = ?, effort = ? WHERE uuid = ?",
                            (now, provider, acc.ref, model, effort, uid))
                self._save_ws(con, uid, ws)
                hist = self._history_rows(con, uid, u["seq"] + 1)
            urow, rows = hist[-1], hist[:-1]
            job = Job(uid, provider, model, effort, u["id"], asst_mid, a["seq"])
            job.mode, job.cli_new = "retry", True
            job.account, job.account_label = acc.ref, acc.label
            self.jobs[uid] = job
        job.emit({"type": "start", "conversation": uid, "user_message_id": u["id"], "assistant_message_id": asst_mid,
                  "replaces": a["id"], "provider": provider, "account": acc.ref, "account_label": acc.label, "model": model, "effort": effort, "tools": tools, "mode": "retry",
                  **_ws_ev(ws)})
        return self._launch(job, conv, ctx, rows, self.model_content(self._user_text(urow), urow["atts"]), tools, st, ws)

    # ── الاستئناف: إكمال الرد الجزئي نفسه من نقطة توقفه ──────────────────────────────────────────────
    def continue_turn(self, uid: str, body: dict) -> Job:
        self._cleanup_interrupted()
        st = self.settings()
        with self.lock:
            self._claim(uid)
            ctx = self.get_context(uid)
            with self.arc.db() as con:
                conv = self._conv(con, uid)
                u, a = self._last_pair(con, uid)
                meta = a["meta"]
                if meta.get("origin") != "hub" or meta.get("status") not in CONTINUABLE:
                    raise ArchiveError("الاستئناف متاح فقط لرد موقوف", 409)
                partial = format_message(a)["text"].strip()
                if not partial:
                    raise ArchiveError("لا نص جزئي يُستأنف منه؛ استعمل «إعادة المحاولة»", 409)
                provider = meta.get("provider") or "api"
                if provider == "cli" and not meta.get("session_id"):
                    raise ArchiveError("لم تتأسس جلسة CLI لهذا الرد؛ استعمل «إعادة المحاولة»", 409)
                # مساحة عمل الرد نفسه (لا يُغيَّر المجلد أو الصلاحية في منتصف رد؛ و --resume مرتبط بمجلد الجلسة)
                perm = meta.get("permission") or ("read" if meta.get("tools") else "off")
                saved = self._conv_workspace(con, uid)
                root = meta.get("tools_root") or saved.get("root") or st["api_tools_root"]
                if perm not in ptools.PERMISSIONS or not os.path.isdir(ptools.local_path(root)):
                    perm = "off"
                ws = {"permission": perm, "env": meta.get("env") if meta.get("env") in ptools.ENVS else "wsl", "root": root}
                acc, model, effort, tools, ws = self._turn_opts(        # حساب الرد نفسه؛ وردود ما قبل الحسابات ⇒ الأساسي لمزوّدها
                    body, st, provider=provider, model=meta.get("model"), effort=meta.get("effort"), ws=ws,
                    account=meta.get("account") or {"cli": CLI_DEFAULT, "api": LEGACY_API}.get(provider))
                live_meta = {**meta, "status": "streaming", "continuing": True}
                con.execute("UPDATE messages SET meta_json = ?, updated_at = ? WHERE id = ?",
                            (json.dumps(live_meta, ensure_ascii=False), now_ms(), a["id"]))
                hist = self._history_rows(con, uid, u["seq"] + 1)
            urow, rows = hist[-1], hist[:-1]
            job = Job(uid, provider, model, effort, u["id"], a["id"], a["seq"])
            job.mode = "continue"
            job.prev_blocks = json.loads(a.get("content_json") or "[]")
            job.prev_meta = meta
            job.account, job.account_label = acc.ref, acc.label
            hidden = [{"type": "text", "text": CONTINUE_PROMPT.format(tail=partial[-600:])}]
            if provider != "cli":
                job.api_tail = [{"role": "assistant", "content": [{"type": "text", "text": partial}]},
                                {"role": "user", "content": hidden}]
                user_content = self.model_content(self._user_text(urow), urow["atts"])
            else:
                job.cli_resume = meta["session_id"]
                a_done = {**a, "meta_json": json.dumps({**meta, "status": "stopped"})}
                a_done["atts"] = []
                rows = hist + [a_done]          # إن ضاعت الجلسة: جلسة جديدة بتاريخ يشمل الرد الجزئي
                user_content = hidden
            self.jobs[uid] = job
        job.emit({"type": "start", "conversation": uid, "user_message_id": u["id"], "assistant_message_id": a["id"],
                  "provider": provider, "account": acc.ref, "account_label": acc.label, "model": model, "effort": effort, "tools": tools, "mode": "continue", **_ws_ev(ws)})
        return self._launch(job, conv, ctx, rows, user_content, tools, st, ws)

    def _guard(self, job: Job, target, args) -> None:
        try:
            tried: set = set()
            while True:
                target(*args)
                tried.add(job.account)
                if not self._switch_account(job, tried):
                    break
        except Exception as e:      # noqa: BLE001 — أي خطأ يُعرض في الواجهة ويُحفظ ما وصل
            job.error = job.error or f"{type(e).__name__}: {e}"
        finally:
            try:
                self._finish(job)
            finally:
                job.done = True
                job.finished_at = time.time()

    def _switch_account(self, job: Job, tried: set) -> bool:
        """بلغ الحساب حدّه قبل أن يُخرج شيئاً ⇒ حساب بديل للموديل نفسه إن فعّل المالك التبديل ووُجد. True: أعد الدور."""
        if job.error_kind not in SWITCHABLE or job.cancel:
            return False
        try:
            acc = self.registry.get(job.account)
            self.router.note_failure(acc, job.model, job.error_kind, job.retry_after)
            # رسالة الحد من claude قد تصل أيضاً كتلةَ نص مطابقة للخطأ؛ أي محتوى آخر ⇒ بدأ الرد فعلاً ولا يُعاد
            said = "".join(b.get("text") or "" for b in job.blocks if b.get("type") == "text").strip()
            began = job.tool_calls or any(b.get("type") != "text" for b in job.blocks) or said not in ("", (job.error or "").strip())
            if began or job.mode == "continue" or not self.settings()["auto_fallback"]:
                return False
            alt = self.router.alternative(acc, job.model, tried)
        except ProviderError:
            return False
        if alt is None:
            return False
        msg = f"بلغ «{acc.label}» حدّه؛ أُعيد الطلب بحساب «{alt.label}»"
        job.reset_reply()
        job.warnings.append(msg)
        job.account, job.account_label = alt.ref, alt.label
        with self.arc.db() as con:
            con.execute("UPDATE conversations SET account = ? WHERE uuid = ?", (alt.ref, job.conv))
        job.emit({"type": "account", "account": alt.ref, "account_label": alt.label, "message": msg})
        return True

    def stop(self, uid: str) -> dict:
        j = self.jobs.get(uid)
        if j is None or j.done:
            return {"stopped": False}
        j.cancel = True
        for a in list(j.approvals.values()):        # موافقة معلّقة ⇒ تُلغى فوراً
            a["event"].set()
        if j.proc is not None and j.proc.poll() is None:
            # claude وكل أحفاده: Claude Code يشغّل أوامر Bash في جلسات ومجموعات عمليات مستقلة، فـ killpg وحده يتركها يتيمة
            j.kill_known = kill_tree(j.proc, signal.SIGTERM, j.kill_known)

            def hard_kill(p=j.proc, job=j):
                time.sleep(5)
                job.kill_known = kill_tree(p, signal.SIGKILL, job.kill_known)
            threading.Thread(target=hard_kill, daemon=True).start()
        if j.stream is not None:
            try:
                j.stream.close()
            except Exception:       # noqa: BLE001
                pass
        deadline = time.time() + 8          # الرد الجزئي يُحفظ في _finish؛ ننتظره حتى تعود الواجهة جاهزة فوراً
        while not j.done and time.time() < deadline:
            time.sleep(0.05)
        return {"stopped": True, "done": j.done}

    def _cli_cwd(self, job: Job) -> str:
        """مجلد عمل claude: المجلد المختار (مترجماً إلى مسار WSL) إن وُجد، وإلا المجلد المحايد. الاستئناف يبقى في مجلد جلسته."""
        pm = job.prev_meta or {}
        if job.cli_resume and job.mode == "continue":
            if "cwd" not in pm:                 # رد من قبل الترقية: جلسته في المجلد المحايد
                return str(self.cwd)
            if pm.get("cwd") and os.path.isdir(pm["cwd"]):
                return pm["cwd"]
        local = os.path.realpath(ptools.local_path(job.tools_root)) if job.tools_root else ""
        return local if local and os.path.isdir(local) else str(self.cwd)

    @staticmethod
    def _settings_allow_warnings(cwd: str, config_dir: str = "") -> list:
        """قواعد سماح في ملفات إعدادات Claude Code تتجاوز موافقة Claude Hub (تُنفَّذ دون أن تصله)."""
        out = []
        home = Path(config_dir or os.path.expanduser("~/.claude"))
        files = [home / "settings.json", home / "settings.local.json",
                 Path(cwd) / ".claude" / "settings.json", Path(cwd) / ".claude" / "settings.local.json"]
        for f in files:
            try:
                allow = ((json.loads(f.read_text(encoding="utf-8")) or {}).get("permissions") or {}).get("allow") or []
            except (OSError, ValueError, AttributeError):
                continue
            risky = [str(r) for r in allow if re.match(r"^(Bash|Edit|Write|NotebookEdit|MultiEdit)\b", str(r))]
            if risky:
                out.append(f"{f}: " + "، ".join(risky[:6]) + (" …" if len(risky) > 6 else ""))
        return out

    def cli_argv(self, job: Job, sid: str, resume: bool, ctx_file: Path, files_dir: Optional[str]) -> list:
        """سطر أوامر claude لمستوى الصلاحية: off بلا أدوات · read أدوات القراءة · ask/auto كاملة بموافقة عبر stdio."""
        argv = [self.claude_bin(), "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--include-partial-messages", "--verbose", "--model", job.model, "--effort", job.effort,
                "--append-system-prompt-file", str(ctx_file), "--strict-mcp-config"]
        argv += ["--resume", sid] if resume else ["--session-id", sid]
        perm = job.perm if job.tools else "off"
        if perm == "read":
            argv += ["--tools", ",".join(READ_TOOLS), "--allowed-tools", ",".join(READ_TOOLS)]
        elif perm in ("ask", "auto"):
            argv += ["--tools", ",".join(EXEC_TOOLS), "--allowed-tools", ",".join(EXEC_ALLOWED),
                     "--permission-mode", "default", "--permission-prompt-tool", "stdio",
                     "--settings", json.dumps(CLI_EXEC_SETTINGS, ensure_ascii=False)]
        else:
            argv += ["--tools", ""]
        if perm != "off" and files_dir and Path(files_dir).is_dir():
            argv += ["--add-dir", files_dir]
        return argv

    # ── CLI ──────────────────────────────────────────────────────────────────────────────────────────
    def _run_cli(self, job: Job, conv, ctx: dict, rows: list, user_content: list, tools: bool, st: dict) -> None:
        self.ctx_dir.mkdir(parents=True, exist_ok=True)
        self.cwd.mkdir(parents=True, exist_ok=True)
        cwd = self._cli_cwd(job)
        job.cli_cwd = cwd
        exec_mode = tools and job.perm in ("ask", "auto")
        sid, synced = conv["cli_session_id"], conv["cli_synced_seq"]
        tr_file = lambda s: self.ctx_dir / f"{conv['uuid']}-{s}.transcript.md"
        resume = bool(sid) and all(r["seq"] <= (synced or -1) for r in rows) and tr_file(sid).is_file()
        sess_cwd = (conv["cli_cwd"] if "cli_cwd" in conv.keys() else None) or str(self.cwd)
        if resume and sess_cwd != cwd:          # جلسات claude محفوظة حسب المجلد: مجلد آخر ⇒ جلسة جديدة بتاريخ المحادثة
            resume = False
            job.emit({"type": "status", "text": "تغيّر مجلد العمل؛ تُبدأ جلسة CLI جديدة بتاريخ المحادثة"})
        sess_acc = (conv["cli_account"] if "cli_account" in conv.keys() else None) or CLI_DEFAULT
        if resume and sess_acc != job.account:      # جلسات كل حساب داخل مجلده وحده: لا --resume بين حسابين
            resume = False
            job.emit({"type": "status", "text": "تغيّر الحساب؛ تُبدأ جلسة CLI جديدة بتاريخ المحادثة"})
        if job.cli_new:
            resume = False
        if job.cli_resume:
            sid, resume = job.cli_resume, True
            if not tr_file(sid).is_file():
                _atomic_write(tr_file(sid), "")
        if not resume:
            # رسائل سابقة لم ترها الجلسة الجديدة (محادثة مستوردة، أو ردود عبر API): لقطة ثابتة تُلحق بالسياق في كل أدوار الجلسة
            sid = str(uuid.uuid4())
            tr = ("<previous_conversation>\nهذه رسائل سابقة من المحادثة نفسها (قبل هذه الجلسة). أكمل منها ولا تكررها.\n"
                  + self.transcript(rows, int(st["history_budget"])) + "\n</previous_conversation>\n") if rows else ""
            _atomic_write(tr_file(sid), tr)
        ctx_file = self.ctx_dir / f"{conv['uuid']}.md"           # السياق الحالي (يتبع «تحديث السياق») + لقطة الجلسة
        tr = tr_file(sid).read_text(encoding="utf-8")
        _atomic_write(ctx_file, ctx["text"] + ("\n\n" + tr if tr else ""))
        argv = self.cli_argv(job, sid, resume, ctx_file, ctx.get("files_dir"))
        if exec_mode:
            job.cli_tools = ptools.ProjectTools(cwd)
            warn = self._settings_allow_warnings(cwd, self._cli_config_dir(job.account))
            if warn:
                msg = "⚠️ قواعد سماح في إعدادات Claude Code تُنفَّذ دون المرور على Claude Hub: " + " · ".join(warn)
                job.warnings.append(msg)
                job.emit({"type": "warning", "message": msg})
        job.session_id = sid
        job.emit({"type": "status", "text": ("استئناف جلسة CLI" if resume else "جلسة CLI جديدة"), "session_id": sid, "cwd": cwd})
        proc = subprocess.Popen(argv, cwd=cwd, env=self.cli_env(job.account), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True, close_fds=True)
        job.proc = proc
        err_tail: list = []
        alive = threading.Event()               # أول سطر من claude

        def read_err():
            with proc.stderr:
                for line in proc.stderr:
                    err_tail.append(line.decode("utf-8", "replace"))
                    del err_tail[:-40]
        threading.Thread(target=read_err, daemon=True).start()

        def watchdog():
            if not alive.wait(self.cli_start_timeout) and proc.poll() is None and not job.cancel:
                job.error = (f"claude لم يُخرج شيئاً خلال {self.cli_start_timeout} ثانية فأُوقف"
                             + (" (قد تكون نسخة claude المثبتة غيّرت بروتوكول الموافقة ‎--permission-prompt-tool stdio‎؛ "
                                "جرّب «قراءة فقط» أو حدّث claude)" if exec_mode else ""))
                kill_tree(proc, signal.SIGKILL)
        threading.Thread(target=watchdog, daemon=True).start()
        try:
            proc.stdin.write((json.dumps({"type": "user", "message": {"role": "user", "content": user_content}},
                                         ensure_ascii=False) + "\n").encode("utf-8"))
            if exec_mode:                   # يبقى stdin مفتوحاً لردود الموافقة حتى النتيجة
                proc.stdin.flush()
            else:
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        result = None
        for raw in proc.stdout:
            alive.set()
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            t = d.get("type")
            if t == "stream_event":
                job.saw_stream = True
                ev = d.get("event") or {}
                et = ev.get("type")
                if et == "message_start":
                    job.on_message_start((ev.get("message") or {}).get("model"))
                elif et == "content_block_start":
                    job.on_block_start(ev.get("index", 0), ev.get("content_block") or {})
                elif et == "content_block_delta":
                    job.on_delta(ev.get("index", 0), ev.get("delta") or {})
                elif et == "content_block_stop":
                    gi = job.index_map.get((job.api_msg, ev.get("index", 0)))
                    job.on_block_stop(ev.get("index", 0))
                    if gi is not None and job.tools:
                        self._cli_tool_start(job, job.blocks[gi])
                elif et == "message_delta":
                    job.stop_reason = (ev.get("delta") or {}).get("stop_reason") or job.stop_reason
            elif t == "assistant" and not job.saw_stream:       # CLI بلا أحداث جزئية: الكتل كاملة
                msg = d.get("message") or {}
                job.on_message_start(msg.get("model"))
                for i, b in enumerate(msg.get("content") or []):
                    job.on_block_start(i, b)
                    if b.get("type") == "text":
                        job.on_delta(i, {"type": "text_delta", "text": b.get("text") or ""})
                    elif b.get("type") == "thinking":
                        job.on_delta(i, {"type": "thinking_delta", "thinking": b.get("thinking") or ""})
                        job.blocks[-1]["signature"] = b.get("signature")
                    elif b.get("type") == "tool_use":
                        job.blocks[-1]["input"] = b.get("input") or {}
                    job.on_block_stop(i)
                    if b.get("type") == "tool_use" and job.tools:
                        self._cli_tool_start(job, job.blocks[-1])
            elif t == "user":
                for item in (d.get("message") or {}).get("content") or []:
                    if isinstance(item, dict) and item.get("type") == "tool_result":
                        job.on_tool_result(item)
                        self._cli_tool_end(job, item)
            elif t == "control_request":
                self._cli_control(job, proc, d)
            elif t == "result":
                result = d
                if exec_mode:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
            elif t == "rate_limit_event" and isinstance(d.get("rate_limit_info"), dict):
                self._save_rate_limit({"info": d["rate_limit_info"], "model": job.model}, job.account)
            elif t == "system" and d.get("subtype") == "init" and d.get("session_id"):
                job.session_id = d["session_id"]
                job.emit({"type": "status", "text": "جلسة CLI جاهزة", "session_id": job.session_id})
        alive.set()
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=CLI_EXIT_GRACE_S)
        except subprocess.TimeoutExpired:
            job.kill_known = kill_tree(proc, signal.SIGKILL, job.kill_known)
            proc.wait()
        proc.stdout.close()
        if result is not None:
            job.usage = result.get("usage") or {}
            job.cost = result.get("total_cost_usd")
            job.stop_reason = result.get("stop_reason") or job.stop_reason
            if result.get("is_error") and not job.cancel:
                job.error = str(result.get("result") or result.get("subtype") or "خطأ من Claude CLI")
                if result.get("api_error_status") == 429 or re.search(r"hit your .{0,40}limit", job.error, re.I):
                    self._save_rate_limit({"limit_error": job.error, "model": job.model}, job.account)
                    job.error_kind = "rate_limit"
        elif not job.cancel and not job.error:
            tail = "".join(err_tail).strip()[-1500:]
            job.error = tail or f"claude انتهى بالرمز {proc.returncode} بلا نتيجة"
            if exec_mode and re.search(r"permission-prompt-tool|unknown option|permission-mode|invalid.{0,20}(option|argument)",
                                       tail, re.I):
                job.error = ("نسخة claude المثبتة رفضت أعلام وضع التنفيذ (‎--permission-prompt-tool stdio‎ / ‎--permission-mode‎)، "
                             "فلم يبدأ الرد. اختر «قراءة فقط» مؤقتاً، أو حدّث claude ثم أعد المحاولة.\n" + tail)
        if resume and job.error and not job.blocks and re.search(r"No conversation found|session[^\n]{0,40}not found", job.error, re.I):
            # جلسة مفقودة (حُذفت ملفات ~/.claude، أو المجلد تغيّر): جلسة جديدة بالتاريخ المحقون، مرة واحدة
            job.error = None
            with self.arc.db() as con:
                con.execute("UPDATE conversations SET cli_session_id = NULL WHERE uuid = ?", (conv["uuid"],))
                conv = self._conv(con, conv["uuid"])
            job.emit({"type": "status", "text": "الجلسة السابقة غير موجودة؛ تُبدأ جلسة جديدة بتاريخ المحادثة"})
            job.cli_resume, job.cli_new = None, True
            return self._run_cli(job, conv, ctx, rows, user_content, tools, st)

    # ── CLI: شارات الأدوات وطلبات الإذن ────────────────────────────────────────────────────────────────
    def _cli_tool_start(self, job: Job, b: dict) -> None:
        if b.get("type") != "tool_use" or not b.get("id") or b["id"] in job.cli_calls:
            return
        name, inp = b.get("name"), b.get("input") or {}
        root_local = job.cli_tools.root if job.cli_tools else job.cli_cwd
        s = {"id": b["id"], "name": name, "target": _cli_target(name, inp, root_local), "ok": True, "info": ""}
        if name == "Bash":
            s.update(command=str(inp.get("command") or "")[:4000], env="wsl", cwd=job.cli_cwd)
        job.cli_calls[b["id"]] = s
        job.cli_open.add(b["id"])
        job.tool_calls.append(s)
        job.emit({"type": "tool_start", "id": b["id"], "name": name, "target": s["target"]})

    def _cli_tool_end(self, job: Job, item: dict) -> None:
        tid = item.get("tool_use_id")
        s = job.cli_calls.get(tid)
        if s is None:
            return
        job.cli_open.discard(tid)
        err = bool(item.get("is_error"))
        s["ok"] = not err and s.get("approval") not in ("rejected", "timeout", "cancelled")
        if err and not s.get("info"):
            first = am._result_text(item.get("content")).strip().splitlines()
            s["info"] = (first[0] if first else "خطأ")[:300]
        job.emit({"type": "tool_end", **s})

    def _cli_plan(self, job: Job, name: str, inp: dict) -> tuple:
        """طلب إذن من claude ⇒ (خطة للعرض/الموافقة، سبب الرفض أو None). نفس قواعد أدوات API: الجذر والملفات الحساسة و ‎.git/‎
        والأوامر التخريبية (رفض) و git push أو ذكر ملف حساس (موافقة يدوية حتى في auto)."""
        tools = job.cli_tools
        inp = inp if isinstance(inp, dict) else {}
        if name in EDIT_TOOLS:
            path = inp.get("file_path") or inp.get("notebook_path")
            try:
                real, rel = tools.resolve_write(path)
            except ptools.ToolError as e:
                return None, f"{e} (رفضه Claude Hub)"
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
        target = _cli_target(name, inp)
        if name in ("Read", "Grep", "Glob"):          # داخل المجلد لا يسأل claude أصلاً ⇒ هذا خارج الجذر
            if job.perm == "auto":
                return None, f"القراءة خارج مجلد المشروع ({target}) غير مسموحة في الوضع التلقائي (Claude Hub)."
            return {"name": name, "target": target, "command": f"{name} {target}", "env": "wsl", "cwd": job.cli_cwd,
                    "escalate": "قراءة خارج مجلد المشروع", "info": ""}, None
        if name in EXEC_ALLOWED:
            return {"name": name, "target": target, "escalate": None, "info": ""}, None
        return {"name": name, "target": target, "command": f"{name} {json.dumps(inp, ensure_ascii=False)[:500]}", "env": "wsl",
                "cwd": job.cli_cwd, "escalate": f"أداة غير معتادة ({name})", "info": ""}, None

    def _cli_permission(self, job: Job, req: dict) -> dict:
        """can_use_tool ⇒ {"behavior": "allow", "updatedInput"} أو {"behavior": "deny", "message"}."""
        name, inp, tid = req.get("tool_name") or "", req.get("input") or {}, req.get("tool_use_id")
        s = job.cli_calls.get(tid) or {}
        if job.perm not in ("ask", "auto") or job.cli_tools is None:
            return {"behavior": "deny", "message": f"الأداة {name} غير متاحة في مستوى الصلاحية الحالي ({job.perm})"}
        plan, deny = self._cli_plan(job, name, inp)
        if deny:
            s.update(ok=False, info=deny[:300])
            return {"behavior": "deny", "message": deny}
        s.update({k: v for k, v in (("diff", plan.get("diff")), ("info", plan.get("info"))) if v})
        if plan.get("command") and name != "Bash":
            s.setdefault("command", plan["command"])
        if job.perm == "ask" or plan.get("escalate"):
            if s:
                job.emit({"type": "tool_start", **s, "pending": True})
            decision = self._await_approval(job, tid, plan)
            s["approval"] = decision
            if decision == "rejected":
                s.update(ok=False, info="رفضه المالك")
                return {"behavior": "deny", "message": APPROVAL_REJECTED}
            if decision == "timeout":
                s.update(ok=False, info="انتهت مهلة الموافقة")
                return {"behavior": "deny", "message": APPROVAL_TIMEOUT_MSG.format(m=APPROVAL_TIMEOUT_S // 60)}
            if decision != "approved":
                s.update(ok=False, info="أُلغي بالإيقاف")
                return {"behavior": "deny", "message": "أُوقف التوليد قبل الموافقة؛ لم يُنفَّذ الإجراء", "interrupt": True}
        else:
            s["approval"] = "auto"
        return {"behavior": "allow", "updatedInput": inp}

    def _cli_control(self, job: Job, proc, d: dict) -> None:
        """طلب تحكم من claude: الإذن يُجاب، وغيره يُرفض صراحة (لا انتظار صامت)."""
        rid, req = d.get("request_id"), d.get("request") or {}
        if req.get("subtype") == "can_use_tool":
            try:
                out = {"type": "control_response", "response": {"subtype": "success", "request_id": rid,
                                                                "response": self._cli_permission(job, req)}}
            except Exception as e:       # noqa: BLE001 — خطأ في الفحص ⇒ رفض لا تعليق
                out = {"type": "control_response", "response": {"subtype": "success", "request_id": rid, "response": {
                    "behavior": "deny", "message": f"تعذّر فحص الطلب في Claude Hub: {type(e).__name__}: {e}"}}}
        else:
            out = {"type": "control_response", "response": {"subtype": "error", "request_id": rid,
                                                            "error": f"غير مدعوم في Claude Hub: {req.get('subtype')}"}}
        try:
            proc.stdin.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass

    # ── API ──────────────────────────────────────────────────────────────────────────────────────────
    def _client_for(self, job: Job):
        """عميل anthropic لحساب الدور: المفتاح الأساسي، أو مفتاح حساب Anthropic إضافي."""
        if job.account in ("", LEGACY_API):
            return self._client()
        import anthropic
        acc = self.registry.get(job.account)
        return anthropic, anthropic.Anthropic(api_key=self.registry.key(acc), base_url=acc.base_url, max_retries=2)

    def _client(self):
        try:
            import anthropic
        except ImportError:
            raise ArchiveError("حزمة anthropic غير مثبتة في .venv (uv pip install --python .venv/bin/python anthropic)", 409)
        key = self.api_key()
        if not key:
            raise ArchiveError("لا مفتاح API محفوظ", 409)
        return anthropic, anthropic.Anthropic(api_key=key, max_retries=2)

    def _run_api(self, job: Job, ctx: dict, rows: list, user_content: list, st: dict) -> None:
        """دور API: طلب مبثوث، وإن انتهى بـ tool_use تُنفَّذ أدوات القراءة محلياً ويُتابَع حتى الرد النهائي.
        كتل كل جولة تُعاد كما هي (التفكير بتوقيعه)، والاستهلاك يُجمع من كل الجولات."""
        anthropic, client = self._client_for(job)
        model = MODEL_ALIASES.get(job.model, job.model)
        defs = ptools.tool_defs_cached(job.perm) if job.tools else []
        system = [{"type": "text", "text": ctx["text"], "cache_control": {"type": "ephemeral"}}]
        kw = dict(model=model, max_tokens=API_MAX_TOKENS, system=system,
                  thinking={"type": "adaptive", "display": "summarized"}, output_config={"effort": job.effort},
                  cache_control={"type": "ephemeral"})
        tools = None
        if job.tools:
            tools, note = self._project_tools(job, st)
            kw["tools"] = defs
            system.append({"type": "text", "text": note})
        head = prefix_head(system, kw.get("tools"))     # system وtools نهائيان قبل بناء التاريخ
        messages = self.api_messages(rows, int(st["history_budget"]), tool_names=[d["name"] for d in defs], head=head) + \
            [{"role": "user", "content": user_content}] + job.api_tail
        n_prefix = len(messages)            # ما سبق هذا الرد (التاريخ + رسالة المستخدم): بصمته تُحفظ مع الرد
        job.prefix_hash = prefix_hash(head, messages)
        max_rounds = int(st.get("api_tools_max_rounds") or 15)
        prices = self.prices()
        raw_all: list = []
        total: dict = {}
        cost = 0.0
        part: Optional[dict] = None         # استهلاك الجولة الجارية من أحداث البث (يُحسب حتى لو أُوقفت)
        try:
            while True:
                part = {}
                try:
                    final = self._api_round(anthropic, client, job, model, dict(kw, messages=messages), part)
                except Exception as e:      # noqa: BLE001 — شبكة أمان لخطأ توقيع التفكير فقط؛ غيره يمر كما هو
                    if job.binding_retry or job.cancel or not is_thinking_signature_error(e):
                        raise
                    # 400 «Invalid signature in thinking block»: تُجرَّد كل كتل التفكير مما سبق رسالة المستخدم
                    # (حذف كل التفكير السابق صالح للتوقيع؛ تفكير جولات هذا الدور يبقى) ويُعاد الطلب مرة واحدة
                    job.binding_retry = True
                    prev = strip_thinking(messages[:n_prefix])
                    messages = prev + messages[n_prefix:]
                    n_prefix = len(prev)
                    job.prefix_hash = prefix_hash(head, prev)
                    continue
                usage = final.usage.model_dump(mode="json", exclude_none=True) if final is not None and final.usage else part
                part = None
                _add_usage(total, usage)
                cost += message_cost(usage, (final.model if final is not None else None) or job.real_model or model, prices) or 0.0
                if final is None:           # أُوقف أو انقطع في منتصف الجولة
                    break
                raw = [b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in final.content]
                raw_all.extend(raw)
                job.stop_reason, job.real_model = final.stop_reason, final.model
                if final.stop_reason == "refusal":
                    det = getattr(final, "stop_details", None)
                    job.error = "رفض النموذج الإكمال" + (f" ({getattr(det, 'category', None)})" if det else "")
                if final.stop_reason != "tool_use" or tools is None or job.cancel:
                    if not job.cancel:
                        job.raw_final = raw_all
                    break
                if job.tool_limit:          # طلب السقف الأخير طلب أدوات رغم tool_choice=none: لا حلقة لا نهائية
                    job.error = f"بلغ سقف {max_rounds} جولة أدوات ولم يصل رد نهائي"
                    break
                calls = [b for b in raw if b.get("type") == "tool_use"]
                results, limit = self._exec_tool_calls(job, tools, calls, max_rounds)
                if job.cancel:
                    break
                raw_all.extend(results)
                messages = messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": results}]
                if limit:
                    job.tool_limit = True
                    kw["tool_choice"] = {"type": "none"}
                    job.emit({"type": "status", "text": f"⚠️ بلغ سقف {max_rounds} جولة أدوات؛ طلب أخير بلا أدوات"})
                else:
                    job.rounds += 1
                    job.emit({"type": "status", "text": f"جولة أدوات {job.rounds}/{max_rounds}"})
        except anthropic.AuthenticationError:
            job.error = "مفتاح API غير صالح"
        except anthropic.RateLimitError as e:
            job.error = f"تجاوز حد الاستخدام: {e.message}"
            job.error_kind = "rate_limit"
        except anthropic.APIStatusError as e:
            job.error = f"خطأ API ({e.status_code}): {e.message}"
            job.error_kind = "overloaded" if e.status_code >= 500 else None
        except anthropic.APIConnectionError:
            if not job.cancel:
                job.error = "تعذّر الاتصال بـ API"
        except Exception as e:      # noqa: BLE001 — إغلاق البث عند «إيقاف» يرمي من داخل التكرار
            if not job.cancel:
                raise
        finally:
            if part:
                _add_usage(total, part)
                cost += message_cost(part, job.real_model or model, prices) or 0.0
            if total:
                total["rounds"] = job.rounds + (1 if job.tool_limit else 0) + 1
            job.usage = total
            job.cost = round(cost, 6) if total else None

    # ── OpenAI-compat و Gemini ───────────────────────────────────────────────────────────────────────
    def _run_adapter(self, job: Job, ctx: dict, rows: list, user_content: list, st: dict) -> None:
        """دور عبر محوّل من providers/: السياق والتاريخ والأدوات والموافقات نفسها، والبث إلى أحداث Job نفسها."""
        acc = self.registry.get(job.account)
        system, tools, defs = ctx["text"], None, []
        if job.tools:
            tools, note = self._project_tools(job, st)
            defs = ptools.tool_defs(job.perm)
            system += "\n\n" + note

        def replay(meta: dict) -> Optional[str]:
            if meta.get("provider") != job.provider:
                return None
            return "full" if (meta.get("account"), meta.get("model")) == (job.account, job.model) else "plain"
        messages = self.api_messages(rows, int(st["history_budget"]), tool_names=[d["name"] for d in defs], replay=replay) + \
            [{"role": "user", "content": user_content}] + job.api_tail
        max_rounds, prices = int(st.get("api_tools_max_rounds") or 15), self.prices()

        def price(usage: dict, model: Optional[str]) -> Optional[float]:       # السعر باسم الموديل المختار، وإلا بالاسم الذي أعاده المزوّد
            c = message_cost(usage, job.model, prices)
            return c if c is not None else message_cost(usage, model, prices)
        agent.run_turn(job, self.registry.adapter(acc),
                       TurnRequest(model=job.model, system=system, messages=messages, tools=defs, effort=job.effort),
                       lambda calls: self._exec_tool_calls(job, tools, calls, max_rounds), max_rounds, price)

    # ── تنفيذ الأدوات: المسار الوحيد لكل مزوّدي HTTP ──────────────────────────────────────────────────────
    @staticmethod
    def _project_tools(job: Job, st: dict) -> tuple:
        """⇒ (ProjectTools للجذر المختار، تعليمة النظام التي تصف الأدوات والصلاحية)."""
        root = job.tools_root or st["api_tools_root"]
        tools = ptools.ProjectTools(root, cancel=lambda: job.cancel, env=job.env, cmd_timeout=st["api_cmd_timeout"])
        if job.perm in ("ask", "auto"):
            return tools, TOOLS_NOTE_WRITE.format(root=root, env=ptools.ENV_LABELS[job.env], mode=TOOLS_MODE[job.perm])
        return tools, TOOLS_NOTE.format(root=root)

    def _exec_tool_calls(self, job: Job, tools, calls: list, max_rounds: int) -> tuple:
        """ينفّذ استدعاءات جولة واحدة بالترتيب (الكتابة والأوامر عبر _run_write_tool وموافقتها) ⇒ (نتائجها، بلغ السقف؟)."""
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
            else:
                try:
                    if name in ptools.WRITE_TOOLS:
                        out, err, summary = self._run_write_tool(job, tools, b)
                    else:
                        job.emit({"type": "tool_start", "id": b.get("id"), "name": name, "target": _tool_target(name, inp)})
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

    def _run_write_tool(self, job: Job, tools, b: dict) -> tuple:
        """write_file / edit_file / run_command: فحص ومعاينة، ثم موافقة المالك (ask، أو تصعيد في auto)، ثم التنفيذ."""
        name, inp, tid = b.get("name"), b.get("input") or {}, b.get("id")
        summary = {"name": name, "target": _tool_target(name, inp), "ok": True, "info": ""}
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
        if job.perm == "ask" or plan.get("escalate"):
            decision = self._await_approval(job, tid, plan)
            summary["approval"] = decision
            if decision == "rejected":
                return end(APPROVAL_REJECTED, True, "رفضه المالك")
            if decision == "timeout":
                return end(APPROVAL_TIMEOUT_MSG.format(m=APPROVAL_TIMEOUT_S // 60), True, "انتهت مهلة الموافقة")
            if decision != "approved":
                return end("أُوقف التوليد قبل الموافقة؛ لم يُنفَّذ الإجراء", True, "أُلغي بالإيقاف")
        else:
            summary["approval"] = "auto"
        try:
            out, err, info = tools.apply(plan)
        except ptools.ToolError as e:
            return end(str(e), True, str(e))
        except OSError as e:
            return end(f"خطأ في الكتابة: {e.strerror or e}", True, e.strerror or str(e))
        return end(out, err, info)

    def _await_approval(self, job: Job, tool_use_id: Optional[str], plan: dict) -> str:
        """يوقف الحلقة حتى يقرر المالك ⇒ approved | rejected | timeout | cancelled."""
        aid = uuid.uuid4().hex[:16]
        slot = {"event": threading.Event(), "decision": None}
        job.approvals[aid] = slot
        deadline = time.time() + APPROVAL_TIMEOUT_S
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

    def approve_tool(self, uid: str, body: dict) -> dict:
        j = self.jobs.get(uid)
        if j is None or j.done:
            raise ArchiveError("لا توليد جارٍ في هذه المحادثة", 404)
        d = (body or {}).get("decision")
        if d not in ("approve", "reject"):
            raise ArchiveError("decision: approve أو reject")
        slot = j.approvals.get(str((body or {}).get("approval_id") or ""))
        if slot is None or slot["decision"] is not None:
            raise ArchiveError("طلب الموافقة لم يعد قائماً (حُسم أو انتهت مهلته)", 409)
        slot["decision"] = "approved" if d == "approve" else "rejected"
        slot["event"].set()
        return {"ok": True, "decision": slot["decision"]}

    def _api_round(self, anthropic, client, job: Job, model: str, kw: dict, part: dict):
        """جولة واحدة مبثوثة ⇒ الرسالة النهائية، أو None عند الإيقاف. part يُملأ بالاستهلاك من أحداث البث."""
        if model in FALLBACK_MODELS:
            mgr = client.beta.messages.stream(betas=[FALLBACK_BETA], fallbacks="default", **kw)
        else:
            mgr = client.messages.stream(**kw)
        with mgr as s:
            job.stream = s
            if job.cancel:                  # أُوقف بين الجولات
                return None
            for ev in s:
                if job.cancel:
                    break
                et = getattr(ev, "type", "")
                if et == "message_start":
                    job.on_message_start(getattr(ev.message, "model", None))
                    u = getattr(ev.message, "usage", None)
                    if u is not None:
                        part.update({k: v for k, v in u.model_dump(mode="json", exclude_none=True).items() if isinstance(v, int)})
                elif et == "content_block_start":
                    job.on_block_start(ev.index, ev.content_block.model_dump(mode="json", by_alias=True, exclude_none=True))
                elif et == "content_block_delta":
                    job.on_delta(ev.index, ev.delta.model_dump(mode="json", exclude_none=True))
                elif et == "content_block_stop":
                    job.on_block_stop(ev.index)
                elif et == "message_delta":
                    u = getattr(ev, "usage", None)
                    out = getattr(u, "output_tokens", None) if u is not None else None
                    if isinstance(out, int):
                        part["output_tokens"] = out
            if job.cancel:
                return None
            return s.get_final_message()

    # ── الحفظ النهائي ────────────────────────────────────────────────────────────────────────────────
    def _finish(self, job: Job) -> None:
        for tid in list(job.cli_open):          # أداة CLI بدأت ولم تصل نتيجتها (إيقاف/خطأ)
            s = job.cli_calls.get(tid)
            if s is not None and s.get("ok") is not False:
                s.update(ok=False, info=s.get("info") or ("أُوقف قبل اكتمالها" if job.cancel else "لم تكتمل"))
        job.cli_open.clear()
        if job.raw_final is not None:
            blocks = job.raw_final
        else:          # جزئي (إيقاف/خطأ): نص وتفكير وأدوات بلا تواقيع تُعاد إلى API
            blocks = [{k: v for k, v in b.items() if k != "signature"} if job.provider != "cli" else b for b in job.blocks]
        status = "stopped" if job.cancel else ("error" if job.error else "done")
        if job.provider != "cli" and job.raw_final is None and status == "done":
            status = "error"
        if job.provider == "api" and job.usage and job.cost is None:
            job.cost = message_cost(job.usage, job.real_model or job.model, self.prices())
        usage, cost, tool_calls = job.usage or None, job.cost, list(job.tool_calls)
        duration = round(time.time() - job.started, 1)
        extra: dict = {}
        if job.mode == "continue":
            pm = job.prev_meta or {}
            if job.error and not any(b.get("type") == "text" and b.get("text") for b in blocks):
                status = "error"
            blocks = merge_continuation(job.prev_blocks, blocks)
            usage = dict(pm.get("usage") or {})
            _add_usage(usage, job.usage)
            usage = usage or None
            if pm.get("cost_usd") is not None or cost is not None:
                cost = round((pm.get("cost_usd") or 0) + (cost or 0), 6)
            tool_calls = list(pm.get("tool_calls") or []) + tool_calls
            duration = round((pm.get("duration_s") or 0) + duration, 1)
            extra = {"continued": (pm.get("continued") or 0) + 1}
        shown = am.display_blocks(blocks)
        text = am.blocks_markdown(shown, tools=False)
        meta = {"origin": "hub", "provider": job.provider, "account": job.account, "account_label": job.account_label, "model": job.model, "real_model": job.real_model, "effort": job.effort,
                "status": status, "usage": usage, "cost_usd": cost, "stop_reason": job.stop_reason,
                "error": job.error, "session_id": job.session_id if job.provider == "cli" else None,
                "duration_s": duration, "tools": job.tools, **extra}
        if job.provider != "cli" and job.tools:
            meta.update(tools_root=job.tools_root, permission=job.perm, env=job.env)
        if job.provider == "cli":           # الاستئناف يعود إلى المجلد والصلاحية نفسيهما (--resume مرتبط بالمجلد)
            meta.update(tools_root=job.tools_root, permission=job.perm, env="wsl", cwd=job.cli_cwd)
        if job.warnings:
            meta["warnings"] = job.warnings
        if job.provider == "api" and job.prefix_hash and job.mode != "continue":
            meta["prefix_hash"] = job.prefix_hash
        if job.binding_retry:
            meta["thinking_stripped"] = True
        if tool_calls:
            meta["tool_calls"] = tool_calls
        if job.tool_limit:
            meta["tool_limit"] = True
        now = now_ms()
        with self.arc.db() as con:
            con.execute("UPDATE messages SET text = ?, content_json = ?, meta_json = ?, updated_at = ? WHERE id = ?",
                        (text, json.dumps(blocks, ensure_ascii=False), json.dumps(meta, ensure_ascii=False), now, job.asst_mid))
            con.execute("DELETE FROM messages_fts WHERE message_id = ?", (job.asst_mid,))
            if text.strip():
                con.execute("INSERT INTO messages_fts (text, message_id, conversation_uuid) VALUES (?, ?, ?)",
                            (normalize(text), job.asst_mid, job.conv))
            con.execute("UPDATE conversations SET updated_at = ? WHERE uuid = ?", (now, job.conv))
            if job.provider == "cli" and job.session_id and (job.blocks or status == "done"):
                con.execute("UPDATE conversations SET cli_session_id = ?, cli_synced_seq = ?, cli_cwd = ?, cli_account = ? WHERE uuid = ?",
                            (job.session_id, job.asst_seq, job.cli_cwd, job.account, job.conv))
            row = con.execute("SELECT id, sender, text, created_at, content_json, meta_json FROM messages WHERE id = ?",
                              (job.asst_mid,)).fetchone()
        if job.error:
            job.emit({"type": "error", "message": job.error})
        job.emit({"type": "done", "status": status, "message": format_message(dict(row))})

    # ── الذاكرة: قراءة وكتابة ومراجعات ───────────────────────────────────────────────────────────────
    def memory_overview(self) -> dict:
        with self.arc.db() as con:
            files = [dict(r) for r in con.execute(
                "SELECT m.path, m.project_uuid, m.updated_at, m.edited_at, LENGTH(m.content) AS chars, p.name AS project_name "
                "FROM memory_files m LEFT JOIN projects p ON p.uuid = m.project_uuid ORDER BY m.project_uuid IS NOT NULL, m.path")]
            projects = [dict(r) for r in con.execute(
                "SELECT p.uuid, p.name, LENGTH(pm.content) AS chars, pm.edited_at FROM projects p "
                "LEFT JOIN project_memories pm ON pm.project_uuid = p.uuid ORDER BY p.name")]
            pending = con.execute("SELECT COUNT(*) FROM memory_proposals WHERE status = 'pending'").fetchone()[0]
        gm = self.read_global()
        return {"global": {"path": str(self.global_memory), "chars": len(gm)}, "files": files, "projects": projects,
                "pending_proposals": pending}

    def get_memory(self, scope: str, key: str) -> dict:
        if scope == "global":
            return {"scope": scope, "key": GLOBAL_KEY, "content": self.read_global(), "path": str(self.global_memory)}
        with self.arc.db() as con:
            if scope == "file":
                row = con.execute("SELECT * FROM memory_files WHERE path = ?", (key,)).fetchone()
                if row is None:
                    raise ArchiveError("ملف الذاكرة غير موجود", 404)
                return {"scope": scope, "key": key, **dict(row)}
            if scope == "project":
                p = con.execute("SELECT name FROM projects WHERE uuid = ?", (key,)).fetchone()
                if p is None:
                    raise ArchiveError("المشروع غير موجود", 404)
                row = con.execute("SELECT * FROM project_memories WHERE project_uuid = ?", (key,)).fetchone()
                return {"scope": scope, "key": key, "project_name": p["name"], "content": row["content"] if row else "",
                        "edited_at": row["edited_at"] if row else None}
        raise ArchiveError("نطاق ذاكرة غير معروف")

    def write_memory(self, scope: str, key: str, content: str, source: str = "manual") -> dict:
        content = str(content if content is not None else "")
        if len(content.encode("utf-8")) > MAX_MEMORY_BYTES:
            raise ArchiveError("النص أكبر من 2 MB", 413)
        now = now_iso()
        with self.memory_lock, self.arc.db() as con:
            if scope == "global":
                old = self.read_global()
                if not con.execute("SELECT 1 FROM memory_revisions WHERE scope = 'global' AND key = ?", (GLOBAL_KEY,)).fetchone() and old:
                    add_memory_revision(con, "global", GLOBAL_KEY, old, "original")
                _atomic_write(self.global_memory, content)
                add_memory_revision(con, "global", GLOBAL_KEY, content, source)
                key = GLOBAL_KEY
            elif scope == "file":
                if not MEMORY_PATH_RE.match(key or "") or "/../" in key + "/" or "/./" in key:
                    raise ArchiveError("مسار ملف الذاكرة غير صالح (مثال: /areas/topic.md)")
                old = con.execute("SELECT content FROM memory_files WHERE path = ?", (key,)).fetchone()
                if old is not None and not con.execute("SELECT 1 FROM memory_revisions WHERE scope = 'file' AND key = ?", (key,)).fetchone():
                    add_memory_revision(con, "file", key, old[0], "original")
                m = am.MEMORY_PROJECT_RE.match(key)
                con.execute("INSERT INTO memory_files (path, content, updated_at, project_uuid, edited_at) VALUES (?, ?, ?, ?, ?) "
                            "ON CONFLICT (path) DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at, "
                            "edited_at = excluded.edited_at", (key, content, now, m.group(1) if m else None, now))
                add_memory_revision(con, "file", key, content, source)
            elif scope == "project":
                if con.execute("SELECT 1 FROM projects WHERE uuid = ?", (key,)).fetchone() is None:
                    raise ArchiveError("المشروع غير موجود", 404)
                old = con.execute("SELECT content FROM project_memories WHERE project_uuid = ?", (key,)).fetchone()
                if old is not None and not con.execute("SELECT 1 FROM memory_revisions WHERE scope = 'project' AND key = ?", (key,)).fetchone():
                    add_memory_revision(con, "project", key, old[0], "original")
                con.execute("INSERT INTO project_memories (project_uuid, content, edited_at) VALUES (?, ?, ?) "
                            "ON CONFLICT (project_uuid) DO UPDATE SET content = excluded.content, edited_at = excluded.edited_at",
                            (key, content, now))
                add_memory_revision(con, "project", key, content, source)
            else:
                raise ArchiveError("نطاق ذاكرة غير معروف")
        return {"ok": True, "scope": scope, "key": key, "saved_at": now, "chars": len(content)}

    def delete_memory_file(self, path: str) -> dict:
        with self.memory_lock, self.arc.db() as con:
            row = con.execute("SELECT content FROM memory_files WHERE path = ?", (path,)).fetchone()
            if row is None:
                raise ArchiveError("ملف الذاكرة غير موجود", 404)
            add_memory_revision(con, "file", path, row[0], "deleted", force=True)
            con.execute("DELETE FROM memory_files WHERE path = ?", (path,))
        return {"deleted": path}

    def revisions(self, scope: str, key: str) -> list:
        key = GLOBAL_KEY if scope == "global" else key
        with self.arc.db() as con:
            return [dict(r) for r in con.execute(
                "SELECT id, source, created_at, LENGTH(content) AS chars FROM memory_revisions WHERE scope = ? AND key = ? "
                "ORDER BY id DESC LIMIT 200", (scope, key))]

    def revision(self, rid: int) -> dict:
        with self.arc.db() as con:
            row = con.execute("SELECT * FROM memory_revisions WHERE id = ?", (rid,)).fetchone()
        if row is None:
            raise ArchiveError("المراجعة غير موجودة", 404)
        return dict(row)

    def restore_revision(self, rid: int) -> dict:
        r = self.revision(rid)
        return self.write_memory(r["scope"], r["key"], r["content"], f"restore:#{rid}")

    # ── الذاكرة: الاستخراج من محادثة ─────────────────────────────────────────────────────────────────
    def _ask_cli(self, prompt: str, model: str, account: str = "") -> str:
        exe = self.claude_bin()
        if not exe:
            raise ArchiveError("لم يُعثر على claude", 409)
        self.cwd.mkdir(parents=True, exist_ok=True)
        argv = [exe, "-p", "--output-format", "json", "--model", model, "--effort", "medium", "--tools", "",
                "--strict-mcp-config", "--no-session-persistence"]
        try:
            r = subprocess.run(argv, input=prompt.encode("utf-8"), capture_output=True, timeout=600, cwd=str(self.cwd),
                               env=self.cli_env(account), start_new_session=True)
        except subprocess.TimeoutExpired:
            raise ArchiveError("انتهت مهلة استخراج الذاكرة (10 دقائق)", 504)
        try:
            d = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise ArchiveError("claude لم يرجع JSON: " + r.stderr.decode("utf-8", "replace")[-500:], 502)
        if d.get("is_error"):
            raise ArchiveError("claude: " + str(d.get("result") or d.get("subtype")), 502)
        return str(d.get("result") or "")

    def _ask_api(self, prompt: str, model: str, client=None) -> str:
        anthropic, client = client or self._client()
        try:
            with client.messages.stream(model=MODEL_ALIASES.get(model, model), max_tokens=API_MAX_TOKENS,
                                        messages=[{"role": "user", "content": prompt}],
                                        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": MEMORY_SCHEMA}}) as s:
                final = s.get_final_message()
        except anthropic.APIStatusError as e:
            raise ArchiveError(f"خطأ API ({e.status_code}): {e.message}", 502)
        except anthropic.APIConnectionError:
            raise ArchiveError("تعذّر الاتصال بـ API", 502)
        return "".join(b.text for b in final.content if b.type == "text")

    @staticmethod
    def parse_json_object(text: str) -> dict:
        t = text.strip()
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
        try:
            return json.loads(t)
        except ValueError:
            a, b = t.find("{"), t.rfind("}")
            if a >= 0 and b > a:
                return json.loads(t[a:b + 1])
            raise

    def _memory_target(self, uid: str, body: dict, st: dict) -> tuple:
        """⇒ (الحساب، الموديل) لاستخراج الذاكرة. Claude: موديل الذاكرة من الإعدادات. محادثة عبر OpenAI-compat أو Gemini تُستخرج
        بحسابها وموديلها نفسيهما (فلا يُرسل نص محادثة نموذج محلي إلى مزوّد آخر)، ما لم يُطلب غير ذلك صراحة."""
        with self.arc.db() as con:
            conv = self._conv(con, uid)
        model = body.get("model")
        if not body.get("account"):
            claude = conv["provider"] in (None, "cli", "api")
            provider = body.get("provider") or (st["provider"] if claude else conv["provider"])
            body = {"provider": provider}
            if provider == conv["provider"] and conv["account"]:
                model = model or conv["model"]
                # حساب Claude حُذف ⇒ الأساسي؛ أما غيره فخطأ صريح، لا تحويل صامت إلى مزوّد آخر
                if not claude or any(a.ref == conv["account"] for a in self.registry.accounts()):
                    body["account"] = conv["account"]
        acc = self._resolve_account(body, st)
        if acc.provider in ("cli", "api"):
            return acc, st["memory_model"]
        return acc, self.check_model(model or acc.default_model or (st["model"] if st["provider"] == acc.provider else ""), any_provider=True)

    def _ask(self, prompt: str, acc: Account, model: str) -> str:
        if acc.provider == "cli":
            return self._ask_cli(prompt, model, acc.ref)
        if acc.ref == LEGACY_API:
            return self._ask_api(prompt, model)
        if acc.provider == "api":
            job = Job("", "api", model, "", "", "", 0)
            job.account = acc.ref
            return self._ask_api(prompt, model, self._client_for(job))
        try:
            return self.registry.adapter(acc).complete(prompt, model)
        except ProviderError as e:
            raise ArchiveError(str(e), 502)

    def extract_memory(self, uid: str, provider: Optional[str] = None, source: str = "manual", account: Optional[str] = None,
                       model: Optional[str] = None) -> dict:
        st = self.settings()
        acc, model = self._memory_target(uid, {"provider": provider, "account": account, "model": model}, st)
        with self.lock:
            if uid in self.extracting:
                raise ArchiveError("الاستخراج يعمل الآن لهذه المحادثة", 409)
            self.extracting.add(uid)
        try:
            with self.arc.db() as con:
                conv = self._conv(con, uid)
                rows = self._history_rows(con, uid, 10 ** 12)
                puid = conv["project_uuid"]
                pname = ""
                pmem = ""
                if puid:
                    p = con.execute("SELECT name FROM projects WHERE uuid = ?", (puid,)).fetchone()
                    pname = p["name"] if p else ""
                    r = con.execute("SELECT content FROM project_memories WHERE project_uuid = ?", (puid,)).fetchone()
                    pmem = r[0] if r else ""
            if not any(r["sender"] == "assistant" for r in rows):
                raise ArchiveError("لا ردود في المحادثة بعد")
            gmem = self.read_global()
            prompt = MEMORY_PROMPT.format(
                project_rule=("المحادثة داخل مشروع «" + pname + "»." if puid else
                              "هذه محادثة عامة بلا مشروع: اجعل project_changed false و project_memory نصاً فارغاً."),
                global_memory=gmem or "(فارغة)", project_memory=pmem or "(فارغة)", project_name=pname or "—",
                title=conv["name"] or "", transcript=self.transcript(rows, 150000))
            raw = self._ask(prompt, acc, model)
            try:
                d = self.parse_json_object(raw)
            except ValueError:
                raise ArchiveError("ردّ الاستخراج ليس JSON صالحاً", 502)
            g_changed = bool(d.get("global_changed")) and str(d.get("global_memory") or "").strip() != gmem.strip()
            p_changed = bool(puid) and bool(d.get("project_changed")) and str(d.get("project_memory") or "").strip() != (pmem or "").strip()
            prop = {"conversation_uuid": uid, "conversation_name": conv["name"], "provider": acc.provider, "account_label": acc.label, "model": model,
                    "source": source, "changes": [str(x) for x in d.get("changes") or []][:50],
                    "global": {"before": gmem, "after": str(d.get("global_memory") or "")} if g_changed else None,
                    "project": {"uuid": puid, "name": pname, "before": pmem or "", "after": str(d.get("project_memory") or "")}
                    if p_changed else None}
            status = "pending" if (g_changed or p_changed) else "empty"
            with self.arc.db() as con:
                upto = con.execute("SELECT updated_at FROM conversations WHERE uuid = ?", (uid,)).fetchone()[0]
                con.execute("UPDATE memory_proposals SET status = 'superseded' WHERE conversation_uuid = ? AND status = 'pending'", (uid,))
                pid = con.execute("INSERT INTO memory_proposals (conversation_uuid, status, created_at, upto, json) VALUES (?, ?, ?, ?, ?)",
                                  (uid, status, now_iso(), upto, json.dumps(prop, ensure_ascii=False))).lastrowid
                if status == "empty":
                    con.execute("UPDATE conversations SET memory_synced_at = ? WHERE uuid = ?", (upto, uid))
            return {"id": pid, "status": status, **prop}
        finally:
            with self.lock:
                self.extracting.discard(uid)

    def proposals(self, uid: Optional[str] = None, status: str = "pending") -> list:
        with self.arc.db() as con:
            q = "SELECT * FROM memory_proposals WHERE status = ?" + (" AND conversation_uuid = ?" if uid else "") + " ORDER BY id DESC LIMIT 50"
            rows = con.execute(q, (status, uid) if uid else (status,)).fetchall()
        return [{"id": r["id"], "status": r["status"], "created_at": r["created_at"], **json.loads(r["json"])} for r in rows]

    def apply_proposal(self, pid: int, body: dict) -> dict:
        with self.arc.db() as con:
            row = con.execute("SELECT * FROM memory_proposals WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise ArchiveError("الاقتراح غير موجود", 404)
        if row["status"] != "pending":
            raise ArchiveError("الاقتراح لم يعد معلّقاً", 409)
        prop = json.loads(row["json"])
        src = f"auto:{row['conversation_uuid'][:8]}"
        applied = []
        if prop.get("global") and body.get("apply_global", True):
            self.write_memory("global", GLOBAL_KEY, body.get("global_memory", prop["global"]["after"]), src)
            applied.append("global")
        if prop.get("project") and body.get("apply_project", True):
            self.write_memory("project", prop["project"]["uuid"], body.get("project_memory", prop["project"]["after"]), src)
            applied.append("project")
        with self.arc.db() as con:
            con.execute("UPDATE memory_proposals SET status = 'applied' WHERE id = ?", (pid,))
            con.execute("UPDATE conversations SET memory_synced_at = ? WHERE uuid = ?", (row["upto"], row["conversation_uuid"]))
        return {"applied": applied}

    def dismiss_proposal(self, pid: int) -> dict:
        with self.arc.db() as con:
            row = con.execute("SELECT * FROM memory_proposals WHERE id = ?", (pid,)).fetchone()
            if row is None:
                raise ArchiveError("الاقتراح غير موجود", 404)
            con.execute("UPDATE memory_proposals SET status = 'dismissed' WHERE id = ?", (pid,))
            con.execute("UPDATE conversations SET memory_synced_at = ? WHERE uuid = ?", (row["upto"], row["conversation_uuid"]))
        return {"dismissed": pid}

    def auto_memory_candidates(self, now: Optional[float] = None) -> list:
        st = self.settings()
        now = now or time.time()
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 60 * int(st["auto_memory_idle_min"])))
        recent = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 2 * 86400))
        with self.arc.db() as con:
            rows = con.execute(
                """SELECT c.uuid FROM conversations c WHERE c.origin = 'hub' AND c.updated_at <= ? AND c.updated_at >= ?
                     AND (c.memory_synced_at IS NULL OR c.memory_synced_at < c.updated_at)
                     AND NOT EXISTS (SELECT 1 FROM memory_proposals p WHERE p.conversation_uuid = c.uuid AND p.upto >= c.updated_at)
                     AND EXISTS (SELECT 1 FROM messages m WHERE m.conversation_uuid = c.uuid AND m.sender = 'assistant'
                                 AND json_extract(m.meta_json, '$.status') = 'done')
                   ORDER BY c.updated_at DESC LIMIT 3""", (cutoff, recent)).fetchall()
        return [r[0] for r in rows if r[0] not in self.running()]

    def auto_memory_tick(self, now: Optional[float] = None) -> list:
        if not self.settings()["auto_memory"]:
            return []
        out = []
        for uid in self.auto_memory_candidates(now):
            try:
                out.append(self.extract_memory(uid, source="auto"))
            except Exception as e:      # noqa: BLE001 — يُسجَّل فشلاً حتى لا يُعاد كل دقيقة
                with self.arc.db() as con:
                    upto = con.execute("SELECT updated_at FROM conversations WHERE uuid = ?", (uid,)).fetchone()[0]
                    con.execute("INSERT INTO memory_proposals (conversation_uuid, status, created_at, upto, json) VALUES (?, 'failed', ?, ?, ?)",
                                (uid, now_iso(), upto, json.dumps({"error": str(e)}, ensure_ascii=False)))
        return out

    def start_worker(self, interval: float = 60.0) -> None:
        def loop():
            while True:
                time.sleep(interval)
                try:
                    self.auto_memory_tick()
                except Exception:       # noqa: BLE001
                    pass
        threading.Thread(target=loop, daemon=True, name="chat-memory-worker").start()


# ── FastAPI ──────────────────────────────────────────────────────────────────────────────────────────────
def build_router(arc: am.Archive, data_dir: Path, hub_dir: Path, global_memory: Path,
                 claude_finder: Optional[Callable[[], Optional[str]]] = None, worker: bool = True, registry: Optional[Registry] = None):
    if APIRouter is None:
        raise RuntimeError("build_router needs fastapi")
    chat = Chat(arc, Path(data_dir), Path(global_memory), claude_finder, registry)
    router = APIRouter()
    ui_file = Path(hub_dir) / "static" / "chat.js"

    def run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except (ArchiveError, ProviderError) as e:
            raise HTTPException(e.status, str(e))
        except am.sqlite3.Error as e:
            raise HTTPException(500, f"archive.db: {e}")

    async def body_json(request: Request) -> dict:
        try:
            d = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        if not isinstance(d, dict):
            raise HTTPException(400, "المتوقع كائن JSON")
        return d

    def sse_stream(job: Job, request: Request, start: int = 0):
        async def gen():
            i, last = max(0, start), time.time()
            while True:
                n = len(job.events)
                while i < n:
                    yield "data: " + json.dumps(job.events[i], ensure_ascii=False) + "\n\n"
                    i += 1
                    last = time.time()
                if job.done and i >= len(job.events):
                    break
                if await request.is_disconnected():
                    break
                if time.time() - last > 15:
                    yield ": ping\n\n"
                    last = time.time()
                await asyncio.sleep(0.04)
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @router.get("/chat-ui.js")
    def chat_ui():
        return FileResponse(ui_file, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @router.get("/api/chat/config")
    async def c_config():
        return await asyncio.to_thread(run, chat.config)

    @router.get("/api/chat/usage")
    async def c_usage():
        return await asyncio.to_thread(run, chat.usage_summary)

    @router.get("/api/chat/usage/accounts")
    async def c_usage_accounts(days: int = 7):
        return await asyncio.to_thread(run, chat.usage_by_account, days)

    @router.put("/api/chat/settings")
    async def c_settings(request: Request):
        return run(chat.save_settings, await body_json(request))

    @router.put("/api/chat/api-key")
    async def c_key(request: Request):
        return run(chat.set_api_key, (await body_json(request)).get("key"))

    @router.delete("/api/chat/api-key")
    def c_key_delete():
        return run(chat.delete_api_key)

    @router.post("/api/chat/conversations")
    async def c_create(request: Request):
        d = await body_json(request)
        return run(chat.create_conversation, d.get("project") or "", d.get("name") or "")

    @router.patch("/api/chat/conversations/{uid}")
    async def c_patch(uid: str, request: Request):
        return run(chat.patch_conversation, uid, await body_json(request))

    @router.delete("/api/chat/conversations/{uid}")
    def c_delete(uid: str):
        return run(chat.delete_conversation, uid)

    @router.get("/api/chat/conversations/{uid}/context")
    def c_context(uid: str, refresh: int = 0):
        return run(chat.get_context, uid, bool(refresh))

    @router.post("/api/chat/conversations/{uid}/context/refresh")
    def c_context_refresh(uid: str):
        return run(chat.get_context, uid, True)

    @router.post("/api/chat/conversations/{uid}/attachments")
    async def c_attach(uid: str, request: Request, filename: str = ""):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > am.MAX_FILE_BYTES:
            raise HTTPException(413, "الملف أكبر من الحد")
        blob = await request.body()
        return await asyncio.to_thread(run, chat.add_attachment, uid, filename, blob)

    @router.get("/api/chat/attachments/{aid}")
    def c_attach_get(aid: str):
        a = run(chat.attachment, aid)
        if not Path(a["path"]).is_file():
            raise HTTPException(404, "الملف غير موجود على القرص")
        return FileResponse(a["path"], media_type=a["mime"] if a["kind"] == "image" else "text/plain; charset=utf-8",
                            headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})

    @router.delete("/api/chat/attachments/{aid}")
    def c_attach_delete(aid: str):
        return run(chat.delete_attachment, aid)

    @router.post("/api/chat/conversations/{uid}/messages")
    async def c_send(uid: str, request: Request):
        d = await body_json(request)
        job = await asyncio.to_thread(run, chat.start_turn, uid, d)
        return sse_stream(job, request)

    @router.post("/api/chat/conversations/{uid}/retry")
    async def c_retry(uid: str, request: Request):
        d = await body_json(request)
        job = await asyncio.to_thread(run, chat.retry_turn, uid, d)
        return sse_stream(job, request)

    @router.post("/api/chat/conversations/{uid}/continue")
    async def c_continue(uid: str, request: Request):
        d = await body_json(request)
        job = await asyncio.to_thread(run, chat.continue_turn, uid, d)
        return sse_stream(job, request)

    @router.post("/api/chat/conversations/{uid}/tool-approval")
    async def c_tool_approval(uid: str, request: Request):
        return run(chat.approve_tool, uid, await body_json(request))

    @router.get("/api/chat/conversations/{uid}/live")
    def c_live(uid: str, request: Request, start: int = 0):
        job = chat.jobs.get(uid)
        if job is None:
            raise HTTPException(404, "لا توليد لهذه المحادثة")
        return sse_stream(job, request, start)

    @router.post("/api/chat/conversations/{uid}/stop")
    def c_stop(uid: str):
        return chat.stop(uid)

    @router.get("/api/chat/memory")
    def c_memory():
        return run(chat.memory_overview)

    @router.get("/api/chat/memory/item")
    def c_memory_get(scope: str, key: str = ""):
        return run(chat.get_memory, scope, key)

    @router.put("/api/chat/memory/item")
    async def c_memory_put(request: Request):
        d = await body_json(request)
        return run(chat.write_memory, str(d.get("scope") or ""), str(d.get("key") or ""), d.get("content"))

    @router.delete("/api/chat/memory/file")
    def c_memory_delete(path: str):
        return run(chat.delete_memory_file, path)

    @router.get("/api/chat/memory/revisions")
    def c_revisions(scope: str, key: str = ""):
        return run(chat.revisions, scope, key)

    @router.get("/api/chat/memory/revisions/{rid}")
    def c_revision(rid: int):
        return run(chat.revision, rid)

    @router.post("/api/chat/memory/revisions/{rid}/restore")
    def c_restore(rid: int):
        return run(chat.restore_revision, rid)

    @router.post("/api/chat/conversations/{uid}/memory/extract")
    async def c_extract(uid: str, request: Request):
        d = await body_json(request)
        return await asyncio.to_thread(run, chat.extract_memory, uid, d.get("provider"), "manual", d.get("account"), d.get("model"))

    @router.get("/api/chat/memory/proposals")
    def c_proposals(conversation: str = "", status: str = "pending"):
        return run(chat.proposals, conversation or None, status)

    @router.post("/api/chat/memory/proposals/{pid}/apply")
    async def c_apply(pid: int, request: Request):
        return run(chat.apply_proposal, pid, await body_json(request))

    @router.post("/api/chat/memory/proposals/{pid}/dismiss")
    def c_dismiss(pid: int):
        return run(chat.dismiss_proposal, pid)

    if worker and not os.environ.get("CLAUDE_HUB_CHAT_NO_WORKER"):
        chat.start_worker()
    router.chat = chat          # للاختبارات
    return router
