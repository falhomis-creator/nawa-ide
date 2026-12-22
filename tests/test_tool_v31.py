#!/usr/bin/env python3
"""v3.1 tests for bin/handoff_tool.py (owner delegation) — run with:  python3 -m unittest -v tests.test_tool_v31  (from ~/claude-hub)

Temporary folders only; Linux git in a temporary repo for set-base / --set-base; nothing inside /mnt/c/sharwa-platform.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("HANDOFF_TOOL", os.path.join(os.path.dirname(HERE), "bin", "handoff_tool.py"))
GIT = shutil.which("git")
RL_FALSE = {k: False for k in ("push_force_history", "sharwa_db", "regression_bypass", "test_removed_or_skipped",
                               "baseline_lowered", "live_calls", "protected_paths")}
TASK_KEY = "# HANDOFF — 027-x · المهمة 8: مهمة وهمية 8"

DOC = """# HANDOFF — 027-x · المهمة 8: مهمة وهمية 8

STATUS: {status}
الجولة: 1 · الفرع: `main` · القاعدة: `{base}`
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
        self.tmp = tempfile.mkdtemp(prefix="v31-tool-")
        self.h = os.path.join(self.tmp, "HANDOFF.md")
        self.log = os.path.join(self.tmp, "decisions.jsonl")
        open(os.path.join(self.tmp, "evidence.py"), "w").write("x = 1\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_doc(self, status="READY_FOR_REVIEW", s3="(فارغ)", s4="", base="1234abcd"):
        text = DOC.format(status=status, s3=s3, s4=s4, base=base).replace("\n", "\r\n")
        open(self.h, "wb").write(text.encode("utf-8"))

    def tool(self, *args, git="git"):
        p = subprocess.run([sys.executable, "-I", TOOL, "--repo", self.tmp, "--handoff", self.h, "--git", git, *args],
                           capture_output=True, timeout=60)
        out = p.stdout.decode("utf-8", "replace").strip()
        try:
            data = json.loads(out.splitlines()[-1]) if out else {}
        except ValueError:
            data = {"_raw": out}
        return p.returncode, data

    def verdict(self, dec_id, **over):
        v = {"id": dec_id, "level": 1, "class": "non-critical", "verdict": "APPROVE", "decision_ar": "قرار",
             "rationale_ar": "مبرر", "evidence": [{"file": "evidence.py", "loc": "1"}], "constraints": ["قيد"],
             "set_base": None, "sensitive": False, "memory_line_ar": "", "red_lines": dict(RL_FALSE)}
        v.update(over)
        path = os.path.join(self.tmp, f"v-{dec_id}.json")
        json.dump(v, open(path, "w", encoding="utf-8"), ensure_ascii=False)
        return path

    def nxt(self, status="READY_FOR_CODE"):
        path = os.path.join(self.tmp, "next.json")
        json.dump({"status": status, "before_tag_exists": False, "commits_since_before": 0, "commits_since_base": 0}, open(path, "w"))
        return path

    def apply(self, dec_id, by="AUTO-OPUS", level=1, section=4, extra=()):
        args = ["apply-decision", "--id", dec_id, "--by", by, "--level", str(level), "--section", str(section),
                "--model-tag", "OPUS" if by == "AUTO-OPUS" else "FABLE", "--model-name", "m",
                "--verdict-json", self.verdict(dec_id, level=level), "--decisions-log", self.log, "--run-id", "t",
                "--hold-status-while-pending", *extra]
        if section == 4:
            args += ["--next-status-json", self.nxt()]
        return self.tool(*args)

    def read(self):
        return self.tool("read")[1]

    def markers(self, n):
        return self.tool("markers", "--section", str(n))[1]

    def records(self):
        try:
            return [json.loads(x) for x in open(self.log, encoding="utf-8") if x.strip()]
        except FileNotFoundError:
            return []


class DelegatedApply(Base):
    def test_T7_two_decisions_status_held_then_changed(self):
        self.write_doc(s4="OWNER-DECISION: E-8.1 — سؤال أول\nنص.\n\nOWNER-DECISION: E-8.2 — سؤال ثانٍ\nنص.")
        rc, d = self.apply("E-8.1")
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.read()["status"], "READY_FOR_REVIEW")
        self.assertEqual(self.markers(4)["decision_ids"], ["E-8.2"])
        rc, d = self.apply("E-8.2")
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.read()["status"], "READY_FOR_CODE")
        recs = self.records()
        self.assertEqual([r["id"] for r in recs], ["E-8.1", "E-8.2"])
        self.assertTrue(recs[0]["status_held"])
        self.assertEqual(recs[0]["by"], "AUTO-OPUS")
        self.assertIs(recs[0]["delegated"], True)
        self.assertEqual(recs[0]["level"], 1)
        text = open(self.h, encoding="utf-8").read()
        self.assertIn("| AUTO-OPUS | قرار مفوَّض `E-8.1`", text)
        self.assertIn("اعتُمد بتفويض المالك (AUTO-OPUS E-8.1)", text)
        self.assertNotIn("اعتمده المالك", text)
        self.assertIn("\r\n", open(self.h, "rb").read().decode())

    def test_T6_section3_closes_both_lines(self):
        self.write_doc(s3="BLOCKED: الاختبار الأحمر.\n\nOWNER-DECISION: X-8.1 — هل نعدّل؟\n- (أ) نعم")
        rc, d = self.apply("X-8.1", section=3)
        self.assertEqual(rc, 0, d)
        m3 = self.markers(3)
        self.assertFalse(m3["blocked"])
        self.assertFalse(m3["owner_decision"])
        self.assertTrue(m3["resolved_blocked"])
        self.assertEqual(self.read()["status"], "READY_FOR_CODE")
        text = open(self.h, encoding="utf-8").read()
        self.assertIn("AUTO-DECIDED-OPUS (BLOCKED): X-8.1: الاختبار الأحمر.", text)
        self.assertIn("AUTO-DECIDED-OPUS: X-8.1 — هل نعدّل؟", text)
        r = self.records()[-1]
        self.assertEqual((r["section"], r["marker"], len(r["closed_markers"])), (3, "BLOCKED", 2))

    def test_T12_blocked_without_id_generated(self):
        self.write_doc(s3="BLOCKED: لا معرّف هنا.")
        rc, g = self.tool("gen-id", "--id-prefix", "AB", "--decisions-log", self.log)
        self.assertEqual((rc, g["id"]), (0, "AB-8.1"))
        rc, d = self.apply("AB-8.1", section=3)
        self.assertEqual(rc, 0, d)
        self.assertFalse(self.markers(3)["blocked"])
        self.assertIn("AUTO-DECIDED-OPUS (BLOCKED): AB-8.1: لا معرّف هنا.", open(self.h, encoding="utf-8").read())
        rc, g = self.tool("gen-id", "--id-prefix", "AB", "--decisions-log", self.log)
        self.assertEqual(g["id"], "AB-8.2")

    def test_T15_postcondition_fails_nothing_written(self):
        # the same id open in §3 and §4: closing §4 leaves it open ⇒ refused, no byte written anywhere
        self.write_doc(s3="OWNER-DECISION: X-8.1 — في §3", s4="OWNER-DECISION: X-8.1 — في §4")
        open(self.log, "wb").write(b'{"id": "OLD-1", "spec": "027-x"}\n')
        before = (sha(self.h), sha(self.log))
        rc, d = self.apply("X-8.1", section=4)
        self.assertNotEqual(rc, 0)
        self.assertIn("post-condition failed", d.get("error", ""))
        self.assertEqual((sha(self.h), sha(self.log)), before)

    def test_red_lines_required(self):
        self.write_doc(s4="OWNER-DECISION: E-8.1 — سؤال")
        before = (sha(self.h), sha(self.log))
        vj = self.verdict("E-8.1", red_lines={**RL_FALSE, "sharwa_db": True})
        rc, d = self.tool("apply-decision", "--id", "E-8.1", "--by", "AUTO-OPUS", "--level", "1", "--section", "4",
                          "--verdict-json", vj, "--next-status-json", self.nxt(), "--decisions-log", self.log, "--run-id", "t")
        self.assertNotEqual(rc, 0)
        self.assertEqual((sha(self.h), sha(self.log)), before)

    def test_old_auto_path_unchanged(self):
        self.write_doc(s4="OWNER-DECISION: E-8.1 — سؤال\n\nOWNER-DECISION: E-8.2 — آخر")
        vj = self.verdict("E-8.1")
        rc, d = self.tool("apply-decision", "--id", "E-8.1", "--model-tag", "OPUS", "--model-name", "opus", "--verdict-json", vj,
                          "--next-status-json", self.nxt(), "--decisions-log", self.log, "--run-id", "t")
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.read()["status"], "READY_FOR_CODE")     # v3 behaviour kept without the new flags
        self.assertNotIn("by", self.records()[-1])


