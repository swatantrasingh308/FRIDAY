"""
Click-Through Visual Target Reticle Overlay (Phase 3) for F.R.I.D.A.Y.

Flashes a brief, glowing cyan target ring at (x, y) right before F.R.I.D.A.Y. clicks
so the user always sees where the click will land — without stealing focus or
blocking real mouse clicks (`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE`).
Degrades cleanly to a silent no-op if PyQt6 GUI isn't active.
"""

from __future__ import annotations

import os

_OVERLAY = None


def _apply_win32_clickthrough(hwnd: int) -> None:
    if os.name != "nt" or not hwnd:
        return
    try:
        import ctypes
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        u = ctypes.windll.user32
        style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
        u.SetWindowLongW(
            hwnd,
            GWL_EXSTYLE,
            style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )
    except Exception:
        pass


def init_click_reticle() -> bool:
    """Create the click-through reticle widget safely on the Qt GUI thread."""
    global _OVERLAY
    if _OVERLAY is not None:
        return True
    try:
        from PyQt6.QtCore import QObject, QThread, Qt, QTimer, pyqtSignal
        from PyQt6.QtGui import QColor, QPainter, QPen
        from PyQt6.QtWidgets import QApplication, QWidget
    except Exception:
        return False
    app = QApplication.instance()
    if app is None or QThread.currentThread() != app.thread():
        return False

    class _ReticleSignal(QObject):
        show_at = pyqtSignal(int, int, int)

    class _ReticleWidget(QWidget):
        def __init__(self) -> None:
            super().__init__(
                None,
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowDoesNotAcceptFocus,
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._size = 76
            self.resize(self._size, self._size)
            self._sig = _ReticleSignal()
            self._sig.show_at.connect(self._display)
            self._hide_tmr = QTimer(self)
            self._hide_tmr.setSingleShot(True)
            self._hide_tmr.timeout.connect(self.hide)

        def _display(self, px: int, py: int, ms: int) -> None:
            half = self._size // 2
            lx, ly = int(px), int(py)
            try:
                from PyQt6.QtCore import QPoint
                from PyQt6.QtWidgets import QApplication
                app = QApplication.instance()
                if app is not None:
                    # Convert physical Win32 coords (e.g. 2880x1800 @ 2.0x) to Qt logical coords
                    scr = app.primaryScreen()
                    dpr = float(scr.devicePixelRatio()) if scr is not None else 1.0
                    if dpr > 0.5:
                        lx = int(round(px / dpr))
                        ly = int(round(py / dpr))
            except Exception:
                pass
            self.move(lx - half, ly - half)
            self.show()
            self.raise_()
            _apply_win32_clickthrough(int(self.winId()))
            self.update()
            self._hide_tmr.start(max(120, min(1200, int(ms))))

        def paintEvent(self, _ev) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            cx = self._size / 2
            cy = self._size / 2
            p.setPen(QPen(QColor(98, 232, 255, 220), 2.5))
            p.drawEllipse(int(cx - 24), int(cy - 24), 48, 48)
            p.setPen(QPen(QColor(255, 194, 103, 210), 1.8))
            p.drawEllipse(int(cx - 10), int(cy - 10), 20, 20)
            p.setPen(QPen(QColor(98, 232, 255, 255), 2.0))
            p.drawLine(int(cx - 32), int(cy), int(cx - 14), int(cy))
            p.drawLine(int(cx + 14), int(cy), int(cx + 32), int(cy))
            p.drawLine(int(cx), int(cy - 32), int(cx), int(cy - 14))
            p.drawLine(int(cx), int(cy + 14), int(cx), int(cy + 32))
            p.end()

    try:
        _OVERLAY = _ReticleWidget()
        return True
    except Exception:
        return False


def show_click_reticle(x: int, y: int, duration_ms: int = 240) -> None:
    """Thread-safe: show a pulsing cyan ring centered at (x, y) for ~240ms."""
    if _OVERLAY is None:
        init_click_reticle()
    if _OVERLAY is None:
        return
    try:
        _OVERLAY._sig.show_at.emit(int(x), int(y), int(duration_ms))
    except Exception:
        pass
