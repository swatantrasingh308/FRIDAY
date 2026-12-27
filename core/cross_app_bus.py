"""
Cross-Application Data Flow Bus for F.R.I.D.A.Y..

Enables structured, safe data exchange between F.R.I.D.A.Y. tools, system clipboard,
local files, VS Code, and Chrome Companion tabs without untrusted auto-execution.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from core.security import atomic_write_text, redact_secrets, safe_resolve_within


class CrossAppDataBus:
    def __init__(self, maxlen: int = 32) -> None:
        self._lock = threading.RLock()
        self._items: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def publish(self, channel: str, data: Any, source_app: str = "friday", mime: str = "text/plain") -> dict[str, Any]:
        entry = {
            "channel": (channel or "default").strip(),
            "source_app": (source_app or "friday").strip(),
            "mime": mime,
            "data": data,
            "ts": time.time(),
        }
        with self._lock:
            self._items.appendleft(entry)
        return entry

    def latest(self, channel: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            if not channel:
                return dict(self._items[0]) if self._items else None
            for it in self._items:
                if it["channel"] == channel:
                    return dict(it)
            return None

    def list_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "channel": it["channel"],
                    "source_app": it["source_app"],
                    "mime": it["mime"],
                    "preview": redact_secrets(str(it["data"]))[:120],
                    "ts": it["ts"],
                }
                for it in list(self._items)[:limit]
            ]

    @staticmethod
    def to_clipboard(text: str) -> tuple[bool, str]:
        try:
            import pyperclip
            pyperclip.copy(str(text or ""))
            return True, "Copied data to system clipboard."
        except Exception as e:
            return False, f"Clipboard copy failed: {e}"

    @staticmethod
    def from_clipboard() -> tuple[bool, str]:
        try:
            import pyperclip
            return True, str(pyperclip.paste() or "")
        except Exception as e:
            return False, f"Clipboard read failed: {e}"

    @staticmethod
    def pipe_to_file(data: Any, target_path: str | Path, fmt: str = "txt") -> tuple[bool, str]:
        allowed = (Path.home(), Path(__file__).resolve().parent.parent)
        try:
            dest = safe_resolve_within(target_path, allowed)
        except Exception as e:
            return False, str(e)
        if fmt == "json":
            body = json.dumps(data, indent=2, ensure_ascii=False)
        else:
            body = data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False)
        atomic_write_text(dest, body)
        return True, f"Wrote cross-app payload to {dest}"


_BUS: CrossAppDataBus | None = None
_BUS_LOCK = threading.Lock()


def get_cross_app_bus() -> CrossAppDataBus:
    global _BUS
    with _BUS_LOCK:
        if _BUS is None:
            _BUS = CrossAppDataBus()
        return _BUS
