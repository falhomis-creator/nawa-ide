"""‎/api/sync/*‎ وملف الواجهة ‎/sync-ui.js‎ — رفيعة: المنطق في وحدات الحزمة. الحماية في ‎server.LocalGuard‎ كباقي المسارات."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response

from archive_module import ArchiveError

from . import Mirror, endpoint, state
from .exports import MAX_UPLOAD_BYTES

UI_FILE = Path(__file__).resolve().parent.parent / "static" / "sync.js"


def build_router(archive, data_dir: Path, global_memory: Optional[Path] = None, own_sessions: Optional[Callable[[], set]] = None,
                 poll: bool = False, mnt: Optional[Path] = None, port: int = 4321) -> APIRouter:
    """own_sessions(): معرّفات جلسات CLI لأدوار اللوحة الجارية (لا تُكرَّر مرآةً) · poll: يشغّل خيط الاستطلاع الدوري (الخادم الحقيقي وحده)
    · port: منفذ اللوحة (فحص ‎Host‎ في نقطة المزامنة)."""
    router = APIRouter()
    mirror = Mirror(archive, Path(data_dir), global_memory, own_sessions, mnt)
    tokens = endpoint.TokenStore(Path(data_dir))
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
        return await run(lambda: {**mirror.status(), "endpoint": {"path": endpoint.PATH, "port": port, "token": tokens.info()}})

    # ── رمز المزامنة: من صفحة اللوحة وحدها (LocalGuard). القيمة لا تخرج إلا هنا، بطلب صريح (AC-4.6) ─────────────────
    @router.post("/api/sync/token")
    async def token(request: Request):
        action = (await body_of(request)).get("action")
        if action not in ("rotate", "reveal"):
            raise HTTPException(400, "action: rotate أو reveal")
        value = await run(tokens.rotate if action == "rotate" else tokens.reveal)
        return JSONResponse({"token": value, **tokens.info()}, headers={"Cache-Control": "no-store"})

    @router.delete("/api/sync/token")
    async def token_delete():
        return await run(tokens.clear)

    # ── نقطة المزامنة: حراستها في ‎sync/endpoint.py‎ (مستثناة من ترويسة ‎X-Claude-Hub‎ في LocalGuard) ───────────────────
    def refuse(e: endpoint.Refused) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    def meta(request: Request) -> tuple:
        return {k.lower(): v for k, v in request.headers.items()}, request.client.host if request.client else ""

    @router.options(endpoint.PATH)
    async def sync_preflight(request: Request):
        try:
            return Response(status_code=204, headers=endpoint.preflight(*meta(request), port))
        except endpoint.Refused as e:
            return refuse(e)

    @router.post(endpoint.PATH)
    async def sync_claude(request: Request):
        try:
            origin = endpoint.check(*meta(request), port, tokens)
            raw = b""
            async for chunk in request.stream():
                raw += chunk
                if len(raw) > endpoint.MAX_BODY:
                    raise endpoint.Refused(413, "الحمولة أكبر من الحد")
            payload = endpoint.parse(raw)
        except endpoint.Refused as e:
            return refuse(e)
        try:
            result = await run_in_threadpool(endpoint.apply, archive, payload)
        except ArchiveError as e:
            return JSONResponse({"detail": str(e)}, status_code=e.status, headers=endpoint.cors_headers(origin))
        return JSONResponse(result, headers=endpoint.cors_headers(origin))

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
