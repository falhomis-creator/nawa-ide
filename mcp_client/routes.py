"""‎/api/mcp/*‎ وملف الواجهة ‎/connectors-ui.js‎ (003 T8) — رفيعة: المخزن والسجل والاستيراد في وحدات الحزمة.
الحماية (Host و Origin والترويسة الخاصة) في ‎server.LocalGuard‎ كباقي المسارات. لا قيمة سر في أي رد:
الردود من ‎Store.view‎ (أسماء المتغيرات والترويسات فقط) و ‎desktop.preview‎."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from . import desktop
from .protocol import McpError
from .registry import Registry
from .stdio import scrub
from .store import Store

UI_FILE = Path(__file__).resolve().parent.parent / "static" / "connectors.js"


def build_router(store: Store, registry: Registry, desktop_roots=None) -> APIRouter:
    """desktop_roots: ‎(home, mnt)‎ لاكتشاف Claude Desktop — للاختبارات؛ الافتراضي مجلد المستخدم و ‎/mnt‎."""
    router = APIRouter()
    home, mnt = desktop_roots or (None, None)

    async def run(fn, *a, **kw):
        try:
            return await run_in_threadpool(lambda: fn(*a, **kw))
        except McpError as e:
            status = e.code if e.kind == "config" and isinstance(e.code, int) and 400 <= e.code < 600 else (400 if e.kind == "config" else 502)
            raise HTTPException(status, str(e))

    async def body_of(request: Request) -> dict:
        try:
            d = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON غير صالح")
        if not isinstance(d, dict):
            raise HTTPException(400, "المتوقع كائن JSON")
        return d

    def overview() -> dict:
        status = registry.status()
        rows = []
        for r in store.servers():
            st = dict(status.get(r["id"]) or {})
            st["error"] = scrub(st.get("error") or "", store.secret_values(r["id"]))
            rows.append({**store.view(r), "status": st})
        return {"servers": rows}

    def changed(sid: str, view: dict) -> dict:
        registry.reap()                 # خادم عُطّل أو حُذف: جلسته (وعملية stdio) تُغلق الآن لا عند الخمول
        return view

    def tools(sid: str, refresh: bool) -> dict:
        row = store.get(sid)
        listed = registry.tools(sid, refresh=refresh) if row["enabled"] else (registry.cache.get(sid) or {}).get("tools", [])
        bad = registry.errors.get(sid) if row["enabled"] else None
        return {"server": store.view(row), "error": scrub(bad["error"], store.secret_values(sid)) if bad else "",
                "tools": [{"name": t["name"], "title": t["title"], "description": t["description"][:300], "read_only_hint": t["read_only_hint"],
                           "read": t["name"] in row["read_tools"] or (bool(t["read_only_hint"]) and row["trusted"])} for t in listed]}

    def test(sid: str) -> dict:
        r = registry.test(sid)
        r["check"]["error"] = scrub(r["check"].get("error") or "", store.secret_values(sid))
        return r

    @router.get("/connectors-ui.js")
    def ui():
        return FileResponse(UI_FILE, media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @router.get("/api/mcp/servers")
    async def servers():
        return await run(overview)

    @router.post("/api/mcp/servers")
    async def add(request: Request):
        return await run(store.add, await body_of(request))

    @router.patch("/api/mcp/servers/{sid}")
    async def patch(sid: str, request: Request):
        body = await body_of(request)
        return await run(lambda: changed(sid, store.patch(sid, body)))

    @router.delete("/api/mcp/servers/{sid}")
    async def delete(sid: str):
        return await run(lambda: changed(sid, store.delete(sid)))

    @router.post("/api/mcp/servers/{sid}/test")
    async def test_server(sid: str):
        return await run(test, sid)

    @router.get("/api/mcp/servers/{sid}/tools")
    async def server_tools(sid: str, refresh: int = 0):
        return await run(tools, sid, bool(refresh))

    @router.get("/api/mcp/desktop/discover")
    async def desktop_discover(path: str = ""):
        return await run(desktop.discover, store, path or None, home, mnt)

    @router.post("/api/mcp/desktop/import")
    async def desktop_import(request: Request):
        body = await body_of(request)
        return await run(desktop.import_servers, store, body.get("path"), body.get("names"))

    return router
