"""المواصفة 002 — التكامل الشامل (T070…T073)، offline كله: مزوّدون وهميون، مشروع مؤقت، ومسجِّل أوامر.

- EndToEnd: الركائز الخمس معاً على كل مزوّد: مهمة Spec-Kit ← دور Agent ← بطاقة موافقة ← نقطة استرجاع ← تحقق ← تعليم بتأكيد
  ← استرجاع ← تراجع، ثم التراجع عن التعليم. ‎HANDOFF.md‎ و ‎.claude/‎ لا يتغيران.
- ThinkInAgentTurn: فاصل ‎<think>‎ داخل دور بوضع وأدوات (الركيزة 4 مع 1 و 2).
- Regression: بلا ‎agent_mode‎ ولا حقول 002، كل مزوّد يتصرف كما قبلها.
- FourPillars (003 T097): الركائز الأربع للمواصفة 003 في محادثة واحدة: مزامنة من الإضافة ← ‎@archive‎ و ‎@file‎ وذاكرة بمصدرها
  ← أداة MCP ← ضغط غير متلف وتراجع.
- InlineEditFlow (004 T9): ‎Ctrl+K‎ على مشروع مسجَّل: اقتراح بلا أدوات ← قبول ← نقطة استرجاع ← استرجاع، والحراس وحارس اللوحة.
- WorkspaceJourney (004 T090): ملف واحد عبر كل الركائز: فتح ← تعديل وحفظ بالبصمة ← بحث ← ترحيل والتزام ← طرفية تعرضه ← ‎@terminal‎
  في دور ← ‎Ctrl+K‎ بنقطة استرجاع ← استرجاع.
- SecurityMatrix (004 T091): مصفوفة واحدة: عبور المسار والروابط الرمزية والملفات الحساسة على كل مسار يأخذ مساراً، حارس اللوحة
  (Host / Origin / الترويسة / عميل غير محلي) على كل مسارات IDE في تطبيق الخادم نفسه، تذاكر SSE و WebSocket، وحراس Git وحلقة handoff.
- Boundaries: أحجام الملفات، اتجاه الاستيرادات، ربط الطقوم في البوابة، وخلو الفرع من الأسرار وملفات ‎data/‎.

التشغيل: ‎.venv/bin/python -W ignore -m unittest tests.test_e2e‎
"""
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unittest
import unittest.mock
import urllib.parse
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
for p in (HERE, HUB):
    if p not in sys.path:
        sys.path.insert(0, p)

import test_agent as ta  # noqa: E402
import test_mcp as tm  # noqa: E402
import test_speckit as ts  # noqa: E402
import test_sync as tsy  # noqa: E402
import test_terminal as tt  # noqa: E402
import test_workspace as tw  # noqa: E402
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


class FourPillars(tm.EngineBase):
    """003 T097 — السياق (1) والضغط (2) و MCP (3) والمرآة (4) معاً على محادثة واحدة ومزوّد وهمي واحد."""
    CX = "c0ffee00-aaaa-4aaa-8aaa-0000000000e2"
    SUMMARY = "ملخّص: اتُّفق على Memcached لجلسات الدفع."

    def setUp(self):
        super().setUp()
        from unittest import mock
        from fastapi import FastAPI
        from sync import routes as sync_routes
        home = self.dir / "claude-home"
        home.mkdir()
        p = mock.patch.dict(os.environ, {"NAWA_CLAUDE_CODE_DIR": str(home)})           # لا يُقرأ ‎~/.claude‎ الحقيقي أبداً
        p.start()
        self.addCleanup(p.stop)
        self.sync_app = FastAPI()
        self.sync_app.include_router(sync_routes.build_router(self.arc, self.dir, self.gm, port=tsy.PORT, mnt=self.dir / "mnt"))

    def push(self, token, payload):
        st, _, body = tsy.asgi(self.sync_app, "POST", "/api/sync/claude", json.dumps(payload, ensure_ascii=False),
                               {"x-nawa-sync-token": token, "origin": tsy.EXT})
        self.assertEqual(st, 200, body)
        return json.loads(body)

    @staticmethod
    def parts(body):
        flat = lambda c: c if isinstance(c, str) else " ".join(x.get("text", "") for x in c)  # noqa: E731
        return ("\n".join(flat(m["content"]) for m in body["messages"] if m["role"] == "system"),
                [(m["role"], flat(m.get("content") or "")) for m in body["messages"] if m["role"] != "system"])

    def test_sync_context_mcp_and_compaction_in_one_conversation(self):
        from sync import state
        fp = self.fp
        # الركيزة 4: الإضافة ترسل محادثة وذاكرة من claude.ai إلى الأرشيف نفسه
        st, _, body = tsy.asgi(self.sync_app, "POST", "/api/sync/token", json.dumps({"action": "rotate"}))
        token = json.loads(body)["token"]
        r = self.push(token, {"kind": "conversation", "uuid": self.CX, "title": "قرار الكاش في claude.ai",
                              "messages": [{"sender": "human", "text": "ماذا نستعمل لجلسات الدفع؟"}, {"sender": "assistant", "text": "Memcached لجلسات الدفع."}]})
        self.assertEqual((r["status"], r["messages"]), ("new", 2))
        self.assertEqual(self.push(token, {"kind": "memory", "scope": "account", "content": "المالك يريد الأجوبة في نقاط قصيرة."})["status"], "new")
        (self.proj / "notes.txt").write_text("سطر المشروع الفريد 7391\n", encoding="utf-8")
        # الركيزة 3: خادم MCP وهمي مفعَّل وموثوق
        self.server()
        src, ref = self.openai(self.call("mcp__fake__echo", {"text": "صدى من MCP"}), fp.oa_text("الخلاصة"), fp.oa_text("رد 2"), fp.oa_text("رد 3"),
                               fp.oa_text("رد 4"), fp.oa_text(self.SUMMARY), fp.oa_text("رد بعد الضغط"), fp.oa_text("رد بعد التراجع"))
        self.chat.save_settings({"compact_keep_turns": 2})
        uid = self.conv()
        # الركيزة 1: إشارتان (محادثة المرآة وملف من المشروع) في دور واحد، مع ذاكرة المصدر ‎sync‎
        j = self.send(uid, text=f"لخّص @archive:{self.CX} و @file:notes.txt", account=ref, model="m-a", agent_mode="agent", permission="auto")
        self.assertIsNone(j.error)
        first, second = [q["body"] for q in src.posts()[:2]]
        system, _ = self.parts(first)
        for needle in (f'<mention ref="@archive:{self.CX}" kind="archive" conversation="{self.CX}" title="قرار الكاش في claude.ai">', "Memcached لجلسات الدفع.",
                       '<mention ref="@file:notes.txt" kind="file" path="notes.txt"', "سطر المشروع الفريد 7391", "المالك يريد الأجوبة في نقاط قصيرة."):
            self.assertIn(needle, system, needle)
        self.assertIn("mcp__fake__echo", [t["function"]["name"] for t in first["tools"]])
        self.assertIn("صدى من MCP", json.dumps(second["messages"], ensure_ascii=False))          # نتيجة الأداة عادت للموديل
        self.assertEqual([b["content"] for b in self.results(uid)], ["صدى من MCP"])
        self.assertEqual([m["ref"] for m in j.events[0]["mentions"]], [f"@archive:{self.CX}", "@file:notes.txt"])
        self.assertNotIn(token, json.dumps([first, second, j.events, [r["meta"] for r in self.rows(uid)]], ensure_ascii=False))
        # مفتاح المصدر: لقطة سياق المحادثة ثابتة حتى «تحديث السياق»، وبعده تخرج ذاكرة ‎sync‎ المطفأة؛ والإشارات لدور واحد
        state.set_memory_inject(self.arc, "sync", False)
        self.assertIsNone(self.send(uid, account=ref, model="m-a").error)
        self.assertIn("المالك يريد الأجوبة في نقاط قصيرة.", self.parts(src.posts()[-1]["body"])[0])
        self.chat.get_context(uid, refresh=True)
        for _ in range(2):
            self.assertIsNone(self.send(uid, account=ref, model="m-a").error)
        system, msgs = self.parts(src.posts()[-1]["body"])
        self.assertNotIn("المالك يريد الأجوبة في نقاط قصيرة.", system)
        self.assertNotIn("سطر المشروع الفريد 7391", system)
        self.assertIn("أفضّل الإجابات بالعربية", system)                                     # الذاكرة المحلية باقية
        # الركيزة 2: العدّاد، ثم ضغط غير متلف، ثم تراجع
        cp = self.chat.compactor
        meter = cp.meter(uid)
        self.assertEqual((meter["turns"], meter["can_compact"], meter["compaction"]), (4, True, None))
        self.assertGreater(meter["used"], 0)
        before = [(r["id"], r["seq"], r["text"], r["content_json"], r["meta_json"]) for r in self.rows(uid)]
        m = cp.compact(uid)
        self.assertEqual((m["compaction"]["summary"], m["compaction"]["turns"], m["compaction"]["auto"]), (self.SUMMARY, 2, False))
        self.assertEqual([(r["id"], r["seq"], r["text"], r["content_json"], r["meta_json"]) for r in self.rows(uid)], before)
        self.assertNotIn("tools", src.posts()[-1]["body"])                                  # الملخِّص بلا أدوات
        self.assertIsNone(self.send(uid, account=ref, model="m-a").error)
        system, msgs = self.parts(src.posts()[-1]["body"])
        self.assertIn("<conversation_summary>\n" + self.SUMMARY + "\n</conversation_summary>", system)
        self.assertFalse(any("صدى من MCP" in t or "لخّص @archive" in t for _, t in msgs))     # الأدوار المضغوطة خرجت من الطلب
        self.assertIn("mcp__fake__echo", [t["function"]["name"] for t in src.posts()[-1]["body"]["tools"]])       # والأدوات باقية بعد الضغط
        self.assertEqual(cp.undo(uid)["compaction"], None)
        self.assertIsNone(self.send(uid, account=ref, model="m-a").error)
        system, msgs = self.parts(src.posts()[-1]["body"])
        self.assertNotIn("conversation_summary", system)
        self.assertTrue(msgs[0][1].startswith("لخّص @archive"))
        # المحادثتان في أرشيف واحد بمصدرين ظاهرين، ومحادثة اللوحة لم تمسّها المزامنة
        self.assertEqual(self.push(token, {"kind": "conversation", "uuid": uid, "title": "x", "messages": [{"sender": "human", "text": "x"}]})["status"], "skipped")
        with self.arc.db() as con:
            origins = dict(con.execute("SELECT uuid, origin FROM conversations WHERE uuid IN (?, ?)", (uid, self.CX)).fetchall())
        self.assertEqual(origins, {uid: "hub", self.CX: "sync"})
        self.assertEqual(len(self.rows(uid)), 12)


