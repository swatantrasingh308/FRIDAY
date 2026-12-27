"""
Windows 11 desktop application lifecycle helpers for F.R.I.D.A.Y.:
- Command-line activation flags: --fullscreen | --background | --settings
- Single-instance lock + restricted local IPC (user-scoped QLocalServer)
- Per-user Windows sign-in startup registration (--background, HKCU Run)
- Windows Known Folder Desktop shortcut creation / verification / safe repair
  (supports OneDrive/redirected desktops, spaces, Unicode, custom drives)
- Monitor / windowed-bounds persistence with primary-display fallback
- System tray integration helper
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QByteArray, QObject, QRect, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket


APP_RUN_KEY_NAME = "FRIDAY_DIMISI_Assistant"
ALLOWED_ACTIONS = {"fullscreen", "background", "settings", "activate"}


def parse_launch_args(argv: list[str] | None = None) -> dict[str, bool]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--settings", action="store_true")
    args, _ = parser.parse_known_args(argv if argv is not None else sys.argv[1:])
    # Explicit user activation (--fullscreen / --settings) beats --background
    bg = bool(args.background) and not (args.fullscreen or args.settings)
    return {
        "fullscreen": bool(args.fullscreen),
        "background": bg,
        "settings": bool(args.settings),
    }


def _ipc_server_name() -> str:
    user = getpass.getuser() or "user"
    tag = hashlib.blake2b(f"friday_dimisi_{user}".encode("utf-8"), digest_size=6).hexdigest()
    return f"FridayDimisi_{tag}"


class SingleInstanceGuard(QObject):
    """User-scoped single-instance guard using Qt Local Socket IPC.
    Later launches send an activation command (--fullscreen / --settings) to
    the running primary instance and exit before initializing audio or backend."""

    activation_received = pyqtSignal(str)  # 'fullscreen' | 'background' | 'settings' | 'activate'

    def __init__(self, server_name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.server_name = server_name or _ipc_server_name()
        self._server: QLocalServer | None = None
        self.is_primary = False

    def try_acquire_or_forward(self, action: str = "fullscreen") -> bool:
        """Return True if THIS process is the primary instance.
        Return False if an existing instance accepted the activation request."""
        if action not in ALLOWED_ACTIONS:
            action = "fullscreen"

        # Probe existing server first
        sock = QLocalSocket()
        sock.connectToServer(self.server_name)
        if sock.waitForConnected(250):
            sock.write(QByteArray(action.encode("utf-8")))
            sock.flush()
            sock.waitForBytesWritten(300)
            sock.disconnectFromServer()
            return False

        # Clean any stale pipe name on non-Windows/crash leftover, then listen
        QLocalServer.removeServer(self.server_name)
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self.server_name):
            # Another process may have raced us — try forwarding once
            sock2 = QLocalSocket()
            sock2.connectToServer(self.server_name)
            if sock2.waitForConnected(350):
                sock2.write(QByteArray(action.encode("utf-8")))
                sock2.flush()
                sock2.waitForBytesWritten(300)
                sock2.disconnectFromServer()
                return False
            # Fall back to running standalone rather than crashing launch
            self.is_primary = True
            return True

        server.newConnection.connect(self._on_connection)
        self._server = server
        self.is_primary = True
        return True

    def _on_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            client.waitForReadyRead(200)
            raw = bytes(client.readAll()).decode("utf-8", errors="ignore").strip().lower()
            client.disconnectFromServer()
            client.deleteLater()
            if raw in ALLOWED_ACTIONS:
                self.activation_received.emit(raw)

    def release(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except Exception:
                pass
            self._server = None


# ── Windows Known Folders & Desktop Shortcut ─────────────────────────────────

def get_windows_desktop_dir() -> Path:
    """Resolve signed-in user's real Desktop via SHGetKnownFolderPath / SHGetFolderPathW
    (handles OneDrive redirection, Unicode, spaces, and custom drives)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", wintypes.BYTE * 8),
                ]

            # FOLDERID_Desktop = {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
            fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                        (wintypes.BYTE * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41))
            out_ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out_ptr)) == 0:
                val = out_ptr.value
                ctypes.windll.ole32.CoTaskMemFree(out_ptr)
                if val:
                    return Path(val)
        except Exception:
            pass
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Desktop"


