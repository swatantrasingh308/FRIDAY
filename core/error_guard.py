"""
Proactive Error Handling, Circuit Breakers, Pre-Flight Repair & Retries for F.R.I.D.A.Y..

Prevents cascading failures by:
- Running pre-flight path / dependency / argument repairs BEFORE crashing
- Tracking per-provider/tool circuit breakers (stops hammering dead endpoints)
- Performing bounded exponential-backoff retries on transient failures
- Generating human-actionable recovery hints instead of raw tracebacks
"""

from __future__ import annotations

import importlib.util
import random
import threading
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

T = TypeVar("T")


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, recovery_sec: float = 120.0) -> None:
        self.failure_threshold = max(1, int(failure_threshold))
        self.recovery_sec = max(5.0, float(recovery_sec))
        self._lock = threading.Lock()
        self._state: dict[str, dict[str, Any]] = {}

    def is_open(self, key: str) -> bool:
        with self._lock:
            st = self._state.get(key)
            if not st:
                return False
            if st["open_until"] > time.monotonic():
                return True
            if st["open_until"] > 0:
                # Half-open reset
                st["open_until"] = 0.0
                st["failures"] = max(0, self.failure_threshold - 1)
            return False

    def record_success(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def record_failure(self, key: str, reason: str = "") -> bool:
        now = time.monotonic()
        with self._lock:
            st = self._state.setdefault(key, {"failures": 0, "open_until": 0.0, "last_reason": ""})
            st["failures"] += 1
            st["last_reason"] = str(reason)[:180]
            if st["failures"] >= self.failure_threshold:
                st["open_until"] = now + self.recovery_sec
                return True
            return False

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            return {
                k: {
                    "failures": v["failures"],
                    "open": v["open_until"] > now,
                    "remaining_sec": round(max(0.0, v["open_until"] - now), 1),
                    "last_reason": v["last_reason"],
                }
                for k, v in self._state.items()
            }


_BREAKER = CircuitBreaker()


def get_circuit_breaker() -> CircuitBreaker:
    return _BREAKER


def is_transient_error(exc: BaseException | str) -> bool:
    msg = str(exc or "").lower()
    return any(tok in msg for tok in (
        "timeout", "timed out", "temporarily", "connection reset",
        "connection aborted", "remote end closed", "503", "502", "504",
        "try again", "rate limit", "429", "resource_exhausted",
    ))


def retry_with_backoff(
    fn: Callable[[], T],
    retries: int = 2,
    base_delay: float = 0.35,
    max_delay: float = 4.0,
    retry_if: Callable[[Exception], bool] = is_transient_error,
) -> T:
    last_err: Exception | None = None
    for attempt in range(max(0, int(retries)) + 1):
        try:
            return fn()
        except Exception as e:
            last_err = e
            if attempt >= retries or not retry_if(e):
                raise
            delay = min(max_delay, base_delay * (2 ** attempt)) + random.uniform(0.0, 0.15)
            time.sleep(delay)
    raise last_err  # type: ignore[misc]


def repair_file_path_hint(raw_path: str) -> tuple[Path | None, str]:
    """Proactively locate a missing file across Desktop, Downloads, Documents, or CWD."""
    p_str = str(raw_path or "").strip().strip("\"'")
    if not p_str:
        return None, "No file path provided."
    p = Path(p_str).expanduser()
    if p.exists():
        return p.resolve(), "ok"
    name = p.name
    if name:
        for base in (Path.cwd(), Path.home() / "Desktop", Path.home() / "Downloads", Path.home() / "Documents"):
            cand = base / name
            if cand.exists():
                return cand.resolve(), f"Found at {cand.resolve()}"
    return None, f"File not found: '{raw_path}'. Check the filename or drag-and-drop it into F.R.I.D.A.Y.."


def check_dependency(package_name: str, import_name: str | None = None) -> tuple[bool, str]:
    mod = import_name or package_name.replace("-", "_")
    if importlib.util.find_spec(mod) is not None:
        return True, "ok"
    return False, f"Optional dependency '{package_name}' is not installed. Run: pip install {package_name}"


def preflight_tool(tool_name: str, parameters: dict[str, Any] | None) -> tuple[dict[str, Any], str | None]:
    """Validate & auto-repair common parameters before tool execution.
    Returns (repaired_params, blocking_message_or_None)."""
    params = dict(parameters or {})
    if tool_name in ("file_processor", "code_helper") and params.get("file_path"):
        raw = str(params["file_path"]).strip()
        if raw and not Path(raw).expanduser().exists():
            found, note = repair_file_path_hint(raw)
            if found is not None:
                params["file_path"] = str(found)
            elif tool_name == "file_processor":
                return params, note
    return params, None


def format_actionable_error(tool_name: str, exc: BaseException | str) -> str:
    msg = str(exc or "").strip()
    low = msg.lower()
    if "no module named" in low:
        mod = msg.split("'")[-2] if "'" in msg else "required package"
        return f"Tool '{tool_name}' needs Python package '{mod}'. Install it with: pip install {mod}."
    if "permission denied" in low or "access is denied" in low:
        return f"Tool '{tool_name}' hit a permission error ({msg[:100]}). Close any app locking the file or use a user-owned folder."
    if "timed out" in low or "timeout" in low:
        return f"Tool '{tool_name}' timed out ({msg[:100]}). Retry or check your network/service availability."
    if "connection" in low or "getaddrinfo" in low:
        return f"Tool '{tool_name}' could not reach the remote service; offline fallback or retry is recommended."
    return f"Tool '{tool_name}' failed cleanly: {msg[:180]}"
