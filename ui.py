from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QAction, QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QStackedWidget, QSystemTrayIcon, QTextEdit, QVBoxLayout, QWidget, QProgressBar,
)

try:
    from core.avatar import HoloAvatar
except Exception:      # pragma: no cover — HUD must never die over cosmetics
    HoloAvatar = None

from ui_theme import (
    ASSETS_DIR, Theme, chamfer_path, draw_angular_panel, draw_corner_web,
    draw_indian_mandala_arc, heading_font, load_bundled_fonts,
    mono_font as _theme_mono_font, qcol as _theme_qcol,
    ui_font as _theme_ui_font,
)
from ui_widgets import (
    AngularCard, FooterBanner, HeaderBanner, SectionHeader,
    SidebarHeroWidget, StartupSplash, draw_vector_icon,
)
try:
    from ui_intelligence import FeedbackBar, IntelligenceOverlay
except Exception:
    FeedbackBar = None
    IntelligenceOverlay = None
try:
    from ui_windows_skills import WindowsSkillsOverlay
except Exception:
    WindowsSkillsOverlay = None
try:
    from ui_wake_settings import LaunchWakeOverlay
except Exception:
    LaunchWakeOverlay = None
try:
    from core.custom_wake import CustomWakeEngine
except Exception:
    CustomWakeEngine = None
try:
    from core.desktop_lifecycle import (
        load_launch_wake_config, resolve_launch_wake_config, save_launch_wake_config,
    )
except Exception:
    load_launch_wake_config = None
    resolve_launch_wake_config = None
    save_launch_wake_config = None


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent

BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"


def _read_full_config() -> dict:
    """Read api_keys.json config dict. Returns {} on any error."""
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


# Single source of truth for owner attribution displayed in the title and header.
APP_OWNER    = "DIMISI TECHNOLOGIES PVT LTD"
APP_PROTOCOL = "F.R.I.D.A.Y."

_DEFAULT_W, _DEFAULT_H = 1280, 760
_MIN_W,     _MIN_H     = 920, 600
_LEFT_W  = 212
_RIGHT_W = 332

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

_UI_FONT_NAME   = "Segoe UI" if _OS == "Windows" else ("SF Pro Text" if _OS == "Darwin" else "Inter")
_MONO_FONT_NAME = "Consolas" if _OS == "Windows" else ("Menlo" if _OS == "Darwin" else "DejaVu Sans Mono")


def _ui_font(size: int, bold: bool = False) -> QFont:
    return _theme_ui_font(size, bold=bold)


def _mono_font(size: int, bold: bool = False) -> QFont:
    return _theme_mono_font(size, bold=bold)


class C:
    BG        = Theme.NAVY_DEEP      # #030B1B
    PANEL     = Theme.PANEL_GLASS    # #071124
    PANEL2    = Theme.PANEL_INNER    # #0A172F
    BORDER    = Theme.CRIMSON_DARK   # #5C0614
    BORDER_B  = Theme.CRIMSON        # #E50924
    BORDER_A  = Theme.CRIMSON_MUTE   # #8B0D20
    PRI       = Theme.CYAN           # #00D9FF
    PRI_DIM   = Theme.CYAN_DIM       # #007FA3
    PRI_GHO   = Theme.CYAN_GHOST     # #052338
    ACC       = Theme.SAFFRON        # #FF8C00
    ACC2      = Theme.GOLD           # #FFB547
    GREEN     = Theme.GREEN          # #00F5A0
    GREEN_D   = Theme.GREEN_DIM      # #00A36C
    RED       = Theme.ELECTRIC_RED   # #FF3040
    MUTED_C   = Theme.ELECTRIC_RED   # #FF3040
    PURPLE    = Theme.PURPLE         # #A855F7
    TEXT      = Theme.TEXT_PRIMARY   # #F2F5FF
    TEXT_DIM  = Theme.TEXT_DIM       # #6E82A3
    TEXT_MED  = Theme.TEXT_MED       # #B8C7E0
    WHITE     = Theme.TEXT_PRIMARY   # #F2F5FF
    DARK      = Theme.OBSIDIAN       # #02050D
    BAR_BG    = Theme.BAR_BG         # #06142A


# Keys tied to the accent colour — status colours (ACC, GREEN, RED…) stay fixed
_HUE_LINKED = (
    "PRI", "PRI_DIM", "PRI_GHO", "TEXT", "TEXT_DIM", "TEXT_MED",
    "WHITE", "BAR_BG",
)
_PALETTE_DEFAULTS: dict[str, str] = {k: getattr(C, k) for k in _HUE_LINKED}

DEFAULT_UI_COLOR = _PALETTE_DEFAULTS["PRI"]


def apply_ui_accent(accent_hex: str) -> bool:
    """
    Re-derives the whole teal-family palette from the chosen accent colour
    (hue shift — brightness/saturation ratios are preserved, design stays intact).
    Painted elements (HUD, waveform, metrics) pick up the new colour on the next
    frame; stylesheet-based panels pick it up when they are rebuilt.
    """
    import colorsys

    accent_hex = (accent_hex or "").strip().lower()
    if not (accent_hex.startswith("#") and len(accent_hex) == 7):
        return False
    try:
        int(accent_hex[1:], 16)
    except ValueError:
        return False

    def _hsv(h: str) -> tuple[float, float, float]:
        r = int(h[1:3], 16) / 255
        g = int(h[3:5], 16) / 255
        b = int(h[5:7], 16) / 255
        return colorsys.rgb_to_hsv(r, g, b)

    base_h            = _hsv(_PALETTE_DEFAULTS["PRI"])[0]
    acc_h, acc_s, _av = _hsv(accent_hex)
    dh   = acc_h - base_h
    grey = acc_s < 0.08   # near-grey accent → the whole theme is desaturated

    for key, hex0 in _PALETTE_DEFAULTS.items():
        h, s, v = _hsv(hex0)
        if grey:
            s *= 0.15
        r, g, b = colorsys.hsv_to_rgb((h + dh) % 1.0, s, v)
        setattr(C, key, "#{:02x}{:02x}{:02x}".format(
            int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5)))
    return True


def current_palette() -> dict[str, str]:
    """A snapshot of the accent-linked colours currently on class C."""
    return {k: getattr(C, k) for k in _HUE_LINKED}


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """
    LIVE full theme change. Replaces the old palette colours with the new ones
    in EVERY widget's stylesheet across the app and repaints them. This way the
    colour change applies INSTANTLY across the whole interface — panels, buttons,
    borders included — not just the painted elements. No restart needed.
    """
    mapping = {old[k].lower(): new[k].lower()
               for k in old if old[k].lower() != new.get(k, old[k]).lower()}
    if not mapping:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
            if ss:
                s2 = ss
                for o, n in mapping.items():
                    if o in s2:
                        s2 = s2.replace(o, n)
                if s2 != ss:
                    w.setStyleSheet(s2)
            w.update()
        except Exception:
            pass


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c


# ── Windows GPU via NVML DLL (no subprocess, no console window) ──────────────
_nvml_lib: object = None   # cached ctypes DLL
_nvml_ok:  object = None   # None=untested, True=works, False=unavailable


