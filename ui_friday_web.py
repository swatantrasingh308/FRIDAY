"""
F.R.I.D.A.Y. Native Desktop WebView2 Dashboard (NO external web browser).

Serves the built React + Three.js frontend (friday_ui/dist) over a
loopback-only ephemeral HTTP + SSE server and opens it inside a native
Windows WebView2 desktop window via pywebview (launched as a lightweight
child process using the same Python / FRIDAY.exe binary so it never conflicts
with the PyQt6 event loop and never opens Chrome/Edge browser windows).
"""
from __future__ import annotations

import http.server
import json
import mimetypes
import os
import queue
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

WINDOW_TITLE = "F.R.I.D.A.Y. — DIMISI TECHNOLOGIES PVT LTD"


def find_friday_dist_dir() -> Optional[Path]:
    """Locate the built friday_ui/dist directory in source or frozen builds."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "friday_ui" / "dist")
        candidates.append(exe_dir / "friday_ui" / "dist")
        candidates.append(exe_dir / "_internal" / "friday_ui" / "dist")
    here = Path(__file__).resolve().parent
    candidates.append(here / "friday_ui" / "dist")
    for p in candidates:
        if (p / "index.html").is_file():
            return p
    return None


def find_friday_icon() -> Optional[Path]:
    """Locate config/friday.ico in source or frozen builds."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "config" / "friday.ico")
        candidates.append(exe_dir / "config" / "friday.ico")
        candidates.append(exe_dir / "_internal" / "config" / "friday.ico")
    here = Path(__file__).resolve().parent
    candidates.append(here / "config" / "friday.ico")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _apply_win32_icon(title: str, ico_path: Path) -> None:
    """Set WM_SETICON on the WebView2 top-level window so taskbar/titlebar use friday.ico."""
    if os.name != "nt" or not ico_path.is_file():
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        h_small = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        for _ in range(25):
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                if h_small:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
                if h_big:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
                return
            time.sleep(0.15)
    except Exception:
        pass


