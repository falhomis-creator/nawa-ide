"""المواصفة 002 — التكامل الشامل (T070…T073)، offline كله: مزوّدون وهميون، مشروع مؤقت، ومسجِّل أوامر.

- EndToEnd: الركائز الخمس معاً على كل مزوّد: مهمة Spec-Kit ← دور Agent ← بطاقة موافقة ← نقطة استرجاع ← تحقق ← تعليم بتأكيد
  ← استرجاع ← تراجع، ثم التراجع عن التعليم. ‎HANDOFF.md‎ و ‎.claude/‎ لا يتغيران.
- ThinkInAgentTurn: فاصل ‎<think>‎ داخل دور بوضع وأدوات (الركيزة 4 مع 1 و 2).
- Regression: بلا ‎agent_mode‎ ولا حقول 002، كل مزوّد يتصرف كما قبلها.
- FourPillars (003 T097): الركائز الأربع للمواصفة 003 في محادثة واحدة: مزامنة من الإضافة ← ‎@archive‎ و ‎@file‎ وذاكرة بمصدرها
  ← أداة MCP ← ضغط غير متلف وتراجع.
- InlineEditFlow (004 T9): ‎Ctrl+K‎ على مشروع مسجَّل: اقتراح بلا أدوات ← قبول ← نقطة استرجاع ← استرجاع، والحراس وحارس اللوحة.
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
import test_mcp as tm  # noqa: E402
import test_speckit as ts  # noqa: E402
import test_sync as tsy  # noqa: E402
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