def _nvml_gpu_windows() -> float:
    """Return NVIDIA GPU utilisation % using nvml.dll directly — zero subprocess."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        import ctypes

        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            for dll_name in ("nvml", r"C:\Windows\System32\nvml.dll"):
                try:
                    lib = ctypes.WinDLL(dll_name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            import pynvml  # type: ignore
            pynvml.nvmlInit()
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            _nvml_ok = True
            return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        util = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(util))
        _nvml_ok = True
        return float(util.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0   
        self.gpu  = -1.0  
        self.tmp  = -1.0  
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        # Probe caches — GPU (NVML) and temperature (WMI) are the expensive
        # queries; initialise their handles once and reuse them instead of
        # rebuilding a connection on every poll.
        self._slow_tick = 0            # gpu/temp refreshed every 3rd cycle
        self._pynvml    = None         # cached pynvml module + device handle
        self._pynvml_h  = None
        self._pynvml_ok = None         # None=untested, False=unavailable here
        self._nv_unix   = None         # cached (lib, dev) for Linux/macOS NVML
        self._wmi_conn  = None         # cached WMI connection (creating one is slow)
        self._wmi_ok    = None         # None=untested, False=unavailable here
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def _loop(self):
        while self._running:
            try:
                self._update()
            except Exception:
                pass
            time.sleep(2.0)

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        # GPU and temperature change slowly and are the most expensive probes
        # (NVML / WMI) — refresh them every 3rd cycle (~6 s) instead of every
        # cycle, reusing the previous reading in between.
        self._slow_tick = (self._slow_tick + 1) % 3
        if self._slow_tick == 1:
            gpu = self._get_gpu()
            tmp = self._get_temp()
        else:
            gpu = self.gpu
            tmp = self.tmp

        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.tmp = tmp

    def _get_gpu(self) -> float:
        # pynvml — subprocess-free; initialise once and reuse the handle.
        # Re-initialising NVML on every poll is slow, so cache it and stop
        # retrying pynvml entirely once it proves unavailable here.
        if self._pynvml_ok is not False:
            try:
                if self._pynvml_h is None:
                    import pynvml  # type: ignore
                    pynvml.nvmlInit()
                    self._pynvml    = pynvml
                    self._pynvml_h  = pynvml.nvmlDeviceGetHandleByIndex(0)
                    self._pynvml_ok = True
                return float(self._pynvml.nvmlDeviceGetUtilizationRates(self._pynvml_h).gpu)
            except Exception:
                self._pynvml_ok = False

        # Windows: nvml.dll via ctypes (already cached in _nvml_gpu_windows)
        if _OS == "Windows":
            return _nvml_gpu_windows()

        # Linux / macOS: libnvidia-ml shared lib via ctypes — init once, reuse
        try:
            import ctypes

            class _Util(ctypes.Structure):
                _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

            if self._nv_unix is None:
                _lib = "libnvidia-ml.so.1" if _OS == "Linux" else "libnvidia-ml.dylib"
                nv = ctypes.CDLL(_lib)
                nv.nvmlInit_v2()
                dev = ctypes.c_void_p()
                nv.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
                self._nv_unix = (nv, dev)

            nv, dev = self._nv_unix
            u = _Util()
            nv.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
            return float(u.gpu)
        except Exception:
            pass

        return -1.0   # N/A — zero subprocess on all platforms

    def _get_temp(self) -> float:
        # psutil — works on Linux; occasionally Windows with driver support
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

        # Windows: wmi module (pure Python COM, zero subprocess). Reuse a single
        # connection — building a fresh wmi.WMI() on every poll spins up a COM
        # connection each time and is very slow. Give up after one failure.
        if _OS == "Windows" and self._wmi_ok is not False:
            try:
                if self._wmi_conn is None:
                    import wmi  # type: ignore
                    self._wmi_conn = wmi.WMI(namespace="root/wmi")
                tz = self._wmi_conn.MSAcpi_ThermalZoneTemperature()
                if tz:
                    return (tz[0].CurrentTemperature / 10.0) - 273.15
            except Exception:
                self._wmi_ok   = False
                self._wmi_conn = None

        return -1.0   # N/A — zero subprocess on all platforms

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "cpu": self.cpu,
                "mem": self.mem,
                "net": self.net,
                "gpu": self.gpu,
                "tmp": self.tmp,
            }


_metrics = _SysMetrics()

class HudCanvas(QWidget):
    def __init__(self, face_path: str, assistant_name: str = "F.R.I.D.A.Y.", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self._assistant_name = assistant_name

        # The holographic head that fills the HUD. If it could not be imported
        # we fall back to the old glowing core so the panel is never empty.
        self._avatar = None
        if HoloAvatar is not None:
            try:
                self._avatar = HoloAvatar()
            except Exception:
                self._avatar = None

        # Which centrepiece to draw. Read once here and changed live by the
        # settings toggle; the avatar object is kept either way so switching
        # back is instant and costs no reload.
        try:
            from memory.config_manager import get_hud_style, get_reduced_effects
            self.hud_style = get_hud_style()
            self._reduced_effects = get_reduced_effects()
        except Exception:
            self.hud_style = "face"
            self._reduced_effects = False
        if self._avatar is not None:
            self._avatar.reduced_effects = self._reduced_effects
        self._core_phase = 0.0

        # Layered Indian twilight cityscape backdrop
        self._bg_raw: QPixmap | None = None
        _bg_path = ASSETS_DIR / "center_bg_sky.png"
        if _bg_path.is_file():
            _pm = QPixmap(str(_bg_path))
            if not _pm.isNull():
                self._bg_raw = _pm
        self._bg_cache: QPixmap | None = None
        self._bg_cache_key = None

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._halo       = 55.0
        self._tgt_halo   = 55.0
        self._last_t     = time.time()
        self._step_t     = time.time()
        self._blink      = True
        self._blink_tick = 0

        # Rescaled-face cache: the smooth rescale is expensive, so we keep the
        # last result and only rebuild it when the (quantised) size changes.

        # Static grid-dot layer, pre-rendered once per size/theme into a pixmap
        # so paintEvent blits it in one call instead of thousands of drawPoint()s.
        self._grid_cache: QPixmap | None = None
        self._grid_key = None
        # Repaint throttle counter (idle frames drop to ~20 Hz — see _step()).
        self._paint_tick = 0

        # Live audio reactivity: _live_amp is written from the audio threads
        # (0.0–1.0), _amp_disp is the smoothed value the paint code reads.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        # (frames, start_time, hop) posted by the playback thread — see
        # push_visemes(). None means "no schedule; use the plain level".
        self._visemes = None
        self._vis_i = None        # first schedule frame not yet handed to the mouth
        self._base_scale = 1.0    # slow "breathing" target; amp is added per-frame
        self._base_halo  = 55.0

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            self._win.hud.glance(dx, dy, hold)
        except Exception:
            pass

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: hand over a schedule of (level, openness, width) frames.

        The playback thread writes up to 200 ms of audio in one go, so a single
        averaged level would only move the mouth five times a second — enough to
        flap, nowhere near enough to articulate. It instead posts the whole
        slice's worth of 20 ms frames here and `_step()` plays them out against
        the wall clock, in step with the audio going to the speakers.

        `at` is the wall-clock time this batch will *begin to sound*, which the
        caller tracks as a playback cursor. It is not the time of the call, and
        the difference is the whole point: `stream.write` returns once the buffer
        accepts the samples, so consecutive batches are handed over far faster
        than they play. Anchoring each one to "now" made every batch start while
        its predecessor was still sounding, so each schedule replaced the last
        after a couple of frames and the mouth only ever played the opening
        instant of every 200 ms — the reason it did not match the words.

        Successive batches are therefore *appended* into one continuous
        timeline, not swapped in. A paragraph is one schedule; the mouth stops
        falling into a gap at every chunk boundary and having to climb back out.
        """
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop))
            at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    # Where in the existing timeline does this batch land?
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 1:
                        # Continues (or slightly overlaps) what is already
                        # queued: extend rather than restart. Drop whatever has
                        # already been played so the list cannot grow without
                        # bound over a long reply.
                        merged = old[:i] + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                            if self._vis_i is not None:
                                self._vis_i = max(0, self._vis_i - played)
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
            self._vis_i = None
        except Exception:
            pass

    def set_audio_level(self, level: float) -> None:
        """Thread-safe entry point for the audio threads. Stores the louder of
        the incoming level and the current value so brief gaps between chunks
        don't make the waveform stutter; _step() decays it back down."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced_effects = bool(enabled)
        if self._avatar is not None:
            self._avatar.reduced_effects = self._reduced_effects
        self.update()

    def set_hud_interval(self, interval_ms: int) -> None:
        ms = max(12, min(80, int(interval_ms)))
        if hasattr(self, "_tmr") and self._tmr is not None:
            if self._tmr.interval() != ms:
                self._tmr.setInterval(ms)

    def _get_bg_pixmap(self, W: int, H: int) -> QPixmap | None:
        if self._bg_raw is None:
            return None
        # Add horizontal margin for subtle head-tracking parallax drift
        pad_x = 0 if self._reduced_effects else 28
        key = (W, H, pad_x)
        if self._bg_cache is None or self._bg_cache_key != key:
            tw, th = max(1, W + pad_x * 2), max(1, H)
            scaled = self._bg_raw.scaled(
                tw, th,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - tw) // 2)
            sy = max(0, scaled.height() - th)
            self._bg_cache = scaled.copy(sx, sy, tw, th)
            self._bg_cache_key = key
        return self._bg_cache

    def _make_grid(self, W: int, H: int) -> QPixmap:
        pm = QPixmap(max(1, W), max(1, H))
        pm.fill(Qt.GlobalColor.transparent)
        gp = QPainter(pm)
        # Subtle deep-space vignette dot matrix
        gp.setPen(QPen(qcol(C.PRI, 18), 1))
        for x in range(16, W, 56):
            for y in range(16, H, 56):
                gp.drawPoint(x, y)
        gp.end()
        return pm

    def _step(self):
        self._tick += 1
        now = time.time()

        # ── Live audio reactivity ────────────────────────────────────────────
        # A viseme schedule, if one is playing, gives both the level and the
        # mouth shape for this exact instant; otherwise fall back to the peak
        # level the audio threads pushed in.
        v_open = v_wide = v_level = None
        v_seq = None
        sched = self._visemes
        if sched is not None:
            frames, t0, hop = sched
            i = int((now - t0) / hop)
            if 0 <= i < len(frames):
                # Hand over *every* frame since the last tick, not just the one
                # under the cursor. This timer runs at 60 Hz but the paint is
                # throttled and the machine may be busy, so a tick can span two
                # or three 20 ms frames — and a consonant closure is only two
                # frames long. Sampling one and discarding the rest is how the
                # closures between words went missing.
                j = self._vis_i if self._vis_i is not None else i
                v_seq = frames[max(0, j):i + 1]
                self._vis_i = max(j, i + 1)
                v_level, v_open, v_wide = frames[i]
                if v_seq:
                    peak = max(f[0] for f in v_seq)
                    if peak > self._live_amp:
                        self._live_amp = peak
            elif i >= len(frames):
                self._visemes = None        # schedule spent
                self._vis_i = None

        # Audio threads push peaks into _live_amp; decay it toward silence so
        # gaps between chunks fade out instead of freezing, then smooth it.
        self._live_amp *= 0.86
        self._amp_disp += (self._live_amp - self._amp_disp) * 0.45
        amp = self._amp_disp

        # The avatar animates off the very same smoothed level the waveform
        # uses — one audio source, so the mouth can never drift out of sync.
        dt = now - self._step_t
        self._step_t = now
        # Integrated, not derived from absolute time: multiplying wall-clock by
        # a rate that changes with state jumps the rings the instant F.R.I.D.A.Y.
        # starts talking. Same lesson the head's sway taught.
        self._core_phase += min(0.10, max(0.0, dt))

        if self._avatar is not None and self.hud_style == "face":
            self._avatar.step(dt, amp, speaking=self.speaking,
                              muted=self.muted, state=self.state,
                              v_open=v_open, v_wide=v_wide or 0.0,
                              v_level=v_level, v_seq=v_seq,
                              v_hop=(sched[2] if sched is not None else 0.02))
        else:
            # Fallback core: slow "breathing" base target, lifted by the level.
            if now - self._last_t > (0.12 if self.speaking else 0.5):
                if self.speaking:
                    self._base_scale = 1.03
                    self._base_halo  = 122.0
                elif self.muted:
                    self._base_scale = random.uniform(0.998, 1.002)
                    self._base_halo  = random.uniform(15, 28)
                else:
                    self._base_scale = random.uniform(1.001, 1.008)
                    self._base_halo  = random.uniform(48, 68)
                self._last_t = now

            if self.muted:
                self._tgt_scale, self._tgt_halo = self._base_scale, self._base_halo
            elif self.speaking:
                self._tgt_scale = self._base_scale + amp * 0.13
                self._tgt_halo  = self._base_halo  + amp * 95.0
            else:
                self._tgt_scale = self._base_scale + amp * 0.06
                self._tgt_halo  = self._base_halo  + amp * 75.0

            sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
            self._scale += (self._tgt_scale - self._scale) * sp
            self._halo  += (self._tgt_halo  - self._halo)  * sp

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0
            _blinked = True
        else:
            _blinked = False

        # Repaint throttling — advancing the animation state above is cheap at
        # 60 Hz, but the paint is heavy. Active (speaking, audio, thinking) runs
        # at ~30 Hz, which is the frame rate animation has used for talking
        # characters forever and is indistinguishable here; idle drops to ~20 Hz
        # so a sleeping HUD stops pinning a CPU core. The visuals stay smooth
        # either way because the animation state keeps stepping at 60 Hz.
        self._paint_tick = (self._paint_tick + 1) % 6
        active = (self.speaking or amp > 0.02
                  or self.state in ("THINKING", "PROCESSING"))
        if _blinked or (self._paint_tick % 2 == 0 if active
                        else self._paint_tick % 3 == 0):
            # Nothing is on screen when the window is hidden or minimised, so
            # rendering the avatar into it is pure waste — and this app is meant
            # to sit running all day. The animation state above keeps stepping,
            # so it picks up mid-motion instead of snapping when you come back.
            if self._on_screen():
                self.update()

    def _on_screen(self) -> bool:
        """True only when this canvas can actually be seen by the user."""
        try:
            if not self.isVisible():
                return False
            win = self.window()
            return not (win.isMinimized() or win.isHidden())
        except Exception:
            return True      # never let a visibility check stop the HUD drawing

    # ── reactor core ─────────────────────────────────────────────────────────
    # The centrepiece for anyone who did not want a face looking back at them.
    # Built from the same budget as the head — software QPainter, no GPU — and
    # from the same principle: everything on it means something. The rings turn
    # at a rate the state sets, the spectrum ring is the real audio level, and
    # the core brightens with the voice. Nothing here is decoration that moves
    # for its own sake, which is what made the old glowing orb feel dead.

    def _core_colours(self):
        if self.muted:
            return qcol(C.MUTED_C), qcol(C.MUTED_C)
        if self.speaking:
            return qcol(C.PRI), qcol(C.ACC)
        if self.state in ("THINKING", "PROCESSING"):
            return qcol(C.PRI), qcol(C.ACC2)
        if self.state == "LISTENING":
            return qcol(C.PRI), qcol(C.GREEN)
        return qcol(C.PRI), qcol(C.PRI_DIM)

    def _paint_core(self, p: QPainter, cx: float, cy: float, r: float,
                    W: float = 0.0, H: float = 0.0):
        """Draw the reactor at (cx, cy) with outer radius r, using the whole
        canvas (W x H) for the marks that frame it."""
        main, acc = self._core_colours()
        bg = qcol(C.BG)
        amp = self._amp_disp
        t = self._core_phase
        live = (self.speaking or amp > 0.04) and not self.muted

        def blend(col: QColor, a: float) -> QColor:
            """Pre-mix onto the background instead of asking Qt to composite.
            The raster engine's opaque path is several times faster than its
            translucent one, and everything here is a line or an arc."""
            k = max(0.0, min(1.0, a))
            return QColor(int(bg.red()   + (col.red()   - bg.red())   * k),
                          int(bg.green() + (col.green() - bg.green()) * k),
                          int(bg.blue()  + (col.blue()  - bg.blue())  * k))

        p.setBrush(Qt.BrushStyle.NoBrush)

        # 1. The atmosphere. One radial gradient doing what a stack of discs did
        #    badly: a wide, soft body of light that gives the thing presence
        #    before any detail is read. This single element decides whether the
        #    HUD looks vast or looks small, so it is drawn first and drawn big.
        # Concentrated rather than spread: a gradient reaching the outer rim
        # washes the whole disc a flat dim blue and reads as fog. Ending it at
        # two thirds leaves it a body of light with somewhere to fall off to,
        # which is what makes it look lit rather than tinted.
        lift = 1.0 + 0.55 * amp + (0.18 if self.speaking else 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        for gr, a0, a1 in ((r * 0.70, 0.30, 0.0), (r * 0.34, 0.34, 0.0)):
            g = QRadialGradient(cx, cy, gr)
            g.setColorAt(0.00, blend(main, min(0.95, a0 * lift)))
            g.setColorAt(0.45, blend(main, min(0.95, a0 * lift * 0.52)))
            g.setColorAt(0.78, blend(main, min(0.95, a0 * lift * 0.18)))
            g.setColorAt(1.00, blend(main, a1))
            p.setBrush(QBrush(g))
            p.drawEllipse(QRectF(cx - gr, cy - gr, gr * 2, gr * 2))
        p.setBrush(Qt.BrushStyle.NoBrush)

        # 2. Frame marks at the corners of the whole canvas, not of the circle.
        #    They are what set the scale: the eye reads the reactor as filling
        #    the room rather than sitting in the middle of it.
        if W > 40 and H > 40:
            m, arm = min(W, H) * 0.035, min(W, H) * 0.055
            p.setPen(QPen(blend(main, 0.45), 1.4))
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                x = cx + sx * (W / 2 - m)
                y = cy + sy * (H / 2 - m)
                p.drawLine(QLineF(x, y, x - sx * arm, y))
                p.drawLine(QLineF(x, y, x, y - sy * arm))

        # 3. Crosshair across the full canvas, broken around the core so it
        #    frames the reactor rather than crossing it.
        p.setPen(QPen(blend(main, 0.16), 1))
        gap = r * 0.62
        if W > 40:
            p.drawLine(QLineF(cx - W / 2, cy, cx - gap, cy))
            p.drawLine(QLineF(cx + gap, cy, cx + W / 2, cy))
        if H > 40:
            p.drawLine(QLineF(cx, cy - H / 2, cx, cy - gap))
            p.drawLine(QLineF(cx, cy + gap, cx, cy + H / 2))

        # 4. Two thin outer circles. Sparse on purpose — a dense ring reads as a
        #    grey band at this size, and restraint is what made the original
        #    look expensive.
        for rr, a in ((1.00, 0.34), (0.93, 0.16)):
            rad = r * rr
            p.setPen(QPen(blend(main, a), 1))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))

        # 5. Long, sparse graduations: 24 majors reaching well in from the rim,
        #    with shorter minors between them.
        major, minor = [], []
        for i in range(72):
            a = math.radians(i * 5.0)
            ca, sa = math.cos(a), math.sin(a)
            if i % 3 == 0:
                major.append(QLineF(cx + ca * r * 0.885, cy + sa * r * 0.885,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
            else:
                minor.append(QLineF(cx + ca * r * 0.945, cy + sa * r * 0.945,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
        p.setPen(QPen(blend(main, 0.42), 1.3))
        p.drawLines(major)
        p.setPen(QPen(blend(main, 0.18), 1))
        p.drawLines(minor)

        # 6. Sweeping arcs. Long spans, not dashes — the original's grandeur
        #    came from a few big strokes. Speed is the state: idle drifts,
        #    thinking hurries, speaking runs.
        rate = 1.0 + (1.9 if self.state in ("THINKING", "PROCESSING") else 0.0) \
                   + (1.2 if self.speaking else 0.0)
        for k, (rr, span, count, dirn, col, a, wid) in enumerate((
                (0.955, 118, 2, +1, acc,  0.75, 2.0),
                (0.845, 82,  3, -1, main, 0.38, 1.3),
                (0.760, 150, 1, +1, acc,  0.45, 1.6),
                (0.660, 64,  4, -1, main, 0.26, 1.1),
                (0.545, 128, 2, +1, main, 0.30, 1.2))):
            rad = r * rr
            p.setPen(QPen(blend(col, a), wid))
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            base = (t * rate * (9 + k * 6) * dirn) % 360.0
            for sgm in range(count):
                p.drawArc(box, int((base + sgm * (360.0 / count)) * 16),
                          int(span * 16))

        # 7. The voice, as a ring of graduations that grow with it. Kept out at
        #    a wide radius so it never crowds the middle.
        n = 60
        ring = r * 0.415
        spikes = []
        for i in range(n):
            a = math.radians(i * (360.0 / n))
            ca, sa = math.cos(a), math.sin(a)
            wob = 0.5 + 0.5 * math.sin(t * 2.3 + i * 0.42)
            idle = 0.018 + 0.012 * math.sin(t * 1.2 + i * 0.7)
            h = r * (idle + (amp * 0.20 * wob if live else 0.0))
            spikes.append(QLineF(cx + ca * ring, cy + sa * ring,
                                 cx + ca * (ring + h), cy + sa * (ring + h)))
        p.setPen(QPen(blend(acc if live else main, 0.25 + 0.5 * amp), 1.6))
        p.drawLines(spikes)

        # 8. The inner ring the name sits in.
        inner = r * 0.355
        p.setPen(QPen(blend(acc, 0.30 + 0.45 * amp), 1.5))
        p.drawEllipse(QRectF(cx - inner, cy - inner, inner * 2, inner * 2))

        # 9. The name, sized from the string rather than from the radius alone:
        #    "F.R.I.D.A.Y." and a name someone renamed to "MAX" are very
        #    different widths, and a fixed fraction of r spills one of them past
        #    the ring it is supposed to sit inside.
        name = self._assistant_name or ""
        if name:
            space = max(1.0, r * 0.018)
            fsz = max(8, int(min(r * 0.105,
                                 (inner * 1.75) / max(1, len(name)) * 1.6 - space)))
            f = QFont("Courier New", fsz, QFont.Weight.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, space)
            p.setFont(f)
            p.setPen(QPen(blend(qcol(C.WHITE), 0.6 + 0.4 * min(1.0, amp * 2)), 1))
            p.drawText(QRectF(cx - r, cy - fsz, r * 2, fsz * 2),
                       Qt.AlignmentFlag.AlignCenter, name)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        cx, cy = W / 2.0, H / 2.0

        # 1. Deep midnight navy base + twilight Indian cityscape parallax backdrop
        p.fillRect(self.rect(), qcol(Theme.NAVY_DEEP))
        bg_pm = self._get_bg_pixmap(W, H)
        if bg_pm is not None:
            yaw_off = 0.0
            if self._avatar is not None and not self._reduced_effects:
                yaw_off = -self._avatar._yaw * 18.0
            pad_x = (bg_pm.width() - W) / 2.0
            src_x = max(0, min(bg_pm.width() - W, int(pad_x + yaw_off)))
            p.drawPixmap(0, 0, bg_pm, src_x, 0, W, H)
        else:
            _gkey = (W, H, C.PRI_GHO)
            if self._grid_cache is None or self._grid_key != _gkey:
                self._grid_cache = self._make_grid(W, H)
                self._grid_key = _gkey
            p.drawPixmap(0, 0, self._grid_cache)

        # Keep center deep dark midnight navy so holographic cyan avatar & HUD pop
        vig = QRadialGradient(cx, H * 0.42, max(W, H) * 0.56)
        vig.setColorAt(0.00, qcol("#030B1B", 168))
        vig.setColorAt(0.50, qcol("#030B1B", 98))
        vig.setColorAt(1.00, qcol("#02050D", 145))
        p.fillRect(self.rect(), vig)

        # Delicate corner spiderweb overlays
        if not self._reduced_effects:
            web_col = qcol("#A5B8D8", 30)
            w_rad = min(W, H) * 0.24
            draw_corner_web(p, QPointF(0, 0), w_rad, 4, 82, web_col, spokes=6, rings=5)
            draw_corner_web(p, QPointF(W, 0), w_rad, 94, 82, web_col, spokes=6, rings=5)

        # Subtle HUD scanline texture (very gentle, never distracting)
        if not self._reduced_effects:
            p.setPen(QPen(qcol(C.PRI, 6), 1))
            for y_line in range(0, H, 6):
                p.drawLine(0, y_line, W, y_line)

        # 2. Central AI avatar (occupies ~75–80% of panel height with clean crown margin)
        _status_area_h = max(92.0, H * 0.145)
        _sy_status = H - _status_area_h
        if self._avatar is not None and self.hud_style == "face":
            _band_t = max(24.0, H * 0.044)
            _band_h = max(80.0, _sy_status - _band_t - 6.0)
            _r_head = min(W * 0.235, _band_h * 0.340)
            _head_cy = _band_t + _band_h * 0.475

            if self.muted:
                _main = qcol("#8F4054")
                _acc = qcol(C.MUTED_C)
            else:
                _main = qcol(C.PRI)
                if self.speaking:
                    _acc = qcol(C.ACC)
                elif self.state in ("THINKING", "PROCESSING"):
                    _acc = qcol(C.ACC2)
                elif self.state == "LISTENING":
                    _acc = qcol(C.PRI)
                else:
                    _acc = qcol(C.PRI)
            self._avatar.paint(p, cx, _head_cy, _r_head, _main, _acc, qcol(Theme.NAVY_DEEP))
        else:
            _band_t = 12.0
            _band_h = max(80.0, _sy_status - 12.0 - _band_t)
            _r = min(W * 0.44, _band_h / 2.0)
            self._paint_core(p, cx, _band_t + _band_h / 2.0, _r, W, _band_h)

        # 3. Glowing pill-shaped status indicator directly under the avatar
        sy = _sy_status + 6.0
        st_upper = str(self.state or "ONLINE").upper()
        if self.muted:
            txt, col, mic_on = "MUTED", qcol(Theme.ELECTRIC_RED), False
            dot_fill = True
        elif self.speaking:
            txt, col, mic_on = "SPEAKING", qcol(Theme.SAFFRON), True
            dot_fill = True
        elif st_upper in ("THINKING", "PROCESSING"):
            txt, col, mic_on = st_upper, qcol(Theme.GOLD), False
            dot_fill = self._blink
        elif st_upper == "LISTENING":
            txt, col, mic_on = "LISTENING", qcol(Theme.CYAN), True
            dot_fill = self._blink
        elif st_upper == "OFFLINE":
            txt, col, mic_on = "OFFLINE", qcol(Theme.TEXT_DIM), False
            dot_fill = False
        else:
            txt, col, mic_on = "ONLINE" if st_upper == "INITIALISING" else st_upper, qcol(Theme.GREEN), False
            dot_fill = self._blink

        _sf = heading_font(10, bold=True, letter_spacing=2.4)
        p.setFont(_sf)
        _tw = p.fontMetrics().horizontalAdvance(txt)
        _pill_w = max(168.0, _tw + 62.0)
        _pill_h = 31.0
        _pill_r = QRectF(cx - _pill_w / 2.0, sy, _pill_w, _pill_h)

        # Soft outer glow around pill
        if not self._reduced_effects:
            pg = QRadialGradient(cx, sy + _pill_h / 2.0, _pill_w * 0.65)
            pg.setColorAt(0.0, qcol(col.name(), 68))
            pg.setColorAt(1.0, qcol(col.name(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(pg))
            p.drawEllipse(QPointF(cx, sy + _pill_h / 2.0), _pill_w * 0.65, _pill_h * 1.15)

        _pill_bg = QLinearGradient(_pill_r.left(), _pill_r.top(), _pill_r.left(), _pill_r.bottom())
        _pill_bg.setColorAt(0.0, qcol(col.name(), 48))
        _pill_bg.setColorAt(1.0, qcol(Theme.OBSIDIAN, 222))
        p.setBrush(QBrush(_pill_bg))
        p.setPen(QPen(qcol(col.name(), 220), 1.45))
        p.drawRoundedRect(_pill_r, _pill_h / 2.0, _pill_h / 2.0)

        # Mini mic / status icon inside pill left side
        _ix = _pill_r.left() + 21.0
        _iy = _pill_r.center().y()
        if mic_on:
            p.setPen(QPen(col, 1.4))
            p.setBrush(QBrush(qcol(col.name(), 190)))
            p.drawRoundedRect(QRectF(_ix - 3.2, _iy - 6.8, 6.4, 9.2), 3.0, 3.0)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(_ix - 5.8, _iy - 3.8, 11.6, 8.8), 180 * 16, 180 * 16)
            p.drawLine(QPointF(_ix, _iy + 5.0), QPointF(_ix, _iy + 7.5))
        elif dot_fill:
            p.setBrush(QBrush(qcol(col.name(), 70)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(_ix, _iy), 7.0, 7.0)
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(_ix, _iy), 3.6, 3.6)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(col, 1.4))
            p.drawEllipse(QPointF(_ix, _iy), 3.8, 3.8)

        p.setPen(QPen(qcol(Theme.TEXT_PRIMARY) if self.speaking else col, 1))
        p.drawText(QRectF(_pill_r.left() + 30.0, sy, _pill_w - 40.0, _pill_h),
                   Qt.AlignmentFlag.AlignCenter, txt)

        # 4. Dynamic golden-orange rounded-pill frequency waveform directly below pill
        wy = sy + _pill_h + 23.0
        N = 45 if W >= 560 else 33
        bw = 4.6
        gap = 3.8
        total_w = N * bw + (N - 1) * gap
        wx0 = (W - total_w) / 2.0
        amp = self._amp_disp
        mid = (N - 1) / 2.0
        max_bar = 30.0

        p.setPen(Qt.PenStyle.NoPen)
        for i in range(N):
            dist = abs(i - mid) / max(1.0, mid)
            env = max(0.08, (1.0 - dist) ** 1.05)
            if self.muted:
                hgt = 3.6
                cl = qcol(Theme.ELECTRIC_RED, 110)
            else:
                shimmer = 0.48 + 0.52 * abs(math.sin(self._tick * 0.16 + i * 0.58))
                wave_idle = 3.5 + (14.0 if self.speaking else 6.0) * env * shimmer
                hgt = max(3.6, min(max_bar, wave_idle + amp * 26.0 * env * shimmer))
                if self.speaking:
                    # Golden-orange reactive waveform matching reference
                    cl = qcol(Theme.GOLD if dist < 0.35 else Theme.SAFFRON,
                              int(155 + 100 * min(1.0, hgt / max_bar)))
                elif st_upper == "LISTENING":
                    cl = qcol(Theme.CYAN if amp > 0.04 else Theme.ROYAL_BLUE,
                              int(135 + 115 * min(1.0, hgt / max_bar)))
                elif st_upper in ("THINKING", "PROCESSING"):
                    cl = qcol(Theme.GOLD if i % 2 == 0 else Theme.CYAN,
                              int(135 + 110 * env))
                else:
                    cl = qcol(Theme.SAFFRON if dist < 0.45 else Theme.CYAN_DIM,
                              int(120 + 100 * env))
            p.setBrush(QBrush(cl))
            by = wy - hgt / 2.0
            p.drawRoundedRect(QRectF(wx0 + i * (bw + gap), by, bw, hgt), bw / 2.0, bw / 2.0)

        p.end()

class MetricBar(QWidget):
    """Angular dark glass hardware metric card with custom vector icon and
    smooth animated progress bar."""

    def __init__(self, label: str, color: str = C.PRI, icon_kind: str = "",
                 warn_threshold: bool = False, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._icon_kind = icon_kind or label.lower()
        self._warn_threshold = warn_threshold
        self._value = 0.0        # displayed 0–100 (animated)
        self._target = 0.0       # target 0–100
        self._text  = "N/A"
        self._reduced = False
        self.setFixedHeight(48)
        self.setMinimumWidth(110)

        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._ease)

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced = bool(enabled)
        if self._reduced:
            self._value = self._target
            self._anim_tmr.stop()
        self.update()

    def set_value(self, pct: float, text: str):
        v = max(0.0, min(100.0, float(pct)))
        if v == self._target and text == self._text:
            return
        self._target = v
        self._text = text
        if self._reduced:
            self._value = self._target
            self.update()
        elif not self._anim_tmr.isActive():
            self._anim_tmr.start(16)
        self.update()

    def _ease(self):
        diff = self._target - self._value
        if abs(diff) < 0.25:
            self._value = self._target
            self._anim_tmr.stop()
        else:
            self._value += diff * 0.24
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())

        # Angular dark navy container with subtle bottom rule
        rect = QRectF(0.5, 0.5, W - 1.0, H - 1.0)
        bg = QLinearGradient(0, 0, W, H)
        bg.setColorAt(0.0, qcol("#09162B", 215))
        bg.setColorAt(1.0, qcol("#040B1A", 220))
        path = chamfer_path(rect, cut=6.0, tl=False, tr=True, br=False, bl=False)
        p.setBrush(QBrush(bg))
        p.setPen(QPen(qcol(Theme.CRIMSON_MUTE, 125), 0.9))
        p.drawPath(path)

        # Icon badge on left
        icon_col = qcol(self._color)
        icon_box = QRectF(6, (H - 30) / 2.0, 30, 30)
        p.setBrush(QBrush(qcol(self._color, 26)))
        p.setPen(QPen(qcol(self._color, 130), 1.0))
        p.drawRoundedRect(icon_box, 5.0, 5.0)
        draw_vector_icon(p, self._icon_kind, icon_box.adjusted(3, 3, -3, -3), icon_col)

        # Text + progress bar area to the right of icon
        tx = 44.0
        tw = max(20.0, W - tx - 10.0)
        is_na = self._text in ("N/A", "--")

        if self._warn_threshold and self._target > 88:
            bar_col = qcol(Theme.ELECTRIC_RED)
        else:
            bar_col = qcol(self._color)

        lbl_f = heading_font(8, bold=True, letter_spacing=0.9)
        p.setFont(lbl_f)
        p.setPen(QPen(qcol(Theme.TEXT_PRIMARY), 1))
        p.drawText(QRectF(tx, 7, tw * 0.56, 17),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        p.setFont(_mono_font(9, bold=True))
        p.setPen(QPen(bar_col if not is_na else qcol(Theme.TEXT_DIM), 1))
        p.drawText(QRectF(tx, 7, tw, 17),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)

        # Progress bar track
        bar_h = 5.5
        bar_y = H - bar_h - 10.0
        p.setBrush(QBrush(qcol("#11213B", 230)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(tx, bar_y, tw, bar_h), 2.75, 2.75)

        fill_w = tw * (self._value / 100.0)
        if fill_w > 1.0 and not is_na:
            if not self._reduced:
                glow = QColor(bar_col)
                glow.setAlpha(65)
                p.setBrush(QBrush(glow))
                p.drawRoundedRect(QRectF(tx - 1, bar_y - 1.5, fill_w + 2, bar_h + 3), 4.0, 4.0)
            grad = QLinearGradient(tx, 0, tx + fill_w, 0)
            c_dim = QColor(bar_col); c_dim.setAlpha(180)
            grad.setColorAt(0.0, c_dim)
            grad.setColorAt(1.0, bar_col)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(tx, bar_y, fill_w, bar_h), 2.75, 2.75)

        # Subtle crimson separator at bottom edge
        p.setPen(QPen(qcol(Theme.CRIMSON, 100), 1.0))
        p.drawLine(QPointF(8, H - 1.0), QPointF(W - 8, H - 1.0))
        p.end()

class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.document().setMaximumBlockCount(600)
        self.setFont(_ui_font(10))
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {Theme.TEXT_PRIMARY};
                border: none;
                padding: 4px 6px 4px 4px;
                selection-background-color: {Theme.CYAN_GHOST};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                margin: 2px 0 2px 0;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {Theme.CRIMSON_MUTE};
                border-radius: 3px;
                min-height: 24px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {Theme.ELECTRIC_RED};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
        """)
        self._queue: list[str] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._ai_name_lc = "friday"
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        self._text   = self._queue.pop(0)
        self._pos    = 0
        tl = self._text.lower()
        _ai_pfx = f"{self._ai_name_lc}:"
        if tl.startswith("you:"):
            self._tag = "you"
        elif tl.startswith(_ai_pfx) or tl.startswith("friday:"):
            self._tag = "ai"
        elif tl.startswith(("file:", "ok:", "success:")):
            self._tag = "ok"
        elif tl.startswith(("warn:", "warning:")):
            self._tag = "warn"
        elif tl.startswith(("err:", "error:")) or "error" in tl:
            self._tag = "err"
        else:
            self._tag = "sys"

        # Insert compact muted timestamp prefix once per message
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        ts_fmt = cur.charFormat()
        ts_fmt.setForeground(QBrush(qcol(Theme.TEXT_DIM, 185)))
        ts_fmt.setFont(_mono_font(7))
        cur.insertText(f"[{time.strftime('%H:%M')}] ", ts_fmt)
        self.setTextCursor(cur)
        self._tmr.start(5)

    def _step(self):
        if self._pos < len(self._text):
            ch  = self._text[self._pos]
            cur = self.textCursor()
            fmt = cur.charFormat()
            fmt.setFont(_ui_font(10))
            col = {
                "you":  qcol(Theme.TEXT_PRIMARY),
                "ai":   qcol(Theme.CYAN),
                "ok":   qcol(Theme.GREEN),
                "warn": qcol(Theme.AMBER),
                "err":  qcol(Theme.ERROR_RED),
                "sys":  qcol(Theme.ELECTRIC_RED),
            }.get(self._tag, qcol(Theme.TEXT_PRIMARY))
            fmt.setForeground(QBrush(col))
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(ch, fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += 1
        else:
            self._tmr.stop()
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n")
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            QTimer.singleShot(16, self._next)

_FILE_ICONS = {
    "image":   ("🖼", "#00d4ff"), "video":   ("🎬", "#ff6b00"),
    "audio":   ("🎵", "#cc44ff"), "pdf":     ("📄", "#ff4444"),
    "word":    ("📝", "#4488ff"), "excel":   ("📊", "#44bb44"),
    "code":    ("💻", "#ffcc00"), "archive": ("📦", "#ff8844"),
    "pptx":    ("📊", "#ff6622"), "text":    ("📃", "#aaaaaa"),
    "data":    ("🔧", "#88ddff"), "unknown": ("📎", "#888888"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(126)
        self._current_file: str | None = None
        self._files: list[str] = []
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._upload_progress = 0.0   # 0.0..1.0 simulated quick load bar
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(35)
        self._prog_tmr = QTimer(self)
        self._prog_tmr.timeout.connect(self._step_progress)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        if not (self._hovering or self._drag_over):
            return
        self._dash_offset = (self._dash_offset + 0.9) % 24
        self._canvas.update()

    def _step_progress(self):
        self._upload_progress = min(1.0, self._upload_progress + 0.14)
        self._canvas.update()
        if self._upload_progress >= 1.0:
            self._prog_tmr.stop()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            valid = [u.toLocalFile() for u in urls if u.isLocalFile() and Path(u.toLocalFile()).is_file()]
            if valid:
                self._files = valid
                self._set_file(valid[-1])
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def current_files(self) -> list[str]:
        if self._files:
            return list(self._files)
        return [self._current_file] if self._current_file else []

    def clear_file(self):
        self._current_file = None
        self._files = []
        self._upload_progress = 0.0
        self._prog_tmr.stop()
        self._canvas.update()

    def _browse(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select file(s) for F.R.I.D.A.Y.", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx *.epub *.html *.htm);;"
            "Data & Config (*.csv *.xlsx *.json *.jsonl *.xml *.yaml *.yml *.toml *.ini *.sqlite *.db);;"
            "Code & Notebooks (*.py *.js *.ts *.ipynb *.css *.java *.cpp *.go *.rs *.ps1 *.sh);;"
            "Subtitles, Mail & Cal (*.srt *.vtt *.eml *.ics);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if paths:
            self._files = list(paths)
            self._set_file(paths[-1])

    def _set_file(self, path: str):
        self._current_file = path
        if path and path not in self._files:
            self._files.append(path)
        self._upload_progress = 0.12
        self._prog_tmr.start(24)
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def _draw_cloud_icon(self, p: QPainter, cx: float, cy: float, col: QColor) -> None:
        """Glowing crimson cloud-upload vector icon."""
        p.save()
        glow = QRadialGradient(cx, cy, 34)
        glow.setColorAt(0.0, qcol(col.name(), 95))
        glow.setColorAt(1.0, qcol(col.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), 34, 24)

        cloud = QPainterPath()
        cloud.moveTo(cx - 17, cy + 10)
        cloud.cubicTo(cx - 25, cy + 10, cx - 26, cy - 3, cx - 15, cy - 5)
        cloud.cubicTo(cx - 14, cy - 17, cx + 2, cy - 20, cx + 8, cy - 10)
        cloud.cubicTo(cx + 15, cy - 12, cx + 22, cy - 6, cx + 20, cy + 2)
        cloud.cubicTo(cx + 25, cy + 4, cx + 23, cy + 10, cx + 16, cy + 10)
        cloud.closeSubpath()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(cloud)

        # Upward arrow inside cloud
        p.drawLine(QPointF(cx, cy + 12), QPointF(cx, cy - 4))
        p.drawLine(QPointF(cx - 6, cy + 2), QPointF(cx, cy - 4))
        p.drawLine(QPointF(cx + 6, cy + 2), QPointF(cx, cy - 4))
        p.restore()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = float(self.width()), float(self.height())
        pad  = 4.0
        rect = QRectF(pad, pad, W - pad * 2, H - pad * 2)
        clip = chamfer_path(rect, cut=10.0)

        bg = QLinearGradient(0, 0, 0, H)
        if z._drag_over:
            bg.setColorAt(0.0, qcol("#260816", 225))
            bg.setColorAt(1.0, qcol("#0B0A1B", 232))
        elif z._hovering:
            bg.setColorAt(0.0, qcol("#140D22", 220))
            bg.setColorAt(1.0, qcol("#060E1F", 228))
        else:
            bg.setColorAt(0.0, qcol("#081124", 215))
            bg.setColorAt(1.0, qcol("#030814", 225))
        p.setBrush(QBrush(bg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(clip)

        # Subtle Indian mandala geometric side ornamentation clipped inside box
        p.save()
        p.setClipPath(clip)
        orn_col = qcol(Theme.CRIMSON, 48 if not z._hovering else 75)
        draw_indian_mandala_arc(p, rect.left() - 6, rect.center().y(), 52, -78, 156, orn_col, petals=9)
        draw_indian_mandala_arc(p, rect.right() + 6, rect.center().y(), 52, 102, 156, orn_col, petals=9)
        p.restore()

        if z._current_file:
            border_col = qcol(Theme.GREEN, 220)
        elif z._drag_over:
            border_col = qcol(Theme.ELECTRIC_RED, 255)
        elif z._hovering:
            border_col = qcol(Theme.ELECTRIC_RED, 215)
        else:
            border_col = qcol(Theme.CRIMSON_MUTE, 195)

        pen = QPen(border_col, 1.45, Qt.PenStyle.DashLine)
        pen.setDashPattern([6, 4])
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)

        if z._current_file:
            self._paint_file(p, W, H)
        elif z._drag_over:
            self._paint_drag_over(p, W, H)
        else:
            self._paint_idle(p, W, H, z._hovering)
        p.end()

    def _paint_idle(self, p, W, H, hover):
        cx, cy = W / 2.0, H / 2.0
        self._draw_cloud_icon(p, cx, cy - 16, qcol(Theme.ELECTRIC_RED if hover else Theme.CRIMSON))
        p.setFont(_ui_font(10, bold=True))
        p.setPen(QPen(qcol(Theme.TEXT_PRIMARY), 1))
        p.drawText(QRectF(14, cy + 12, W - 28, 20), Qt.AlignmentFlag.AlignCenter,
                   "Drop file here or click to browse")
        p.setFont(_ui_font(8))
        p.setPen(QPen(qcol(Theme.TEXT_DIM), 1))
        p.drawText(QRectF(14, cy + 32, W - 28, 16), Qt.AlignmentFlag.AlignCenter,
                   "Images • Video • Audio • PDF • Docs • Code")

    def _paint_drag_over(self, p, W, H):
        cx, cy = W / 2.0, H / 2.0
        self._draw_cloud_icon(p, cx, cy - 14, qcol(Theme.ELECTRIC_RED))
        p.setFont(_ui_font(10, bold=True))
        p.setPen(QPen(qcol(Theme.TEXT_PRIMARY), 1))
        p.drawText(QRectF(14, cy + 14, W - 28, 20), Qt.AlignmentFlag.AlignCenter, "Release to upload")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size_str = _fmt_size(path.stat().st_size)
        except Exception:
            size_str = "--"
        ext_str  = path.suffix.upper().lstrip(".") or "FILE"

        block_x, block_w = 12, 54
        p.setFont(QFont("Segoe UI Emoji", 22) if _OS == "Windows" else QFont("Arial", 22))
        p.setPen(QPen(qcol(icon_col), 1))
        p.drawText(QRectF(block_x, 6, block_w, H - 22), Qt.AlignmentFlag.AlignCenter, icon)

        tx = block_x + block_w + 4
        tw = W - tx - 38

        p.setFont(_mono_font(8, bold=True))
        p.setPen(QPen(qcol(Theme.TEXT_PRIMARY), 1))
        name = path.name if len(path.name) <= 28 else path.name[:25] + "..."
        p.drawText(QRectF(tx, H * 0.22, tw, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(_mono_font(7))
        p.setPen(QPen(qcol(Theme.GREEN), 1))
        extra_cnt = max(0, len(getattr(self._z, "_files", [])) - 1)
        extra_tag = f" (+{extra_cnt} queued)" if extra_cnt else ""
        p.drawText(QRectF(tx, H * 0.22 + 20, tw, 15),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  •  {size_str}  •  {'READY' if self._z._upload_progress >= 1.0 else 'LOADING...'}{extra_tag}")

        p.setFont(_ui_font(7))
        p.setPen(QPen(qcol(Theme.TEXT_DIM), 1))
        par = str(path.parent)
        if len(par) > 36:
            par = "…" + par[-35:]
        p.drawText(QRectF(tx, H * 0.22 + 38, tw, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, par)

        # Progress bar strip along bottom
        bar_x, bar_y, bar_w, bar_h = 16, H - 16, W - 32, 4
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol("#11213B", 230)))
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2, 2)
        p.setBrush(QBrush(qcol(Theme.GREEN)))
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w * self._z._upload_progress, bar_h), 2, 2)

        # Remove control
        p.setFont(_ui_font(11, bold=True))
        p.setPen(QPen(qcol(Theme.ELECTRIC_RED, 220), 1))
        p.drawText(QRectF(W - 34, 8, 26, H - 24), Qt.AlignmentFlag.AlignCenter, "✕")

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 36:
            z.clear_file()
        else:
            z.mousePressEvent(e)


class _CameraPreview(QWidget):
    """Floating overlay that briefly shows what the camera captured."""

    _W, _H = 244, 188

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            _CameraPreview {{
                background: rgba(0, 6, 10, 242);
                border: 1px solid {C.PRI};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 6)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        title = QLabel("◈  VISUAL INPUT")
        title.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(16, 16)
        close_btn.setFont(QFont("Courier New", 8))
        close_btn.setStyleSheet(
            f"color: {C.TEXT_DIM}; background: transparent; border: none;"
        )
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self._img_lbl = QLabel()
        self._img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self._img_lbl)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.hide()

    def show_frame(self, img_bytes: bytes) -> None:
        px = QPixmap()
        px.loadFromData(img_bytes)
        if not px.isNull():
            max_w = self._W - 12
            scaled = px.scaled(
                max_w, 160,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_lbl.setPixmap(scaled)
            self._img_lbl.setFixedSize(scaled.width(), scaled.height())
            self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(6_000)   # auto-dismiss after 6 s


class SetupOverlay(QWidget):
    done = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SetupOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)

        detected = {"darwin": "mac", "windows": "windows"}.get(
            _OS.lower(), "linux"
        )
        self._sel_os = detected

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 22, 30, 22)
        layout.setSpacing(8)

        def _lbl(txt, font_size=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(QFont("Courier New", font_size,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        layout.addWidget(_lbl("◈  INITIALISATION REQUIRED", 13, True))
        layout.addWidget(_lbl("Configure F.R.I.D.A.Y. before first boot.", 9, color=C.PRI_DIM))
        layout.addSpacing(6)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep)
        layout.addSpacing(4)

        layout.addWidget(_lbl("GEMINI API KEY", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        key_row = QHBoxLayout(); key_row.setSpacing(6)
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("AIza… or AQ.… (saved permanently in Credential Manager)")
        self._key_input.setFont(QFont("Courier New", 10))
        self._key_input.setFixedHeight(32)
        self._key_input.setStyleSheet(f"""
            QLineEdit {{
                background: #000d12; color: {C.TEXT};
                border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px;
            }}
            QLineEdit:focus {{ border: 1px solid {C.PRI}; }}
        """)
        try:
            from memory.config_manager import get_gemini_key
            _existing = get_gemini_key() or ""
            if _existing:
                self._key_input.setText(_existing)
        except Exception:
            pass
        key_row.addWidget(self._key_input, 1)

        vis_btn = QPushButton("👁")
        vis_btn.setFixedSize(32, 32)
        vis_btn.setCheckable(True)
        vis_btn.setToolTip("Show / hide API key")
        vis_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        vis_btn.setStyleSheet(f"""
            QPushButton {{
                background: #000d12; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:checked {{ color: {C.PRI}; border-color: {C.PRI}; }}
        """)
        vis_btn.toggled.connect(
            lambda on: self._key_input.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(vis_btn)
        layout.addLayout(key_row)
        layout.addSpacing(12)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep2)
        layout.addSpacing(4)

        layout.addWidget(_lbl("OPERATING SYSTEM", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        det_name = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[detected]
        layout.addWidget(_lbl(f"Auto-detected: {det_name}", 8, color=C.ACC2,
                               align=Qt.AlignmentFlag.AlignLeft))

        os_row = QHBoxLayout(); os_row.setSpacing(6)
        self._os_btns: dict[str, QPushButton] = {}
        for key, label in [("windows","⊞  Windows"),("mac","  macOS"),("linux","🐧  Linux")]:
            btn = QPushButton(label)
            btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            btn.setFixedHeight(32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key: self._sel(k))
            os_row.addWidget(btn)
            self._os_btns[key] = btn
        layout.addLayout(os_row)
        self._sel(detected)
        layout.addSpacing(12)

        init_btn = QPushButton("▸  INITIALISE SYSTEMS")
        init_btn.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        init_btn.setFixedHeight(36)
        init_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        init_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{
                background: {C.PRI_GHO}; border: 1px solid {C.PRI};
            }}
        """)
        init_btn.clicked.connect(self._submit)
        layout.addWidget(init_btn)

    def _sel(self, key: str):
        self._sel_os = key
        pal = {"windows":(C.PRI,"#001a22"),"mac":(C.ACC2,"#1a1400"),"linux":(C.GREEN,"#001a0d")}
        for k, btn in self._os_btns.items():
            if k == key:
                fg, bg = pal[k]
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {fg}; color: {bg};
                        border: none; border-radius: 3px; font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: #000d12; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px;
                    }}
                    QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
                """)

    def _submit(self):
        key = self._key_input.text().strip()
        if not key:
            self._key_input.setStyleSheet(
                self._key_input.styleSheet() +
                f" QLineEdit {{ border: 1px solid {C.RED}; }}"
            )
            return
        self.done.emit(key, self._sel_os)


class HueWheel(QWidget):
    """
    Circular colour picker. The user drags the handle (small white circle)
    around the wheel to choose from ALL hues. The filled circle in the centre
    is a live preview of the selected colour.
    """

    hue_picked    = pyqtSignal(str)   # while dragging (live)
    hue_committed = pyqtSignal(str)   # when the handle is released

    _RING = 16   # ring thickness (px)

    def __init__(self, initial_hex: str = DEFAULT_UI_COLOR, parent=None):
        super().__init__(parent)
        self.setFixedSize(148, 148)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hue  = 0.53
        self._drag = False
        self.set_color(initial_hex)

    # ── API ──────────────────────────────────────────────────────────────────
    def color(self) -> str:
        return QColor.fromHsvF(self._hue, 1.0, 1.0).name()

    def set_color(self, hex_str: str):
        c = QColor((hex_str or "").strip())
        if c.isValid() and c.hsvHueF() >= 0:
            self._hue = c.hsvHueF()
            self.update()

    # ── geometry helpers ─────────────────────────────────────────────────────
    def _ring_rect(self) -> QRectF:
        m = self._RING / 2 + 3
        return QRectF(self.rect()).adjusted(m, m, -m, -m)

    def _hue_from_pos(self, pos: QPointF) -> float:
        c  = QRectF(self.rect()).center()
        dx = pos.x() - c.x()
        dy = c.y() - pos.y()          # screen y goes down — flip to math axis
        ang = math.atan2(dy, dx)      # [-π, π], counter-clockwise
        return (ang / (2 * math.pi)) % 1.0

    # ── drawing ──────────────────────────────────────────────────────────────
    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect   = self._ring_rect()
        center = rect.center()

        grad = QConicalGradient(center, 0)
        for i in range(0, 361, 20):
            grad.setColorAt(i / 360.0, QColor.fromHsvF((i % 360) / 360.0, 1.0, 1.0))
        p.setPen(QPen(QBrush(grad), self._RING))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        # centre preview circle
        preview = QColor.fromHsvF(self._hue, 1.0, 1.0)
        inner   = rect.adjusted(30, 30, -30, -30)
        p.setPen(QPen(qcol(C.BORDER_B), 1))
        p.setBrush(QBrush(preview))
        p.drawEllipse(inner)

        # draggable handle
        r   = rect.width() / 2
        ang = self._hue * 2 * math.pi
        hx  = center.x() + r * math.cos(ang)
        hy  = center.y() - r * math.sin(ang)
        p.setPen(QPen(QColor("#00060a"), 2))
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(hx, hy), 7.5, 7.5)
        p.end()

    # ── fare ─────────────────────────────────────────────────────────────────
    def mousePressEvent(self, e):
        self._drag = True
        self._hue  = self._hue_from_pos(e.position())
        self.update()
        self.hue_picked.emit(self.color())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._hue = self._hue_from_pos(e.position())
            self.update()
            self.hue_picked.emit(self.color())

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            self.hue_committed.emit(self.color())


class CustomizeOverlay(QWidget):
    """Floating overlay — change assistant name, user name, UI colour and voice."""

    saved = pyqtSignal(str, str, str, str)   # assistant_name, user_name, ui_color, voice
    _OW, _OH = 410, 648

    def __init__(self, assistant_name="F.R.I.D.A.Y.", user_name="",
                 ui_color=DEFAULT_UI_COLOR, voice="", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            CustomizeOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(8)

        def _lbl(txt, fs=9, bold=False, color=C.PRI, align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt); w.setAlignment(align)
            w.setFont(QFont("Courier New", fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        _fs = (f"QLineEdit {{ background: #000d12; color: {C.TEXT}; "
               f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
               f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")

        lay.addWidget(_lbl("⚙  CUSTOMISE ASSISTANT", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        lay.addWidget(_lbl("ASSISTANT NAME", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._name_input = QLineEdit(assistant_name)
        self._name_input.setFont(QFont("Courier New", 10))
        self._name_input.setFixedHeight(32)
        self._name_input.setStyleSheet(_fs)
        lay.addWidget(self._name_input)

        lay.addSpacing(4)
        lay.addWidget(_lbl("YOUR NAME  (leave blank for default sir / efendim)", 8,
                            color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        self._user_input = QLineEdit(user_name)
        self._user_input.setPlaceholderText("e.g.  Tony   (leave blank for auto)")
        self._user_input.setFont(QFont("Courier New", 10))
        self._user_input.setFixedHeight(32)
        self._user_input.setStyleSheet(_fs)
        lay.addWidget(self._user_input)

        # ── Assistant voice — Gemini prebuilt voices ─────────────────────────
        # Names are language-neutral proper nouns, so the row reads the same in
        # every locale. Selecting one and applying rebuilds the Live session.
        from memory.config_manager import AVAILABLE_VOICES, DEFAULT_VOICE
        lay.addSpacing(4)
        lay.addWidget(_lbl("ASSISTANT VOICE", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._sel_voice   = (voice or DEFAULT_VOICE)
        if self._sel_voice not in AVAILABLE_VOICES:
            self._sel_voice = DEFAULT_VOICE
        self._voice_btns: dict[str, QPushButton] = {}
        voice_row = QHBoxLayout(); voice_row.setSpacing(4)
        for _v in AVAILABLE_VOICES:
            b = QPushButton(_v)
            b.setCheckable(True)
            b.setFixedHeight(28)
            b.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, name=_v: self._on_voice_pick(name))
            self._voice_btns[_v] = b
            voice_row.addWidget(b)
        lay.addLayout(voice_row)
        self._refresh_voice_btns()

        # ── Voice Profile Presets (speed / tone / verbosity) ─────────────────
        try:
            from memory.config_manager import get_active_voice_profile_id, get_voice_profiles
            self._voice_profiles = get_voice_profiles()
            self._sel_profile_id = get_active_voice_profile_id()
        except Exception:
            self._voice_profiles = {}
            self._sel_profile_id = "commander"

        lay.addSpacing(3)
        lay.addWidget(_lbl("VOICE PROFILE PRESET", 8, color=C.TEXT_DIM,
                            align=Qt.AlignmentFlag.AlignLeft))
        self._profile_btns: dict[str, QPushButton] = {}
        prof_row = QHBoxLayout(); prof_row.setSpacing(4)
        for pid in list(self._voice_profiles.keys())[:4]:
            pcfg = self._voice_profiles[pid]
            pb = QPushButton(pcfg.get("name", pid.title()))
            pb.setCheckable(True)
            pb.setFixedHeight(25)
            pb.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setToolTip(f"Tone: {pcfg.get('tone_style')} | Rate: {pcfg.get('speech_rate', 1.0)}x")
            pb.clicked.connect(lambda _=False, p_id=pid: self._on_profile_pick(p_id))
            self._profile_btns[pid] = pb
            prof_row.addWidget(pb)
        lay.addLayout(prof_row)
        self._refresh_profile_btns()

        # ── UI colour — colour wheel ─────────────────────────────────────────
        lay.addSpacing(4)
        clr_hdr = QHBoxLayout()
        clr_hdr.addWidget(_lbl("UI COLOUR  —  drag the handle", 8,
                               color=C.TEXT_DIM, align=Qt.AlignmentFlag.AlignLeft))
        clr_hdr.addStretch()
        df_btn = QPushButton("DEFAULT")
        df_btn.setFixedSize(64, 20)
        df_btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        df_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        df_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        df_btn.clicked.connect(lambda: self._set_color(DEFAULT_UI_COLOR))
        clr_hdr.addWidget(df_btn)
        lay.addLayout(clr_hdr)

        self._initial_color = (ui_color or DEFAULT_UI_COLOR).strip().lower()
        self._sel_color     = self._initial_color
        self.on_preview     = None   # callable(hex) — live preview; MainWindow wires it

        self._wheel = HueWheel(self._sel_color)
        wheel_row = QHBoxLayout()
        wheel_row.addStretch(); wheel_row.addWidget(self._wheel); wheel_row.addStretch()
        lay.addLayout(wheel_row)
        self._wheel.hue_picked.connect(self._on_wheel_pick)
        self._wheel.hue_committed.connect(self._on_wheel_commit)

        self._hex_input = QLineEdit(self._sel_color)
        self._hex_input.setPlaceholderText("#00d4ff   (custom hex colour)")
        self._hex_input.setFont(QFont("Courier New", 10))
        self._hex_input.setFixedHeight(28)
        self._hex_input.setStyleSheet(_fs)
        self._hex_input.textEdited.connect(self._on_hex_edited)
        lay.addWidget(self._hex_input)

        lay.addSpacing(6)
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        save_btn = QPushButton("▸  APPLY CHANGES")
        save_btn.setFixedHeight(34)
        save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)

        cancel_btn = QPushButton("CANCEL")
        cancel_btn.setFixedHeight(34)
        cancel_btn.setFont(QFont("Courier New", 9))
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel_btn.clicked.connect(self._cancel)
        btn_row.addWidget(cancel_btn)
        lay.addLayout(btn_row)

    # ── voice selection ──────────────────────────────────────────────────────
    def _on_voice_pick(self, name: str):
        self._sel_voice = name
        self._refresh_voice_btns()

    def _on_profile_pick(self, profile_id: str):
        self._sel_profile_id = profile_id
        pcfg = self._voice_profiles.get(profile_id, {})
        lv = pcfg.get("live_voice")
        if lv and lv in self._voice_btns:
            self._sel_voice = lv
            self._refresh_voice_btns()
        self._refresh_profile_btns()

    def _refresh_profile_btns(self):
        for pid, b in getattr(self, "_profile_btns", {}).items():
            on = (pid == getattr(self, "_sel_profile_id", "commander"))
            b.setChecked(on)
            b.setStyleSheet(
                f"QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI}; border: 1px solid {C.PRI}; border-radius: 3px; }}"
                if on else
                f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; border: 1px solid {C.BORDER}; border-radius: 3px; }}"
            )

    def _refresh_voice_btns(self):
        """Highlight the selected voice pill; dim the rest."""
        for name, b in self._voice_btns.items():
            on = (name == self._sel_voice)
            b.setChecked(on)
            if on:
                b.setStyleSheet(f"""
                    QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI};
                        border: 1px solid {C.PRI}; border-radius: 3px; }}
                """)
            else:
                b.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_MED};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
                """)

    # ── colour flow ──────────────────────────────────────────────────────────
    def _set_color(self, hx: str, update_wheel: bool = True, preview: bool = True):
        """Updates the selected colour; hex box + wheel stay in sync, theme is live-previewed."""
        self._sel_color = hx.strip().lower()
        self._hex_input.blockSignals(True)
        self._hex_input.setText(self._sel_color)
        self._hex_input.blockSignals(False)
        if update_wheel:
            self._wheel.set_color(self._sel_color)
        if preview and self.on_preview:
            self.on_preview(self._sel_color)

    def _on_wheel_pick(self, hx: str):
        # While dragging: update the hex box, don't apply the theme yet
        self._sel_color = hx
        self._hex_input.blockSignals(True)
        self._hex_input.setText(hx)
        self._hex_input.blockSignals(False)

    def _on_wheel_commit(self, hx: str):
        # Handle released → live-preview the whole interface
        self._set_color(hx, update_wheel=False)

    def _on_hex_edited(self, text: str):
        t = text.strip().lower()
        if t.startswith("#") and len(t) == 7:
            try:
                int(t[1:], 16)
            except ValueError:
                return
            self._set_color(t, update_wheel=True, preview=True)

    def _cancel(self):
        # If a preview was applied, revert to the colour from launch
        if self.on_preview and self._sel_color != self._initial_color:
            self.on_preview(self._initial_color)
        self.hide()

    def _save(self):
        name = self._name_input.text().strip() or "F.R.I.D.A.Y."
        user = self._user_input.text().strip()
        try:
            from memory.config_manager import set_active_voice_profile
            if getattr(self, "_sel_profile_id", ""):
                set_active_voice_profile(self._sel_profile_id)
        except Exception:
            pass
        self.saved.emit(name, user, self._sel_color or DEFAULT_UI_COLOR, self._sel_voice)
        self.hide()


class PluginManagerOverlay(QWidget):
    """Floating overlay — lists discovered plugins with per-plugin ON/OFF toggles."""

    _OW = 420

    def __init__(self, plugins: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            PluginManagerOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        hdr = QLabel("🧩  PLUGIN MANAGER")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(hdr)
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        if not plugins:
            empty = QLabel("No plugins found in /plugins.")
            empty.setFont(QFont("Courier New", 8))
            empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            lay.addWidget(empty)

        for p in plugins:
            lay.addLayout(self._build_row(p))

        lay.addSpacing(4)
        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(30)
        close_btn.setFont(QFont("Courier New", 9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        lay.addWidget(close_btn)
        self.adjustSize()

    def _build_row(self, p: dict) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)

        label_text = p["name"] if p["valid"] else f"{p['name']}  (⚠ {p['file']})"
        lbl = QLabel(label_text)
        lbl.setFont(QFont("Courier New", 8))
        lbl.setStyleSheet(f"color: {C.TEXT if p['valid'] else C.TEXT_DIM}; background: transparent;")
        lbl.setToolTip(p["description"] if p["valid"] else p["error"])
        lbl.setWordWrap(False)
        row.addWidget(lbl, stretch=1)

        btn = QPushButton()
        btn.setFixedSize(72, 24)
        btn.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        if not p["valid"]:
            btn.setText("BROKEN")
            btn.setEnabled(False)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
            """)
        else:
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_toggle(btn, p["enabled"])
            btn.clicked.connect(lambda _, name=p["name"], b=btn: self._toggle(name, b))
        row.addWidget(btn)
        return row

    def _style_toggle(self, btn: QPushButton, enabled: bool):
        if enabled:
            btn.setText("ON")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            btn.setText("OFF")
            btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
            """)

    def _toggle(self, name: str, btn: QPushButton):
        from memory.config_manager import get_plugin_enabled, save_plugin_enabled
        new_val = not get_plugin_enabled(name)
        save_plugin_enabled(name, new_val)
        self._style_toggle(btn, new_val)


class _HudOverlay(QWidget):
    """Base for the floating panels placed by hand over the HUD.

    They are children of the central widget but sit in no layout, so Qt never
    invalidates the region they occupy when they hide or shrink: the HUD keeps
    painting around them and their last frame stays on screen as a ghost. Any
    overlay positioned with _centre_overlay needs this."""

    def hideEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            # Repaint exactly what we were covering, before we stop covering it.
            p.update(self.geometry())
        super().hideEvent(e)

    def closeEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().closeEvent(e)


class ConfirmBanner(_HudOverlay):
    """The gate in front of an action that cannot be taken back.

    The old confirmation was a tool parameter the model filled in itself, which
    means it confirmed its own shutdown requests. This is the interface asking,
    and the answer travels from a human finger to core/confirm.py without the
    model in the loop. Nothing blocks while it is up: the assistant keeps
    talking, so this costs no latency — unlike the old gate, which spent two
    tool round trips on every power command."""

    answered = pyqtSignal(bool)
    _OW = 430

    def __init__(self, title: str, detail: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ConfirmBanner {{
                background: rgba(14, 3, 0, 250);
                border: 1px solid {C.ACC};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)

        hdr = QLabel("⚠  CONFIRM")
        hdr.setFont(QFont("Courier New", 11, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.ACC}; background: transparent;")
        lay.addWidget(hdr)

        ttl = QLabel(title)
        ttl.setWordWrap(True)
        ttl.setFont(QFont("Courier New", 10, QFont.Weight.Bold))
        ttl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        lay.addWidget(ttl)

        if detail:
            dtl = QLabel(detail)
            dtl.setWordWrap(True)
            dtl.setFont(QFont("Courier New", 8))
            dtl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            lay.addWidget(dtl)

        row = QHBoxLayout(); row.setSpacing(8)

        yes = QPushButton("▸  CONFIRM")
        yes.setFixedHeight(32)
        yes.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        yes.setCursor(Qt.CursorShape.PointingHandCursor)
        yes.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.ACC};
                border: 1px solid {C.ACC}; border-radius: 3px; }}
            QPushButton:hover {{ background: rgba(255,107,0,40); }}
        """)
        yes.clicked.connect(lambda: self.answered.emit(True))
        row.addWidget(yes)

        no = QPushButton("CANCEL")
        no.setFixedHeight(32)
        no.setFont(QFont("Courier New", 9))
        no.setCursor(Qt.CursorShape.PointingHandCursor)
        no.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        no.clicked.connect(lambda: self.answered.emit(False))
        row.addWidget(no)
        lay.addLayout(row)

        # Default focus on CANCEL: if someone hits Enter without reading, the
        # safe answer wins.
        no.setDefault(True)
        no.setFocus()


class AudioDeviceOverlay(_HudOverlay):
    """Choose which microphone F.R.I.D.A.Y. listens to and which speakers it uses.

    Both audio streams used to open with no `device=` at all, so they always
    took the OS default — which on Windows moves by itself the moment a headset
    is plugged in. 'F.R.I.D.A.Y. can't hear me' is usually 'F.R.I.D.A.Y. is listening to the
    webcam'."""

    picked = pyqtSignal()      # emitted after Apply, when something changed
    _OW = 460

    def __init__(self, parent=None):
        super().__init__(parent)
        from core.audio_devices import list_devices, DEFAULT_LABEL
        from memory.config_manager import get_input_device, get_output_device

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            AudioDeviceOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        hdr = QLabel("🎧  AUDIO DEVICES")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        lay.addWidget(sep)

        _combo_css = (
            f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
            f"QComboBox:hover {{ border-color: {C.BORDER_B}; }}"
            f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
            f"selection-background-color: {C.PRI_GHO}; border: 1px solid {C.BORDER}; }}"
        )

        def _row(label: str, kind: str, current: str) -> QComboBox:
            cap = QLabel(label)
            cap.setFont(QFont("Courier New", 8))
            cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            lay.addWidget(cap)

            box = QComboBox()
            box.setFont(QFont("Courier New", 9))
            box.setFixedHeight(30)
            box.setStyleSheet(_combo_css)
            # The list is served from a cache warmed on a background thread at
            # startup, so opening this panel never blocks the Qt thread on the
            # host audio API.
            box.addItem(DEFAULT_LABEL, "")
            for name in list_devices(kind):
                box.addItem(name, name)
            idx = box.findData(current) if current else 0
            box.setCurrentIndex(idx if idx >= 0 else 0)
            if current and idx < 0:
                # Saved device is not plugged in right now. Show it rather than
                # silently resetting the user's choice to default.
                box.addItem(f"{current}  (not connected)", current)
                box.setCurrentIndex(box.count() - 1)
            lay.addWidget(box)
            return box

        self._in_box  = _row("MICROPHONE — what F.R.I.D.A.Y. hears you with",
                             "input", get_input_device())
        lay.addSpacing(4)
        self._out_box = _row("SPEAKERS — what F.R.I.D.A.Y. talks through",
                             "output", get_output_device())

        note = QLabel("Applying reconnects the session. Your conversation is kept.")
        note.setWordWrap(True)
        note.setFont(QFont("Courier New", 7))
        note.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addSpacing(6)
        lay.addWidget(note)

        row = QHBoxLayout(); row.setSpacing(8)
        ok = QPushButton("▸  APPLY")
        ok.setFixedHeight(32)
        ok.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        ok.setCursor(Qt.CursorShape.PointingHandCursor)
        ok.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """)
        ok.clicked.connect(self._apply)
        row.addWidget(ok)

        cancel = QPushButton("CLOSE")
        cancel.setFixedHeight(32)
        cancel.setFont(QFont("Courier New", 9))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        cancel.clicked.connect(self.hide)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _apply(self):
        from memory.config_manager import (
            get_input_device, get_output_device,
            save_input_device, save_output_device,
        )
        new_in  = self._in_box.currentData()  or ""
        new_out = self._out_box.currentData() or ""
        changed = (new_in != get_input_device()) or (new_out != get_output_device())
        save_input_device(new_in)
        save_output_device(new_out)
        self.hide()
        # Only rebuild the session if something actually moved — a no-op Apply
        # should not cost a reconnect.
        if changed:
            self.picked.emit()


class MemoryOverlay(_HudOverlay):
    """Everything F.R.I.D.A.Y. has stored about you, and when it learned it.

    Memory used to be a 2200-character store that deleted its oldest entries
    when full and mentioned it only on stdout. The cap is gone; this panel is
    the other half of that change — a memory you cannot inspect is a memory you
    cannot trust, and 'delete' has to be something the person can do."""

    _OW = 520

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            MemoryOverlay {{
                background: rgba(0, 6, 10, 246);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(20, 16, 20, 16)
        self._lay.setSpacing(5)
        self._rebuild()

    def _clear_layout(self):
        """Take every item out of the layout and detach it from the widget tree
        in this call.

        deleteLater() on its own is not enough: it queues destruction for the
        next event-loop pass, and until then the old rows are still children of
        this widget and still paint — which is what drew half of the previous
        panel over the new one. setParent(None) removes them from the tree now;
        deleteLater() then frees them safely."""
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                # hide() stops it painting in this frame; deleteLater() frees it
                # safely afterwards. setParent(None) would also stop the paint,
                # but it turns the widget into a top-level window for the moment
                # between the two calls, which is not something to leave lying
                # around inside a click handler.
                w.hide()
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide()
                        sw.deleteLater()
                sub.deleteLater()

    def _settle(self, before):
        """Size the panel to its content, re-centre it, and repaint what the old
        size covered.

        The re-size has to happen here rather than at the end of _rebuild
        because Qt has not polished the freshly-created children at that point,
        so the size hint it would read is the empty-layout one. Measured: a
        first adjustSize() returned 32 px for a panel whose content needed 155,
        and a second call — after the same widgets had been through the event
        loop — returned 155. So this runs twice: once now, once on the next
        turn, from _rebuild.

        The re-centre and the repaint are needed because the overlay is placed
        by hand and is in no layout: shrinking it leaves it off-centre and
        leaves its former pixels on screen, since nothing tells the parent that
        region changed. The repaint has to cover the union of the old and new
        rectangles."""
        self._lay.invalidate()
        self._lay.activate()
        self.updateGeometry()
        self.adjustSize()

        p = self.parentWidget()
        if p is None:
            self.update()
            return
        self.move(max(0, (p.width()  - self.width())  // 2),
                  max(0, (p.height() - self.height()) // 2))
        p.update(before.united(self.geometry()))
        self.update()

    def _rebuild(self):
        before = self.geometry()
        self._clear_layout()

        from memory.memory_manager import all_entries_for_ui

        hdr = QLabel("🧠  WHAT F.R.I.D.A.Y. REMEMBERS")
        hdr.setFont(QFont("Courier New", 12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._lay.addWidget(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        self._lay.addWidget(sep)

        rows = all_entries_for_ui()

        cap = QLabel(f"{len(rows)} stored facts — newest first. "
                     f"Nothing here is sent anywhere; it lives in "
                     f"memory/long_term.json on this machine.")
        cap.setWordWrap(True)
        cap.setFont(QFont("Courier New", 7))
        cap.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._lay.addWidget(cap)

        if not rows:
            empty = QLabel("Nothing stored yet.")
            empty.setFont(QFont("Courier New", 9))
            empty.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            self._lay.addWidget(empty)
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(min(420, 34 * len(rows) + 10))
            scroll.setStyleSheet(
                f"QScrollArea {{ border: 1px solid {C.BORDER}; border-radius: 3px; "
                f"background: transparent; }}"
            )
            inner = QWidget()
            ilay  = QVBoxLayout(inner)
            ilay.setContentsMargins(6, 6, 6, 6)
            ilay.setSpacing(3)

            for r in rows:
                line = QHBoxLayout(); line.setSpacing(6)
                txt = QLabel(f"<b>{r['key'].replace('_', ' ')}</b> "
                             f"<span style='color:{C.TEXT_MED}'>— {r['value']}</span>")
                txt.setWordWrap(True)
                txt.setFont(QFont("Courier New", 8))
                txt.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
                line.addWidget(txt, 1)

                meta = QLabel(f"{r['category'][:4]} · {r['updated'] or '—'}")
                meta.setFont(QFont("Courier New", 7))
                meta.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
                line.addWidget(meta)

                rm = QPushButton("✕")
                rm.setFixedSize(20, 20)
                rm.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                rm.setCursor(Qt.CursorShape.PointingHandCursor)
                rm.setToolTip("Forget this")
                rm.setStyleSheet(f"""
                    QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                        border: 1px solid {C.BORDER}; border-radius: 3px; }}
                    QPushButton:hover {{ color: {C.RED}; border-color: {C.RED}; }}
                """)
                rm.clicked.connect(
                    lambda _=False, c=r["category"], k=r["key"]: self._forget(c, k))
                line.addWidget(rm)

                holder = QWidget()
                holder.setLayout(line)
                ilay.addWidget(holder)

            ilay.addStretch()
            scroll.setWidget(inner)
            self._lay.addWidget(scroll)

        close = QPushButton("CLOSE")
        close.setFixedHeight(30)
        close.setFont(QFont("Courier New", 9))
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close.clicked.connect(self.hide)
        self._lay.addWidget(close)

        self._settle(before)
        # …and again once Qt has polished the new children, because the size
        # hint is not final until then. Harmless when the first pass already
        # got it right: _settle is idempotent.
        QTimer.singleShot(0, lambda g=before: self._settle(g))

    def _forget(self, category: str, key: str):
        from memory.memory_manager import forget
        forget(key, category)
        # Rebuild on the NEXT event-loop turn, not inside this click handler.
        # The rebuild destroys the very ✕ button that emitted this signal, and
        # Qt is entitled to touch the sender after a slot returns; tearing it
        # down mid-emission is how a widget ends up half-alive on screen.
        QTimer.singleShot(0, self._rebuild)


class ClipboardPanel(QWidget):
    """Floating panel shown when text is copied — offers quick F.R.I.D.A.Y. actions."""

    action_requested = pyqtSignal(str)
    _W, _H = 326, 112

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ClipboardPanel {{
                background: rgba(0, 8, 14, 248);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._W)
        self._clip_text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 7)
        lay.setSpacing(4)

        hdr = QHBoxLayout(); hdr.setSpacing(4)
        icon_lbl = QLabel("◈  CLIPBOARD DETECTED")
        icon_lbl.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        icon_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent;")
        hdr.addWidget(icon_lbl); hdr.addStretch()
        x_btn = QPushButton("✕")
        x_btn.setFixedSize(16, 16)
        x_btn.setFont(QFont("Courier New", 8))
        x_btn.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")
        x_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        x_btn.clicked.connect(self.hide)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        self._preview = QLabel()
        self._preview.setFont(QFont("Courier New", 8))
        self._preview.setStyleSheet(f"""
            color: {C.TEXT}; background: {C.PANEL2};
            border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 6px;
        """)
        self._preview.setWordWrap(False)
        self._preview.setFixedHeight(28)
        lay.addWidget(self._preview)

        btn_row = QHBoxLayout(); btn_row.setSpacing(4)
        _bs = (f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
               f"border: 1px solid {C.BORDER}; border-radius: 2px; }}"
               f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}")
        for label, cmd_fmt in [
            ("TRANSLATE", "Translate this text to English: {text}"),
            ("SUMMARISE", "Summarise this: {text}"),
            ("EXPLAIN",   "Explain this: {text}"),
            ("FIX",       "Fix grammar and spelling: {text}"),
        ]:
            b = QPushButton(label)
            b.setFixedHeight(22)
            b.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_bs)
            b.clicked.connect(lambda _, c=cmd_fmt: self._trigger(c))
            btn_row.addWidget(b)
        lay.addLayout(btn_row)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.hide)
        self.hide()

    def _trigger(self, cmd_fmt: str):
        if self._clip_text:
            self.action_requested.emit(cmd_fmt.format(text=self._clip_text[:800]))
        self.hide()

    def show_clipboard(self, text: str):
        self._clip_text = text
        preview = text[:58].replace('\n', ' ')
        if len(text) > 58:
            preview += "…"
        self._preview.setText(f'"{preview}"')
        self.show(); self.raise_()
        self._dismiss_timer.start(8000)


class PluginSettingsOverlay(QWidget):
    """Floating overlay — renders per-plugin settings forms.

    Fully generic: it iterates the settings schemas a plugin declared via its
    PLUGIN_SETTINGS constant (delivered by PluginRegistry.settings_schemas) and
    builds a form for each. It knows NOTHING about any specific plugin, so the
    core stays clean and plugins remain pure drop-in — install a plugin that
    declares fields (e.g. the 3D-printer suite) and its section appears here;
    install none and this panel simply says there's nothing to configure.
    """

    _test_done = pyqtSignal(str, bool, str)   # namespace, ok, message
    _OW = 460

    def __init__(self, sections: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            PluginSettingsOverlay {{
                background: rgba(0, 6, 10, 245);
                border: 1px solid {C.BORDER_B};
                border-radius: 6px;
            }}
        """)
        self._sections = sections or []
        self._widgets: dict[tuple, object] = {}    # (namespace, key) -> input widget
        self._types:   dict[tuple, str]    = {}     # (namespace, key) -> field type
        self._status_labels: dict[str, QLabel] = {} # namespace -> status QLabel
        self._test_done.connect(self._on_test_done)

        self._fs = (f"QLineEdit {{ background: #000d12; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}"
                    f"QLineEdit:focus {{ border: 1px solid {C.PRI}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(8)

        root.addWidget(self._lbl("⚙  PLUGIN SETTINGS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        root.addWidget(sep)

        if not self._sections:
            root.addWidget(self._lbl(
                "No configurable plugins are installed.\nDrop a plugin that needs "
                "settings (like the 3D-printer suite) into the plugins folder and "
                "it will show up here.", 9, color=C.TEXT_DIM))
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; }")
            inner = QWidget()
            inner.setStyleSheet("background: transparent;")
            form = QVBoxLayout(inner)
            form.setContentsMargins(0, 0, 6, 0)
            form.setSpacing(6)
            for sec in self._sections:
                self._build_section(form, sec)
            form.addStretch(1)
            scroll.setWidget(inner)
            root.addWidget(scroll, 1)

        # ── bottom buttons ───────────────────────────────────────────────────
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        if self._sections:
            save_btn = QPushButton("▸  SAVE")
            save_btn.setFixedHeight(34)
            save_btn.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.setStyleSheet(f"""
                QPushButton {{ background: transparent; color: {C.PRI};
                    border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
            """)
            save_btn.clicked.connect(self._save_all)
            btn_row.addWidget(save_btn)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(34)
        close_btn.setFont(QFont("Courier New", 9))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px; }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self.hide)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    # ── helpers ───────────────────────────────────────────────────────────────
    def _lbl(self, txt, fs=9, bold=False, color=C.PRI,
             align=Qt.AlignmentFlag.AlignLeft):
        w = QLabel(txt); w.setAlignment(align); w.setWordWrap(True)
        w.setFont(QFont("Courier New", fs,
                        QFont.Weight.Bold if bold else QFont.Weight.Normal))
        w.setStyleSheet(f"color: {color}; background: transparent;")
        return w

    def _build_section(self, form: QVBoxLayout, sec: dict):
        ns     = sec.get("namespace") or sec.get("plugin") or "plugin"
        title  = sec.get("title") or ns
        fields = sec.get("fields") or []
        values = sec.get("values") or {}

        form.addSpacing(4)
        form.addWidget(self._lbl(title, 10, True, C.PRI))

        for field in fields:
            if not isinstance(field, dict) or not field.get("key"):
                continue
            key   = field["key"]
            ftype = (field.get("type") or "text").lower()
            label = field.get("label") or key
            default = field.get("default")
            stored  = values.get(key, default)

            form.addWidget(self._lbl(label.upper(), 8, color=C.TEXT_DIM))

            if ftype == "choice":
                w = QComboBox()
                w.addItems([str(o) for o in field.get("options", [])])
                w.setFont(QFont("Courier New", 9))
                w.setFixedHeight(30)
                w.setStyleSheet(
                    f"QComboBox {{ background: #000d12; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER}; border-radius: 3px; padding: 2px 8px; }}"
                    f"QComboBox QAbstractItemView {{ background: #000d12; color: {C.TEXT}; "
                    f"selection-background-color: {C.PRI_GHO}; }}")
                if stored is not None:
                    w.setCurrentText(str(stored))
            elif ftype == "toggle":
                w = QPushButton()
                w.setCheckable(True)
                w.setChecked(bool(stored))
                w.setFixedHeight(28)
                w.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
                w.setCursor(Qt.CursorShape.PointingHandCursor)
                self._style_toggle(w)
                w.toggled.connect(lambda _=False, b=w: self._style_toggle(b))
            else:  # text / password
                w = QLineEdit("" if stored is None else str(stored))
                w.setFont(QFont("Courier New", 10))
                w.setFixedHeight(30)
                w.setStyleSheet(self._fs)
                if field.get("placeholder"):
                    w.setPlaceholderText(str(field["placeholder"]))
                if ftype == "password":
                    w.setEchoMode(QLineEdit.EchoMode.Password)

            self._widgets[(ns, key)] = w
            self._types[(ns, key)]   = ftype
            form.addWidget(w)

        # optional test/connect action button + status line
        action = sec.get("action")
        if isinstance(action, dict) and callable(action.get("run")):
            form.addSpacing(2)
            ab = QPushButton(str(action.get("label") or "TEST"))
            ab.setFixedHeight(30)
            ab.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
            ab.setCursor(Qt.CursorShape.PointingHandCursor)
            ab.setStyleSheet(f"""
                QPushButton {{ background: #00091a; color: {C.PRI};
                    border: 1px solid {C.PRI_DIM}; border-radius: 3px; }}
                QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
            """)
            ab.clicked.connect(lambda _=False, n=ns: self._run_action(n))
            form.addWidget(ab)

        status = self._lbl("", 8, color=C.TEXT_DIM)
        self._status_labels[ns] = status
        form.addWidget(status)

        line = QFrame(); line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {C.BORDER}; margin: 4px 0;")
        form.addWidget(line)

    def _style_toggle(self, btn: QPushButton):
        on = btn.isChecked()
        btn.setText("ON" if on else "OFF")
        if on:
            btn.setStyleSheet(f"QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI}; "
                              f"border: 1px solid {C.PRI}; border-radius: 3px; }}")
        else:
            btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; "
                              f"border: 1px solid {C.BORDER}; border-radius: 3px; }}")

    # ── data ──────────────────────────────────────────────────────────────────
    def _gather(self, ns: str) -> dict:
        out = {}
        for (n, key), w in self._widgets.items():
            if n != ns:
                continue
            t = self._types.get((n, key), "text")
            if t == "choice":
                out[key] = w.currentText()
            elif t == "toggle":
                out[key] = w.isChecked()
            else:
                out[key] = w.text().strip()
        return out

    def _save_ns(self, ns: str):
        from memory.config_manager import save_plugin_config
        save_plugin_config(ns, self._gather(ns))

    def _save_all(self):
        for sec in self._sections:
            ns = sec.get("namespace") or sec.get("plugin")
            if ns:
                self._save_ns(ns)
                lbl = self._status_labels.get(ns)
                if lbl:
                    lbl.setText("Saved ✓")
                    lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")

    def _run_action(self, ns: str):
        sec = next((s for s in self._sections
                    if (s.get("namespace") or s.get("plugin")) == ns), None)
        if not sec:
            return
        run_fn = (sec.get("action") or {}).get("run")
        if not callable(run_fn):
            return
        self._save_ns(ns)                 # persist what the user typed before testing
        values = self._gather(ns)
        lbl = self._status_labels.get(ns)
        if lbl:
            lbl.setText("Testing…")
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")

        def worker():
            try:
                res = run_fn(values)
                if isinstance(res, tuple) and len(res) == 2:
                    ok, msg = bool(res[0]), str(res[1])
                else:
                    ok, msg = bool(res), str(res)
            except Exception as e:
                ok, msg = False, str(e)
            self._test_done.emit(ns, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_done(self, ns: str, ok: bool, msg: str):
        lbl = self._status_labels.get(ns)
        if not lbl:
            return
        lbl.setText(msg)
        color = C.PRI if ok else "#ff6b6b"
        lbl.setStyleSheet(f"color: {color}; background: transparent;")


class RemoteKeyOverlay(QWidget):
    """Floating overlay — QR code for instant phone pairing + manual key fallback."""

    closed = pyqtSignal()

    _OW, _OH = 400, 465

    def __init__(self, url: str, key: str, auto_login_url: str = "",
                 manual_url: str = "", expiry_secs: int = 600, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            RemoteKeyOverlay {{
                background: rgba(0, 4, 12, 0.95);
                border: 1px solid {C.BORDER_B};
                border-radius: 14px;
            }}
        """)
        self._expiry          = time.time() + expiry_secs
        self._on_new_key      = None
        self._auto_login_url  = auto_login_url
        self._manual_url      = manual_url or url

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(5)

        def _lbl(txt, fs=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(QFont("Courier New", fs,
                            QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            w.setWordWrap(True)
            return w

        lay.addWidget(_lbl("◈  REMOTE ACCESS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep)

        # ── QR code ───────────────────────────────────────────────────────────
        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setFixedSize(176, 176)
        self._qr_label.setStyleSheet(
            "background: white; border-radius: 10px; padding: 4px;"
        )
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self._qr_label)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        self._update_qr(auto_login_url)

        lay.addWidget(_lbl("Scan with phone camera to connect instantly", 8, color=C.TEXT_DIM))

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_lbl("Or enter manually:", 7, color=C.TEXT_DIM,
                           align=Qt.AlignmentFlag.AlignLeft))

        self._url_lbl = QLabel(self._manual_url)
        self._url_lbl.setFont(QFont("Courier New", 8))
        self._url_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        self._url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._url_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._url_lbl)

        self._key_lbl = QLabel(key)
        self._key_lbl.setFont(QFont("Courier New", 28, QFont.Weight.Bold))
        self._key_lbl.setStyleSheet(f"""
            color: {C.ACC};
            background: {C.PANEL2};
            border: 1px solid {C.BORDER_B};
            border-radius: 8px;
            padding: 6px 4px;
            letter-spacing: 10px;
        """)
        self._key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._key_lbl)

        self._timer_lbl = QLabel()
        self._timer_lbl.setFont(QFont("Courier New", 8))
        self._timer_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._timer_lbl)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        new_btn = QPushButton("NEW KEY")
        new_btn.setFixedHeight(32)
        new_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL}; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 5px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border: 1px solid {C.PRI}; }}
        """)
        new_btn.clicked.connect(self._refresh_key)
        btn_row.addWidget(new_btn)

        close_btn = QPushButton("DISMISS")
        close_btn.setFixedHeight(32)
        close_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
        """)
        close_btn.clicked.connect(self._do_close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._ctimer = QTimer(self)
        self._ctimer.timeout.connect(self._tick)
        self._ctimer.start(1000)
        self._tick()

    def set_new_key_callback(self, fn) -> None:
        self._on_new_key = fn

    def _update_qr(self, url: str) -> None:
        if not url:
            self._qr_label.setText("—")
            return
        try:
            import qrcode as _qrmod
            from io import BytesIO
            qr = _qrmod.QRCode(
                box_size=5, border=2,
                error_correction=_qrmod.constants.ERROR_CORRECT_M,
            )
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            self._qr_label.setPixmap(
                px.scaled(170, 170,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
            )
        except ImportError:
            self._qr_label.setText("pip install\nqrcode[pil]")
            self._qr_label.setFont(QFont("Courier New", 8))
            self._qr_label.setStyleSheet(
                "color: #888; background: white; border-radius: 10px; padding: 4px;"
            )
        except Exception:
            self._qr_label.setText(url[:28])
            self._qr_label.setFont(QFont("Courier New", 7))
            self._qr_label.setStyleSheet(
                f"color: {C.PRI}; background: white; border-radius: 10px; padding: 4px;"
            )

    def _tick(self):
        remaining = max(0, int(self._expiry - time.time()))
        m, s = divmod(remaining, 60)
        self._timer_lbl.setText(f"Key expires in  {m:02d}:{s:02d}")
        if remaining == 0:
            self._do_close()

    def mark_connected(self) -> None:
        """Call from any thread when a phone successfully connects."""
        self._ctimer.stop()
        self._key_lbl.setText("CONNECTED")
        self._key_lbl.setStyleSheet(f"""
            color: {C.GREEN};
            background: rgba(34,197,94,0.08);
            border: 2px solid rgba(34,197,94,0.4);
            border-radius: 8px;
            padding: 6px 4px;
            letter-spacing: 4px;
        """)
        self._qr_label.setText("✓")
        self._qr_label.setFont(QFont("Courier New", 54, QFont.Weight.Bold))
        self._qr_label.setStyleSheet(
            "color: #00ff88; background: #001a0d; border-radius: 10px;"
        )
        self._timer_lbl.setText("Phone connected — F.R.I.D.A.Y. ready")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _refresh_key(self):
        if self._on_new_key:
            result = self._on_new_key()
            if result:
                url    = result[0]
                key    = result[1]
                auto   = result[2] if len(result) >= 3 else ""
                manual = result[3] if len(result) >= 4 else url
                self._manual_url     = manual or url
                self._url_lbl.setText(self._manual_url)
                self._key_lbl.setText(key)
                self._auto_login_url = auto
                self._update_qr(auto or url)
                self._expiry = time.time() + 600
                self._key_lbl.setStyleSheet(f"""
                    color: {C.ACC};
                    background: {C.PANEL2};
                    border: 1px solid {C.BORDER_B};
                    border-radius: 8px;
                    padding: 6px 4px;
                    letter-spacing: 10px;
                """)
                self._timer_lbl.setStyleSheet(
                    f"color: {C.TEXT_MED}; background: transparent;"
                )
                self._ctimer.start(1000)
                self._tick()

    def _do_close(self):
        self._ctimer.stop()
        self.hide()
        self.closed.emit()


class MainWindow(QMainWindow):
    _log_sig        = pyqtSignal(str)
    _state_sig      = pyqtSignal(str)
    _content_sig    = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _reconfig_sig   = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig     = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig  = pyqtSignal(bytes)      # live camera frame → HUD area
    _clipboard_sig  = pyqtSignal(str)        # clipboard text changed (thread-safe)
    _confirm_sig    = pyqtSignal(str, str)   # (title, detail) — irreversible-action gate
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # wake-word install finished (ok, message)
    _quiz_sig       = pyqtSignal(str, object, object)  # (topic, questions, grader)
    _quiz_hide_sig  = pyqtSignal()
    _review_sig     = pyqtSignal(str, str, object, object)  # document review payload
    _custom_wake_sig = pyqtSignal(object)                   # WakeEvent from worker thread
    _custom_wake_status_sig = pyqtSignal(str)               # wake engine status text
    _audio_caption_sig = pyqtSignal(object)                 # TranscriptSegment
    _audio_suggestion_sig = pyqtSignal(object)              # ReplySuggestion
    _audio_status_sig = pyqtSignal(str)                     # Live audio status/disconnect
    _cancel_focus_sig = pyqtSignal()                        # Cancel pending focus steal
    _hud_interval_sig = pyqtSignal(int)                     # Adaptive HUD FPS interval
    _suggestions_sig  = pyqtSignal(list)                    # Predictive command suggestions
    _activate_sig     = pyqtSignal()                        # Thread-safe bring window to front
    _screen_watch_sig = pyqtSignal()                        # Thread-safe refresh of continuous screen button

    def __init__(self, face_path: str):
        super().__init__()
        self._face_path = face_path

        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name: str = (_cfg.get("assistant_name") or "F.R.I.D.A.Y.").strip()
        self._owner_name: str = (_cfg.get("owner_name") or APP_OWNER).strip() or APP_OWNER
        _display = self._assistant_name.upper()

        # Apply the saved UI colour BEFORE panels/stylesheets are built
        _ui_color = (_cfg.get("ui_color") or "").strip()
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR:
            apply_ui_accent(_ui_color)

        try:
            from memory.config_manager import get_reduced_effects as _gre
            self._reduced_effects = _gre()
        except Exception:
            self._reduced_effects = False

        self.setWindowTitle(f"{_display} — {self._owner_name}")
        _ico_path = CONFIG_DIR / "friday.ico"
        if _ico_path.is_file():
            self.setWindowIcon(QIcon(str(_ico_path)))
        self._force_quit = False
        self._cancel_focus_pending = False
        self._custom_wake_sig.connect(self._handle_custom_wake)
        self._custom_wake_status_sig.connect(lambda _st: self._update_tray_tooltip())
        self._audio_caption_sig.connect(self._on_audio_caption_ui)
        self._audio_suggestion_sig.connect(self._on_audio_suggestion_ui)
        self._audio_status_sig.connect(self._on_audio_status_ui)
        self._cancel_focus_sig.connect(self._cancel_pending_focus)
        self._activate_sig.connect(self.activate_fullscreen)
        self._screen_watch_sig.connect(self._refresh_screen_watch_btn)
        self._win32_hooks = None
        self._wake_timeout_tmr = QTimer(self)
        self._wake_timeout_tmr.setSingleShot(True)
        self._wake_timeout_tmr.timeout.connect(self._on_wake_command_timeout)
        self._woke_from_background = False
        self._wake_engine = CustomWakeEngine(
            on_wake=self._on_custom_wake_signal,
            on_status=self._on_custom_wake_status,
        ) if CustomWakeEngine is not None else None
        _cfg_fn = resolve_launch_wake_config or load_launch_wake_config
        self._launch_wake_cfg = _cfg_fn(API_FILE) if _cfg_fn else {}
        # Smart Application Switcher + Chrome Companion Bridge + Live Audio Intelligence
        self._smart_switcher = None
        self._chrome_bridge = None
        self._audio_intel = None
        self._suggestion_toast = None
        self._audio_overlay = None
        try:
            from core.audio_intelligence import AudioStreamSource, get_audio_intelligence
            from core.chrome_bridge import get_chrome_bridge
            from core.smart_switcher import get_smart_switcher
            from ui_audio_intelligence import PrivateSuggestionToast

            self._chrome_bridge = get_chrome_bridge()
            self._chrome_bridge.start()
            self._smart_switcher = get_smart_switcher()
            self._smart_switcher.chrome_bridge = self._chrome_bridge
            self._smart_switcher.on_switched_away = lambda _h: self._cancel_focus_sig.emit()
            self._smart_switcher.tracker.start_win_event_hook()

            self._audio_intel = get_audio_intelligence()
            self._audio_intel._on_caption = lambda seg: self._audio_caption_sig.emit(seg)
            self._audio_intel._on_suggestion = lambda sug: self._audio_suggestion_sig.emit(sug)
            self._audio_intel._on_status = lambda txt, _snap: self._audio_status_sig.emit(str(txt))
            def _on_meet_dom_event(dom_state: dict):
                try:
                    from core.meet_interview_host import get_meet_interview_host
                    mh = get_meet_interview_host()
                    if mh.active:
                        mh.ingest_meet_dom_state(dom_state)
                except Exception:
                    pass
            self._chrome_bridge.set_meet_dom_callback(_on_meet_dom_event)
            def _on_meet_pcm_in(raw: bytes, _meta: dict):
                self._audio_intel.ingest_pcm(AudioStreamSource.MEET_TAB, raw, 16000, 1)
            self._chrome_bridge.set_meet_pcm_callback(_on_meet_pcm_in)
            self._suggestion_toast = PrivateSuggestionToast()
        except Exception as _ai_e:
            print(f"[AudioIntel/Switcher] init skipped: {_ai_e}")
        # Win32 lock/sleep notifications + global Ctrl+Alt+S Stop-All hotkey
        try:
            from ui_lifecycle_win32 import Win32LifecycleHooks
            self._win32_hooks = Win32LifecycleHooks(int(self.winId()))
            self._win32_hooks.register()
        except Exception:
            self._win32_hooks = None
        self.setMinimumSize(_MIN_W, _MIN_H)
        screen = QApplication.primaryScreen().availableGeometry()
        # Size comfortably to fit 1366×768–4K + 100–150% Windows scaling cleanly
        init_w = min(max(_DEFAULT_W, int(screen.width() * 0.86)), screen.width() - 24)
        init_h = min(max(_DEFAULT_H, int(screen.height() * 0.86)), screen.height() - 24)
        self.resize(init_w, init_h)
        self.move(
            screen.left() + (screen.width()  - init_w) // 2,
            screen.top()  + (screen.height() - init_h) // 2,
        )

        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop F.R.I.D.A.Y. mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self._confirm_overlay  = None   # live ConfirmBanner, if one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by FridayLive
        self.get_plugin_settings = None # callable: () -> list[dict] settings schemas, set by FridayLive
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, set by FridayLive
        self.on_wake_manual    = None   # callable: () -> None — manual sleep/wake
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str scope
        self.ptt_hold          = None   # callable: (held: bool) -> None — windowed chord
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self.on_custom_wake_triggered = None  # callable: () -> None — unsleeps backend on voice wake
        self.on_continuous_screen_toggle = None  # callable: (enable: bool) -> bool
        self._muted            = False
        self._mic_mode         = "active"  # 'active' | 'standby' (wake-only) | 'muted' (hard off)
        self._current_file: str | None = None
        self._files: list[str] = []
        self._web_files_lock = threading.Lock()
        self._web_files: list[str] = []
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None

        central = QWidget()
        central.setStyleSheet(f"background: {Theme.OBSIDIAN};")
        self.setCentralWidget(central)

        _central_layout = QVBoxLayout(central)
        _central_layout.setContentsMargins(0, 0, 0, 0)
        _central_layout.setSpacing(0)
        self._shell_stack = QStackedWidget(central)
        _central_layout.addWidget(self._shell_stack)

        _native_shell = QWidget()
        _native_shell.setStyleSheet(f"background: {Theme.OBSIDIAN};")
        root = QVBoxLayout(_native_shell)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._header_banner = self._build_header()
        root.addWidget(self._header_banner)

        body = QHBoxLayout()
        body.setContentsMargins(6, 6, 6, 4)
        body.setSpacing(6)

        # Responsive 3-column command-centre proportions: 16% / 58% / 26%
        self._left_panel = self._build_left_panel()
        body.addWidget(self._left_panel, stretch=16)

        # Center column: HUD + resizable content panel via QSplitter
        self.hud = HudCanvas(face_path, _display)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_panel = self._build_content_panel()
        self._quiz_panel = self._build_quiz_panel()

        # Live camera container — replaces HUD when camera stream is active
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet("background: #000308;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(0, 0, 0, 0)
        _cam_v.setSpacing(0)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(8, 5, 8, 5)
        _cam_title = QLabel("◈  CAMERA FEED")
        _cam_title.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = QPushButton("✕  CLOSE")
        _cam_x.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        _cam_x.setCursor(Qt.CursorShape.PointingHandCursor)
        _cam_x.setStyleSheet(f"""
            QPushButton {{
                color: {C.TEXT_DIM}; background: transparent;
                border: none; padding: 2px 6px;
            }}
            QPushButton:hover {{ color: {C.PRI}; }}
        """)
        _cam_x.clicked.connect(self.stop_camera_stream)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)

        # Stack: 0 = animated HUD, 1 = live camera
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)

        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setStyleSheet(f"""
            QSplitter::handle {{
                background: {C.BORDER};
                height: 4px;
            }}
            QSplitter::handle:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        self._center_split.addWidget(self._hud_cam_stack)
        self._center_split.addWidget(self._content_panel)
        self._center_split.addWidget(self._quiz_panel)
        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)
        body.addWidget(self._center_split, stretch=58)

        self._right_panel = self._build_right_panel()
        body.addWidget(self._right_panel, stretch=26)

        root.addLayout(body, stretch=1)
        root.addWidget(self._build_footer())
        self._shell_stack.addWidget(_native_shell)

        # Embedded F.R.I.D.A.Y. WebGL2/Three.js dashboard (falls back cleanly to native HUD)
        self._is_background_launch = False
        self._friday_web = None
        try:
            from ui_friday_web import FridayWebView
            self._friday_web = FridayWebView(
                self._shell_stack,
                on_command=self._handle_friday_command,
                on_action=self._handle_friday_action,
                on_feedback=self._handle_friday_feedback,
                on_file_uploaded=self._handle_friday_file_uploaded,
                on_file_removed=self._handle_friday_file_removed,
                on_knowledge_list=self._list_friday_knowledge,
                on_knowledge_remove=self._remove_friday_knowledge,
                on_confirm=self._on_confirm_answered,
                get_status=self._get_friday_web_status,
                on_window_closed=self._on_friday_web_closed,
                on_window_failed=self._on_friday_web_failed,
            )
            try:
                from ui_cursor_overlay import init_click_reticle
                init_click_reticle()
            except Exception:
                pass
            self._shell_stack.addWidget(self._friday_web)
            self._shell_stack.setCurrentWidget(self._friday_web)
        except Exception as _fw_err:
            print(f"[FRIDAY UI] Falling back to native PyQt6 HUD: {_fw_err}")
            self._friday_web = None
            self._shell_stack.setCurrentWidget(_native_shell)

        # Quick-access drawer (floating overlay, built after central widget layout is done)
        self._quick_drawer = self._build_quick_drawer()
        self._update_autostart_btn(self._check_autostart())
        from memory.config_manager import get_brief_enabled as _gbe
        self._update_brief_btn(_gbe())

        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()

        # Metric update timer
        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        self._log_sig.connect(self._log.append_log)
        self._state_sig.connect(self._apply_state)
        if self._friday_web is not None:
            self._log_sig.connect(self._friday_web.push_log)
            self._state_sig.connect(self._friday_web.push_state)
        self._content_sig.connect(self._show_content)
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._hud_interval_sig.connect(self._apply_hud_interval)
        self._suggestions_sig.connect(self._apply_suggestions)
        self._metrics_insight_tick = 0
        self._cam_stop = threading.Event()

        # Camera preview overlay (child of central widget, positioned in resizeEvent)
        self._cam_preview = _CameraPreview(self.centralWidget())

        # Clipboard panel (child of central widget, bottom-center)
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        self._overlay: SetupOverlay | None = None
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._do_interrupt)
        sc_paste = QShortcut(QKeySequence("Ctrl+V"), self)
        sc_paste.activated.connect(self._paste_clipboard_image)

        # Subtle cinematic startup emblem sequence (skipped in reduced-effects mode)
        self._splash = None
        if not self._reduced_effects:
            self._splash = StartupSplash(self._assistant_name, self._owner_name, central)

        # System tray integration
        self._tray: QSystemTrayIcon | None = None
        self._init_system_tray()

    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — display camera preview overlay (main thread)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        rw = self._right_panel.width() if hasattr(self, "_right_panel") else _RIGHT_W
        self._cam_preview.setGeometry(
            cw.width() - rw - pw - 18,
            cw.height() - ph - 34,
            pw, ph,
        )

    # --- Live camera stream in HUD area ------------------------------------
    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self._hud_cam_stack.setCurrentIndex(1)
        else:
            self._hud_cam_stack.setCurrentIndex(0)
            self._cam_live_lbl.clear()

    def _on_cam_frame(self, data: bytes) -> None:
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
                )

    def start_camera_stream(self) -> None:
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()

    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                cfg = _j.loads((CONFIG_DIR / "api_keys.json").read_text())
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception:
                pass
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------
    @staticmethod
    def _build_friday_icon(out_path: Path) -> bool:
        """
        Render a F.R.I.D.A.Y. arc-reactor icon at 4× resolution and downsample
        for crisp results at all sizes. Saves a multi-res .ico to out_path.
        Returns True on success.
        """
        try:
            import math
            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter
        except ImportError:
            return False

        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)

        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # draw at 4× then downscale
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2

            # ── filled background circle ──────────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))

            # ── outer border ring ─────────────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)

            # ── mid decorative ring ───────────────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))

            # ── 6 radial spokes (hex bolt) ────────────────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)

            # ── 6 tick marks on outer ring ────────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],
                        fill=(*WHITE, 220),
                    )

            # ── inner glowing ring ────────────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))

            # ── bright glow soft blur applied before core ─────────────────
            # (draw a slightly larger cyan circle on a separate layer)
            glow_layer = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            gd = PIL.ImageDraw.Draw(glow_layer)
            Rc = int(R * 0.13)
            gd.ellipse([cx-Rc*2, cy-Rc*2, cx+Rc*2, cy+Rc*2],
                       fill=(*CYAN, 110))
            glow_layer = glow_layer.filter(PIL.ImageFilter.GaussianBlur(S // 14))
            img = PIL.Image.alpha_composite(img, glow_layer)
            d   = PIL.ImageDraw.Draw(img)

            # ── core dot ──────────────────────────────────────────────────
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))

            # ── downscale to target size ──────────────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)

        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],
            )
            return True
        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False

    @staticmethod
    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:
        """
        Create a Windows .lnk shortcut WITHOUT launching PowerShell or cmd.
        Tries win32com (pywin32) first; falls back to wscript.exe + VBScript.
        wscript.exe is a GUI-mode host — it never opens a console window.
        """
        # ── Option 1: pywin32 (pure Python COM, zero subprocess) ──────────
        try:
            from win32com.client import Dispatch   # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = args
            sc.WorkingDirectory = work_dir
            sc.Description      = "F.R.I.D.A.Y. AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return
        except ImportError:
            pass

        # ── Option 2: wscript.exe + VBScript (always available on Windows,
        #    GUI-mode executable — never opens a console window) ────────────
        safe_args = (args or "").replace('"', '""')
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = "{safe_args}"',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "F.R.I.D.A.Y. AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',
        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(vbs)
            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
            )
            proc.wait(timeout=10)
        finally:
            try:
                os.unlink(tmp)
            except Exception:
                pass

    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()

        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception:
                pass

            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception:
                pass

        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception:
                pass
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception:
                pass

        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"

    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()

        # Arc-reactor icon (.ico — also exported as .png for Linux/macOS)
        ico_path = Path(__file__).resolve().parent / "config" / "friday.ico"
        if not ico_path.exists():
            self._build_friday_icon(ico_path)

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / "FRIDAY.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                # Launch via smart live launcher (windowed by default; F11 toggles fullscreen)
                launcher = script.parent / "scripts" / "launch_friday_live.py"
                launch_target = launcher if launcher.exists() else script
                self._create_lnk_windows(lnk, target, f'"{launch_target}"',
                                         str(script.parent), icon_loc)

            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "Fridayapp"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)

                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "F.R.I.D.A.Y."
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>F.R.I.D.A.Y.</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.friday.assistant</string>\n'
                    '  <key>CFBundleName</key><string>F.R.I.D.A.Y.</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )

                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception:
                    pass  # icon is optional

            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / "Fridaydesktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=F.R.I.D.A.Y.\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self._log.append_log("SYS: Desktop shortcut created.")
        except Exception as e:
            self._log.append_log(f"ERR: Shortcut failed — {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        if self._overlay and self._overlay.isVisible():
            ow, oh = 460, 390
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._customize_overlay and self._customize_overlay.isVisible():
            ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
            self._customize_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        # Camera preview — bottom-right corner of the center/HUD area
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        rw = self._right_panel.width() if hasattr(self, "_right_panel") else _RIGHT_W
        self._cam_preview.setGeometry(
            cw.width() - rw - pw - 18,
            cw.height() - ph - 34,
            pw, ph,
        )
        # Startup splash keeps full central coverage while playing
        if getattr(self, "_splash", None) is not None and not self._splash._done:
            self._splash.setGeometry(cw.rect())
        # Clipboard panel — bottom-center
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()
        # Quick drawer — reposition if open
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()

    def _update_metrics(self):
        snap = _metrics.snapshot()

        # CPU
        cpu = snap["cpu"]
        self._bar_cpu.set_value(cpu, f"{cpu:.0f}%")

        # MEM
        mem = snap["mem"]
        self._bar_mem.set_value(mem, f"{mem:.0f}%")

        # NET
        net = snap["net"]
        if net < 1.0:
            net_str = f"{net*1024:.0f} KB/s"
        else:
            net_str = f"{net:.1f} MB/s"
        net_pct = min(100, net * 10)  # 10 MB/s = 100%
        self._bar_net.set_value(net_pct, net_str)

        # GPU
        gpu = snap["gpu"]
        if gpu >= 0:
            self._bar_gpu.set_value(gpu, f"{gpu:.0f}%")
        else:
            self._bar_gpu.set_value(0, "N/A")

        # TMP
        tmp = snap["tmp"]
        if tmp >= 0:
            tmp_pct = min(100, (tmp / 100) * 100)
            self._bar_tmp.set_value(tmp_pct, f"{tmp:.0f}°C")
        else:
            self._bar_tmp.set_value(0, "N/A")

        try:
            boot_t  = psutil.boot_time()
            elapsed = time.time() - boot_t
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            self._uptime_lbl.setText(f"UP  {h:02d}:{m:02d}")
        except Exception:
            self._uptime_lbl.setText("UP  --:--")

        self._metrics_insight_tick = (getattr(self, "_metrics_insight_tick", 0) + 1) % 5
        if self._metrics_insight_tick == 1 and hasattr(self, "_mon_card"):
            try:
                from actions.system_monitor import get_system_status
                ins = get_system_status()
                disk = (ins.get("disk") or {}).get("percent", "--")
                bp = ins.get("battery_percent")
                bat_s = f"{bp}% ({'AC' if ins.get('power_plugged') else 'BAT'})" if bp is not None else "AC"
                anoms = "; ".join(ins.get("anomalies") or []) or "Nominal"
                procs = ", ".join(p.get("name", "") for p in (ins.get("top_processes") or [])[:3])
                self._mon_card.setToolTip(
                    f"Health Score: {ins.get('health_score', '--')}/100  |  Disk: {disk}%  |  Power: {bat_s}\n"
                    f"Top CPU: {procs}\nStatus: {anoms}"
                )
            except Exception:
                pass

        try:
            proc_count = len(psutil.pids())
            self._proc_lbl.setText(f"PROC  {proc_count}")
        except Exception:
            self._proc_lbl.setText("PROC  --")


    def _build_header(self) -> QWidget:
        self._drawer_btn = QPushButton("⚙")
        self._drawer_btn.setFixedSize(28, 28)
        self._drawer_btn.setFont(_ui_font(12))
        self._drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drawer_btn.setToolTip("Settings & Controls")
        self._drawer_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(7, 17, 36, 200); color: {Theme.TEXT_MED};
                border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 5px;
            }}
            QPushButton:hover {{
                color: {Theme.TEXT_PRIMARY}; border-color: {Theme.ELECTRIC_RED};
                background: rgba(229, 9, 36, 50);
            }}
            QPushButton:checked {{
                color: {Theme.ELECTRIC_RED}; border-color: {Theme.ELECTRIC_RED};
                background: rgba(229, 9, 36, 70);
            }}
        """)
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._toggle_drawer)

        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(_mono_font(18, bold=True))
        self._clock_lbl.setStyleSheet(
            f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;"
        )
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)

        self._date_lbl = QLabel("")
        self._date_lbl.setFont(_ui_font(9, bold=True))
        self._date_lbl.setStyleSheet(
            f"color: {Theme.TEXT_MED}; background: transparent; border: none;"
        )
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)

        # Kept for compatibility with _apply_name_update()
        self._title_lbl = QLabel(self._assistant_name.upper())
        self._title_lbl.hide()
        self._sub_lbl = QLabel("Your Personal AI Assistant")
        self._sub_lbl.hide()

        hdr = HeaderBanner(
            owner_name=self._owner_name,
            assistant_name=self._assistant_name,
            settings_btn=self._drawer_btn,
            clock_lbl=self._clock_lbl,
            date_lbl=self._date_lbl,
        )
        hdr.set_reduced_effects(self._reduced_effects)
        return hdr

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a, %d %b %Y"))

    def _make_icon_badge(self, kind: str, color: str, size: int = 20) -> QWidget:
        class _MiniIcon(QWidget):
            def paintEvent(self_w, _):
                p = QPainter(self_w)
                if not p.isActive():
                    return
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                draw_vector_icon(p, kind, QRectF(self_w.rect()).adjusted(1, 1, -1, -1), qcol(color))
                p.end()
        w = _MiniIcon()
        w.setFixedSize(size, size)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        return w

    def _build_left_panel(self) -> QWidget:
        outer = QWidget()
        outer.setObjectName("LeftPanel")
        outer.setMinimumWidth(196)
        outer.setMaximumWidth(360)
        outer.setStyleSheet("QWidget#LeftPanel { background: transparent; }")
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        outer_lay.setSpacing(6)

        # Top System Monitor angular glass card
        mon_card = AngularCard(cut=11.0, bg_alpha=214, reduced_effects=self._reduced_effects)
        self._mon_card = mon_card
        lay = QVBoxLayout(mon_card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(5)

        hdr = SectionHeader("SYSTEM MONITOR")
        lay.addWidget(hdr)

        self._bar_cpu  = MetricBar("CPU",  Theme.CYAN,         icon_kind="cpu",  warn_threshold=True)
        self._bar_mem  = MetricBar("MEM",  Theme.SAFFRON,      icon_kind="mem",  warn_threshold=True)
        self._bar_net  = MetricBar("NET",  Theme.GREEN,        icon_kind="net")
        self._bar_gpu  = MetricBar("GPU",  Theme.PURPLE,       icon_kind="gpu")
        self._bar_tmp  = MetricBar("TEMP", Theme.ELECTRIC_RED, icon_kind="temp", warn_threshold=True)
        self._metric_bars = [self._bar_cpu, self._bar_mem, self._bar_net,
                             self._bar_gpu, self._bar_tmp]
        for bar in self._metric_bars:
            bar.set_reduced_effects(self._reduced_effects)
            lay.addWidget(bar)

        lay.addSpacing(2)

        # System Info panel (UP, PROC, OS)
        info_card = AngularCard(cut=7.0, bg_alpha=225, border_color=Theme.CRIMSON_MUTE,
                                reduced_effects=self._reduced_effects)
        self._info_card = info_card
        ip_lay = QVBoxLayout(info_card)
        ip_lay.setContentsMargins(10, 7, 10, 7)
        ip_lay.setSpacing(3)

        up_row = QHBoxLayout(); up_row.setSpacing(7)
        up_row.addWidget(self._make_icon_badge("clock", Theme.TEXT_MED, 16))
        self._uptime_lbl = QLabel("UP  --:--")
        self._uptime_lbl.setFont(_mono_font(9, bold=True))
        self._uptime_lbl.setStyleSheet(f"color: {Theme.GREEN}; background: transparent; border: none;")
        up_row.addWidget(self._uptime_lbl, 1)
        ip_lay.addLayout(up_row)

        proc_row = QHBoxLayout(); proc_row.setSpacing(7)
        proc_row.addSpacing(23)
        self._proc_lbl = QLabel("PROC  --")
        self._proc_lbl.setFont(_mono_font(9))
        self._proc_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;")
        proc_row.addWidget(self._proc_lbl, 1)
        ip_lay.addLayout(proc_row)

        os_row = QHBoxLayout(); os_row.setSpacing(7)
        os_row.addWidget(self._make_icon_badge("os", Theme.TEXT_PRIMARY, 16))
        os_name = {"Windows": "WIN", "Darwin": "macOS", "Linux": "LINUX"}.get(_OS, _OS.upper())
        os_lbl = QLabel(f"OS  {os_name}")
        os_lbl.setFont(_mono_font(9, bold=True))
        os_lbl.setStyleSheet(f"color: {Theme.GOLD}; background: transparent; border: none;")
        os_row.addWidget(os_lbl, 1)
        ip_lay.addLayout(os_row)

        lay.addWidget(info_card)

        # Rooftop Indian Spider-Man artwork tucked smoothly beneath hardware monitor
        self._hero_art = SidebarHeroWidget()
        lay.addWidget(self._hero_art, stretch=1)

        outer_lay.addWidget(mon_card, stretch=1)

        # Bottom three compact status cards (AI CORE, SECURITY, PROTOCOL)
        status_card = AngularCard(cut=10.0, bg_alpha=218, reduced_effects=self._reduced_effects)
        self._status_card = status_card
        sc_lay = QVBoxLayout(status_card)
        sc_lay.setContentsMargins(10, 7, 10, 7)
        sc_lay.setSpacing(4)

        for idx, (icon_kind, title, val, col) in enumerate([
            ("core",   "AI CORE",  "ACTIVE",       Theme.GREEN),
            ("shield", "SECURITY", "CLEARED",      Theme.CYAN),
            ("layers", "PROTOCOL", APP_PROTOCOL,   Theme.TEXT_PRIMARY),
        ]):
            row_w = QWidget()
            row_w.setStyleSheet("background: transparent;")
            cl = QHBoxLayout(row_w)
            cl.setContentsMargins(2, 4, 2, 4)
            cl.setSpacing(8)
            cl.addWidget(self._make_icon_badge(icon_kind, Theme.ELECTRIC_RED, 18))
            tl = QLabel(title)
            tl.setFont(heading_font(8, bold=True, letter_spacing=0.8))
            tl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;")
            vl = QLabel(val)
            vl.setFont(_mono_font(8, bold=True))
            vl.setStyleSheet(f"color: {col}; background: transparent; border: none;")
            vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cl.addWidget(tl)
            cl.addStretch()
            cl.addWidget(vl)
            sc_lay.addWidget(row_w)
            if idx < 2:
                div = QFrame()
                div.setFrameShape(QFrame.Shape.HLine)
                div.setFixedHeight(1)
                div.setStyleSheet(f"background: {Theme.CRIMSON_DARK}; border: none;")
                sc_lay.addWidget(div)

        outer_lay.addWidget(status_card, stretch=0)
        return outer

    def _build_right_panel(self) -> QWidget:
        outer = QWidget()
        outer.setObjectName("RightPanel")
        outer.setMinimumWidth(286)
        outer.setMaximumWidth(520)
        outer.setStyleSheet("QWidget#RightPanel { background: transparent; }")
        lay = QVBoxLayout(outer)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # ── Activity Log card (with spiderwebs + Mughal skyline silhouette) ─
        log_card = AngularCard(cut=11.0, bg_alpha=216, webs=True,
                               skyline_asset="log_skyline.png",
                               reduced_effects=self._reduced_effects)
        self._log_card = log_card
        log_lay = QVBoxLayout(log_card)
        log_lay.setContentsMargins(10, 8, 10, 10)
        log_lay.setSpacing(6)

        clear_btn = QPushButton("CLEAR")
        clear_btn.setFixedHeight(21)
        clear_btn.setFont(heading_font(7, bold=True, letter_spacing=1.0))
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.setToolTip("Clear activity log")
        clear_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(20, 8, 18, 220); color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON}; border-radius: 4px;
                padding: 0 10px;
            }}
            QPushButton:hover {{
                background: rgba(229, 9, 36, 75);
                border-color: {Theme.ELECTRIC_RED};
                color: {Theme.TEXT_PRIMARY};
            }}
        """)
        log_lay.addWidget(SectionHeader("ACTIVITY LOG", right_widget=clear_btn))

        self._log = LogWidget()
        clear_btn.clicked.connect(self._log.clear)
        log_lay.addWidget(self._log, stretch=1)
        if FeedbackBar is not None:
            self._feedback_bar = FeedbackBar()
            self._feedback_bar.feedback_triggered.connect(self._on_feedback_action)
            log_lay.addWidget(self._feedback_bar)
        lay.addWidget(log_card, stretch=1)

        # ── File Upload card ─────────────────────────────────────────────────
        up_card = AngularCard(cut=11.0, bg_alpha=214, reduced_effects=self._reduced_effects)
        self._up_card = up_card
        up_lay = QVBoxLayout(up_card)
        up_lay.setContentsMargins(10, 8, 10, 9)
        up_lay.setSpacing(5)

        up_lay.addWidget(SectionHeader("FILE UPLOAD"))
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        up_lay.addWidget(self._drop_zone)

        self._file_hint = QLabel("No file loaded — drop or click above to upload")
        self._file_hint.setFont(_ui_font(7))
        self._file_hint.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent; border: none;")
        self._file_hint.setWordWrap(True)
        self._file_hint.hide()  # shown cleanly once a file is selected
        up_lay.addWidget(self._file_hint)
        lay.addWidget(up_card, stretch=0)

        # ── Command Input card ───────────────────────────────────────────────
        cmd_card = AngularCard(cut=11.0, bg_alpha=216, reduced_effects=self._reduced_effects)
        self._cmd_card = cmd_card
        cmd_lay = QVBoxLayout(cmd_card)
        cmd_lay.setContentsMargins(10, 8, 10, 10)
        cmd_lay.setSpacing(8)

        cmd_lay.addWidget(SectionHeader("COMMAND INPUT"))
        # Predictive task suggestion chips (updated from TaskPredictor)
        self._sug_bar = QWidget()
        self._sug_bar.setStyleSheet("background: transparent;")
        self._sug_lay = QHBoxLayout(self._sug_bar)
        self._sug_lay.setContentsMargins(0, 0, 0, 0)
        self._sug_lay.setSpacing(5)
        self._sug_btns: list[QPushButton] = []
        for _idx in range(3):
            sb = QPushButton("")
            sb.setFixedHeight(22)
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.setFont(_ui_font(7, bold=True))
            sb.setStyleSheet(
                f"QPushButton {{ background: rgba(10,24,48,210); color: {Theme.CYAN}; "
                f"border: 1px solid {Theme.CYAN}; border-radius: 4px; padding: 0 7px; }}"
                f"QPushButton:hover {{ background: rgba(0,217,255,40); }}"
            )
            sb.clicked.connect(lambda _=False, b=sb: self._send_suggestion(b.toolTip() or b.text()))
            sb.hide()
            self._sug_lay.addWidget(sb)
            self._sug_btns.append(sb)
        self._sug_bar.hide()
        cmd_lay.addWidget(self._sug_bar)
        cmd_lay.addLayout(self._build_input_row())

        btn_row = QHBoxLayout()
        btn_row.setSpacing(7)

        self._interrupt_btn = QPushButton("■  INTERRUPT [ESC]")
        self._interrupt_btn.setFixedHeight(38)
        self._interrupt_btn.setFont(heading_font(8, bold=True, letter_spacing=0.6))
        self._interrupt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._interrupt_btn.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(88, 10, 24, 235), stop:1 rgba(42, 6, 14, 240));
                color: {Theme.TEXT_PRIMARY};
                border: 1.4px solid {Theme.ELECTRIC_RED};
                border-radius: 6px;
                padding: 0 6px;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(145, 16, 36, 245), stop:1 rgba(76, 10, 22, 245));
                border-color: #FF6E7A;
            }}
            QPushButton:pressed {{
                background: {Theme.CRIMSON};
            }}
            QPushButton:disabled {{
                color: {Theme.TEXT_DIM}; border-color: {Theme.BORDER_SOFT};
                background: rgba(14, 20, 34, 180);
            }}
        """)
        self._interrupt_btn.clicked.connect(self._do_interrupt)
        btn_row.addWidget(self._interrupt_btn, stretch=1)

        self._mute_btn = QPushButton("🎙  MIC ACTIVE")
        self._mute_btn.setFixedHeight(38)
        self._mute_btn.setFont(heading_font(8, bold=True, letter_spacing=0.6))
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        btn_row.addWidget(self._mute_btn, stretch=1)

        cmd_lay.addLayout(btn_row)
        lay.addWidget(cmd_card, stretch=0)

        return outer

    def _build_quick_drawer(self) -> QWidget:
        """Floating overlay panel shown when the ⚙ header button is toggled."""
        _BTN_STYLE_PRI = f"""
            QPushButton {{
                background: #00091a; color: {C.PRI};
                border: 1px solid {C.PRI_DIM}; border-radius: 3px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ background: {C.PRI_GHO}; border-color: {C.PRI}; }}
        """
        _BTN_STYLE_DIM = f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 3px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}
        """

        w = QWidget(self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.setStyleSheet(f"""
            QWidget#QuickDrawer {{
                background: {Theme.OBSIDIAN};
                border: 1.4px solid {Theme.CRIMSON};
                border-top: none;
                border-radius: 0 0 8px 8px;
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(5)

        hdr = QLabel("◈  CONTROLS")
        hdr.setFont(_ui_font(7, bold=True))
        hdr.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent; border: none; "
                          f"border-bottom: 1px solid {C.BORDER}; padding-bottom: 4px;")
        lay.addWidget(hdr)

        remote_btn = QPushButton("◉  REMOTE CONTROL")
        remote_btn.setFixedHeight(30)
        remote_btn.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        remote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        remote_btn.setStyleSheet(_BTN_STYLE_PRI)
        remote_btn.clicked.connect(self._open_remote)
        lay.addWidget(remote_btn)

        fs_btn = QPushButton("⛶  FULLSCREEN  [F11]")
        fs_btn.setFixedHeight(26)
        fs_btn.setFont(QFont("Courier New", 7))
        fs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fs_btn.setStyleSheet(_BTN_STYLE_DIM)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(fs_btn)

        sc_btn = QPushButton("⊞  CREATE DESKTOP SHORTCUT")
        sc_btn.setFixedHeight(26)
        sc_btn.setFont(QFont("Courier New", 7))
        sc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sc_btn.setStyleSheet(_BTN_STYLE_DIM)
        sc_btn.clicked.connect(self._create_desktop_shortcut)
        lay.addWidget(sc_btn)

        self._autostart_btn = QPushButton("◉  AUTO-START: OFF")
        self._autostart_btn.setFixedHeight(26)
        self._autostart_btn.setFont(QFont("Courier New", 7))
        self._autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._autostart_btn.clicked.connect(self._toggle_autostart)
        lay.addWidget(self._autostart_btn)

        cust_btn = QPushButton("⚙  CUSTOMISE ASSISTANT")
        cust_btn.setFixedHeight(26)
        cust_btn.setFont(QFont("Courier New", 7))
        cust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cust_btn.setStyleSheet(_BTN_STYLE_DIM)
        cust_btn.clicked.connect(self._open_customize)
        lay.addWidget(cust_btn)

        self._brief_btn = QPushButton()
        self._brief_btn.setFixedHeight(26)
        self._brief_btn.setFont(QFont("Courier New", 7))
        self._brief_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._brief_btn.clicked.connect(self._toggle_brief)
        lay.addWidget(self._brief_btn)

        # ── Wake word ──────────────────────────────────────────────────────────
        self._wake_btn = QPushButton()
        self._wake_btn.setFixedHeight(26)
        self._wake_btn.setFont(QFont("Courier New", 7))
        self._wake_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_btn.clicked.connect(self._toggle_wake_word)
        lay.addWidget(self._wake_btn)

        self._wake_sleep_btn = QPushButton()
        self._wake_sleep_btn.setFixedHeight(26)
        self._wake_sleep_btn.setFont(QFont("Courier New", 7))
        self._wake_sleep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_sleep_btn.clicked.connect(self._tap_wake_manual)
        lay.addWidget(self._wake_sleep_btn)
        # Neutral placeholder now; the real state (which may load the model to
        # check readiness) is resolved lazily the first time the drawer opens.
        self._wake_btn.setText("🎙  WAKE WORD")
        self._wake_btn.setStyleSheet(_BTN_STYLE_DIM)
        self._wake_sleep_btn.hide()

        self._ptt_btn = QPushButton()
        self._ptt_btn.setFixedHeight(26)
        self._ptt_btn.setFont(QFont("Courier New", 7))
        self._ptt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ptt_btn.clicked.connect(self._toggle_ptt)
        lay.addWidget(self._ptt_btn)

        self._refresh_talk_btns()

        self._hud_btn = QPushButton()
        self._hud_btn.setFixedHeight(26)
        self._hud_btn.setFont(QFont("Courier New", 7))
        self._hud_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hud_btn.clicked.connect(self._toggle_hud_style)
        lay.addWidget(self._hud_btn)
        self._refresh_hud_btn()

        self._effects_btn = QPushButton()
        self._effects_btn.setFixedHeight(26)
        self._effects_btn.setFont(QFont("Courier New", 7))
        self._effects_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._effects_btn.clicked.connect(self._toggle_reduced_effects)
        lay.addWidget(self._effects_btn)
        self._refresh_effects_btn()

        self._screen_watch_btn = QPushButton()
        self._screen_watch_btn.setFixedHeight(26)
        self._screen_watch_btn.setFont(QFont("Courier New", 7))
        self._screen_watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._screen_watch_btn.clicked.connect(self._toggle_continuous_screen)
        lay.addWidget(self._screen_watch_btn)
        self._refresh_screen_watch_btn()

        audio_btn = QPushButton("🎧  AUDIO DEVICES")
        audio_btn.setFixedHeight(26)
        audio_btn.setFont(QFont("Courier New", 7))
        audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        audio_btn.setStyleSheet(_BTN_STYLE_DIM)
        audio_btn.clicked.connect(self._open_audio_devices)
        lay.addWidget(audio_btn)

        mem_btn = QPushButton("🧠  MEMORY")
        mem_btn.setFixedHeight(26)
        mem_btn.setFont(QFont("Courier New", 7))
        mem_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mem_btn.setStyleSheet(_BTN_STYLE_DIM)
        mem_btn.clicked.connect(self._open_memory_panel)
        lay.addWidget(mem_btn)

        intel_btn = QPushButton("⚡  INTELLIGENCE & LEARNING")
        intel_btn.setFixedHeight(26)
        intel_btn.setFont(QFont("Courier New", 7))
        intel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        intel_btn.setStyleSheet(_BTN_STYLE_PRI)
        intel_btn.clicked.connect(self._open_intelligence_panel)
        lay.addWidget(intel_btn)

        ws_btn = QPushButton("🖥  WINDOWS SKILLS")
        ws_btn.setFixedHeight(26)
        ws_btn.setFont(QFont("Courier New", 7))
        ws_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ws_btn.setStyleSheet(_BTN_STYLE_PRI)
        ws_btn.clicked.connect(self._open_windows_skills_panel)
        lay.addWidget(ws_btn)

        wake_cfg_btn = QPushButton("🎙  LAUNCH & VOICE WAKE")
        wake_cfg_btn.setFixedHeight(26)
        wake_cfg_btn.setFont(QFont("Courier New", 7))
        wake_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        wake_cfg_btn.setStyleSheet(_BTN_STYLE_PRI)
        wake_cfg_btn.clicked.connect(self._open_launch_wake_panel)
        lay.addWidget(wake_cfg_btn)

        audio_btn = QPushButton("🎧  AUDIO SOURCES & REPLIES")
        audio_btn.setFixedHeight(26)
        audio_btn.setFont(QFont("Courier New", 7))
        audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        audio_btn.setStyleSheet(_BTN_STYLE_PRI)
        audio_btn.clicked.connect(self._open_audio_sources_panel)
        lay.addWidget(audio_btn)

        plugin_btn = QPushButton("🧩  PLUGINS")
        plugin_btn.setFixedHeight(26)
        plugin_btn.setFont(QFont("Courier New", 7))
        plugin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        plugin_btn.setStyleSheet(_BTN_STYLE_DIM)
        plugin_btn.clicked.connect(self._open_plugin_manager)
        lay.addWidget(plugin_btn)

        settings_btn = QPushButton("⚙  PLUGIN SETTINGS")
        settings_btn.setFixedHeight(26)
        settings_btn.setFont(QFont("Courier New", 7))
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.setStyleSheet(_BTN_STYLE_DIM)
        settings_btn.clicked.connect(self._open_plugin_settings)
        lay.addWidget(settings_btn)

        w.adjustSize()
        return w

    def _toggle_drawer(self, checked: bool):
        if checked:
            self._refresh_wake_btns()   # resolve wake state on open (lazy)
            self._refresh_screen_watch_btn()
            self._position_quick_drawer()
            try:
                from ui_animations import animate_panel_fade
                animate_panel_fade(self._quick_drawer, reduced_effects=bool(getattr(self, "_reduced_effects", False)))
            except Exception:
                self._quick_drawer.show()
                self._quick_drawer.raise_()
        else:
            self._quick_drawer.hide()

    def _position_quick_drawer(self):
        if not hasattr(self, '_quick_drawer'):
            return
        _W = 240
        self._quick_drawer.setFixedWidth(_W)
        self._quick_drawer.adjustSize()
        self._quick_drawer.setGeometry(16, 74, _W, self._quick_drawer.sizeHint().height())

    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command or question...")
        self._input.setFont(_ui_font(10))
        self._input.setFixedHeight(36)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY};
                border: 1.2px solid {Theme.CRIMSON_MUTE};
                border-radius: 6px; padding: 4px 11px;
                selection-background-color: {Theme.CRIMSON};
            }}
            QLineEdit:focus {{
                border: 1.5px solid {Theme.ELECTRIC_RED};
                background: {Theme.PANEL_INNER};
            }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input)

        send = QPushButton("➤")
        send.setFixedSize(40, 36)
        send.setFont(_ui_font(13, bold=True))
        send.setCursor(Qt.CursorShape.PointingHandCursor)
        send.setToolTip("Send command")
        send.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(120, 10, 28, 235), stop:1 rgba(54, 6, 16, 240));
                color: {Theme.TEXT_PRIMARY};
                border: 1.3px solid {Theme.ELECTRIC_RED};
                border-radius: 6px;
            }}
            QPushButton:hover {{
                background: {Theme.CRIMSON};
                border-color: #FF7882;
            }}
            QPushButton:pressed {{
                background: {Theme.ELECTRIC_RED};
                color: {Theme.OBSIDIAN};
            }}
        """)
        send.clicked.connect(self._send)
        row.addWidget(send)
        return row

    def _build_content_panel(self) -> QWidget:
        """
        Collapsible panel below the HUD — shows search results, news, briefings.
        Hidden by default; appears when show_content() is called.
        """
        w = QWidget()
        w.setObjectName("ContentPanel")
        w.setStyleSheet(f"""
            QWidget#ContentPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(5)

        # ── header row ───────────────────────────────────────────────────────
        hdr = QHBoxLayout(); hdr.setSpacing(6)

        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)

        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()

        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(QFont("Courier New", 7))
        self._content_ts_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._content_ts_lbl)

        dismiss = QPushButton("DISMISS  ✕")
        dismiss.setFont(QFont("Courier New", 7))
        dismiss.setFixedHeight(18)
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        dismiss.clicked.connect(w.hide)
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)

        # ── separator ─────────────────────────────────────────────────────────
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); lay.addWidget(sep)

        # ── text display ──────────────────────────────────────────────────────
        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(QFont("Courier New", 8))
        self._content_display.setMinimumHeight(60)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: {C.DARK};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 3px;
                padding: 6px 8px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG}; width: 6px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B}; border-radius: 3px; min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none;
            }}
        """)
        lay.addWidget(self._content_display)

        return w

    def _show_content(self, title: str, text: str):
        """Slot — runs on Qt main thread. Updates and shows the content panel."""
        import time as _time
        # The panel opens below the head, so the head looks down at it. It is a
        # tiny thing that answers "did that land?" before you read a word.
        self.hud.glance(0.0, -0.85, hold=1.3)
        self._content_title_lbl.setText(title.upper()[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 220, 120), 220])

    # ── document review ──────────────────────────────────────────────────────
    # Rendered as rich text into the content panel that already exists, rather
    # than into a panel of its own. A review is read, not clicked, so QTextEdit
    # gives scrolling, selection and copy for nothing, and the HUD gains no
    # widget it has to lay out. Severity decides colour and order here because
    # that is presentation; the plugin supplies no styling and knows no palette,
    # which is also what lets a re-theme repaint a review correctly.

    # Severity is marked by a symbol and a colour, not by a word. The findings
    # themselves are in the user's language, and "[SERIOUS]" sitting inside a
    # Turkish sentence is the kind of seam this project tries not to have —
    # while translating the tag would mean a table per language, which is worse.
    # A shape carries it in every language, and shape plus colour still reads
    # for someone who cannot separate red from amber. What the marks mean
    # arrives the way everything else does: F.R.I.D.A.Y. says it out loud.
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}

    @staticmethod
    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))

    def _show_review(self, title: str, summary: str, findings, unclear):
        """Slot — Qt main thread. Lays a document review into the content panel."""
        e = self._esc
        parts = [f'<div style="color:{C.TEXT}; font-family:Courier New;">']

        if summary:
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin-bottom:10px;">{e(summary)}</div>')

        for f in (findings or []):
            key, mark = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            colour = getattr(C, key)
            parts.append(f'<div style="margin-bottom:11px;">')
            parts.append(
                f'<span style="color:{colour}; font-weight:bold;">{mark}</span> '
                f'<span style="color:{C.WHITE}; font-weight:bold;">'
                f'{e(f.get("heading"))}</span>')
            if f.get("detail"):
                parts.append(f'<div style="margin-left:12px;">{e(f["detail"])}</div>')
            if f.get("quote"):
                # The document's own wording, visually separated from the
                # explanation so the two are never mistaken for each other.
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_DIM};'
                    f' border-left:1px solid {C.BORDER}; padding-left:7px;">'
                    f'&ldquo;{e(f["quote"])}&rdquo;</div>')
            if f.get("suggestion"):
                parts.append(
                    f'<div style="margin-left:12px; color:{C.PRI};">'
                    f'&rarr; {e(f["suggestion"])}</div>')
            parts.append('</div>')

        if unclear:
            parts.append(
                f'<div style="margin-top:6px; border-top:1px solid {C.BORDER};'
                f' padding-top:7px; color:{C.TEXT_MED};">'
                'The document does not settle:</div>')
            for u in unclear:
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_MED};">'
                    f'&middot; {e(u)}</div>')
        parts.append('</div>')

        import time as _time
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Left as written, not upper-cased. The other content-panel titles are
        # the app's own English labels, but this one is the document's name in
        # the user's language, and str.upper() applies English casing rules to
        # it: Turkish "Sözleşmesi" comes back "SÖZLEŞMESI", having lost the
        # dotted capital İ. Python has no locale-aware upper to reach for, and
        # imposing one language's rules on all of them is the bug, not the fix.
        self._content_title_lbl.setText((title or "Document")[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setHtml("".join(parts))
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start)
        first_show = not self._content_panel.isVisible()
        self._content_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 260, 120), 260, 0])

    # ── quiz panel ───────────────────────────────────────────────────────────
    # An interactive twin of the content panel. The plugin only ever hands over
    # questions; everything about asking, marking and reporting happens here,
    # and the finished result is pushed back into the conversation the same way
    # a dropped file is — as a message F.R.I.D.A.Y. reads and responds to. That keeps
    # the tool call short (it returns the moment the board is up) and leaves the
    # talking to the assistant, in the user's own language.

    def _quiz_btn(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFont(QFont("Courier New", 8))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(24)
        edge = C.BORDER_B if primary else C.BORDER
        col = C.PRI if primary else C.TEXT_MED
        b.setStyleSheet(f"""
            QPushButton {{
                background: {C.PANEL2}; color: {col};
                border: 1px solid {edge}; border-radius: 2px;
                padding: 3px 9px; text-align: left;
            }}
            QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI_DIM}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
        """)
        return b

    def _build_quiz_panel(self) -> QWidget:
        w = QWidget()
        w.setObjectName("QuizPanel")
        w.setStyleSheet(f"""
            QWidget#QuizPanel {{
                background: {C.PANEL};
                border-top: 1px solid {C.BORDER_B};
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 7, 12, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout(); hdr.setSpacing(6)
        dot = QLabel("◈")
        dot.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        dot.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        hdr.addWidget(dot)

        self._quiz_title_lbl = QLabel("QUIZ")
        self._quiz_title_lbl.setFont(QFont("Courier New", 8, QFont.Weight.Bold))
        self._quiz_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;")
        hdr.addWidget(self._quiz_title_lbl)
        hdr.addStretch()

        self._quiz_count_lbl = QLabel("")
        self._quiz_count_lbl.setFont(QFont("Courier New", 7))
        self._quiz_count_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        hdr.addWidget(self._quiz_count_lbl)

        quit_btn = QPushButton("DISMISS  ✕")
        quit_btn.setFont(QFont("Courier New", 7))
        quit_btn.setFixedHeight(18)
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 2px; padding: 0 5px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}
        """)
        quit_btn.clicked.connect(self._hide_quiz)
        hdr.addWidget(quit_btn)
        lay.addLayout(hdr)

        rule = QFrame(); rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {C.BORDER};")
        lay.addWidget(rule)

        self._quiz_q_lbl = QLabel("")
        self._quiz_q_lbl.setWordWrap(True)
        self._quiz_q_lbl.setFont(QFont("Courier New", 9))
        self._quiz_q_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(self._quiz_q_lbl)

        self._quiz_answers = QWidget()
        self._quiz_answers.setStyleSheet("background: transparent;")
        self._quiz_answers_lay = QVBoxLayout(self._quiz_answers)
        self._quiz_answers_lay.setContentsMargins(0, 2, 0, 0)
        self._quiz_answers_lay.setSpacing(4)
        lay.addWidget(self._quiz_answers)

        self._quiz_note_lbl = QLabel("")
        self._quiz_note_lbl.setWordWrap(True)
        self._quiz_note_lbl.setFont(QFont("Courier New", 8))
        self._quiz_note_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._quiz_note_lbl.hide()
        lay.addWidget(self._quiz_note_lbl)

        foot = QHBoxLayout()
        foot.addStretch()
        self._quiz_next_btn = self._quiz_btn("NEXT  →", primary=True)
        self._quiz_next_btn.setFixedWidth(110)
        self._quiz_next_btn.clicked.connect(self._quiz_next)
        self._quiz_next_btn.hide()
        foot.addWidget(self._quiz_next_btn)
        lay.addLayout(foot)

        self._quiz = None
        return w

    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot — Qt main thread. Puts a fresh quiz on the board."""
        if not questions:
            return
        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,
        }
        self._quiz_title_lbl.setText((topic or "quiz").upper()[:48])
        self.hud.glance(0.0, -0.85, hold=1.3)
        first_show = not self._quiz_panel.isVisible()
        self._quiz_panel.show()
        if first_show:
            total = self._center_split.height()
            self._center_split.setSizes([max(total - 250, 120), 0, 250])
        self._quiz_render()

    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()

    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()

    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"{n} / {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()

        opts = q.get("options") or []
        if opts:
            for text in opts:
                b = self._quiz_btn("   " + text)
                b.clicked.connect(lambda _=False, t=text: self._quiz_submit(t))
                self._quiz_answers_lay.addWidget(b)
        else:
            row = QWidget(); row.setStyleSheet("background: transparent;")
            h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
            field = QLineEdit()
            field.setFont(QFont("Courier New", 9))
            field.setPlaceholderText("your answer")
            field.setStyleSheet(f"""
                QLineEdit {{
                    background: {C.PANEL2}; color: {C.WHITE};
                    border: 1px solid {C.BORDER}; border-radius: 2px; padding: 4px 7px;
                }}
                QLineEdit:focus {{ border-color: {C.PRI_DIM}; }}
            """)
            send = self._quiz_btn("ANSWER", primary=True)
            send.setFixedWidth(90)
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            send.clicked.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(send)
            self._quiz_answers_lay.addWidget(row)
            field.setFocus()

    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return
        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)
            except Exception:
                verdict = None
        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,
        })

        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)

        if verdict is True:
            mark, colour = "✓  correct", C.GREEN
        elif verdict is False:
            mark, colour = "✕  " + str(q.get("answer", "")), C.RED
        else:
            # Open answers and near-miss gap-fills are F.R.I.D.A.Y.'s to judge. Saying
            # so is honest; marking it wrong here would be a guess.
            mark, colour = "…  noted — I'll go over this one with you", C.ACC2
        note = q.get("note") or ""
        self._quiz_note_lbl.setText(mark + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()

        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("FINISH  →" if last else "NEXT  →")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()

    def _quiz_next(self):
        if self._quiz is None:
            return
        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()
        else:
            self._quiz["i"] += 1
            self._quiz_render()

    def _quiz_finish(self):
        if self._quiz is None:
            return
        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None

        self._log.append_log(f"QUIZ: {topic or 'quiz'} — {right}/{total} correct")

        # Hand it back to F.R.I.D.A.Y. as a message, not as a tool return: the tool
        # call ended minutes ago. This is the same channel a dropped file uses.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]
        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")
            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")
        lines.append(
            "Mark every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")
        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _build_footer(self) -> QWidget:
        w = FooterBanner()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 2, 16, 0)

        def _fl(txt, color=Theme.TEXT_MED, bold=False):
            l = QLabel(txt)
            l.setFont(_ui_font(8, bold=bold))
            l.setStyleSheet(f"color: {color}; background: transparent; border: none;")
            return l

        lay.addWidget(_fl("[F4] Mute    [F11] Fullscreen    [ESC] Interrupt", Theme.TEXT_MED))
        lay.addStretch()
        owner_l = _fl(self._owner_name, Theme.TEXT_PRIMARY, bold=True)
        owner_l.setFont(heading_font(7, bold=True, letter_spacing=1.1))
        lay.addWidget(owner_l)
        return w

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size = _fmt_size(p.stat().st_size)
        files = self._drop_zone.current_files()
        extra = f" (+{len(files) - 1} more)" if len(files) > 1 else ""
        self._file_hint.setText(f"{icon}  {p.name}{extra}  •  {size}  •  Tell {self._assistant_name} what to do with it")
        self._file_hint.show()
        self._log.append_log(f"FILE: {p.name}{extra} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")

    # ── Auto-start ──────────────────────────────────────────────────────────────

    def _check_autostart(self) -> bool:
        """Returns True if auto-start is currently registered on this OS."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
                try:
                    winreg.QueryValueEx(key, "FRIDAY_AI")
                    return True
                except FileNotFoundError:
                    return False
                finally:
                    winreg.CloseKey(key)
            elif _OS == "Darwin":
                return (Path.home() / "Library" / "LaunchAgents"
                        / "com.friday.assistant.plist").exists()
            else:
                return (Path.home() / ".config" / "autostart" / "friday.desktop").exists()
        except Exception:
            return False

    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(Path(__file__).resolve().parent / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                if currently_on:
                    winreg.DeleteValue(reg, "FRIDAY_AI")
                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, "FRIDAY_AI", 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')
                winreg.CloseKey(reg)
            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / "com.friday.assistant.plist"
                if currently_on:
                    plist.unlink(missing_ok=True)
                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        '  <key>Label</key><string>com.friday.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'
                    )
            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / "friday.desktop"
                if currently_on:
                    desk.unlink(missing_ok=True)
                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"
                    )
            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self._log.append_log(
                f"SYS: Auto-start {'enabled' if enabled else 'disabled'}.")
        except Exception as e:
            self._log.append_log(f"ERR: Auto-start failed — {e}")

    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return
        if enabled:
            self._autostart_btn.setText("◉  AUTO-START: ON")
            self._autostart_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #041d12; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ background: #072b1c; }}
            """)
        else:
            self._autostart_btn.setText("◉  AUTO-START: OFF")
            self._autostart_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_MED};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ color: {C.PRI}; border: 1px solid {C.BORDER_B}; }}
            """)

    def _toggle_brief(self):
        from memory.config_manager import get_brief_enabled, save_brief_enabled
        new_val = not get_brief_enabled()
        save_brief_enabled(new_val)
        self._update_brief_btn(new_val)
        self._log_sig.emit(f"SYS: Startup greeting {'enabled' if new_val else 'disabled'} for the next launch.")

    # ── Wake word settings ───────────────────────────────────────────────────

    def _wake_state(self) -> dict:
        """Combined state for the two wake-word buttons. Readiness is a cheap,
        deterministic on-disk check now (see core.wake_word.is_ready), so there
        is nothing to cache — the button never flickers to a stale value."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}
            except Exception:
                pass
        # Before FridayLive has wired its callback (drawer built at startup).
        ready, enabled = False, False
        try:
            from core.wake_word import is_ready
            from memory.config_manager import get_wake_word_enabled
            ready, enabled = is_ready(), get_wake_word_enabled()
        except Exception:
            pass
        return {"ready": ready, "enabled": enabled, "awake": True}

    def _refresh_wake_btns(self):
        if not hasattr(self, '_wake_btn'):
            return
        st = self._wake_state()
        _on = f"""
            QPushButton {{ background: #001a08; color: {C.GREEN};
                border: 1px solid {C.GREEN_D}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ background: #002010; }}"""
        _off = f"""
            QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}"""
        self._wake_btn.setEnabled(True)
        if not st["ready"]:
            self._wake_btn.setText("⬇  WAKE WORD: DOWNLOAD")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()
        elif st["enabled"]:
            self._wake_btn.setText("🎙  WAKE WORD: ON")
            self._wake_btn.setStyleSheet(_on)
            self._wake_sleep_btn.show()
            self._wake_sleep_btn.setText("😴  SLEEP NOW" if st["awake"] else "👂  WAKE NOW")
            self._wake_sleep_btn.setStyleSheet(_off)
        else:
            self._wake_btn.setText("🎙  WAKE WORD: OFF")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()

    def _refresh_talk_btns(self):
        """Repaint the push-to-talk row from the saved setting."""
        if not hasattr(self, "_ptt_btn"):
            return
        from core.hotkey import chord_label
        from memory.config_manager import get_push_to_talk_enabled
        _on = f"""
            QPushButton {{ background: #001a08; color: {C.GREEN};
                border: 1px solid {C.GREEN_D}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ background: #002010; }}"""
        _off = f"""
            QPushButton {{ background: transparent; color: {C.TEXT_DIM};
                border: 1px solid {C.BORDER}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}"""

        ptt = get_push_to_talk_enabled()
        self._ptt_btn.setText(f"🎚  PUSH-TO-TALK: {chord_label()}" if ptt
                              else "🎚  PUSH-TO-TALK: OFF")
        self._ptt_btn.setStyleSheet(_on if ptt else _off)
        self._ptt_btn.setToolTip(
            "Microphone stays closed until you hold the key — nothing is sent "
            "while you are not holding it." if ptt
            else "Hold a key to talk instead of streaming the mic continuously.")


    def _refresh_hud_btn(self):
        from memory.config_manager import get_hud_style
        face = get_hud_style() == "face"
        # Neither state is "off", so both read as active — this is a choice
        # between two things, not a switch with a disabled side.
        style = f"""
            QPushButton {{ background: {C.PANEL2}; color: {C.PRI};
                border: 1px solid {C.BORDER_A}; border-radius: 3px;
                text-align: left; padding: 0 8px; }}
            QPushButton:hover {{ color: {C.WHITE}; border: 1px solid {C.BORDER_B}; }}"""
        self._hud_btn.setText("🧑  HUD: ANIMATED FACE" if face
                              else "◉  HUD: REACTOR CORE")
        self._hud_btn.setStyleSheet(style)
        self._hud_btn.setToolTip(
            "An animated head that speaks your words and shows what F.R.I.D.A.Y. is "
            "doing. Tap to switch to the reactor core."
            if face else
            "A reactor core that turns with the state and moves with your voice. "
            "Tap to switch to the animated head.")

    def _toggle_hud_style(self):
        """Swap the centrepiece. Both objects stay in memory, so the change is
        instant and switching back costs nothing."""
        from memory.config_manager import get_hud_style, save_hud_style
        want = "core" if get_hud_style() == "face" else "face"
        save_hud_style(want)
        try:
            self.hud.hud_style = want
            self.hud.update()
        except Exception:
            pass
        self._refresh_hud_btn()
        self._log.append_log(
            "SYS: HUD switched to the animated face." if want == "face"
            else "SYS: HUD switched to the reactor core.")

    def _refresh_effects_btn(self):
        if not hasattr(self, "_effects_btn"):
            return
        on = bool(getattr(self, "_reduced_effects", False))
        self._effects_btn.setText(f"✨  EFFECTS: {'REDUCED' if on else 'FULL'}")
        self._effects_btn.setToolTip(
            "Reduced effects lowers glow and animation overhead for lower-end hardware."
        )
        col = Theme.GOLD if on else Theme.GREEN
        self._effects_btn.setStyleSheet(f"""
            QPushButton {{
                background: #040d1e; color: {col};
                border: 1px solid {col}; border-radius: 3px;
                text-align: left; padding: 0 8px;
            }}
            QPushButton:hover {{ background: #0b1830; }}
        """)

    def _toggle_reduced_effects(self):
        from memory.config_manager import save_reduced_effects
        on = not bool(getattr(self, "_reduced_effects", False))
        self._reduced_effects = on
        save_reduced_effects(on)
        self.hud.set_reduced_effects(on)
        if hasattr(self, "_header_banner"):
            self._header_banner.set_reduced_effects(on)
        for card_name in ("_mon_card", "_info_card", "_status_card",
                          "_log_card", "_up_card", "_cmd_card"):
            c = getattr(self, card_name, None)
            if c is not None and hasattr(c, "set_reduced_effects"):
                c.set_reduced_effects(on)
        for bar in getattr(self, "_metric_bars", []):
            bar.set_reduced_effects(on)
        self._refresh_effects_btn()
        self._log.append_log(f"SYS: Visual effects set to {'reduced' if on else 'full'}.")

    def _refresh_screen_watch_btn(self):
        try:
            from memory.config_manager import get_continuous_screen_allowed
            on = bool(get_continuous_screen_allowed())
        except Exception:
            on = False
        if hasattr(self, "_screen_watch_btn"):
            self._screen_watch_btn.setText(f"👁  SCREEN VIEW: {'ON' if on else 'OFF'}")
            self._screen_watch_btn.setToolTip(
                "Master permission for continuous screen vision (sensitive windows auto-shielded)."
            )
            col = Theme.CYAN if on else Theme.TEXT_MED
            self._screen_watch_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {'#051d2e' if on else 'transparent'}; color: {col};
                    border: 1px solid {col if on else C.BORDER}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ background: #0b1830; border-color: {Theme.CYAN}; }}
            """)
        act = getattr(self, "_tray_act_screen_watch", None)
        if act is not None:
            act.setText("Screen Vision: ON (Revoke)" if on else "Screen Vision: OFF (Allow)")

    def _toggle_continuous_screen(self):
        from memory.config_manager import (
            get_continuous_screen_allowed,
            save_continuous_screen_allowed,
        )
        want = not get_continuous_screen_allowed()
        save_continuous_screen_allowed(want)
        if self.on_continuous_screen_toggle:
            try:
                self.on_continuous_screen_toggle(want)
            except Exception as e:
                self._log.append_log(f"ERR: Screen vision toggle failed — {e}")
        self._refresh_screen_watch_btn()
        self._log.append_log(
            "SYS: Continuous screen vision ALLOWED by Master (sensitive windows auto-shielded)."
            if want else "SYS: Continuous screen vision STOPPED by Master."
        )

    def _toggle_ptt(self):
        from memory.config_manager import (get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)
        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)
            except Exception as e:
                self._log.append_log(f"ERR: Push-to-talk failed — {e}")
                save_push_to_talk_enabled(False)
                want = False
        self._apply_ptt_shortcut(want and scope != "global")
        self._refresh_talk_btns()

    def _apply_ptt_shortcut(self, needed: bool):
        """Bind the chord inside the window when no global hook is available.

        On macOS and Linux there is no dependency-free way to read global key
        state, so the chord is at least live whenever this window has focus.
        Qt gives no key-release for a QShortcut, so a press latches the mic open
        and a short timer closes it; held down, auto-repeat keeps pushing that
        timer out, which behaves like holding a key.
        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence

        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None
            self._ptt_hold(False)
            return
        if getattr(self, "_ptt_sc", None) is not None:
            return

        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))

        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()

        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)

    def _ptt_hold(self, held: bool):
        """Report a windowed press/release to whoever owns the microphone."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))
            except Exception:
                pass

    def _toggle_wake_word(self):
        st = self._wake_state()
        if not st["ready"]:
            # First time: download openwakeword + model in a worker thread.
            self._wake_btn.setText("⬇  DOWNLOADING… (one-time)")
            self._wake_btn.setEnabled(False)
            def _work():
                try:
                    from core.wake_word import install_and_download
                    ok, msg = install_and_download(
                        logger=lambda m: self._log_sig.emit(f"SYS: {m}"))
                except Exception as e:
                    ok, msg = False, str(e)
                if ok and self.on_wake_toggle:
                    try:
                        self.on_wake_toggle(True)   # auto-enable after a successful download
                    except Exception:
                        pass
                self._wake_dl_sig.emit(ok, msg)
            threading.Thread(target=_work, daemon=True).start()
            return
        # Already downloaded → just flip enabled/disabled through FridayLive.
        if self.on_wake_toggle:
            try:
                self.on_wake_toggle(not st["enabled"])
            except Exception:
                pass
        self._refresh_wake_btns()

    def _on_wake_install_done(self, ok: bool, msg: str):
        self._log_sig.emit(f"SYS: {'Wake word ready.' if ok else 'Wake word setup failed: ' + msg}")
        self._refresh_wake_btns()

    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()
            except Exception:
                pass
        self._refresh_wake_btns()

    def _update_brief_btn(self, enabled: bool):
        if not hasattr(self, '_brief_btn'):
            return
        if enabled:
            self._brief_btn.setText("☀  STARTUP GREETING: ON")
            self._brief_btn.setStyleSheet(f"""
                QPushButton {{
                    background: #001a08; color: {C.GREEN};
                    border: 1px solid {C.GREEN_D}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ background: #002010; }}
            """)
        else:
            self._brief_btn.setText("☀  STARTUP GREETING: OFF")
            self._brief_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {C.TEXT_DIM};
                    border: 1px solid {C.BORDER}; border-radius: 3px;
                    text-align: left; padding: 0 8px;
                }}
                QPushButton:hover {{ color: {C.TEXT}; border: 1px solid {C.BORDER_B}; }}
            """)

    # ── Customization ────────────────────────────────────────────────────────────

    def _open_customize(self):
        cfg = _read_full_config()
        if self._customize_overlay:
            self._customize_overlay.hide()
        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", "F.R.I.D.A.Y.") or "F.R.I.D.A.Y.",
            cfg.get("user_name", ""),
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            cfg.get("voice_name", ""),
            parent=cw,
        )
        ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
        oh = min(oh, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        try:
            from ui_animations import animate_overlay_in
            animate_overlay_in(ov, reduced_effects=bool(getattr(self, "_reduced_effects", False)))
        except Exception:
            ov.show()
        self._customize_overlay = ov

    def _preview_ui_color(self, hex_color: str):
        """Live preview — paints the whole interface the new colour (does NOT write to config)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = ""):
        """Update all name/theme-dependent UI elements and persist to config."""
        self._assistant_name = name.strip() or "F.R.I.D.A.Y."
        display = self._assistant_name.upper()
        self.setWindowTitle(f"{display} — {self._owner_name}")
        self._title_lbl.setText(display)
        if hasattr(self, "_header_banner") and hasattr(self._header_banner, "set_assistant_name"):
            self._header_banner.set_assistant_name(display)
        self._sub_lbl.setText("Your Personal AI Assistant")
        self._log._ai_name_lc = self._assistant_name.lower()
        self.hud._assistant_name = display

        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Live-paint the whole interface (panels, buttons, borders, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True

        try:
            from memory.config_manager import _patch_config
            fields = {
                "assistant_name": self._assistant_name,
                "user_name": user_name.strip(),
            }
            if ui_color:
                fields["ui_color"] = ui_color.strip().lower()
            _patch_config(**fields)
            self._log.append_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.append_log(f"ERR: Config save failed — {e}")

        if voice_changed and self.on_voice_change:
            self.on_voice_change()

    def _centre_overlay(self, ov) -> None:
        """Place a floating overlay in the middle of the HUD and animate it in."""
        cw = self.centralWidget()
        ov.adjustSize()
        ov.setGeometry(
            max(0, (cw.width()  - ov.width())  // 2),
            max(0, (cw.height() - ov.height()) // 2),
            ov.width(), ov.height(),
        )
        try:
            from ui_animations import animate_overlay_in
            animate_overlay_in(ov, reduced_effects=bool(getattr(self, "_reduced_effects", False)))
        except Exception:
            ov.show()
            ov.raise_()

    # ── Audio devices ────────────────────────────────────────────────────────

    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        self._centre_overlay(ov)
        self._audio_overlay = ov            # keep a reference so it isn't GC'd

    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Memory panel ─────────────────────────────────────────────────────────

    def _open_memory_panel(self):
        ov = MemoryOverlay(parent=self.centralWidget())
        self._centre_overlay(ov)
        self._memory_overlay = ov

    def _open_intelligence_panel(self):
        self._quick_drawer.hide()
        self._drawer_btn.setChecked(False)
        if IntelligenceOverlay is None:
            self._log.append_log("ERR: Intelligence dashboard module unavailable.")
            return
        try:
            from intelligence.engine import get_intelligence
            intel = get_intelligence()
        except Exception as e:
            self._log.append_log(f"ERR: Intelligence engine init failed — {e}")
            return
        ov = IntelligenceOverlay(intel, on_log=self._log.append_log, parent=self.centralWidget())
        self._centre_overlay(ov)
        self._intelligence_overlay = ov

    def _open_windows_skills_panel(self):
        self._quick_drawer.hide()
        self._drawer_btn.setChecked(False)
        if WindowsSkillsOverlay is None:
            self._log.append_log("ERR: Windows Skills dashboard module unavailable.")
            return
        try:
            from windows_skills.orchestrator import get_windows_skills
            ws = get_windows_skills()
        except Exception as e:
            self._log.append_log(f"ERR: Windows Skills init failed — {e}")
            return
        ov = WindowsSkillsOverlay(ws, on_log=self._log.append_log, parent=self.centralWidget())
        self._centre_overlay(ov)
        self._windows_skills_overlay = ov

    def _open_launch_wake_panel(self):
        self._quick_drawer.hide()
        self._drawer_btn.setChecked(False)
        if LaunchWakeOverlay is None:
            self._log.append_log("ERR: Launch & Voice Wake settings module unavailable.")
            return
        prev_ov = getattr(self, "_launch_wake_overlay", None)
        if prev_ov is not None:
            try:
                prev_ov._close()
            except Exception:
                pass
        ov = LaunchWakeOverlay(
            config_path=API_FILE,
            assistant_name=self._assistant_name,
            wake_engine=self._wake_engine,
            on_log=self._log.append_log,
            parent=self.centralWidget(),
        )
        ov.config_applied.connect(self._on_launch_wake_applied)
        self._centre_overlay(ov)
        self._launch_wake_overlay = ov

    def _on_launch_wake_applied(self, cfg: dict):
        mic_changed = bool(cfg.get("_mic_changed", False))
        clean_cfg = {k: v for k, v in dict(cfg).items() if not str(k).startswith("_")}
        self._launch_wake_cfg = clean_cfg
        self._update_tray_tooltip()
        if mic_changed and self.on_audio_device_change:
            try:
                self.on_audio_device_change()
            except Exception:
                pass

    def _init_system_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        ico_path = CONFIG_DIR / "friday.ico"
        icon = QIcon(str(ico_path)) if ico_path.is_file() else self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        menu.setStyleSheet(f"""
            QMenu {{ background: {Theme.OBSIDIAN}; color: {Theme.TEXT_PRIMARY};
                     border: 1px solid {Theme.CRIMSON}; padding: 4px; }}
            QMenu::item {{ padding: 6px 18px; }}
            QMenu::item:selected {{ background: rgba(229, 9, 36, 95); }}
        """)
        act_open = QAction("Open Full Screen", menu)
        act_open.triggered.connect(self.activate_fullscreen)
        menu.addAction(act_open)

        self._tray_act_pause = QAction("Pause Voice Wake", menu)
        self._tray_act_pause.triggered.connect(self._toggle_tray_wake_pause)
        menu.addAction(self._tray_act_pause)

        act_mute = QAction("Mute Microphone [F4]", menu)
        act_mute.triggered.connect(self._toggle_mute)
        menu.addAction(act_mute)

        self._tray_act_screen_watch = QAction("Screen Vision: OFF (Allow)", menu)
        self._tray_act_screen_watch.triggered.connect(self._toggle_continuous_screen)
        menu.addAction(self._tray_act_screen_watch)
        self._refresh_screen_watch_btn()

        act_set = QAction("Settings — Launch & Voice Wake", menu)
        act_set.triggered.connect(lambda: (self._raise_host_for_overlay(), self._open_launch_wake_panel()))
        menu.addAction(act_set)

        act_audio = QAction("Audio Sources & Replies", menu)
        act_audio.triggered.connect(lambda: (self._raise_host_for_overlay(), self._open_audio_sources_panel()))
        menu.addAction(act_audio)

        act_stop_all = QAction("Stop All Listening", menu)
        act_stop_all.triggered.connect(self._stop_all_listening)
        menu.addAction(act_stop_all)

        menu.addSeparator()
        act_quit = QAction("Quit Completely", menu)
        act_quit.triggered.connect(self.quit_completely)
        menu.addAction(act_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._update_tray_tooltip()

    def _update_tray_tooltip(self):
        if self._tray is None:
            return
        w_st = self._wake_engine.status if self._wake_engine else "Wake off"
        m_st = "Muted" if self._muted else w_st
        self._tray.setToolTip(f"{self._assistant_name} — {m_st}")

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if getattr(self, "_friday_web", None) is not None and self._ready:
                self._friday_web.launch_window(fullscreen=False)
            else:
                self.activate_fullscreen()

    def _toggle_tray_wake_pause(self):
        if self._wake_engine is None:
            return
        paused = not self._wake_engine._paused
        self._wake_engine.set_paused(paused)
        self._tray_act_pause.setText("Resume Voice Wake" if paused else "Pause Voice Wake")
        self._update_tray_tooltip()

    def _open_audio_sources_panel(self):
        self._quick_drawer.hide()
        self._drawer_btn.setChecked(False)
        if self._audio_overlay is not None:
            self._centre_overlay(self._audio_overlay)
            return
        try:
            from ui_audio_intelligence import AudioSourcesOverlay
            ov = AudioSourcesOverlay(
                engine=self._audio_intel,
                on_log=self._log.append_log,
                parent=self.centralWidget(),
            )
            self._centre_overlay(ov)
            self._audio_overlay = ov
        except Exception as e:
            self._log.append_log(f"ERR: Audio Sources panel unavailable: {e}")

    def _on_audio_caption_ui(self, seg):
        if self._audio_overlay is not None and self._audio_overlay.isVisible():
            self._audio_overlay.append_caption(seg)
        try:
            from core.audio_intelligence import AudioStreamSource
            if getattr(seg, "is_final", False) and getattr(seg, "source", None) != AudioStreamSource.USER_MIC:
                from core.meet_interview_host import get_meet_interview_host
                mh = get_meet_interview_host()
                if mh.active:
                    txt = seg.effective_text
                    if "?" in txt or len(txt.split()) >= 3:
                        threading.Thread(target=mh.handle_participant_utterance, args=(txt,), daemon=True).start()
        except Exception:
            pass

    def _on_audio_suggestion_ui(self, sug):
        if self._audio_overlay is not None and self._audio_overlay.isVisible():
            self._audio_overlay.show_draft(sug)
        if self._suggestion_toast is not None:
            self._suggestion_toast.show_suggestion(sug)

    def _cancel_pending_focus(self):
        self._cancel_focus_pending = True

    def _stop_all_listening(self):
        if self._audio_intel is not None:
            self._audio_intel.stop_all()
        try:
            from core.meet_interview_host import get_meet_interview_host
            get_meet_interview_host().stop_hosting()
        except Exception:
            pass
        if self._wake_engine is not None:
            self._wake_engine.set_paused(True)
        if self._suggestion_toast is not None:
            self._suggestion_toast.hide()
        self._update_tray_tooltip()
        self._log.append_log("SYS: Stopped all external listening and cleared temporary context.")

    def activate_fullscreen(self):
        # Single-window mode: focus/reopen WebView2 HUD instead of showing the hidden host launcher
        if getattr(self, "_friday_web", None) is not None and self._ready:
            self._friday_web.launch_window(fullscreen=False)
            return
        # Snapshot the user's real foreground work window BEFORE showing F.R.I.D.A.Y.!
        if self._smart_switcher is not None:
            try:
                self._smart_switcher.tracker.snapshot_pre_wake()
            except Exception:
                pass
        self._cancel_focus_pending = False
        try:
            st = self.windowState()
            if st & Qt.WindowState.WindowMinimized:
                self.setWindowState((st & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowActive)
        except Exception:
            pass
        if os.name == "nt":
            try:
                import ctypes
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE only if minimized
            except Exception:
                pass
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        # Attach foreground thread input queue so Windows 11 brings F.R.I.D.A.Y. in front of other apps cleanly
        if os.name == "nt":
            try:
                import ctypes
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                kernel32 = ctypes.windll.kernel32
                fg = user32.GetForegroundWindow()
                cur_tid = kernel32.GetCurrentThreadId()
                fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                attached = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
                try:
                    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # HWND_TOPMOST
                    user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # HWND_NOTOPMOST
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    if attached:
                        user32.AttachThreadInput(cur_tid, fg_tid, False)
            except Exception:
                pass
        # Save last monitor cleanly
        try:
            scr = self.screen()
            if scr and save_launch_wake_config:
                save_launch_wake_config(API_FILE, {"last_screen_name": scr.name()})
        except Exception:
            pass

    def handle_ipc_activation(self, action: str):
        if action == "settings":
            self._raise_host_for_overlay()
            self._open_launch_wake_panel()
        elif action == "background":
            self.hide()
        elif getattr(self, "_friday_web", None) is not None and self._ready:
            self._friday_web.launch_window(fullscreen=(action == "fullscreen"))
        elif action == "fullscreen":
            self.activate_fullscreen()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _on_friday_web_closed(self) -> None:
        keep = bool((self._launch_wake_cfg or {}).get("keep_in_tray_on_close", False))
        if keep and not self._force_quit and self._tray is not None:
            self.hide()
            self._tray.showMessage(
                self._assistant_name,
                "Running in system tray. Double-click the tray icon to reopen, or right-click to Quit Completely.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            return
        self.quit_completely()

    def _on_friday_web_failed(self) -> None:
        # Safety fallback: show host window so user is never left without a UI
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_custom_wake_signal(self, ev):
        # Thread-safe queued Qt signal onto main thread
        self._custom_wake_sig.emit(ev)

    def _on_audio_status_ui(self, txt: str):
        self._update_tray_tooltip()
        if "disconnect" in txt.casefold() or "error" in txt.casefold():
            self._log.append_log(f"WARN: Audio — {txt}")

    def push_wake_meter_level(self, level: float):
        ov = getattr(self, "_launch_wake_overlay", None)
        if ov is not None and ov.isVisible() and hasattr(ov, "push_mic_level"):
            ov.push_mic_level(level)

    def _on_wake_command_timeout(self):
        cfg = self._launch_wake_cfg or {}
        if cfg.get("keep_open_after_wake", False):
            return
        if self._woke_from_background and cfg.get("return_to_tray_after_wake", True) and not self._cancel_focus_pending:
            self._woke_from_background = False
            self.hide()
            self._log.append_log("SYS: Returned to system tray after wake timeout.")

    def nativeEvent(self, eventType, message):
        try:
            from ui_lifecycle_win32 import parse_native_event
            ev = parse_native_event(eventType, message)
            if ev == "lock_or_sleep":
                if self._audio_intel is not None:
                    self._audio_intel.on_workstation_lock_or_sleep()
                if self._wake_engine is not None:
                    self._wake_engine.clear_audio_buffer()
                self._update_tray_tooltip()
            elif ev == "stop_all":
                self._stop_all_listening()
                return (True, 0)
        except Exception:
            pass
        # Returning (False, 0) directly avoids PyQt6 SIP super().nativeEvent() access violations on Windows.
        return (False, 0)

    def _handle_custom_wake(self, ev):
        if self._muted or getattr(self, "_mic_mode", "active") == "muted":
            print(f"[CustomWake] Ignored while hard-muted: phrase={ev.phrase!r}")
            return
        was_hidden = not self.isVisible()
        self._woke_from_background = was_hidden
        print(f"[CustomWake] Triggered phrase={ev.phrase!r} cmd={ev.command!r} was_hidden={was_hidden}")
        if getattr(self, "_mic_mode", "active") == "standby":
            self._set_mic_mode("active", log=False)
        # Snapshot foreground work window BEFORE showing F.R.I.D.A.Y.
        if self._smart_switcher is not None:
            try:
                self._smart_switcher.tracker.snapshot_pre_wake()
            except Exception:
                pass
        # Optional chime (gated so it can never self-trigger)
        if self._launch_wake_cfg.get("wake_chime", True) and os.name == "nt":
            try:
                import winsound
                if self._wake_engine:
                    self._wake_engine.set_speaking_gate(True)
                winsound.MessageBeep(winsound.MB_OK)
                QTimer.singleShot(450, lambda: self._wake_engine and self._wake_engine.set_speaking_gate(False))
            except Exception:
                pass
        # During an active meeting, avoid covering Meet with fullscreen dashboard!
        meeting_active = bool(self._audio_intel and self._audio_intel.status_snapshot().get("active"))
        if not meeting_active:
            self.activate_fullscreen()
        self._apply_state("LISTENING")
        # Enforce configured command wait timeout & optional auto-return to tray
        timeout_sec = max(3, int((self._launch_wake_cfg or {}).get("command_timeout_sec", 8)))
        self._wake_timeout_tmr.start(timeout_sec * 1000)
        if self.on_custom_wake_triggered:
            try:
                self.on_custom_wake_triggered()
            except Exception:
                pass
        if ev.command and self.on_text_command:
            self._log.append_log(f"You: {ev.command}")
            threading.Thread(target=self.on_text_command, args=(ev.command,), daemon=True).start()

    def _on_custom_wake_status(self, st: str):
        self._custom_wake_status_sig.emit(str(st))

    def quit_completely(self):
        """Authoritative full exit: stops capture, clears buffers, hides tray."""
        self._force_quit = True
        if getattr(self, "_win32_hooks", None) is not None:
            self._win32_hooks.unregister()
            self._win32_hooks = None
        if getattr(self, "_wake_timeout_tmr", None) is not None:
            self._wake_timeout_tmr.stop()
        if self._audio_intel is not None:
            self._audio_intel.stop_all()
        if self._chrome_bridge is not None:
            self._chrome_bridge.stop()
        if self._smart_switcher is not None:
            self._smart_switcher.tracker.stop()
        if self._suggestion_toast is not None:
            self._suggestion_toast.hide()
        if self._wake_engine is not None:
            self._wake_engine.disable_immediately()
            self._wake_engine.clear_audio_buffer()
        if self._tray is not None:
            self._tray.hide()
            self._tray = None
        if hasattr(self, "_clock_tmr"):
            self._clock_tmr.stop()
        if hasattr(self, "_metric_tmr"):
            self._metric_tmr.stop()
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event):
        ov = getattr(self, "_launch_wake_overlay", None)
        if ov is not None and ov.isVisible():
            try:
                ov._close()
            except Exception:
                pass
        keep = bool((self._launch_wake_cfg or {}).get("keep_in_tray_on_close", False))
        if keep and not self._force_quit and self._tray is not None:
            event.ignore()
            self.hide()
            self._tray.showMessage(
                self._assistant_name,
                "Running in system tray. Double-click the tray icon to reopen, or right-click to Quit Completely.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            return
        if self._wake_engine is not None:
            self._wake_engine.disable_immediately()
            self._wake_engine.clear_audio_buffer()
        if getattr(self, "_friday_web", None) is not None:
            try:
                self._friday_web.shutdown()
            except Exception:
                pass
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)

    def _handle_friday_file_uploaded(self, path: str, original_name: str, notify: bool = True) -> dict:
        p = Path(str(path))
        if not p.is_file():
            return {"ok": False, "status": "error", "error": "Uploaded file missing."}
        with self._web_files_lock:
            sp = str(p)
            if sp not in self._web_files:
                self._web_files.append(sp)
            del self._web_files[:-10]
        self._current_file = str(p)

        intel = None
        try:
            from intelligence.engine import get_intelligence
            intel = get_intelligence()
        except Exception:
            intel = None

        try:
            from core.knowledge_store import get_knowledge_store
            ingest = get_knowledge_store().ingest_file(p, original_name=original_name, intel=intel)
        except Exception as exc:
            ingest = {
                "ok": False,
                "status": "error",
                "name": original_name,
                "path": str(p),
                "error": f"Read/index error: {exc}",
            }

        status = ingest.get("status", "attached")
        size_str = _fmt_size(p.stat().st_size)
        if status == "learned":
            log_msg = (
                f"SYS: Learned '{original_name}' ({size_str}, {ingest.get('chunks', 0)} chunks, "
                f"{ingest.get('chars', 0):,} chars) — saved to knowledge memory. Ask me anything about it."
            )
        elif status == "attached":
            extra = ingest.get("summary") or "ready for inspection"
            log_msg = f"SYS: Attached '{original_name}' ({size_str}) — {extra}"
        else:
            log_msg = f"SYS: Could not read '{original_name}' — {ingest.get('error', 'unknown error')}"

        if self._friday_web is not None:
            self._friday_web.push_log(log_msg)
            self._friday_web.push_file_status({
                "path": str(p),
                "name": original_name,
                "status": status,
                "doc_id": ingest.get("doc_id", ""),
                "chunks": ingest.get("chunks", 0),
                "chars": ingest.get("chars", 0),
                "kind": ingest.get("kind", ""),
                "summary": ingest.get("summary", ""),
                "error": ingest.get("error", ""),
            })

        if notify and self.on_text_command:
            if status == "learned":
                excerpt = str(ingest.get("excerpt") or ingest.get("summary") or "")[:1800]
                msg = (
                    f"[FILE_UPLOADED] name={original_name} | type={ingest.get('kind', 'doc')} | "
                    f"size={size_str} | chunks={ingest.get('chunks', 0)} | chars={ingest.get('chars', 0)}\n"
                    f"Status: Read and saved into persistent knowledge memory (you can recall it anytime).\n"
                    f"Preview content:\n{excerpt}\n\n"
                    f"Briefly tell the user in their language that you have read and saved '{original_name}' "
                    f"into your knowledge memory, give a 1-sentence factual gist from the preview, and invite questions."
                )
            elif status == "attached" and ingest.get("kind") == "image":
                msg = (
                    f"[FILE_UPLOADED] name={original_name} | type=image | size={size_str}\n"
                    f"Briefly confirm you can see the uploaded image '{original_name}' and give a 1-sentence observation."
                )
            elif status == "error":
                msg = (
                    f"[FILE_UPLOADED] name={original_name} | size={size_str} | "
                    f"error={ingest.get('error', 'unreadable')}\n"
                    f"Briefly inform the user that '{original_name}' was uploaded but could not be read as text, and state the reason."
                )
            else:
                msg = (
                    f"[FILE_UPLOADED] name={original_name} | type={ingest.get('kind', 'file')} | "
                    f"size={size_str} | note={ingest.get('summary', '')}\n"
                    f"Briefly confirm '{original_name}' is attached and ready."
                )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()
        return ingest

    def _handle_friday_file_removed(self, path: str) -> None:
        target = str(path or "").strip()
        if not target:
            return
        with self._web_files_lock:
            self._web_files = [x for x in self._web_files if x != target]
            self._current_file = self._web_files[-1] if self._web_files else self._drop_zone.current_file()

    def _list_friday_knowledge(self) -> list[dict]:
        try:
            from core.knowledge_store import get_knowledge_store
            return get_knowledge_store().list_docs()
        except Exception:
            return []

    def _remove_friday_knowledge(self, doc_id: str) -> bool:
        try:
            from core.knowledge_store import get_knowledge_store
            ok = get_knowledge_store().forget(doc_id)
            if ok and self._friday_web is not None:
                self._friday_web.push_log(f"SYS: Removed document '{doc_id}' from knowledge memory.")
            return ok
        except Exception:
            return False

    def _handle_friday_command(self, text: str, files: list[str] | None = None) -> None:
        if not text:
            return
        # Note: React UI already logs "YOU: <text>" on submit; do not duplicate it here.
        attached = [str(p) for p in (files or []) if p and Path(str(p)).is_file()]
        if attached:
            with self._web_files_lock:
                for ap in attached:
                    if ap not in self._web_files:
                        self._web_files.append(ap)
                del self._web_files[:-10]
            self._current_file = attached[-1]
            if len(attached) == 1:
                prompt = f"{text}\n[Attached file: {attached[0]}]"
            else:
                joined = "\n".join(f"- {p}" for p in attached)
                prompt = f"{text}\n[Attached files:\n{joined}]"
        else:
            prompt = text
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(prompt,), daemon=True).start()
        elif self._friday_web is not None:
            self._friday_web.push_log("SYS: Assistant backend is still initializing.")

    def _raise_host_for_overlay(self) -> None:
        try:
            self.showNormal()
            self.raise_()
            self.activateWindow()
        except Exception:
            pass

    def _handle_friday_action(self, key: str) -> None:
        k = (key or "").strip().lower()
        overlay_keys = {"remote", "settings", "wake", "memory", "intelligence", "windows", "plugins"}
        handlers = {
            "remote": self._open_remote,
            "fullscreen": self._toggle_fullscreen,
            "settings": self._open_customize,
            "brief": self._toggle_brief,
            "wake": self._open_launch_wake_panel,
            "voice": self._toggle_mute,
            "mic_off": lambda: self._set_mic_mode("active" if self._mic_mode == "muted" else "muted"),
            "mic_standby": lambda: self._set_mic_mode("active" if self._mic_mode == "standby" else "standby"),
            "briefing_toggle": self._toggle_briefing_notes,
            "briefing_read": self._read_verified_briefing_ui,
            "screen": self._toggle_continuous_screen,
            "mouse_control": self._toggle_full_mouse_control,
            "memory": self._open_memory_panel,
            "intelligence": self._open_intelligence_panel,
            "windows": self._open_windows_skills_panel,
            "plugins": self._open_plugin_manager,
            "stop": lambda: self.on_interrupt() if self.on_interrupt else None,
        }
        fn = handlers.get(k)
        if fn is None:
            return
        try:
            if k in overlay_keys:
                self._raise_host_for_overlay()
            fn()
        except Exception as e:
            if self._friday_web is not None:
                self._friday_web.push_log(f"SYS: Action '{k}' failed: {e}")

    def _handle_friday_feedback(self, fb_type: str, entry: dict | None = None) -> None:
        mapping = {
            "helpful": "thumbs_up",
            "up": "thumbs_up",
            "good": "thumbs_up",
            "like": "thumbs_up",
            "thumbs_up": "thumbs_up",
            "not-helpful": "thumbs_down",
            "down": "thumbs_down",
            "bad": "thumbs_down",
            "dislike": "thumbs_down",
            "thumbs_down": "thumbs_down",
        }
        mapped = mapping.get(str(fb_type or "").strip().lower())
        if mapped:
            try:
                self._on_feedback_action(mapped)
            except Exception:
                pass
        elif fb_type in ("correct", "remember", "forget", "regenerate"):
            try:
                self._raise_host_for_overlay()
                self._on_feedback_action(fb_type)
            except Exception:
                pass

    def _on_feedback_action(self, key: str):
        try:
            from intelligence.engine import get_intelligence
            from PyQt6.QtWidgets import QInputDialog
            intel = get_intelligence()
        except Exception as e:
            self._log.append_log(f"ERR: Feedback unavailable — {e}")
            return

        if key in ("thumbs_up", "thumbs_down"):
            res = intel.give_feedback(key)
            if res.get("reward", {}).get("recorded"):
                self._log.append_log(
                    f"OK: Feedback '{key}' recorded ({res['reward']['raw_value']:+.0f})."
                )
            else:
                self._log.append_log(f"SYS: Feedback skipped ({res.get('reason', 'none')}).")
        elif key == "correct":
            txt, ok = QInputDialog.getText(self, "Correct Response", "What should F.R.I.D.A.Y. remember or do differently?")
            if ok and txt.strip():
                r = intel.corrections.record_correction(
                    original_request=intel.memory.short_term.last_user_message,
                    original_output=intel.memory.short_term.last_assistant_response,
                    user_feedback=txt.strip(),
                    scope="global",
                )
                self._log.append_log(
                    f"OK: Correction saved ({r.get('error_category', 'general')})."
                    if r.get("stored") else f"SYS: Correction skipped ({r.get('reason')})."
                )
        elif key == "remember":
            default_txt = intel.memory.short_term.last_assistant_response[:160] or intel.memory.short_term.last_user_message[:160]
            txt, ok = QInputDialog.getText(self, "Remember Permanently", "Fact/preference to save:", text=default_txt)
            if ok and txt.strip():
                r = intel.memory.save_memory(
                    txt.strip(), category="notes", importance=0.88,
                    confirmed=True, pinned=True, explicit_user_request=True,
                )
                self._log.append_log(
                    "OK: Memory saved permanently." if r.get("saved") else f"WARN: Not saved ({r.get('reason')})."
                )
        elif key == "forget":
            txt, ok = QInputDialog.getText(self, "Forget Memory", "Keyword or topic to forget:")
            if ok and txt.strip():
                n = intel.memory.forget_matching(txt.strip())
                self._log.append_log(f"SYS: Removed {n} matching memor{'y' if n == 1 else 'ies'}.")
        elif key == "regenerate":
            last_req = intel.memory.short_term.last_user_message
            intel.give_feedback("regenerate")
            if last_req and self.on_text_command:
                self._log.append_log("SYS: Regenerating last request...")
                threading.Thread(target=self.on_text_command, args=(last_req,), daemon=True).start()
            else:
                self._log.append_log("SYS: No previous request to regenerate.")

    # ── Irreversible-action confirmation ─────────────────────────────────────

    def _show_confirm_banner(self, title: str, detail: str):
        self._hide_confirm_banner()
        if self._friday_web is not None and self._friday_web.is_window_open():
            self._friday_web.push_confirm(title, detail)
            return
        if self._friday_web is not None:
            self._friday_web.push_confirm(title, detail)
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(self._on_confirm_answered)
        self._centre_overlay(ov)
        self._confirm_overlay = ov

    def _hide_confirm_banner(self):
        if getattr(self, "_friday_web", None) is not None:
            try:
                self._friday_web.push_confirm_hide()
            except Exception:
                pass
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None

    def _on_confirm_answered(self, accepted: bool):
        # Tear the banner down first: core.confirm.resolve() may be about to
        # shut the machine down, and a live widget mid-callback is not where you
        # want to be when that happens.
        self._hide_confirm_banner()
        try:
            from core.confirm import resolve
            resolve(bool(accepted))
        except Exception as e:
            self._log.append_log(f"ERR: Confirmation failed — {e}")

    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        cw = self.centralWidget()
        ov = PluginManagerOverlay(plugins, parent=cw)
        ov.adjustSize()
        ov.setGeometry(
            (cw.width()  - ov.width())  // 2,
            (cw.height() - ov.height()) // 2,
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()
        self._plugin_manager_overlay = ov   # keep a reference so it isn't GC'd

    def _open_plugin_settings(self):
        sections = self.get_plugin_settings() if self.get_plugin_settings else []
        cw = self.centralWidget()
        ov = PluginSettingsOverlay(sections, parent=cw)
        ow = PluginSettingsOverlay._OW
        oh = min(560, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.show()
        ov.raise_()
        self._plugin_settings_overlay = ov   # keep a reference so it isn't GC'd

    # ── Clipboard intelligence ───────────────────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            from intelligence.engine import AdaptiveIntelligence
            intel = AdaptiveIntelligence.get_instance()
            if not intel.privacy.allow_clipboard_monitor:
                return
        except Exception:
            pass
        try:
            text = QApplication.clipboard().text().strip()
            if len(text) >= 10:
                from core.security import detect_secret
                if detect_secret(text) is not None:
                    return
                self._clipboard_sig.emit(text)
        except Exception:
            pass

    def _paste_clipboard_image(self):
        """Ctrl+V handler: attach clipboard image into drop zone when focused widget isn't text-pasting."""
        try:
            cb = QApplication.clipboard()
            md = cb.mimeData() if cb else None
            if md is None or not md.hasImage():
                fw = self.focusWidget()
                if fw is not None and hasattr(fw, "paste"):
                    fw.paste()
                return
            img = cb.image()
            if img.isNull():
                return
            from core.security import user_data_dir
            cache_dir = user_data_dir() / "clipboard_images"
            cache_dir.mkdir(parents=True, exist_ok=True)
            out_path = cache_dir / f"clip_{int(time.time() * 1000)}.png"
            if img.save(str(out_path), "PNG"):
                self._drop_zone._set_file(str(out_path))
                self._log.append_log(f"MULTIMODAL: Pasted clipboard image ({out_path.name})")
        except Exception:
            pass

    def _apply_hud_interval(self, ms: int):
        try:
            self.hud.set_hud_interval(ms)
        except Exception:
            pass

    def _apply_suggestions(self, items: list):
        clean = [str(x).strip() for x in (items or []) if str(x).strip()][:3]
        if not hasattr(self, "_sug_btns"):
            return
        for idx, b in enumerate(self._sug_btns):
            if idx < len(clean):
                full = clean[idx]
                short = full if len(full) <= 22 else full[:20] + "…"
                b.setText(short)
                b.setToolTip(full)
                b.show()
            else:
                b.hide()
        if hasattr(self, "_sug_bar"):
            self._sug_bar.setVisible(bool(clean))

    def _send_suggestion(self, cmd: str):
        s = str(cmd or "").strip()
        if not s:
            return
        self._input.setText(s)
        self._send()

    def _show_clipboard_panel(self, text: str):
        self._clipboard_panel.show_clipboard(text)
        self._position_clipboard_panel()

    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        x = (cw.width() - pw) // 2
        y = cw.height() - ph - 6
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()

    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    # ────────────────────────────────────────────────────────────────────────────

    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()

    def _get_friday_web_status(self) -> dict:
        b_active, b_count = False, 0
        try:
            from core.briefing_notes import get_briefing_manager
            st = get_briefing_manager().status()
            b_active = bool(st.get("active"))
            b_count = int(st.get("note_count", 0))
        except Exception:
            pass
        pending_cf = None
        try:
            from core.confirm import pending_info
            pending_cf = pending_info()
        except Exception:
            pass
        mouse_on = True
        try:
            from memory.config_manager import get_full_mouse_control
            mouse_on = get_full_mouse_control()
        except Exception:
            pass
        return {
            "mic_mode": getattr(self, "_mic_mode", "active"),
            "briefing_active": b_active,
            "briefing_count": b_count,
            "mouse_control": mouse_on,
            "pending_confirm": pending_cf,
        }

    def _toggle_full_mouse_control(self) -> None:
        try:
            from memory.config_manager import get_full_mouse_control, save_full_mouse_control
            nxt = not get_full_mouse_control()
            save_full_mouse_control(nxt)
            if not nxt:
                try:
                    from core.mouse_controller import MOUSE_CANCEL_TOKEN
                    MOUSE_CANCEL_TOKEN.cancel()
                except Exception:
                    pass
            if getattr(self, "_friday_web", None) is not None:
                self._friday_web.push_mouse_control(nxt)
            self._log.append_log(
                "SYS: Full Mouse Control ENABLED (ESC or corner failsafe aborts anytime)."
                if nxt else
                "SYS: Full Mouse Control DISABLED (cursor clicks/drags paused)."
            )
        except Exception as e:
            self._log.append_log(f"ERR: Could not toggle mouse control: {e}")

    def _set_mic_mode(self, mode: str, *, log: bool = True) -> str:
        m = str(mode or "active").strip().lower()
        if m not in ("active", "standby", "muted"):
            m = "active"
        self._mic_mode = m
        self._muted = (m == "muted")
        self.hud.muted = (m == "muted")
        if m == "standby" and self.on_interrupt:
            # Cut off current speaker playback immediately while keeping mic 100% ON!
            try:
                self.on_interrupt()
            except Exception:
                pass
        if getattr(self, "_wake_engine", None) is not None:
            # Hard 'muted' clears RAM ring buffer & stops wake engine.
            # 'standby' keeps mic ON (voice output muted) + wake detection available.
            self._wake_engine.set_muted(m == "muted")
        if getattr(self, "_audio_intel", None) is not None:
            self._audio_intel.set_mic_muted(m == "muted")
        self._update_tray_tooltip()
        self._style_mute_btn()
        state_map = {"active": "LISTENING", "standby": "SLEEPING", "muted": "MUTED"}
        self._state_sig.emit(state_map[m])
        if self._friday_web is not None:
            self._friday_web.push_mic_mode(m)
        if log:
            msg_map = {
                "active": "SYS: Voice & microphone active — listening and speaking.",
                "standby": "SYS: Voice output muted (MIC STILL ON — I keep listening & replying in text). Say 'friday wake up' or 'unmute' to speak again.",
                "muted": "SYS: Microphone OFF (hard muted — zero audio captured).",
            }
            self._log.append_log(msg_map[m])
        return m

    def _toggle_briefing_notes(self) -> None:
        from core.briefing_notes import get_briefing_manager
        mgr = get_briefing_manager()
        res = mgr.stop() if mgr.active else mgr.start()
        st = mgr.status()
        if self._friday_web is not None:
            self._friday_web.push_briefing_status(st["active"], st["note_count"])
            self._friday_web.push_log(f"SYS: {res['message']}")

    def _read_verified_briefing_ui(self) -> None:
        def _worker():
            from core.briefing_notes import get_briefing_manager
            res = get_briefing_manager().read_verified_briefing()
            if self._friday_web is not None:
                if res.get("ok"):
                    self._friday_web.push_log(f"F.R.I.D.A.Y.: {res['summary']}")
                else:
                    self._friday_web.push_log(f"SYS: Briefing locked — {res.get('error', 'Verification failed.')}")
        threading.Thread(target=_worker, daemon=True, name="friday-briefing-verify").start()

    def _toggle_mute(self):
        cur = getattr(self, "_mic_mode", "active")
        # Regular click toggles ACTIVE ⇄ STANDBY (wake-only), or exits hard MUTED → ACTIVE.
        # Shift+Click (mic_off) toggles hard hardware MUTED.
        nxt = "standby" if cur == "active" else "active"
        self._set_mic_mode(nxt)

    def _style_mute_btn(self):
        if self._muted:
            self._mute_btn.setText("🔇  MIC MUTED")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 rgba(78, 12, 26, 235), stop:1 rgba(34, 6, 14, 240));
                    color: {Theme.ELECTRIC_RED};
                    border: 1.4px solid {Theme.ELECTRIC_RED};
                    border-radius: 6px; padding: 0 6px;
                }}
                QPushButton:hover {{
                    background: rgba(120, 16, 34, 240); border-color: #FF7882;
                }}
                QPushButton:pressed {{ background: {Theme.CRIMSON}; color: {Theme.TEXT_PRIMARY}; }}
            """)
        else:
            self._mute_btn.setText("🎙  MIC ACTIVE")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 rgba(8, 72, 52, 235), stop:1 rgba(4, 38, 28, 240));
                    color: {Theme.GREEN};
                    border: 1.4px solid {Theme.GREEN};
                    border-radius: 6px; padding: 0 6px;
                }}
                QPushButton:hover {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 rgba(14, 108, 76, 240), stop:1 rgba(8, 56, 42, 245));
                    border-color: #6BFFCC;
                }}
                QPushButton:pressed {{ background: {Theme.GREEN}; color: {Theme.OBSIDIAN}; }}
            """)

    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        self._log.append_log(f"You: {txt}")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _apply_state(self, state: str):
        self.hud.state    = state
        self.hud.speaking = (state == "SPEAKING")

    def _check_config(self) -> bool:
        try:
            from memory.config_manager import is_configured
            if is_configured():
                return True
        except Exception:
            pass
        if not API_FILE.exists():
            return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            return bool(str(d.get("gemini_api_key") or "").strip())
        except Exception:
            return False

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 460, 410
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov

    def _on_setup_done(self, key: str, os_name: str):
        try:
            from memory.config_manager import save_api_keys
            save_api_keys(key, os_system=os_name)
        except Exception:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            data = _read_full_config()
            data["gemini_api_key"] = key.strip()
            data["os_system"] = os_name
            API_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
        try:
            from core import gemini
            gemini.api_key(refresh=True)
        except Exception:
            pass
        self._ready = True
        if getattr(self, "_friday_web", None) is not None and not getattr(self, "_is_background_launch", False):
            self.hide()
            QTimer.singleShot(200, lambda: self._friday_web.launch_window(fullscreen="--fullscreen" in sys.argv))
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", "F.R.I.D.A.Y.") or "F.R.I.D.A.Y."
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online (API key saved permanently).")


