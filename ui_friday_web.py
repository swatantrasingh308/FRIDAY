"""
F.R.I.D.A.Y. Holographic WebGL2 Dashboard Bridge (loopback HTTP + SSE).

Serves the built React + Three.js frontend (friday_ui/dist) over a
loopback-only ephemeral HTTP server with real-time Server-Sent Events (SSE)
and opens it in a dedicated frameless Microsoft Edge / Chromium WebGL2
desktop app window (--app=http://127.0.0.1:<port>/).

This avoids the QtWebEngine 0xC0000409 native crash on Windows 11 26300 while
keeping 100% hardware-accelerated WebGL2, real-time lip-sync visemes, and
every existing PyQt6 overlay and backend service intact.
"""
from __future__ import annotations

import functools
import http.server
import json
import mimetypes
import os
import queue
import shutil
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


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


def _find_app_browser() -> Optional[str]:
    """Locate Microsoft Edge or Google Chrome for dedicated --app WebGL2 window."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if Path(c).is_file():
            return c
    return shutil.which("msedge") or shutil.which("chrome")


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
    """Loopback-only HTTP + SSE server serving friday_ui/dist and host API."""

    def __init__(
        self,
        directory: Path,
        hub: _EventHub,
        on_command: Callable[[str, list[str]], None],
        on_action: Callable[[str], None],
        on_feedback: Callable[[str, dict], None],
    ) -> None:
        self._directory = directory
        self._hub = hub
        self._on_command = on_command
        self._on_action = on_action
        self._on_feedback = on_feedback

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
                req_path = (self.path or "/").split("?", 1)[0]
                if req_path == "/api/health":
                    self._send_json(200, {"ok": True, "host": True, "assistant": "F.R.I.D.A.Y."})
                    return
                if req_path == "/api/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    q = bridge_ref._hub.subscribe()
                    try:
                        self.wfile.write(b": connected\n\n")
                        self.wfile.flush()
                        while True:
                            try:
                                msg = q.get(timeout=15.0)
                                self.wfile.write(msg.encode("utf-8"))
                                self.wfile.flush()
                            except queue.Empty:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                    except Exception:
                        pass
                    finally:
                        bridge_ref._hub.unsubscribe(q)
                    return
                super().do_GET()

            def do_POST(self) -> None:  # noqa: N802
                req_path = (self.path or "/").split("?", 1)[0]
                body = self._read_json()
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


# Kept for backwards compatibility with any caller checking this flag
WEBENGINE_AVAILABLE = True


class FridayWebView(QWidget):
    """
    Hosts the loopback HTTP+SSE bridge for the F.R.I.D.A.Y. WebGL2 dashboard
    and automatically launches the dedicated Edge/Chrome --app desktop window.
    Provides a clean launcher widget inside the PyQt6 host window as well.
    """

    _cmd_sig = pyqtSignal(str, object)
    _act_sig = pyqtSignal(str)
    _fb_sig = pyqtSignal(str, object)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        on_command: Optional[Callable[[str, list[str]], None]] = None,
        on_action: Optional[Callable[[str], None]] = None,
        on_feedback: Optional[Callable[[str, dict], None]] = None,
    ) -> None:
        super().__init__(parent)
        self._on_command = on_command
        self._on_action = on_action
        self._on_feedback = on_feedback
        self._last_level_ts = 0.0
        self._last_viseme_ts = 0.0
        self._hub = _EventHub()
        self._browser_proc: Optional[subprocess.Popen] = None

        dist_dir = find_friday_dist_dir()
        if dist_dir is None:
            raise RuntimeError("friday_ui/dist directory is missing.")

        self._cmd_sig.connect(self._dispatch_command)
        self._act_sig.connect(self._dispatch_action)
        self._fb_sig.connect(self._dispatch_feedback)

        self._server = _FridayHTTPServer(
            directory=dist_dir,
            hub=self._hub,
            on_command=lambda text, files: self._cmd_sig.emit(text, files),
            on_action=lambda key: self._act_sig.emit(key),
            on_feedback=lambda t, e: self._fb_sig.emit(t, e),
        )

        # Clean fallback launcher UI inside the PyQt6 host shell
        self.setStyleSheet("background: #070d14; color: #edf7fb;")
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(18)

        title = QLabel("F.R.I.D.A.Y.")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(QFont("Segoe UI", 36, QFont.Weight.Bold))
        title.setStyleSheet("color: #ffc267; letter-spacing: 8px;")
        lay.addWidget(title)

        sub = QLabel(f"Holographic WebGL2 Dashboard active at {self._server.url}")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setFont(QFont("Consolas", 10))
        sub.setStyleSheet("color: #62e8ff;")
        lay.addWidget(sub)

        btn = QPushButton("OPEN F.R.I.D.A.Y. HOLOGRAPHIC HUD")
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

        # Automatically open the dedicated Edge/Chrome WebGL2 desktop window after startup
        QTimer.singleShot(600, lambda: self.launch_window(fullscreen=True))

    def launch_window(self, fullscreen: bool = True) -> None:
        if self._browser_proc is not None and self._browser_proc.poll() is None:
            return
        browser = _find_app_browser()
        if not browser:
            return
        profile_dir = Path(os.environ.get("LOCALAPPDATA", ".")) / "DIMISI" / "FRIDAY" / "ui_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        args = [
            browser,
            f"--app={self._server.url}",
            f"--user-data-dir={profile_dir}",
            "--window-size=1586,992",
            "--disable-features=TranslateUI",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if fullscreen:
            args.append("--start-fullscreen")
        try:
            self._browser_proc = subprocess.Popen(args)
        except Exception as e:
            print(f"[FRIDAY UI] Could not launch app window: {e}")

    def _dispatch_command(self, text: str, files: object) -> None:
        if self._on_command is not None:
            self._on_command(text, list(files) if isinstance(files, list) else [])

    def _dispatch_action(self, key: str) -> None:
        if self._on_action is not None:
            self._on_action(key)

    def _dispatch_feedback(self, fb_type: str, entry: object) -> None:
        if self._on_feedback is not None:
            self._on_feedback(fb_type, entry if isinstance(entry, dict) else {})

    # ── Thread-safe push API used by MainWindow & FridayUI ──────────────────
    def push_log(self, raw_text: str) -> None:
        role, msg = _parse_log_line(raw_text)
        if not msg:
            return
        self._hub.publish({"type": "log", "role": role, "text": msg})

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

    def push_viseme_batch(self, frames, hop: float, at: float) -> None:
        """Forward (level, openness, width) viseme schedule to WebGL2 over SSE."""
        if not frames:
            return
        now = time.monotonic()
        if now - self._last_viseme_ts < 0.04:
            return
        self._last_viseme_ts = now
        try:
            first = frames[0]
            if isinstance(first, (list, tuple)) and len(first) >= 3:
                level, openness, width = float(first[0]), float(first[1]), float(first[2])
            elif isinstance(first, (list, tuple)) and len(first) == 1:
                level = openness = float(first[0])
                width = 0.0
            else:
                level = openness = float(first)
                width = 0.0
            dur_ms = max(80, int(max(0.02, float(hop)) * len(frames) * 1000))
            self._hub.publish({
                "type": "viseme",
                "shape": True,
                "open": max(0.0, min(1.0, openness)),
                "width": max(-0.5, min(0.5, (width - 0.5))),
                "round": max(0.0, min(1.0, max(0.0, 0.55 - width) * 1.4)),
                "energy": max(0.0, min(1.0, level)),
                "durationMs": min(600, dur_ms),
            })
        except Exception:
            pass

    def shutdown(self) -> None:
        if self._browser_proc is not None and self._browser_proc.poll() is None:
            try:
                self._browser_proc.terminate()
            except Exception:
                pass
        if self._server is not None:
            self._server.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)
