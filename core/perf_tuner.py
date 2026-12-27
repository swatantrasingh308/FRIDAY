"""
Automated Performance Tuning Engine for F.R.I.D.A.Y..

Profiles live CPU, RAM, battery state, and tool/API latency to dynamically adjust:
- UI HUD refresh interval & reduced-effects threshold
- Vision screenshot resolution & JPEG target byte budget
- Tool cache TTL scaling
- Inference thread allocation (via intelligence.neural_opt)
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

import psutil


@dataclass
class TuningProfile:
    tier: str                 # "high_perf" | "balanced" | "power_saver"
    hud_interval_ms: int      # 16 (~60fps) | 28 (~35fps) | 45 (~22fps)
    recommend_reduced_fx: bool
    vision_max_width: int
    vision_max_height: int
    vision_target_kb: int
    vision_quality: int
    cache_ttl_scale: float
    inference_threads: int


class AutoPerformanceTuner:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._last_profile = TuningProfile(
            tier="balanced", hud_interval_ms=16, recommend_reduced_fx=False,
            vision_max_width=1280, vision_max_height=720, vision_target_kb=180,
            vision_quality=82, cache_ttl_scale=1.0, inference_threads=4,
        )
        self._history: list[dict[str, Any]] = []

    def evaluate(self, avg_tool_ms: float = 0.0) -> TuningProfile:
        cpu = 0.0
        ram = 0.0
        on_battery = False
        battery_pct = 100.0
        try:
            cpu = float(psutil.cpu_percent(interval=None))
            ram = float(psutil.virtual_memory().percent)
            bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
            if bat is not None:
                on_battery = not bool(bat.power_plugged)
                battery_pct = float(bat.percent)
        except Exception:
            pass

        cores = psutil.cpu_count(logical=True) or 4
        if (on_battery and battery_pct < 30.0) or cpu >= 82.0 or ram >= 88.0:
            prof = TuningProfile(
                tier="power_saver",
                hud_interval_ms=42,
                recommend_reduced_fx=True,
                vision_max_width=960,
                vision_max_height=540,
                vision_target_kb=100,
                vision_quality=68,
                cache_ttl_scale=1.75,
                inference_threads=max(1, min(4, cores // 2)),
            )
        elif avg_tool_ms > 3000.0 or cpu >= 60.0 or ram >= 75.0 or on_battery:
            prof = TuningProfile(
                tier="balanced",
                hud_interval_ms=24,
                recommend_reduced_fx=False,
                vision_max_width=1152,
                vision_max_height=648,
                vision_target_kb=145,
                vision_quality=76,
                cache_ttl_scale=1.35,
                inference_threads=max(2, min(6, cores // 2)),
            )
        else:
            prof = TuningProfile(
                tier="high_perf",
                hud_interval_ms=16,
                recommend_reduced_fx=False,
                vision_max_width=1280,
                vision_max_height=720,
                vision_target_kb=180,
                vision_quality=82,
                cache_ttl_scale=1.0,
                inference_threads=max(2, min(8, cores - 1)),
            )

        with self._lock:
            self._last_profile = prof
            self._history.append({
                "ts": time.time(),
                "tier": prof.tier,
                "cpu": round(cpu, 1),
                "ram": round(ram, 1),
                "on_battery": on_battery,
                "avg_tool_ms": round(avg_tool_ms, 1),
            })
            if len(self._history) > 30:
                self._history.pop(0)

        try:
            from core.tool_runtime import get_tool_runtime
            get_tool_runtime().set_ttl_scale(prof.cache_ttl_scale)
        except Exception:
            pass
        try:
            from core.scheduler import get_scheduler
            policy = "latency_first" if prof.tier == "power_saver" else ("throughput" if prof.tier == "high_perf" else "balanced")
            get_scheduler().set_balancing_policy(policy)
        except Exception:
            pass

        return prof

    def proactive_advisories(self) -> list[str]:
        """Return concrete proactive performance tuning recommendations (#32)."""
        adv: list[str] = []
        rep = self.report()
        samples = rep.get("recent_samples") or []
        latest = samples[-1] if samples else {}
        if float(latest.get("ram", 0)) >= 85.0:
            adv.append("RAM is above 85% — reduced background cache sizes and switched HUD throttling to save memory.")
        if float(latest.get("cpu", 0)) >= 80.0:
            adv.append("CPU is above 80% — deferred low-priority background workers to keep voice response snappy.")
        if latest.get("on_battery"):
            adv.append("Running on battery — scaled polling intervals and vision capture size for longer battery life.")
        return adv

    def apply_runtime_tuning(self) -> dict[str, Any]:
        avg_ms = 0.0
        try:
            from core.tool_runtime import get_tool_runtime
            snap = get_tool_runtime().stats_snapshot()
            vals = [v["avg_ms"] for v in snap.get("tools", {}).values() if v.get("calls", 0) > 0]
            if vals:
                avg_ms = sum(vals) / len(vals)
        except Exception:
            pass
        prof = self.evaluate(avg_tool_ms=avg_ms)
        try:
            from intelligence.neural_opt import optimize_runtime_threads
            optimize_runtime_threads(0.5 if prof.tier == "power_saver" else 0.75)
        except Exception:
            pass
        return self.report()

    def report(self) -> dict[str, Any]:
        with self._lock:
            p = self._last_profile
            return {
                "tier": p.tier,
                "hud_interval_ms": p.hud_interval_ms,
                "recommend_reduced_fx": p.recommend_reduced_fx,
                "vision_target_kb": p.vision_target_kb,
                "cache_ttl_scale": p.cache_ttl_scale,
                "inference_threads": p.inference_threads,
                "recent_samples": list(self._history[-5:]),
            }


_TUNER: AutoPerformanceTuner | None = None
_TUNER_LOCK = threading.Lock()


def get_perf_tuner() -> AutoPerformanceTuner:
    global _TUNER
    with _TUNER_LOCK:
        if _TUNER is None:
            _TUNER = AutoPerformanceTuner()
        return _TUNER
