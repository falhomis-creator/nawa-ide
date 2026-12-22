"""مسارات ‎/api/agent/*‎ — رفيعة: كل المنطق في وحدات الحزمة. تُركَّب في server.py بسطر واحد."""
from __future__ import annotations

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from . import modes


def build_router(chat) -> APIRouter:
    """chat: كائن المحادثة (تُقرأ منه الإعدادات فقط هنا)."""
    router = APIRouter()

    @router.get("/api/agent/config")
    async def config():
        return await run_in_threadpool(lambda: modes.describe(chat.settings()))

    return router
