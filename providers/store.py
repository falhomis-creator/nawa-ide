"""التخزين: ملفان منفصلان عمداً. ‎provider-accounts.json‎ بلا أي مفتاح، و ‎secrets.json‎ للمفاتيح وحدها (0600).
‎accounts.json‎ (حسابات CLI) تملكه server.py و handoff_tool.py ولا يُكتب من هنا أبداً."""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
from pathlib import Path
from typing import Callable, Optional

from .base import ProviderError


class FileLock:
    """flock على ‎<path>.lock‎ (العُرف نفسه في server.py و handoff_tool.py)."""

    def __init__(self, path: Path):
        self.path = Path(str(path) + ".lock")

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+")
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


def write_private_json(path: Path, obj) -> None:
    """كتابة ذرية؛ الملف المؤقت 0600 منذ إنشائه (mkstemp)، فلا لحظة يكون فيها المفتاح مقروءاً لغير المالك."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix="-" + path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class JsonStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def update(self, mutate: Callable[[dict], object]):
        """قراءة وتعديل وكتابة تحت القفل. ملف موجود لا يُقرأ ⇒ خطأ، لا كتابة فوقه (قد يحوي مفاتيح أخرى)."""
        with FileLock(self.path):
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(d, dict):
                    raise ValueError("not an object")
            except FileNotFoundError:
                d = {}
            except (OSError, ValueError) as e:
                raise ProviderError(f"الملف {self.path.name} تالف أو غير مقروء ({type(e).__name__})؛ لم يُكتب فوقه", "storage", 500)
            out = mutate(d)
            write_private_json(self.path, d)
            return out


class Secrets(JsonStore):
    """{"anthropic_api_key": …, "provider_keys": {account_id: key}}"""

    def legacy(self) -> Optional[str]:
        return self.read().get("anthropic_api_key") or None

    def set_legacy(self, key: Optional[str]) -> None:
        self.update(lambda d: d.__setitem__("anthropic_api_key", key) if key else d.pop("anthropic_api_key", None))

    def get(self, aid: str) -> Optional[str]:
        keys = self.read().get("provider_keys")
        return (keys.get(aid) if isinstance(keys, dict) else None) or None

    def put(self, aid: str, key: Optional[str]) -> None:
        def mutate(d):
            keys = d.setdefault("provider_keys", {})
            if key:
                keys[aid] = key
            else:
                keys.pop(aid, None)
        self.update(mutate)
