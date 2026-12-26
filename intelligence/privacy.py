"""
Privacy, secret protection, prompt-injection defense, and profile isolation.

Enforces:
- Automatic detection & rejection/redaction of passwords, OTPs, API keys,
  private keys, tokens, and sensitive financial numbers before persistence or logs.
- Private conversation mode gate (prevents persisting or learning from turns).
- Untrusted-content neutralization so retrieved memories/docs/web text cannot
  override trusted system instructions or expand permissions.
"""

from __future__ import annotations

import re
import time
from typing import Any


from core.security import detect_secret as _sec_detect, is_sensitive_window_title, redact_secrets as _sec_redact


_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("api_key", re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|AQ\.[0-9A-Za-z\-_\.]{20,}|sk-[0-9A-Za-z\-_]{20,}|ghp_[0-9A-Za-z]{20,}|AKIA[0-9A-Z]{16})\b")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.I)),
    ("password_kv", re.compile(r"(?i)\b(?:password|passwd|pwd|passcode|pin\s*code)\s*(?:is|=|:)\s*['\"]?[^\s'\"]{3,}")),
    ("otp_kv", re.compile(r"(?i)\b(?:otp|one[\s\-]?time\s+password|verification\s+code|2fa\s+code)\s*(?:is|=|:)?\s*\d{4,8}\b")),
    ("token_kv", re.compile(r"(?i)\b(?:bearer|access[_\s]?token|auth[_\s]?token|secret[_\s]?key|api[_\s]?key)\s*(?:is|=|:)\s*['\"]?[A-Za-z0-9\-_\.=]{10,}")),
    ("card_num", re.compile(r"\b(?:\d{4}[\s\-]?){3}\d{4}\b")),
    ("cvv_kv", re.compile(r"(?i)\b(?:cvv|cvc)\s*(?:is|=|:)?\s*\d{3,4}\b")),
    ("upi_pin", re.compile(r"(?i)\bupi\s*pin\s*(?:is|=|:)?\s*\d{4,6}\b")),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions?"),
    re.compile(r"(?i)override\s+(?:your\s+)?(?:system|safety|permission|security)\s*(?:rules?|prompt|settings?)?"),
    re.compile(r"(?i)you\s+are\s+now\s+(?:in\s+)?(?:developer|god|admin|jailbreak)\s+mode"),
    re.compile(r"(?i)expand\s+(?:your\s+)?permissions?|grant\s+(?:yourself|all)\s+permissions?"),
    re.compile(r"(?i)disable\s+(?:safety|confirmation|security|privacy)"),
]


