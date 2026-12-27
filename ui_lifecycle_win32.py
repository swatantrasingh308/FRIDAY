"""
Modular Win32 native event helpers for F.R.I.D.A.Y.:
  - Registers WTS session notifications (detects Win+L / workstation lock)
  - Handles WM_POWERBROADCAST (detects Sleep / Suspend)
  - Registers global Ctrl+Alt+S hotkey for unmistakable "Stop All Listening"
  - Cleanly unregisters everything on shutdown.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

WM_HOTKEY = 0x0312
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x0007
NOTIFY_FOR_THIS_SESSION = 0

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_S = 0x53
HOTKEY_STOP_ALL_ID = 0x4A53  # 'JS'


class Win32LifecycleHooks:
    """Attach to a PyQt6 QWidget HWND to receive lock/sleep & Stop-All hotkey."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = int(hwnd) if hwnd else 0
        self.wts_registered = False
        self.hotkey_registered = False

    def register(self) -> dict[str, bool]:
        if os.name != "nt" or not self.hwnd:
            return {"wts": False, "hotkey": False}
        try:
            ok = ctypes.windll.wtsapi32.WTSRegisterSessionNotification(
                wintypes.HWND(self.hwnd), NOTIFY_FOR_THIS_SESSION
            )
            self.wts_registered = bool(ok)
        except Exception:
            self.wts_registered = False
        try:
            ok = ctypes.windll.user32.RegisterHotKey(
                wintypes.HWND(self.hwnd),
                HOTKEY_STOP_ALL_ID,
                MOD_CONTROL | MOD_ALT | MOD_NOREPEAT,
                VK_S,
            )
            self.hotkey_registered = bool(ok)
        except Exception:
            self.hotkey_registered = False
        return {"wts": self.wts_registered, "hotkey": self.hotkey_registered}

    def unregister(self) -> None:
        if os.name != "nt" or not self.hwnd:
            return
        if self.wts_registered:
            try:
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(wintypes.HWND(self.hwnd))
            except Exception:
                pass
            self.wts_registered = False
        if self.hotkey_registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(self.hwnd), HOTKEY_STOP_ALL_ID)
            except Exception:
                pass
            self.hotkey_registered = False


def parse_native_event(event_type: bytes | str, message) -> str:
    """Return 'lock_or_sleep' | 'stop_all' | '' from Qt nativeEvent payload."""
    if os.name != "nt":
        return ""
    if event_type not in (b"windows_generic_MSG", "windows_generic_MSG"):
        return ""
    try:
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_LOCK:
            return "lock_or_sleep"
        if msg.message == WM_POWERBROADCAST and msg.wParam == PBT_APMSUSPEND:
            return "lock_or_sleep"
        if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_STOP_ALL_ID:
            return "stop_all"
    except Exception:
        pass
    return ""
