"""المواصفة 002 — التكامل الشامل (T070…T073)، offline كله: مزوّدون وهميون، مشروع مؤقت، ومسجِّل أوامر.

- EndToEnd: الركائز الخمس معاً على كل مزوّد: مهمة Spec-Kit ← دور Agent ← بطاقة موافقة ← نقطة استرجاع ← تحقق ← تعليم بتأكيد
  ← استرجاع ← تراجع، ثم التراجع عن التعليم. ‎HANDOFF.md‎ و ‎.claude/‎ لا يتغيران.
- ThinkInAgentTurn: فاصل ‎<think>‎ داخل دور بوضع وأدوات (الركيزة 4 مع 1 و 2).
- Regression: بلا ‎agent_mode‎ ولا حقول 002، كل مزوّد يتصرف كما قبلها.
- Boundaries: أحجام الملفات، اتجاه الاستيرادات، ربط الطقوم في البوابة، وخلو الفرع من الأسرار وملفات ‎data/‎.

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_e2e‎
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import unittest
import urllib.parse
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HERE, HUB):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_agent as ta  # noqa: E402
import test_speckit as ts  # noqa: E402
from agent import modes  # noqa: E402

VERIFY_CMD = "python manage.py test ai_actions.tests.test_executor"       # أمر التحقق في قسم المهمة 2 من الـ fixture


class EndToEnd(ts.BridgeBase):
    OLD = "GUARD = False\n"
    NEW_TEXT = "GUARD = True\n"

    def get(self, path, **q):
        st, body = self.e.tc.call(self.app, "GET", path, query=urllib.parse.urlencode(q))
        return st, json.loads(body)

    def flow(self, kind):
        target = self.root / self.NEW
        target.write_text(self.OLD)                                        # ملف قائم: الاسترجاع يعيد محتواه
        opts, src = self.write_call(kind)

        # 1) المعاينة ثم التشغيل بنقرة: دور Agent بموافقة، والسياق يصل النموذج
        st, ctx = self.post("/api/speckit/context", **self.body())
        self.assertEqual((st, ctx["task"]["key"], ctx["items"]), (200, "2", ["T005", "T006"]))
        d, j, cards = self.run_task(**opts)
        uid = d["conversation_uuid"]
        self.assertIsNone(j.error)
        names, system = self.sent(kind, uid, src)
        self.assertIn("# سياق مهمة Spec-Kit", system)
        self.assertIn(modes.system_note("agent"), system)                  # الركيزة 2: تعليمة الوضع مع سياق المهمة
        self.assertIn("Write" if kind == "cli" else "write_file", names)

        # 2) بطاقة الموافقة ثم النقطة قبل أول تعديل
        types = [e["type"] for e in j.events]
        self.assertEqual(len(cards), 1)
        self.assertLess(types.index("tool_approval_required"), types.index("checkpoint_created"))
        self.assertLess(types.index("checkpoint_created"), types.index("tool_end"))
        meta = self.rows(uid)[1]["meta"]
        self.assertEqual((meta["status"], meta["agent_mode"], meta["permission"], meta["checkpoint"]["files"]), ("done", "agent", "ask", 1))
        cp = meta["checkpoint"]["id"]
        if kind == "cli":
            target.write_text(self.NEW_TEXT)                               # claude الوهمي يطلب الإذن ولا يكتب: نكتب ما كان سيكتبه بعد الموافقة
        self.assertEqual(target.read_text(), self.NEW_TEXT)

        # 3) لوحة النقاط والفرق
        st, lst = self.get("/api/agent/checkpoints", conversation=uid)
        self.assertEqual((st, [(i["id"], i["kind"], i["files"]) for i in lst["items"]]), (200, [(cp, "auto", 1)]))
        st, diff = self.get(f"/api/agent/checkpoints/{cp}/diff")
        f = diff["files"][0]
        self.assertEqual((st, f["path"], f["status"] != "unchanged", f["plus"], f["minus"]), (200, self.NEW, True, 1, 1))
        self.assertIn("+GUARD = True", f["diff"])

        # 4) التحقق: الأمر من tasks.md وحده، عبر مسجِّل (لا تنفيذ حقيقي)
        st, v = self.post("/api/speckit/verify", index=0, command=VERIFY_CMD, **self.body())
        self.assertEqual((st, v["command"], v["ok"], self.ran), (200, VERIFY_CMD, True, [VERIFY_CMD]))

        # 5) التعليم بتأكيد المالك: ما اقترحه النموذج (أو T005 يدوياً لـ CLI الوهمي) — بايت واحد يتغير
        result = meta["speckit"]["result"]
        done = result["done"] if result else ["T005"]
        self.assertEqual(done, ["T005"])
        self.assertEqual(self.tasks.read_bytes(), self.tasks0)             # النموذج لم يعلّم شيئاً بنفسه
        st, spec = self.get("/api/speckit/spec", root=str(self.root), spec=self.SPEC)
        self.assertEqual((st, spec["sha"]), (200, hashlib.sha256(self.tasks0).hexdigest()))
        st, mk = self.post("/api/speckit/mark", root=str(self.root), spec=self.SPEC, expect_sha=spec["sha"], items=[{"id": i, "done": True} for i in done])
        self.assertEqual((st, [c["ref"] for c in mk["changed"]], mk["progress"]["done"]), (200, ["T005"], spec["progress"]["done"] + 1))
        marked = self.tasks.read_bytes()
        self.assertEqual((len(marked), sum(a != b for a, b in zip(marked, self.tasks0))), (len(self.tasks0), 1))

        # 6) استرجاع نقطة الدور: معاينة ثم تنفيذ؛ التعليم (نقطة أخرى) يبقى
        st, dry = self.post(f"/api/agent/checkpoints/{cp}/restore", dry_run=True)
        self.assertEqual((st, dry["restored"], dry["safety_checkpoint"], target.read_text()), (200, [self.NEW], None, self.NEW_TEXT))
        st, res = self.post(f"/api/agent/checkpoints/{cp}/restore")
        self.assertEqual((st, res["restored"], res["skipped"], target.read_text()), (200, [self.NEW], [], self.OLD))
        self.assertEqual(self.tasks.read_bytes(), marked)

        # 7) التراجع عن الاسترجاع بنقطة الأمان، ثم التراجع عن التعليم بنقطته اليدوية
        st, undo = self.post(f"/api/agent/checkpoints/{res['safety_checkpoint']}/restore")
        self.assertEqual((st, undo["restored"], target.read_text()), (200, [self.NEW], self.NEW_TEXT))
        st, un = self.post(f"/api/agent/checkpoints/{mk['checkpoint_id']}/restore")
        self.assertEqual((st, len(un["restored"]), self.tasks.read_bytes() == self.tasks0), (200, 1, True))
        kinds = sorted(i["kind"] for i in self.chat.checkpoints.list(root=str(self.root)))
        self.assertEqual(kinds, ["auto", "manual", "pre-restore", "pre-restore", "pre-restore"])
        self.assertEqual(self.ran, [VERIFY_CMD])                           # لا أمر غير التحقق

    def test_flow_openai_compatible(self):
        self.flow("openai")

    def test_flow_gemini(self):
        self.flow("gemini")

    def test_flow_anthropic_api(self):
        self.flow("api")

    def test_flow_claude_cli(self):
        self.flow("cli")


class ThinkInAgentTurn(ta.ChatBase):
    def test_think_tags_split_inside_a_tool_turn(self):
        """الركيزة 4 مع 1 و 2: ‎<think>‎ في بداية الرد يصير كتلة تفكير، قبل نداء الأداة وبعده، ولا يظهر في نص الرد."""
        fp = self.e.fp
        tool = fp.oa_tools(("c1", "read_file", {"path": "README.md"}))
        s, ref = self.account("openai", [tool, fp.oa_text("<think>أراجع الملف</think>الخلاصة: الملف سليم.")])
        uid = self.conv()
        j = self.send(uid, permission="auto", agent_mode="ask", account=ref, model="m-a")
        self.assertIsNone(j.error)
        a = self.rows(uid)[1]
        kinds = [b["type"] for b in a["blocks"]]
        self.assertIn("thinking", kinds)
        self.assertNotIn("<think>", a["text"])
        self.assertIn("الخلاصة: الملف سليم.", a["text"])
        self.assertEqual((a["meta"]["agent_mode"], a["meta"]["permission"], [c["name"] for c in a["meta"]["tool_calls"]]), ("ask", "read", ["read_file"]))
        self.assertNotIn("checkpoint", a["meta"])                          # لا تعديل ⇒ لا نقطة


class Regression(ta.ChatBase):
    READ = ["read_file", "list_dir", "grep_search", "git_readonly"]
    ALL = READ + ["write_file", "edit_file", "run_command"]

    def providers(self):
        for kind in ("openai", "gemini"):
            s, ref = self.account(kind, [self.text_reply(kind)])
            yield kind, {"account": ref, "model": "m-a"}, s
        yield "api", {"provider": "api", "model": "opus"}, self.anthropic()
        yield "cli", {"provider": "cli", "model": "opus"}, None

    def test_without_the_new_fields_every_provider_behaves_as_before(self):
        """T071 — لا وضع ولا سياق دور ولا نقطة: الأدوات بحسب الصلاحية وحدها، ولا أثر لحقول 002 في الطلب ولا الحفظ."""
        http = {"off": [], "read": self.READ, "ask": self.ALL, "auto": self.ALL}
        cli = {"off": [""], "read": list(modes.READ_TOOLS), "ask": list(modes.EXEC_TOOLS), "auto": list(modes.EXEC_TOOLS)}
        notes = [p["note"] for p in modes.PROFILES.values()]
        for kind, body, src in self.providers():
            for perm in ("off", "read", "ask", "auto"):
                with self.subTest(f"{kind}/{perm}"):
                    uid = self.conv()
                    j = self.send(uid, permission=perm, **body)
                    self.assertIsNone(j.error)
                    names, system = self.sent(kind, uid, src)
                    self.assertEqual(names, cli[perm] if kind == "cli" else http[perm])
                    for text in notes + ["سياق مهمة Spec-Kit", "SPECKIT-RESULT"]:
                        self.assertNotIn(text, system)
                    start = j.events[0]
                    self.assertEqual((start["type"], start.get("agent_mode") or "", start["permission"], "speckit" in start), ("start", "", perm, False))
                    self.assertEqual([e["type"] for e in j.events if e["type"].startswith("checkpoint")], [])
                    u, a = self.rows(uid)[:2]
                    self.assertEqual((a["meta"]["status"], a["meta"].get("permission", "off")), ("done", perm))      # off لا تُحفظ في meta (كما قبل 002)
                    for key in ("agent_mode", "checkpoint", "speckit", "turn_context"):
                        self.assertNotIn(key, a["meta"], key)
                        self.assertNotIn(key, u["meta"], key)
                    self.assertNotIn("agent_mode", self.saved_ws(uid))
        self.assertEqual(self.chat.checkpoints.list(), [])                 # لا نقطة بلا تعديل
        self.assertEqual(self.ran, [])

    def test_new_settings_have_safe_defaults(self):
        st = self.chat.settings()
        self.assertEqual((st["agent_mode"], st["checkpoints"], st["checkpoint_keep"], st["speckit_context_budget"]), ("", True, 100, 24000))
        acc = self.chat.registry.add({"preset": "custom", "base_url": "http://127.0.0.1:9/v1", "key": ta.KEY})
        self.assertEqual(acc.get("think_tags", "auto"), "auto")


class Boundaries(unittest.TestCase):
    """T072 / T073 — حراس المواصفة G-02 و G-03 و G-10 والأسرار، آلياً."""

    @staticmethod
    def lines(name):
        return len(Path(HUB, name).read_text(encoding="utf-8").splitlines())

    def git(self, *args):
        r = subprocess.run(["git", "-C", HUB, *args], capture_output=True, timeout=60)
        if r.returncode != 0:
            self.skipTest("git غير متاح هنا: " + r.stderr.decode("utf-8", "replace")[:120])
        return r.stdout.decode("utf-8", "replace")

    def test_monoliths_stay_within_their_limits(self):
        self.assertLessEqual(self.lines("chat_module.py"), 2650)           # G-02
        self.assertLessEqual(self.lines("server.py"), 1952 + 15)           # أغلفة رفيعة فقط

    def test_dependency_direction(self):
        """‎server → chat_module → agent → providers‎، و ‎agent → project_tools‎؛ لا عكس."""
        for f in sorted(Path(HUB, "agent").glob("*.py")):
            self.assertEqual(ta.imported_names(f, "chat_module") | ta.imported_names(f, "server") | ta.imported_names(f, "archive_module"), set(), f.name)
        for f in sorted(Path(HUB, "providers").glob("*.py")):
            for banned in ("agent", "chat_module", "server"):
                self.assertEqual(ta.imported_names(f, banned), set(), (f.name, banned))
        self.assertEqual(ta.imported_names(Path(HUB, "project_tools.py"), "agent") | ta.imported_names(Path(HUB, "project_tools.py"), "chat_module"), set())

    def test_new_suites_are_wired_into_the_gate(self):
        sh = Path(HERE, "run_tests.sh").read_text(encoding="utf-8")
        body = sh[sh.index("s_nawa_python() {"):]
        body = body[:body.index("\n}")]
        for suite in ("test_providers", "test_chat", "test_agent", "test_think_split", "test_speckit", "test_ui", "test_e2e"):
            self.assertRegex(body, rf"\b{suite}\b", suite)

    def test_handoff_tool_is_untouched_by_the_spec(self):
        base = self.git("merge-base", "HEAD", "feat/nawa-phase1").strip()
        self.assertEqual(self.git("diff", "--name-only", base, "HEAD", "--", "bin/").strip(), "")          # G-10

    def test_branch_adds_no_secrets_and_no_data_files(self):
        base = self.git("merge-base", "HEAD", "feat/nawa-phase1").strip()
        names = self.git("diff", "--name-only", base, "HEAD").split()
        self.assertTrue(names)
        for n in names:
            self.assertFalse(re.match(r"(data|backups|imports)/|\.env", n), n)
            self.assertFalse(re.search(r"secrets\.json|accounts\.json$|\.pem$|\.key$", n), n)
        added = "\n".join(ln[1:] for ln in self.git("diff", base, "HEAD").splitlines() if ln.startswith("+") and not ln.startswith("+++"))
        for pat in (r"sk-ant-(?!api03-TESTONLY)[A-Za-z0-9_-]{24,}", r"sk-or-v1-[A-Za-z0-9]{24,}", r"AIza[0-9A-Za-z_-]{30,}", r"gh[pousr]_[A-Za-z0-9]{30,}",
                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"xox[baprs]-[A-Za-z0-9-]{20,}"):
            self.assertIsNone(re.search(pat, added), pat)


if __name__ == "__main__":
    unittest.main()
