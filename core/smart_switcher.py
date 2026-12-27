"""
Smart Application Switching & MRU Window Manager for F.R.I.D.A.Y. (Part A).

Replaces unconditional app launching with:
  - Per-session global & per-app MRU window history
  - Pre-wake foreground window snapshot (ignores F.R.I.D.A.Y., splash, tray, overlays)
  - Real Windows out-of-context SetWinEventHook(EVENT_SYSTEM_FOREGROUND) listener
    with dedicated message pump and clean shutdown unhook
  - EnumWindows live reconciliation with PID + process creation-time validation
    to prevent stale/reused HWND mistakes
  - Modal dialog detection (surfaces blocking popup instead of opening a copy)
  - DWM cloaked check for windows on other virtual desktops
  - IsIconic + SW_RESTORE ONLY when minimized (preserves normal/maximized/snapped)
  - Per-target activation lock + utterance deduplication + pending-launch await
  - FOCUS_BLOCKED reporting with taskbar flash (NEVER launches a duplicate!)
  - Shared English / Hindi / Hinglish intent resolver
  - Optional Chrome companion bridge handoff for tab/session operations
"""

from __future__ import annotations

import collections
import ctypes
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


# ── Constants & App Identity Map ──────────────────────────────────────────────

SW_RESTORE = 9
GW_ENABLEDPOPUP = 6
DWMWA_CLOAKED = 14
EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
FLASHW_TRAY = 0x00000002
FLASHW_TIMERNOFG = 0x0000000C

APP_PROCESS_MAP: dict[str, tuple[str, ...]] = {
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "brave": ("brave.exe",),
    "opera": ("opera.exe",),
    "vscode": ("code.exe",),
    "vs code": ("code.exe",),
    "visual studio code": ("code.exe",),
    "code": ("code.exe",),
    "visual studio": ("devenv.exe",),
    "android studio": ("studio64.exe", "studio.exe"),
    "pycharm": ("pycharm64.exe", "pycharm.exe"),
    "intellij": ("idea64.exe", "idea.exe"),
    "webstorm": ("webstorm64.exe", "webstorm.exe"),
    "explorer": ("explorer.exe",),
    "file explorer": ("explorer.exe",),
    "files": ("explorer.exe",),
    "notepad": ("notepad.exe",),
    "terminal": ("windowsterminal.exe", "wt.exe"),
    "windows terminal": ("windowsterminal.exe", "wt.exe"),
    "cmd": ("cmd.exe",),
    "powershell": ("powershell.exe", "pwsh.exe"),
    "word": ("winword.exe",),
    "excel": ("excel.exe",),
    "powerpoint": ("powerpnt.exe",),
    "whatsapp": ("whatsapp.exe", "whatsapp.root.exe"),
    "telegram": ("telegram.exe",),
    "discord": ("discord.exe",),
    "slack": ("slack.exe",),
    "teams": ("ms-teams.exe", "teams.exe"),
    "zoom": ("zoom.exe",),
    "spotify": ("spotify.exe",),
    "vlc": ("vlc.exe",),
    "postman": ("postman.exe",),
    "obsidian": ("obsidian.exe",),
    "notion": ("notion.exe",),
    "calculator": ("calculatorapp.exe", "calc.exe"),
    "calc": ("calculatorapp.exe", "calc.exe"),
    "settings": ("systemsettings.exe",),
    "task manager": ("taskmgr.exe",),
    "paint": ("mspaint.exe",),
}

APP_LAUNCH_BIN: dict[str, str] = {
    "chrome": "chrome",
    "edge": "msedge",
    "firefox": "firefox",
    "brave": "brave",
    "vscode": "code",
    "android studio": "studio64.exe",
    "explorer": "explorer.exe",
    "notepad": "notepad.exe",
    "terminal": "wt.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
}

_BROWSER_IDS = {"chrome", "edge", "firefox", "brave", "opera"}
_IGNORED_CLASSES = {
    "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
    "Windows.UI.Core.CoreWindow", "TaskListThumbnailWnd", "MultitaskingViewFrame",
    "ForegroundStaging", "tooltips_class32", "Progman", "WorkerW",
    "DV2ControlHost", "TopLevelWindowForOverflowXamlIsland",
}


def canonical_app_id(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip().casefold())
    if not s:
        return ""
    if s in APP_PROCESS_MAP:
        return _norm_alias(s)
    # Match longest alias inside string
    for key in sorted(APP_PROCESS_MAP.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", s):
            return _norm_alias(key)
    return s.removesuffix(".exe")


def _norm_alias(key: str) -> str:
    if key in ("google chrome", "chrome"):
        return "chrome"
    if key in ("microsoft edge", "edge"):
        return "edge"
    if key in ("vscode", "vs code", "visual studio code", "code"):
        return "vscode"
    if key in ("file explorer", "files", "explorer"):
        return "explorer"
    if key in ("windows terminal", "terminal"):
        return "terminal"
    if key in ("calc", "calculator"):
        return "calculator"
    return key


def process_matches_app(process_name: str, app_id: str) -> bool:
    p = (process_name or "").strip().casefold()
    aid = canonical_app_id(app_id)
    if not p or not aid:
        return False
    expected = APP_PROCESS_MAP.get(aid)
    if expected:
        return p in expected
    return p.removesuffix(".exe") == aid.removesuffix(".exe") or aid in p


# ── Data Structures ───────────────────────────────────────────────────────────

@dataclass
class WindowRecord:
    hwnd: int
    pid: int
    create_time: float
    app_id: str
    process_name: str
    exe_path: str = ""
    title: str = ""  # In-memory only; never persist sensitive titles to logs!
    owner_hwnd: int = 0
    is_minimized: bool = False
    is_maximized: bool = False
    monitor_name: str = ""
    virtual_desktop_cloaked: bool = False
    last_active_ts: float = field(default_factory=time.monotonic)
    class_name: str = ""

    def redacted_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "pid": self.pid,
            "app_id": self.app_id,
            "process_name": self.process_name,
            "is_minimized": self.is_minimized,
            "is_maximized": self.is_maximized,
            "virtual_desktop_cloaked": self.virtual_desktop_cloaked,
            "monitor_name": self.monitor_name,
        }


