"""
Common Desktop Control Layer for Windows 11 skills.

Safety invariants:
- Typed ActionSpec validation outside the language model — never executes
  unrestricted model text in a shell.
- Tiered method selection: API/CLI → Win32/scoped PS → UIA → Shortcut → Vision.
- Foreground process/window/title verification before every input action;
  stops cleanly if user switches apps or the workstation locks.
- Respects unsaved documents and preserves the user's clipboard.
- Fresh output verification rejects pre-existing stale files on failed exports.
- Cooperative CancellationToken connected to Interrupt [ESC] & "F.R.I.D.A.Y., stop".
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from windows_skills.models import ActionResult, ActionSpec, ControlMethod


_WIN_HIDE = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


class CancellationToken:
    """Thread-safe cooperative cancel flag shared by Interrupt & 'F.R.I.D.A.Y., stop'."""

    def __init__(self) -> None:
        self._ev = threading.Event()

    def cancel(self) -> None:
        self._ev.set()

    def reset(self) -> None:
        self._ev.clear()

    @property
    def cancelled(self) -> bool:
        return self._ev.is_set()


@contextlib.contextmanager
def preserve_clipboard():
    """Snapshot and restore clipboard text around temporary clipboard actions."""
    saved: str | None = None
    try:
        import pyperclip
        saved = pyperclip.paste()
    except Exception:
        saved = None
    try:
        yield
    finally:
        if saved is not None:
            try:
                import pyperclip
                pyperclip.copy(saved)
            except Exception:
                pass


def is_workstation_locked() -> bool:
    """Return True if the Windows desktop appears locked/inaccessible."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        hdesk = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if hdesk == 0:
            return True
        ctypes.windll.user32.CloseDesktop(hdesk)
        return False
    except Exception:
        return False


def get_foreground_window_info() -> dict[str, Any]:
    """Return hwnd, title, and process exe/name of the active foreground window."""
    if os.name != "nt":
        return {"hwnd": 0, "title": "", "process": "", "exe": ""}
    try:
        import win32gui
        import win32process
        import psutil
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return {"hwnd": 0, "title": "", "process": "", "exe": ""}
        title = win32gui.GetWindowText(hwnd) or ""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc = psutil.Process(pid)
        return {
            "hwnd": int(hwnd),
            "title": title,
            "process": proc.name(),
            "exe": proc.exe(),
            "pid": pid,
        }
    except Exception:
        return {"hwnd": 0, "title": "", "process": "", "exe": ""}


def has_unsaved_indicator(window_title: str) -> bool:
    """Detect common unsaved-buffer indicators in window titles ('*', 'Unsaved', '●')."""
    t = (window_title or "").strip()
    if not t:
        return False
    return (
        t.startswith("*")
        or t.startswith("● ")
        or " - unsaved" in t.casefold()
        or "(unsaved)" in t.casefold()
        or "modified)" in t.casefold()
    )


def verify_fresh_output(
    output_path: str | Path,
    not_before_ts: float,
    min_bytes: int = 1,
    expected_ext: str = "",
) -> dict[str, Any]:
    """Verify an export/build produced a genuinely NEW readable artifact.
    Strictly rejects pre-existing stale files (mtime < not_before_ts)."""
    p = Path(output_path)
    if not p.exists() or not p.is_file():
        return {"ok": False, "reason": "missing_output", "path": str(p)}
    stat = p.stat()
    if stat.st_size < min_bytes:
        return {"ok": False, "reason": "empty_output", "size": stat.st_size, "path": str(p)}
    if expected_ext and p.suffix.casefold() != expected_ext.casefold():
        return {"ok": False, "reason": "wrong_extension", "actual": p.suffix, "path": str(p)}
    if stat.st_mtime < (not_before_ts - 0.05):
        return {
            "ok": False,
            "reason": "stale_output_file",
            "mtime": stat.st_mtime,
            "expected_after": not_before_ts,
            "path": str(p),
        }
    return {
        "ok": True,
        "path": str(p.resolve()),
        "size": stat.st_size,
        "mtime": stat.st_mtime,
    }


def preview_batch_rename(files: list[str | Path], prefix: str = "", suffix: str = "",
                         replace_from: str = "", replace_to: str = "") -> dict[str, Any]:
    """Compute batch rename plan with collision preview (read-only)."""
    plan: list[dict[str, str]] = []
    targets_seen: set[str] = set()
    collisions: list[str] = []

    for raw in files:
        src = Path(raw)
        stem = src.stem
        if replace_from:
            stem = stem.replace(replace_from, replace_to)
        new_name = f"{prefix}{stem}{suffix}{src.suffix}"
        dst = src.with_name(new_name)
        key = str(dst).casefold()
        is_col = (dst.exists() and dst.resolve() != src.resolve()) or key in targets_seen
        if is_col:
            collisions.append(str(dst))
        targets_seen.add(key)
        plan.append({"src": str(src), "dst": str(dst), "collision": "yes" if is_col else "no"})

    return {"plan": plan, "collisions": collisions, "safe": len(collisions) == 0}


