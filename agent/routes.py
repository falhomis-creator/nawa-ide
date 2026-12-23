"""مسارات ‎/api/agent/*‎ و ‎/api/speckit/*‎ وملفات الواجهة (‎/agent-ui.js‎ و ‎/speckit-ui.js‎ و ‎/context-ui.js‎) — رفيعة: كل المنطق في وحدات الحزمة.
تُركَّب في server.py بنداء واحد."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

import project_tools as ptools

from . import checkpoints, compaction, inline_edit, mentions, modes, repomap, speckit, speckit_run

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
VERIFY_POLL_S = 1.0             # انتظار جديد المخرج في بث التحقق
UI_FILES = {"agent-ui.js": "agent.js", "speckit-ui.js": "speckit.js", "context-ui.js": "context.js"}        # المسار ⇒ الملف في static/


def build_router(chat, list_projects=None, loop_running=None) -> APIRouter:
    """chat: كائن المحادثة — تُقرأ منه الإعدادات ومخزن النقاط والأدوار الجارية.
    list_projects(): المشاريع المسجلة ‎[{"id", "name", "path"}]‎ · loop_running(root): هل تعمل حلقة handoff على الجذر (قراءة فقط)."""
    router = APIRouter()
    store = chat.checkpoints

    def sk_roots() -> list:
        """الجذور المسموحة لـ Spec-Kit: المشاريع المسجلة ثم مجلدات المحادثة المحفوظة (لا مسار حر من العميل)."""
        projects = [{"root": p.get("path"), "label": p.get("name") or p.get("id"), "source": "project"} for p in (list_projects() if list_projects else [])]
        return projects + [{"root": f, "source": "folder"} for f in chat.folders()]

    kit = speckit.SpecKit(sk_roots, loop_running or (lambda root: False))
    runner = speckit_run.Runner(kit, chat)

    async def body_of(request: Request) -> dict:
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        if not isinstance(body, dict):
            raise HTTPException(400, "المتوقع كائن JSON")
        return body

    async def run(fn, *a, **kw):
        try:
            return await run_in_threadpool(lambda: fn(*a, **kw))
        except (checkpoints.CheckpointError, speckit.SpecKitError, compaction.CompactionError, inline_edit.InlineEditError) as e:
            raise HTTPException(e.status, getattr(e, "detail", None) or str(e))
        except ptools.ToolError as e:
            raise HTTPException(400, str(e))

    def ws_tools(root: str):
        """‎ProjectTools‎ لجذر من قائمة المجلدات المحفوظة (الافتراضي إن لم يُذكر) — لا مسار حر من العميل."""
        root = str(root or "").strip() or chat.settings()["api_tools_root"]
        if root not in chat.folders():
            raise HTTPException(409, f"المجلد ليس في قائمة المجلدات المحفوظة: {root} — أضفه أولاً")
        return ptools.ProjectTools(root)

    def busy(root: str) -> bool:
        """توليد جارٍ يعمل على المجلد نفسه (قد يعدّل ملفاته الآن)."""
        root = checkpoints.real_root(root)
        return any(not j.done and j.tools_root and checkpoints.real_root(j.tools_root) == root for j in list(chat.jobs.values()))

    def restore(cid: str, body: dict) -> dict:
        cp = store.load(cid)
        dry = bool(body.get("dry_run"))
        if not dry and busy(cp["root"]):
            raise checkpoints.CheckpointError("تُولَّد إجابة الآن على هذا المجلد؛ أوقفها أو انتظر ثم استرجع", 409)
        return store.restore(cid, body.get("paths"), dry)

    inline = inline_edit.InlineEdit(chat, kit, busy)

    # ── ملفا الواجهة: منتقي الوضع والنقاط (window.HubAgent) وبطاقة Progress (window.HubSpecKit) ─────────────
    def ui(name: str):
        return FileResponse(STATIC_DIR / UI_FILES[name], media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @router.get("/agent-ui.js")
    def agent_ui():
        return ui("agent-ui.js")

    @router.get("/speckit-ui.js")
    def speckit_ui():
        return ui("speckit-ui.js")

    @router.get("/context-ui.js")
    def context_ui():
        return ui("context-ui.js")

    @router.get("/api/agent/config")
    async def config():
        return await run_in_threadpool(lambda: modes.describe(chat.settings()))

    @router.get("/api/agent/checkpoints")
    async def cp_list(conversation: str = "", root: str = "", limit: int = 50):
        return {"items": await run(store.list, root or None, conversation or None, limit)}

    @router.get("/api/agent/checkpoints/{cid}")
    async def cp_get(cid: str):
        return await run(store.status, cid)

    @router.get("/api/agent/checkpoints/{cid}/diff")
    async def cp_diff(cid: str, path: str = "", contents: str = ""):
        return await run(store.diff, cid, path or None, contents in ("1", "true"))

    @router.post("/api/agent/checkpoints/{cid}/restore")
    async def cp_restore(cid: str, request: Request):
        return await run(restore, cid, await body_of(request))

    @router.delete("/api/agent/checkpoints/{cid}")
    async def cp_delete(cid: str):
        return await run(store.delete, cid)

    # ── السياق (003): خريطة المستودع ─────────────────────────────────────────────────────────────────────
    @router.get("/api/agent/repomap")
    async def repo_map(root: str = "", path: str = ".", budget: int = 0):
        st = chat.settings()
        return await run(lambda: repomap.DEFAULT.render(ws_tools(root), path, budget or st.get("repomap_budget") or repomap.BUDGET_DEFAULT))

    # الإشارات: معاينة قبل الإرسال (أحجام وأخطاء بلا محتوى) واقتراحات الإكمال — الحل الفعلي داخل ‎Chat.start_turn‎
    @router.post("/api/agent/mentions/resolve")
    async def mentions_resolve(request: Request):
        body = await body_of(request)
        return await run(lambda: chat.mentions.preview(body, ws_tools(body.get("root")).root, chat.settings()))

    @router.get("/api/agent/mentions/suggest")
    async def mentions_suggest(kind: str = "file", q: str = "", root: str = "", limit: int = 20):
        return {"items": await run(lambda: chat.mentions.suggest(kind, q, ws_tools(root).root, limit))}

    # ── Spec-Kit: قراءة فقط ─────────────────────────────────────────────────────────────────────────────
    @router.get("/api/agent/context")
    async def agent_context(conversation: str, model: str = ""):
        return await run(chat.compactor.meter, conversation, model or None)

    @router.post("/api/agent/compact")
    async def agent_compact(request: Request):
        body = await body_of(request)
        return await run(chat.compactor.compact, str(body.get("conversation") or ""), body)

    @router.post("/api/agent/compact/undo")
    async def agent_compact_undo(request: Request):
        body = await body_of(request)
        return await run(chat.compactor.undo, str(body.get("conversation") or ""))

    @router.get("/api/speckit/roots")
    async def sk_list_roots():
        return await run(kit.roots)

    @router.get("/api/speckit/specs")
    async def sk_specs(root: str = ""):
        return await run(kit.specs, root)

    @router.get("/api/speckit/spec")
    async def sk_spec(root: str = "", spec: str = ""):
        return await run(kit.spec, root, spec)

    @router.get("/api/speckit/doc")
    async def sk_doc(root: str = "", spec: str = "", name: str = "spec"):
        return await run(kit.doc, root, spec, name)

    # ── Spec-Kit: السياق والتشغيل والتعليم والتحقق (agent/speckit_run.py) ─────────────────────────────────
    @router.post("/api/speckit/context")
    async def sk_context(request: Request):
        return await run(runner.context, await body_of(request))

    @router.post("/api/speckit/run")
    async def sk_run(request: Request):
        return await run(runner.run, await body_of(request))

    @router.post("/api/speckit/mark")
    async def sk_mark(request: Request):
        return await run(runner.mark, await body_of(request))

    @router.post("/api/speckit/verify")
    async def sk_verify(request: Request):
        return await run(runner.verify, await body_of(request))

    @router.post("/api/speckit/verify/start")
    async def speckit_verify_start(request: Request):
        return await run(runner.verify_start, await body_of(request))

    @router.post("/api/speckit/verify/{job}/stop")
    async def speckit_verify_stop(job: str):
        return await run(runner.verify_stop, job)

    @router.get("/api/speckit/verify/{job}/stream")
    async def speckit_verify_stream(job: str):
        """SSE: ‎output‎ أثناء التنفيذ ثم ‎done‎ بالنتيجة (بشكل ‎POST /api/speckit/verify‎). إعادة الاتصال تعيد المخرج من أوله."""
        j = await run(runner.verify_job, job)

        async def gen():
            sent, quiet = 0, 0.0
            while True:
                chunks, result = await run_in_threadpool(j.wait, sent, VERIFY_POLL_S)
                sent += len(chunks)
                for text in chunks:
                    yield f"event: output\ndata: {json.dumps({'text': text}, ensure_ascii=False)}\n\n".encode("utf-8")
                if result is not None and not chunks:
                    yield f"event: done\ndata: {json.dumps(result, ensure_ascii=False)}\n\n".encode("utf-8")
                    return
                quiet = 0.0 if chunks else quiet + VERIFY_POLL_S
                if quiet >= 15:
                    quiet = 0.0
                    yield b": ping\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ── التعديل المضمَّن ‎Ctrl+K‎ (004): اقتراح مبثوث بلا أدوات، ثم تطبيق بنقطة استرجاع ───────────────────────
    @router.post("/api/agent/inline-edit")
    async def inline_propose(request: Request):
        """SSE: ‎start‎ ثم ‎delta {text}‎ ثم ‎done‎ بالنص البديل (أو ‎error‎). الحراس كلها تُرفض بحالة HTTP قبل بدء البث."""
        feed = inline.feed(await run(inline.prepare, await body_of(request)))

        async def gen():
            try:
                while True:
                    ev = await run_in_threadpool(feed.next, 15.0)
                    if ev is None:
                        yield b": ping\n\n"
                        continue
                    yield f"event: {ev[0]}\ndata: {json.dumps(ev[1], ensure_ascii=False)}\n\n".encode("utf-8")
                    if ev[0] in ("done", "error"):
                        return
            finally:
                feed.stop()                 # انقطع العميل أو رفض المالك ⇒ يُلغى نداء المزوّد
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @router.post("/api/agent/inline-edit/apply")
    async def inline_apply(request: Request):
        return await run(inline.apply, await body_of(request))

    router.speckit, router.speckit_runner, router.inline_edit = kit, runner, inline
    return router