class OwnerBlocked(Base):
    def test_owner_blocked_closes_companion_decision(self):
        self.write_doc(s3="BLOCKED: X-8.1 الاختبار الأحمر.\n\nOWNER-DECISION: X-8.1 — هل نعدّل؟")
        txt = os.path.join(self.tmp, "owner.txt")
        open(txt, "w", encoding="utf-8").write("أعتمد (أ).")
        line = next(m["line"] for m in self.markers(3)["markers"] if m["kind"] == "BLOCKED")
        rc, d = self.tool("apply-decision", "--by", "owner", "--id", "X-8.1", "--line", str(line), "--status", "READY_FOR_CODE",
                          "--text-file", txt, "--decisions-log", self.log, "--run-id", "hub")
        self.assertEqual(rc, 0, d)
        m3 = self.markers(3)
        self.assertFalse(m3["blocked"])
        self.assertFalse(m3["owner_decision"], m3)
        self.assertTrue(m3["resolved_blocked"])
        self.assertEqual(self.records()[-1]["closed_markers"][0]["kind"], "OWNER-DECISION")


class Counting(Base):
    def test_T8_count_since_owner(self):
        self.write_doc(s4="OWNER-DECISION: E-8.1 — سؤال")
        rows = [{"task_key": TASK_KEY, "by": "AUTO-OPUS", "id": "Z-8.1"}, {"task_key": TASK_KEY, "model_tag": "FABLE", "id": "Z-8.2"},
                {"task_key": "other", "by": "AUTO-OPUS", "id": "Z-9.1"}, {"task_key": TASK_KEY, "by": "AUTO-RULE", "id": "BASE-8.1"},
                {"task_key": TASK_KEY, "by": "AUTO-FABLE", "id": "Z-8.3"}]
        open(self.log, "w", encoding="utf-8").write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        cnt = lambda: self.tool("decision-count", "--task-key", TASK_KEY, "--auto-since-owner", "--decisions-log", self.log)[1]["count"]
        self.assertEqual(cnt(), 3)
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"task_key": TASK_KEY, "by": "owner", "id": "Z-8.9"}, ensure_ascii=False) + "\n")
        self.assertEqual(cnt(), 0)
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"task_key": TASK_KEY, "by": "AUTO-OPUS", "id": "Z-8.10"}, ensure_ascii=False) + "\n")
        self.assertEqual(cnt(), 1)