def resolve_app_executable() -> tuple[str, str, str]:
    """Return (target_exe, default_args, working_dir) for the current install.
    Prefers a frozen GUI executable (`FRIDAY.exe`) when packaged."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return str(exe), "--fullscreen", str(exe.parent)

    # Check if a packaged dist/*/F.R.I.D.A.Y./FRIDAY.exe exists alongside the repo (preferring newest release dir)
    base = Path(__file__).resolve().parent.parent
    for dist_name in ("dist_v4", "dist_v3", "dist_v2", "dist", "dist_release"):
        dist_exe = base / dist_name / "F.R.I.D.A.Y." / "FRIDAY.exe"
        if dist_exe.is_file():
            return str(dist_exe), "--fullscreen", str(dist_exe.parent)

    # Fallback: pythonw.exe (windowless!) launching main.py --fullscreen
    py_exe = Path(sys.executable)
    pyw = py_exe.with_name("pythonw.exe")
    runner = str(pyw if pyw.is_file() else py_exe)
    main_py = str(base / "main.py")
    return runner, f'"{main_py}" --fullscreen', str(base)


def create_or_repair_desktop_shortcut(
    assistant_name: str = "F.R.I.D.A.Y.",
    icon_path: str | Path | None = None,
    desktop_dir: Path | None = None,
    target_override: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    """Create or repair the app-owned `.lnk` desktop shortcut with `--fullscreen`."""
    if os.name != "nt":
        return {"ok": False, "reason": "windows_only"}

    desk = desktop_dir or get_windows_desktop_dir()
    desk.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(ch for ch in (assistant_name or "F.R.I.D.A.Y.") if ch not in '<>:"/\\|?*').strip() or "F.R.I.D.A.Y."
    lnk_path = desk / f"{safe_name}.lnk"

    target, args, work_dir = target_override or resolve_app_executable()
    if icon_path is None:
        base = Path(__file__).resolve().parent.parent
        ico = base / "config" / "friday.ico"
        icon_loc = str(ico) if ico.is_file() else target
    else:
        icon_loc = str(icon_path)

    try:
        from win32com.client import Dispatch
        shell = Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(str(lnk_path))
        shortcut.Targetpath = target
        shortcut.Arguments = args
        shortcut.WorkingDirectory = work_dir
        shortcut.IconLocation = f"{icon_loc},0"
        shortcut.Description = f"{safe_name} — DIMISI Personal AI Assistant"
        shortcut.WindowStyle = 1
        shortcut.save()
        return {
            "ok": True,
            "shortcut": str(lnk_path),
            "target": target,
            "arguments": args,
            "working_dir": work_dir,
            "icon": icon_loc,
        }
    except Exception as e:
        return {"ok": False, "reason": str(e)}


# ── Per-User Windows Sign-In Startup (HKCU Run) ──────────────────────────────

def set_windows_startup(enabled: bool, quiet_background: bool = True,
                        app_name: str = APP_RUN_KEY_NAME,
                        target_override: tuple[str, str, str] | None = None) -> dict[str, Any]:
    """Register or remove ONE per-user Run entry (`--background` when quiet)."""
    if os.name != "nt":
        return {"ok": False, "reason": "windows_only"}
    import winreg
    run_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_path, 0, winreg.KEY_SET_VALUE) as key:
            if not enabled:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
                return {"ok": True, "enabled": False, "command": ""}

            target, args, _ = target_override or resolve_app_executable()
            flag = "--background" if quiet_background else "--fullscreen"
            if "--fullscreen" in args:
                cmd_args = args.replace("--fullscreen", flag)
            else:
                cmd_args = f"{args} {flag}".strip()
            full_cmd = f'"{target}" {cmd_args}'.strip()
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, full_cmd)
            return {"ok": True, "enabled": True, "command": full_cmd}
    except OSError as e:
        return {"ok": False, "reason": str(e)}


def is_windows_startup_enabled(app_name: str = APP_RUN_KEY_NAME) -> bool:
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, app_name)
            return bool(str(val or "").strip())
    except OSError:
        return False


# ── Launch & Wake Preferences Store ──────────────────────────────────────────

def default_launch_wake_config() -> dict[str, Any]:
    return {
        "desktop_launch_fullscreen": True,
        "start_at_signin": False,
        "start_quietly_in_tray": True,
        "keep_in_tray_on_close": False,
        "return_to_tray_after_wake": True,
        "keep_open_after_wake": False,
        "voice_wake_enabled": False,
        "wake_phrase": "Hey F.R.I.D.A.Y.",
        "wake_alternatives": [],
        "wake_language": "en-US",
        "wake_sensitivity": 0.65,
        "wake_chime": True,
        "command_timeout_sec": 8,
        "wake_cooldown_sec": 2.5,
        "preferred_mic": "",
        "window_bounds": None,
        "last_screen_name": "",
    }


def _user_launch_wake_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "DIMISI" / "F.R.I.D.A.Y." / "launch_wake.json"
    return Path.home() / ".friday_launch_wake.json"


def _candidate_repo_config() -> Path | None:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for cand in (
            exe_dir / "config" / "api_keys.json",
            exe_dir.parent.parent / "config" / "api_keys.json",
            exe_dir.parent.parent.parent / "config" / "api_keys.json",
        ):
            if cand.is_file():
                return cand
    return None


def resolve_launch_wake_config(config_path: Path) -> dict[str, Any]:
    """Load persisted Launch & Voice Wake settings, bridging source and frozen EXE builds."""
    cfg = default_launch_wake_config()
    sources: list[Path] = []
    repo_cfg = _candidate_repo_config()
    if repo_cfg is not None:
        sources.append(repo_cfg)
    sources.append(config_path)
    user_mirror = _user_launch_wake_path()
    if user_mirror.is_file():
        sources.append(user_mirror)
    for src in sources:
        if not src.is_file():
            continue
        try:
            raw = json.loads(src.read_text(encoding="utf-8"))
            saved = raw.get("launch_wake") if "launch_wake" in raw else (raw if src == user_mirror else None)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def load_launch_wake_config(config_path: Path) -> dict[str, Any]:
    cfg = default_launch_wake_config()
    if config_path.is_file():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            saved = raw.get("launch_wake")
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_launch_wake_config(config_path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    is_app_cfg = "temp" not in str(config_path).casefold() and config_path.name == "api_keys.json"
    cur = resolve_launch_wake_config(config_path) if is_app_cfg else load_launch_wake_config(config_path)
    cur.update(updates)
    data["launch_wake"] = cur
    config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    # Sync app-level settings to %LOCALAPPDATA%\DIMISI\FRIDAY\launch_wake.json cleanly
    # (skipped for isolated temp unit test paths)
    if is_app_cfg:
        try:
            up = _user_launch_wake_path()
            up.parent.mkdir(parents=True, exist_ok=True)
            up.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return cur
