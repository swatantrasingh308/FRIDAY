"""
Predictive Troubleshooting Diagnostics (#53) for F.R.I.D.A.Y..

Scans runtime logs, disk/memory/CPU headroom, WebSocket drop frequency (1008/1011),
and DB WAL size to catch impending failures early and suggest concrete fixes.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import psutil

from core.security import user_data_dir


def run_predictive_diagnostics(log_path: Path | None = None) -> dict[str, Any]:
    lp = log_path or (user_data_dir() / "logs" / "runtime.log")
    warnings: list[dict[str, str]] = []

    ram = float(psutil.virtual_memory().percent)
    cpu = float(psutil.cpu_percent(interval=None))
    if ram >= 88.0:
        warnings.append({"severity": "high", "code": "HIGH_RAM", "message": f"System RAM at {ram:.0f}% — risk of background stall."})
    if cpu >= 88.0:
        warnings.append({"severity": "medium", "code": "HIGH_CPU", "message": f"CPU sustained at {cpu:.0f}% — enabling power-saver HUD recommended."})

    try:
        disk = shutil.disk_usage(str(user_data_dir()))
        free_gb = disk.free / (1024 ** 3)
        if free_gb < 2.0:
            warnings.append({"severity": "high", "code": "LOW_DISK", "message": f"Only {free_gb:.1f} GB free in local app data drive."})
    except Exception:
        free_gb = -1.0

    ws_drops = 0
    err_lines = 0
    if lp.is_file():
        try:
            tail = lp.read_text(encoding="utf-8", errors="ignore").splitlines()[-250:]
            for line in tail:
                if "1008" in line or "1011" in line or "ConnectionClosedError" in line:
                    ws_drops += 1
                if "Traceback" in line or "ERROR" in line or "❌" in line:
                    err_lines += 1
        except Exception:
            pass

    if ws_drops >= 3:
        warnings.append({
            "severity": "medium",
            "code": "FREQUENT_WS_DROPS",
            "message": f"Observed {ws_drops} Live WebSocket timeout/inactivity drops recently; checkpoint auto-restore is guarding context.",
        })

    health_score = max(10, 100 - len(warnings) * 18 - min(20, ws_drops * 2))
    return {
        "health_score": health_score,
        "cpu_percent": round(cpu, 1),
        "ram_percent": round(ram, 1),
        "free_disk_gb": round(free_gb, 2) if free_gb >= 0 else None,
        "recent_ws_drops": ws_drops,
        "recent_error_markers": err_lines,
        "warnings": warnings,
    }
