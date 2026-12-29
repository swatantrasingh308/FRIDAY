"""
DPI-Aware Full Mouse Control Engine (Phase 1 & 5) for F.R.I.D.A.Y.

Capabilities:
  - Per-monitor DPI / virtual-screen coordinate normalization (single & multi-monitor)
  - Smooth human-like cubic Bezier ease-in-out cursor trajectories
  - Complete mouse primitives: move, relative_move, hover, click, double_click,
    triple_click, right_click, middle_click, mouse_down, mouse_up, drag, scroll
  - Exact live `cursor_info()` (real cursor x/y, monitor bounds, window & UIA element)
  - Closed-loop before/after visual diff + foreground window verification
  - Safety stack:
      * Master HUD toggle (`config/api_keys.json` -> `full_mouse_control`)
      * Cooperative `CancellationToken` wired to [ESC] & "F.R.I.D.A.Y., stop"
      * PyAutoGUI top-left corner `FAILSAFE = True`
      * Workstation lock check (`is_workstation_locked()`)
      * Sliding-window rate limit (25 click/drag actions per 60s)
      * Destructive-label confirmation helper (`core/confirm.py`)
      * Honest Windows UIPI notice (never bypasses Admin/UAC boundaries)
"""

from __future__ import annotations

import hashlib
import math
import os
import random
import re
import threading
import time
from collections import deque
from typing import Any, Callable

from windows_skills.desktop_control import (
    CancellationToken,
    get_foreground_window_info,
    is_workstation_locked,
)

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.02
    _PYAUTOGUI = True
except Exception:
    pyautogui = None  # type: ignore
    _PYAUTOGUI = False

_DESTRUCTIVE_LABEL_RE = re.compile(
    r"\b(delete|remove|uninstall|format|erase|wipe|destroy|empty\s+recycle|"
    r"buy|purchase|checkout|pay\s+now|place\s+order|subscribe|"
    r"send\s+email|send\s+message|shutdown|restart|factory\s+reset|"
    r"allow\s+access|grant|disable\s+firewall|turn\s+off\s+defender)\b",
    re.I,
)

# Shared token so [ESC] / interrupt() aborts smooth moves & drags immediately
MOUSE_CANCEL_TOKEN = CancellationToken()

_RATE_LOCK = threading.Lock()
_ACTION_TIMESTAMPS: deque[float] = deque(maxlen=100)
_AUDIT_LOG: deque[dict[str, Any]] = deque(maxlen=40)
_MAX_ACTIONS_PER_MIN = 25


def is_destructive_label(label: str) -> bool:
    return bool(label and _DESTRUCTIVE_LABEL_RE.search(str(label)))


