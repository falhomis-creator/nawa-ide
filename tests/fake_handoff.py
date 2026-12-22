#!/usr/bin/env python3
"""HANDOFF.md writer for the fake engine (CRLF, atomic). Used by fake_claude.sh and run_tests.sh.

  fake_handoff.py init  --path HANDOFF.md --task 8 --base SHA [--status READY_FOR_CODE] [--migration "allowed documents/0004"] [--decision E-9.1]
  fake_handoff.py exec-report --path HANDOFF.md [--stop-point P-5] [--blocked] [--bad-status]
  fake_handoff.py review --path HANDOFF.md --verdict accept|fix|decision|idle --task N --base SHA [--migration ...] [--decision-id E-9.1]
  fake_handoff.py p5-cleared --path HANDOFF.md --run RUN
  fake_handoff.py fix-status --path HANDOFF.md
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.environ.get("HANDOFF_TOOL", os.path.expanduser("~/claude-hub/bin/handoff_tool.py"))))
from handoff_tool import Doc, STATUS_RE  # noqa: E402

HEADER = """# HANDOFF — 027-x · المهمة {task}: مهمة وهمية {task}

STATUS: {status}
{migration}الجولة: {rnd} · الفرع: `{branch}` · القاعدة: `{base}`
الوسمان: `rp/027-{tt}-fake-before` / `rp/027-{tt}-fake-after`
آخر تحديث: 2026-11-26 بواسطة Desktop
{nomig}
## 1. المهمة (المخطط)

**المصدر**: `apps/sharwa-front/specs/027-x/tasks.md`، المهمة {task}.
{scope}
## 2. معيار القبول والبوابات (المخطط)

| # | الأمر | المتوقع |
|---|---|---|
| G1 | `manage.py check` | نظيف |

## 3. تقرير المنفّذ (Claude Code)

(فارغ)

## 4. المراجعة (المراجع)

{section4}
## 5. السجل

