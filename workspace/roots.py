"""الجذور المسموحة لمساحة العمل (المواصفة 004، FR-101 و FR-110).

القائمة نفسها التي يستعملها Spec-Kit: المشاريع المسجلة ثم مجلدات المحادثة المحفوظة، تُقرأ عند كل طلب. لا مسار حر من العميل:
كل طلب يحمل ‎root‎ يجب أن يطابق أحدها بمساره الحقيقي. والمسارات داخل الجذر تمر على ‎ProjectTools‎ القائم (لا حارس ثانٍ).
"""
from __future__ import annotations

import os
from typing import Callable, Optional

import project_tools as ptools

LOOP_MSG = "حلقة handoff تعمل على هذا المشروع الآن؛ مساحة العمل للقراءة فقط حتى تنتهي"


class WorkspaceError(Exception):
    """خطأ يُعاد للواجهة: رسالة، حالة HTTP، وتفصيل اختياري (كائن JSON يصير ‎detail‎)."""

    def __init__(self, message: str, status: int = 400, detail: Optional[dict] = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def tool_error(e: ptools.ToolError) -> WorkspaceError:
    """خطأ حارس المسارات ⇒ حالة HTTP: غير موجود 404، محجوب أو خارج الجذر 403، وما عداهما 400."""
    msg = str(e)
    if "غير موجود" in msg:
        return WorkspaceError(msg, 404)
    if any(k in msg for k in ("خارج جذر", "محجوب", "رابط رمزي", ".git")):
        return WorkspaceError(msg, 403)
    return WorkspaceError(msg, 400)


def in_git_dir(rel: str) -> bool:
    return any(part.lower() == ".git" for part in str(rel).replace("\\", "/").split("/"))


class Roots:
    """provider(): قائمة ‎[{"root", "label", "source"}]‎ · loop_running(real): هل تعمل حلقة handoff على الجذر (قراءة فقط)."""

    def __init__(self, provider: Callable[[], list], loop_running: Optional[Callable[[str], bool]] = None):
        self._provider = provider
        self._loop_running = loop_running or (lambda real: False)

    def allowed(self) -> list:
        out, seen = [], set()
        for r in self._provider() or []:
            raw = str((r or {}).get("root") or "").strip()
            if not raw or "\x00" in raw:
                continue
            real = os.path.realpath(ptools.local_path(raw))
            if real in seen or real == "/":
                continue
            seen.add(real)
            out.append({"root": raw, "real": real, "label": str(r.get("label") or os.path.basename(real) or raw), "source": r.get("source") or "folder"})
        return out

    def resolve(self, root) -> dict:
        """الجذر المطلوب أحد الجذور المسموحة بمساره الحقيقي؛ غير ذلك ⇒ 404 بلا أي قراءة."""
        raw = str(root or "").strip()
        if not raw or "\x00" in raw:
            raise WorkspaceError("root مطلوب")
        real = os.path.realpath(ptools.local_path(raw))
        for r in self.allowed():
            if r["real"] == real:
                if not os.path.isdir(real):
                    raise WorkspaceError(f"مجلد المشروع غير موجود: {r['root']}", 404)
                return r
        raise WorkspaceError("المجلد ليس مشروعاً مسجلاً ولا مجلداً محفوظاً", 404)

    def tools(self, r: dict) -> ptools.ProjectTools:
        try:
            return ptools.ProjectTools(r["real"])
        except ptools.ToolError as e:
            raise WorkspaceError(str(e), 404)

    def loop_running(self, real: str) -> bool:
        try:
            return bool(self._loop_running(real))
        except Exception:        # noqa: BLE001 — فحص قراءة فقط؛ تعذّره لا يُسقط الواجهة
            return False

    def writable(self, r: dict) -> None:
        """FR-110: أثناء عمل الحلقة على الجذر تُرفض الكتابة (ملفات و Git) بـ 409."""
        if self.loop_running(r["real"]):
            raise WorkspaceError(LOOP_MSG, 409)

    def listing(self) -> dict:
        out = []
        for r in self.allowed():
            exists = os.path.isdir(r["real"])
            out.append({"root": r["root"], "label": r["label"], "source": r["source"], "exists": exists,
                        "repo": bool(exists and os.path.exists(os.path.join(r["real"], ".git"))),
                        "handoff_running": bool(exists and self.loop_running(r["real"]))})
        return {"roots": out}