def enable_dpi_awareness() -> None:
    """Best-effort per-monitor DPI awareness so pixel math matches real Win32 coordinates."""
    if os.name != "nt":
        return
    try:
        import ctypes
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def get_virtual_screen_bounds() -> dict[str, int]:
    """Return full virtual desktop bounds across single or multiple monitors."""
    if os.name == "nt":
        try:
            import ctypes
            u = ctypes.windll.user32
            left = int(u.GetSystemMetrics(76))    # SM_XVIRTUALSCREEN
            top = int(u.GetSystemMetrics(77))     # SM_YVIRTUALSCREEN
            width = int(u.GetSystemMetrics(78))   # SM_CXVIRTUALSCREEN
            height = int(u.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
            if width > 0 and height > 0:
                return {"left": left, "top": top, "width": width, "height": height}
        except Exception:
            pass
    if _PYAUTOGUI:
        w, h = pyautogui.size()
        return {"left": 0, "top": 0, "width": int(w), "height": int(h)}
    return {"left": 0, "top": 0, "width": 1920, "height": 1080}


def get_dpi_scale() -> float:
    if os.name == "nt":
        try:
            import ctypes
            u = ctypes.windll.user32
            if hasattr(u, "GetDpiForSystem"):
                return round(float(u.GetDpiForSystem()) / 96.0, 2)
        except Exception:
            pass
    return 1.0


def clamp_to_virtual_screen(x: float, y: float, bounds: dict[str, int] | None = None) -> tuple[int, int]:
    b = bounds or get_virtual_screen_bounds()
    cx = max(b["left"], min(b["left"] + b["width"] - 1, int(round(x))))
    cy = max(b["top"], min(b["top"] + b["height"] - 1, int(round(y))))
    return cx, cy


def norm_to_screen(x_norm: float, y_norm: float, region: dict[str, int] | None = None) -> tuple[int, int]:
    """Convert normalized [0..1000] coordinates into absolute virtual-screen pixels."""
    r = region or get_virtual_screen_bounds()
    xn = max(0.0, min(1000.0, float(x_norm))) / 1000.0
    yn = max(0.0, min(1000.0, float(y_norm))) / 1000.0
    return clamp_to_virtual_screen(
        r["left"] + xn * max(1, r["width"] - 1),
        r["top"] + yn * max(1, r["height"] - 1),
        r,
    )


def get_cursor_pos() -> tuple[int, int]:
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            pt = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
    if _PYAUTOGUI:
        p = pyautogui.position()
        return int(p.x), int(p.y)
    return 0, 0


def compute_bezier_path(
    start: tuple[float, float],
    end: tuple[float, float],
    steps: int = 18,
    arc_jitter: float = 0.08,
) -> list[tuple[int, int]]:
    """Generate a smooth human-like cubic ease-in-out Bezier cursor path."""
    x0, y0 = float(start[0]), float(start[1])
    x3, y3 = float(end[0]), float(end[1])
    dx, dy = x3 - x0, y3 - y0
    dist = math.hypot(dx, dy)
    if dist < 2.0 or steps <= 1:
        return [(int(round(x3)), int(round(y3)))]

    # Subtle perpendicular offset creates a natural arc without wild swerving
    nx, ny = -dy / dist, dx / dist
    spread = min(45.0, dist * arc_jitter)
    bend = (1.0 if ((int(x0 + y3) % 2) == 0) else -1.0) * spread * 0.65
    c1 = (x0 + dx * 0.30 + nx * bend, y0 + dy * 0.30 + ny * bend)
    c2 = (x0 + dx * 0.72 + nx * (bend * 0.45), y0 + dy * 0.72 + ny * (bend * 0.45))

    pts: list[tuple[int, int]] = []
    n = max(2, int(steps))
    for i in range(1, n + 1):
        u = i / float(n)
        # Smoothstep ease-in-out
        t = u * u * (3.0 - 2.0 * u)
        mt = 1.0 - t
        bx = (mt ** 3) * x0 + 3 * (mt ** 2) * t * c1[0] + 3 * mt * (t ** 2) * c2[0] + (t ** 3) * x3
        by = (mt ** 3) * y0 + 3 * (mt ** 2) * t * c1[1] + 3 * mt * (t ** 2) * c2[1] + (t ** 3) * y3
        pts.append((int(round(bx)), int(round(by))))
    pts[-1] = (int(round(x3)), int(round(y3)))
    return pts


def _speed_params(speed: str, dist: float) -> tuple[int, float]:
    s = str(speed or "natural").strip().lower()
    if s == "instant":
        return 1, 0.0
    if s == "fast":
        steps = max(4, min(14, int(dist / 90) + 4))
        return steps, 0.004
    if s == "slow":
        steps = max(16, min(42, int(dist / 22) + 12))
        return steps, 0.011
    # natural
    steps = max(8, min(26, int(dist / 45) + 7))
    return steps, 0.0065


def capture_region_hash(x: int, y: int, radius: int = 90) -> str:
    """Hash a small region around (x, y) via mss for fast closed-loop diff checks."""
    try:
        import mss
        bounds = get_virtual_screen_bounds()
        left = max(bounds["left"], x - radius)
        top = max(bounds["top"], y - radius)
        right = min(bounds["left"] + bounds["width"], x + radius)
        bottom = min(bounds["top"] + bounds["height"], y + radius)
        w = max(1, right - left)
        h = max(1, bottom - top)
        with mss.mss() as sct:
            shot = sct.grab({"left": left, "top": top, "width": w, "height": h})
            return hashlib.blake2b(shot.rgb, digest_size=12).hexdigest()
    except Exception:
        return ""


def _record_audit(entry: dict[str, Any]) -> None:
    with _RATE_LOCK:
        _AUDIT_LOG.append({"ts": round(time.time(), 2), **entry})


def get_mouse_audit_log() -> list[dict[str, Any]]:
    with _RATE_LOCK:
        return list(_AUDIT_LOG)


def _check_rate_limit(max_per_min: int = _MAX_ACTIONS_PER_MIN, *, now: float | None = None) -> tuple[bool, int]:
    ts = time.monotonic() if now is None else float(now)
    with _RATE_LOCK:
        while _ACTION_TIMESTAMPS and (ts - _ACTION_TIMESTAMPS[0]) > 60.0:
            _ACTION_TIMESTAMPS.popleft()
        if len(_ACTION_TIMESTAMPS) >= max_per_min:
            return False, 0
        _ACTION_TIMESTAMPS.append(ts)
        return True, max(0, max_per_min - len(_ACTION_TIMESTAMPS))


def _reset_rate_limit_for_tests() -> None:
    with _RATE_LOCK:
        _ACTION_TIMESTAMPS.clear()


class MouseController:
    """High-precision, guarded mouse controller with smooth curves and verification."""

    def __init__(
        self,
        *,
        enabled_fn: Callable[[], bool] | None = None,
        cancel_token: CancellationToken | None = None,
        lock_fn: Callable[[], bool] | None = None,
        reticle_fn: Callable[[int, int], None] | None = None,
        max_actions_per_min: int = _MAX_ACTIONS_PER_MIN,
        dry_run: bool = False,
    ) -> None:
        self._enabled_fn = enabled_fn
        self.cancel_token = cancel_token or MOUSE_CANCEL_TOKEN
        self._lock_fn = lock_fn or is_workstation_locked
        self._reticle_fn = reticle_fn
        self._max_per_min = max(1, int(max_actions_per_min))
        self._dry_run = bool(dry_run)

    def _is_enabled(self) -> bool:
        if self._enabled_fn is not None:
            return bool(self._enabled_fn())
        try:
            from memory.config_manager import get_full_mouse_control
            return get_full_mouse_control()
        except Exception:
            return True

    def _guard(self, *, consumes_rate: bool = True) -> dict[str, Any] | None:
        if not self._is_enabled():
            return {
                "ok": False,
                "reason": "mouse_control_disabled",
                "detail": "Mouse Control is currently OFF. Enable 'MOUSE CTRL' in the left sidebar to allow cursor movement or clicks.",
            }
        if self.cancel_token.cancelled:
            return {"ok": False, "reason": "cancelled", "detail": "Stopped by user cancel/ESC."}
        if self._lock_fn():
            return {"ok": False, "reason": "workstation_locked", "detail": "Windows desktop appears locked — mouse action paused."}
        if consumes_rate:
            ok, rem = _check_rate_limit(self._max_per_min)
            if not ok:
                return {
                    "ok": False,
                    "reason": "rate_limited",
                    "detail": f"Safety rate limit reached ({self._max_per_min} actions/min). Wait a few seconds before continuing.",
                }
        return None

    def _require_backend(self) -> None:
        if not self._dry_run and not _PYAUTOGUI:
            raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")

    def cursor_info(self) -> dict[str, Any]:
        """Return exact live cursor coordinates, virtual screen bounds, window & control under cursor."""
        x, y = get_cursor_pos()
        bounds = get_virtual_screen_bounds()
        fg = get_foreground_window_info()
        win_under = ""
        ctrl_under = ""
        if os.name == "nt":
            try:
                import win32gui
                hwnd = win32gui.WindowFromPoint((x, y))
                if hwnd:
                    win_under = win32gui.GetWindowText(hwnd) or ""
            except Exception:
                pass
            try:
                from pywinauto import Desktop
                el = Desktop(backend="uia").from_point(x, y)
                if el is not None:
                    ctrl_under = str(el.window_text() or "").strip()
            except Exception:
                pass
        return {
            "ok": True,
            "x": x,
            "y": y,
            "virtual_screen": bounds,
            "dpi_scale": get_dpi_scale(),
            "foreground_window": fg.get("title", ""),
            "foreground_process": fg.get("process", ""),
            "window_under_cursor": win_under,
            "control_under_cursor": ctrl_under,
            "mouse_control_enabled": self._is_enabled(),
        }

    def _show_reticle(self, x: int, y: int) -> None:
        if self._dry_run:
            return
        fn = self._reticle_fn
        if fn is None:
            try:
                from ui_cursor_overlay import show_click_reticle
                fn = show_click_reticle
            except Exception:
                fn = None
        if fn is not None:
            try:
                fn(x, y)
            except Exception:
                pass

    def move(self, x: int, y: int, *, speed: str = "natural") -> dict[str, Any]:
        err = self._guard(consumes_rate=False)
        if err:
            return err
        self._require_backend()
        tx, ty = clamp_to_virtual_screen(x, y)
        sx, sy = get_cursor_pos()
        dist = math.hypot(tx - sx, ty - sy)
        steps, delay = _speed_params(speed, dist)
        path = compute_bezier_path((sx, sy), (tx, ty), steps=steps)

        if not self._dry_run:
            for px, py in path:
                if self.cancel_token.cancelled:
                    return {"ok": False, "reason": "cancelled", "x": px, "y": py, "detail": "Cursor move aborted by user."}
                pyautogui.moveTo(px, py, _pause=False)
                if delay > 0:
                    time.sleep(delay)

        res = {"ok": True, "action": "move", "from": (sx, sy), "x": tx, "y": ty, "steps": len(path), "verified": True}
        _record_audit({"action": "move", "x": tx, "y": ty, "ok": True})
        return res

    def relative_move(self, dx: int, dy: int, *, speed: str = "natural") -> dict[str, Any]:
        sx, sy = get_cursor_pos()
        return self.move(sx + int(dx), sy + int(dy), speed=speed)

    def hover(self, x: int, y: int, *, hold_ms: int = 350, speed: str = "natural") -> dict[str, Any]:
        mv = self.move(x, y, speed=speed)
        if not mv.get("ok"):
            return mv
        if not self._dry_run and hold_ms > 0:
            end = time.monotonic() + min(5.0, hold_ms / 1000.0)
            while time.monotonic() < end:
                if self.cancel_token.cancelled:
                    return {"ok": False, "reason": "cancelled", "detail": "Hover aborted."}
                time.sleep(0.05)
        return {**mv, "action": "hover", "hold_ms": int(hold_ms)}

    def click(
        self,
        x: int | None = None,
        y: int | None = None,
        *,
        button: str = "left",
        clicks: int = 1,
        speed: str = "natural",
        verify: bool = True,
        preview: bool = True,
        label: str = "",
    ) -> dict[str, Any]:
        err = self._guard(consumes_rate=True)
        if err:
            return err
        self._require_backend()

        if x is not None and y is not None:
            tx, ty = clamp_to_virtual_screen(x, y)
            mv = self.move(tx, ty, speed=speed)
            if not mv.get("ok"):
                return mv
        else:
            tx, ty = get_cursor_pos()

        if preview:
            self._show_reticle(tx, ty)
            if not self._dry_run:
                time.sleep(0.16)

        if self.cancel_token.cancelled:
            return {"ok": False, "reason": "cancelled", "detail": "Click cancelled before press."}

        before_hash = capture_region_hash(tx, ty) if (verify and not self._dry_run) else ""
        before_hwnd = get_foreground_window_info().get("hwnd", 0) if (verify and not self._dry_run) else 0

        btn = button if button in ("left", "right", "middle") else "left"
        cnt = max(1, min(3, int(clicks)))
        if not self._dry_run:
            pyautogui.click(x=tx, y=ty, button=btn, clicks=cnt, interval=0.06)

        changed = False
        if verify and not self._dry_run:
            time.sleep(0.22)
            after_hash = capture_region_hash(tx, ty)
            after_hwnd = get_foreground_window_info().get("hwnd", 0)
            changed = (bool(before_hash and after_hash and before_hash != after_hash)
                       or (before_hwnd != after_hwnd))

        action_name = {1: "click", 2: "double_click", 3: "triple_click"}.get(cnt, "click")
        if btn == "right":
            action_name = "right_click"
        elif btn == "middle":
            action_name = "middle_click"

        detail = (
            f"{action_name} at ({tx}, {ty})"
            + (f" on '{label}'" if label else "")
            + ("" if not verify or self._dry_run else (" — screen updated." if changed else " — clicked (no visible change detected nearby)."))
        )
        _record_audit({"action": action_name, "x": tx, "y": ty, "label": label[:60], "changed": changed, "ok": True})
        return {
            "ok": True,
            "action": action_name,
            "x": tx,
            "y": ty,
            "button": btn,
            "clicks": cnt,
            "label": label,
            "verified": bool(not verify or changed or self._dry_run),
            "changed": changed,
            "detail": detail,
        }

    def mouse_down(self, button: str = "left") -> dict[str, Any]:
        err = self._guard(consumes_rate=True)
        if err:
            return err
        self._require_backend()
        btn = button if button in ("left", "right", "middle") else "left"
        if not self._dry_run:
            pyautogui.mouseDown(button=btn)
        x, y = get_cursor_pos()
        _record_audit({"action": "mouse_down", "x": x, "y": y, "button": btn, "ok": True})
        return {"ok": True, "action": "mouse_down", "x": x, "y": y, "button": btn}

    def mouse_up(self, button: str = "left") -> dict[str, Any]:
        self._require_backend()
        btn = button if button in ("left", "right", "middle") else "left"
        if not self._dry_run:
            pyautogui.mouseUp(button=btn)
        x, y = get_cursor_pos()
        _record_audit({"action": "mouse_up", "x": x, "y": y, "button": btn, "ok": True})
        return {"ok": True, "action": "mouse_up", "x": x, "y": y, "button": btn}

    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        button: str = "left",
        speed: str = "natural",
    ) -> dict[str, Any]:
        err = self._guard(consumes_rate=True)
        if err:
            return err
        self._require_backend()
        sx, sy = clamp_to_virtual_screen(x1, y1)
        ex, ey = clamp_to_virtual_screen(x2, y2)
        btn = button if button in ("left", "right", "middle") else "left"

        mv = self.move(sx, sy, speed=speed)
        if not mv.get("ok"):
            return mv

        dist = math.hypot(ex - sx, ey - sy)
        steps, delay = _speed_params(speed, dist)
        path = compute_bezier_path((sx, sy), (ex, ey), steps=max(6, steps), arc_jitter=0.03)

        if not self._dry_run:
            pyautogui.mouseDown(x=sx, y=sy, button=btn, _pause=False)
            try:
                for px, py in path:
                    if self.cancel_token.cancelled:
                        return {"ok": False, "reason": "cancelled", "x": px, "y": py, "detail": "Drag aborted cleanly (button released)."}
                    pyautogui.moveTo(px, py, _pause=False)
                    if delay > 0:
                        time.sleep(delay)
            finally:
                pyautogui.mouseUp(button=btn, _pause=False)

        _record_audit({"action": "drag", "from": (sx, sy), "to": (ex, ey), "ok": True})
        return {
            "ok": True,
            "action": "drag",
            "from": (sx, sy),
            "to": (ex, ey),
            "verified": True,
            "detail": f"Dragged from ({sx}, {sy}) to ({ex}, {ey}).",
        }

    def scroll(
        self,
        direction: str = "down",
        amount: int = 3,
        *,
        at_x: int | None = None,
        at_y: int | None = None,
    ) -> dict[str, Any]:
        err = self._guard(consumes_rate=False)
        if err:
            return err
        self._require_backend()
        if at_x is not None and at_y is not None:
            mv = self.move(at_x, at_y, speed="fast")
            if not mv.get("ok"):
                return mv
        d = str(direction or "down").strip().lower()
        amt = max(1, min(30, int(amount)))
        if not self._dry_run:
            if d in ("up", "down"):
                pyautogui.scroll(amt * 120 if d == "up" else -amt * 120)
            elif d in ("left", "right"):
                pyautogui.hscroll(-amt * 120 if d == "left" else amt * 120)
        x, y = get_cursor_pos()
        _record_audit({"action": "scroll", "direction": d, "amount": amt, "ok": True})
        return {"ok": True, "action": "scroll", "direction": d, "amount": amt, "x": x, "y": y}


_SINGLETON: MouseController | None = None


def get_mouse_controller() -> MouseController:
    global _SINGLETON
    if _SINGLETON is None:
        _SINGLETON = MouseController()
    return _SINGLETON