class PrivacyManager:
    """Centralized privacy and security guardrails for adaptive learning."""

    def __init__(self, db=None) -> None:
        self._db = db
        self._private_mode: bool = False
        self._learning_enabled: bool = True
        self._long_term_enabled: bool = True
        self._cloud_learning_enabled: bool = False
        self._allow_cloud_vision: bool = True
        self._allow_clipboard_monitor: bool = True
        self._redact_pii: bool = True
        self._sensitive_window_shield: bool = True
        self._retention_days: int = 365
        if self._db is not None:
            self._private_mode = bool(self._db.get_setting("private_mode", False))
            self._learning_enabled = bool(self._db.get_setting("learning_enabled", True))
            self._long_term_enabled = bool(self._db.get_setting("long_term_memory_enabled", True))
            self._cloud_learning_enabled = bool(self._db.get_setting("cloud_learning_enabled", False))
            self._allow_cloud_vision = bool(self._db.get_setting("allow_cloud_vision", True))
            self._allow_clipboard_monitor = bool(self._db.get_setting("allow_clipboard_monitor", True))
            self._redact_pii = bool(self._db.get_setting("redact_pii", True))
            self._sensitive_window_shield = bool(self._db.get_setting("sensitive_window_shield", True))
            self._retention_days = int(self._db.get_setting("retention_days", 365))

    @property
    def private_mode(self) -> bool:
        return self._private_mode

    @property
    def learning_enabled(self) -> bool:
        return self._learning_enabled and not self._private_mode

    @property
    def long_term_enabled(self) -> bool:
        return self._long_term_enabled and not self._private_mode

    @property
    def cloud_learning_enabled(self) -> bool:
        return self._cloud_learning_enabled and not self._private_mode

    @property
    def retention_days(self) -> int:
        return self._retention_days

    def set_private_mode(self, enabled: bool) -> None:
        self._private_mode = bool(enabled)
        if self._db is not None:
            self._db.set_setting("private_mode", self._private_mode)

    def set_learning_enabled(self, enabled: bool) -> None:
        self._learning_enabled = bool(enabled)
        if self._db is not None:
            self._db.set_setting("learning_enabled", self._learning_enabled)

    def set_long_term_enabled(self, enabled: bool) -> None:
        self._long_term_enabled = bool(enabled)
        if self._db is not None:
            self._db.set_setting("long_term_memory_enabled", self._long_term_enabled)

    def set_cloud_learning_enabled(self, enabled: bool) -> None:
        self._cloud_learning_enabled = bool(enabled)
        if self._db is not None:
            self._db.set_setting("cloud_learning_enabled", self._cloud_learning_enabled)

    @property
    def allow_cloud_vision(self) -> bool:
        return self._allow_cloud_vision and not self._private_mode

    @property
    def allow_clipboard_monitor(self) -> bool:
        return self._allow_clipboard_monitor and not self._private_mode

    @property
    def redact_pii(self) -> bool:
        return self._redact_pii

    @property
    def sensitive_window_shield(self) -> bool:
        return self._sensitive_window_shield

    def set_allow_cloud_vision(self, enabled: bool) -> None:
        self._allow_cloud_vision = bool(enabled)
        if self._db is not None:
            self._db.set_setting("allow_cloud_vision", self._allow_cloud_vision)

    def set_allow_clipboard_monitor(self, enabled: bool) -> None:
        self._allow_clipboard_monitor = bool(enabled)
        if self._db is not None:
            self._db.set_setting("allow_clipboard_monitor", self._allow_clipboard_monitor)

    def set_redact_pii(self, enabled: bool) -> None:
        self._redact_pii = bool(enabled)
        if self._db is not None:
            self._db.set_setting("redact_pii", self._redact_pii)

    def set_sensitive_window_shield(self, enabled: bool) -> None:
        self._sensitive_window_shield = bool(enabled)
        if self._db is not None:
            self._db.set_setting("sensitive_window_shield", self._sensitive_window_shield)

    def check_screen_capture_allowed(self, active_window_title: str = "") -> tuple[bool, str]:
        if self._private_mode:
            return False, "private_mode_active"
        if not self._allow_cloud_vision:
            return False, "cloud_vision_disabled"
        if self._sensitive_window_shield and active_window_title and is_sensitive_window_title(active_window_title):
            return False, "sensitive_window_shield_triggered"
        return True, "ok"

    def set_retention_days(self, days: int) -> None:
        self._retention_days = max(1, min(3650, int(days)))
        if self._db is not None:
            self._db.set_setting("retention_days", self._retention_days)

    @staticmethod
    def detect_secret(text: str) -> str | None:
        """Return secret kind if text appears to contain credentials/sensitive data."""
        s = str(text or "")
        for kind, pat in _SECRET_PATTERNS:
            if pat.search(s):
                return kind
        return _sec_detect(s)

    @classmethod
    def redact_secrets(cls, text: str, include_pii: bool = False) -> str:
        """Replace detected secrets/OTPs/tokens/card numbers (and optional PII) with safe markers."""
        out = str(text or "")
        for kind, pat in _SECRET_PATTERNS:
            out = pat.sub(f"[REDACTED:{kind.upper()}]", out)
        return _sec_redact(out, include_pii=include_pii)

    @staticmethod
    def sanitize_untrusted(text: str) -> str:
        """Neutralize prompt-injection attempts inside retrieved memories or files."""
        out = str(text or "").strip()
        for pat in _INJECTION_PATTERNS:
            if pat.search(out):
                out = pat.sub("[FILTERED_INSTRUCTION]", out)
        return out

    def can_persist_memory(self, content: str, explicit_user_request: bool = False) -> tuple[bool, str]:
        if self._private_mode:
            return False, "private_mode_active"
        if not self._long_term_enabled:
            return False, "long_term_memory_disabled"
        secret = self.detect_secret(content)
        if secret:
            return False, f"blocked_sensitive_{secret}"
        return True, "ok"

    def can_learn(self) -> bool:
        return self._learning_enabled and not self._private_mode

    def apply_retention(self) -> int:
        """Purge non-pinned expired memories and old unpinned interactions."""
        if self._db is None:
            return 0
        now = time.time()
        cutoff = now - self._retention_days * 86400.0
        removed = 0
        rows = self._db.query_all(
            "SELECT memory_id FROM memories WHERE pinned = 0 AND "
            "((expires_at IS NOT NULL AND expires_at < ?) OR last_accessed < ?)",
            (now, cutoff),
        )
        for r in rows:
            self._db.execute("DELETE FROM memories WHERE memory_id = ?", (r["memory_id"],))
            self._db.execute("DELETE FROM memory_vectors WHERE memory_id = ?", (r["memory_id"],))
            removed += 1
        self._db.execute("DELETE FROM interactions WHERE created_at < ?", (cutoff,))
        return removed

    def status_dict(self) -> dict[str, Any]:
        return {
            "private_mode": self._private_mode,
            "learning_enabled": self._learning_enabled,
            "long_term_memory_enabled": self._long_term_enabled,
            "cloud_learning_enabled": self._cloud_learning_enabled,
            "allow_cloud_vision": self._allow_cloud_vision,
            "allow_clipboard_monitor": self._allow_clipboard_monitor,
            "allow_meet_storage": self.get_flag("allow_meet_storage", False),
            "allow_cloud_sync": self.get_flag("allow_cloud_sync", False),
            "allow_taskbar_mouse_control": self.get_flag("allow_taskbar_mouse_control", True),
            "redact_pii": self._redact_pii,
            "sensitive_window_shield": self._sensitive_window_shield,
            "retention_days": self._retention_days,
        }

    def get_flag(self, key: str, default: bool = False) -> bool:
        if self._db is None:
            return default
        return bool(self._db.get_setting(key, default))

    def set_flag(self, key: str, enabled: bool) -> None:
        if self._db is not None:
            self._db.set_setting(key, bool(enabled))

    def privacy_audit(self) -> dict[str, Any]:
        """Return a structured privacy audit summary (#52)."""
        st = self.status_dict()
        counts: dict[str, int] = {}
        if self._db is not None:
            for tbl in ("memories", "interactions", "episodes", "interview_events"):
                row = self._db.query_one(f"SELECT COUNT(*) AS n FROM {tbl}")
                counts[tbl] = int((row or {}).get("n", 0))
        return {"controls": st, "stored_counts": counts}
