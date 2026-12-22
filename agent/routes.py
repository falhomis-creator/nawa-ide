"""مسارات ‎/api/agent/*‎ — رفيعة: كل المنطق في وحدات الحزمة. تُركَّب في server.py بسطر واحد."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import checkpoints, modes


def build_router(chat) -> APIRouter:
    """chat: كائن المحادثة — تُقرأ منه الإعدادات ومخزن النقاط والأدوار الجارية."""
    router = APIRouter()
    store = chat.checkpoints

    async def run(fn, *a, **kw):
        try:
            return await run_in_threadpool(lambda: fn(*a, **kw))
        except checkpoints.CheckpointError as e:
            raise HTTPException(e.status, str(e))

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
    async def cp_diff(cid: str, path: str = ""):
        return await run(store.diff, cid, path or None)

    @router.post("/api/agent/checkpoints/{cid}/restore")
    async def cp_restore(cid: str, request: Request):
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        if not isinstance(body, dict):
            raise HTTPException(400, "المتوقع كائن JSON")
        return await run(restore, cid, body)

    @router.delete("/api/agent/checkpoints/{cid}")
    async def cp_delete(cid: str):
        return await run(store.delete, cid)

    return router