| الوقت | من | الانتقال | ملاحظة |
|---|---|---|---|
| 2026-11-26 | Desktop | تجهيز المهمة {task} | — |
"""


def write(path, text):
    data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def build(task, base, status, migration, decision, rnd=1):
    sec4 = ""
    if decision:
        sec4 = (f"**OWNER-DECISION: {decision} — هل تعتمد تعديل تأكيد عدّ الأدوات في `test_registry` ليتسع للأداة الجديدة؟**\n"
                f"التعديل محصور في سطر واحد؛ البديل يغيّر tasks.md.\n")
    mig = f"MIGRATION: {migration}\n" if migration else ""
    nomig = "" if migration and migration.startswith("allowed") else "> **هذه المهمة بلا هجرة**."
    scope = ""
    if os.environ.get("FAKE_SCOPE"):      # v4 tests: the standard block «النطاق والملفات المتوقعة»
        scope = ("\n### النطاق والملفات المتوقعة\n\n```\n"
                 f"src/task{task}.py                                        (العمل)\n"
                 "src/{p5-*,extra-*}.txt                                    (خطوة P-5 وملفات إضافية)\n"
                 "apps/sharwa-saas/documents/{migrations,tests}/*.py        (الهجرة والاختبارات)\n"
                 "apps/sharwa-saas/ai_actions/tests/test_*.py              (اختبارات)\n"
                 "```\n")
    return HEADER.format(task=task, tt=f"{int(task):02d}", status=status, base=base, migration=mig, section4=sec4, nomig=nomig, rnd=rnd,
                         branch=os.environ.get("FAKE_BRANCH", "main"), scope=scope)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd")
    p.add_argument("--path", required=True)
    p.add_argument("--task", type=int, default=8)
    p.add_argument("--base", default="")
    p.add_argument("--status", default="READY_FOR_CODE")
    p.add_argument("--migration", default="")
    p.add_argument("--decision", default="")
    p.add_argument("--stop-point", default="")
    p.add_argument("--blocked", action="store_true")
    p.add_argument("--bad-status", action="store_true")
    p.add_argument("--verdict", default="accept")
    p.add_argument("--run", default="")
    p.add_argument("--sql", default="")
    p.add_argument("--decision-id", default="")
    p.add_argument("--stop-text", default="")       # v3.2: a non-migration stop point (replaces the P-5 text)
    p.add_argument("--stop-decision", default="")   # v3.2: a companion OWNER-DECISION line under the stop point
    # v4
    p.add_argument("--decision-full", default="")        # BLOCKED + OWNER-DECISION <id> in the playbook §5 format
    p.add_argument("--decision-incomplete", default="")  # BLOCKED + OWNER-DECISION <id> with the question only
    p.add_argument("--decision-noid", action="store_true")  # BLOCKED + OWNER-DECISION without an id (full format)
    p.add_argument("--question", default="")             # the question text of the decision
    p.add_argument("--deferred", default="")             # a DEFERRED-OWNER line
    p.add_argument("--keep-quoted", action="store_true")  # v4-fix2: keep the "> " lines of §3 (an applied decision block)
    p.add_argument("--tasks-md", default="")
    p.add_argument("--id", default="")
    a = p.parse_args()

    if a.cmd == "init":
        write(a.path, build(a.task, a.base, a.status, a.migration, a.decision))
        return
    doc = Doc(a.path)
    if a.cmd == "exec-report":
        s, e = doc.section_bounds(3)
        body = ["لا مساس بمناطق حساسة.", "", "الالتزام: `feat(027): task N - fake`.", "", "| البوابة | النتيجة |", "|---|---|", "| G1 | OK |"]
        q = a.question or "هل نعدّل التأكيد في `src/base.py:1` ليتسع للأداة الجديدة؟"
        full = ["- ما وجدته: `src/base.py:1` يثبت العدد 10 والمهمة تضيف أداة (مخرج git.exe grep).", "- الخيارات: (أ) تعديل السطر وحده. (ب) تغيير tasks.md.",
                "- الموصى به: (أ) — التعديل محصور في سطر واحد.", "- الأثر إن اختير غيره: إعادة تخطيط المهمة.", "- الملفات المعنية: `src/base.py:1`.", "- حساس: لا"]
        if a.decision_full or a.decision_noid:
            head = f"OWNER-DECISION: {a.decision_full} — {q}" if a.decision_full else f"OWNER-DECISION — {q}"
            body = ["BLOCKED: الاختبار الأحمر لا يمر.", "", head, *full, "", *body]
        elif a.decision_incomplete:
            body = ["BLOCKED: الاختبار الأحمر لا يمر.", "", f"OWNER-DECISION: {a.decision_incomplete} — {q}", "", *body]
        elif a.blocked and a.decision_id:
            body = ["BLOCKED: الاختبار الأحمر لا يمر.", "",
                    f"OWNER-DECISION: {a.decision_id} — هل نعدّل التأكيد في `src/base.py:1` ليتسع للأداة الجديدة؟",
                    "- (أ) الموصى به: تعديل السطر وحده.", "- (ب) تغيير tasks.md.", "", *body]
        elif a.blocked:
            body = ["BLOCKED: الاختبار الأحمر لا يمر.", *body]
        if a.stop_point and a.stop_text:
            extra = []
            if a.stop_decision:
                extra = ["", f"OWNER-DECISION: {a.stop_decision} — هل نكمل الخطوة التالية كما في الخطة؟", "- (أ) الموصى به: نكمل.", "- (ب) نتوقف."]
            body = [f"STOP-POINT: {a.stop_point} — {a.stop_text}", *extra, "", *body]
        elif a.stop_point:
            body = [f"**STOP-POINT: {a.stop_point}** — قبل `migrate_schemas`.", "", "```sql", a.sql or 'ALTER TABLE "documents_x" ADD COLUMN "y" integer DEFAULT 0 NOT NULL;', "```", *body]
        if a.deferred:
            body = [*body, "", f"DEFERRED-OWNER: DO-8.1 — {a.deferred}"]
        if a.keep_quoted:
            kept = [ln for ln in doc.lines[s:e] if ln.startswith(">")]
            body = [*kept, "", *body] if kept else body
        doc.lines[s:e] = ["", *body, ""]
        idx, _ = doc.status_lines()[0]
        doc.lines[idx] = "**Status:** ready_for_review" if a.bad_status else "STATUS: READY_FOR_REVIEW"
        s5, e5 = doc.section_bounds(5)
        doc.lines.insert(e5, "| 2026-11-26 | Code | من `READY_FOR_CODE` إلى `READY_FOR_REVIEW` | fake |")
        doc.write()
        return
    if a.cmd == "complete":        # v4: the completion session fills the playbook §5 fields under OWNER-DECISION: <id>
        for i, ln in enumerate(doc.lines):
            if ln.startswith(f"OWNER-DECISION: {a.id}"):
                doc.lines[i + 1:i + 1] = ["- ما وجدته: `src/base.py:1` يثبت العدد 10 (git.exe grep).", "- الخيارات: (أ) تعديل السطر. (ب) لا.",
                                          "- الموصى به: (أ) — سطر واحد.", "- الأثر إن اختير غيره: إعادة تخطيط.", "- الملفات المعنية: `src/base.py:1`.", "- حساس: لا"]
                break
        doc.write()
        return
    if a.cmd == "idfix":           # v4: the id repair session
        for i, ln in enumerate(doc.lines):
            if ln.startswith("OWNER-DECISION — "):
                doc.lines[i] = ln.replace("OWNER-DECISION — ", f"OWNER-DECISION: {a.id} — ", 1)
                break
        doc.write()
        return
    if a.cmd == "tick":            # v4: every item of the current task in tasks.md becomes [x]
        info = doc.read()
        lines = open(a.tasks_md, encoding="utf-8").read().split("\n")
        inside = False
        for i, ln in enumerate(lines):
            if ln.startswith("## "):
                inside = ln.startswith(f"## المهمة {info['task_no']} ")
            elif inside and ln.startswith("- [ ]"):
                lines[i] = "- [x]" + ln[5:]
        open(a.tasks_md, "w", encoding="utf-8").write("\n".join(lines))
        return
    if a.cmd == "p5-cleared-v4":   # v4: keep the P5-APPROVED-BY-* line, add P5-CLEARED-BY-GUARD under it
        s, e = doc.section_bounds(3)
        for i in range(s, e):
            if doc.lines[i].startswith("P5-APPROVED-BY-") or "STOP-POINT: P-5" in doc.lines[i]:
                if "STOP-POINT: P-5" in doc.lines[i]:
                    doc.lines[i] = f"P5-CLEARED-BY-GUARD: documents/0004 (run {a.run})"
                else:
                    doc.lines.insert(i + 1, f"P5-CLEARED-BY-GUARD: documents/0004 (run {a.run}) — البروفة على قاعدة الاختبار ثم التطوير.")
                break
        idx, _ = doc.status_lines()[0]
        doc.lines[idx] = "STATUS: READY_FOR_REVIEW"
        doc.write()
        return
    if a.cmd == "fix-status":
        for i, ln in enumerate(doc.lines):
            if "status" in ln.lower() and i < 8:
                doc.lines[i] = "STATUS: READY_FOR_REVIEW"
                break
        doc.write()
        return
    if a.cmd == "p5-cleared":
        s, e = doc.section_bounds(3)
        done = False
        for i in range(s, e):
            if "STOP-POINT: P-5" in doc.lines[i]:
                doc.lines[i] = f"P5-CLEARED-BY-GUARD: documents/0004 (run {a.run}) — migrate_schemas على التطوير، العكس على الاختبار."
                done = True
        if not done:      # v4: an owner approval line instead of the stop point ⇒ the clearance goes under it
            for i in range(s, e):
                if doc.lines[i].startswith("P5-APPROVED-BY-"):
                    doc.lines.insert(i + 1, f"P5-CLEARED-BY-GUARD: documents/0004 (run {a.run})")
                    break
        idx, _ = doc.status_lines()[0]
        doc.lines[idx] = "STATUS: READY_FOR_REVIEW"
        doc.write()
        return
    if a.cmd == "review":
        info = doc.read()
        log_rows = doc.section(5)
        if a.verdict == "fix":
            idx, _ = doc.status_lines()[0]
            doc.lines[idx] = "STATUS: NEEDS_FIX"
            for i, ln in enumerate(doc.lines[:8]):
                m = re.search(r"الجولة:\s*(\d+)", ln)
                if m:
                    doc.lines[i] = ln.replace(f"الجولة: {m.group(1)}", f"الجولة: {int(m.group(1)) + 1}")
            s, e = doc.section_bounds(4)
            doc.lines[s:e] = ["", "الحكم: NEEDS_FIX", "", "- F-1: `src/task.py:1` — أعد التسمية؛ البوابة G1.", ""]
            doc.write()
            return
        if a.verdict == "idle":
            write(a.path, f"# HANDOFF — 027-x · لا مهمة نشطة\n\nSTATUS: IDLE\n\n## 5. السجل\n\n" + "\n".join(log_rows) + "\n")
            return
        status = "READY_FOR_REVIEW" if a.verdict == "decision" else "READY_FOR_CODE"
        text = build(a.task, a.base, status, a.migration, a.decision if a.verdict == "decision" else "")
        text = text.replace("| 2026-11-26 | Desktop | تجهيز المهمة", "\n".join(ln for ln in log_rows if ln.startswith("|") and not ln.startswith("|---") and "الوقت" not in ln) + "\n| 2026-11-26 | Desktop | تجهيز المهمة", 1)
        write(a.path, text)
        return
    raise SystemExit(f"unknown cmd {a.cmd}")


if __name__ == "__main__":
    main()
