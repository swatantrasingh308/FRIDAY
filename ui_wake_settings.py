"""
Indian Spider-Man-themed "Launch & Voice Wake" Settings Overlay for F.R.I.D.A.Y..

Includes:
  - Prominent ON/OFF toggle to open the app by custom voice command
  - Custom text box for the wake-up phrase (e.g., "Hey Alfred", "Suno F.R.I.D.A.Y.")
  - Optional alternative phrases box
  - Language/locale selector (en-US, en-IN, hi-IN)
  - Preferred microphone selector + live input level meter
  - Sensitivity slider, command wait timeout (8s default), chime toggle
  - 3-attempt Test Phrase wizard (in-memory only, never runs commands)
  - Local Vosk model download button
  - Windows sign-in startup, quiet tray launch, close-to-tray (X explanation),
    return-to-tray after wake, keep-open option
  - Repair Desktop Shortcut + Open Microphone Privacy Settings buttons
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
    QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from core.custom_wake import (
    download_vosk_model, find_vosk_model, validate_wake_phrase, vosk_available,
)
from core.desktop_lifecycle import (
    create_or_repair_desktop_shortcut, is_windows_startup_enabled,
    load_launch_wake_config, resolve_launch_wake_config, save_launch_wake_config, set_windows_startup,
)
from ui_theme import Theme, draw_angular_panel, heading_font, mono_font, qcol, ui_font


class LaunchWakeOverlay(QWidget):
    """Floating Settings panel for Windows launch, tray, and custom voice wake."""

    _OW, _OH = 740, 668
    _dl_done_sig = pyqtSignal(bool, str)
    config_applied = pyqtSignal(dict)
    closed = pyqtSignal()

    def __init__(self, config_path: Path, assistant_name: str = "F.R.I.D.A.Y.",
                 wake_engine=None, on_log=None, parent=None):
        super().__init__(parent)
        self._cfg_path = Path(config_path)
        self._assistant_name = assistant_name
        self._wake_engine = wake_engine
        self._on_log = on_log
        self._cfg = resolve_launch_wake_config(self._cfg_path)
        self._initial_mic = str(self._cfg.get("preferred_mic", ""))
        self._testing = False
        self._meter_stream = None
        self._meter_level = 0.0
        self._external_meter_active = False

        self.setFixedSize(self._OW, self._OH)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._dl_done_sig.connect(self._on_model_dl_done)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 12, 18, 12)
        root.setSpacing(6)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("LAUNCH & VOICE WAKE")
        title.setFont(heading_font(12, bold=True, letter_spacing=1.5))
        title.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(26, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(40, 8, 18, 220); color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON}; border-radius: 4px;
            }}
            QPushButton:hover {{ background: {Theme.CRIMSON}; }}
        """)
        close_btn.clicked.connect(self._close)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        # Scrollable body so everything fits cleanly even at 1366x768 + 125-150% DPI
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(f"""
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{
                background: {Theme.NAVY_DEEP}; width: 7px; border-radius: 3px;
            }}
            QScrollBar::handle:vertical {{
                background: {Theme.CRIMSON_MUTE}; border-radius: 3px; min-height: 24px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        """)
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(2, 2, 10, 2)
        lay.setSpacing(6)

        # ── 1. Prominent Voice Wake ON/OFF Toggle ───────────────────────────
        self._chk_wake = QCheckBox("Enable Voice Wake — Open app by custom voice command (local mic only)")
        self._chk_wake.setChecked(bool(self._cfg.get("voice_wake_enabled", False)))
        self._chk_wake.setFont(heading_font(8, bold=True, letter_spacing=0.4))
        self._chk_wake.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chk_wake.setStyleSheet(f"""
            QCheckBox {{
                color: {Theme.GREEN}; background: rgba(6, 36, 28, 175);
                border: 1.2px solid rgba(0, 245, 160, 140); border-radius: 6px;
                padding: 7px 10px; spacing: 10px;
            }}
            QCheckBox::indicator {{
                width: 16px; height: 16px; border-radius: 4px;
                border: 1.5px solid {Theme.GREEN}; background: {Theme.NAVY_DEEP};
            }}
            QCheckBox::indicator:checked {{
                background: {Theme.GREEN}; border-color: #9AFFDC;
            }}
        """)
        lay.addWidget(self._chk_wake)

        # ── 2. Custom Wake Phrase Text Box ──────────────────────────────────
        lay.addWidget(self._lbl("CUSTOM WAKE-UP PHRASE  (does NOT rename the app or reset your profile)"))
        self._phrase_edit = QLineEdit(str(self._cfg.get("wake_phrase", "Hey F.R.I.D.A.Y.")))
        self._phrase_edit.setPlaceholderText("e.g.  Hey Alfred   •   Wake up F.R.I.D.A.Y.   •   Suno F.R.I.D.A.Y.   •   अल्फ्रेड सुनो")
        self._phrase_edit.setFont(ui_font(11, bold=True))
        self._phrase_edit.setFixedHeight(36)
        self._phrase_edit.setStyleSheet(self._input_ss())
        lay.addWidget(self._phrase_edit)

        lay.addWidget(self._lbl("OPTIONAL ALTERNATIVE PHRASES  (comma-separated, leave blank for single phrase)"))
        alts = self._cfg.get("wake_alternatives", []) or []
        self._alts_edit = QLineEdit(", ".join(alts))
        self._alts_edit.setPlaceholderText("Optional: Suno F.R.I.D.A.Y., Wake up F.R.I.D.A.Y.")
        self._alts_edit.setFont(ui_font(9))
        self._alts_edit.setFixedHeight(30)
        self._alts_edit.setStyleSheet(self._input_ss())
        lay.addWidget(self._alts_edit)

        # ── 3. Language, Microphone & Live Input Meter ──────────────────────
        row_lm = QHBoxLayout()
        row_lm.setSpacing(8)
        col_lang = QVBoxLayout()
        col_lang.addWidget(self._lbl("LANGUAGE / MODEL"))
        self._lang_combo = QComboBox()
        self._lang_combo.addItem("English (US)", "en-US")
        self._lang_combo.addItem("English (India)", "en-IN")
        self._lang_combo.addItem("Hindi (hi-IN)", "hi-IN")
        cur_lang = str(self._cfg.get("wake_language", "en-US"))
        idx = self._lang_combo.findData(cur_lang)
        self._lang_combo.setCurrentIndex(max(0, idx))
        self._lang_combo.setStyleSheet(self._combo_ss())
        col_lang.addWidget(self._lang_combo)
        row_lm.addLayout(col_lang, 1)

        col_mic = QVBoxLayout()
        col_mic.addWidget(self._lbl("MICROPHONE"))
        self._mic_combo = QComboBox()
        self._mic_combo.addItem("Windows Default", "")
        self._populate_mics()
        cur_mic = str(self._cfg.get("preferred_mic", ""))
        midx = self._mic_combo.findData(cur_mic)
        if midx >= 0:
            self._mic_combo.setCurrentIndex(midx)
        self._mic_combo.setStyleSheet(self._combo_ss())
        col_mic.addWidget(self._mic_combo)
        row_lm.addLayout(col_mic, 2)
        lay.addLayout(row_lm)

        # Live input level meter
        meter_row = QHBoxLayout()
        meter_row.addWidget(self._lbl("LIVE MIC LEVEL"))
        self._meter = QProgressBar()
        self._meter.setRange(0, 100)
        self._meter.setValue(0)
        self._meter.setTextVisible(False)
        self._meter.setFixedHeight(8)
        self._meter.setStyleSheet(f"""
            QProgressBar {{ background: #0B1933; border: 1px solid {Theme.CRIMSON_DARK}; border-radius: 4px; }}
            QProgressBar::chunk {{ background: {Theme.GREEN}; border-radius: 3px; }}
        """)
        meter_row.addWidget(self._meter, 1)
        lay.addLayout(meter_row)

        # Sensitivity + timeout + chime
        row_tune = QHBoxLayout()
        row_tune.setSpacing(10)
        row_tune.addWidget(self._lbl("SENSITIVITY"))
        self._sens_slider = QSlider(Qt.Orientation.Horizontal)
        self._sens_slider.setRange(10, 100)
        self._sens_slider.setValue(int(float(self._cfg.get("wake_sensitivity", 0.65)) * 100))
        row_tune.addWidget(self._sens_slider, 1)

        row_tune.addWidget(self._lbl("WAIT (SEC)"))
        self._timeout_spin = QSpinBox()
        self._timeout_spin.setRange(3, 30)
        self._timeout_spin.setValue(int(self._cfg.get("command_timeout_sec", 8)))
        self._timeout_spin.setStyleSheet(self._input_ss())
        row_tune.addWidget(self._timeout_spin)

        self._chk_chime = QCheckBox("Wake chime")
        self._chk_chime.setChecked(bool(self._cfg.get("wake_chime", True)))
        self._chk_chime.setStyleSheet(f"""
            QCheckBox {{ color: {Theme.TEXT_PRIMARY}; background: transparent; spacing: 6px; }}
            QCheckBox::indicator {{
                width: 13px; height: 13px; border-radius: 3px;
                border: 1.2px solid {Theme.CRIMSON_MUTE}; background: {Theme.NAVY_DEEP};
            }}
            QCheckBox::indicator:checked {{ background: {Theme.GREEN}; border-color: {Theme.GREEN}; }}
        """)
        row_tune.addWidget(self._chk_chime)
        lay.addLayout(row_tune)

        # Model readiness & 3-attempt Test Phrase row (stacked cleanly to prevent clipping)
        self._model_lbl = QLabel("")
        self._model_lbl.setFont(mono_font(8))
        self._model_lbl.setStyleSheet(f"color: {Theme.GOLD}; background: transparent;")
        lay.addWidget(self._model_lbl)

        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        self._btn_dl = self._make_btn("DOWNLOAD MODEL")
        self._btn_dl.clicked.connect(self._download_model)
        self._btn_test = self._make_btn("TEST PHRASE (3×)")
        self._btn_test.clicked.connect(self._toggle_test)
        self._btn_retry = self._make_btn("TRY AGAIN")
        self._btn_retry.clicked.connect(self._retry_test)
        model_row.addWidget(self._btn_dl)
        model_row.addWidget(self._btn_test)
        model_row.addWidget(self._btn_retry)
        model_row.addStretch()
        lay.addLayout(model_row)

        self._test_status = QLabel("Test mode keeps audio in RAM only and never executes commands.")
        self._test_status.setFont(ui_font(8))
        self._test_status.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent;")
        self._test_status.setWordWrap(True)
        lay.addWidget(self._test_status)

        # ── 4. Windows Launch & Tray Preferences ────────────────────────────
        lay.addWidget(self._lbl("DESKTOP LAUNCH, SIGN-IN STARTUP & SYSTEM TRAY"))
        self._chk_fs = self._chk("Desktop launch in full screen (--fullscreen)", bool(self._cfg.get("desktop_launch_fullscreen", True)))
        self._chk_startup = self._chk("Start at Windows sign-in  (per-user Run key, independent of mic access)", is_windows_startup_enabled() or bool(self._cfg.get("start_at_signin", False)))
        self._chk_quiet = self._chk("Start quietly in system tray at sign-in (--background)", bool(self._cfg.get("start_quietly_in_tray", True)))
        self._chk_tray_close = self._chk("Keep running in tray when I close the window (X button hides instead of quitting)", bool(self._cfg.get("keep_in_tray_on_close", False)))
        self._chk_ret_tray = self._chk("Return to tray after background voice request finishes", bool(self._cfg.get("return_to_tray_after_wake", True)))
        self._chk_keep_open = self._chk("Keep assistant open after wake (overrides auto-return to tray)", bool(self._cfg.get("keep_open_after_wake", False)))
        for cb in (self._chk_fs, self._chk_startup, self._chk_quiet, self._chk_tray_close, self._chk_ret_tray, self._chk_keep_open):
            lay.addWidget(cb)

        # Utility buttons: Repair shortcut & Mic Privacy
        util_row = QHBoxLayout()
        util_row.setSpacing(6)
        b_rep = self._make_btn("REPAIR DESKTOP SHORTCUT")
        b_rep.clicked.connect(self._repair_shortcut)
        b_micp = self._make_btn("MICROPHONE PRIVACY")
        b_micp.clicked.connect(self._open_mic_privacy)
        util_row.addWidget(b_rep)
        util_row.addWidget(b_micp)
        util_row.addStretch()
        lay.addLayout(util_row)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # Bottom Save & Status bar
        foot = QHBoxLayout()
        self._msg_lbl = QLabel("Standby audio is NEVER recorded or uploaded.")
        self._msg_lbl.setFont(ui_font(8))
        self._msg_lbl.setStyleSheet(f"color: {Theme.TEXT_MED}; background: transparent;")
        foot.addWidget(self._msg_lbl, 1)
        b_cancel = self._make_btn("CLOSE")
        b_cancel.clicked.connect(self._close)
        b_save = self._make_btn("SAVE && ENABLE", accent=True)
        b_save.clicked.connect(self._save_and_apply)
        foot.addWidget(b_cancel)
        foot.addWidget(b_save)
        root.addLayout(foot)

        self._refresh_model_label()
        self._meter_tmr = QTimer(self)
        self._meter_tmr.timeout.connect(self._tick_meter)
        self._meter_tmr.start(80)
        self._start_meter_preview()

    def _lbl(self, txt: str) -> QLabel:
        l = QLabel(txt)
        l.setFont(heading_font(6, bold=True, letter_spacing=0.8))
        l.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent; border: none;")
        return l

    def _chk(self, txt: str, checked: bool) -> QCheckBox:
        c = QCheckBox(txt)
        c.setChecked(checked)
        c.setFont(ui_font(8))
        c.setCursor(Qt.CursorShape.PointingHandCursor)
        c.setStyleSheet(f"""
            QCheckBox {{ color: {Theme.TEXT_PRIMARY}; background: transparent; spacing: 7px; }}
            QCheckBox::indicator {{
                width: 13px; height: 13px; border-radius: 3px;
                border: 1.2px solid {Theme.CRIMSON_MUTE}; background: {Theme.NAVY_DEEP};
            }}
            QCheckBox::indicator:checked {{ background: {Theme.GREEN}; border-color: {Theme.GREEN}; }}
        """)
        return c

    def _input_ss(self) -> str:
        return (
            f"QLineEdit, QSpinBox {{ background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px; padding: 3px 8px; }}"
            f"QLineEdit:focus {{ border-color: {Theme.ELECTRIC_RED}; }}"
        )

    def _combo_ss(self) -> str:
        return (
            f"QComboBox {{ background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px; padding: 3px 6px; }}"
        )

    def _make_btn(self, text: str, accent: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(28)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(heading_font(7, bold=True, letter_spacing=0.7))
        bg = "rgba(8, 72, 52, 235)" if accent else "rgba(14, 22, 42, 230)"
        bc = Theme.GREEN if accent else Theme.CRIMSON_MUTE
        b.setStyleSheet(f"""
            QPushButton {{
                background: {bg}; color: {Theme.TEXT_PRIMARY};
                border: 1.2px solid {bc}; border-radius: 4px; padding: 0 10px;
            }}
            QPushButton:hover {{ border-color: {Theme.CYAN if not accent else '#6BFFCC'}; }}
        """)
        return b

    def _populate_mics(self) -> None:
        try:
            from core import audio_devices
            names = audio_devices.list_inputs()
            if names:
                for name in names:
                    self._mic_combo.addItem(name[:46], name)
                return
        except Exception:
            pass
        try:
            import sounddevice as sd
            seen: set[str] = set()
            for idx, dev in enumerate(sd.query_devices()):
                if isinstance(dev, dict) and dev.get("max_input_channels", 0) > 0:
                    name = str(dev.get("name", f"Mic {idx}"))
                    if name not in seen:
                        seen.add(name)
                        self._mic_combo.addItem(name[:46], name)
        except Exception:
            pass

    def push_mic_level(self, level: float) -> None:
        """Accept live mic level from main.py's single audio owner (avoids duplicate streams!)."""
        self._external_meter_active = True
        if self._meter_stream is not None:
            self._stop_meter_preview()
        self._meter_level = max(self._meter_level, min(1.0, float(level)))

    def _start_meter_preview(self) -> None:
        if self._external_meter_active:
            return
        try:
            import numpy as np
            import sounddevice as sd
            def _cb(indata, frames, ti, st):
                try:
                    rms = float(np.sqrt(np.mean(np.square(indata.astype(np.float32)))))
                    self._meter_level = min(1.0, rms * 8.0)
                except Exception:
                    pass
            self._meter_stream = sd.InputStream(channels=1, samplerate=16000, blocksize=1024, callback=_cb)
            self._meter_stream.start()
        except Exception:
            self._meter_stream = None

    def _stop_meter_preview(self) -> None:
        if self._meter_stream is not None:
            try:
                self._meter_stream.stop()
                self._meter_stream.close()
            except Exception:
                pass
            self._meter_stream = None

    def _tick_meter(self) -> None:
        self._meter.setValue(int(self._meter_level * 100))
        self._meter_level *= 0.85
        if self._testing and self._wake_engine is not None:
            hits = len(self._wake_engine.test_attempts)
            self._test_status.setText(f"Test active — say '{self._phrase_edit.text().strip()}' 3 times. Matched: {hits}/3")

    def _refresh_model_label(self) -> None:
        lang = str(self._lang_combo.currentData() or "en-US")
        if not vosk_available():
            self._model_lbl.setText("Vosk engine: NOT INSTALLED")
        else:
            mp = find_vosk_model(lang)
            self._model_lbl.setText(f"Local model: {mp.name}" if mp else f"Local model ({lang}): NOT DOWNLOADED")

    def _download_model(self) -> None:
        lang = str(self._lang_combo.currentData() or "en-US")
        self._btn_dl.setEnabled(False)
        self._model_lbl.setText("Downloading local Vosk model (Apache-2.0)...")
        def _work():
            ok, msg = download_vosk_model(lang)
            self._dl_done_sig.emit(ok, msg)
        threading.Thread(target=_work, daemon=True).start()

    def _on_model_dl_done(self, ok: bool, msg: str) -> None:
        self._btn_dl.setEnabled(True)
        self._msg_lbl.setText(msg)
        self._refresh_model_label()
        if self._on_log:
            self._on_log(f"{'OK' if ok else 'ERR'}: {msg}")

    def _toggle_test(self) -> None:
        if self._wake_engine is None:
            self._test_status.setText("Wake engine not attached.")
            return
        if not self._testing:
            phrase = self._phrase_edit.text().strip()
            val = validate_wake_phrase(phrase, str(self._lang_combo.currentData() or "en-US"))
            if not val["valid"]:
                self._test_status.setText(f"Invalid phrase: {val['error']}")
                return
            self._wake_engine.start_test_mode()
            self._testing = True
            self._btn_test.setText("STOP TEST")
            self._test_status.setText(f"Listening in RAM only — say '{phrase}' 3 times...")
        else:
            res = self._wake_engine.stop_test_mode()
            self._testing = False
            self._btn_test.setText("TEST PHRASE (3×)")
            self._test_status.setText(f"Test ended: {len(res)} match(es) recorded in RAM (audio discarded).")

    def _retry_test(self) -> None:
        if self._wake_engine is not None:
            self._wake_engine.start_test_mode()
            self._testing = True
            self._btn_test.setText("STOP TEST")
            self._test_status.setText(f"Retry started — say '{self._phrase_edit.text().strip()}' 3 times...")

    def _repair_shortcut(self) -> None:
        res = create_or_repair_desktop_shortcut(assistant_name=self._assistant_name)
        msg = f"Desktop shortcut verified: {res.get('shortcut')}" if res.get("ok") else f"Shortcut error: {res.get('reason')}"
        self._msg_lbl.setText(msg)
        if self._on_log:
            self._on_log(f"{'OK' if res.get('ok') else 'ERR'}: {msg}")

    def _open_mic_privacy(self) -> None:
        if os.name == "nt":
            try:
                os.startfile("ms-settings:privacy-microphone")
                self._msg_lbl.setText("Opened Windows Microphone privacy settings.")
            except Exception as e:
                self._msg_lbl.setText(f"Could not open settings: {e}")

    def _save_and_apply(self) -> None:
        phrase = self._phrase_edit.text().strip()
        lang = str(self._lang_combo.currentData() or "en-US")
        alts = [a.strip() for a in self._alts_edit.text().split(",") if a.strip()]
        wake_on = self._chk_wake.isChecked()

        val = validate_wake_phrase(phrase, lang)
        if wake_on and not val["valid"]:
            self._msg_lbl.setText(f"Cannot enable: {val['error']}")
            return

        # Apply Windows sign-in startup registration cleanly
        want_startup = self._chk_startup.isChecked()
        want_quiet = self._chk_quiet.isChecked()
        set_windows_startup(want_startup, quiet_background=want_quiet)

        # Always exit test mode on save so live wake triggers aren't swallowed!
        if self._wake_engine is not None and (self._testing or self._wake_engine.test_mode):
            self._wake_engine.stop_test_mode()
            self._testing = False
            self._btn_test.setText("TEST PHRASE (3×)")
            self._test_status.setText("Test mode ended on save — live voice wake active.")

        # Atomic swap on live wake engine if attached
        if self._wake_engine is not None:
            if wake_on:
                sw = self._wake_engine.configure_atomic(
                    phrase=phrase, alternatives=alts, language=lang,
                    sensitivity=self._sens_slider.value() / 100.0,
                    enabled=True, load_backend=True,
                )
                print(f"[CustomWake] Updated: {sw}")
                if not sw.get("ok"):
                    self._msg_lbl.setText(f"Retained previous phrase: {sw.get('error')}")
                    return
            else:
                self._wake_engine.disable_immediately()
                print("[CustomWake] Disabled via Launch & Voice Wake.")

        picked_mic = str(self._mic_combo.currentData() or "")
        updates = {
            "desktop_launch_fullscreen": self._chk_fs.isChecked(),
            "start_at_signin": want_startup,
            "start_quietly_in_tray": want_quiet,
            "keep_in_tray_on_close": self._chk_tray_close.isChecked(),
            "return_to_tray_after_wake": self._chk_ret_tray.isChecked(),
            "keep_open_after_wake": self._chk_keep_open.isChecked(),
            "voice_wake_enabled": wake_on,
            "wake_phrase": phrase or "Hey F.R.I.D.A.Y.",
            "wake_alternatives": alts,
            "wake_language": lang,
            "wake_sensitivity": round(self._sens_slider.value() / 100.0, 2),
            "wake_chime": self._chk_chime.isChecked(),
            "command_timeout_sec": int(self._timeout_spin.value()),
            "preferred_mic": picked_mic,
        }
        saved = save_launch_wake_config(self._cfg_path, updates)
        saved["_mic_changed"] = picked_mic != self._initial_mic
        self._initial_mic = picked_mic
        # Keep main.py's single canonical input device in sync!
        try:
            from memory.config_manager import save_input_device
            save_input_device(picked_mic)
        except Exception:
            pass
        warn = f"  Warning: {val['warnings'][0]}" if val["warnings"] else ""
        self._msg_lbl.setText(f"Saved! Voice wake: {'ON' if wake_on else 'OFF'} ('{saved['wake_phrase']}').{warn}")
        if self._on_log:
            self._on_log(f"OK: Launch & Voice Wake saved — wake={'ON' if wake_on else 'OFF'} phrase='{saved['wake_phrase']}'")
        self.config_applied.emit(saved)

    def _close(self) -> None:
        self._meter_tmr.stop()
        self._stop_meter_preview()
        if self._testing and self._wake_engine is not None:
            self._wake_engine.stop_test_mode()
        self.hide()
        self.closed.emit()

    def closeEvent(self, e):
        self._meter_tmr.stop()
        self._stop_meter_preview()
        super().closeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_angular_panel(
            p, QRectF(self.rect()), cut=14.0,
            bg_top=qcol(Theme.PANEL_GLASS, 248),
            bg_bot=qcol(Theme.OBSIDIAN, 252),
            border_color=qcol(Theme.ELECTRIC_RED, 225),
            glow_color=qcol(Theme.CRIMSON, 95),
            accent_corners=True,
        )
        p.end()
