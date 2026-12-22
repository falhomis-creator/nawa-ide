#!/usr/bin/env python3
"""v3.2 tests for bin/handoff_tool.py — run with:  python3 -m unittest -v tests.test_tool_v32  (from ~/claude-hub)

The owner's §3 decision fix (T2/T3), delegated STOP-POINTs and the live-call budget, at the tool level.
Temporary folders only; fixtures/handoff_027_t16.md is a snapshot of the real HANDOFF.md (027 task 16, 2026-11-28);
fixtures/v31/handoff_tool.py is the v3.1 tool, for "unchanged" comparisons. Nothing inside /mnt/c/sharwa-platform.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("HANDOFF_TOOL", os.path.join(os.path.dirname(HERE), "bin", "handoff_tool.py"))
TOOL_V31 = os.path.join(HERE, "fixtures", "v31", "handoff_tool.py")
REAL_T16 = os.path.join(HERE, "fixtures", "handoff_027_t16.md")
REAL_E162 = os.path.join(HERE, "fixtures", "handoff_027_t16_e162.md")          # HANDOFF.md at the E-16.2 stop (13:13)
E162_VERDICT = os.path.join(HERE, "fixtures", "e162_fable_verdict.txt")      # .claude/logs/20261128-130625_task16_r1_arbiter.txt
BUDGET_RE = "ميزاني|نداء(ات)?[[:space:]]+(ال)?حي|النداءات الحية|نداءات حية|live[ -]?calls?|budget|--confirm-calls|plan-only"
RL_FALSE = {k: False for k in ("push_force_history", "sharwa_db", "regression_bypass", "test_removed_or_skipped",
                               "baseline_lowered", "live_calls", "protected_paths")}
TASK_KEY = "# HANDOFF — 027-x · المهمة 8: مهمة وهمية 8"
STAMP_RE = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\+[0-9:]+)?)?")

DOC = """# HANDOFF — 027-x · المهمة 8: مهمة وهمية 8

STATUS: {status}
الجولة: 1 · الفرع: `main` · القاعدة: `1234abcd`
الوسمان: `rp/027-08-fake-before` / `rp/027-08-fake-after`
آخر تحديث: 2026-11-26 بواسطة Desktop

## 1. المهمة (المخطط)

نص.

## 3. تقرير المنفّذ (Claude Code)

{s3}

## 4. المراجعة (المراجع)

{s4}

## 5. السجل

