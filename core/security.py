"""
Centralized Security, Atomic I/O, DPAPI Secret Encryption, and Privacy Helpers for F.R.I.D.A.Y..

Provides:
- Atomic crash-safe file writes (temp file + flush + fsync + os.replace)
- Windows DPAPI (CryptProtectData / CryptUnprotectData) user-scoped secret storage
- Persistent user-profile directory (%LOCALAPPDATA%\\DIMISI\\F.R.I.D.A.Y.) that survives builds/moves
- Expanded secret & PII redaction (Gemini AIza/AQ keys, JWTs, Bearer tokens, passwords, cards, emails, phones)
- Path-traversal & sensitive-window guards
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import os
import re
import threading
from pathlib import Path
from typing import Any


_SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("gemini_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GEMINI_KEY]"),
    ("google_aq_key", re.compile(r"\bAQ\.[0-9A-Za-z\-_\.]{20,}\b"), "[REDACTED_GEMINI_KEY]"),
    ("api_key", re.compile(r"\bsk-[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    ("github_token", re.compile(r"\bgh[pousr]_[0-9A-Za-z]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    ("jwt", re.compile(r"\beyJ[0-9A-Za-z\-_]{10,}\.[0-9A-Za-z\-_]{10,}\.[0-9A-Za-z\-_]{8,}\b"), "[REDACTED_JWT]"),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.I), "[REDACTED_PRIVATE_KEY]"),
    ("bearer", re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED_TOKEN]"),
    ("password_kv", re.compile(r"(?i)\b(?:password|passwd|pwd|passcode|pin\s*code)\s*(?:is|=|:)\s*['\"]?[^\s'\"]{3,}"), "[REDACTED_PASSWORD]"),
    ("otp_kv", re.compile(r"(?i)\b(?:otp|one[\s\-]?time\s+password|verification\s+code|2fa\s+code)\s*(?:is|=|:)?\s*\d{4,8}\b"), "[REDACTED_OTP]"),
    ("token_kv", re.compile(r"(?i)\b(?:access[_\s]?token|auth[_\s]?token|secret[_\s]?key|api[_\s]?key)\s*(?:is|=|:)\s*['\"]?[A-Za-z0-9\-_\.=]{10,}"), "[REDACTED_TOKEN]"),
    ("card_num", re.compile(r"\b(?:\d{4}[\s\-]?){3}\d{4}\b"), "[REDACTED_CARD]"),
    ("cvv_kv", re.compile(r"(?i)\b(?:cvv|cvc)\s*(?:is|=|:)?\s*\d{3,4}\b"), "[REDACTED_CVV]"),
    ("upi_pin", re.compile(r"(?i)\bupi\s*pin\s*(?:is|=|:)?\s*\d{4,6}\b"), "[REDACTED_UPI_PIN]"),
]

_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("phone", re.compile(r"(?<!\d)(?:\+\d{1,3}[\s\-]?)?(?:\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4}|\d{10})(?!\d)"), "[REDACTED_PHONE]"),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[REDACTED_ID]"),
]

_SENSITIVE_WINDOW_RE = re.compile(
    r"(?i)\b("
    r"1password|bitwarden|keepass|lastpass|dashlane|keeper|"
    r"windows\s+security|credential\s+manager|private\s+browsing|"
    r"inprivate|incognito|tor\s+browser|netbanking|internet\s+banking|"
    r"upi\s+pin|card\s+payment|checkout|authenticator|ssh\s+key|gpg"
    r")\b"
)

_IO_LOCK = threading.RLock()
_DPAPI_ENTROPY = b"DIMISI.F.R.I.D.A.Y..SECRET.V2"


def user_data_dir() -> Path:
    """Persistent per-user directory that survives app rebuilds & directory moves."""
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        path = root / "DIMISI" / "F.R.I.D.A.Y."
    elif os.uname().sysname == "Darwin":  # pragma: no cover
        path = Path.home() / "Library" / "Application Support" / "DIMISI" / "F.R.I.D.A.Y."
    else:  # pragma: no cover
        root = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        path = root / "dimisi" / "friday"
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Crash-safe atomic write via sibling temp file + fsync + os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    with _IO_LOCK:
        try:
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
            os.replace(tmp, target)
            if os.name != "nt":
                try:
                    os.chmod(target, 0o600)
                except OSError:
                    pass
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def atomic_write_json(path: Path, obj: Any, indent: int = 2) -> None:
    atomic_write_text(path, json.dumps(obj, indent=indent, ensure_ascii=False))


def _dpapi_protect_win(plaintext: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

        in_buf = (ctypes.c_ubyte * len(plaintext)).from_buffer_copy(plaintext)
        in_blob = DATA_BLOB(len(plaintext), in_buf)
        ent_buf = (ctypes.c_ubyte * len(_DPAPI_ENTROPY)).from_buffer_copy(_DPAPI_ENTROPY)
        ent_blob = DATA_BLOB(len(_DPAPI_ENTROPY), ent_buf)
        out_blob = DATA_BLOB()

        # CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob), "FRIDAY_SECRET", ctypes.byref(ent_blob),
            None, None, 0x1, ctypes.byref(out_blob)
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect_win(ciphertext: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

        in_buf = (ctypes.c_ubyte * len(ciphertext)).from_buffer_copy(ciphertext)
        in_blob = DATA_BLOB(len(ciphertext), in_buf)
        ent_buf = (ctypes.c_ubyte * len(_DPAPI_ENTROPY)).from_buffer_copy(_DPAPI_ENTROPY)
        ent_blob = DATA_BLOB(len(_DPAPI_ENTROPY), ent_buf)
        out_blob = DATA_BLOB()

        if not crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, ctypes.byref(ent_blob),
            None, None, 0x1, ctypes.byref(out_blob)
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def dpapi_store_path() -> Path:
    return user_data_dir() / "secrets.dpapi.json"


def save_protected_secret(key: str, value: str, store_path: Path | None = None) -> bool:
    """Persist a secret in Windows DPAPI-encrypted user store (or base64-masked store off-Windows)."""
    path = store_path or dpapi_store_path()
    val = (value or "").strip()
    with _IO_LOCK:
        try:
            existing: dict[str, str] = {}
            if path.is_file():
                try:
                    existing = json.loads(path.read_text(encoding="utf-8"))
                    if not isinstance(existing, dict):
                        existing = {}
                except Exception:
                    existing = {}
            if not val:
                existing.pop(key, None)
                atomic_write_json(path, existing)
                return True
            raw = val.encode("utf-8")
            enc = _dpapi_protect_win(raw)
            if enc is not None:
                existing[key] = "dpapi:" + base64.b64encode(enc).decode("ascii")
            else:
                # Portable fallback: still avoid plain-text JSON key visibility
                existing[key] = "b64:" + base64.b64encode(raw).decode("ascii")
            atomic_write_json(path, existing)
            return True
        except Exception:
            return False


def load_protected_secret(key: str, store_path: Path | None = None) -> str | None:
    path = store_path or dpapi_store_path()
    if not path.is_file():
        return None
    with _IO_LOCK:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            entry = data.get(key) if isinstance(data, dict) else None
            if not isinstance(entry, str) or not entry:
                return None
            if entry.startswith("dpapi:"):
                raw = _dpapi_unprotect_win(base64.b64decode(entry[6:]))
                return raw.decode("utf-8").strip() if raw else None
            if entry.startswith("b64:"):
                return base64.b64decode(entry[4:]).decode("utf-8").strip()
            return entry.strip()
        except Exception:
            return None


def redact_secrets(text: str, include_pii: bool = False) -> str:
    """Redact credentials, API keys, tokens, cards, and optionally PII."""
    out = str(text or "")
    for _kind, pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    if include_pii:
        for _kind, pat, repl in _PII_PATTERNS:
            out = pat.sub(repl, out)
    return out


def detect_secret(text: str) -> str | None:
    s = str(text or "")
    for kind, pat, _repl in _SECRET_PATTERNS:
        if pat.search(s):
            return kind
    return None


def is_sensitive_window_title(title: str) -> bool:
    """True when an active window title suggests passwords, private browsing, or banking."""
    return bool(_SENSITIVE_WINDOW_RE.search(str(title or "")))


def safe_resolve_within(path: str | Path, allowed_roots: tuple[Path, ...]) -> Path:
    """Resolve `path` and verify it sits inside one of `allowed_roots` without symlink escape."""
    p = Path(path).expanduser()
    resolved = p.resolve()
    for root in allowed_roots:
        r_res = root.expanduser().resolve()
        if resolved == r_res or resolved.is_relative_to(r_res):
            return resolved
    raise ValueError(f"Path '{resolved}' is outside permitted roots.")


def sanitize_filename(name: str, default: str = "file") -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "")).strip(" .")
    return clean[:120] or default
