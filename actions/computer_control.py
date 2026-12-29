#computer_control.py
import io
import json
import platform
import re
import string
import subprocess
import sys

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}
import time
import random
from pathlib import Path

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE    = 0.05
    _PYAUTOGUI = True
except ImportError:
    _PYAUTOGUI = False

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _platform_os() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def _get_os() -> str:
    return _load_config().get("os_system", _platform_os()).lower()


def _get_api_key() -> str:
    try:
        from memory.config_manager import get_gemini_key
        k = get_gemini_key()
        if k:
            return k
    except Exception:
        pass
    return _load_config().get("gemini_api_key", "")

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = Path.home() / "Desktop" / "friday_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")

_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity fields from canonical long-term memory (safe across source & EXE)."""
    try:
        from memory.memory_manager import load_memory
        data = load_memory()
        identity = data.get("identity", {})
        return {k: v.get("value", "") if isinstance(v, dict) else str(v) for k, v in identity.items()}
    except Exception:
        pass
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}

def _type(text: str, interval: float = 0.03) -> str:
    _require_pyautogui()
    time.sleep(0.3)
    pyautogui.typewrite(text, interval=interval)
    return f"Typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _smart_type(text: str, clear_first: bool = True) -> str:
    _require_pyautogui()
    if clear_first:
        _clear_field()
        time.sleep(0.1)

    if len(text) > 20 and _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Smart-typed (clipboard): {text[:60]}{'…' if len(text) > 60 else ''}"

    pyautogui.typewrite(text, interval=0.04)
    return f"Smart-typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _click(x=None, y=None, button: str = "left", clicks: int = 1, *, speed: str = "natural", verify: bool = True, preview: bool = True, label: str = "") -> str:
    from core.mouse_controller import get_mouse_controller, MOUSE_CANCEL_TOKEN
    MOUSE_CANCEL_TOKEN.reset()
    res = get_mouse_controller().click(
        x=int(x) if x is not None else None,
        y=int(y) if y is not None else None,
        button=button,
        clicks=clicks,
        speed=speed,
        verify=verify,
        preview=preview,
        label=label,
    )
    if not res.get("ok"):
        return res.get("detail") or f"Click failed ({res.get('reason')})."
    return res.get("detail") or "Clicked."


def _hotkey(*keys) -> str:
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3, *, at_x=None, at_y=None) -> str:
    from core.mouse_controller import get_mouse_controller, MOUSE_CANCEL_TOKEN
    MOUSE_CANCEL_TOKEN.reset()
    res = get_mouse_controller().scroll(
        direction=direction,
        amount=int(amount),
        at_x=int(at_x) if at_x is not None else None,
        at_y=int(at_y) if at_y is not None else None,
    )
    if not res.get("ok"):
        return res.get("detail") or f"Scroll failed ({res.get('reason')})."
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.3, *, speed: str = "natural") -> str:
    from core.mouse_controller import get_mouse_controller, MOUSE_CANCEL_TOKEN
    MOUSE_CANCEL_TOKEN.reset()
    eff_speed = speed if speed else ("fast" if duration <= 0.1 else "natural")
    res = get_mouse_controller().move(int(x), int(y), speed=eff_speed)
    if not res.get("ok"):
        return res.get("detail") or f"Move failed ({res.get('reason')})."
    return f"Mouse → ({res['x']}, {res['y']})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5, *, button: str = "left", speed: str = "natural") -> str:
    from core.mouse_controller import get_mouse_controller, MOUSE_CANCEL_TOKEN
    MOUSE_CANCEL_TOKEN.reset()
    res = get_mouse_controller().drag(int(x1), int(y1), int(x2), int(y2), button=button, speed=speed)
    if not res.get("ok"):
        return res.get("detail") or f"Drag failed ({res.get('reason')})."
    return res.get("detail") or f"Dragged ({x1},{y1}) → ({x2},{y2})"


def _clipboard_get() -> str:
    if _PYPERCLIP:
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied — pyperclip unavailable for read)"


def _clipboard_paste(text: str) -> str:
    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        _require_pyautogui()
        paste_key = "command" if _get_os() == "mac" else "ctrl"
        pyautogui.hotkey(paste_key, "v")
        return f"Pasted: {text[:60]}{'…' if len(text) > 60 else ''}"
    return "pyperclip not available"


def _screenshot(save_path: str | None = None) -> str:
    _require_pyautogui()
    path = _safe_screenshot_path(save_path)
    img  = pyautogui.screenshot()
    img.save(str(path))
    return f"Screenshot saved: {path}"


def _clear_field() -> str:
    _require_pyautogui()
    select_key = "command" if _get_os() == "mac" else "ctrl"
    pyautogui.hotkey(select_key, "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    return "Field cleared"

def _focus_window(title: str) -> str:
    title = str(title or "").strip()
    if not title:
        return "A window title is required."

    os_name = _get_os()

    if os_name == "windows":
        try:
            from core.smart_switcher import get_smart_switcher
            sw = get_smart_switcher()
            wins = sw.tracker.refresh()
            low_q = title.casefold()
            matched = [w for w in wins if low_q in (w.title or "").casefold() or low_q in (w.app_id or "").casefold()]
            if matched:
                res = sw._activate_record(matched[0])
                if res.ok:
                    return f"Focused window: {matched[0].title or matched[0].app_id}"
                if res.status == "FOCUS_BLOCKED":
                    try:
                        from memory.config_manager import get_allow_taskbar_mouse_control
                        if get_allow_taskbar_mouse_control():
                            clk = sw.tracker.backend.click_taskbar_button(title, allow_cursor=True)
                            if clk.get("ok"):
                                return f"Switched via taskbar click: {clk['clicked']} at {clk['coords']}"
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            import pygetwindow

            windows = pygetwindow.getWindowsWithTitle(title)
            if not windows:
                return f"No window title matched '{title}'."
            windows[0].activate()
            time.sleep(0.3)
            return f"Focused window: {windows[0].title}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        try:
            subprocess.run(
                [
                    "osascript", "-e",
                    "on run argv\n"
                    "set targetName to item 1 of argv\n"
                    "tell application \"System Events\" to set frontmost of "
                    "(first process whose name contains targetName) to true\n"
                    "end run",
                    title,
                ],
                capture_output=True, text=True, timeout=5, check=True,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
            return f"No window title matched '{title}'."
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"


def _list_windows() -> str:
    try:
        import pygetwindow

        titles = sorted({title.strip() for title in pygetwindow.getAllTitles() if title.strip()})
        if titles:
            return "Open windows:\n" + "\n".join(f"- {title}" for title in titles[:60])
    except Exception as e:
        if platform.system() != "Linux":
            return f"Could not enumerate windows: {e}"

    if platform.system() == "Linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-l"], capture_output=True, text=True, timeout=5, check=True,
            )
            titles = [line.split(None, 3)[-1] for line in result.stdout.splitlines() if line.strip()]
            if titles:
                return "Open windows:\n" + "\n".join(f"- {title}" for title in titles[:60])
            return "No titled windows are open."
        except FileNotFoundError:
            try:
                listing = subprocess.run(
                    ["xdotool", "search", "--onlyvisible", "--name", "."],
                    capture_output=True, text=True, timeout=5, check=False,
                )
                window_ids = listing.stdout.splitlines()
                titles = []
                for window_id in window_ids[:60]:
                    result = subprocess.run(
                        ["xdotool", "getwindowname", window_id],
                        capture_output=True, text=True, timeout=3, check=False,
                    )
                    title = result.stdout.strip()
                    if result.returncode == 0 and title:
                        titles.append(title)
                return ("Open windows:\n" + "\n".join(f"- {title}" for title in titles)
                        if titles else "No titled windows are open.")
            except FileNotFoundError:
                return "Window listing on Linux requires pygetwindow, wmctrl, or xdotool."
            except Exception as e:
                return f"Could not enumerate windows with xdotool: {e}"
        except subprocess.CalledProcessError as e:
            return f"Could not enumerate windows: {e.stderr.strip() or e}"
        except Exception as e:
            return f"Could not enumerate windows: {e}"

    if platform.system() == "Darwin":
        script = (
            "tell application \"System Events\"\n"
            "set windowNames to {}\n"
            "repeat with proc in (every process whose background only is false)\n"
            "try\n"
            "repeat with win in windows of proc\n"
            "set end of windowNames to ((name of proc as text) & \" — \" & (name of win as text))\n"
            "end repeat\n"
            "end try\n"
            "end repeat\n"
            "end tell\n"
            "set AppleScript's text item delimiters to linefeed\n"
            "return windowNames as text"
        )
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True, timeout=8, check=True,
            )
            titles = [line.strip() for line in result.stdout.splitlines() if line.strip()]
            return ("Open windows:\n" + "\n".join(f"- {title}" for title in titles[:60])
                    if titles else "No titled windows are open.")
        except Exception as e:
            return f"Could not enumerate windows on macOS: {e}"

    return "No titled windows found, or this window manager does not expose them."


def _window_controls(title: str) -> str:
    title = str(title or "").strip()
    if not title:
        return "A window title is required."
    if platform.system() != "Windows":
        return "UI Automation control inspection is currently supported on Windows only."

    try:
        from pywinauto import Desktop

        matches = Desktop(backend="uia").windows(title_re=f".*{re.escape(title)}.*")
        if not matches:
            return f"No window title matched '{title}'."
        window = matches[0]
        controls = []
        for control in window.descendants():
            info = control.element_info
            name = (info.name or "").strip()
            kind = (info.control_type or "").strip()
            if name or kind:
                controls.append(f"{kind}: {name or '(unnamed)'}")
            if len(controls) >= 60:
                break
        if not controls:
            return f"No named UI controls were found in '{window.window_text()}'."
        return f"Controls in '{window.window_text()}':\n" + "\n".join(f"- {item}" for item in controls)
    except ImportError:
        return "Windows UI Automation requires pywinauto. Run: python -m pip install pywinauto"
    except Exception as e:
        return f"Could not inspect controls in '{title}': {e}"


def _click_window_control(title: str, control_name: str) -> str:
    title = str(title or "").strip()
    control_name = str(control_name or "").strip()
    if not title or not control_name:
        return "Both a window title and a control name are required."
    if platform.system() != "Windows":
        return "UI Automation control clicking is currently supported on Windows only."

    clickable_types = {"Button", "CheckBox", "RadioButton", "TabItem", "MenuItem", "Hyperlink"}
    try:
        from pywinauto import Desktop

        matches = Desktop(backend="uia").windows(title_re=f".*{re.escape(title)}.*")
        if not matches:
            return f"No window title matched '{title}'."
        window = matches[0]
        candidates = [
            item for item in window.descendants()
            if item.element_info.control_type in clickable_types
            and item.element_info.name
        ]
        exact = [item for item in candidates if item.element_info.name.casefold() == control_name.casefold()]
        found = exact or [
            item for item in candidates
            if control_name.casefold() in item.element_info.name.casefold()
        ]
        if not found:
            return f"No clickable control named '{control_name}' was found in '{window.window_text()}'."
        selected = found[0]
        selected_name = selected.element_info.name
        selected_type = selected.element_info.control_type
        message = f"Clicked {selected_type} '{selected_name}' in '{window.window_text()}'."
        if re.search(r"\b(install|uninstall|delete|remove|allow|accept|agree|purchase|buy)\b",
                     selected_name, re.IGNORECASE):
            from core import confirm

            pending = confirm.pending_title()
            if pending:
                return f"Confirmation already pending for: {pending}. Complete or cancel it first."
            return confirm.request(
                key="window-control",
                title=f"Confirm '{selected_name}'",
                detail=f"Click {selected_type} '{selected_name}' in window '{window.window_text()}'.",
                run=lambda: _confirm_window_control(selected, message),
            )
        selected.click_input()
        return message
    except ImportError:
        return "Windows UI Automation requires pywinauto. Run: python -m pip install pywinauto"
    except Exception as e:
        return f"Could not click '{control_name}' in '{title}': {e}"


def _confirm_window_control(control, message: str) -> str:
    try:
        control.click_input()
        return message
    except Exception as e:
        return f"Could not click the confirmed control: {e}"


def _screen_find(description: str, window_title: str = "") -> dict | None:
    try:
        from core.screen_grounding import locate_element
        return locate_element(description, window_title=window_title, refine=True)
    except Exception as e:
        print(f"[ComputerControl] ⚠️ screen_find failed: {e}")
        return None

def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for all computer control actions.

    parameters keys (all optional unless noted):
      action        : (required) one of the actions listed below
      text          : text to type or paste
      x, y          : screen coordinates
      button        : 'left' | 'right' (default: left)
      keys          : hotkey string, e.g. 'ctrl+c'
      key           : single key name, e.g. 'enter'
      direction     : 'up' | 'down' | 'left' | 'right'
      amount        : scroll amount (default: 3)
      seconds       : wait duration
      title         : window title fragment for focus_window
      description   : natural-language element description for screen_find/click
      type          : data type for random_data
      field         : memory field name for user_data
      clear_first   : bool, clear field before typing (default: true)
      path          : save path for screenshot (must be inside home dir)

    Actions:
      type          — type text at cursor
      smart_type    — clear field + type (clipboard-backed)
      click         — left click
      double_click  — double left click
      right_click   — right click
      move          — move mouse
      drag          — click-drag between two points
      hotkey        — key combination
      press         — single key
      scroll        — scroll the wheel
      copy          — read clipboard
      paste         — write + paste clipboard
      screenshot    — capture screen (safe path only)
      wait          — sleep N seconds
      clear_field   — select-all + delete
      focus_window  — bring window to foreground
      list_windows  — list titled open windows
      window_controls — inspect controls in a Windows installer/dialog
      click_window_control — click a named button or other clickable control
      screen_find   — AI element finder (returns x,y)
      screen_click  — AI element finder + click
      random_data   — generate fake form data
      user_data     — pull real data from memory
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    if player:
        player.write_log(f"[Computer] {action}")

    print(f"[ComputerControl] ▶ {action}  {params}")

    try:

        if action == "type":
            return _type(params.get("text", ""))

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
            )

        if action == "cursor_info":
            from core.mouse_controller import get_mouse_controller
            info = get_mouse_controller().cursor_info()
            vs = info["virtual_screen"]
            return (
                f"Cursor at ({info['x']}, {info['y']}) [screen {vs['width']}×{vs['height']}, "
                f"DPI {info['dpi_scale']}x, mouse_ctrl={'ON' if info['mouse_control_enabled'] else 'OFF'}] "
                f"| Foreground: '{info['foreground_window']}' ({info['foreground_process']}) "
                f"| Under cursor: '{info['window_under_cursor']}'"
                + (f" / control '{info['control_under_cursor']}'" if info["control_under_cursor"] else "")
            )

        if action in ("click", "left_click"):
            return _click(
                params.get("x"), params.get("y"),
                params.get("button", "left"), int(params.get("clicks", 1)),
                speed=params.get("speed", "natural"),
                verify=bool(params.get("verify", True)),
                preview=bool(params.get("preview", True)),
                label=str(params.get("description", "")),
            )

        if action == "double_click":
            return _click(params.get("x"), params.get("y"), "left", 2, speed=params.get("speed", "natural"), verify=bool(params.get("verify", True)), preview=bool(params.get("preview", True)))

        if action == "triple_click":
            return _click(params.get("x"), params.get("y"), "left", 3, speed=params.get("speed", "natural"), verify=bool(params.get("verify", True)), preview=bool(params.get("preview", True)))

        if action == "right_click":
            return _click(params.get("x"), params.get("y"), "right", 1, speed=params.get("speed", "natural"), verify=bool(params.get("verify", True)), preview=bool(params.get("preview", True)))

        if action == "middle_click":
            return _click(params.get("x"), params.get("y"), "middle", 1, speed=params.get("speed", "natural"), verify=bool(params.get("verify", True)), preview=bool(params.get("preview", True)))

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)), speed=params.get("speed", "natural"))

        if action == "relative_move":
            from core.mouse_controller import get_mouse_controller, MOUSE_CANCEL_TOKEN
            MOUSE_CANCEL_TOKEN.reset()
            res = get_mouse_controller().relative_move(int(params.get("dx", 0)), int(params.get("dy", 0)), speed=params.get("speed", "natural"))
            return f"Mouse → ({res['x']}, {res['y']})" if res.get("ok") else (res.get("detail") or "Relative move failed.")

        if action == "hover":
            from core.mouse_controller import get_mouse_controller, MOUSE_CANCEL_TOKEN
            MOUSE_CANCEL_TOKEN.reset()
            res = get_mouse_controller().hover(int(params.get("x", 0)), int(params.get("y", 0)), hold_ms=int(params.get("hold_ms", 350)), speed=params.get("speed", "natural"))
            return f"Hovering at ({res['x']}, {res['y']})" if res.get("ok") else (res.get("detail") or "Hover failed.")

        if action == "mouse_down":
            from core.mouse_controller import get_mouse_controller
            res = get_mouse_controller().mouse_down(params.get("button", "left"))
            return f"Mouse button held ({res.get('button')})" if res.get("ok") else (res.get("detail") or "mouse_down failed.")

        if action == "mouse_up":
            from core.mouse_controller import get_mouse_controller
            res = get_mouse_controller().mouse_up(params.get("button", "left"))
            return f"Mouse button released ({res.get('button')})" if res.get("ok") else (res.get("detail") or "mouse_up failed.")

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
                button=params.get("button", "left"),
                speed=params.get("speed", "natural"),
            )

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
                at_x=params.get("x"),
                at_y=params.get("y"),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "screen_find":
            hit = _screen_find(params.get("description", ""), window_title=params.get("title", ""))
            if hit:
                return f"{hit['x']},{hit['y']} (tier={hit['tier']}, label='{hit['label']}', conf={hit['confidence']})"
            return "NOT_FOUND"

        if action in ("screen_click", "smart_click"):
            desc = str(params.get("description", "") or params.get("control_name", "")).strip()
            if not desc:
                return "Please provide a description of what to click."
            hit = _screen_find(desc, window_title=params.get("title", ""))
            if not hit:
                return f"Element not found on screen: '{desc}'."
            label = str(hit.get("label") or desc)
            tx, ty = int(hit["x"]), int(hit["y"])
            btn = params.get("button", "left")
            cnt = int(params.get("clicks", 1))
            from core.mouse_controller import is_destructive_label
            if is_destructive_label(label) or is_destructive_label(desc):
                from core import confirm
                pending = confirm.pending_title()
                if pending:
                    return f"Confirmation already pending for: {pending}. Complete or cancel it first."
                return confirm.request(
                    key="smart-click",
                    title=f"Confirm click: '{label[:60]}'",
                    detail=f"Click ({tx}, {ty}) via {hit['tier']} targeting on '{label}'.",
                    run=lambda: _click(x=tx, y=ty, button=btn, clicks=cnt, speed=params.get("speed", "natural"), verify=True, preview=True, label=label),
                )
            return _click(x=tx, y=ty, button=btn, clicks=cnt, speed=params.get("speed", "natural"), verify=bool(params.get("verify", True)), preview=bool(params.get("preview", True)), label=label) + f" [tier={hit['tier']}, conf={hit['confidence']}]"

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action == "list_windows":
            return _list_windows()

        if action == "window_controls":
            return _window_controls(params.get("title", ""))

        if action == "click_window_control":
            return _click_window_control(
                params.get("title", ""),
                params.get("control_name", ""),
            )

        if action == "taskbar_list":
            from core.smart_switcher import get_smart_switcher
            btns = get_smart_switcher().tracker.backend.list_taskbar_buttons()
            if not btns:
                return "No visible taskbar application buttons found (taskbar may be hidden)."
            return "Taskbar icons:\n" + "\n".join(
                f"- {b['name']} @ ({b['cx']}, {b['cy']})" for b in btns[:30]
            )

        if action == "taskbar_click":
            from core.smart_switcher import get_smart_switcher
            from memory.config_manager import get_allow_taskbar_mouse_control
            allow_cur = get_allow_taskbar_mouse_control()
            q = params.get("title") or params.get("text") or params.get("description") or ""
            sw = get_smart_switcher()
            res = sw.tracker.backend.click_taskbar_button(q, allow_cursor=allow_cur)
            if res.get("ok"):
                return f"Clicked taskbar icon '{res['clicked']}' at {res['coords']}."
            # Fall back to SmartSwitcher window activation if taskbar icon is grouped/hidden
            sw_res = sw.execute(f"open {q}")
            if sw_res.ok:
                return sw_res.message
            return f"Taskbar click failed ({res.get('reason')}). Note: Elevated (Admin) windows require running F.R.I.D.A.Y. as Administrator due to Windows UIPI."

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                print(f"[ComputerControl] ⚠️ No '{field}' in memory, using random: {value}")
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        return f"computer_control '{action}' failed: {e}"


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "computer_control",
    "description": "Full DPI-aware desktop mouse, keyboard, and window control. Supports exact live cursor_info, smooth Bezier cursor move/relative_move/hover/drag, left/right/middle/double/triple click, scroll, 3-tier smart_click (UIA exact -> normalized grid Vision -> zoom crop), taskbar clicks, and confirmation-gated destructive actions.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "cursor_info | move | relative_move | hover | click | double_click | triple_click | right_click | middle_click | mouse_down | mouse_up | drag | scroll | smart_click | screen_find | screen_click | type | smart_type | hotkey | press | copy | paste | screenshot | wait | clear_field | focus_window | list_windows | window_controls | click_window_control | taskbar_list | taskbar_click | random_data | user_data"
            },
            "text": {
                "type": "STRING",
                "description": "Text to type or paste"
            },
            "x": {
                "type": "INTEGER",
                "description": "Target X coordinate"
            },
            "y": {
                "type": "INTEGER",
                "description": "Target Y coordinate"
            },
            "x1": {
                "type": "INTEGER",
                "description": "Drag start X coordinate"
            },
            "y1": {
                "type": "INTEGER",
                "description": "Drag start Y coordinate"
            },
            "x2": {
                "type": "INTEGER",
                "description": "Drag end X coordinate"
            },
            "y2": {
                "type": "INTEGER",
                "description": "Drag end Y coordinate"
            },
            "dx": {
                "type": "INTEGER",
                "description": "Relative horizontal offset for relative_move"
            },
            "dy": {
                "type": "INTEGER",
                "description": "Relative vertical offset for relative_move"
            },
            "button": {
                "type": "STRING",
                "description": "left | right | middle"
            },
            "clicks": {
                "type": "INTEGER",
                "description": "Click count (1-3)"
            },
            "speed": {
                "type": "STRING",
                "description": "natural | fast | slow | instant"
            },
            "hold_ms": {
                "type": "INTEGER",
                "description": "Hover duration in milliseconds (default: 350)"
            },
            "verify": {
                "type": "BOOLEAN",
                "description": "Check before/after screen diff after click (default: true)"
            },
            "preview": {
                "type": "BOOLEAN",
                "description": "Show glowing cyan target ring before clicking (default: true)"
            },
            "keys": {
                "type": "STRING",
                "description": "Key combination e.g. 'ctrl+c'"
            },
            "key": {
                "type": "STRING",
                "description": "Single key e.g. 'enter'"
            },
            "direction": {
                "type": "STRING",
                "description": "up | down | left | right"
            },
            "amount": {
                "type": "INTEGER",
                "description": "Scroll amount (default: 3)"
            },
            "seconds": {
                "type": "NUMBER",
                "description": "Seconds to wait"
            },
            "title": {
                "type": "STRING",
                "description": "Window title fragment for focus_window, window_controls, or click_window_control"
            },
            "control_name": {
                "type": "STRING",
                "description": "Visible name of a clickable Windows UI control, such as a button label"
            },
            "description": {
                "type": "STRING",
                "description": "Element description for screen_find/screen_click"
            },
            "type": {
                "type": "STRING",
                "description": "Data type for random_data"
            },
            "field": {
                "type": "STRING",
                "description": "Field for user_data: name|email|city"
            },
            "clear_first": {
                "type": "BOOLEAN",
                "description": "Clear field before typing (default: true)"
            },
            "path": {
                "type": "STRING",
                "description": "Save path for screenshot"
            }
        },
        "required": [
            "action"
        ]
    },
    "handler": computer_control,
}