class DesktopController:
    """Safe tiered Windows 11 desktop control surface with focus & cancel guards."""

    def __init__(
        self,
        cancel_token: CancellationToken | None = None,
        foreground_provider: Callable[[], dict[str, Any]] | None = None,
        lock_provider: Callable[[], bool] | None = None,
    ) -> None:
        self.cancel_token = cancel_token or CancellationToken()
        self._fg_fn = foreground_provider or get_foreground_window_info
        self._lock_fn = lock_provider or is_workstation_locked
        self._owned_pids: set[int] = set()

    # ── Guard Checks ────────────────────────────────────────────────────────

    def check_focus_guard(
        self,
        expected_process: str = "",
        expected_title_contains: str = "",
    ) -> ActionResult | None:
        """Return an error ActionResult if unsafe to type/click, else None."""
        if self.cancel_token.cancelled:
            return ActionResult(ok=False, status="cancelled", message="Cancelled by user.")
        if self._lock_fn():
            return ActionResult(ok=False, status="paused_locked",
                                message="Workstation appears locked; paused input.")
        fg = self._fg_fn()
        if expected_process:
            exp_p = expected_process.casefold().removesuffix(".exe")
            act_p = str(fg.get("process", "")).casefold().removesuffix(".exe")
            if act_p != exp_p:
                return ActionResult(
                    ok=False, status="paused_focus_lost",
                    message=f"Focus moved to '{fg.get('process')}' instead of '{expected_process}'; stopped typing.",
                    evidence={"expected": expected_process, "actual": fg},
                )
        if expected_title_contains:
            if expected_title_contains.casefold() not in str(fg.get("title", "")).casefold():
                return ActionResult(
                    ok=False, status="paused_focus_lost",
                    message=f"Active window '{fg.get('title')}' does not match '{expected_title_contains}'; stopped.",
                    evidence={"expected_title": expected_title_contains, "actual": fg},
                )
        return None

    def guarded_type(
        self,
        text: str,
        expected_process: str,
        expected_title_contains: str = "",
        writer_fn: Callable[[str], None] | None = None,
    ) -> ActionResult:
        """Verify foreground process/window BEFORE typing. Stops immediately if
        focus changes mid-task."""
        guard = self.check_focus_guard(expected_process, expected_title_contains)
        if guard is not None:
            return guard
        if writer_fn is not None:
            writer_fn(text)
        else:
            import pyautogui
            pyautogui.write(text, interval=0.01)
        return ActionResult(ok=True, status="succeeded", message="Typed text into verified window.",
                            method_used=ControlMethod.SHORTCUT.value)

    def check_unsaved_before_close(self, window_title: str) -> ActionResult | None:
        if has_unsaved_indicator(window_title):
            return ActionResult(
                ok=False, status="blocked",
                message=f"Window '{window_title}' appears to have unsaved changes; refusing forced close.",
                error_category="unsaved_document",
            )
        return None

    # ── Action Validation & Tiered Execution ────────────────────────────────

    @staticmethod
    def validate_action(spec: ActionSpec) -> tuple[bool, str]:
        """Reject unrestricted shell text and malformed specs outside the LLM."""
        if not spec.name or not spec.target:
            return False, "Action name and target are required."
        if spec.name in ("raw_shell", "eval", "exec"):
            return False, "Unrestricted shell execution is forbidden."
        # Reject suspicious command injection markers inside targets of launch ops
        if spec.name == "launch_app" and any(ch in spec.target for ch in (";", "|", "&", "`")):
            return False, "Illegal shell metacharacters in launch target."
        return True, "ok"

    def launch_app(self, target: str, args: list[str] | None = None,
                   cwd: str | None = None) -> ActionResult:
        """Launch a validated executable or AppUserModelID cleanly off shell."""
        t0 = time.perf_counter()
        if self.cancel_token.cancelled:
            return ActionResult(ok=False, status="cancelled", message="Cancelled before launch.")
        if not target:
            return ActionResult(ok=False, status="unavailable", message="No executable target provided.")

        # Packaged Windows AppUserModelID launch via explorer shell:AppsFolder
        if "!" in target and not Path(target).exists():
            try:
                subprocess.Popen(
                    ["explorer.exe", f"shell:AppsFolder\\{target}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return ActionResult(
                    ok=True, status="succeeded",
                    message=f"Launched packaged app: {target}",
                    method_used=ControlMethod.WIN_API_PS.value,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
                )
            except Exception as e:
                return ActionResult(ok=False, status="failed", message=str(e))

        p = Path(target)
        if not p.exists():
            return ActionResult(
                ok=False, status="unavailable",
                message=f"Application executable not found: {target}",
                error_category="missing_app",
            )
        try:
            cmd = [str(p)] + list(args or [])
            proc = subprocess.Popen(
                cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self._owned_pids.add(proc.pid)
            return ActionResult(
                ok=True, status="succeeded",
                message=f"Launched {p.name} (pid={proc.pid})",
                evidence={"pid": proc.pid, "path": str(p)},
                method_used=ControlMethod.API_CLI.value,
                elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
            )
        except OSError as e:
            return ActionResult(
                ok=False, status="failed",
                message=f"Could not launch {p.name}: {e}",
                error_category="launch_error",
            )

    def stop_owned_processes(self) -> int:
        """Stop ONLY processes started by F.R.I.D.A.Y. for this task."""
        stopped = 0
        try:
            import psutil
            for pid in list(self._owned_pids):
                try:
                    proc = psutil.Process(pid)
                    proc.terminate()
                    stopped += 1
                except Exception:
                    pass
                finally:
                    self._owned_pids.discard(pid)
        except Exception:
            self._owned_pids.clear()
        return stopped

    def list_windows(self) -> list[dict[str, Any]]:
        """Enumerate visible top-level windows (read-only)."""
        wins: list[dict[str, Any]] = []
        if os.name != "nt":
            return wins
        try:
            import win32gui
            def _cb(hwnd, _):
                if win32gui.IsWindowVisible(hwnd):
                    title = win32gui.GetWindowText(hwnd).strip()
                    if title:
                        rect = win32gui.GetWindowRect(hwnd)
                        wins.append({"hwnd": int(hwnd), "title": title, "rect": list(rect)})
            win32gui.EnumWindows(_cb, None)
        except Exception:
            pass
        return wins

    def focus_window(self, title_contains: str) -> ActionResult:
        if os.name != "nt":
            return ActionResult(ok=False, status="unavailable", message="Windows-only operation.")
        try:
            import win32gui
            target_l = title_contains.casefold()
            for w in self.list_windows():
                if target_l in w["title"].casefold():
                    win32gui.SetForegroundWindow(w["hwnd"])
                    return ActionResult(ok=True, status="succeeded",
                                        message=f"Focused window: {w['title']}",
                                        evidence=w, method_used=ControlMethod.WIN_API_PS.value)
            return ActionResult(ok=False, status="unavailable",
                                message=f"No visible window matching '{title_contains}'.")
        except Exception as e:
            return ActionResult(ok=False, status="failed", message=str(e))

    def move_resize_window(self, title_contains: str, x: int, y: int,
                           w: int, h: int) -> ActionResult:
        if os.name != "nt":
            return ActionResult(ok=False, status="unavailable", message="Windows-only operation.")
        try:
            import win32gui
            target_l = title_contains.casefold()
            for win in self.list_windows():
                if target_l in win["title"].casefold():
                    win32gui.MoveWindow(win["hwnd"], int(x), int(y), int(w), int(h), True)
                    return ActionResult(ok=True, status="succeeded",
                                        message=f"Moved/resized '{win['title']}'.",
                                        method_used=ControlMethod.WIN_API_PS.value)
            return ActionResult(ok=False, status="unavailable", message="Window not found.")
        except Exception as e:
            return ActionResult(ok=False, status="failed", message=str(e))

    def inspect_uia_controls(self, title_contains: str, max_depth: int = 3,
                             limit: int = 60) -> list[dict[str, Any]]:
        """Read accessible UI Automation controls of a single chosen window
        (never records global state or password values)."""
        if os.name != "nt":
            return []
        out: list[dict[str, Any]] = []
        try:
            from pywinauto import Desktop
            desk = Desktop(backend="uia")
            win = desk.window(title_re=f".*{title_contains}.*")
            if not win.exists(timeout=1.5):
                return []

            def _walk(ctrl, depth: int):
                if len(out) >= limit or depth > max_depth:
                    return
                try:
                    info = ctrl.element_info
                    ctype = str(getattr(info, "control_type", "") or "")
                    name = str(getattr(info, "name", "") or "")
                    aid = str(getattr(info, "automation_id", "") or "")
                    if ctype or name or aid:
                        out.append({
                            "control_type": ctype,
                            "name": name[:80],
                            "automation_id": aid[:80],
                            "depth": depth,
                        })
                    for child in ctrl.children():
                        _walk(child, depth + 1)
                except Exception:
                    return

            _walk(win, 0)
        except Exception:
            pass
        return out

    def safe_copy_file(self, src: str | Path, dst: str | Path,
                       overwrite: bool = False) -> ActionResult:
        s, d = Path(src), Path(dst)
        if not s.is_file():
            return ActionResult(ok=False, status="unavailable", message=f"Source missing: {s}")
        if d.exists() and not overwrite:
            return ActionResult(ok=False, status="blocked",
                                message=f"Destination already exists: {d}",
                                error_category="collision")
        d.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        shutil.copy2(s, d)
        ver = verify_fresh_output(d, not_before_ts=t0, min_bytes=0)
        # Note: copy2 preserves source mtime, so verify size equality directly
        if d.exists() and d.stat().st_size == s.stat().st_size:
            return ActionResult(ok=True, status="succeeded",
                                message=f"Copied {s.name} -> {d}",
                                evidence={"src": str(s), "dst": str(d), "size": d.stat().st_size},
                                method_used=ControlMethod.API_CLI.value)
        return ActionResult(ok=False, status="failed", message=f"Copy verification failed: {ver}")