class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass


class FridayUI:
    def __init__(self, face_path: str, size=None,
                 fullscreen: bool = False, background: bool = False,
                 open_settings: bool = False):
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        self._app.setQuitOnLastWindowClosed(False)
        _ico = CONFIG_DIR / "friday.ico"
        if _ico.is_file():
            self._app.setWindowIcon(QIcon(str(_ico)))
        self._win = MainWindow(face_path)
        self._win._is_background_launch = bool(background)
        self.root = _RootShim(self._app)
        if background and self._win._tray is not None:
            self._win.hide()
        elif getattr(self._win, "_friday_web", None) is not None and self._win._ready and not open_settings:
            # Single-window mode: keep the PyQt6 host window hidden in tray and open only WebView2 HUD
            self._win.hide()
            self._win._friday_web.launch_window(fullscreen=bool(fullscreen))
        elif fullscreen:
            self._win.activate_fullscreen()
        else:
            self._win.show()
        if open_settings:
            self._win.showNormal()
            self._win.raise_()
            self._win.activateWindow()
            QTimer.singleShot(250, self._win._open_launch_wake_panel)

    @property
    def muted(self) -> bool:
        return self._win._muted

    @property
    def mic_mode(self) -> str:
        return getattr(self._win, "_mic_mode", "muted" if self._win._muted else "active")

    @mic_mode.setter
    def mic_mode(self, mode: str):
        self._win._set_mic_mode(mode)

    @muted.setter
    def muted(self, v: bool):
        want = "muted" if v else "active"
        if want != self.mic_mode:
            self._win._set_mic_mode(want)

    @property
    def current_file(self) -> str | None:
        with self._win._web_files_lock:
            if self._win._web_files:
                return self._win._web_files[-1]
        return self._win._drop_zone.current_file()

    @property
    def current_files(self) -> list[str]:
        with self._win._web_files_lock:
            if self._win._web_files:
                return list(self._win._web_files)
        return self._win._drop_zone.current_files()

    def set_suggestions(self, items: list[str]) -> None:
        """Thread-safe: display predictive task chips in command panel."""
        try:
            self._win._suggestions_sig.emit(list(items or []))
        except Exception:
            pass

    def set_hud_interval(self, ms: int) -> None:
        """Thread-safe: update HUD animation timer interval dynamically."""
        try:
            self._win._hud_interval_sig.emit(int(ms))
        except Exception:
            pass

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked

    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb

    @property
    def on_interrupt(self):
        return self._win.on_interrupt

    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb

    @property
    def on_voice_change(self):
        return self._win.on_voice_change

    @on_voice_change.setter
    def on_voice_change(self, cb):
        self._win.on_voice_change = cb

    @property
    def on_audio_device_change(self):
        return self._win.on_audio_device_change

    @on_audio_device_change.setter
    def on_audio_device_change(self, cb):
        self._win.on_audio_device_change = cb

    def show_confirm(self, title: str, detail: str) -> None:
        """Thread-safe: raise the irreversible-action gate. Called from action
        handlers running in executor threads, so it goes through a signal."""
        self._win._confirm_sig.emit(str(title)[:120], str(detail)[:300])

    def hide_confirm(self) -> None:
        """Thread-safe: take the gate down."""
        self._win._confirm_hide_sig.emit()

    @property
    def get_plugins(self):
        return self._win.get_plugins

    @get_plugins.setter
    def get_plugins(self, cb):
        self._win.get_plugins = cb

    @property
    def get_plugin_settings(self):
        return self._win.get_plugin_settings

    @get_plugin_settings.setter
    def get_plugin_settings(self, cb):
        self._win.get_plugin_settings = cb

    @property
    def on_wake_toggle(self):
        return self._win.on_wake_toggle

    @on_wake_toggle.setter
    def on_wake_toggle(self, cb):
        self._win.on_wake_toggle = cb

    @property
    def on_wake_manual(self):
        return self._win.on_wake_manual

    @on_wake_manual.setter
    def on_wake_manual(self, cb):
        self._win.on_wake_manual = cb

    @property
    def wake_get_state(self):
        return self._win.wake_get_state

    @wake_get_state.setter
    def wake_get_state(self, cb):
        self._win.wake_get_state = cb

    def set_audio_level(self, level: float) -> None:
        """Thread-safe: feed a 0.0–1.0 live audio level to the HUD waveform.
        Called from the audio threads; a plain float store is atomic under the
        GIL, so no signal/lock is needed for this cosmetic value."""
        try:
            self._win.hud.set_audio_level(level)
            fw = getattr(self._win, "_friday_web", None)
            if fw is not None:
                fw.push_audio_level(level)
        except Exception:
            pass

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            self._win.hud.glance(dx, dy, hold)
        except Exception:
            pass

    @property
    def ptt_hold(self):
        return self._win.ptt_hold

    @ptt_hold.setter
    def ptt_hold(self, cb):
        self._win.ptt_hold = cb

    @property
    def on_push_to_talk(self):
        return self._win.on_push_to_talk

    @on_push_to_talk.setter
    def on_push_to_talk(self, cb):
        self._win.on_push_to_talk = cb

    def push_visemes(self, frames, hop: float, at: float, turn_id: int = 0) -> None:
        """Thread-safe: post a schedule of (level, openness, width) mouth frames
        for F.R.I.D.A.Y.'s own speech. `at` is the wall-clock time the batch begins to
        sound, not the time of the call. See HudCanvas.push_visemes()."""
        try:
            self._win.hud.push_visemes(frames, hop, at)
            fw = getattr(self._win, "_friday_web", None)
            if fw is not None:
                fw.push_viseme_batch(frames, hop, at, turn_id=turn_id)
        except Exception:
            pass

    def notify_phone_connected(self) -> None:
        self._win.notify_phone_connected()

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def write_log(self, text: str):
        self._win._log_sig.emit(text)

    def wait_for_api_key(self):
        while not self._win._ready:
            time.sleep(0.1)

    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:4000])

    def show_quiz(self, topic: str, questions, grade=None) -> None:
        """Thread-safe: put an interactive quiz on the board.

        `grade(question, given)` decides each answer — the plugin supplies it so
        the marking rules live with the questions rather than being duplicated
        here. Returning None from it means "F.R.I.D.A.Y. should judge this one", which
        is how open answers and near-miss gap-fills are handled.

        Returns immediately: the user answers at their own pace and the finished
        result is delivered back through on_text_command.
        """
        self._win._quiz_sig.emit(str(topic or ""), list(questions or []), grade)

    def hide_quiz(self) -> None:
        """Thread-safe: clear any quiz currently on the board."""
        self._win._quiz_hide_sig.emit()

    def show_review(self, title: str, summary: str, findings, unclear=None) -> None:
        """Thread-safe: lay a document review into the panel below the HUD.

        `findings` is a list of {heading, detail, severity, quote, suggestion};
        severity is one of 'serious' / 'caution' / 'note' and decides colour and
        order here, so the caller supplies no styling of its own.
        """
        self._win._review_sig.emit(str(title or ""), str(summary or ""),
                                   list(findings or []), list(unclear or []))

    def prompt_reconfig(self):
        """Thread-safe: show the API key setup overlay (e.g. after an auth error)."""
        self._win._ready = False
        self._win._reconfig_sig.emit()

    def show_camera_frame(self, img_bytes: bytes):
        """Thread-safe: show a webcam frame in the small overlay (screen captures)."""
        self._win._camera_sig.emit(img_bytes)

    def start_camera_stream(self) -> None:
        """Thread-safe: start live camera feed in the full HUD area."""
        self._win.start_camera_stream()

    def stop_camera_stream(self) -> None:
        """Thread-safe: stop the live camera feed."""
        self._win.stop_camera_stream()

    def activate_window(self) -> None:
        """Thread-safe: bring F.R.I.D.A.Y.'s window up to fullscreen/foreground."""
        try:
            self._win._activate_sig.emit()
        except Exception:
            pass

    def refresh_screen_watch_ui(self) -> None:
        """Thread-safe: refresh continuous screen permission button & tray label."""
        try:
            self._win._screen_watch_sig.emit()
        except Exception:
            pass

    @property
    def on_continuous_screen_toggle(self):
        return self._win.on_continuous_screen_toggle

    @on_continuous_screen_toggle.setter
    def on_continuous_screen_toggle(self, cb):
        self._win.on_continuous_screen_toggle = cb

    @property
    def on_custom_wake_triggered(self):
        return self._win.on_custom_wake_triggered

    @on_custom_wake_triggered.setter
    def on_custom_wake_triggered(self, cb):
        self._win.on_custom_wake_triggered = cb

    @property
    def assistant_name(self) -> str:
        return self._win._assistant_name

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")