@dataclass
class SwitchIntent:
    action: str  # focus_app | previous_window | new_window | new_tab | previous_tab | previous_tab_left | focus_tab | reopen_closed_tab | restore_session
    app_id: str = ""
    raw_query: str = ""
    tab_query: str = ""
    project_name: str = ""
    profile_hint: str = ""
    explicit_new: bool = False


@dataclass
class SwitchResult:
    ok: bool
    status: str  # FOCUSED | ALREADY_FOCUSED | RESTORED | LAUNCHED | FOCUS_BLOCKED | AMBIGUOUS | UNAVAILABLE | CONNECTOR_REQUIRED | DUPLICATE_IGNORED
    message: str
    window: WindowRecord | None = None
    modal_hwnd: int = 0
    candidates: list[dict[str, Any]] = field(default_factory=list)
    elapsed_ms: float = 0.0
    launched_new: bool = False
    clickable_hwnd: int = 0


# ── Shared English / Hindi / Hinglish Intent Resolver ─────────────────────────

def parse_switch_intent(utterance: str, default_app: str = "") -> SwitchIntent:
    """Resolve user request in English, Hindi, or Hinglish BEFORE launching anything.
    Explicit modifiers ('new', 'closed', 'previous', 'left', 'work profile', project
    names, 'meet tab') always take priority over generic open intent."""
    raw = (utterance or "").strip()
    low = re.sub(r"\s+", " ", raw.casefold())

    # Profile hint
    profile_hint = ""
    pm = re.search(r"\b(work|personal|office|home|school|dev)\s+profile\b", low)
    if pm:
        profile_hint = pm.group(1)

    # 1. Restore session
    if any(k in low for k in (
        "restore yesterday", "restore session", "restore previous session",
        "restore my browser session", "pichhla session", "purana session",
    )):
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="restore_session", app_id=app, raw_query=raw, profile_hint=profile_hint)

    # 2. Reopen closed tab
    if any(k in low for k in (
        "reopen", "closed tab", "just closed", "band hua tab", "band kiye tab",
        "closed page", "last closed", "restore tab", "wapas tab kholo",
    )):
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="reopen_closed_tab", app_id=app, raw_query=raw, profile_hint=profile_hint)

    # 3. Adjacent tab vs MRU previous tab
    if any(k in low for k in ("previous tab on the left", "tab on the left", "left tab", "baayein tab", "left wala tab")):
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="previous_tab_left", app_id=app, raw_query=raw, profile_hint=profile_hint)

    if any(k in low for k in ("previous tab", "last tab", "pichhla tab", "pichla tab", "previous chrome tab", "previous edge tab")):
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="previous_tab", app_id=app, raw_query=raw, profile_hint=profile_hint)

    # 4. Previous distinct user window across apps
    if any(k in low for k in (
        "previous window", "last window", "pichhli window", "pichli window",
        "go back to previous", "switch back", "wapas jao", "pehle wali window",
        "return to my previous", "back to the previous",
    )) and not _extract_explicit_app(low):
        return SwitchIntent(action="previous_window", raw_query=raw)

    # 5. Explicit new tab
    if any(k in low for k in ("new tab", "naya tab", "nayi tab", "open a new tab", "create tab")):
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="new_tab", app_id=app, raw_query=raw, profile_hint=profile_hint, explicit_new=True)

    # 6. Named Google Meet tab (never clicks Join!)
    if ("meet" in low and ("tab" in low or "google meet" in low or "call" in low)):
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="focus_tab", app_id=app, raw_query=raw, tab_query="meet.google.com", profile_hint=profile_hint)

    # 7. Explicit new window ("new window", "open a new Chrome window", "nayi Chrome window")
    if re.search(r"\b(new|nayi|naya|another|ek\s+aur)\b(?:\s+\w+){0,2}\s+\bwindow\b", low):
        app = _extract_explicit_app(low) or canonical_app_id(default_app) or "chrome"
        return SwitchIntent(action="new_window", app_id=app, raw_query=raw, profile_hint=profile_hint, explicit_new=True)

    # 8. Named project inside an IDE ("Open the Kalesh project in Android Studio")
    proj_m = re.search(
        r"(?:open|switch to|focus|kholo)?\s*(?:the\s+)?([a-z0-9_\-]+)\s+project\s+(?:in|inside|me|mein)\s+([a-z0-9\s]+)",
        low,
    )
    if proj_m:
        proj = proj_m.group(1).strip()
        app = canonical_app_id(proj_m.group(2).strip())
        return SwitchIntent(action="focus_app", app_id=app, project_name=proj, raw_query=raw, profile_hint=profile_hint)

    # 9. Generic named tab ("switch to youtube tab", "open github tab")
    tab_m = re.search(r"(?:open|switch to|focus|go to)\s+(?:the\s+|my\s+)?(.+?)\s+tab\b", low)
    if tab_m:
        tq = tab_m.group(1).strip()
        app = _extract_browser(low, default_app or "chrome")
        return SwitchIntent(action="focus_tab", app_id=app, tab_query=tq, raw_query=raw, profile_hint=profile_hint)

    # 10. Default: focus existing app window (or launch once if none exists)
    app = _extract_explicit_app(low) or canonical_app_id(default_app or raw)
    return SwitchIntent(action="focus_app", app_id=app, raw_query=raw, profile_hint=profile_hint)