| الوقت | من | الانتقال | ملاحظة |
|---|---|---|---|
| 2026-11-26 | Desktop | تجهيز | — |
"""


def sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except FileNotFoundError:
        return "missing"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v32-tool-")
        self.h = os.path.join(self.tmp, "HANDOFF.md")
        self.log = os.path.join(self.tmp, "decisions.jsonl")
        self.txt = os.path.join(self.tmp, "owner.txt")
        open(self.txt, "w", encoding="utf-8").write("أعتمد الخيار (ب).\n")
        open(os.path.join(self.tmp, "evidence.py"), "w").write("x = 1\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_doc(self, status="READY_FOR_REVIEW", s3="(فارغ)", s4="", path=None):
        text = DOC.format(status=status, s3=s3, s4=s4).replace("\n", "\r\n")
        open(path or self.h, "wb").write(text.encode("utf-8"))

    def tool(self, *args, tool=TOOL, handoff=None):
        p = subprocess.run([sys.executable, "-I", tool, "--repo", self.tmp, "--handoff", handoff or self.h, "--git", "git", *args],
                           capture_output=True, timeout=60)
        out = p.stdout.decode("utf-8", "replace").strip()
        try:
            data = json.loads(out.splitlines()[-1]) if out else {}
        except ValueError:
            data = {"_raw": out}
        return p.returncode, data

    def text(self):
        return open(self.h, "rb").read().decode("utf-8").replace("\r\n", "\n")

    def records(self):
        try:
            return [json.loads(x) for x in open(self.log, encoding="utf-8") if x.strip()]
        except FileNotFoundError:
            return []

    def owner(self, line, dec_id, status="READY_FOR_CODE", **kw):
        args = ["apply-decision", "--by", "owner", "--id", dec_id, "--status", status, "--text-file", self.txt,
                "--decisions-log", kw.get("log", self.log), "--run-id", "hub"]
        if line:
            args += ["--line", str(line)]
        return self.tool(*args, tool=kw.get("tool", TOOL), handoff=kw.get("handoff"))

    def verdict(self, dec_id, **over):
        v = {"id": dec_id, "level": 2, "class": "critical", "verdict": "APPROVE", "decision_ar": "قرار",
             "rationale_ar": "مبرر", "evidence": [{"file": "evidence.py", "loc": "1"}], "constraints": ["قيد"],
             "set_base": None, "sensitive": False, "memory_line_ar": "", "red_lines": dict(RL_FALSE)}
        v.update(over)
        p = os.path.join(self.tmp, f"v_{dec_id}.json")
        json.dump(v, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        return p

    def vc(self, dec_id, level=2, cap=None, **over):
        over.setdefault("level", level)
        p = self.verdict(dec_id, **over)
        args = ["verdict-check", "--verdict", p, "--id", dec_id, "--floor", "critical" if level == 2 else "non-critical",
                "--delegate", "--level", str(level)]
        if cap is not None:
            args += ["--budget-cap", str(cap)]
        return self.tool(*args)[1]

    def delegated(self, dec_id, by="AUTO-FABLE", level=2, marker="", budget=None, **over):
        args = ["apply-decision", "--id", dec_id, "--section", "3", "--by", by, "--level", str(level),
                "--model-tag", "FABLE" if by == "AUTO-FABLE" else "OPUS", "--model-name", "m", "--verdict-json",
                self.verdict(dec_id, level=level, **over), "--decisions-log", self.log, "--run-id", "r1", "--hold-status-while-pending"]
        if marker:
            args += ["--marker", marker]
        if budget is not None:
            args += ["--budget", "--live-call-cap", str(budget[0]), "--budget-used-before", str(budget[1])]
        return self.tool(*args)

    def add_record(self, **r):
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


class T2RealHandoff(Base):
    """T2: the owner's Hub decision on OWNER-DECISION: E-16.1, line 107 of §3 of the real task-16 HANDOFF.md."""

    def setUp(self):
        super().setUp()
        shutil.copy(REAL_T16, self.h)

    def test_v31_tool_fails_as_reported(self):
        rc, d = self.owner(107, "E-16.1", tool=TOOL_V31)
        self.assertEqual(rc, 3)
        self.assertEqual(d.get("error"), "no open marker for E-16.1 on line 107")

    def test_owner_decides_e161(self):
        before = self.text().split("\n")
        self.assertTrue(before[106].startswith("OWNER-DECISION: E-16.1 —"))
        rc, d = self.owner(107, "E-16.1")
        self.assertEqual(rc, 0, d)
        self.assertEqual((d["section"], d["marker"]), (3, "OWNER-DECISION"))
        lines = self.text().split("\n")
        self.assertEqual(lines[106], before[106].replace("OWNER-DECISION: E-16.1", "OWNER-DECIDED: E-16.1", 1))
        blk = next(i for i, x in enumerate(lines) if x.startswith("> **OWNER-DECIDED: E-16.1** — قرار المالك (عبر Claude Hub، "))
        heading = lines.index("### خرج `--plan-only` كاملاً")
        last_option = max(i for i, x in enumerate(lines[:heading]) if x.startswith("- **"))
        self.assertTrue(106 < last_option < blk < heading, (last_option, blk, heading))
        s3 = lines.index("## 3. تقرير المنفّذ (Claude Code)")
        s4 = lines.index("## 4. المراجعة (المراجع)")
        self.assertTrue(s3 < blk < s4)
        self.assertIn("> أعتمد الخيار (ب).", lines[blk + 1])
        self.assertTrue(any("| المالك | قرار المالك `E-16.1` (OWNER-DECISION) ⇒ `READY_FOR_CODE` |" in x for x in lines))
        recs = self.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual((recs[0]["id"], recs[0]["by"], recs[0]["section"], recs[0]["marker"]), ("E-16.1", "owner", 3, "OWNER-DECISION"))
        for sec in (3, 4):
            m = self.tool("markers", "--section", str(sec))[1]
            self.assertEqual((m["blocked"], m["stop_point"], m["owner_decision"]), (False, False, False), sec)
        self.assertEqual(self.tool("read")[1]["status"], "READY_FOR_CODE")
        self.assertEqual(lines.count("STATUS: READY_FOR_CODE"), 1)
        self.assertTrue(self.tool("markers", "--section", "3")[1]["resolved_section3"])
        crlf = lambda p: b"\r\n" in open(p, "rb").read()
        self.assertEqual(crlf(self.h), crlf(REAL_T16), "line endings kept")

    def test_wrong_id_refused_nothing_written(self):
        h0 = sha(self.h)
        rc, d = self.owner(107, "E-16.2")
        self.assertEqual(rc, 3)
        self.assertIn("has id E-16.1", d["error"])
        self.assertEqual(sha(self.h), h0)
        self.assertEqual(self.records(), [])