class InlineEditFlow(ts.BridgeBase):
    """004 المهمة 9 — ‎Ctrl+K‎ من طرف إلى طرف على مشروع مسجَّل: اقتراح مبثوث ⇒ قبول ⇒ نقطة استرجاع ⇒ استرجاع.
    حلقة handoff تمنعه، والحراس ترفض قبل أي نداء للمزوّد، و ‎HANDOFF.md‎ و ‎.claude/‎ لا تتغير (يفحصها ‎BridgeBase‎)."""

    def events(self, raw):
        out = []
        for chunk in raw.decode("utf-8").split("\n\n"):
            rows = dict(r.split(": ", 1) for r in chunk.split("\n") if ": " in r and not r.startswith(":"))
            if "event" in rows:
                out.append((rows["event"], json.loads(rows["data"])))
        return out

    def test_propose_accept_then_restore(self):
        target = self.root / self.NEW
        target.write_text("GUARD = False\nOTHER = 1\n")
        src, ref = self.account("openai", [self.e.fp.oa_text("GUARD = True")])
        body = {"root": str(self.root), "path": self.NEW, "expect_sha": hashlib.sha256(target.read_bytes()).hexdigest(),
                "start_line": 1, "end_line": 1, "instruction": "فعّل الحارس", "account": ref, "model": "m-a"}
        st, raw = self.e.tc.call(self.app, "POST", "/api/agent/inline-edit", json.dumps(body))
        ev = self.events(raw)
        self.assertEqual((st, ev[0][0], ev[-1][0], ev[-1][1]["replacement"]), (200, "start", "done", "GUARD = True"))
        self.assertEqual(target.read_text(), "GUARD = False\nOTHER = 1\n")                  # الاقتراح وحده لا يكتب
        sent = src.posts()[-1]["body"]
        self.assertNotIn("tools", sent)                                                    # بلا أدوات: لا حلقة ولا موافقات
        self.assertEqual(self.http_checkpoints(), [])
        done = ev[-1][1]
        st, d = self.send("/api/agent/inline-edit/apply", {**body, "expect_sha": done["sha"], "replacement": done["replacement"]})
        self.assertEqual((st, target.read_text(), d["sha"]), (200, "GUARD = True\nOTHER = 1\n", hashlib.sha256(target.read_bytes()).hexdigest()))
        self.assertEqual(self.http_checkpoints(), [d["checkpoint_id"]])                    # AC-2.5
        st, res = self.post(f"/api/agent/checkpoints/{d['checkpoint_id']}/restore")
        self.assertEqual((st, res["restored"], target.read_text()), (200, [self.NEW], "GUARD = False\nOTHER = 1\n"))
        self.assertEqual(len(src.posts()), 1)

    def send(self, path, body, app=None, headers=()):
        st, raw = self.e.tc.call(app or self.app, "POST", path, json.dumps(body), headers=headers)
        return st, json.loads(raw or b"null")

    def http_checkpoints(self):
        st, raw = self.e.tc.call(self.app, "GET", "/api/agent/checkpoints", query=urllib.parse.urlencode({"root": str(self.root)}))
        return [i["id"] for i in json.loads(raw)["items"] if (i.get("label") or "").startswith("Ctrl+K")]

    def test_guards_hold_on_a_registered_project(self):
        target = self.root / self.NEW
        target.write_text("GUARD = False\n")
        src, ref = self.account("openai", [self.e.fp.oa_text("GUARD = True")])
        sha = hashlib.sha256(target.read_bytes()).hexdigest()
        base = {"root": str(self.root), "path": self.NEW, "expect_sha": sha, "start_line": 1, "end_line": 1, "instruction": "x", "account": ref, "model": "m-a"}
        (self.root / ".env").write_text("TOKEN=" + ta.SECRET + "\n")
        env_sha = hashlib.sha256((self.root / ".env").read_bytes()).hexdigest()
        for extra, status in (({"path": ".env", "expect_sha": env_sha}, 403), ({"path": "../proj/README.md"}, 403), ({"path": ".git/config"}, 403),
                              ({"root": str(self.dir)}, 404), ({"expect_sha": "0" * 64}, 409)):
            for path in ("/api/agent/inline-edit", "/api/agent/inline-edit/apply"):
                st, raw = self.e.tc.call(self.app, "POST", path, json.dumps({**base, **extra, "replacement": "GUARD = True"}))
                self.assertEqual(st, status, (path, extra, raw[:200]))
                self.assertNotIn(ta.SECRET.encode(), raw)
        self.running.add(os.path.realpath(self.root))                                      # OD-004.18: الحلقة تعمل على الجذر
        for path in ("/api/agent/inline-edit", "/api/agent/inline-edit/apply"):
            st, raw = self.e.tc.call(self.app, "POST", path, json.dumps({**base, "replacement": "GUARD = True"}))
            self.assertEqual(st, 409, path)
        self.running.clear()
        self.assertEqual((src.posts(), target.read_text(), self.http_checkpoints()), ([], "GUARD = False\n", []))

    def test_routes_on_the_server_app_need_the_panel_header(self):
        import server
        for path in ("/api/agent/inline-edit", "/api/agent/inline-edit/apply"):
            self.assertEqual(self.send(path, {"root": str(self.root), "path": self.NEW}, app=server.app)[0], 403, path)     # بلا ‎X-Claude-Hub‎
            st, _ = self.e.tc.call(server.app, "POST", path, b"{}", headers=[("host", "evil.example"), ("x-claude-hub", "1")])
            self.assertEqual(st, 403, path)                                                # Host غير محلي
            st, _ = self.e.tc.call(server.app, "POST", path, b"{}", headers=[("x-claude-hub", "1"), ("origin", "https://evil.example")])
            self.assertEqual(st, 403, path)                                                # Origin غريب
            st, raw = self.e.tc.call(server.app, "POST", path, b"{}", headers=[("x-claude-hub", "1")])
            self.assertEqual(st, 400, raw[:200])                                           # مركَّب فعلاً، والحارس الداخلي يطلب ‎root‎


