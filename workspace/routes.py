"""مسارات مساحة العمل ‎/api/workspace/*‎ (المواصفة 004). أغلفة رفيعة: التحقق والمنطق في وحدات الحزمة.

تُركَّب في ‎server.py‎ خلف ‎LocalGuard‎ (‎Host‎ محلي، ‎Origin‎ مطابق، و ‎X-Claude-Hub‎ لكل ما يغيّر). وفوقه هنا (G-07):
كل مسارات الحزمة لعميل محلي فقط، ونقلا الطرفية (WebSocket و SSE) بتذكرة مرة واحدة من ‎guard.py‎.
"""
from __future__ import annotations

import asyncio
import atexit
import base64
import json
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from starlette.requests import HTTPConnection

from . import Workspace, WorkspaceError, guard, webui
from .terminal import INPUT_MAX, Subscriber

HEARTBEAT = 15.0                 # ثوانٍ بين نبضات SSE
WS_REFUSED = 1008                # policy violation


def only_local(conn: HTTPConnection) -> None:
    """G-07 — حتى لو رُبط الخادم على واجهة غير محلية: مساحة العمل لعميل محلي فقط (ترقية WebSocket تُفحص في مسارها)."""
    if conn.scope["type"] == "http" and not guard.client_is_local(conn.scope):
        raise HTTPException(403, "مساحة العمل متاحة للعميل المحلي فقط")