class T3Section4Unchanged(Base):
    """T3: an OWNER-DECISION of §4 from the Hub behaves exactly as in v3.1 (text and record, timestamps masked)."""

    S4 = "**OWNER-DECISION: E-8.1 — هل تعتمد تعديل `test_registry`؟**\nالتعديل محصور في سطر واحد.\n\n### بعده\nنص."

    def run_both(self, line):
        out = {}
        for name, tool in (("v31", TOOL_V31), ("v32", TOOL)):
            h = os.path.join(self.tmp, f"H_{name}.md")
            log = os.path.join(self.tmp, f"d_{name}.jsonl")
            self.write_doc(s4=self.S4, path=h)
            rc, d = self.owner(line, "E-8.1", tool=tool, handoff=h, log=log)
            self.assertEqual(rc, 0, (name, d))
            rec = json.loads(open(log, encoding="utf-8").read().strip())
            for k in ("ts", "section"):
                rec.pop(k, None)
            out[name] = (STAMP_RE.sub("T", open(h, "rb").read().decode("utf-8")), rec)
        return out

    def test_by_id_identical(self):
        o = self.run_both(0)
        self.assertEqual(o["v32"], o["v31"])

    def test_by_line_identical(self):
        o = self.run_both(18)
        self.assertEqual(o["v32"], o["v31"])

    def test_blocked_in_section4_refused(self):
        self.write_doc(s4="BLOCKED: E-8.1 — لا يُقرَّر هنا.")
        h0 = sha(self.h)
        rc, d = self.owner(18, "E-8.1")
        self.assertEqual(rc, 3)
        self.assertIn("BLOCKED is not decided in section 4", d["error"])
        self.assertEqual(sha(self.h), h0)


class OwnerSection3(Base):
    def test_stop_point_closes_companion(self):
        self.write_doc(s3="STOP-POINT: P-2 — عُرضت الخطة.\n\nOWNER-DECISION: P-2 — اعتماد الخطة؟\n- (أ) نعم.")
        rc, d = self.owner(14, "P-2")
        self.assertEqual(rc, 0, d)
        t = self.text()
        self.assertIn("OWNER-DECIDED (STOP-POINT): P-2 — عُرضت الخطة.", t)
        self.assertIn("OWNER-DECIDED: P-2 — اعتماد الخطة؟", t)
        self.assertEqual(d["closed_extra"], [16])
        self.assertEqual(self.records()[0]["closed_markers"][0]["kind"], "OWNER-DECISION")

    def test_postcondition_same_id_open_in_section4(self):
        self.write_doc(s3="OWNER-DECISION: E-8.1 — سؤال؟", s4="OWNER-DECISION: E-8.1 — السؤال نفسه في §4؟")
        h0 = sha(self.h)
        rc, d = self.owner(14, "E-8.1")
        self.assertEqual(rc, 3)
        self.assertIn("post-condition failed, nothing written", d["error"])
        self.assertIn("still open in section 4", d["error"])
        self.assertEqual(sha(self.h), h0)
        self.assertEqual(self.records(), [])