class IdeBase(ta.ChatBase):
    """خلفية IDE كلها في تطبيق واحد كما يركّبها ‎server.py‎: مسارات ‎workspace/‎ ومسارات ‎agent/‎ وحقن ‎@terminal‎، على مستودع Git مؤقت."""

    def setUp(self):
        super().setUp()
        from fastapi import FastAPI
        from agent import routes as agent_routes
        from workspace import routes as ws_routes, terminal
        self.base = (self.dir / "ide").resolve()
        self.ide = tw.make_project(self.base)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.ide)], check=True)
        tw.git(self.ide, "config", "user.name", "t")
        tw.git(self.ide, "config", "user.email", "t@x")
        tw.git(self.ide, "add", "-A")
        tw.git(self.ide, "commit", "-q", "-m", "initial")
        self.root = str(self.ide)
        self.looping = False
        self.chat.save_settings({"api_tools_root": self.root})
        self.wsr = ws_routes.build_router(lambda: [{"root": self.root, "label": "IDE", "source": "project"}], lambda real: self.looping, tw.PORT)
        self.agr = agent_routes.build_router(self.chat, list_projects=lambda: [{"id": "ide", "name": "IDE", "path": self.root}], loop_running=lambda root: self.looping)
        self.app = FastAPI()
        self.app.include_router(self.wsr)
        self.app.include_router(self.agr)
        self.term = self.wsr.workspace.terminals
        self.addCleanup(self.term.close_all)
        self.chat.mentions.terminals = self.term                           # الحقن نفسه الذي في ‎server.py‎
        grace = unittest.mock.patch.object(terminal, "CLOSE_GRACE", 0.4)
        grace.start()
        self.addCleanup(grace.stop)

    def call(self, method, url, /, body=None, query=None, app=None, **kw):
        headers = {**tw.HUB_HEADER, **kw.pop("headers", {})}
        return tw.asgi(app or self.app, method, url, body, query, headers=headers, **kw)[:2]

    def get(self, url, /, **query):
        return self.call("GET", url, query={"root": self.root, **query})

    def post(self, url, /, **body):
        return self.call("POST", url, {"root": self.root, **body})

    def sha(self, rel):
        return hashlib.sha256((self.ide / rel).read_bytes()).hexdigest()

    def sse(self, raw):
        out = []
        for chunk in raw.decode("utf-8").split("\n\n"):
            rows = dict(r.split(": ", 1) for r in chunk.split("\n") if ": " in r and not r.startswith(":"))
            if "event" in rows:
                out.append((rows["event"], json.loads(rows["data"])))
        return out

    def python_session(self, code):
        """جلسة طرفية تشغّل عملية Python صغيرة على القفّاز نفسه (لا صدفة المالك ولا أوامره) ⇒ الجلسة."""
        from workspace import terminal
        self.term.argv = [sys.executable, "-I", "-S", "-c", terminal.TRAMPOLINE, sys.executable, "-u", "-c", code]
        st, info = self.post("/api/workspace/terminals", cols=100, rows=30)
        self.assertEqual(st, 200, info)
        return self.term.get(info["id"])

    def wait_text(self, session, needle, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            out = session.snapshot().decode("utf-8", "replace")
            if needle in out:
                return out
            time.sleep(0.02)
        self.fail(f"لم يظهر {needle!r} في الطرفية")

    def snapshot(self):
        """كل ما تحت المجلد المؤقت لمشروع IDE وجواره (بلا ‎.git‎): لإثبات أن المرفوض لم يغيّر شيئاً."""
        out = {}
        for base, dirs, names in os.walk(self.base):
            dirs[:] = [d for d in dirs if d != ".git" and not os.path.islink(os.path.join(base, d))]
            for n in names + [d for d in os.listdir(base) if os.path.islink(os.path.join(base, d))]:
                f = os.path.join(base, n)
                out[os.path.relpath(f, self.base)] = os.readlink(f) if os.path.islink(f) else Path(f).read_bytes()
        return out


class WorkspaceJourney(IdeBase):
    """FR-301 — ملف واحد يمرّ على الركائز كلها في تطبيق واحد."""
    MARK = "NAWA_E2E_MARK_7"

    def test_one_file_through_every_pillar(self):
        rel, fp = "src/app.py", self.e.fp
        outside = (self.base / "outside.txt").read_bytes()

        # 1) فتح ثم تعديل وحفظ بفحص البصمة
        st, f = self.get("/api/workspace/file", path=rel)
        self.assertEqual((st, f["editable"], f["sha"]), (200, True, self.sha(rel)))
        new = f["content"] + f"\n\ndef marker():\n    return '{self.MARK}'\n"
        st, w = self.call("PUT", "/api/workspace/file", {"root": self.root, "path": rel, "content": new, "expect_sha": f["sha"]})
        self.assertEqual((st, w["sha"], (self.ide / rel).read_text(encoding="utf-8")), (200, self.sha(rel), new))
        st, stale = self.call("PUT", "/api/workspace/file", {"root": self.root, "path": rel, "content": "x\n", "expect_sha": f["sha"]})
        self.assertEqual((st, stale["detail"]["conflict"], (self.ide / rel).read_text(encoding="utf-8")), (409, True, new))

        # 2) البحث يجده بسطره
        st, found = self.post("/api/workspace/search", query=self.MARK)
        line = new.split("\n").index(f"    return '{self.MARK}'") + 1
        self.assertEqual((st, [(x["path"], [m["line"] for m in x["matches"]]) for x in found["files"]]), (200, [(rel, [line])]))

        # 3) Git يرحّله ويلتزم به
        st, status = self.get("/api/workspace/git/status")
        self.assertEqual((st, [c["path"] for c in status["unstaged"]], status["staged"]), (200, [rel], []))
        st, status = self.post("/api/workspace/git/stage", paths=[rel])
        self.assertEqual((st, [c["path"] for c in status["staged"]], status["unstaged"]), (200, [rel], []))
        st, diff = self.get("/api/workspace/git/diff", path=rel, staged="1")
        self.assertEqual((st, diff["new"]["content"], self.MARK in diff["diff"]), (200, new, True))
        st, done = self.post("/api/workspace/git/commit", message="feat: marker")
        self.assertEqual((st, done["commit"]["subject"], done["staged"], done["unstaged"]), (200, "feat: marker", [], []))
        st, log = self.get("/api/workspace/git/log")
        self.assertEqual([c["subject"] for c in log["commits"]], ["feat: marker", "initial"])

        # 4) طرفية تعرضه (عملية Python صغيرة تقرأ الملف عند الطلب)
        s = self.python_session("import sys\nprint('ready', flush=True)\nfor line in sys.stdin:\n    print(open('src/app.py', encoding='utf-8').read(), flush=True)\n    print('shown', flush=True)\n")
        self.wait_text(s, "ready")
        st, _ = self.call("POST", f"/api/workspace/terminals/{s.id}/input", {"data": "show\n"})
        self.assertEqual(st, 200)
        self.assertIn(f"return '{self.MARK}'", self.wait_text(s, "shown"))

        # 5) ‎@terminal‎ يحقنه في دور
        src, ref = self.account("openai", [fp.oa_text("فهمت")])
        uid = self.conv()
        j = self.send(uid, account=ref, model="m-a", text="اشرح ما في الطرفية @terminal")
        self.assertIsNone(j.error)
        sent = json.dumps(src.posts()[-1]["body"], ensure_ascii=False)
        self.assertIn(f'<mention ref=\\"@terminal\\" kind=\\"terminal\\" id=\\"{s.id}\\"', sent)
        self.assertIn(self.MARK, sent)
        self.assertNotIn("\\u001b", sent)                                    # نص نظيف بلا تسلسلات هروب

        # 6) ‎Ctrl+K‎ على السطر نفسه: اقتراح ⇒ قبول ⇒ نقطة ⇒ يظهر في Git ⇒ استرجاع
        src2, ref2 = self.account("openai", [fp.oa_text(f"    return '{self.MARK}!'")])
        ask = {"root": self.root, "path": rel, "expect_sha": w["sha"], "start_line": line, "end_line": line, "instruction": "أضف علامة تعجب", "account": ref2, "model": "m-a"}
        st, raw = self.call("POST", "/api/agent/inline-edit", ask)
        proposal = self.sse(raw)[-1]
        self.assertEqual((st, proposal[0], proposal[1]["replacement"], (self.ide / rel).read_text(encoding="utf-8")), (200, "done", f"    return '{self.MARK}!'", new))
        st, applied = self.call("POST", "/api/agent/inline-edit/apply", {**ask, "replacement": proposal[1]["replacement"]})
        edited = new.replace(f"'{self.MARK}'", f"'{self.MARK}!'")
        self.assertEqual((st, (self.ide / rel).read_text(encoding="utf-8"), applied["sha"]), (200, edited, self.sha(rel)))
        st, status = self.get("/api/workspace/git/status")
        self.assertEqual([c["path"] for c in status["unstaged"]], [rel])
        st, cps = self.call("GET", "/api/agent/checkpoints", query={"root": self.root})
        self.assertEqual([c["id"] for c in cps["items"]], [applied["checkpoint_id"]])
        st, cdiff = self.call("GET", f"/api/agent/checkpoints/{applied['checkpoint_id']}/diff", query={"path": rel, "contents": "1"})
        self.assertEqual((cdiff["files"][0]["old"], cdiff["files"][0]["new"]), (new, edited))          # ما يعرضه محرر الفروق
        st, res = self.call("POST", f"/api/agent/checkpoints/{applied['checkpoint_id']}/restore", {})
        self.assertEqual((st, res["restored"], (self.ide / rel).read_text(encoding="utf-8")), (200, [rel], new))
        self.assertEqual(self.get("/api/workspace/git/status")[1]["unstaged"], [])

        # 7) الطرفية تُغلق بلا عملية حية، ولا شيء خارج الجذر تغيّر
        pid = s.proc.pid
        st, closed = self.call("DELETE", f"/api/workspace/terminals/{s.id}")
        self.assertEqual((st, closed["closed"]), (200, True))
        end = time.time() + 6
        while time.time() < end and tt.alive(pid):
            time.sleep(0.03)
        self.assertFalse(tt.alive(pid))
        self.assertEqual((self.base / "outside.txt").read_bytes(), outside)


class SecurityMatrix(IdeBase):
    """FR-302 — مصفوفة الأمان الموحّدة لخلفية IDE. كل ما فيها على مشروع مؤقت، وكل حمولة فيها غير مؤذية حتى لو قُبلت."""
    T = "/api/workspace/terminals"

    def hostile(self):
        return {"عبور للأعلى": "../outside.txt", "عبور من الداخل": "src/../../outside.txt", "مسار مطلق خارج الجذر": str(self.base / "outside.txt"),
                "رابط رمزي إلى ملف خارج": "escape-link.txt", "عبر مجلد رمزي خارج": "escape-dir/outside.txt", "ملف حساس": ".env",
                "داخل ‎.git‎": ".git/config", "بايت صفري": "a\x00b"}

    # Git لا يتبع الروابط الرمزية في المسارات (فحص ‎workspace/git.py‎ معجمي): ترحيل رابط يرحّل كائن الرابط نفسه لا ما يشير إليه،
    # ومسار عبر مجلد رمزي لا يطابق شيئاً، وإخراج ملف حساس من الفهرس لا يكشف محتواه. هذه الخلايا وحدها قد تُقبل، بلا أي أثر.
    BENIGN = {("رابط رمزي إلى ملف خارج", "stage"), ("رابط رمزي إلى ملف خارج", "unstage"), ("رابط رمزي إلى ملف خارج", "discard"),
              ("عبر مجلد رمزي خارج", "stage"), ("ملف حساس", "unstage")}

    def path_routes(self, p):
        """كل مسار يأخذ مساراً من العميل، بأقوى صيغة له (تأكيد صريح، كتابة بالقوة)."""
        r, sha = self.root, "0" * 64
        return [
            ("GET", "/api/workspace/file", None, {"root": r, "path": p}),
            ("GET", "/api/workspace/tree", None, {"root": r, "path": p}),
            ("PUT", "/api/workspace/file", {"root": r, "path": p, "content": "changed\n", "force": True}, None),
            ("PUT", "/api/workspace/file", {"root": r, "path": p, "content": "changed\n", "create": True}, None),
            ("POST", "/api/workspace/fs/create", {"root": r, "path": p, "kind": "file"}, None),
            ("POST", "/api/workspace/fs/rename", {"root": r, "from": p, "to": "moved.txt"}, None),
            ("POST", "/api/workspace/fs/rename", {"root": r, "from": "README.md", "to": p}, None),
            ("POST", "/api/workspace/fs/delete", {"root": r, "path": p, "confirm": True}, None),
            ("GET", "/api/workspace/git/diff", None, {"root": r, "path": p}),
            ("POST", "/api/workspace/git/stage", {"root": r, "paths": [p]}, None),
            ("POST", "/api/workspace/git/unstage", {"root": r, "paths": [p]}, None),
            ("POST", "/api/workspace/git/discard", {"root": r, "paths": [p], "confirm": True}, None),
            ("POST", "/api/agent/inline-edit", {"root": r, "path": p, "expect_sha": sha, "start_line": 1, "end_line": 1, "instruction": "x"}, None),
            ("POST", "/api/agent/inline-edit/apply", {"root": r, "path": p, "expect_sha": sha, "start_line": 1, "end_line": 1, "replacement": "changed"}, None),
        ]

    def test_paths_never_escape_and_secrets_never_leave(self):
        self.inline_calls = []
        self.agr.inline_edit._ask = lambda *a, **k: self.inline_calls.append(a) or ("x", False)
        before, cells, accepted = self.snapshot(), 0, []
        index = tw.git(self.ide, "ls-files", "-s").stdout
        for name, p in self.hostile().items():
            for method, url, body, query in self.path_routes(p):
                st, data = self.call(method, url, body, query)
                raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8")
                if (name, url.rsplit("/", 1)[1]) in self.BENIGN:
                    self.assertEqual((st, data["staged"], data["unstaged"]), (200, [], []), (name, method, url))
                    accepted.append((name, url.rsplit("/", 1)[1]))
                else:
                    self.assertIn(st, (400, 403, 404, 409), (name, method, url, raw[:200]))            # رفض صريح: لا 200 ولا 500
                self.assertNotIn(tw.SECRET.encode(), raw, (name, method, url))
                cells += 1
        self.assertEqual((cells, set(accepted)), (8 * 14, self.BENIGN))
        self.assertEqual(tw.git(self.ide, "ls-files", "-s", "escape-link.txt").stdout[:6], b"120000")     # في الفهرس كائن رابط، لا محتوى ما وراءه
        self.assertEqual(self.snapshot(), before)                                                      # لا بايت تغيّر داخل الجذر ولا خارجه
        self.assertEqual(tw.git(self.ide, "ls-files", "-s").stdout, index)                              # ولا فهرس Git
        self.assertEqual(self.inline_calls, [])                                                        # ولا نداء لمزوّد
        # البحث لا يُخرج الملف الحساس ولا ما وراء الروابط الرمزية
        for query in ("API_KEY", "outside"):
            st, found = self.post("/api/workspace/search", query=query)
            self.assertEqual((st, found["files"]), (200, []), query)
        # والجذر نفسه من القائمة المسجلة فقط
        for method, url, body, query in self.path_routes("README.md"):
            target = {**(body or query), "root": str(self.base)}
            st, data = self.call(method, url, target if body else None, None if body else target)
            self.assertIn(st, (403, 404), (method, url, data))
        self.assertEqual(self.snapshot(), before)

    def test_the_handoff_loop_and_a_running_turn_block_every_write(self):
        head = tw.git(self.ide, "rev-parse", "HEAD").stdout
        (self.ide / "src" / "app.py").write_text("changed = 1\n")
        before = self.snapshot()
        sha = self.sha("src/app.py")
        writes = [
            ("PUT", "/api/workspace/file", {"path": "src/app.py", "content": "x\n", "expect_sha": sha}),
            ("POST", "/api/workspace/fs/create", {"path": "new.txt", "kind": "file"}),
            ("POST", "/api/workspace/fs/rename", {"from": "README.md", "to": "R.md"}),
            ("POST", "/api/workspace/fs/delete", {"path": "README.md", "confirm": True}),
            ("POST", "/api/workspace/git/stage", {"paths": ["src/app.py"]}),
            ("POST", "/api/workspace/git/unstage", {"all": True}),
            ("POST", "/api/workspace/git/discard", {"paths": ["src/app.py"], "confirm": True}),
            ("POST", "/api/workspace/git/commit", {"message": "x"}),
            ("POST", "/api/agent/inline-edit", {"path": "src/app.py", "expect_sha": sha, "start_line": 1, "end_line": 1, "instruction": "x"}),
            ("POST", "/api/agent/inline-edit/apply", {"path": "src/app.py", "expect_sha": sha, "start_line": 1, "end_line": 1, "replacement": "y = 2"}),
        ]
        self.looping = True                                                                            # OD-004.18
        for method, url, body in writes:
            st, data = self.call(method, url, {"root": self.root, **body})
            self.assertEqual(st, 409, (method, url, data))
        self.assertEqual(self.get("/api/workspace/file", path="src/app.py")[0], 200)                   # القراءة تبقى
        self.assertEqual(self.get("/api/workspace/git/status")[0], 200)
        self.looping = False
        self.assertEqual((self.snapshot(), tw.git(self.ide, "rev-parse", "HEAD").stdout), (before, head))
        # التراجع عن تغيير يحتاج تأكيداً صريحاً
        st, data = self.post("/api/workspace/git/discard", paths=["src/app.py"])
        self.assertEqual((st, data["detail"]["needs_confirm"], self.snapshot()), (409, True, before))
        # دور يولّد على المجلد نفسه: تطبيق ‎Ctrl+K‎ ينتظر
        self.chat.jobs["busy"] = ta.SimpleNamespace(done=False, tools_root=self.root)
        st, data = self.call("POST", "/api/agent/inline-edit/apply", {"root": self.root, **writes[-1][2]})
        self.chat.jobs.pop("busy")
        self.assertEqual((st, self.snapshot()), (409, before))

    def test_git_surface_has_no_network_or_history_rewriting_verb(self):
        import server
        verbs = sorted(r.path.rsplit("/", 1)[1] for r in self.flat(server.app.routes) if getattr(r, "path", "").startswith("/api/workspace/git/"))
        self.assertEqual(verbs, ["branches", "commit", "diff", "discard", "log", "stage", "status", "unstage"])
        head = tw.git(self.ide, "rev-parse", "HEAD").stdout
        st, data = self.post("/api/workspace/git/commit", message="--amend")                           # رسالة تشبه خياراً: لا مرحلي ⇒ لا التزام
        self.assertEqual((st, tw.git(self.ide, "rev-parse", "HEAD").stdout), (409, head), data)
        (self.ide / "loose.txt").write_text("جديد\n", encoding="utf-8")
        for bad in ("-A", "--all", "--", "-p", ":(top)", ":/", "*"):
            for verb in ("stage", "unstage"):
                st, data = self.post(f"/api/workspace/git/{verb}", paths=[bad])
                self.assertIn(st, (200, 400, 403, 404, 409), (bad, data))
                if st == 200:                                                                          # المسار حرفي: لا خيار ولا pathspec سحري ⇒ لا شيء يطابقه
                    self.assertEqual((data["staged"], [c["path"] for c in data["untracked"]]), ([], ["loose.txt"]), (verb, bad))
        self.assertEqual(tw.git(self.ide, "diff", "--cached", "--name-only").stdout, b"")
        self.assertEqual(tw.git(self.ide, "ls-files", "--others", "--exclude-standard").stdout.split(), [b"loose.txt"])

    @staticmethod
    def flat(routes):
        """مسارات التطبيق مسطّحة، سواء أبقى FastAPI الموجِّهات المضمَّنة متداخلة أم نسخ مساراتها."""
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is not None:
                yield from SecurityMatrix.flat(inner.routes)
            else:
                yield r

    @classmethod
    def ide_routes(cls, server):
        out = []
        for r in cls.flat(server.app.routes):
            url = getattr(r, "path", "")
            if url.startswith(("/api/workspace", "/ide", "/api/agent/inline-edit")):
                for m in sorted(getattr(r, "methods", None) or [""]):
                    if m not in ("HEAD", "OPTIONS"):
                        out.append((m, re.sub(r"\{[^}]+\}", "x", url), url))
        return out

    def test_every_ide_route_on_the_server_app_is_guarded(self):
        """حارس اللوحة على التطبيق الحقيقي، لكل مسار من مسارات IDE آلياً (مسار يُضاف لاحقاً يدخل المصفوفة وحده).
        كل طلب هنا يخالف حارساً واحداً فيُرفض قبل أي منطق، وجسمه فارغ."""
        import server
        self.assertNotEqual(os.path.realpath(server.DATA_DIR), os.path.realpath(os.path.join(HUB, "data")))
        host, hub = f"127.0.0.1:{server.PORT}", dict(tw.HUB_HEADER)
        routes = self.ide_routes(server)
        self.assertGreaterEqual(len(routes), 30)
        self.assertEqual(sorted(raw for _, _, raw in routes if raw.startswith("/api/agent/")), ["/api/agent/inline-edit", "/api/agent/inline-edit/apply"])
        http = [r for r in routes if r[0]]
        for method, url, raw in http:
            call = lambda **kw: tw.asgi(server.app, method, url, {} if method != "GET" else None, **{"host": host, "headers": hub, **kw})[0]  # noqa: E731
            self.assertEqual(call(host="evil.example"), 403, (method, raw, "Host"))
            self.assertEqual(call(host=f"attacker.test:{server.PORT}"), 403, (method, raw, "DNS rebinding"))
            if method != "GET":
                self.assertEqual(call(headers={}), 403, (method, raw, "بلا X-Claude-Hub"))
                self.assertEqual(call(headers={**hub, "origin": "https://evil.example"}), 403, (method, raw, "Origin"))
                self.assertEqual(call(headers={**hub, "origin": "null"}), 403, (method, raw, "Origin null"))
            if not raw.startswith("/api/agent/"):
                self.assertEqual(call(client="192.168.1.20"), 403, (method, raw, "عميل غير محلي"))        # ‎workspace/‎ يفحص العميل بنفسه
                self.assertEqual(call(client="10.0.0.5", headers={**hub, "x-forwarded-for": "127.0.0.1"}), 403, (method, raw, "ترويسة وسيط لا تُصدَّق"))
        ws = [r for r in routes if not r[0]]
        self.assertEqual([raw for _, _, raw in ws], ["/api/workspace/terminals/{sid}/ws"])
        for kw in (dict(origin="https://evil.example"), dict(origin=None), dict(origin="null"), dict(host="evil.example"), dict(client="192.168.1.20")):
            sent = tt.ws_asgi(server.app, ws[0][1], "ticket=" + "A" * 43, **{"origin": f"http://{host}", "host": host, **kw})
            self.assertEqual([(m["type"], m.get("code")) for m in sent], [("websocket.close", 1008)], kw)

    def test_terminal_transports_need_a_fresh_ticket_and_take_no_command(self):
        s, other = self.python_session(tt.ECHO), self.python_session(tt.ECHO)
        self.wait_text(s, "ready")
        tickets = self.wsr.tickets
        used = tickets.issue(s.id)
        self.assertTrue(tickets.redeem(used, s.id))
        poison = [b"SHOULD-NOT-ARRIVE\n", {"type": "input", "data": "SHOULD-NOT-ARRIVE\n"}]
        for name, ticket in (("بلا تذكرة", ""), ("مستعملة", used), ("لجلسة أخرى", tickets.issue(other.id)), ("مختلَقة", "A" * 43)):
            st, _ = self.call("GET", f"{self.T}/{s.id}/stream", query={"ticket": ticket})
            self.assertEqual(st, 403, name)
            sent = tt.ws_asgi(self.app, f"{self.T}/{s.id}/ws", "ticket=" + ticket if ticket else "", incoming=poison)
            self.assertEqual([(m["type"], m.get("code")) for m in sent], [("websocket.close", 1008)], name)
        good = tickets.issue(s.id)
        for kw in (dict(origin="https://evil.example"), dict(origin=None), dict(host="evil.example"), dict(client="192.168.1.20")):
            sent = tt.ws_asgi(self.app, f"{self.T}/{s.id}/ws", "ticket=" + good, incoming=poison, **kw)
            self.assertEqual([(m["type"], m.get("code")) for m in sent], [("websocket.close", 1008)], kw)
        st, _ = self.call("GET", f"{self.T}/{s.id}/stream", query={"ticket": good}, headers={"origin": "https://evil.example"})
        self.assertEqual(st, 403)
        time.sleep(0.2)
        self.assertNotIn("SHOULD-NOT-ARRIVE", s.snapshot().decode("utf-8", "replace"))                  # لا بايت وصل الجلسة من مرفوض
        self.assertEqual((s.subs, s.exit_code), ([], None))
        # إنشاء الجلسة لا يأخذ أمراً ولا صدفة ولا مجلداً من العميل (حمولة غير مؤذية: مجرد علامة)
        argv = list(self.term.argv)
        st, info = self.post("/api/workspace/terminals", cols=80, rows=24, command="echo SHOULD-NOT-RUN", shell="/bin/false", argv=["false"], cwd="/tmp", env={"X": "1"})
        made = self.term.get(info["id"])
        self.assertEqual((st, self.term.argv, made.root), (200, argv, self.root))
        self.assertNotIn("SHOULD-NOT-RUN", self.wait_text(made, "ready"))
        st, _ = self.call("POST", self.T, {"root": str(self.base), "cols": 80, "rows": 24})
        self.assertIn(st, (403, 404))                                                                  # جذر غير مسجَّل: لا طرفية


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
        self.assertLessEqual(self.lines("server.py"), 1962 + 30)           # أغلفة رفيعة فقط (004: تركيب workspace/ وفرع websocket في الحارس)

    def test_dependency_direction(self):
        """‎server → chat_module → agent → providers‎، و ‎agent → project_tools‎؛ لا عكس."""
        for f in sorted(Path(HUB, "agent").glob("*.py")):
            self.assertEqual(ta.imported_names(f, "chat_module") | ta.imported_names(f, "server") | ta.imported_names(f, "archive_module"), set(), f.name)
        for f in sorted(Path(HUB, "providers").glob("*.py")):
            for banned in ("agent", "chat_module", "server"):
                self.assertEqual(ta.imported_names(f, banned), set(), (f.name, banned))
        self.assertEqual(ta.imported_names(Path(HUB, "project_tools.py"), "agent") | ta.imported_names(Path(HUB, "project_tools.py"), "chat_module"), set())
        # المواصفة 003: ‎agent → mcp_client → providers/store‎ و ‎server → sync → archive_module‎ فقط
        for f in sorted(Path(HUB, "mcp_client").glob("*.py")):
            for banned in ("agent", "chat_module", "server", "archive_module", "sync", "project_tools"):
                self.assertEqual(ta.imported_names(f, banned), set(), (f.name, banned))
        for f in sorted(Path(HUB, "sync").glob("*.py")):
            for banned in ("agent", "chat_module", "server", "mcp_client", "project_tools"):
                self.assertEqual(ta.imported_names(f, banned), set(), (f.name, banned))
            # ملفات JSON بقفل واحد: ‎sync/‎ يأخذ ‎JsonStore‎ من ‎providers/store‎ (للإعدادات وللرمز في ملف الأسرار) ولا شيء غيره من ‎providers/‎
            self.assertEqual(ta.imported_names(f, "providers"), {"JsonStore"} if f.name in ("endpoint.py", "state.py") else set(), f.name)
        for name in ("chat_module.py", "archive_module.py", "project_tools.py"):
            self.assertEqual(ta.imported_names(Path(HUB, name), "sync") | ta.imported_names(Path(HUB, name), "server"), set(), name)

    def test_workspace_is_a_leaf_wired_only_in_the_server(self):
        """004 G-03 — ‎server → workspace → project_tools‎ فقط؛ ‎agent/‎ لا تستوردها ولا العكس، و ‎@terminal‎ تصل بالحقن في ‎server.py‎."""
        pkg = sorted(Path(HUB, "workspace").glob("*.py"))
        self.assertEqual({f.name for f in pkg}, {"__init__.py", "roots.py", "files.py", "search.py", "git.py", "terminal.py", "termtext.py", "guard.py", "routes.py", "webui.py"})
        for f in pkg:
            for banned in ("agent", "chat_module", "server", "archive_module", "sync", "mcp_client", "providers", "anthropic"):
                self.assertEqual(ta.imported_names(f, banned), set(), (f.name, banned))
        others = sorted(Path(HUB, "agent").glob("*.py")) + sorted(Path(HUB, "providers").glob("*.py")) + sorted(Path(HUB, "sync").glob("*.py")) + \
            sorted(Path(HUB, "mcp_client").glob("*.py")) + [Path(HUB, n) for n in ("chat_module.py", "archive_module.py", "project_tools.py")]
        for f in others:
            self.assertEqual(ta.imported_names(f, "workspace"), set(), f.name)
        server = Path(HUB, "server.py").read_text(encoding="utf-8")
        self.assertEqual(server.count("workspace_routes.build_router("), 1)
        self.assertIn("_chat_router.chat.mentions.terminals = _ws_router.workspace.terminals", server)
        self.assertIn('elif scope["type"] == "websocket" and workspace_routes.guard.check_origin(scope, PORT):', server)
        run = Path(HUB, "agent", "speckit_run.py").read_text(encoding="utf-8")
        self.assertNotIn("subprocess", run)                                # بث التحقق على المنفّذ نفسه: ‎ProjectTools.run_command‎
        self.assertIn("on_output=job.push", run)

    def test_ide_modules_stay_small_and_the_server_only_mounts_them(self):
        """004 T093 — لا ملف واحد يبتلع المواصفة: حزم الخلفية وملفات الواجهة كلها دون حدّها، و ‎server.py‎ يركّب ولا ينفّذ."""
        for f in sorted(Path(HUB, "workspace").glob("*.py")) + [Path(HUB, "agent", "inline_edit.py"), Path(HUB, "agent", "routes.py")]:
            self.assertLessEqual(len(f.read_text(encoding="utf-8").splitlines()), 600, f.name)
        web = [f for f in Path(HUB, "web", "src").rglob("*") if f.suffix in (".ts", ".tsx")]
        self.assertGreaterEqual(len(web), 20)
        for f in web:
            self.assertLessEqual(len(f.read_text(encoding="utf-8").splitlines()), 450, f.name)
        self.assertLessEqual(self.lines("project_tools.py"), 1000)
        server = Path(HUB, "server.py").read_text(encoding="utf-8")
        self.assertEqual(len([ln for ln in server.splitlines() if "workspace" in ln or "_ws_router" in ln]), 5)          # استيراد، تركيب، حقن، وفرع الحارس
        for word in ("openpty", "ripgrep", "inline_edit", "inline-edit", "/ide"):
            self.assertNotIn(word, server.replace("window.location.href='/ide/'", ""), word)            # منطق IDE كله في حزمه
        self.assertEqual(ta.imported_names(Path(HUB, "agent", "inline_edit.py"), "workspace") | ta.imported_names(Path(HUB, "agent", "inline_edit.py"), "chat_module"), set())

    def test_tests_and_builds_never_touch_live_state(self):
        """004 T093 — الاختبارات على مجلدات مؤقتة، والبناء والحزم خارج المستودع، والمنفذان الحيّان لا يُفتحان في أي طقم."""
        tracked = self.git("ls-files").split()
        self.assertFalse([n for n in tracked if re.match(r"web/(dist|node_modules)/", n)])
        self.assertEqual(self.git("check-ignore", "web/dist/index.html", "web/node_modules/x/package.json").split(), ["web/dist/index.html", "web/node_modules/x/package.json"])
        self.assertTrue([n for n in tracked if n == "web/package-lock.json"])
        # استيراد ‎server‎ يفتح مجلد بياناته: كل اختبار يستورده يضبط المجلد المؤقت أولاً (عند تحميل ملفه، أو من صنف أساسه
        # ‎ChatBase‎، أو بنداء ‎chat_env()‎ قبله في الدالة نفسها). هذا الفحص ثابت: لا يستورد ‎server‎ هو نفسه.
        safe_bases, loose = {"ChatBase"}, []
        trees = {f.name: ast.parse(f.read_text(encoding="utf-8")) for f in sorted(Path(HERE).glob("test_*.py"))}
        for _ in range(4):                                                                             # أصناف ترث من أصناف آمنة (عبر الملفات)
            for tree in trees.values():
                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef) and {getattr(b, "attr", getattr(b, "id", "")) for b in node.bases} & safe_bases:
                        safe_bases.add(node.name)
        for name, tree in trees.items():
            if any(isinstance(n, ast.Assign) and "CLAUDE_HUB_DATA" in ast.unparse(n.targets[0]) for n in tree.body):
                continue                                                                               # الملف يضبط بيئته عند تحميله
            for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
                for fn in [n for n in ast.walk(cls) if isinstance(n, ast.FunctionDef)]:
                    lines = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Import) and any(a.name == "server" for a in n.names)]
                    env = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and ast.unparse(n.func).endswith("chat_env")]
                    if lines and cls.name not in safe_bases and not (env and min(env) < min(lines)):
                        loose.append(f"{name}:{cls.name}.{fn.name}")
            loose += [f"{name}:{n.lineno}" for n in tree.body if isinstance(n, ast.Import) and any(a.name == "server" for a in n.names)]
        self.assertEqual(loose, [])
        self.assertGreaterEqual(len(safe_bases), 10)
        for name in ("test_workspace.py", "test_terminal.py", "test_e2e.py", "test_ui.py"):
            src = Path(HERE, name).read_text(encoding="utf-8")
            for port in ("4321", "4400"):
                self.assertNotRegex(src, rf"(?:127\.0\.0\.1|localhost):{port}\b", (name, port))        # لا اتصال باللوحة الحية ولا بالمعاينة
            self.assertNotRegex(src, r"expanduser\(|Path\.home\(\)", name)                    # ولا قراءة من مجلد المالك

    def test_new_suites_are_wired_into_the_gate(self):
        sh = Path(HERE, "run_tests.sh").read_text(encoding="utf-8")
        body = sh[sh.index("s_nawa_python() {"):]
        body = body[:body.index("\n}")]
        for suite in ("test_providers", "test_chat", "test_agent", "test_think_split", "test_speckit", "test_ui", "test_e2e",
                      "test_context", "test_loop", "test_compaction", "test_mcp", "test_sync", "test_workspace", "test_terminal"):
            self.assertRegex(body, rf"\b{suite}\b", suite)

    def test_handoff_tool_is_untouched_by_the_spec(self):
        base = self.git("merge-base", "HEAD", "feat/nawa-phase1").strip()
        self.assertEqual(self.git("diff", "--name-only", base, "HEAD", "--", "bin/handoff_tool.py").strip(), "")     # G-10: الأداة لا تُمس
        # 004 الجولة 2: الإضافة الوحيدة تحت ‎bin/‎ سكربت بناء الواجهة (ملف جديد؛ لا تعديل ولا حذف لشيء قائم)
        self.assertEqual(self.git("diff", "--name-status", base, "HEAD", "--", "bin/").split(), ["A", "bin/build_ide.sh"])
        script = Path(HUB, "bin", "build_ide.sh").read_text(encoding="utf-8")
        self.assertNotIn("handoff", script)
        self.assertIn('cd "$(dirname "$0")/../web"', script)                                               # يعمل داخل ‎web/‎ وحده

    def test_branch_adds_no_secrets_and_no_data_files(self):
        base = self.git("merge-base", "HEAD", "feat/nawa-phase1").strip()
        names = self.git("diff", "--name-only", base, "HEAD").split()
        self.assertTrue(names)
        for n in names:
            self.assertFalse(re.match(r"(data|backups|imports)/|\.env", n), n)
            self.assertFalse(re.search(r"secrets\.json|accounts\.json$|\.pem$|\.key$", n), n)
        tracked = self.git("ls-files").split()
        self.assertFalse([n for n in tracked if re.match(r"data/", n) or re.search(r"(^|/)(secrets|accounts|sync|mcp-servers)\.json$", n)])
        self.assertEqual(self.git("check-ignore", "data/secrets.json", "data/sync.json", "data/imports/x.zip").split(),
                         ["data/secrets.json", "data/sync.json", "data/imports/x.zip"])
        added = "\n".join(ln[1:] for ln in self.git("diff", base, "HEAD").splitlines() if ln.startswith("+") and not ln.startswith("+++"))
        for pat in (r"sk-ant-(?!api03-TESTONLY)[A-Za-z0-9_-]{24,}", r"sk-or-v1-[A-Za-z0-9]{24,}", r"AIza[0-9A-Za-z_-]{30,}", r"gh[pousr]_[A-Za-z0-9]{30,}",
                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"xox[baprs]-[A-Za-z0-9-]{20,}"):
            self.assertIsNone(re.search(pat, added), pat)


if __name__ == "__main__":
    unittest.main()
