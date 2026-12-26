"""
System Monitor — background metric checks with voice alert support.
Zero subprocess calls on all platforms — uses ctypes/pynvml/psutil/wmi only.
"""
import ctypes
import platform
import time

import psutil

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

DEFAULT_THRESHOLDS = {
    "cpu":  90.0,
    "ram":  90.0,
    "temp": 85.0,
    "gpu":  95.0,
}

_COOLDOWN   = 300
_CPU_STREAK = 3

# ── NVML DLL cache (Windows: nvml.dll, Linux: libnvidia-ml.so.1) ─────────────
_nvml_lib: object = None
_nvml_ok:  object = None   # None=untested  True=works  False=unavailable


def _nvml_gpu() -> float:
    """GPU utilisation via NVML — zero subprocess on all platforms."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            if _OS == "Windows":
                candidates = ("nvml", r"C:\Windows\System32\nvml.dll")
                _load = ctypes.WinDLL
            else:
                candidates = (
                    "libnvidia-ml.so.1",
                    "libnvidia-ml.so",
                    "libnvidia-ml.dylib",
                )
                _load = ctypes.CDLL
            for name in candidates:
                try:
                    lib = _load(name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            _nvml_ok = False
            return -1.0

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        u = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
        _nvml_ok = True
        return float(u.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


def _get_gpu_usage() -> float:
    # pynvml — subprocess-free, works everywhere if installed
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)
    except Exception:
        pass

    return _nvml_gpu()


def _get_cpu_temp() -> float:
    # psutil — works on Linux; occasionally Windows with proper drivers
    try:
        temps = psutil.sensors_temperatures()
        for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                     "cpu-thermal", "zenpower", "it8688"]:
            if name in temps and temps[name]:
                return temps[name][0].current
        for entries in temps.values():
            if entries:
                return entries[0].current
    except Exception:
        pass

    # Windows: wmi module (pure Python COM, zero subprocess)
    if _OS == "Windows":
        try:
            import wmi  # type: ignore
            w = wmi.WMI(namespace="root/wmi")
            tz = w.MSAcpi_ThermalZoneTemperature()
            if tz:
                return (tz[0].CurrentTemperature / 10.0) - 273.15
        except Exception:
            pass

    return -1.0


def _get_gpu_vram() -> tuple[float | None, float | None]:
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        mi = pynvml.nvmlDeviceGetMemoryInfo(h)
        return round(mi.used / (1024 ** 3), 2), round(mi.total / (1024 ** 3), 2)
    except Exception:
        return None, None


_METRIC_HISTORY: list[dict] = []


def get_system_status() -> dict:
    """Rich snapshot of current system metrics, storage, top processes, battery & health insights."""
    cpu  = psutil.cpu_percent(interval=0.15)
    per_core = psutil.cpu_percent(interval=None, percpu=True)
    ram  = psutil.virtual_memory()
    temp = _get_cpu_temp()
    gpu  = _get_gpu_usage()
    vram_used, vram_total = _get_gpu_vram()

    boot_time   = psutil.boot_time()
    uptime_secs = time.time() - boot_time
    uptime_h    = int(uptime_secs // 3600)
    uptime_m    = int((uptime_secs % 3600) // 60)

    # Disk usage (root / C:\)
    disk_info = {}
    try:
        import os as _os_mod
        root_p = "C:\\" if _OS == "Windows" else "/"
        if not _os_mod.path.exists(root_p):
            root_p = "/"
        du = psutil.disk_usage(root_p)
        disk_info = {
            "percent": round(du.percent, 1),
            "free_gb": round(du.free / 1024 ** 3, 1),
            "total_gb": round(du.total / 1024 ** 3, 1),
        }
    except Exception:
        pass

    # Battery (laptops)
    battery_pct = None
    power_plugged = None
    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            battery_pct = round(float(bat.percent), 1)
            power_plugged = bool(bat.power_plugged)
    except Exception:
        pass

    # Top memory/CPU processes
    top_procs: list[dict] = []
    try:
        procs = []
        for p in psutil.process_iter(["pid", "name", "memory_percent"]):
            info = p.info
            if info and (info.get("memory_percent") or 0) > 0.3:
                procs.append({
                    "pid": info["pid"],
                    "name": (info.get("name") or "")[:32],
                    "ram_pct": round(float(info.get("memory_percent") or 0.0), 1),
                })
        procs.sort(key=lambda x: x["ram_pct"], reverse=True)
        top_procs = procs[:5]
    except Exception:
        pass

    # Anomaly detection & health score
    anomalies: list[str] = []
    if cpu >= 85.0:
        anomalies.append(f"High CPU load ({cpu:.1f}%)")
    if ram.percent >= 88.0:
        anomalies.append(f"High RAM pressure ({ram.percent:.1f}%)")
    if temp > 0 and temp >= 82.0:
        anomalies.append(f"Elevated CPU temperature ({temp:.1f}°C)")
    if disk_info.get("percent", 0) >= 92.0:
        anomalies.append(f"Low disk space ({disk_info.get('free_gb')} GB free)")
    if battery_pct is not None and not power_plugged and battery_pct <= 15.0:
        anomalies.append(f"Low battery ({battery_pct:.0f}%)")

    _METRIC_HISTORY.append({"ts": time.time(), "cpu": cpu, "ram": ram.percent})
    if len(_METRIC_HISTORY) > 30:
        _METRIC_HISTORY.pop(0)
    if len(_METRIC_HISTORY) >= 5:
        ram_delta = _METRIC_HISTORY[-1]["ram"] - _METRIC_HISTORY[0]["ram"]
        if ram_delta >= 8.0:
            anomalies.append(f"RAM usage climbed +{ram_delta:.1f}% across recent checks")

    health_score = max(0, min(100, int(round(
        100.0 - 0.35 * max(0.0, cpu - 50.0) - 0.55 * max(0.0, ram.percent - 55.0) - 10.0 * len(anomalies)
    ))))

    return {
        "cpu_percent":   round(cpu, 1),
        "cpu_per_core":  [round(c, 1) for c in per_core[:16]],
        "ram_percent":   round(ram.percent, 1),
        "ram_used_gb":   round(ram.used   / 1024 ** 3, 1),
        "ram_total_gb":  round(ram.total  / 1024 ** 3, 1),
        "cpu_temp_c":    round(temp, 1) if temp > 0 else None,
        "gpu_percent":   round(gpu,  1) if gpu  >= 0 else None,
        "gpu_vram_used_gb": vram_used,
        "gpu_vram_total_gb": vram_total,
        "disk":          disk_info,
        "battery_percent": battery_pct,
        "power_plugged": power_plugged,
        "top_processes": top_procs,
        "anomalies":     anomalies,
        "health_score":  health_score,
        "uptime":        f"{uptime_h}h {uptime_m}m",
        "process_count": len(psutil.pids()),
    }


class SystemMonitor:
    """
    Stateful monitor — cooldown state persists across session reconnections.
    Call check() periodically; returns a [SYSTEM_ALERT] string or None.
    """

    def __init__(self, thresholds: dict | None = None):
        self.thresholds   = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_alert: dict[str, float] = {}
        self._cpu_streak  = 0

    def _can_alert(self, key: str) -> bool:
        return (time.monotonic() - self._last_alert.get(key, 0)) > _COOLDOWN

    def _record(self, key: str):
        self._last_alert[key] = time.monotonic()

    def check(self) -> str | None:
        try:
            cpu  = psutil.cpu_percent(interval=None)
            ram  = psutil.virtual_memory().percent
            temp = _get_cpu_temp()
            gpu  = _get_gpu_usage()
        except Exception:
            return None

        alerts: list[str] = []

        if cpu >= self.thresholds["cpu"]:
            self._cpu_streak += 1
            if self._cpu_streak >= _CPU_STREAK and self._can_alert("cpu"):
                alerts.append(
                    f"[SYSTEM_ALERT] CPU usage has been critically high ({cpu:.0f}%) "
                    "for several seconds. Warn the user in their language and suggest "
                    "closing heavy applications."
                )
                self._record("cpu")
                self._cpu_streak = 0
        else:
            self._cpu_streak = 0

        if ram >= self.thresholds["ram"] and self._can_alert("ram"):
            alerts.append(
                f"[SYSTEM_ALERT] RAM is at {ram:.0f}% — nearly exhausted. "
                "Warn the user in their language and suggest freeing memory."
            )
            self._record("ram")

        if temp > 0 and temp >= self.thresholds["temp"] and self._can_alert("temp"):
            alerts.append(
                f"[SYSTEM_ALERT] CPU temperature is {temp:.0f}°C — above the safe limit. "
                "Warn the user in their language and advise reducing system load "
                "or checking cooling."
            )
            self._record("temp")

        if gpu >= 0 and gpu >= self.thresholds["gpu"] and self._can_alert("gpu"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU load is at {gpu:.0f}%. "
                "Briefly inform the user in their language."
            )
            self._record("gpu")

        return " ".join(alerts) if alerts else None
