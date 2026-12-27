"""
Structured rotating redacted logger for F.R.I.D.A.Y. (`logs/friday.log`).

Never logs API keys, OAuth tokens, passwords, Bearer headers, emails, or
private meeting transcripts. Safe to import from any thread.
"""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from core.security import redact_secrets

_REDACT_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"AQ\.[0-9A-Za-z_\-\.]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z_\-]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"ghp_[0-9A-Za-z]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(\"token\"\s*:\s*\")[^\"]+(\")"), r"\1[REDACTED]\2"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]


def redact_text(msg: str) -> str:
    s = redact_secrets(str(msg or ""), include_pii=False)
    for pat, repl in _REDACT_PATTERNS:
        s = pat.sub(repl, s)
    return s


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raw = super().format(record)
        return redact_text(raw)


def _log_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "logs"
    return Path(__file__).resolve().parent.parent / "logs"


_LOGGER: logging.Logger | None = None


def get_logger(name: str = "friday") -> logging.Logger:
    global _LOGGER
    if _LOGGER is None:
        lg = logging.getLogger("friday")
        lg.setLevel(logging.INFO)
        lg.propagate = False
        if not lg.handlers:
            try:
                ld = _log_dir()
                ld.mkdir(parents=True, exist_ok=True)
                fh = RotatingFileHandler(
                    str(ld / "friday.log"),
                    maxBytes=2 * 1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                )
                fh.setFormatter(_RedactingFormatter(
                    "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
                ))
                lg.addHandler(fh)
            except Exception:
                lg.addHandler(logging.NullHandler())
        _LOGGER = lg
    return _LOGGER.getChild(name) if name != "friday" else _LOGGER