class Budget(Base):
    def setUp(self):
        super().setUp()
        self.write_doc(status="READY_FOR_CODE", s3="OWNER-DECISION: E-8.1 — اعتماد عدد النداءات الحية؟\n- (أ) 329.\n- (ب) 534.")

    def good(self, n=534):
        return {"live_calls_approved": n, "decision_ar": f"اعتماد {n} نداءً حياً", "constraints": [f"--confirm-calls {n}", "تجاوز ⇒ BLOCKED"]}

    def test_verdict_check(self):
        self.assertTrue(self.vc("E-8.1", cap=600, **self.good())["approve"])
        self.assertTrue(self.vc("E-8.1", cap=534, **self.good())["approve"])
        r = self.vc("E-8.1", cap=600, **self.good(700))
        self.assertFalse(r["approve"]); self.assertIn("budget 700 exceeds the available 600", r["budget_problem"])
        r = self.vc("E-8.1", cap=66, **self.good(100))
        self.assertIn("budget 100 exceeds the available 66", r["budget_problem"])
        r = self.vc("E-8.1", cap=600, decision_ar="اعتماد الخيار (ب)", constraints=["--confirm-calls 534"], live_calls_approved=534)
        self.assertIn("not written in decision_ar", r["budget_problem"])
        r = self.vc("E-8.1", cap=600, decision_ar="اعتماد 534", constraints=["قيد"], live_calls_approved=534)
        self.assertIn("not written in any constraint", r["budget_problem"])
        for bad in (None, -3, "534", True, 53.4):
            over = self.good(); over["live_calls_approved"] = bad
            if bad is None:
                over.pop("live_calls_approved")
            self.assertIn("without an integer live_calls_approved >= 0", self.vc("E-8.1", cap=600, **over)["budget_problem"], bad)
        # the literal check is a whole number: 534 is not found inside 5340
        r = self.vc("E-8.1", cap=600, live_calls_approved=534, decision_ar="اعتماد 5340", constraints=["--confirm-calls 534"])
        self.assertIn("not written in decision_ar", r["budget_problem"])
        rl = dict(RL_FALSE); rl["live_calls"] = True
        self.assertFalse(self.vc("E-8.1", cap=600, red_lines=rl, **self.good())["approve"])

    def test_verdict_check_level1_and_outside_budget(self):
        r = self.vc("E-8.1", level=1, **dict(self.good(), **{"class": "non-critical"}))
        self.assertFalse(r["approve"]); self.assertTrue(r["live_calls_requested"])
        self.assertIn("live_calls_approved is set outside a budget decision", " ".join(r["problems"]))
        r = self.vc("E-8.1", level=1, cap=600, **dict(self.good(), **{"class": "non-critical"}))
        self.assertIn("a live-call budget is decided at level 2 (Fable) only", r["problems"])
        r = self.vc("E-8.1", level=2, **self.good())
        self.assertFalse(r["approve"])

    def test_apply_budget(self):
        rc, d = self.delegated("E-8.1", budget=(600, 0), **self.good())
        self.assertEqual(rc, 0, d)
        t = self.text()
        self.assertIn("AUTO-DECIDED-FABLE: E-8.1 — اعتماد عدد النداءات الحية؟", t)
        self.assertIn("> **النداءات الحية المعتمدة:** 534 — سقف المهمة 600، المعتمد قبله بالتفويض 0، المتاح بعده 66.", t)
        self.assertEqual(self.tool("read")[1]["status"], "READY_FOR_CODE")
        r = self.records()[0]
        self.assertEqual((r["budget"], r["live_calls_approved"], r["live_call_cap"], r["budget_used_before"]), (True, 534, 600, 0))
        u = self.tool("budget-used", "--task-key", TASK_KEY, "--decisions-log", self.log, "--cap", "600")[1]
        self.assertEqual((u["used"], u["available"]), (534, 66))

    def test_apply_budget_refusals_write_nothing(self):
        h0 = sha(self.h)
        cases = [
            (dict(by="AUTO-OPUS", level=1, budget=(600, 0), **dict(self.good(), **{"class": "non-critical"})), "AUTO-FABLE only"),
            (dict(budget=(600, 0), **self.good(700)), "exceeds the available 600"),
            (dict(budget=(600, 10), **self.good()), "differs from decisions.jsonl"),
            (dict(**self.good()), "not a budget decision"),
        ]
        for kw, msg in cases:
            rc, d = self.delegated("E-8.1", **kw)
            self.assertEqual(rc, 3, kw)
            self.assertIn(msg, d["error"], kw)
            self.assertEqual(sha(self.h), h0)
            self.assertEqual(self.records(), [])

    def test_budget_used_sums_fable_only_per_task(self):
        self.add_record(task_key=TASK_KEY, by="AUTO-FABLE", live_calls_approved=534)
        self.add_record(task_key=TASK_KEY, by="AUTO-OPUS", live_calls_approved=50)
        self.add_record(task_key=TASK_KEY, by="owner", live_calls_approved=40)
        self.add_record(task_key="other task", by="AUTO-FABLE", live_calls_approved=300)
        self.add_record(task_key=TASK_KEY, by="AUTO-FABLE", live_calls_approved=True)
        u = self.tool("budget-used", "--task-key", TASK_KEY, "--decisions-log", self.log, "--cap", "600")[1]
        self.assertEqual((u["used"], u["available"], u["decisions"]), (534, 66, 1))
        rc, d = self.delegated("E-8.1", budget=(600, 534), **self.good(100))
        self.assertEqual(rc, 3)
        self.assertIn("budget 100 exceeds the available 66", d["error"])