def build_router(roots: Callable[[], list], loop_running: Optional[Callable[[str], bool]] = None, port: int = 4321,
                 web_dist: Optional[Path] = None) -> APIRouter:
    """roots(): ‎[{"root", "label", "source"}]‎ من المشاريع المسجلة والمجلدات المحفوظة · loop_running(real): حلقة handoff على الجذر."""
    router = APIRouter(dependencies=[Depends(only_local)])
    ws = Workspace(roots, loop_running)
    router.workspace = ws
    tickets = guard.Tickets()
    router.tickets = tickets
    atexit.register(ws.terminals.close_all)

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
        except WorkspaceError as e:
            raise HTTPException(e.status, e.detail or str(e))

    # ── الجذور والملفات ──────────────────────────────────────────────────────────────────────────────
    @router.get("/api/workspace/roots")
    async def roots_list():
        return await run(ws.roots.listing)

    @router.get("/api/workspace/tree")
    async def tree(root: str = "", path: str = "."):
        return await run(ws.files.tree, root, path)

    @router.get("/api/workspace/file")
    async def file_read(root: str = "", path: str = ""):
        return await run(ws.files.read, root, path)

    @router.put("/api/workspace/file")
    async def file_write(request: Request):
        b = await body_of(request)
        return await run(ws.files.write, b.get("root"), b.get("path"), b.get("content"), b.get("expect_sha"), b.get("create") is True, b.get("force") is True)

    @router.post("/api/workspace/fs/create")
    async def fs_create(request: Request):
        b = await body_of(request)
        return await run(ws.files.create, b.get("root"), b.get("path"), b.get("kind") or "file")

    @router.post("/api/workspace/fs/rename")
    async def fs_rename(request: Request):
        b = await body_of(request)
        return await run(ws.files.rename, b.get("root"), b.get("from"), b.get("to"))

    @router.post("/api/workspace/fs/delete")
    async def fs_delete(request: Request):
        b = await body_of(request)
        return await run(ws.files.delete, b.get("root"), b.get("path"), b.get("recursive") is True, b.get("confirm") is True)

    # ── البحث ───────────────────────────────────────────────────────────────────────────────────────
    @router.post("/api/workspace/search")
    async def search(request: Request):
        b = await body_of(request)
        return await run(ws.search.search, b.get("root"), b.get("query"), b.get("regex") is True, b.get("case") is True, b.get("word") is True,
                         b.get("include"), b.get("exclude"), b.get("context"), b.get("limit"), b.get("path") or ".", b.get("engine"))

    # ── Git: القراءة، ثم الكتابة بطلب صريح ───────────────────────────────────────────────────────────────
    @router.get("/api/workspace/git/status")
    async def git_status(root: str = ""):
        return await run(ws.git.status, root)

    @router.get("/api/workspace/git/diff")
    async def git_diff(root: str = "", path: str = "", staged: str = ""):
        return await run(ws.git.diff, root, path, staged in ("1", "true"))

    @router.get("/api/workspace/git/log")
    async def git_log(root: str = "", n: str = "30", path: str = ""):
        return await run(ws.git.log, root, n, path or None)

    @router.get("/api/workspace/git/branches")
    async def git_branches(root: str = ""):
        return await run(ws.git.branches, root)

    @router.post("/api/workspace/git/stage")
    async def git_stage(request: Request):
        b = await body_of(request)
        return await run(ws.git.stage, b.get("root"), b.get("paths"), b.get("all") is True)

    @router.post("/api/workspace/git/unstage")
    async def git_unstage(request: Request):
        b = await body_of(request)
        return await run(ws.git.unstage, b.get("root"), b.get("paths"), b.get("all") is True)

    @router.post("/api/workspace/git/discard")
    async def git_discard(request: Request):
        b = await body_of(request)
        return await run(ws.git.discard, b.get("root"), b.get("paths"), b.get("confirm") is True, b.get("untracked") is True)

    @router.post("/api/workspace/git/commit")
    async def git_commit(request: Request):
        b = await body_of(request)
        return await run(ws.git.commit, b.get("root"), b.get("message"))

    # ── الطرفية: الجلسات ─────────────────────────────────────────────────────────────────────────────
    @router.get("/api/workspace/terminals")
    async def term_list(root: str = ""):
        return await run(ws.terminals.list, root or None)

    @router.post("/api/workspace/terminals")
    async def term_create(request: Request):
        b = await body_of(request)                       # الجذر والحجم والعنوان فقط: لا argv ولا بيئة ولا مجلد حر من العميل
        return await run(ws.terminals.create, b.get("root"), b.get("cols"), b.get("rows"), b.get("title"))

    @router.delete("/api/workspace/terminals/{sid}")
    async def term_close(sid: str):
        return await run(ws.terminals.close, sid)

    @router.post("/api/workspace/terminals/{sid}/input")
    async def term_input(sid: str, request: Request):
        b = await body_of(request)
        data = b.get("data")
        if not isinstance(data, str) or not data:
            raise HTTPException(400, "data: نص الإدخال")
        return await run(ws.terminals.write, sid, data.encode("utf-8", "replace"))

    @router.post("/api/workspace/terminals/{sid}/resize")
    async def term_resize(sid: str, request: Request):
        b = await body_of(request)
        return await run(ws.terminals.resize, sid, b.get("cols"), b.get("rows"))

    @router.post("/api/workspace/terminals/{sid}/signal")
    async def term_signal(sid: str, request: Request):
        b = await body_of(request)
        return await run(ws.terminals.signal, sid, b.get("name"))

    @router.post("/api/workspace/terminals/{sid}/selection")
    async def term_selection(sid: str, request: Request):
        b = await body_of(request)                       # ما حدّده المالك في الطرفية، ليُشار إليه بـ ‎@terminal:sel‎
        return await run(ws.terminals.select, sid, b.get("text"))

    @router.post("/api/workspace/terminals/{sid}/ticket")
    async def term_ticket(sid: str):
        s = await run(ws.terminals.get, sid)
        base = f"/api/workspace/terminals/{s.id}"
        return {"ticket": tickets.issue(s.id), "expires_in": int(tickets.ttl), "ws": base + "/ws", "stream": base + "/stream",
                "transports": ws.terminals.transports()}

    @router.get("/api/workspace/terminals/{sid}/buffer")
    async def term_buffer(sid: str, request: Request):
        if request.headers.get("x-claude-hub") != "1":   # مخرج الطرفية لا يُقرأ بطلب GET عارٍ من صفحة أخرى
            raise HTTPException(403, "الترويسة X-Claude-Hub مفقودة")
        out = await run(ws.terminals.buffer, sid)
        return {**out, "data": base64.b64encode(out["data"]).decode("ascii")}

    # ── الطرفية: النقلان (مشتركان على المدير نفسه) ─────────────────────────────────────────────────────
    def subscriber() -> tuple:
        loop, event = asyncio.get_running_loop(), asyncio.Event()
        return Subscriber(wake=lambda: loop.call_soon_threadsafe(event.set)), event

    @router.get("/api/workspace/terminals/{sid}/stream")
    async def term_stream(sid: str, request: Request, ticket: str = ""):
        problem = guard.check_origin(request.scope, port, required=False)
        if problem or not tickets.redeem(ticket, sid):
            raise HTTPException(403, problem or "تذكرة غير صالحة أو منتهية")
        sub, event = subscriber()
        state = await run(ws.terminals.subscribe, sid, sub)

        def frame(kind: str, payload: dict) -> bytes:
            return f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")

        async def gen():
            try:
                snap = state.pop("snapshot")
                yield frame("snapshot", {**state, "data": base64.b64encode(snap).decode("ascii")})
                while True:
                    try:
                        await asyncio.wait_for(event.wait(), HEARTBEAT)
                    except asyncio.TimeoutError:
                        yield b": ping\n\n"
                        continue
                    event.clear()
                    for kind, data in sub.drain():
                        if kind == "output":
                            yield frame("output", {"data": base64.b64encode(data).decode("ascii")})
                        elif kind == "exit":
                            yield frame("exit", {"code": data})
                            return
                        else:                            # lagged: فُصل لتراكم المخرج؛ يعيد الاتصال فيأخذ المخزن
                            yield frame("lagged", {})
                            return
            finally:
                ws.terminals.unsubscribe(sid, sub)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @router.websocket("/api/workspace/terminals/{sid}/ws")
    async def term_ws(websocket: WebSocket, sid: str):
        """مخرج الطرفية بإطارات ثنائية، والتحكم JSON نصي (‎input‎ / ‎resize‎ / ‎signal‎ / ‎ping‎)؛ إطار ثنائي من العميل = إدخال."""
        if guard.check_ws(websocket.scope, port, tickets, sid) or sid not in ws.terminals.sessions:
            await websocket.close(code=WS_REFUSED)       # قبل القبول: لا يصل الجلسة بايت
            return
        await websocket.accept()
        sub, event = subscriber()
        try:
            state = ws.terminals.subscribe(sid, sub)
        except WorkspaceError:
            await websocket.close(code=WS_REFUSED)
            return

        async def pump():
            snap = state.pop("snapshot")
            await websocket.send_text(json.dumps({"type": "snapshot", **state}))
            if snap:
                await websocket.send_bytes(snap)
            while True:
                await event.wait()
                event.clear()
                for kind, data in sub.drain():
                    if kind == "output":
                        await websocket.send_bytes(data)
                    elif kind == "exit":
                        await websocket.send_text(json.dumps({"type": "exit", "code": data}))
                        return 1000
                    else:
                        await websocket.send_text(json.dumps({"type": "lagged"}))
                        return 1013                      # try again later: يعيد الاتصال فيأخذ المخزن

        async def control(msg: dict) -> None:
            kind = msg.get("type")
            if kind == "input" and isinstance(msg.get("data"), str) and msg["data"]:
                await run_in_threadpool(ws.terminals.write, sid, msg["data"].encode("utf-8", "replace"))
            elif kind == "resize":
                await run_in_threadpool(ws.terminals.resize, sid, msg.get("cols"), msg.get("rows"))
            elif kind == "signal":
                await run_in_threadpool(ws.terminals.signal, sid, msg.get("name"))
            elif kind == "ping":
                await websocket.send_text('{"type": "pong"}')
            else:
                raise WorkspaceError("رسالة تحكم غير معروفة")

        async def recv():
            while True:
                m = await websocket.receive()
                if m["type"] == "websocket.disconnect":
                    return None
                try:
                    if m.get("bytes") is not None:
                        await run_in_threadpool(ws.terminals.write, sid, m["bytes"])
                    else:
                        text = m.get("text") or ""
                        msg = json.loads(text) if len(text) <= INPUT_MAX * 2 else None
                        if not isinstance(msg, dict):
                            raise WorkspaceError("رسالة تحكم غير صالحة")
                        await control(msg)
                except (WorkspaceError, ValueError) as e:
                    await websocket.send_text(json.dumps({"type": "error", "detail": str(e)}, ensure_ascii=False))

        tasks = [asyncio.ensure_future(pump()), asyncio.ensure_future(recv())]
        code = None
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if not t.cancelled() and t.exception() is None:
                    code = t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            ws.terminals.unsubscribe(sid, sub)
        if code:
            try:
                await websocket.close(code=code)
            except (RuntimeError, WebSocketDisconnect, OSError):
                pass

    # ── واجهة مساحة الكود: بناء ‎web/dist‎ على ‎/ide/‎ (ملفات ثابتة خلف الحارس نفسه) ───────────────────────────
    dist = Path(web_dist) if web_dist is not None else webui.DIST
    nosniff = {"X-Content-Type-Options": "nosniff"}

    @router.get("/ide", include_in_schema=False)
    async def ide_root(request: Request):
        query = request.url.query
        return RedirectResponse("/ide/" + ("?" + query if query else ""), status_code=307)

    @router.get("/ide/{rel:path}", include_in_schema=False)
    async def ide_file(rel: str = ""):
        if not await run_in_threadpool(webui.has_build, dist):
            return HTMLResponse(webui.guide_page(), headers={**nosniff, "Cache-Control": "no-store", "X-Nawa-Ide": "missing-build"})
        found = await run_in_threadpool(webui.resolve, dist, rel)
        if found is None:
            raise HTTPException(404, "غير موجود")
        path, kind, cache = found
        return FileResponse(path, media_type=kind, headers={**nosniff, "Cache-Control": cache})

    return router
