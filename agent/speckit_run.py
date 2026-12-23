"""جسر تنفيذ Spec-Kit: تشغيل مهمة من ‎tasks.md‎ كدور محادثة عادي بوضع ‎agent‎ على أي حساب وموديل، ثم تعليم البنود والتحقق.

  • السياق (compose): هوية المواصفة والمهمة، قواعد التنفيذ، قسم الحراس، خلاصة المواصفة، شريحة الخطة المتعلقة بالمهمة، وقسم
    المهمة حرفياً — ضمن ميزانية محارف، وكل اقتطاع معلَّم بمسار الملف ليقرأ النموذج الباقي.
  • التشغيل (run): الدور يمر على المحرك نفسه (‎Chat.start_turn‎ مع ‎turn_context‎)، فبوابات الموافقة كما هي، ونقطة الاسترجاع
    مفروضة قبل أول تعديل، و ‎tasks.md‎ و ‎HANDOFF.md‎ و ‎.claude/‎ محمية من أدوات التعديل في هذا الدور.
  • النتيجة: النموذج يقترح البنود المنجزة في سطر ‎SPECKIT-RESULT‎ ولا يعلّمها؛ المالك يؤكد التعليم (mark).
  • التعليم (mark): يغيّر بايت العلامة وحده في سطر البند (نهايات الأسطر وكل ما عداها كما هي)، بـ ‎expect_sha‎ ونقطة يدوية قبله.
  • التحقق (verify): الأمر من الملف المحلَّل فقط، يمر على ‎classify_command‎، ويُنفَّذ بمهلة عبر ‎ProjectTools.run_command‎.
    وبالفحوص نفسها يعمل بثّه (verify_start): المخرج يصل أثناء التنفيذ، والإيقاف يقتل مجموعة العمليات (المواصفة 004).

لا شيء هنا يقرأ أو يكتب ‎HANDOFF.md‎ أو ‎.claude/‎ أو أقفال handoff؛ وأثناء حلقة handoff جارية على الجذر: التشغيل والتعليم
والتحقق ⇒ 409.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Optional

import project_tools as ptools

from . import checkpoints, speckit, turn_context
from .speckit import SpecKitError

RESULT_RE = re.compile(r"^\W*SPECKIT-RESULT\s*:(.*)$", re.I | re.M)
VERIFY_VALUES = ("pass", "fail", "skipped")
VERIFY_TIMEOUT_S = 1800         # أوامر التحقق أطقم اختبار كاملة؛ مهلتها أطول من مهلة أوامر الدور
JOBS_KEEP = 20                  # مهام بث التحقق المحفوظة
JOB_STREAM_MAX = 2_000_000      # محارف المخرج المبثوث لمهمة واحدة
BUDGET_DEFAULT = 24000
SHARES = (("task", 0.5), ("guards", 0.2), ("plan", 0.2), ("summary", 0.1))        # بالأولوية: قسم المهمة أولاً
GUARD_NAMES = ("الحراس", "Guards", "Guardrails", "القيود", "Constraints")
SUMMARY_NAMES = ("الخلاصة", "الملخص", "نظرة عامة", "Summary", "Overview")
PROTECTED = ("HANDOFF.md", ".claude/")
LOOP_MSG = "حلقة handoff تعمل على هذا المشروع الآن؛ لوحة Spec-Kit للقراءة فقط حتى تنتهي"
RULES = """## قواعد التنفيذ
1. نفّذ هذه المهمة وحدها، والبنود المطلوبة منها فقط. اقرأ الملفات الفعلية قبل أي تعديل ولا تفترض بنية لم ترها.
2. لا تعدّل ‎{tasks}‎ ولا تعلّم البنود بنفسك: اقترحها في سطر النتيجة، والمالك يؤكد التعليم من اللوحة.
3. لا تلمس ‎HANDOFF.md‎ ولا ما تحت ‎.claude/‎.
4. بعد التنفيذ شغّل أوامر التحقق المذكورة في قسم المهمة بأداة الأوامر (تمر على بوابة الموافقة). إن تعذّر تشغيلها فقل ذلك صراحةً ولا تدّعِ نجاحها.
5. أنهِ ردك بسطر واحد بهذه الصيغة حرفياً (معرّفات البنود مفصولة بفواصل؛ و verify واحدة من pass أو fail أو skipped):
   SPECKIT-RESULT: done=T001,T002 pending=T003 verify=pass"""


# ── سطر النتيجة ─────────────────────────────────────────────────────────────────────────────────────────────
def parse_result(text: str, info: dict) -> Optional[dict]:
    """آخر سطر ‎SPECKIT-RESULT‎ في رد النموذج ⇒ {done, pending, verify, unknown, line} أو None. لا يُقبل إلا بنود هذه المهمة."""
    m = None
    for m in RESULT_RE.finditer(text or ""):
        pass
    if m is None:
        return None
    rest = re.sub(r"\s*,\s*", ",", m.group(1))
    fields = {k.lower(): v for k, v in re.findall(r"\b(done|pending|verify)=([^\s=]*)(?=\s|$)", rest, re.I)}
    allowed = list(info.get("task_items") or info.get("items") or [])
    low = {a.lower(): a for a in allowed}

    def ids(key: str) -> list:
        return [x for x in (re.sub(r"[^\w-]", "", p) for p in fields.get(key, "").split(",")) if x]
    done, pending = ids("done"), ids("pending")
    verify = re.sub(r"\W", "", fields.get("verify", "")).lower()
    return {"done": list(dict.fromkeys(low[x.lower()] for x in done if x.lower() in low)),
            "pending": list(dict.fromkeys(low[x.lower()] for x in pending if x.lower() in low)),
            "verify": verify if verify in VERIFY_VALUES else None,
            "unknown": [x for x in done + pending if x.lower() not in low and x.lower() not in ("none", "-")][:20],
            "line": m.group(0).strip()[:300]}


turn_context.on_finish("speckit", lambda info, text: {**info, "result": parse_result(text, info)})


# ── تركيب السياق ────────────────────────────────────────────────────────────────────────────────────────────
def label_re(task: dict) -> re.Pattern:
    """ذكر المهمة في نص الخطة: ‎المهمة 5‎ لا تطابق ‎المهمة 50‎ ولا ‎المهمة 5-ب‎."""
    if task["lang"] == "ar":
        return re.compile(r"المهمة\s+" + re.escape(task["key"]) + r"(?![0-9]|-[^\W_])")
    num = task["key"].split("-", 1)[1]
    return re.compile(r"\b" + task["kind"] + r"\s+" + re.escape(num) + r"(?![0-9]|\.[0-9])", re.I)


def plan_slice(text: str, task: dict) -> str:
    """ما يخص المهمة من plan.md: الأقسام التي يذكرها عنوانها كاملةً، ثم الأسطر التي تذكرها أو تذكر ملفاتها (مع عنوان قسمها)."""
    if task["kind"] == "section":
        return ""
    lines, label = text.replace("\r\n", "\n").split("\n"), label_re(task)
    files = [f for f in task["files"] if len(f) > 3]
    out, head, used, i = [], "", None, 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#"):
            head = ln
            if label.search(ln):
                level = len(ln) - len(ln.lstrip("#"))
                j = i + 1
                while j < len(lines) and not (lines[j].startswith("#") and len(lines[j]) - len(lines[j].lstrip("#")) <= level):
                    j += 1
                out.append("\n".join(lines[i:j]).strip())
                used, i = head, j
                continue
        elif label.search(ln) or any(f in ln for f in files):
            if head and used != head:
                out.append("\n" + head)
                used = head
            out.append(ln)
        i += 1
    return "\n".join(out).strip()


def clip(text: str, limit: int, name: str, path: str, cuts: list) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cuts.append(name)
    mark = f"\n\n[… اقتُطع {len(text) - limit:,} محرفاً على الأقل من {name} — اقرأ الباقي بأداة القراءة من ‎{path}‎]"
    return text[:max(0, limit - len(mark))].rstrip() + mark


def compose(root_label: str, spec_dir: str, tasks_path: str, tasks_text: str, parsed: dict, task: dict, items: list,
            spec_text: Optional[str], plan_text: Optional[str], budget: int) -> dict:
    """⇒ {text, chars, truncated, cuts, verify}. النص لا يتجاوز الميزانية."""
    spec_id = spec_dir.rsplit("/", 1)[-1]
    lines = tasks_text.replace("\r\n", "\n").split("\n")
    wanted = "، ".join(items) if items else "لا بنود غير منجزة"
    head = "\n".join([
        "# سياق مهمة Spec-Kit — حقنه Nawa IDE لهذا الدور",
        "",
        f"- المشروع: {root_label}",
        f"- المواصفة: {spec_id} — المجلد ‎{spec_dir}/‎ (‎spec.md‎ · ‎plan.md‎ · ‎tasks.md‎)",
        f"- المهمة: {task['key']} — {task['title']} (‎{tasks_path}‎ السطر {task['line']})",
        f"- البنود المطلوبة الآن: {wanted}",
        f"- تقدّم المهمة: {task['done']} / {task['total']} · تقدّم المواصفة: {parsed['progress']['done']} / {parsed['progress']['total']}",
        "",
        RULES.format(tasks=tasks_path)])
    parts = {"task": ("قسم المهمة (حرفياً من tasks.md)", "\n".join(lines[task["line"] - 1:task["end_line"]]), tasks_path),
             "guards": ("الحراس (من spec.md)", speckit.section(spec_text or "", GUARD_NAMES), f"{spec_dir}/spec.md"),
             "plan": ("من الخطة (plan.md)", plan_slice(plan_text or "", task), f"{spec_dir}/plan.md"),
             "summary": ("خلاصة المواصفة (من spec.md)", speckit.section(spec_text or "", SUMMARY_NAMES) or (spec_text or "")[:1500], f"{spec_dir}/spec.md")}
    room = max(1000, int(budget) - len(head) - 60 * len(parts))
    need = {k: min(len(parts[k][1].strip()), int(room * share)) for k, share in SHARES}
    spare = room - sum(need.values())
    for k, _ in SHARES:                                 # ما لم تستعمله الأجزاء القصيرة يذهب للأطول، بالأولوية
        extra = min(len(parts[k][1].strip()) - need[k], spare)
        need[k] += extra
        spare -= extra
    cuts: list = []
    body = [head]
    for k in ("guards", "summary", "plan", "task"):     # الترتيب في النص: العام أولاً وقسم المهمة أخيراً (الأقرب لطلب المستخدم)
        title, text, path = parts[k]
        if text.strip():
            body.append(f"## {title}\n\n" + clip(text, need[k], title, path, cuts))
    out = "\n\n".join(body)
    return {"text": out, "chars": len(out), "truncated": bool(cuts), "cuts": cuts, "verify": list(task["verify"]), "budget": int(budget)}


# ── الجسر ───────────────────────────────────────────────────────────────────────────────────────────────────
class Runner:
    """kit: ‎speckit.SpecKit‎ (الجذور والتحليل) · chat: كائن المحادثة (‎start_turn‎، الإعدادات، مخزن النقاط)."""

    def __init__(self, kit: speckit.SpecKit, chat):
        self.kit, self.chat = kit, chat
        self.lock = threading.Lock()            # التعليم: قراءة ثم فحص البصمة ثم كتابة
        self.verifying: set = set()
        self.jobs: dict = {}                    # مهام بث التحقق (آخر ‎JOBS_KEEP‎)

    def _open(self, body: dict, write: bool = False) -> tuple:
        """⇒ (الجذر، مسار المواصفة، مسار tasks.md، بايتاته، التحليل). write: عملية تغيّر شيئاً ⇒ 409 أثناء حلقة handoff."""
        if not isinstance(body, dict):
            raise SpecKitError("المتوقع كائن JSON")
        r = self.kit.root(body.get("root"))
        if write and self.kit.loop_running(r["real"]):
            raise SpecKitError(LOOP_MSG, 409)
        return self.kit.load_tasks(body.get("root"), body.get("spec"))

    @staticmethod
    def _task(parsed: dict, body: dict) -> tuple:
        """المهمة المطلوبة وبنودها (الافتراضي: غير المنجزة) ⇒ (المهمة، معرّفات البنود)."""
        if not any(t["kind"] != "section" for t in parsed["tasks"]):
            raise SpecKitError("لا رؤوس مهام في tasks.md (‎## المهمة N‎ أو ‎## Task N‎ أو ‎## Phase N‎)؛ التشغيل معطَّل", 409)
        task = speckit.find_task(parsed, body.get("task"))
        if task["kind"] == "section":
            raise SpecKitError("هذا قسم عام لا مهمة برأس؛ التشغيل للمهام وحدها", 409)
        refs = [i["ref"] for i in task["items"]]
        want = body.get("items")
        if want is None:
            return task, [i["ref"] for i in task["items"] if not i["done"]]
        if not isinstance(want, list) or not want or len(want) > 200 or any(not isinstance(x, str) for x in want):
            raise SpecKitError("items: قائمة معرّفات بنود من هذه المهمة")
        missing = [x for x in want if x not in refs]
        if missing:
            raise SpecKitError(f"بنود ليست في المهمة {task['key']}: {'، '.join(missing[:10])}")
        return task, list(dict.fromkeys(want))

    def _doc(self, body: dict, d: str, name: str) -> Optional[str]:
        try:
            return self.kit.doc(body.get("root"), d, name)["text"]
        except SpecKitError:
            return None

    def _context(self, body: dict, opened: tuple) -> tuple:
        r, d, path, data, parsed = opened
        task, items = self._task(parsed, body)
        budget = int(self.chat.settings().get("speckit_context_budget") or BUDGET_DEFAULT)
        ctx = compose(r["label"], d, path, speckit.decode(data), parsed, task, items, self._doc(body, d, "spec"), self._doc(body, d, "plan"), budget)
        return task, items, ctx

    def context(self, body: dict) -> dict:
        """معاينة السياق بلا بدء دور (قراءة فقط)."""
        task, items, ctx = self._context(body, self._open(body))
        return {**ctx, "task": {"key": task["key"], "title": task["title"], "line": task["line"]}, "items": items}

    def _folder(self, r: dict) -> str:
        """مجلد العمل كما هو محفوظ في منتقي المجلد: الوكيل لا يعمل إلا في مجلد محفوظ (قاعدة مساحة العمل القائمة)."""
        for f in self.chat.folders():
            if os.path.realpath(ptools.local_path(f)) == r["real"]:
                return f
        raise SpecKitError(f"أضف مجلد المشروع إلى المجلدات المحفوظة أولاً ليعمل عليه الوكيل: {r['root']}", 409)

    def run(self, body: dict) -> dict:
        opened = self._open(body, write=True)
        r, d, path, data, parsed = opened
        task, items, ctx = self._context(body, opened)
        if not items:
            raise SpecKitError("كل بنود هذه المهمة منجزة؛ اختر بنوداً بعينها لإعادة تنفيذها", 409)
        perm = body.get("permission") or "ask"
        if perm not in ("ask", "auto"):
            raise SpecKitError("permission: ask أو auto (تنفيذ المهمة يحتاج التعديل)")
        folder, spec_id = self._folder(r), d.rsplit("/", 1)[-1]
        info = {"root": r["root"], "spec": d, "task": task["key"], "task_line": task["line"], "title": task["title"], "items": items,
                "task_items": [i["ref"] for i in task["items"]], "tasks_path": path, "tasks_sha": speckit.sha_of(data),
                "truncated": ctx["truncated"]}
        tc = turn_context.make(ctx["text"], checkpoint=True, protect=[path, *PROTECTED], speckit=info)
        turn = {"text": f"نفّذ المهمة {task['key']} — {task['title']} من المواصفة {spec_id} (البنود: {'، '.join(items)}).",
                "agent_mode": "agent", "permission": perm, "root": folder,
                **{k: body[k] for k in ("provider", "account", "model", "effort", "env") if body.get(k)}}
        uid, created = body.get("conversation"), False
        try:
            if not uid:
                uid = self.chat.create_conversation(body.get("project") or "", f"Spec-Kit · {spec_id} · المهمة {task['key']}")["uuid"]
                created = True
            job = self.chat.start_turn(str(uid), turn, turn_context=tc)
        except Exception as e:      # noqa: BLE001 — أخطاء المحادثة تحمل status وتُعرض كما هي؛ غيرها يُرفع
            if created:
                try:
                    self.chat.delete_conversation(uid)      # لا تبقى محادثة فارغة لدور لم يبدأ
                except Exception:       # noqa: BLE001
                    pass
            if isinstance(e, SpecKitError) or not getattr(e, "status", None):
                raise
            raise SpecKitError(str(e), e.status)
        return {"conversation_uuid": str(uid), "user_message_id": job.user_mid, "assistant_message_id": job.asst_mid, "speckit": info}

    # ── تعليم البنود ────────────────────────────────────────────────────────────────────────────────
    def mark(self, body: dict) -> dict:
        want = body.get("items") if isinstance(body, dict) else None
        expect = str((body or {}).get("expect_sha") or "") if isinstance(body, dict) else ""
        if not isinstance(want, list) or not want or len(want) > 200 or any(
                not isinstance(w, dict) or not isinstance(w.get("done"), bool) or not (w.get("id") or w.get("line")) for w in want):
            raise SpecKitError("items: قائمة ‎{id أو line, done}‎")
        if not re.fullmatch(r"[0-9a-f]{64}", expect):
            raise SpecKitError("expect_sha مطلوب (بصمة tasks.md كما قرأته اللوحة)")
        with self.lock:
            r, d, path, data, parsed = self._open(body, write=True)
            if speckit.sha_of(data) != expect:
                raise SpecKitError("tasks.md تغيّر منذ قراءته؛ حدّث اللوحة ثم أعد التعليم", 409)
            all_items = [i for t in parsed["tasks"] for i in t["items"]]
            edits: dict = {}
            for w in want:
                try:
                    line = int(w["line"]) if w.get("line") else None
                except (TypeError, ValueError):
                    raise SpecKitError("line: رقم سطر")
                hit = [i for i in all_items if (line is None or i["line"] == line) and (not w.get("id") or i["id"] == w["id"])]
                if not hit:
                    raise SpecKitError(f"لا بند «{w.get('id') or line}» في tasks.md", 404)
                if len(hit) > 1:
                    raise SpecKitError(f"المعرّف «{w['id']}» مكرر؛ حدّد البند بسطره", 409)
                edits[hit[0]["line"]] = (w["done"], hit[0]["ref"])
            lines, changed = data.split(b"\n"), []
            for line, (done, ref) in sorted(edits.items()):
                raw = lines[line - 1]
                if not re.match(rb"^- \[( |x|X)\]", raw):       # السطر كما في البايتات ليس البند المقروء (BOM أو ترميز): لا كتابة
                    raise SpecKitError(f"تعذّر تعليم السطر {line} دون تغيير غيره؛ لم يُكتب شيء", 409)
                if (raw[3:4] in (b"x", b"X")) != done:
                    lines[line - 1] = raw[:3] + (b"x" if done else b" ") + raw[4:]
                    changed.append({"ref": ref, "line": line, "done": done})
            if not changed:
                return {"progress": parsed["progress"], "next": parsed["next"], "sha": expect, "checkpoint_id": None, "changed": []}
            new = b"\n".join(lines)
            try:
                tools = ptools.ProjectTools(r["real"])
                real = tools.resolve_write(path)[0]
                cp = self.chat.checkpoints.manual(tools, [path], {"label": f"Spec-Kit: تعليم {len(changed)} بند في {d.rsplit('/', 1)[-1]}"})
                checkpoints.Store._write(real, new, os.stat(real).st_mode & 0o7777)
                self.chat.checkpoints.seal(cp, tools)
            except (ptools.ToolError, checkpoints.CheckpointError, OSError) as e:
                raise SpecKitError(f"تعذّر التعليم ولم يُكتب شيء ({getattr(e, 'strerror', None) or e})", 409)
            after = speckit.parse_tasks(speckit.decode(new))
            return {"progress": after["progress"], "next": after["next"], "sha": speckit.sha_of(new), "checkpoint_id": cp["id"], "changed": changed}

    # ── التحقق ──────────────────────────────────────────────────────────────────────────────────────
    def _verify_prepare(self, body: dict) -> tuple:
        """فحوص أمر التحقق كلها قبل أي تنفيذ ⇒ (الجذر، المهمة، رقم الأمر، الأمر، الأدوات). مشتركة بين المسار المتزامن والبث."""
        r, d, path, data, parsed = self._open(body, write=True)
        task = speckit.find_task(parsed, body.get("task"))
        try:
            index = int(body.get("index") or 0)
        except (TypeError, ValueError):
            raise SpecKitError("index: رقم أمر التحقق في قسم المهمة")
        if not 0 <= index < len(task["verify"]):
            raise SpecKitError("لا أمر تحقق بهذا الرقم في قسم المهمة", 404)
        cmd = task["verify"][index]                     # من الملف المحلَّل فقط؛ نص العميل يُقارَن ولا يُنفَّذ
        if body.get("command") is not None and body["command"] != cmd:
            raise SpecKitError("تغيّر أمر التحقق في tasks.md منذ قراءته؛ حدّث اللوحة", 409)
        kind, why = ptools.classify_command(cmd)
        if kind == "deny":
            raise SpecKitError(f"أمر التحقق محظور ({why}) ولن يُنفَّذ", 403)
        if kind == "escalate" and body.get("confirm") is not True:
            e = SpecKitError(f"أمر التحقق يحتاج تأكيداً صريحاً ({why})", 409)
            e.detail = {"needs_confirm": True, "reason": why, "command": cmd}
            raise e
        st = self.chat.settings()
        env = body.get("env") if body.get("env") in ptools.ENVS else st.get("api_env", "wsl")
        try:
            tools = ptools.ProjectTools(r["real"], env=env)
            if env == "windows" and not tools.win_root():
                raise SpecKitError("بيئة Windows تتطلب مجلد مشروع على قرص ويندوز", 409)
        except (ptools.ToolError, OSError) as e:
            raise SpecKitError(f"تعذّر تشغيل أمر التحقق ({getattr(e, 'strerror', None) or e})", 409)
        return r, task, index, cmd, tools

    def _verify_claim(self, real: str) -> None:
        with self.lock:
            if real in self.verifying:
                raise SpecKitError("أمر تحقق آخر يعمل على هذا المشروع الآن", 409)
            self.verifying.add(real)

    @staticmethod
    def _verify_result(cmd: str, out: str, err, info, t0: float, task: dict, index: int) -> dict:
        code = re.search(r"خروج (-?[0-9]+)", str(info))
        return {"command": cmd, "ok": not err, "exit_code": int(code.group(1)) if code else None, "output": out, "info": info,
                "duration_ms": int((time.time() - t0) * 1000), "clipped": "قُصّ المخرج" in out, "task": task["key"], "index": index}

    def verify(self, body: dict) -> dict:
        r, task, index, cmd, tools = self._verify_prepare(body)
        self._verify_claim(r["real"])
        t0 = time.time()
        try:
            out, err, info = tools.run_command(cmd, VERIFY_TIMEOUT_S)
        except (ptools.ToolError, OSError) as e:
            raise SpecKitError(f"تعذّر تشغيل أمر التحقق ({getattr(e, 'strerror', None) or e})", 409)
        finally:
            self.verifying.discard(r["real"])
        return self._verify_result(cmd, out, err, info, t0, task, index)

    # ── بث التحقق وإيقافه (المواصفة 004، FR-115): الأمر نفسه والفحوص نفسها، والمخرج يصل أثناء التنفيذ ────────────────
    def verify_start(self, body: dict) -> dict:
        r, task, index, cmd, tools = self._verify_prepare(body)
        self._verify_claim(r["real"])
        job = VerifyJob(cmd, task["key"], index)
        tools.cancel = job.stop.is_set                   # الإيقاف عبر ‎cancel‎ القائم: يقتل مجموعة العمليات
        with self.lock:
            done = [k for k, j in self.jobs.items() if j.result is not None]
            for k in done[:max(0, len(self.jobs) - JOBS_KEEP + 1)]:      # يُحتفظ بآخر المهام المنتهية فقط
                del self.jobs[k]
            self.jobs[job.id] = job
        threading.Thread(target=self._verify_job, args=(job, r["real"], tools, task), daemon=True, name=f"nawa-verify-{job.id}").start()
        return {"job": job.id, "command": cmd, "task": task["key"], "index": index}

    def _verify_job(self, job: "VerifyJob", real: str, tools, task: dict) -> None:
        t0 = time.time()
        try:
            out, err, info = tools.run_command(job.command, VERIFY_TIMEOUT_S, on_output=job.push)
            result = self._verify_result(job.command, out, err, info, t0, task, job.index)
        except (ptools.ToolError, OSError) as e:
            stopped = job.stop.is_set()
            why = "أُوقف أمر التحقق" if stopped else f"تعذّر تشغيل أمر التحقق ({getattr(e, 'strerror', None) or e})"
            result = {"command": job.command, "ok": False, "exit_code": None, "output": f"$ {job.command}\n{job.text().rstrip()}\n[{why}]", "info": why,
                      "duration_ms": int((time.time() - t0) * 1000), "clipped": job.capped, "task": task["key"], "index": job.index,
                      **({"stopped": True} if stopped else {"error": why})}
        except Exception as e:          # noqa: BLE001 — خيط خلفي: أي خلل يصير نتيجة فلا يبقى البث معلقاً
            why = f"تعذّر تشغيل أمر التحقق ({type(e).__name__})"
            result = {"command": job.command, "ok": False, "exit_code": None, "output": why, "info": why, "duration_ms": int((time.time() - t0) * 1000),
                      "clipped": False, "task": task["key"], "index": job.index, "error": why}
        finally:
            self.verifying.discard(real)
        job.finish(result)

    def verify_job(self, job_id) -> "VerifyJob":
        job = self.jobs.get(str(job_id or ""))
        if job is None:
            raise SpecKitError("مهمة تحقق غير موجودة", 404)
        return job

    def verify_stop(self, job_id) -> dict:
        job = self.verify_job(job_id)
        running = job.result is None
        job.stop.set()
        return {"job": job.id, "stopping": running}


class VerifyJob:
    """تشغيل واحد لأمر تحقق: مخرجه أثناء التنفيذ (بسقف)، إشارة الإيقاف، ثم النتيجة بشكل المسار المتزامن."""

    def __init__(self, command: str, task: str, index: int):
        self.id = os.urandom(8).hex()
        self.command, self.task, self.index = command, task, index
        self.created = time.time()
        self.stop = threading.Event()
        self.cond = threading.Condition()
        self.chunks: list = []
        self.chars = 0
        self.capped = False
        self.result: Optional[dict] = None

    def push(self, text: str) -> None:
        with self.cond:
            if self.capped:
                return
            room = JOB_STREAM_MAX - self.chars
            if len(text) > room:
                text, self.capped = text[:room] + "\n…[توقف بث المخرج عند حدّه؛ النتيجة النهائية تحمل المخرج المقصوص]\n", True
            self.chunks.append(text)
            self.chars += len(text)
            self.cond.notify_all()

    def finish(self, result: dict) -> None:
        with self.cond:
            self.result = result
            self.cond.notify_all()

    def text(self) -> str:
        with self.cond:
            return "".join(self.chunks)

    def wait(self, after: int, timeout: float) -> tuple:
        """⇒ (المقاطع بعد ‎after‎، النتيجة أو None). ينتظر جديداً حتى المهلة."""
        with self.cond:
            self.cond.wait_for(lambda: len(self.chunks) > after or self.result is not None, timeout)
            return list(self.chunks[after:]), self.result
