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


def run_webview_window(url: str, fullscreen: bool = False) -> int:
    """Entry point for the native WebView2 child window (no web browser)."""
    import webview

    window = webview.create_window(
        title="F.R.I.D.A.Y. — DIMISI TECHNOLOGIES PVT LTD",
        url=url,
        width=1586,
        height=992,
        min_size=(1024, 640),
        background_color="#070d14",
        fullscreen=fullscreen,
        text_select=True,
    )
    storage_dir = Path(os.environ.get("LOCALAPPDATA", ".")) / "DIMISI" / "FRIDAY" / "webview2_data"
    storage_dir.mkdir(parents=True, exist_ok=True)
    webview.start(
        gui="edgechromium",
        private_mode=False,
        storage_path=str(storage_dir),
    )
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
    ) -> None:
        self._directory = directory
        self._hub = hub
        self._on_command = on_command
        self._on_action = on_action
        self._on_feedback = on_feedback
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
                    self._send_json(200, {"ok": True, "host": True, "assistant": "F.R.I.D.A.Y."})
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
                        self.wfile.write(b": connected\n\n")
                        self.wfile.flush()
                        while True:
                            try:
                                msg = q.get(timeout=10.0)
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
                parsed = urlparse(self.path or "/")
                req_path = parsed.path
                if req_path == "/api/upload":
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    if length <= 0 or length > 50 * 1024 * 1024:
                        self._send_json(400, {"ok": False, "error": "Invalid file size (max 50 MB)."})
                        return
                    qs = parse_qs(parsed.query)
                    raw_name = (qs.get("name") or ["attachment.bin"])[0]
                    safe_name = _sanitize_filename(raw_name)
                    target = bridge_ref._upload_dir / f"{int(time.time() * 1000)}_{safe_name}"
                    try:
                        data = self.rfile.read(length)
                        target.write_bytes(data)
                        self._send_json(200, {"ok": True, "path": str(target), "name": safe_name})
                    except Exception as e:
                        self._send_json(500, {"ok": False, "error": str(e)})
                    return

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


WEBENGINE_AVAILABLE = True


class FridayWebView(QWidget):
    """
    Hosts the loopback HTTP+SSE+Upload bridge for the F.R.I.D.A.Y. WebGL2 UI
    and opens it inside a native pywebview WebView2 desktop window (NOT a web browser).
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
        self._hub = _EventHub()
        self._ui_proc: Optional[subprocess.Popen] = None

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

        # Clean status/re-open panel inside the PyQt6 host window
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

        # Launch is triggered by MainWindow once API key setup is complete (or manually via button).

    def launch_window(self, fullscreen: bool = False) -> None:
        if self._ui_proc is not None and self._ui_proc.poll() is None:
            return
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--friday-webview", self._server.url]
        else:
            main_py = str(Path(__file__).resolve().parent / "main.py")
            cmd = [sys.executable, main_py, "--friday-webview", self._server.url]
        if fullscreen:
            cmd.append("--fullscreen")
        try:
            self._ui_proc = subprocess.Popen(cmd)
        except Exception as e:
            print(f"[FRIDAY UI] Could not launch native WebView2 window: {e}")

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

    def push_viseme_batch(self, frames, hop: float, at: float, turn_id: int = 0) -> None:
        """Forward full (level, openness, width) viseme schedule + origin timestamp over SSE."""
        if not frames:
            return
        try:
            packed = []
            for fr in frames[:32]:
                if isinstance(fr, (list, tuple)) and len(fr) >= 3:
                    level, openness, width = float(fr[0]), float(fr[1]), float(fr[2])
                elif isinstance(fr, (list, tuple)) and len(fr) == 1:
                    level = openness = float(fr[0])
                    width = 0.0
                else:
                    level = openness = float(fr)
                    width = 0.0
                packed.append({
                    "open": max(0.0, min(1.0, openness)),
                    "width": max(-0.5, min(0.5, width - 0.5)),
                    "round": max(0.0, min(1.0, max(0.0, 0.55 - width) * 1.4)),
                    "energy": max(0.0, min(1.0, level)),
                })
            if not packed:
                return
            self._hub.publish({
                "type": "viseme",
                "turn_id": int(turn_id),
                "at": float(at),
                "frames": packed,
                "hop": max(0.02, float(hop)),
            })
        except Exception:
            pass

    def shutdown(self) -> None:
        if self._ui_proc is not None and self._ui_proc.poll() is None:
            try:
                self._ui_proc.terminate()
            except Exception:
                pass
        if self._server is not None:
            self._server.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)