class ZeroBudgetAndScope(Base):
    """v3.2 fix: live_calls_approved = 0 is a decision without a new budget; classification sees the open decision alone."""

    def test_replay_saved_e162_verdict(self):
        data = json.loads(open(E162_VERDICT, encoding="utf-8").read())
        self.assertEqual(data["live_calls_approved"], 0)
        for ev in data["evidence"]:          # the evidence files exist in the real repo; empty stand-ins here
            f = os.path.join(self.tmp, str(ev["file"]).split(":")[0])
            os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "a").close()
        p = subprocess.run([sys.executable, "-I", TOOL, "--repo", self.tmp, "verdict-check", "--verdict", E162_VERDICT, "--id", "E-16.2",
                            "--floor", "critical", "--delegate", "--level", "2", "--budget-cap", "445"], capture_output=True, timeout=60)
        r = json.loads(p.stdout)
        self.assertEqual((r["approve"], r["budget"], r["live_calls_approved"], r["budget_problem"], r["problems"]), (True, False, 0, "", []))
        p = subprocess.run([sys.executable, "-I", TOOL_V31, "--repo", self.tmp, "verdict-check", "--verdict", E162_VERDICT, "--id", "E-16.2",
                            "--floor", "critical", "--delegate", "--level", "2"], capture_output=True, timeout=60)
        self.assertTrue(json.loads(p.stdout)["approve"], "the v3.1 tool (no budget path) also accepted it")

    def test_zero_needs_no_text_and_fifty_keeps_the_checks(self):
        r = self.vc("E-8.1", cap=600, live_calls_approved=0, decision_ar="قرار بلا نداء", constraints=["قيد"])
        self.assertEqual((r["approve"], r["budget"]), (True, False))
        r = self.vc("E-8.1", cap=0, live_calls_approved=0)
        self.assertTrue(r["approve"], "0 is not checked against the cap")
        good50 = {"live_calls_approved": 50, "decision_ar": "اعتماد 50 نداءً", "constraints": ["--confirm-calls 50"]}
        r = self.vc("E-8.1", cap=600, **good50); self.assertEqual((r["approve"], r["budget"]), (True, True))
        self.assertIn("budget 50 exceeds the available 40", self.vc("E-8.1", cap=40, **good50)["budget_problem"])
        self.assertIn("not written in decision_ar", self.vc("E-8.1", cap=600, **dict(good50, decision_ar="اعتماد"))["budget_problem"])
        self.assertIn("not written in any constraint", self.vc("E-8.1", cap=600, **dict(good50, constraints=["قيد"]))["budget_problem"])

    def test_apply_zero_is_budget_false_not_counted(self):
        self.write_doc(status="READY_FOR_CODE", s3="OWNER-DECISION: E-8.1 — اعتماد عدد النداءات الحية؟")
        self.add_record(task_key=TASK_KEY, by="AUTO-FABLE", live_calls_approved=329)
        rc, d = self.delegated("E-8.1", budget=(600, 329), live_calls_approved=0, decision_ar="لا نداء جديد", constraints=["قيد"])
        self.assertEqual(rc, 0, d)
        self.assertNotIn("النداءات الحية المعتمدة", self.text())
        r = self.records()[-1]
        self.assertEqual((r["budget"], r["live_calls_approved"], r["live_call_cap"], r["budget_used_before"]), (False, 0, 600, 329))
        u = self.tool("budget-used", "--task-key", TASK_KEY, "--decisions-log", self.log, "--cap", "600")[1]
        self.assertEqual((u["used"], u["decisions"]), (329, 1))

    def classify(self, handoff, dec_id, sec=3, marker="OWNER-DECISION", scope="classify"):
        rc, d = self.tool("decision-text", "--section", str(sec), "--id", dec_id, "--scope", scope, "--marker", marker, handoff=handoff)
        self.assertEqual(rc, 0, d)
        f = os.path.join(self.tmp, "cls.txt"); open(f, "w", encoding="utf-8").write(d["text"])
        return d["text"], self.tool("decision-class", "--text-file", f, "--critical-re", BUDGET_RE)[1]["class"]

    def test_real_handoff_e162_is_not_a_budget(self):
        text, cls = self.classify(REAL_E162, "E-16.2", marker="BLOCKED")
        self.assertTrue(text.startswith("OWNER-DECISION: E-16.2 —"))
        self.assertNotIn("BLOCKED:", text); self.assertNotIn("AUTO-DECIDED", text); self.assertNotIn("القرارات المطبَّقة", text)
        self.assertEqual(cls, "non-critical", "budget=0 on the open decision")
        full, cls_full = self.classify(REAL_E162, "E-16.2", marker="BLOCKED", scope="full")
        self.assertEqual(cls_full, "critical", "the whole section 3 (before the fix) matched the budget patterns")
        self.assertIn("### القرارات المطبَّقة", full, "the delegate still gets the whole section")

    def test_scope_rules(self):
        s3 = ("BLOCKED: سبب يذكر النداءات الحية.\n\nOWNER-DECISION: E-8.2 — سؤال نظيف؟\n- (أ) خيار.\n"
              "> اقتباس عن الميزانية.\nAUTO-DECIDED-FABLE: E-8.1 — ميزانية قديمة.\nسطر تحت القرار المحسوم عن budget.\n"
              "\nOWNER-DECIDED: P-2 — قرار ثانٍ.\n\n### القرارات المطبَّقة (تبقى كما هي)\n\nنداءات حية هنا.")
        self.write_doc(s3=s3)
        text, cls = self.classify(self.h, "E-8.2")
        self.assertEqual(text, "OWNER-DECISION: E-8.2 — سؤال نظيف؟\n- (أ) خيار.")
        self.assertEqual(cls, "non-critical")
        text, cls = self.classify(self.h, "AB-8.1", marker="BLOCKED")    # a generated id ⇒ the BLOCKED line itself
        self.assertEqual(text, "BLOCKED: سبب يذكر النداءات الحية.")
        self.assertEqual(cls, "critical")
        self.write_doc(s3="STOP-POINT: T100 — توقف.\n> سطر مقتبس.\nتفصيل.")
        self.assertEqual(self.classify(self.h, "SP-8.1", marker="STOP-POINT")[0], "STOP-POINT: T100 — توقف.\nتفصيل.")
        self.write_doc(s4="**OWNER-DECISION: E-8.5 — سؤال §4؟**\nنص.\n> مقتبس.\n\n### بعده\nآخر.")
        self.assertEqual(self.classify(self.h, "E-8.5", sec=4)[0], "**OWNER-DECISION: E-8.5 — سؤال §4؟**\nنص.")


