"""مساحة العمل (المواصفة 004): واجهات IDE محصورة بجذور المشاريع المسجلة والمجلدات المحفوظة.

- ‎roots.py‎    الجذور المسموحة وحارس الحلقة.
- ‎files.py‎    الشجرة الكسولة، القراءة، الكتابة بفحص تعارض، الإنشاء وإعادة التسمية والحذف.
- ‎search.py‎   بحث نصي بمحرّكين (‎ripgrep‎ وبديل قياسي) وشكل نتيجة واحد.
- ‎git.py‎      الحالة والفرق والسجل والفروع، ثم الترحيل والتراجع والالتزام بطلب صريح.
- ‎terminal.py‎ جلسات PTY حقيقية بمخزن حلقي ومشتركين وحدود وكنس.
- ‎termtext.py‎ مخرج الطرفية نصاً نظيفاً (بلا ANSI) مع حجب تقريبي للمفاتيح، لإشارة ‎@terminal‎.
- ‎guard.py‎    العميل المحلي، تذاكر نقل الطرفية، وفحص ترقية WebSocket.
- ‎routes.py‎   مسارات ‎/api/workspace/*‎.

حزمة طرفية: تعتمد على ‎project_tools.py‎ وحده (حراس المسارات والعمليات)، ولا تستورد ‎chat_module‎ ولا ‎server‎ ولا ‎agent/‎
ولا ‎archive_module‎. ما يحتاجه الوكيل منها يُحقن في ‎server.py‎.
"""
from __future__ import annotations

from typing import Callable, Optional

from .files import Files
from .git import Git
from .roots import Roots, WorkspaceError
from .search import Search
from .terminal import Manager

__all__ = ["Workspace", "WorkspaceError"]


class Workspace:
    """يجمع أجزاء مساحة العمل على قائمة جذور واحدة."""

    def __init__(self, provider: Callable[[], list], loop_running: Optional[Callable[[str], bool]] = None):
        self.roots = Roots(provider, loop_running)
        self.files = Files(self.roots)
        self.search = Search(self.roots)
        self.git = Git(self.roots, self.files)
        self.terminals = Manager(self.roots)
