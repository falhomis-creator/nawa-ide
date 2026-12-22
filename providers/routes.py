"""‎/api/providers*‎ — إدارة الحسابات والنماذج. الحماية (Host و Origin والترويسة الخاصة) في server.LocalGuard كباقي المسارات."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from .base import ProviderError
from .registry import Registry


def build_router(registry: Registry, hub_dir: Path) -> APIRouter:
    router = APIRouter()
    ui_file = Path(hub_dir) / "static" / "providers.js"

    async def run(fn, *a):
        try:
            return await run_in_threadpool(fn, *a)
        except ProviderError as e:
            raise HTTPException(e.status, str(e))

    async def body(request: Request) -> dict:
        try:
            d = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        if not isinstance(d, dict):
            raise HTTPException(400, "المتوقع كائن JSON")
        return d

    @router.get("/providers-ui.js")
    def ui():
        return FileResponse(ui_file, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @router.get("/api/providers")
    async def overview():
        return await run(registry.overview)

    @router.post("/api/providers/accounts")
    async def add(request: Request):
        return await run(registry.add, await body(request))

    @router.patch("/api/providers/accounts/{ref}")
    async def patch(ref: str, request: Request):
        return await run(registry.patch, ref, await body(request))

    @router.delete("/api/providers/accounts/{ref}")
    async def delete(ref: str):
        return await run(registry.delete, ref)

    @router.delete("/api/providers/accounts/{ref}/key")
    async def delete_key(ref: str):
        return await run(registry.delete_key, ref)

    @router.post("/api/providers/accounts/{ref}/check")
    async def check(ref: str):
        return await run(registry.check, ref)

    @router.get("/api/providers/accounts/{ref}/models")
    async def models(ref: str):
        return await run(registry.models, ref)

    @router.post("/api/providers/accounts/{ref}/models/refresh")
    async def refresh(ref: str):
        return await run(registry.models, ref, True)
    return router