class StopPoint(Base):
    def test_generated_id_closes_stop_point(self):
        self.write_doc(s3="STOP-POINT: T100 — نقطة توقف مخطَّطة.\n\nتقرير.")
        m = self.tool("markers", "--section", "3")[1]
        self.assertEqual((m["stop_point"], m["stop_point_migration"], m["stop_point_without_id"]), (True, False, True))
        gid = self.tool("gen-id", "--id-prefix", "SP", "--decisions-log", self.log)[1]["id"]
        self.assertEqual(gid, "SP-8.1")
        rc, d = self.delegated(gid, marker="STOP-POINT")
        self.assertEqual(rc, 0, d)
        t = self.text()
        self.assertIn("AUTO-DECIDED-FABLE (STOP-POINT): SP-8.1: T100 — نقطة توقف مخطَّطة.", t)
        self.assertIn("> **الحالة التالية:** `READY_FOR_CODE` — قرار §3 (STOP-POINT) ⇒ READY_FOR_CODE", t)
        m = self.tool("markers", "--section", "3")[1]
        self.assertEqual((m["stop_point"], m["resolved_section3"]), (False, True))
        self.assertEqual(self.records()[0]["marker"], "STOP-POINT")

    def test_companion_same_id(self):
        self.write_doc(s3="STOP-POINT: P-2 — عُرضت الخطة.\n\nOWNER-DECISION: P-2 — نكمل؟\n- (أ) نعم.")
        rc, d = self.delegated("P-2", marker="STOP-POINT")
        self.assertEqual(rc, 0, d)
        t = self.text()
        self.assertIn("AUTO-DECIDED-FABLE (STOP-POINT): P-2 — عُرضت الخطة.", t)
        self.assertIn("AUTO-DECIDED-FABLE: P-2 — نكمل؟", t)
        self.assertEqual(sorted(c["kind"] for c in d["closed"]), ["OWNER-DECISION", "STOP-POINT"])

    def test_migration_stop_point_never_closed(self):
        for s3 in ("STOP-POINT: P-5 — قبل التطبيق.", "STOP-POINT: T100 — قبل `migrate_schemas`.", "STOP-POINT: P-3 — قبل الهجرة."):
            self.write_doc(s3=s3)
            self.assertTrue(self.tool("markers", "--section", "3")[1]["stop_point_migration"], s3)
            h0 = sha(self.h)
            rc, d = self.delegated("SP-8.1", marker="STOP-POINT")
            self.assertEqual(rc, 3, s3)
            self.assertIn("migration STOP-POINT", d["error"])
            self.assertEqual(sha(self.h), h0)

    def test_two_stop_points_status_held(self):
        self.write_doc(status="READY_FOR_REVIEW", s3="STOP-POINT: P-2 — أولى.\n\nSTOP-POINT: P-3 — ثانية.")
        rc, d = self.delegated("P-2", marker="STOP-POINT")
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.tool("read")[1]["status"], "READY_FOR_REVIEW")
        self.assertEqual(self.tool("markers", "--section", "3")[1]["stop_point_ids"], ["P-3"])
        rc, d = self.delegated("P-3", marker="STOP-POINT")
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.tool("read")[1]["status"], "READY_FOR_CODE")

    def test_blocked_v31_path_unchanged_by_stop_point_code(self):
        self.write_doc(s3="BLOCKED: الاختبار الأحمر.\n\nOWNER-DECISION: X-8.1 — نعدّل؟")
        rc, d = self.delegated("X-8.1", by="AUTO-OPUS", level=1, **{"class": "non-critical"})
        self.assertEqual(rc, 0, d)
        self.assertIn("AUTO-DECIDED-OPUS (BLOCKED): X-8.1: الاختبار الأحمر.", self.text())
        self.assertEqual(self.records()[0]["marker"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
