"""
Fast Tool Runtime, TTL/LRU Cache & Telemetry for F.R.I.D.A.Y..

Reduces tool latency via:
- Thread-safe bounded TTL cache for pure/read-only lookups (system_status, weather, web_search, recall)
- Per-tool latency histograms (count, avg, p95, cache_hit_rate)
- Safe concurrency classification so independent tool calls in a single turn run in parallel
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict, deque
from typing import Any, Callable


# Read-only tools safe to memoize for a short TTL and safe to run in parallel
_READONLY_TTL_DEFAULTS: dict[str, float] = {
    "system_status": 1.5,
    "weather_report": 180.0,
    "web_search": 90.0,
    "recall_memory": 4.0,
    "local_vision": 1.5,
    "translate_text": 300.0,
    "architecture_validator": 30.0,
}

# Mutating tools that must stay serialized in order
_SERIAL_TOOLS = {
    "file_controller", "computer_control", "computer_settings",
    "desktop", "send_message", "code_helper", "dev_agent",
    "open_app", "undo", "save_memory", "reminder", "shutdown_friday",
}


class ToolRuntime:
    def __init__(self, max_cache_entries: int = 256) -> None:
        self._lock = threading.RLock()
        self._max_entries = max(32, int(max_cache_entries))
        self._cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._latencies: dict[str, deque[float]] = {}
        self._hits: dict[str, int] = {}
        self._misses: dict[str, int] = {}
        self._errors: dict[str, int] = {}
        self._ttl_scale: float = 1.0

    def set_ttl_scale(self, scale: float) -> None:
        with self._lock:
            self._ttl_scale = max(0.25, min(3.0, float(scale)))

    @staticmethod
    def is_parallel_safe(tool_name: str) -> bool:
        return (tool_name or "").strip() not in _SERIAL_TOOLS

    @staticmethod
    def _make_key(tool_name: str, args: dict[str, Any] | None) -> str:
        norm = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
        digest = hashlib.blake2b(norm.encode("utf-8"), digest_size=12).hexdigest()
        return f"{tool_name}:{digest}"

    def get_cached(self, tool_name: str, args: dict[str, Any] | None) -> str | None:
        ttl = _READONLY_TTL_DEFAULTS.get(tool_name, 0.0)
        if ttl <= 0:
            return None
        key = self._make_key(tool_name, args)
        now = time.monotonic()
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                self._misses[tool_name] = self._misses.get(tool_name, 0) + 1
                return None
            exp, val = entry
            if now >= exp:
                self._cache.pop(key, None)
                self._misses[tool_name] = self._misses.get(tool_name, 0) + 1
                return None
            self._cache.move_to_end(key)
            self._hits[tool_name] = self._hits.get(tool_name, 0) + 1
            return val

    def put_cached(self, tool_name: str, args: dict[str, Any] | None, result: str, ttl: float | None = None) -> None:
        base_ttl = ttl if ttl is not None else _READONLY_TTL_DEFAULTS.get(tool_name, 0.0)
        if base_ttl <= 0 or not result:
            return
        low = result.lower()
        if any(m in low for m in ("failed:", "error:", "timed out", "unavailable")):
            return
        key = self._make_key(tool_name, args)
        with self._lock:
            eff_ttl = base_ttl * self._ttl_scale
            self._cache[key] = (time.monotonic() + eff_ttl, result)
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_entries:
                self._cache.popitem(last=False)

    def invalidate_tool(self, tool_name: str) -> None:
        prefix = f"{tool_name}:"
        with self._lock:
            for k in [k for k in self._cache if k.startswith(prefix)]:
                self._cache.pop(k, None)

    def invalidate_all(self) -> None:
        with self._lock:
            self._cache.clear()

    def record_latency(self, tool_name: str, elapsed_ms: float, ok: bool = True) -> None:
        with self._lock:
            dq = self._latencies.setdefault(tool_name, deque(maxlen=40))
            dq.append(max(0.0, float(elapsed_ms)))
            if not ok:
                self._errors[tool_name] = self._errors.get(tool_name, 0) + 1

    def run_timed(self, tool_name: str, args: dict[str, Any] | None, fn: Callable[[], str]) -> tuple[str, float, bool]:
        cached = self.get_cached(tool_name, args)
        if cached is not None:
            self.record_latency(tool_name, 0.2, ok=True)
            return cached, 0.2, True
        t0 = time.perf_counter()
        ok = True
        try:
            res = str(fn() or "Done.")
            if res.lower().startswith(("tool '", "failed:", "error:")):
                ok = False
        except Exception as e:
            ok = False
            res = f"Tool '{tool_name}' failed: {e}"
        ms = (time.perf_counter() - t0) * 1000.0
        self.record_latency(tool_name, ms, ok=ok)
        if ok:
            self.put_cached(tool_name, args, res)
        return res, ms, False

    def stats_snapshot(self) -> dict[str, Any]:
        with self._lock:
            tools: dict[str, Any] = {}
            all_names = set(self._latencies) | set(self._hits) | set(self._misses)
            for name in sorted(all_names):
                vals = sorted(self._latencies.get(name, ()))
                n = len(vals)
                avg = sum(vals) / n if n else 0.0
                p95 = vals[min(n - 1, int(0.95 * (n - 1)))] if n else 0.0
                h = self._hits.get(name, 0)
                m = self._misses.get(name, 0)
                tools[name] = {
                    "calls": n,
                    "avg_ms": round(avg, 1),
                    "p95_ms": round(p95, 1),
                    "cache_hits": h,
                    "cache_misses": m,
                    "errors": self._errors.get(name, 0),
                }
            return {
                "cache_size": len(self._cache),
                "ttl_scale": round(self._ttl_scale, 2),
                "tools": tools,
            }


_RUNTIME: ToolRuntime | None = None
_RT_LOCK = threading.Lock()


def get_tool_runtime() -> ToolRuntime:
    global _RUNTIME
    with _RT_LOCK:
        if _RUNTIME is None:
            _RUNTIME = ToolRuntime()
        return _RUNTIME
