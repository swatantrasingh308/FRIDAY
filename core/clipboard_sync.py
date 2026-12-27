"""
Cross-Platform Clipboard Synchronization (#38) & Privacy-Filtered Ring Buffer.

Shares clipboard items safely between F.R.I.D.A.Y. desktop and paired LAN web/phone clients
over the encrypted dashboard bridge while automatically stripping passwords, OTPs, and API keys.
"""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from collections import deque
from typing import Any

from core.security import detect_secret, redact_secrets


class ClipboardSyncHub:
    def __init__(self, maxlen: int = 25) -> None:
        self._lock = threading.RLock()
        self._items: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def push_text(self, text: str, *, origin: str = "desktop", allow_secrets: bool = False) -> dict[str, Any]:
        raw = str(text or "")
        if not raw.strip():
            return {"ok": False, "reason": "empty"}
        if not allow_secrets and detect_secret(raw):
            return {"ok": False, "reason": "secret_blocked", "redacted_preview": redact_secrets(raw)[:80]}
        clean = raw[:16000]
        digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]
        with self._lock:
            if self._items and self._items[0]["hash"] == digest:
                return {"ok": True, "deduplicated": True, "item": self._items[0]}
            item = {
                "id": uuid.uuid4().hex[:10],
                "text": clean,
                "origin": str(origin or "desktop"),
                "hash": digest,
                "ts": time.time(),
            }
            self._items.appendleft(item)
            return {"ok": True, "deduplicated": False, "item": item}

    def latest(self) -> dict[str, Any] | None:
        with self._lock:
            return dict(self._items[0]) if self._items else None

    def list_items(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(x) for x in list(self._items)[: max(1, limit)]]


_CLIPBOARD_HUB: ClipboardSyncHub | None = None


def get_clipboard_sync_hub() -> ClipboardSyncHub:
    global _CLIPBOARD_HUB
    if _CLIPBOARD_HUB is None:
        _CLIPBOARD_HUB = ClipboardSyncHub()
    return _CLIPBOARD_HUB
