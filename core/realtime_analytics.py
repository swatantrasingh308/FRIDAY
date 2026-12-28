"""
Real-Time Ring-Buffered Telemetry & Analytics Engine (Pillar 6) for F.R.I.D.A.Y.

Guarantees:
  * Bounded RAM (`deque(maxlen=120)`) — zero disk spam, zero audio/UI blocking.
  * 100% real readings via `psutil` + real `[AudioStats]` / turn latency / tool metrics.
  * Zero fake charts or simulated data — unavailable sensors return `None`.
  * Anomaly detection with cooldown throttling so alerts never spam logs.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    lo = int(math.floor(k))
    hi = min(len(s) - 1, lo + 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


class RealtimeAnalytics:
    def __init__(self, max_samples: int = 120, alert_cooldown_sec: float = 30.0) -> None:
        self._lock = threading.RLock()
        self._max_samples = max(16, int(max_samples))
        self._alert_cooldown = max(5.0, float(alert_cooldown_sec))
        self._started_at = time.time()

        self._audio_turns: deque[dict[str, Any]] = deque(maxlen=self._max_samples)
        self._turn_latencies_ms: deque[float] = deque(maxlen=self._max_samples)
        self._tool_calls: deque[dict[str, Any]] = deque(maxlen=self._max_samples)
        self._api_errors: deque[dict[str, Any]] = deque(maxlen=60)
        self._alerts: deque[dict[str, Any]] = deque(maxlen=40)
        self._alert_last_ts: dict[str, float] = {}
        self._net_prev: tuple[float, int, int] | None = None

    def _emit_alert(self, key: str, severity: str, message: str, *, now: float | None = None) -> dict[str, Any] | None:
        ts = time.time() if now is None else now
        with self._lock:
            last = self._alert_last_ts.get(key, 0.0)
            if (ts - last) < self._alert_cooldown:
                return None
            self._alert_last_ts[key] = ts
            item = {"key": key, "severity": severity, "message": message, "ts": round(ts, 1)}
            self._alerts.append(item)
            return item

    def record_audio_turn(self, summary: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(summary, dict):
            return None
        row = {
            "ts": round(time.time(), 1),
            "turn_id": summary.get("turn_id"),
            "arr_p95": float((summary.get("arrival_ms_p50_p95_max") or [0, 0, 0])[1]),
            "buf_min": float((summary.get("buf_ms_min_max") or [0, 0])[0]),
            "buf_max": float((summary.get("buf_ms_min_max") or [0, 0])[1]),
            "underflows_mid": int(summary.get("underflows_mid", 0)),
            "rebuffer": int(summary.get("rebuffer", 0)),
            "input_overflows": int(summary.get("input_overflows", 0)),
        }
        with self._lock:
            self._audio_turns.append(row)
        if row["rebuffer"] >= 2 or row["underflows_mid"] >= 2:
            return self._emit_alert(
                "audio_jitter",
                "warning",
                f"Audio stutter detected (rebuffers={row['rebuffer']}, underflows={row['underflows_mid']}).",
            )
        return None

    def record_turn_latency(self, latency_ms: float) -> None:
        val = max(0.0, float(latency_ms))
        with self._lock:
            self._turn_latencies_ms.append(round(val, 1))

    def record_tool_call(self, tool_name: str, duration_ms: float, ok: bool) -> dict[str, Any] | None:
        with self._lock:
            self._tool_calls.append({
                "ts": round(time.time(), 1),
                "tool": str(tool_name),
                "ms": round(max(0.0, float(duration_ms)), 1),
                "ok": bool(ok),
            })
            recent = [r for r in self._tool_calls if r["tool"] == tool_name][-6:]
            if len(recent) >= 4:
                fail_rate = sum(1 for r in recent if not r["ok"]) / len(recent)
                if fail_rate >= 0.5:
                    return self._emit_alert(
                        f"tool_fail:{tool_name}",
                        "warning",
                        f"Tool '{tool_name}' failed {int(fail_rate * 100)}% of last {len(recent)} calls.",
                    )
        return None

    def record_api_error(self, source: str, message: str) -> dict[str, Any] | None:
        with self._lock:
            self._api_errors.append({
                "ts": round(time.time(), 1),
                "source": str(source)[:40],
                "message": str(message)[:160],
            })
        return self._emit_alert(f"api_err:{source}", "warning", f"API error ({source}): {message[:100]}")

    def sample_system(self) -> dict[str, Any]:
        """Collect real OS metrics via psutil (non-blocking)."""
        out: dict[str, Any] = {
            "cpu_pct": None,
            "ram_pct": None,
            "ram_used_gb": None,
            "ram_total_gb": None,
            "disk_pct": None,
            "net_rx_kbps": None,
            "net_tx_kbps": None,
            "battery_pct": None,
        }
        try:
            import psutil
            out["cpu_pct"] = round(float(psutil.cpu_percent(interval=None)), 1)
            vm = psutil.virtual_memory()
            out["ram_pct"] = round(float(vm.percent), 1)
            out["ram_used_gb"] = round(vm.used / (1024 ** 3), 2)
            out["ram_total_gb"] = round(vm.total / (1024 ** 3), 2)
            du = psutil.disk_usage(".")
            out["disk_pct"] = round(float(du.percent), 1)
            now = time.monotonic()
            ni = psutil.net_io_counters()
            if ni is not None:
                with self._lock:
                    if self._net_prev is not None:
                        pt, prx, ptx = self._net_prev
                        dt = max(0.05, now - pt)
                        out["net_rx_kbps"] = round(max(0, ni.bytes_recv - prx) / dt / 1024.0, 1)
                        out["net_tx_kbps"] = round(max(0, ni.bytes_sent - ptx) / dt / 1024.0, 1)
                    self._net_prev = (now, int(ni.bytes_recv), int(ni.bytes_sent))
            bat = psutil.sensors_battery()
            if bat is not None:
                out["battery_pct"] = round(float(bat.percent), 0)
            if out["ram_pct"] is not None and out["ram_pct"] >= 90.0:
                self._emit_alert("ram_high", "warning", f"High RAM usage: {out['ram_pct']}%.")
            if out["cpu_pct"] is not None and out["cpu_pct"] >= 95.0:
                self._emit_alert("cpu_high", "warning", f"High CPU usage: {out['cpu_pct']}%.")
        except Exception:
            pass
        return out

    def snapshot(self) -> dict[str, Any]:
        sys_m = self.sample_system()
        with self._lock:
            audio = list(self._audio_turns)
            lats = list(self._turn_latencies_ms)
            tools = list(self._tool_calls)
            alerts = list(self._alerts)[-10:]
            errs = list(self._api_errors)[-5:]

        tool_ms = [t["ms"] for t in tools]
        tool_fail = sum(1 for t in tools if not t["ok"])
        arr_vals = [a["arr_p95"] for a in audio]
        return {
            "ts": round(time.time(), 1),
            "uptime_sec": round(time.time() - self._started_at, 1),
            "system": sys_m,
            "audio": {
                "turns": len(audio),
                "arr_p95_ms": _pct(arr_vals, 0.95) if arr_vals else 0.0,
                "rebuffers": sum(a["rebuffer"] for a in audio),
                "underflows_mid": sum(a["underflows_mid"] for a in audio),
                "input_overflows": sum(a["input_overflows"] for a in audio),
            },
            "latency": {
                "samples": len(lats),
                "p50_ms": _pct(lats, 0.50),
                "p95_ms": _pct(lats, 0.95),
            },
            "tools": {
                "calls": len(tools),
                "failures": tool_fail,
                "fail_rate": round(tool_fail / len(tools), 3) if tools else 0.0,
                "p50_ms": _pct(tool_ms, 0.50),
                "p95_ms": _pct(tool_ms, 0.95),
            },
            "recent_errors": errs,
            "alerts": alerts,
        }


_SINGLETON: RealtimeAnalytics | None = None
_LOCK = threading.Lock()


def get_analytics() -> RealtimeAnalytics:
    global _SINGLETON
    with _LOCK:
        if _SINGLETON is None:
            _SINGLETON = RealtimeAnalytics()
        return _SINGLETON
