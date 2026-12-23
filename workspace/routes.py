"""مسارات مساحة العمل ‎/api/workspace/*‎ (المواصفة 004). أغلفة رفيعة: التحقق والمنطق في وحدات الحزمة.

تُركَّب في ‎server.py‎ خلف ‎LocalGuard‎ (‎Host‎ محلي، ‎Origin‎ مطابق، و ‎X-Claude-Hub‎ لكل ما يغيّر).
"""
from __future__ import annotations

import json
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from . import Workspace, WorkspaceError


def build_router(roots: Callable[[], list], loop_running: Optional[Callable[[str], bool]] = None, port: int = 4321) -> APIRouter:
    """roots(): ‎[{"root", "label", "source"}]‎ من المشاريع المسجلة والمجلدات المحفوظة · loop_running(real): حلقة handoff على الجذر."""
    router = APIRouter()
    ws = Workspace(roots, loop_running)
    router.workspace = ws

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

    return router