def focus_webview_window(title: str = WINDOW_TITLE) -> bool:
    """Bring the existing WebView2 HUD window to the foreground on Windows."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _compute_window_geometry(target_w: int = 1440, target_h: int = 880) -> tuple[int, int, int | None, int | None]:
    """Fit the desktop WebView2 window cleanly inside the Windows primary work area
    so titlebar, window controls, and taskbar always stay visible (no pseudo-fullscreen)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            # SPI_GETWORKAREA = 0x0030
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                work_w = max(800, int(rect.right - rect.left))
                work_h = max(600, int(rect.bottom - rect.top))
                w = max(1024 if work_w >= 1100 else work_w - 24, min(target_w, work_w - 80))
                h = max(640 if work_h >= 700 else work_h - 24, min(target_h, work_h - 60))
                x = int(rect.left + max(0, (work_w - w) // 2))
                y = int(rect.top + max(0, (work_h - h) // 2))
                return w, h, x, y
        except Exception:
            pass
    return 1280, 760, None, None


def run_webview_window(url: str, fullscreen: bool = False) -> int:
    """Entry point for the native WebView2 child window (no web browser)."""
    import webview

    ico = find_friday_icon()
    if ico is not None:
        threading.Thread(
            target=_apply_win32_icon,
            args=(WINDOW_TITLE, ico),
            name="friday-win32-icon",
            daemon=True,
        ).start()

    win_w, win_h, win_x, win_y = _compute_window_geometry()
    win_kwargs: dict = {
        "title": WINDOW_TITLE,
        "url": url,
        "width": win_w,
        "height": win_h,
        "min_size": (1024, 640),
        "background_color": "#070d14",
        "fullscreen": bool(fullscreen),
        "text_select": True,
    }
    if not fullscreen and win_x is not None and win_y is not None:
        win_kwargs["x"] = win_x
        win_kwargs["y"] = win_y
    try:
        webview.create_window(**win_kwargs)
    except TypeError:
        win_kwargs.pop("x", None)
        win_kwargs.pop("y", None)
        webview.create_window(**win_kwargs)
    storage_dir = Path(os.environ.get("LOCALAPPDATA", ".")) / "DIMISI" / "FRIDAY" / "webview2_data"
    storage_dir.mkdir(parents=True, exist_ok=True)
    kwargs: dict = {
        "gui": "edgechromium",
        "private_mode": False,
        "storage_path": str(storage_dir),
    }
    if ico is not None:
        kwargs["icon"] = str(ico)
    try:
        webview.start(**kwargs)
    except TypeError:
        # Older pywebview versions may not accept icon= on start()
        kwargs.pop("icon", None)
        webview.start(**kwargs)
    return 0


def _sanitize_filename(name: str) -> str:
    base = Path(name or "attachment.bin").name
    clean = re.sub(r"[^A-Za-z0-9._\- ]", "_", base).strip()
    return clean or "attachment.bin"


def _parse_log_line(raw: str) -> tuple[str, str]:
    """Split prefixed log strings into (role, message)."""
    s = (raw or "").strip()
    if not s:
        return ("SYS", "")
    upper = s.upper()
    for prefix, role in (
        ("SYS:", "SYS"),
        ("SYSTEM:", "SYS"),
        ("YOU:", "YOU"),
        ("USER:", "YOU"),
        ("F.R.I.D.A.Y.:", "F.R.I.D.A.Y."),
        ("FRIDAY:", "F.R.I.D.A.Y."),
        ("AI:", "F.R.I.D.A.Y."),
    ):
        if upper.startswith(prefix):
            return (role, s[len(prefix):].strip())
    return ("SYS", s)


class _EventHub:
    """Thread-safe broadcast hub for SSE clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: list[queue.Queue[str]] = []

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=256)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def publish(self, payload: dict) -> None:
        data = f"data: {json.dumps(payload)}\n\n"
        with self._lock:
            dead: list[queue.Queue[str]] = []
            for q in self._clients:
                try:
                    if q.full():
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            pass
                    q.put_nowait(data)
                except Exception:
                    dead.append(q)
            for q in dead:
                if q in self._clients:
                    self._clients.remove(q)


class _ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _FridayHTTPServer:
    """Loopback-only HTTP + SSE + file upload server serving friday_ui/dist."""

    def __init__(
        self,
        directory: Path,
        hub: _EventHub,
        on_command: Callable[[str, list[str]], None],
        on_action: Callable[[str], None],
        on_feedback: Callable[[str, dict], None],
        on_file_uploaded: Optional[Callable[[str, str, bool], dict]] = None,
        on_file_removed: Optional[Callable[[str], None]] = None,
        on_knowledge_list: Optional[Callable[[], list[dict]]] = None,
        on_knowledge_remove: Optional[Callable[[str], bool]] = None,
        on_confirm: Optional[Callable[[bool], None]] = None,
        get_status: Optional[Callable[[], dict]] = None,
    ) -> None:
        self._directory = directory
        self._hub = hub
        self._on_command = on_command
        self._on_action = on_action
        self._on_feedback = on_feedback
        self._on_file_uploaded = on_file_uploaded
        self._on_file_removed = on_file_removed
        self._on_knowledge_list = on_knowledge_list
        self._on_knowledge_remove = on_knowledge_remove
        self._on_confirm = on_confirm
        self._get_status = get_status
        self._upload_dir = Path(tempfile.gettempdir()) / "friday_uploads"
        self._upload_dir.mkdir(parents=True, exist_ok=True)

        bridge_ref = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(directory), **kwargs)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def guess_type(self, path: str) -> str:
                if path.endswith(".js") or path.endswith(".mjs"):
                    return "application/javascript"
                if path.endswith(".css"):
                    return "text/css"
                if path.endswith(".wasm"):
                    return "application/wasm"
                guessed, _ = mimetypes.guess_type(path)
                return guessed or "application/octet-stream"

            def _send_json(self, code: int, body: dict) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _read_json(self) -> dict:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0:
                    return {}
                raw = self.rfile.read(min(length, 1_000_000))
                try:
                    val = json.loads(raw.decode("utf-8"))
                    return val if isinstance(val, dict) else {}
                except Exception:
                    return {}

            def do_GET(self) -> None:  # noqa: N802
                req_path = urlparse(self.path or "/").path
                if req_path == "/api/health":
                    st = bridge_ref._get_status() if bridge_ref._get_status else {}
                    self._send_json(200, {
                        "ok": True,
                        "host": True,
                        "assistant": "F.R.I.D.A.Y.",
                        "server_time": time.time(),
                        "mic_mode": st.get("mic_mode", "active"),
                        "briefing_active": bool(st.get("briefing_active", False)),
                        "briefing_count": int(st.get("briefing_count", 0)),
                        "mouse_control": bool(st.get("mouse_control", True)),
                        "pending_confirm": st.get("pending_confirm"),
                    })
                    return
                if req_path == "/api/knowledge":
                    docs = bridge_ref._on_knowledge_list() if bridge_ref._on_knowledge_list else []
                    self._send_json(200, {"ok": True, "docs": docs})
                    return
                if req_path == "/api/analytics":
                    try:
                        from core.realtime_analytics import get_analytics
                        self._send_json(200, {"ok": True, **get_analytics().snapshot()})
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if req_path == "/api/intelligence/summary":
                    try:
                        from intelligence.engine import get_intelligence
                        self._send_json(200, get_intelligence().summary_for_ui())
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if req_path == "/api/iot/status":
                    try:
                        from core.iot_hub import get_iot_hub
                        hub = get_iot_hub()
                        self._send_json(200, {"ok": True, **hub.hub_status(), "devices": hub.list_devices()})
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if req_path == "/api/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    q = bridge_ref._hub.subscribe()
                    try:
                        st = bridge_ref._get_status() if bridge_ref._get_status else {}
                        sync = json.dumps({
                            "type": "sync",
                            "server_time": time.time(),
                            "mic_mode": st.get("mic_mode", "active"),
                            "briefing_active": bool(st.get("briefing_active", False)),
                            "briefing_count": int(st.get("briefing_count", 0)),
                            "mouse_control": bool(st.get("mouse_control", True)),
                            "pending_confirm": st.get("pending_confirm"),
                        })
                        self.wfile.write(f"data: {sync}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        while True:
                            try:
                                msg = q.get(timeout=10.0)
                                self.wfile.write(msg.encode("utf-8"))
                                self.wfile.flush()
                            except queue.Empty:
                                ka = json.dumps({"type": "sync", "server_time": time.time()})
                                self.wfile.write(f": keepalive\ndata: {ka}\n\n".encode("utf-8"))
                                self.wfile.flush()
                    except Exception:
                        pass
                    finally:
                        bridge_ref._hub.unsubscribe(q)
                    return
                super().do_GET()

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path or "/")
                req_path = parsed.path
                if req_path == "/api/upload":
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    if length <= 0 or length > 50 * 1024 * 1024:
                        self._send_json(400, {"ok": False, "error": "Invalid file size (max 50 MB)."})
                        return
                    qs = parse_qs(parsed.query)
                    raw_name = (qs.get("name") or ["attachment.bin"])[0]
                    notify_flag = (qs.get("notify") or ["1"])[0] not in ("0", "false", "no")
                    safe_name = _sanitize_filename(raw_name)
                    target = bridge_ref._upload_dir / f"{int(time.time() * 1000)}_{safe_name}"
                    try:
                        data = self.rfile.read(length)
                        target.write_bytes(data)
                        ingest: dict = {}
                        if bridge_ref._on_file_uploaded is not None:
                            try:
                                ingest = bridge_ref._on_file_uploaded(str(target), safe_name, notify_flag) or {}
                            except Exception as ie:
                                ingest = {"ok": False, "status": "error", "error": str(ie)}
                        resp = {"ok": True, "path": str(target), "name": safe_name}
                        resp.update({k: v for k, v in ingest.items() if k not in ("excerpt",)})
                        self._send_json(200, resp)
                    except Exception as e:
                        self._send_json(500, {"ok": False, "error": str(e)})
                    return

                body = self._read_json()
                if req_path == "/api/files/remove":
                    fp = str(body.get("path", "")).strip()
                    if fp and bridge_ref._on_file_removed is not None:
                        bridge_ref._on_file_removed(fp)
                    self._send_json(200, {"ok": True})
                    return
                if req_path == "/api/knowledge/remove":
                    doc_id = str(body.get("doc_id", "")).strip()
                    removed = False
                    if doc_id and bridge_ref._on_knowledge_remove is not None:
                        removed = bool(bridge_ref._on_knowledge_remove(doc_id))
                    self._send_json(200, {"ok": True, "removed": removed})
                    return
                if req_path == "/api/command":
                    text = str(body.get("text", "")).strip()
                    files = body.get("files", [])
                    if not isinstance(files, list):
                        files = []
                    if text:
                        bridge_ref._on_command(text, [str(x) for x in files])
                    self._send_json(200, {"ok": True})
                    return
                if req_path == "/api/action":
                    key = str(body.get("key", "")).strip()
                    if key:
                        bridge_ref._on_action(key)
                    self._send_json(200, {"ok": True})
                    return
                if req_path == "/api/confirm":
                    accepted = body.get("accepted")
                    if not isinstance(accepted, bool):
                        self._send_json(400, {"ok": False, "error": "accepted boolean required."})
                        return
                    if bridge_ref._on_confirm is not None:
                        bridge_ref._on_confirm(accepted)
                    self._send_json(200, {"ok": True, "accepted": accepted})
                    return
                if req_path == "/api/feedback":
                    fb_type = str(body.get("type", "")).strip()
                    entry = body.get("entry", {})
                    if not isinstance(entry, dict):
                        entry = {}
                    if fb_type:
                        bridge_ref._on_feedback(fb_type, entry)
                    self._send_json(200, {"ok": True})
                    return
                self._send_json(404, {"ok": False, "error": "not found"})

        self._httpd = _ReusableTCPServer(("127.0.0.1", 0), Handler)
        self.port: int = int(self._httpd.server_address[1])
        self.url: str = f"http://127.0.0.1:{self.port}/"
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="friday-ui-http",
            daemon=True,
        )
        self._thread.start()

    def close(self) -> None:
        try:
            self._httpd.shutdown()
            self._httpd.server_close()
        except Exception:
            pass


WEBENGINE_AVAILABLE = True


class FridayWebView(QWidget):
    """
    Hosts the loopback HTTP+SSE+Upload bridge for the F.R.I.D.A.Y. WebGL2 UI
    and opens it inside a native pywebview WebView2 desktop window (NOT a web browser).
    """

    _cmd_sig = pyqtSignal(str, object)
    _act_sig = pyqtSignal(str)
    _fb_sig = pyqtSignal(str, object)
    _confirm_answer_sig = pyqtSignal(bool)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        on_command: Optional[Callable[[str, list[str]], None]] = None,
        on_action: Optional[Callable[[str], None]] = None,
        on_feedback: Optional[Callable[[str, dict], None]] = None,
        on_file_uploaded: Optional[Callable[[str, str, bool], dict]] = None,
        on_file_removed: Optional[Callable[[str], None]] = None,
        on_knowledge_list: Optional[Callable[[], list[dict]]] = None,
        on_knowledge_remove: Optional[Callable[[str], bool]] = None,
        on_confirm: Optional[Callable[[bool], None]] = None,
        get_status: Optional[Callable[[], dict]] = None,
        on_window_closed: Optional[Callable[[], None]] = None,
        on_window_failed: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent)
        self._on_command = on_command
        self._on_action = on_action
        self._on_feedback = on_feedback
        self._on_file_uploaded = on_file_uploaded
        self._on_file_removed = on_file_removed
        self._on_knowledge_list = on_knowledge_list
        self._on_knowledge_remove = on_knowledge_remove
        self._on_confirm = on_confirm
        self._get_status = get_status
        self._on_window_closed = on_window_closed
        self._on_window_failed = on_window_failed
        self._last_level_ts = 0.0
        self._hub = _EventHub()
        self._ui_proc: Optional[subprocess.Popen] = None
        self._launch_ts = 0.0
        self._shutting_down = False

        dist_dir = find_friday_dist_dir()
        if dist_dir is None:
            raise RuntimeError("friday_ui/dist directory is missing.")

        self._cmd_sig.connect(self._dispatch_command)
        self._act_sig.connect(self._dispatch_action)
        self._fb_sig.connect(self._dispatch_feedback)
        self._confirm_answer_sig.connect(self._dispatch_confirm)

        self._server = _FridayHTTPServer(
            directory=dist_dir,
            hub=self._hub,
            on_command=lambda text, files: self._cmd_sig.emit(text, files),
            on_action=lambda key: self._act_sig.emit(key),
            on_feedback=lambda t, e: self._fb_sig.emit(t, e),
            on_file_uploaded=self._on_file_uploaded,
            on_file_removed=self._on_file_removed,
            on_knowledge_list=self._on_knowledge_list,
            on_knowledge_remove=self._on_knowledge_remove,
            on_confirm=lambda accepted: self._confirm_answer_sig.emit(bool(accepted)),
            get_status=self._get_status,
        )

        # Fallback status/re-open panel inside the hidden PyQt6 host shell
        self.setStyleSheet("background: #070d14; color: #edf7fb;")
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(18)

        title = QLabel("F.R.I.D.A.Y.")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(QFont("Segoe UI", 36, QFont.Weight.Bold))
        title.setStyleSheet("color: #ffc267; letter-spacing: 8px;")
        lay.addWidget(title)

        sub = QLabel(f"Native WebView2 HUD ready ({self._server.url})")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setFont(QFont("Consolas", 10))
        sub.setStyleSheet("color: #62e8ff;")
        lay.addWidget(sub)

        btn = QPushButton("OPEN F.R.I.D.A.Y. HUD WINDOW")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        btn.setStyleSheet("""
            QPushButton {
                background: #123747;
                color: #62e8ff;
                border: 1px solid #62e8ff;
                padding: 12px 26px;
                border-radius: 6px;
                letter-spacing: 2px;
            }
            QPushButton:hover { background: #1a4d63; }
        """)
        btn.clicked.connect(lambda: self.launch_window(fullscreen=False))
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)

        # Monitor the child WebView2 window so closing it cleanly quits or notifies tray
        self._proc_tmr = QTimer(self)
        self._proc_tmr.setInterval(500)
        self._proc_tmr.timeout.connect(self._poll_ui_proc)
        self._proc_tmr.start()

    def is_window_open(self) -> bool:
        return self._ui_proc is not None and self._ui_proc.poll() is None

    def launch_window(self, fullscreen: bool = False) -> None:
        if self.is_window_open():
            focus_webview_window()
            return
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--friday-webview", self._server.url]
        else:
            main_py = str(Path(__file__).resolve().parent / "main.py")
            cmd = [sys.executable, main_py, "--friday-webview", self._server.url]
        if fullscreen:
            cmd.append("--fullscreen")
        try:
            self._launch_ts = time.monotonic()
            self._ui_proc = subprocess.Popen(cmd)
        except Exception as e:
            print(f"[FRIDAY UI] Could not launch native WebView2 window: {e}")
            if self._on_window_failed is not None:
                self._on_window_failed()

    def _poll_ui_proc(self) -> None:
        proc = self._ui_proc
        if proc is None or self._shutting_down:
            return
        rc = proc.poll()
        if rc is None:
            return
        self._ui_proc = None
        elapsed = time.monotonic() - self._launch_ts
        if rc != 0 and elapsed < 4.0:
            print(f"[FRIDAY UI] Native WebView2 window exited early (code {rc}); showing fallback host.")
            if self._on_window_failed is not None:
                self._on_window_failed()
        elif self._on_window_closed is not None:
            self._on_window_closed()

    def _dispatch_command(self, text: str, files: object) -> None:
        if self._on_command is not None:
            self._on_command(text, list(files) if isinstance(files, list) else [])

    def _dispatch_action(self, key: str) -> None:
        if self._on_action is not None:
            self._on_action(key)

    def _dispatch_feedback(self, fb_type: str, entry: object) -> None:
        if self._on_feedback is not None:
            self._on_feedback(fb_type, entry if isinstance(entry, dict) else {})

    def _dispatch_confirm(self, accepted: bool) -> None:
        if self._on_confirm is not None:
            self._on_confirm(bool(accepted))

    def push_mouse_control(self, enabled: bool) -> None:
        self._hub.publish({"type": "mouseControl", "enabled": bool(enabled)})

    def push_confirm(self, title: str, detail: str) -> None:
        self._hub.publish({
            "type": "confirm",
            "title": str(title or "Confirm action")[:140],
            "detail": str(detail or "")[:400],
        })

    def push_confirm_hide(self) -> None:
        self._hub.publish({"type": "confirmHide"})

    # ── Thread-safe push API used by MainWindow & FridayUI ──────────────────
    def push_log(self, raw_text: str) -> None:
        role, msg = _parse_log_line(raw_text)
        if not msg:
            return
        self._hub.publish({"type": "log", "role": role, "text": msg})

    def push_file_status(self, payload: dict) -> None:
        data = dict(payload or {})
        data["type"] = "fileStatus"
        self._hub.publish(data)

    def push_mic_mode(self, mode: str) -> None:
        self._hub.publish({"type": "micMode", "mode": str(mode or "active")})

    def push_briefing_status(self, active: bool, count: int = 0) -> None:
        self._hub.publish({"type": "briefingStatus", "active": bool(active), "count": int(count)})

    def push_workflow_progress(self, payload: dict) -> None:
        data = dict(payload or {})
        data["type"] = "workflowProgress"
        self._hub.publish(data)

    def push_telemetry(self, payload: dict) -> None:
        data = dict(payload or {})
        data["type"] = "telemetry"
        self._hub.publish(data)

    def push_emotion(self, payload: dict) -> None:
        data = dict(payload or {})
        data["type"] = "emotion"
        self._hub.publish(data)

    def push_state(self, state: str) -> None:
        self._hub.publish({"type": "state", "state": str(state or "idle")})

    def push_audio_level(self, level: float) -> None:
        now = time.monotonic()
        if now - self._last_level_ts < 0.05:  # cap at 20 Hz
            return
        self._last_level_ts = now
        self._hub.publish({
            "type": "audioLevel",
            "level": max(0.0, min(1.0, float(level))),
        })

    def push_viseme_batch(self, frames, hop: float, at: float, turn_id: int = 0) -> None:
        """Forward complete (level, openness, width) viseme schedule over SSE without truncation.

        `width` from both `core/viseme.py` and `_pcm_visemes` is centered in [-1, +1]
        (negative for rounded O/U, positive for spread E/I). Preserve that sign so
        neutral speech never gets stuck pursing.
        """
        if not frames:
            return
        try:
            step = max(0.02, float(hop))
            origin = float(at)
            packed = []
            for fr in frames:
                if isinstance(fr, (list, tuple)) and len(fr) >= 3:
                    level, openness, raw_width = float(fr[0]), float(fr[1]), float(fr[2])
                elif isinstance(fr, (list, tuple)) and len(fr) == 1:
                    level = openness = float(fr[0])
                    raw_width = 0.0
                else:
                    level = openness = float(fr)
                    raw_width = 0.0
                lvl = max(0.0, min(1.0, level))
                opn = max(0.0, min(1.0, openness))
                w = max(-1.0, min(1.0, raw_width))
                # Negative width represents rounded O/U; wide-open jaw physically limits pursing.
                rnd = max(0.0, min(1.0, -w * 1.15)) * max(0.0, 1.0 - opn * 0.55)
                # Detect bilabial M/B/P style closure when voiced energy is present but lips are shut.
                closure = 1.0 if (lvl > 0.06 and opn < 0.035) else 0.0
                packed.append({
                    "open": opn,
                    "width": max(-0.5, min(0.5, w * 0.5)),
                    "round": rnd,
                    "energy": lvl,
                    "closure": closure,
                })
            if not packed:
                return
            chunk_size = 64
            now_wall = time.time()
            for offset in range(0, len(packed), chunk_size):
                self._hub.publish({
                    "type": "viseme",
                    "turn_id": int(turn_id),
                    "at": origin + offset * step,
                    "server_time": now_wall,
                    "frames": packed[offset:offset + chunk_size],
                    "hop": step,
                })
        except Exception:
            pass

    def shutdown(self) -> None:
        self._shutting_down = True
        try:
            self._proc_tmr.stop()
        except Exception:
            pass
        if self._ui_proc is not None and self._ui_proc.poll() is None:
            try:
                self._ui_proc.terminate()
            except Exception:
                pass
            self._ui_proc = None
        if self._server is not None:
            self._server.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)
