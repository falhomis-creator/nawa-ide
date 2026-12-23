"""‎/api/sync/*‎ وملف الواجهة ‎/sync-ui.js‎ — رفيعة: المنطق في وحدات الحزمة. الحماية في ‎server.LocalGuard‎ كباقي المسارات."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from archive_module import ArchiveError

from . import Mirror, state
from .exports import MAX_UPLOAD_BYTES

UI_FILE = Path(__file__).resolve().parent.parent / "static" / "sync.js"


def build_router(archive, data_dir: Path, global_memory: Optional[Path] = None, own_sessions: Optional[Callable[[], set]] = None,
                 poll: bool = False, mnt: Optional[Path] = None) -> APIRouter:
    """own_sessions(): معرّفات جلسات CLI لأدوار اللوحة الجارية (لا تُكرَّر مرآةً) · poll: يشغّل خيط الاستطلاع الدوري (الخادم الحقيقي وحده)."""
    router = APIRouter()
    mirror = Mirror(archive, Path(data_dir), global_memory, own_sessions, mnt)
    if poll:
        mirror.poller.start()

    async def run(fn, *a, **kw):
        try:
            return await run_in_threadpool(lambda: fn(*a, **kw))
        except ArchiveError as e:
            raise HTTPException(e.status, str(e))

    async def body_of(request: Request) -> dict:
        try:
            d = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        if not isinstance(d, dict):
            raise HTTPException(400, "المتوقع كائن JSON")
        return d

    @router.get("/sync-ui.js")
    def ui():
        return FileResponse(UI_FILE, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @router.get("/api/sync/status")
    async def status():
        return await run(mirror.status)

    @router.put("/api/sync/config")
    async def config(request: Request):
        return await run(mirror.config.save, await body_of(request))

    @router.post("/api/sync/scan")
    async def scan(request: Request):
        body = await body_of(request)
        return await run(mirror.scan, str(body.get("what") or "all"))

    @router.post("/api/sync/imports/upload")
    async def upload(request: Request, filename: str = ""):
        """ZIP تصدير من الواجهة (سحب وإفلات): يُكتب في ‎data/imports/‎ ثم يُمسح المجلد — المسار نفسه لملف وُضع باليد."""
        try:
            tmp, final = mirror.exports.stage(filename)
        except ArchiveError as e:
            raise HTTPException(e.status, str(e))
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "الملف أكبر من 4 GB")
        size = 0
        try:
            with open(tmp, "wb") as fh:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "الملف أكبر من 4 GB")
                    fh.write(chunk)
            if size == 0:
                raise HTTPException(400, "الملف فارغ")
            os.replace(tmp, final)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return {"filename": final.name, "size": size, **(await run(mirror.scan, "imports"))}

    @router.get("/api/sync/memory")
    async def memory():
        return await run(state.memory_overview, archive, global_memory)

    @router.put("/api/sync/memory/sources/{source}")
    async def memory_source(source: str, request: Request):
        body = await body_of(request)
        return await run(state.set_memory_inject, archive, source, body.get("inject"))

    router.mirror = mirror
    return router