class VerdictCheck(Base):
    def vc(self, lvl, **over):
        return self.tool("verdict-check", "--verdict", self.verdict("E-8.1", **over), "--id", "E-8.1", "--delegate", "--level", str(lvl))[1]

    def test_T9_red_lines(self):
        self.assertTrue(self.vc(1)["approve"])
        self.assertFalse(self.vc(1, red_lines={**RL_FALSE, "sharwa_db": True})["approve"])
        d = self.vc(2, red_lines=None)
        self.assertFalse(d["approve"])
        self.assertIn("red_lines missing", d["problems"])
        part = dict(RL_FALSE); del part["live_calls"]
        self.assertIn("red_lines.live_calls missing", self.vc(2, red_lines=part)["problems"])
        self.assertFalse(self.vc(1, constraints=[])["approve"])
        self.assertFalse(self.vc(1, evidence=[])["approve"])
        self.assertFalse(self.vc(1, **{"class": "critical"})["approve"])      # level 1 raising the class ⇒ escalation
        self.assertTrue(self.vc(2, **{"class": "critical", "level": 2})["approve"])
        self.assertEqual(self.vc(1, verdict="ESCALATE")["verdict"], "ESCALATE")
        self.assertFalse(self.vc(1, verdict="ESCALATE")["approve"])

    def test_without_delegate_unchanged(self):
        d = self.tool("verdict-check", "--verdict", self.verdict("E-8.1", verdict="ESCALATE"), "--id", "E-8.1")[1]
        self.assertEqual(d["verdict"], "INVALID")


