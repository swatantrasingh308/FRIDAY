"""
Smart Application & Window Launcher Tool for F.R.I.D.A.Y. (`open_app`).

Replaces unconditional launching with `core.smart_switcher.SmartSwitcher`:
  - Checks live MRU windows FIRST before ever spawning another process/window.
  - Restores minimized windows with SW_RESTORE without changing normal/maximized size.
  - Surfaces modal dialogs and reports FOCUS_BLOCKED instead of duplicating windows.
  - Routes browser tab & session operations through the Chrome companion bridge.
  - Respects explicit 'new window', 'new tab', 'previous window', 'previous tab',
    'reopen closed tab', project names, and profile hints (English / Hindi / Hinglish).
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import time

_SYSTEM = platform.system()


def _launch_macos(app_name: str) -> bool:
    for arg in (app_name, f"{app_name}.app"):
        try:
            r = subprocess.run(["open", "-a", arg], capture_output=True, timeout=8)
            if r.returncode == 0:
                time.sleep(0.8)
                return True
        except Exception:
            pass
    binary = shutil.which(app_name) or shutil.which(app_name.lower())
    if binary:
        try:
            subprocess.Popen([binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass
    return False


def _launch_linux(app_name: str) -> bool:
    binary = shutil.which(app_name) or shutil.which(app_name.lower().replace(" ", "-"))
    if binary:
        try:
            subprocess.Popen([binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass
    try:
        subprocess.run(["xdg-open", app_name], capture_output=True, timeout=5)
        return True
    except Exception:
        return False


def _is_self_app_target(app_name: str, intent_text: str) -> bool:
    targets = {"friday", "jarvis", "dimisi friday"}
    try:
        from memory.config_manager import get_assistant_name
        aname = (get_assistant_name() or "").strip().casefold()
        if aname:
            targets.add(aname)
    except Exception:
        pass
    low_app = (app_name or "").strip().casefold()
    low_int = (intent_text or "").strip().casefold()
    if low_app in targets:
        return True
    return any(low_int == f"{v} {t}" or low_int == t for v in ("open", "show", "launch", "focus", "wake", "wake up", "kholo") for t in targets)


def open_app(
    parameters=None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    app_name = str(params.get("app_name", "") or "").strip()
    intent_text = str(params.get("intent", "") or "").strip()
    project = str(params.get("project", "") or "").strip()
    tab_query = str(params.get("tab_query", "") or "").strip()
    profile = str(params.get("profile", "") or "").strip()
    explicit_new = bool(params.get("new_instance", False))
    utterance_id = str(params.get("utterance_id", "") or "").strip()

    if _is_self_app_target(app_name, intent_text) and not project and not tab_query:
        if player is not None and hasattr(player, "activate_window"):
            player.activate_window()
            return "F.R.I.D.A.Y. window is now open and active."
        if _SYSTEM == "Windows":
            from core.desktop_lifecycle import get_windows_desktop_dir, resolve_app_executable
            lnk = get_windows_desktop_dir() / "FRIDAY.lnk"
            try:
                import os as _os
                if lnk.is_file():
                    _os.startfile(str(lnk))
                    return "Opened F.R.I.D.A.Y. via Desktop shortcut."
                exe, args, cwd = resolve_app_executable()
                subprocess.Popen([exe, args] if args else [exe], cwd=cwd)
                return "Launched F.R.I.D.A.Y.."
            except Exception as e:
                return f"Could not open F.R.I.D.A.Y.: {e}"

    utterance = intent_text or (f"open {app_name}" if app_name else "")
    if not utterance:
        return "No application or window target provided."

    if _SYSTEM == "Windows":
        from core.smart_switcher import get_smart_switcher
        sw = get_smart_switcher()
        res = sw.execute(
            utterance=utterance,
            app_hint=app_name,
            utterance_id=utterance_id,
            explicit_new=explicit_new,
            project_hint=project,
            tab_hint=tab_query,
            profile_hint=profile,
        )
        if player:
            player.write_log(f"[open_app] {res.status}: {res.message}")
        if res.status == "FOCUS_BLOCKED":
            return f"FOCUS_BLOCKED: {res.message}"
        if res.status == "AMBIGUOUS" and res.candidates:
            names = ", ".join(c.get("title", "")[:40] for c in res.candidates[:4])
            return f"{res.message} Options: {names}"
        return res.message

    # macOS / Linux fallback
    target = app_name or intent_text
    if player:
        player.write_log(f"[open_app] {target}")
    fn = _launch_macos if _SYSTEM == "Darwin" else _launch_linux
    if fn(target):
        return f"Opened {target}."
    return f"Could not confirm that {target} launched."


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "open_app",
    "description": (
        "Smartly focuses an existing window/tab/project OR opens an app once if none is live. "
        "Supports English, Hindi, and Hinglish: 'open Chrome', 'Chrome pe wapas jao', "
        "'pichhli window kholo', 'switch to previous Chrome tab', 'open my Google Meet tab', "
        "'open the Kalesh project in Android Studio', 'open a new Chrome window', "
        "'new tab kholo', 'reopen the tab I just closed'. "
        "NEVER launches a duplicate copy when a usable window already exists."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {
                "type": "STRING",
                "description": "Target application name (e.g. 'Chrome', 'VS Code', 'Android Studio', 'File Explorer')"
            },
            "intent": {
                "type": "STRING",
                "description": "Full natural-language switching instruction preserving modifiers like 'new', 'previous', 'closed', 'left tab', 'meet tab', or project name"
            },
            "project": {
                "type": "STRING",
                "description": "Optional project/workspace name to match inside an IDE window"
            },
            "tab_query": {
                "type": "STRING",
                "description": "Optional browser tab title/domain query (e.g. 'meet.google.com')"
            },
            "profile": {
                "type": "STRING",
                "description": "Optional browser profile hint (e.g. 'work', 'personal')"
            },
            "new_instance": {
                "type": "BOOLEAN",
                "description": "Set true ONLY when the user explicitly requests a brand-new window"
            }
        },
        "required": ["app_name"]
    },
    "handler": open_app,
}