def _extract_explicit_app(low: str) -> str:
    for key in sorted(APP_PROCESS_MAP.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(key)}\b", low):
            return _norm_alias(key)
    return ""


def _extract_browser(low: str, fallback: str = "chrome") -> str:
    for b in ("chrome", "edge", "firefox", "brave", "opera"):
        if re.search(rf"\b{b}\b", low):
            return b
    fb = canonical_app_id(fallback)
    return fb if fb in _BROWSER_IDS else "chrome"


# ── Native Win32 Helpers (safely mocked in unit tests) ────────────────────────

class _FLASHWINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("hwnd", ctypes.c_void_p),
        ("dwFlags", ctypes.c_uint),
        ("uCount", ctypes.c_uint),
        ("dwTimeout", ctypes.c_uint),
    ]


class Win32WindowBackend:
    """Real Windows desktop enumeration, validation, restore, and activation."""

    def __init__(self, self_pid: int | None = None) -> None:
        self.self_pid = self_pid if self_pid is not None else os.getpid()

    def _is_win(self) -> bool:
        return os.name == "nt"

    def build_record(self, hwnd: int, ts: float | None = None) -> WindowRecord | None:
        if not self._is_win() or not hwnd:
            return None
        try:
            import win32gui
            import win32process
            import psutil

            if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
                return None
            cls = win32gui.GetClassName(hwnd) or ""
            if cls in _IGNORED_CLASSES:
                return None
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if not title:
                return None
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid <= 0 or pid == self.self_pid:
                return None
            # Check cloaked state (Windows virtual desktops / hidden UWP shells)
            cloaked = False
            try:
                val = ctypes.c_int(0)
                hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    ctypes.c_void_p(hwnd), DWMWA_CLOAKED,
                    ctypes.byref(val), ctypes.sizeof(val),
                )
                if hr == 0 and val.value != 0:
                    cloaked = True
            except Exception:
                pass
            # Skip zero-size off-screen tool windows (unless minimized)
            is_min = bool(win32gui.IsIconic(hwnd))
            is_max = bool(win32gui.IsZoomed(hwnd))
            if not is_min:
                try:
                    l, t, r, b = win32gui.GetWindowRect(hwnd)
                    if (r - l) < 80 or (b - t) < 40:
                        return None
                except Exception:
                    return None
            # Check extended toolwindow style (skip transient popups/tooltips)
            try:
                ex_style = win32gui.GetWindowLong(hwnd, -20)  # GWL_EXSTYLE
                WS_EX_TOOLWINDOW = 0x00000080
                WS_EX_APPWINDOW = 0x00040000
                if (ex_style & WS_EX_TOOLWINDOW) and not (ex_style & WS_EX_APPWINDOW):
                    return None
            except Exception:
                pass
            proc = psutil.Process(pid)
            pname = proc.name()
            ctime = float(proc.create_time())
            try:
                exe = proc.exe()
            except Exception:
                exe = ""
            owner = 0
            try:
                owner = int(win32gui.GetWindow(hwnd, 4) or 0)  # GW_OWNER
            except Exception:
                pass
            mon_name = ""
            try:
                import win32api
                hmon = win32api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
                info = win32api.GetMonitorInfo(hmon)
                mon_name = str(info.get("Device", ""))
            except Exception:
                pass

            return WindowRecord(
                hwnd=int(hwnd),
                pid=int(pid),
                create_time=ctime,
                app_id=canonical_app_id(pname),
                process_name=pname,
                exe_path=exe,
                title=title,
                owner_hwnd=owner,
                is_minimized=is_min,
                is_maximized=is_max,
                monitor_name=mon_name,
                virtual_desktop_cloaked=cloaked,
                last_active_ts=ts if ts is not None else time.monotonic(),
                class_name=cls,
            )
        except Exception:
            return None

    def enumerate_windows(self) -> list[WindowRecord]:
        if not self._is_win():
            return []
        import win32gui
        records: list[WindowRecord] = []
        now = time.monotonic()

        def _cb(hwnd, _):
            rec = self.build_record(hwnd, ts=now)
            if rec is not None:
                records.append(rec)
            return True

        try:
            win32gui.EnumWindows(_cb, None)
        except Exception:
            pass
        return records

    def get_foreground_hwnd(self) -> int:
        if not self._is_win():
            return 0
        try:
            import win32gui
            return int(win32gui.GetForegroundWindow() or 0)
        except Exception:
            return 0

    def is_valid_record(self, rec: WindowRecord) -> bool:
        """Revalidate HWND + PID + process creation time to prevent handle reuse."""
        if not self._is_win() or rec.hwnd <= 0:
            return False
        try:
            import win32gui
            import win32process
            import psutil
            if not win32gui.IsWindow(rec.hwnd) or not win32gui.IsWindowVisible(rec.hwnd):
                return False
            _, pid = win32process.GetWindowThreadProcessId(rec.hwnd)
            if int(pid) != rec.pid:
                return False
            ctime = float(psutil.Process(pid).create_time())
            return abs(ctime - rec.create_time) < 1.5
        except Exception:
            return False

    def get_blocking_modal_hwnd(self, hwnd: int) -> int:
        """Return enabled modal popup owned by `hwnd`, if any (never spawns a copy)."""
        if not self._is_win() or not hwnd:
            return 0
        try:
            import win32gui
            popup = int(win32gui.GetWindow(hwnd, GW_ENABLEDPOPUP) or 0)
            if popup and popup != hwnd and win32gui.IsWindowVisible(popup):
                return popup
        except Exception:
            pass
        return 0

    def activate_window(self, hwnd: int, restore_only_if_minimized: bool = True) -> dict[str, Any]:
        """Restore ONLY if minimized (SW_RESTORE), bring forward, and verify actual
        foreground handle (or valid modal owner). Never uses Alt+Tab or mouse clicks."""
        if not self._is_win() or not hwnd:
            return {"ok": False, "status": "UNAVAILABLE", "fg_hwnd": 0}
        try:
            import win32gui
            modal = self.get_blocking_modal_hwnd(hwnd)
            target = modal or hwnd
            was_min = bool(win32gui.IsIconic(target))
            if restore_only_if_minimized and was_min:
                win32gui.ShowWindow(target, SW_RESTORE)
                time.sleep(0.05)

            try:
                win32gui.SetForegroundWindow(target)
            except Exception:
                pass
            time.sleep(0.05)

            fg = int(win32gui.GetForegroundWindow() or 0)
            if fg == target or fg == hwnd or (modal and fg == modal):
                return {
                    "ok": True,
                    "status": "RESTORED" if was_min else "FOCUSED",
                    "fg_hwnd": fg,
                    "modal_hwnd": modal,
                    "was_minimized": was_min,
                }

            # Fallback 2: attach Win32 foreground input thread cleanly (standard desktop apps)
            try:
                import win32process
                user32 = ctypes.windll.user32
                kernel32 = ctypes.windll.kernel32
                cur_tid = kernel32.GetCurrentThreadId()
                fg_tid = int(win32process.GetWindowThreadProcessId(fg)[0]) if fg else 0
                tgt_tid = int(win32process.GetWindowThreadProcessId(target)[0])
                att1 = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
                att2 = bool(tgt_tid and tgt_tid != cur_tid and user32.AttachThreadInput(cur_tid, tgt_tid, True))
                try:
                    user32.BringWindowToTop(target)
                    user32.SetWindowPos(target, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                    user32.SetWindowPos(target, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                    win32gui.SetForegroundWindow(target)
                finally:
                    if att2:
                        user32.AttachThreadInput(cur_tid, tgt_tid, False)
                    if att1:
                        user32.AttachThreadInput(cur_tid, fg_tid, False)
                time.sleep(0.05)
                fg2 = int(win32gui.GetForegroundWindow() or 0)
                if fg2 == target or fg2 == hwnd or (modal and fg2 == modal):
                    return {
                        "ok": True,
                        "status": "RESTORED" if was_min else "FOCUSED",
                        "fg_hwnd": fg2,
                        "modal_hwnd": modal,
                        "was_minimized": was_min,
                    }
            except Exception:
                pass

            # Windows denied SetForegroundWindow — flash taskbar, DO NOT launch duplicate!
            self.flash_taskbar(target)
            elev = self.get_process_elevation_mismatch(target)
            return {
                "ok": False,
                "status": "FOCUS_BLOCKED",
                "fg_hwnd": fg,
                "modal_hwnd": modal,
                "was_minimized": was_min,
                "uipi_elevated": elev,
            }
        except Exception as e:
            return {"ok": False, "status": "FOCUS_BLOCKED", "error": str(e), "fg_hwnd": 0}

    def get_process_elevation_mismatch(self, hwnd: int) -> bool:
        """Return True if target window runs at higher integrity (Admin/UAC) than F.R.I.D.A.Y.."""
        if not self._is_win() or not hwnd:
            return False
        try:
            import ctypes
            from ctypes import wintypes
            import win32process
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if not pid:
                return False
            # QueryProcessElevation via OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION = 0x1000)
            hproc = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not hproc:
                # Access denied on PROCESS_QUERY_LIMITED_INFORMATION implies higher privilege/PPL
                return True
            try:
                htok = wintypes.HANDLE()
                if ctypes.windll.advapi32.OpenProcessToken(hproc, 0x0008, ctypes.byref(htok)):
                    try:
                        elev = wintypes.DWORD(0)
                        cb = wintypes.DWORD(0)
                        ctypes.windll.advapi32.GetTokenInformation(
                            htok, 20, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(cb)
                        )
                        if elev.value and not ctypes.windll.shell32.IsUserAnAdmin():
                            return True
                    finally:
                        ctypes.windll.kernel32.CloseHandle(htok)
            finally:
                ctypes.windll.kernel32.CloseHandle(hproc)
        except Exception:
            pass
        return False

    def list_taskbar_buttons(self) -> list[dict[str, Any]]:
        """Enumerate visible Windows 11/10 taskbar buttons & bounding boxes via UIA."""
        items: list[dict[str, Any]] = []
        if not self._is_win():
            return items
        try:
            from pywinauto import Desktop
            trays = Desktop(backend="uia").windows(class_name="Shell_TrayWnd")
            if not trays:
                return items
            tray = trays[0]
            for ctrl in tray.descendants():
                try:
                    info = ctrl.element_info
                    if info.control_type not in ("Button", "MenuItem"):
                        continue
                    name = (info.name or "").strip()
                    if not name:
                        continue
                    rect = ctrl.rectangle()
                    if rect.width() < 12 or rect.height() < 12:
                        continue
                    items.append({
                        "name": name,
                        "control_type": info.control_type,
                        "left": int(rect.left),
                        "top": int(rect.top),
                        "right": int(rect.right),
                        "bottom": int(rect.bottom),
                        "cx": int((rect.left + rect.right) // 2),
                        "cy": int((rect.top + rect.bottom) // 2),
                    })
                except Exception:
                    continue
        except Exception:
            pass
        return items

    def click_taskbar_button(self, query: str, *, allow_cursor: bool = True) -> dict[str, Any]:
        """Simulate mouse cursor move + left-click on a matching Windows taskbar icon."""
        if not self._is_win():
            return {"ok": False, "reason": "windows_only"}
        if not allow_cursor:
            return {"ok": False, "reason": "cursor_control_disabled"}
        q = (query or "").strip().casefold()
        if not q:
            return {"ok": False, "reason": "empty_query"}
        buttons = self.list_taskbar_buttons()
        matches = [b for b in buttons if q in b["name"].casefold()]
        if not matches:
            return {"ok": False, "reason": f"No visible taskbar icon matches '{query}'.", "count": len(buttons)}
        btn = matches[0]
        cx, cy = btn["cx"], btn["cy"]
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.SetCursorPos(cx, cy)
            time.sleep(0.05)
            # MOUSEEVENTF_LEFTDOWN (0x0002) + MOUSEEVENTF_LEFTUP (0x0004)
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            time.sleep(0.03)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            time.sleep(0.08)
            return {
                "ok": True,
                "clicked": btn["name"],
                "coords": [cx, cy],
                "fg_hwnd": self.get_foreground_hwnd(),
            }
        except Exception as e:
            return {"ok": False, "reason": str(e)}

    def flash_taskbar(self, hwnd: int) -> None:
        if not self._is_win() or not hwnd:
            return
        try:
            fi = _FLASHWINFO(
                cbSize=ctypes.sizeof(_FLASHWINFO),
                hwnd=ctypes.c_void_p(hwnd),
                dwFlags=FLASHW_TRAY | FLASHW_TIMERNOFG,
                uCount=4,
                dwTimeout=0,
            )
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))
        except Exception:
            pass

    def launch_new(self, app_id: str, extra_args: list[str] | None = None) -> bool:
        """Launch an app ONCE cleanly via supported executable lookup (no Start Menu typing!)."""
        aid = canonical_app_id(app_id)
        bin_name = APP_LAUNCH_BIN.get(aid, app_id)
        if not bin_name:
            return False
        if ":" in bin_name and not Path(bin_name).exists():
            try:
                os.startfile(bin_name)  # type: ignore[attr-defined]
                return True
            except Exception:
                return False

        import shutil
        exe = shutil.which(bin_name)
        if not exe and self._is_win():
            # Try app_catalog for full Windows install paths (Android Studio, VS Code, Chrome, etc.)
            try:
                from windows_skills.app_catalog import AppCatalog
                cat = AppCatalog()
                found = cat.resolve(app_id)
                if found.get("status") == "found":
                    loc = str(found["app"].get("locator") or "")
                    if loc and Path(loc).exists():
                        exe = loc
            except Exception:
                pass
        if not exe:
            # Common direct Windows Chrome/Edge/Studio paths
            candidates = {
                "chrome": [
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
                ],
                "edge": [
                    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                ],
            }.get(aid, [])
            for c in candidates:
                if Path(c).is_file():
                    exe = c
                    break
        if not exe:
            return False
        try:
            args = list(extra_args or [])
            # On Windows, .cmd/.bat shims (e.g. code.cmd) must run through cmd.exe /c
            # (still strictly list-based — NO shell=True string injection!)
            if self._is_win() and exe.lower().endswith((".cmd", ".bat")):
                cmd = ["cmd.exe", "/c", exe] + args
            else:
                cmd = [exe] + args
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception as e:
            try:
                from core.logger import get_logger
                get_logger("smart_switcher").warning("launch_new failed for %s: %s", aid, e)
            except Exception:
                pass
            return False


# ── MRU Window Tracker with Out-of-Context SetWinEventHook ────────────────────

class MRUWindowTracker:
    """Tracks global and per-application MRU eligible windows in memory only."""

    def __init__(self, backend: Any | None = None, max_history: int = 32) -> None:
        self._lock = threading.RLock()
        self.backend = backend or Win32WindowBackend()
        self._max_history = max_history
        self._global_mru: collections.deque[WindowRecord] = collections.deque(maxlen=max_history)
        self._per_app_mru: dict[str, collections.deque[WindowRecord]] = {}
        self._pre_wake_snapshot: WindowRecord | None = None

        # WinEventHook thread state
        self._hook_thread: threading.Thread | None = None
        self._hook_thread_id: int = 0
        self._hook_handle: int = 0
        self._hook_proc_ref = None  # prevent GC of ctypes callback!
        self._running = False

    def record_focus(self, rec: WindowRecord | None) -> None:
        if rec is None or rec.hwnd <= 0:
            return
        with self._lock:
            self._global_mru = collections.deque(
                [r for r in self._global_mru if r.hwnd != rec.hwnd],
                maxlen=self._max_history,
            )
            self._global_mru.appendleft(rec)
            app_dq = self._per_app_mru.setdefault(rec.app_id, collections.deque(maxlen=16))
            app_dq = collections.deque([r for r in app_dq if r.hwnd != rec.hwnd], maxlen=16)
            app_dq.appendleft(rec)
            self._per_app_mru[rec.app_id] = app_dq

    def snapshot_pre_wake(self) -> WindowRecord | None:
        """Capture the foreground work window BEFORE F.R.I.D.A.Y. becomes foreground."""
        fg = self.backend.get_foreground_hwnd()
        rec = self.backend.build_record(fg) if fg else None
        if rec is not None:
            self.record_focus(rec)
            with self._lock:
                self._pre_wake_snapshot = rec
            return rec
        with self._lock:
            # Fallback to newest still-valid MRU entry
            for cand in self._global_mru:
                if self.backend.is_valid_record(cand):
                    self._pre_wake_snapshot = cand
                    return cand
        return None

    def get_pre_wake_snapshot(self) -> WindowRecord | None:
        with self._lock:
            if self._pre_wake_snapshot and self.backend.is_valid_record(self._pre_wake_snapshot):
                return self._pre_wake_snapshot
        return None

    def reconcile(self) -> list[WindowRecord]:
        """Reconcile in-memory MRU with live EnumWindows results."""
        live = self.backend.enumerate_windows()
        live_by_hwnd = {r.hwnd: r for r in live}
        with self._lock:
            new_global: collections.deque[WindowRecord] = collections.deque(maxlen=self._max_history)
            for old in self._global_mru:
                cur = live_by_hwnd.get(old.hwnd)
                if cur and cur.pid == old.pid and abs(cur.create_time - old.create_time) < 1.5:
                    cur.last_active_ts = old.last_active_ts
                    new_global.append(cur)
            seen = {r.hwnd for r in new_global}
            # Append live windows discovered cold-start (preserving EnumWindows Z-order)
            for cur in live:
                if cur.hwnd not in seen:
                    new_global.append(cur)
            self._global_mru = new_global

            # Rebuild per-app MRU preserving order
            self._per_app_mru.clear()
            for r in self._global_mru:
                self._per_app_mru.setdefault(r.app_id, collections.deque(maxlen=16)).append(r)

        # Ensure current foreground sits at front if it is an eligible work window
        fg = self.backend.get_foreground_hwnd()
        if fg and fg in live_by_hwnd:
            self.record_focus(live_by_hwnd[fg])
        return list(self._global_mru)

    def candidates_for_app(self, app_id: str, project_name: str = "") -> list[WindowRecord]:
        self.reconcile()
        aid = canonical_app_id(app_id)
        with self._lock:
            pool = [r for r in self._global_mru if process_matches_app(r.process_name, aid)]
        if project_name:
            pk = project_name.casefold()
            matched = [r for r in pool if pk in r.title.casefold()]
            return matched
        return pool

    def previous_distinct_window(self, exclude_hwnd: int = 0) -> WindowRecord | None:
        """Return the most recent eligible user window other than the current one."""
        self.reconcile()
        fg = self.backend.get_foreground_hwnd()
        with self._lock:
            # Prefer pre-wake snapshot if it's distinct from exclude_hwnd and valid
            snap = self._pre_wake_snapshot
            if snap and snap.hwnd != exclude_hwnd and self.backend.is_valid_record(snap):
                if fg == 0 or fg == exclude_hwnd or fg != snap.hwnd:
                    return snap
            for r in self._global_mru:
                if r.hwnd != exclude_hwnd and r.hwnd != fg and self.backend.is_valid_record(r):
                    return r
            # Fallback if fg wasn't in our list
            for r in self._global_mru:
                if r.hwnd != exclude_hwnd and self.backend.is_valid_record(r):
                    return r
        return None

    def start_win_event_hook(self) -> bool:
        """Start out-of-context EVENT_SYSTEM_FOREGROUND hook on a daemon thread."""
        if os.name != "nt" or self._running:
            return False
        self._running = True
        self._hook_thread = threading.Thread(target=self._hook_loop, daemon=True, name="FridayWinEventHook")
        self._hook_thread.start()
        return True

    def _hook_loop(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._hook_thread_id = kernel32.GetCurrentThreadId()

        WINEVENTPROC = ctypes.WINFUNCTYPE(
            None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
            ctypes.c_long, ctypes.c_long, wintypes.DWORD, wintypes.DWORD,
        )

        def _callback(_hWinEventHook, event, hwnd, _idObject, _idChild, _idEventThread, _dwmsEventTime):
            if event == EVENT_SYSTEM_FOREGROUND and hwnd:
                # Keep callback ultra-lightweight: build record & store in MRU
                try:
                    rec = self.backend.build_record(int(hwnd))
                    if rec is not None:
                        self.record_focus(rec)
                except Exception:
                    pass

        self._hook_proc_ref = WINEVENTPROC(_callback)
        self._hook_handle = user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND,
            0, self._hook_proc_ref, 0, 0,
            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
        )
        msg = wintypes.MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), 0, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook_handle:
            try:
                user32.UnhookWinEvent(self._hook_handle)
            except Exception:
                pass
            self._hook_handle = 0

    def stop(self) -> None:
        self._running = False
        if os.name == "nt" and self._hook_thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._hook_thread_id, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
        self._hook_thread_id = 0


# ── Orchestrator: SmartSwitcher ───────────────────────────────────────────────

class SmartSwitcher:
    """Single shared control flow for switching windows, browser tabs, and
    preventing duplicate application launches."""

    def __init__(
        self,
        tracker: MRUWindowTracker | None = None,
        chrome_bridge: Any | None = None,
        on_switched_away: Callable[[int], None] | None = None,
    ) -> None:
        self.tracker = tracker or MRUWindowTracker()
        self.chrome_bridge = chrome_bridge
        self.on_switched_away = on_switched_away

        self._locks_guard = threading.Lock()
        self._target_locks: dict[str, threading.Lock] = {}
        self._seen_utterances: collections.deque[str] = collections.deque(maxlen=64)
        self._pending_launches: dict[str, threading.Event] = {}

    def _get_lock(self, key: str) -> threading.Lock:
        with self._locks_guard:
            lk = self._target_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._target_locks[key] = lk
            return lk

    def execute(
        self,
        utterance: str,
        app_hint: str = "",
        utterance_id: str = "",
        is_interim: bool = False,
        explicit_new: bool = False,
        project_hint: str = "",
        tab_hint: str = "",
        profile_hint: str = "",
        launch_timeout_sec: float = 4.0,
    ) -> SwitchResult:
        t0 = time.perf_counter()

        # Ignore interim speech transcripts completely!
        if is_interim:
            return SwitchResult(False, "DUPLICATE_IGNORED", "Ignored interim transcript.")

        # Deduplicate final utterance IDs so multiple partials never double-launch
        if utterance_id:
            with self._locks_guard:
                if utterance_id in self._seen_utterances:
                    return SwitchResult(False, "DUPLICATE_IGNORED", "Duplicate utterance ignored.")
                self._seen_utterances.append(utterance_id)

        intent = parse_switch_intent(utterance, default_app=app_hint)
        if explicit_new and intent.action == "focus_app":
            intent.action = "new_window"
            intent.explicit_new = True
        if project_hint:
            intent.project_name = project_hint
        if tab_hint:
            intent.tab_query = tab_hint
            if intent.action == "focus_app":
                intent.action = "focus_tab"
        if profile_hint:
            intent.profile_hint = profile_hint

        lock_key = f"{intent.action}:{intent.app_id or 'global'}"
        lk = self._get_lock(lock_key)
        lk.acquire()
        try:
            res = self._execute_locked(intent, launch_timeout_sec=launch_timeout_sec)
            res.elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            if res.ok and res.window and self.on_switched_away:
                try:
                    self.on_switched_away(res.window.hwnd)
                except Exception:
                    pass
            return res
        finally:
            lk.release()

    def _execute_locked(self, intent: SwitchIntent, launch_timeout_sec: float) -> SwitchResult:
        # ── 1. Return to previous distinct user window ──────────────────────
        if intent.action == "previous_window":
            prev = self.tracker.previous_distinct_window(exclude_hwnd=0)
            if prev is None:
                return SwitchResult(False, "UNAVAILABLE", "No previous application window was observed yet.")
            return self._activate_record(prev)

        # ── 2. Browser tab & session commands (companion extension required) ──
        if intent.action in ("previous_tab", "previous_tab_left", "focus_tab", "new_tab", "reopen_closed_tab", "restore_session"):
            bridge = self.chrome_bridge
            if bridge is None or not bridge.is_connected():
                # Fallback: still switch cleanly to the browser window itself if focusing a tab!
                win_note = ""
                if intent.action in ("focus_tab", "previous_tab", "previous_tab_left"):
                    cands = self.tracker.candidates_for_app(intent.app_id or "chrome")
                    if cands:
                        self._activate_record(cands[0])
                        win_note = f" Focused existing {intent.app_id or 'Chrome'} window."
                return SwitchResult(
                    False, "CONNECTOR_REQUIRED",
                    f"Install and connect the F.R.I.D.A.Y. Chrome Companion extension for exact tab/session control "
                    f"({intent.action}).{win_note}",
                )
            return self._run_browser_command(intent, bridge)

        # ── 3. Explicit NEW window creation ─────────────────────────────────
        if intent.action == "new_window":
            aid = intent.app_id or "chrome"
            extra = ["--new-window"] if aid in _BROWSER_IDS else []
            ok = self.tracker.backend.launch_new(aid, extra_args=extra)
            if not ok:
                return SwitchResult(False, "UNAVAILABLE", f"Could not create a new {aid} window.")
            win = self._wait_for_window(aid, launch_timeout_sec)
            return SwitchResult(
                True, "LAUNCHED",
                f"Opened a new {aid} window.",
                window=win, launched_new=True,
            )

        # ── 4. Default: Focus existing MRU window BEFORE launching anything ─
        aid = intent.app_id
        if not aid:
            return SwitchResult(False, "UNAVAILABLE", "No application specified.")

        candidates = self.tracker.candidates_for_app(aid, project_name=intent.project_name)
        if candidates:
            # If multiple distinct projects match a named query, ask concisely
            if intent.project_name and len(candidates) > 1:
                distinct = list({c.title: c for c in candidates}.values())
                if len(distinct) > 1:
                    return SwitchResult(
                        False, "AMBIGUOUS",
                        f"Multiple {aid} windows match '{intent.project_name}'. Choose one.",
                        candidates=[{"hwnd": c.hwnd, "title": c.title} for c in distinct[:6]],
                    )
            return self._activate_record(candidates[0])

        # Named project requested but no matching live window exists: report honestly
        if intent.project_name:
            return SwitchResult(
                False, "UNAVAILABLE",
                f"No open {aid} window found for project '{intent.project_name}'.",
            )

        # Pending launch guard: if another call is already launching this app, await it
        with self._locks_guard:
            pend = self._pending_launches.get(aid)
            is_owner = pend is None
            if is_owner:
                pend = threading.Event()
                self._pending_launches[aid] = pend

        if not is_owner:
            pend.wait(timeout=launch_timeout_sec)
            after = self.tracker.candidates_for_app(aid)
            if after:
                return self._activate_record(after[0])
            return SwitchResult(False, "UNAVAILABLE", f"{aid} launch did not produce a usable window.")

        try:
            launched = self.tracker.backend.launch_new(aid)
            if not launched:
                return SwitchResult(False, "UNAVAILABLE", f"Could not find or launch {aid}.")
            win = self._wait_for_window(aid, launch_timeout_sec)
            if win is not None:
                self._activate_record(win)
                return SwitchResult(True, "LAUNCHED", f"Opened {aid}.", window=win, launched_new=True)
            return SwitchResult(
                False, "UNAVAILABLE",
                f"Launched {aid}, but no usable window appeared within {launch_timeout_sec:.0f}s.",
                launched_new=True,
            )
        finally:
            pend.set()
            with self._locks_guard:
                self._pending_launches.pop(aid, None)

    def _activate_record(self, rec: WindowRecord) -> SwitchResult:
        # Already focused? Touch nothing — preserve cursor, selection, scroll, tab!
        fg = self.tracker.backend.get_foreground_hwnd()
        modal = self.tracker.backend.get_blocking_modal_hwnd(rec.hwnd)
        if fg and (fg == rec.hwnd or (modal and fg == modal)):
            self.tracker.record_focus(rec)
            return SwitchResult(
                True, "ALREADY_FOCUSED",
                f"{rec.app_id} is already in focus.",
                window=rec, modal_hwnd=modal,
            )

        if rec.virtual_desktop_cloaked:
            # Do NOT silently drag windows across virtual desktops!
            act = self.tracker.backend.activate_window(rec.hwnd, restore_only_if_minimized=True)
            if act.get("ok"):
                self.tracker.record_focus(rec)
                return SwitchResult(
                    True, "FOCUSED",
                    f"Switched to {rec.app_id} (was on another virtual desktop).",
                    window=rec, modal_hwnd=int(act.get("modal_hwnd", 0)),
                )
            return SwitchResult(
                False, "FOCUS_BLOCKED",
                f"{rec.app_id} appears to be on another virtual desktop. Click to switch.",
                window=rec, clickable_hwnd=rec.hwnd,
            )

        act = self.tracker.backend.activate_window(rec.hwnd, restore_only_if_minimized=True)
        if act.get("ok"):
            self.tracker.record_focus(rec)
            st = str(act.get("status") or "FOCUSED")
            msg = (
                f"Switched to {rec.app_id} (modal dialog surfaced)."
                if act.get("modal_hwnd")
                else (f"Restored {rec.app_id}." if st == "RESTORED" else f"Switched to {rec.app_id}.")
            )
            return SwitchResult(
                True, st, msg, window=rec, modal_hwnd=int(act.get("modal_hwnd", 0)),
            )

        # Windows denied focus — NEVER launch another instance!
        return SwitchResult(
            False, "FOCUS_BLOCKED",
            f"Windows blocked focus switch to {rec.app_id}. Taskbar flashed — click to switch.",
            window=rec, clickable_hwnd=rec.hwnd, modal_hwnd=int(act.get("modal_hwnd", 0)),
        )

    def _wait_for_window(self, app_id: str, timeout_sec: float) -> WindowRecord | None:
        deadline = time.monotonic() + max(0.5, timeout_sec)
        while time.monotonic() < deadline:
            cands = self.tracker.candidates_for_app(app_id)
            if cands:
                return cands[0]
            time.sleep(0.15)
        return None

    def _run_browser_command(self, intent: SwitchIntent, bridge: Any) -> SwitchResult:
        resp = bridge.send_command(
            intent.action,
            query=intent.tab_query,
            profile_hint=intent.profile_hint,
        )
        if not resp.get("ok"):
            status = str(resp.get("status") or "UNAVAILABLE")
            return SwitchResult(
                False, status,
                str(resp.get("message") or f"Tab operation '{intent.action}' failed."),
                candidates=list(resp.get("candidates") or []),
            )
        # Focus the matching native browser window without reloading/creating extras
        cands = self.tracker.candidates_for_app(intent.app_id or "chrome")
        win = cands[0] if cands else None
        if win is not None:
            self._activate_record(win)
        return SwitchResult(True, "FOCUSED", str(resp.get("message") or "Switched browser tab."), window=win)


# ── Process-wide singleton accessor ───────────────────────────────────────────

_GLOBAL_SWITCHER: SmartSwitcher | None = None


def get_smart_switcher() -> SmartSwitcher:
    global _GLOBAL_SWITCHER
    if _GLOBAL_SWITCHER is None:
        _GLOBAL_SWITCHER = SmartSwitcher()
    return _GLOBAL_SWITCHER