@unittest.skipUnless(GIT, "no git on PATH")
class SetBase(Base):
    def g(self, *a):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        return subprocess.run([GIT, *a], cwd=self.tmp, capture_output=True, text=True, env=env, check=True).stdout.strip()

    def test_T11_set_base(self):
        self.g("init", "-q", "-b", "main")
        self.g("add", "evidence.py"); self.g("commit", "-q", "-m", "c1")
        old = self.g("rev-parse", "--short=8", "HEAD")
        open(os.path.join(self.tmp, "b.py"), "w").write("y\n")
        self.g("add", "b.py"); self.g("commit", "-q", "-m", "c2")
        new = self.g("rev-parse", "--short=8", "HEAD")
        self.write_doc(status="READY_FOR_CODE", base=old)
        before = sha(self.h)
        rc, d = self.tool("set-base", "--base", old, "--tag", "rp/x-after", "--old", old, "--decisions-log", self.log, "--run-id", "t")
        self.assertNotEqual(rc, 0)                                   # --base must be HEAD
        self.assertEqual(sha(self.h), before)
        rc, d = self.tool("set-base", "--base", new, "--tag", "rp/x-after", "--old", old, "--decisions-log", self.log, "--run-id", "t")
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.read()["base"], new)
        self.assertEqual(self.read()["status"], "READY_FOR_CODE")
        r = self.records()[-1]
        self.assertEqual((r["id"], r["by"], r["model"], r["old_base"], r["new_base"], r["tag"]), ("BASE-8.1", "AUTO-RULE", None, old, new, "rp/x-after"))
        self.assertIn("| AUTO-RULE |", open(self.h, encoding="utf-8").read())
        self.assertEqual(self.tool("decision-count", "--task-key", TASK_KEY, "--auto-since-owner", "--decisions-log", self.log)[1]["count"], 0)

    def test_apply_with_set_base_must_be_head(self):
        self.g("init", "-q", "-b", "main")
        self.g("add", "evidence.py"); self.g("commit", "-q", "-m", "c1")
        head = self.g("rev-parse", "--short=8", "HEAD")
        self.write_doc(s3="BLOCKED: القاعدة قديمة.", base="1234abcd")
        before = sha(self.h)
        rc, d = self.apply("AB-8.1", by="AUTO-FABLE", level=2, section=3, extra=("--set-base", "deadbeef"))
        self.assertNotEqual(rc, 0)
        self.assertEqual(sha(self.h), before)
        rc, d = self.apply("AB-8.1", by="AUTO-FABLE", level=2, section=3, extra=("--set-base", head))
        self.assertEqual(rc, 0, d)
        self.assertEqual(self.read()["base"], head)
        self.assertEqual(self.records()[-1]["set_base"], head)


class DecisionText(Base):
    def test_section3_whole(self):
        self.write_doc(s3="BLOCKED: سطر.\n" + "\n".join(f"سطر {i}" for i in range(300)))
        t = self.tool("decision-text", "--id", "AB-8.1", "--section", "3", "--field", "text")
        rc, d = self.tool("decision-text", "--id", "AB-8.1", "--section", "3")
        self.assertEqual(rc, 0)
        self.assertTrue(d["text"].startswith("BLOCKED: سطر."))
        self.assertLessEqual(len(d["text"].split("\n")), 250)


if __name__ == "__main__":
    unittest.main()
