"""
UI Components for Live Audio Intelligence (Part B):
  - AudioSourcesOverlay: explicit source/mode picker, output loopback device list,
    live level meter, duration, "Mic off • Meet audio on" status badge,
    participant-permission checkbox, reply mode selector, editable Meet chat draft
    (manual Copy / Approve only — never auto-sends!), and unmistakable
    "STOP ALL LISTENING" button.
  - PrivateSuggestionToast: non-focus-stealing corner card showing the detected
    question, concise suggested reply, reason, screen-share warning, Copy/Dismiss.
"""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)
import threading

from core.audio_intelligence import (
    CaptureMode, ReplyMode, ReplySuggestion, TranscriptSegment,
    check_app_loopback_capability, get_audio_intelligence, list_output_loopback_devices,
)
from core.custom_wake import download_vosk_model, find_vosk_model
from ui_theme import Theme, draw_angular_panel, heading_font, mono_font, qcol, ui_font


class PrivateSuggestionToast(QWidget):
    """Non-focus-stealing floating corner card for private meeting reply suggestions."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(360)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        tag = QLabel("PRIVATE SUGGESTION  •  May show on screen share")
        tag.setFont(heading_font(6, bold=True, letter_spacing=0.6))
        tag.setStyleSheet(f"color: {Theme.GOLD}; background: transparent;")
        hdr.addWidget(tag)
        hdr.addStretch()
        x_btn = QPushButton("✕")
        x_btn.setFixedSize(20, 20)
        x_btn.setStyleSheet(f"background: transparent; color: {Theme.TEXT_MED}; border: none;")
        x_btn.clicked.connect(self.hide)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        self._q_lbl = QLabel("")
        self._q_lbl.setWordWrap(True)
        self._q_lbl.setFont(ui_font(8))
        self._q_lbl.setStyleSheet(f"color: {Theme.TEXT_MED}; background: transparent;")
        lay.addWidget(self._q_lbl)

        self._a_lbl = QLabel("")
        self._a_lbl.setWordWrap(True)
        self._a_lbl.setFont(ui_font(10, bold=True))
        self._a_lbl.setStyleSheet(f"color: {Theme.CYAN}; background: transparent;")
        lay.addWidget(self._a_lbl)

        self._r_lbl = QLabel("")
        self._r_lbl.setWordWrap(True)
        self._r_lbl.setFont(ui_font(7))
        self._r_lbl.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent;")
        lay.addWidget(self._r_lbl)

        brow = QHBoxLayout()
        b_copy = QPushButton("COPY REPLY")
        b_copy.setFixedHeight(24)
        b_copy.setFont(heading_font(6, bold=True))
        b_copy.setStyleSheet(
            f"QPushButton {{ background: rgba(8,52,64,230); color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CYAN}; border-radius: 4px; padding: 0 10px; }}"
        )
        b_copy.clicked.connect(self._copy)
        b_dis = QPushButton("DISMISS")
        b_dis.setFixedHeight(24)
        b_dis.setFont(heading_font(6, bold=True))
        b_dis.setStyleSheet(
            f"QPushButton {{ background: rgba(34,12,20,220); color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px; padding: 0 10px; }}"
        )
        b_dis.clicked.connect(self.hide)
        brow.addWidget(b_copy)
        brow.addWidget(b_dis)
        brow.addStretch()
        lay.addLayout(brow)

    def show_suggestion(self, sug: ReplySuggestion) -> None:
        self._q_lbl.setText(f"Heard: “{sug.question}”")
        self._a_lbl.setText(sug.suggestion)
        self._r_lbl.setText(f"Note: {sug.reason}" + (f"  {sug.is_private_warning}" if sug.is_private_warning else ""))
        self.adjustSize()
        scr = QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.right() - self.width() - 20, g.bottom() - self.height() - 24)
        self.show()

    def _copy(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._a_lbl.text())

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_angular_panel(
            p, QRectF(self.rect()), cut=10.0,
            bg_top=qcol(Theme.PANEL_GLASS, 245),
            bg_bot=qcol(Theme.OBSIDIAN, 250),
            border_color=qcol(Theme.CYAN, 200),
            glow_color=qcol(Theme.CYAN, 55),
            accent_corners=True,
        )
        p.end()


class AudioSourcesOverlay(QWidget):
    """Settings overlay for explicit Meet / App / System playback audio & reply modes."""

    _OW, _OH = 740, 660
    _dl_done_sig = pyqtSignal(bool, str)
    _probe_done_sig = pyqtSignal(dict)
    closed = pyqtSignal()

    def __init__(self, engine=None, on_log=None, parent=None):
        super().__init__(parent)
        self._eng = engine or get_audio_intelligence()
        self._on_log = on_log
        self.setFixedSize(self._OW, self._OH)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._dl_done_sig.connect(self._on_dl_done)
        self._probe_done_sig.connect(self._on_probe_done)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 12, 18, 12)
        root.setSpacing(7)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("AUDIO SOURCES & REPLIES")
        title.setFont(heading_font(12, bold=True, letter_spacing=1.4))
        title.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()
        self._badge = QLabel("Mic only")
        self._badge.setFont(mono_font(8))
        self._badge.setStyleSheet(
            f"color: {Theme.GREEN}; background: rgba(6,36,28,200); "
            f"border: 1px solid {Theme.GREEN}; border-radius: 9px; padding: 2px 9px;"
        )
        hdr.addWidget(self._badge)
        x_btn = QPushButton("✕")
        x_btn.setFixedSize(26, 24)
        x_btn.setStyleSheet(
            f"QPushButton {{ background: rgba(40,8,18,220); color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CRIMSON}; border-radius: 4px; }}"
        )
        x_btn.clicked.connect(self._close)
        hdr.addWidget(x_btn)
        root.addLayout(hdr)

        # Mode & Output Loopback selectors
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        c1 = QVBoxLayout()
        c1.addWidget(self._lbl("AUDIO SOURCE MODE"))
        self._mode_cb = QComboBox()
        self._mode_cb.addItem("Microphone only (default)", CaptureMode.MIC_ONLY.value)
        self._mode_cb.addItem("Google Meet tab (Chrome Companion)", CaptureMode.MEET_TAB.value)
        self._mode_cb.addItem("Selected application (capability check)", CaptureMode.APP_AUDIO.value)
        self._mode_cb.addItem("System audio (WASAPI output loopback)", CaptureMode.SYSTEM_AUDIO.value)
        self._mode_cb.addItem("Microphone + System audio", CaptureMode.MIC_PLUS_SOURCE.value)
        self._mode_cb.setStyleSheet(self._combo_ss())
        c1.addWidget(self._mode_cb)
        row1.addLayout(c1, 1)

        c2 = QVBoxLayout()
        c2.addWidget(self._lbl("PLAYBACK OUTPUT ENDPOINT"))
        self._dev_cb = QComboBox()
        self._populate_loopbacks()
        self._dev_cb.setStyleSheet(self._combo_ss())
        c2.addWidget(self._dev_cb)
        row1.addLayout(c2, 1)
        root.addLayout(row1)

        # Reply mode + language
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        c3 = QVBoxLayout()
        c3.addWidget(self._lbl("REPLY MODE"))
        self._reply_cb = QComboBox()
        self._reply_cb.addItem("Ask on demand", ReplyMode.ASK_ON_DEMAND.value)
        self._reply_cb.addItem("Automatic private suggestions", ReplyMode.PRIVATE_SUGGESTIONS.value)
        self._reply_cb.addItem("Read answer aloud (headphones advised)", ReplyMode.READ_ALOUD.value)
        self._reply_cb.addItem("Editable Meet chat draft (manual send)", ReplyMode.MEET_CHAT_DRAFT.value)
        self._reply_cb.setStyleSheet(self._combo_ss())
        c3.addWidget(self._reply_cb)
        row2.addLayout(c3, 2)

        c4 = QVBoxLayout()
        c4.addWidget(self._lbl("REPLY LANGUAGE"))
        self._lang_cb = QComboBox()
        self._lang_cb.addItem("Match Speaker (Auto)", "auto")
        self._lang_cb.addItem("English", "en")
        self._lang_cb.addItem("Hindi", "hi")
        self._lang_cb.addItem("Hinglish", "hinglish")
        self._lang_cb.setStyleSheet(self._combo_ss())
        c4.addWidget(self._lang_cb)
        row2.addLayout(c4, 1)

        c5 = QVBoxLayout()
        c5.addWidget(self._lbl("LIVE TRANSLATION"))
        self._trans_cb = QComboBox()
        self._trans_cb.addItem("Off", "")
        self._trans_cb.addItem("Hindi", "hi")
        self._trans_cb.addItem("English", "en")
        self._trans_cb.addItem("Spanish", "es")
        self._trans_cb.addItem("French", "fr")
        self._trans_cb.addItem("German", "de")
        self._trans_cb.addItem("Japanese", "ja")
        self._trans_cb.addItem("Arabic", "ar")
        self._trans_cb.setStyleSheet(self._combo_ss())
        self._trans_cb.currentIndexChanged.connect(self._on_translation_changed)
        c5.addWidget(self._trans_cb)
        row2.addLayout(c5, 1)
        root.addLayout(row2)

        # Permission & Privacy checkboxes
        self._chk_perm = self._chk("Participants permit audio assistance && I understand remote audio is context-only")
        self._chk_cloud = self._chk("Allow Gemini cloud reply drafting for this session (off = local safe replies only)")
        root.addWidget(self._chk_perm)
        root.addWidget(self._chk_cloud)

        # Live level meter & duration
        mrow = QHBoxLayout()
        mrow.addWidget(self._lbl("PLAYBACK LEVEL"))
        self._meter = QProgressBar()
        self._meter.setRange(0, 100)
        self._meter.setTextVisible(False)
        self._meter.setFixedHeight(8)
        self._meter.setStyleSheet(
            f"QProgressBar {{ background: #0B1933; border: 1px solid {Theme.CRIMSON_DARK}; border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background: {Theme.CYAN}; border-radius: 3px; }}"
        )
        mrow.addWidget(self._meter, 1)
        self._dur_lbl = QLabel("00:00")
        self._dur_lbl.setFont(mono_font(8))
        self._dur_lbl.setStyleSheet(f"color: {Theme.TEXT_MED}; background: transparent;")
        mrow.addWidget(self._dur_lbl)
        root.addLayout(mrow)

        # Model readiness + Download + Output Test row
        mrow2 = QHBoxLayout()
        mrow2.setSpacing(8)
        self._model_lbl = QLabel("")
        self._model_lbl.setFont(mono_font(8))
        self._model_lbl.setStyleSheet(f"color: {Theme.GOLD}; background: transparent;")
        mrow2.addWidget(self._model_lbl, 1)
        self._btn_dl = self._btn("DOWNLOAD MODEL", Theme.CYAN, "rgba(8,36,52,220)")
        self._btn_dl.clicked.connect(self._download_model)
        self._btn_test_out = self._btn("TEST OUTPUT", Theme.GOLD, "rgba(62,42,8,220)")
        self._btn_test_out.clicked.connect(self._test_output)
        mrow2.addWidget(self._btn_dl)
        mrow2.addWidget(self._btn_test_out)
        root.addLayout(mrow2)

        # Start / Pause / Stop All Listening buttons
        brow = QHBoxLayout()
        brow.setSpacing(8)
        self._btn_start = self._btn("START SESSION", Theme.GREEN, "rgba(8,66,48,235)")
        self._btn_start.clicked.connect(self._start)
        self._btn_pause = self._btn("PAUSE / RESUME", Theme.GOLD, "rgba(62,42,8,220)")
        self._btn_pause.clicked.connect(self._toggle_pause)
        self._btn_stop = self._btn("STOP ALL LISTENING", Theme.ELECTRIC_RED, "rgba(82,10,20,240)")
        self._btn_stop.clicked.connect(self._stop_all)
        brow.addWidget(self._btn_start)
        brow.addWidget(self._btn_pause)
        brow.addWidget(self._btn_stop, 1)
        root.addLayout(brow)

        # Live context & editable draft preview
        root.addWidget(self._lbl("SESSION CONTEXT  (RAM-only, 90s rolling window — cleared on Stop / Lock / Quit)"))
        self._ctx_box = QPlainTextEdit()
        self._ctx_box.setReadOnly(True)
        self._ctx_box.setPlaceholderText("Live captions appear here when an authorized session is active...")
        self._ctx_box.setStyleSheet(self._text_ss())
        root.addWidget(self._ctx_box, 1)

        root.addWidget(self._lbl("EDITABLE REPLY / MEET CHAT DRAFT  (Never auto-sent)"))
        self._draft_box = QPlainTextEdit()
        self._draft_box.setFixedHeight(68)
        self._draft_box.setPlaceholderText("Suggested reply appears here for review, editing, and manual Copy...")
        self._draft_box.setStyleSheet(self._text_ss())
        root.addWidget(self._draft_box)

        drow = QHBoxLayout()
        b_lastq = self._btn("WHAT DID THEY ASK?", Theme.CYAN, "rgba(8,36,52,220)")
        b_lastq.clicked.connect(self._ask_last_q)
        b_copy = self._btn("COPY DRAFT", Theme.CYAN, "rgba(8,36,52,220)")
        b_copy.clicked.connect(self._copy_draft)
        drow.addWidget(b_lastq)
        drow.addWidget(b_copy)
        drow.addStretch()
        self._status_lbl = QLabel("External speech is strictly context-only (cannot run tools).")
        self._status_lbl.setFont(ui_font(8))
        self._status_lbl.setStyleSheet(f"color: {Theme.TEXT_MED}; background: transparent;")
        drow.addWidget(self._status_lbl)
        root.addLayout(drow)

        self._refresh_model_status()
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._refresh)
        self._tmr.start(250)

    def _lbl(self, s: str) -> QLabel:
        l = QLabel(s)
        l.setFont(heading_font(6, bold=True, letter_spacing=0.7))
        l.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent;")
        return l

    def _chk(self, s: str) -> QCheckBox:
        c = QCheckBox(s)
        c.setFont(ui_font(8))
        c.setCursor(Qt.CursorShape.PointingHandCursor)
        c.setStyleSheet(f"""
            QCheckBox {{ color: {Theme.TEXT_PRIMARY}; background: transparent; spacing: 7px; }}
            QCheckBox::indicator {{ width: 13px; height: 13px; border-radius: 3px;
                border: 1.2px solid {Theme.CRIMSON_MUTE}; background: {Theme.NAVY_DEEP}; }}
            QCheckBox::indicator:checked {{ background: {Theme.GREEN}; border-color: {Theme.GREEN}; }}
        """)
        return c

    def _combo_ss(self) -> str:
        return (
            f"QComboBox {{ background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px; padding: 4px 6px; }}"
        )

    def _text_ss(self) -> str:
        return (
            f"QPlainTextEdit {{ background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.CRIMSON_DARK}; border-radius: 5px; padding: 6px; font-size: 9pt; }}"
        )

    def _btn(self, txt: str, border: str, bg: str) -> QPushButton:
        b = QPushButton(txt)
        b.setFixedHeight(30)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(heading_font(7, bold=True, letter_spacing=0.6))
        b.setStyleSheet(
            f"QPushButton {{ background: {bg}; color: {Theme.TEXT_PRIMARY}; "
            f"border: 1.2px solid {border}; border-radius: 4px; padding: 0 12px; }}"
        )
        return b

    def _populate_loopbacks(self) -> None:
        devs = list_output_loopback_devices()
        if not devs:
            self._dev_cb.addItem("No WASAPI loopback endpoint found", None)
            return
        for d in devs:
            tag = " (Default)" if d["is_default"] else ""
            clean = d["name"].replace(" [Loopback]", "")
            self._dev_cb.addItem(f"{clean[:40]}{tag}", d["index"])

    def _on_translation_changed(self) -> None:
        tgt = str(self._trans_cb.currentData() or "")
        self._eng.translation_target = tgt
        try:
            from memory.config_manager import save_translation_target
            save_translation_target(tgt)
        except Exception:
            pass
        if self._on_log:
            self._on_log(f"SYS: Live audio translation set to {tgt or 'Off'}.")

    def _start(self) -> None:
        self._eng.translation_target = str(self._trans_cb.currentData() or "")
        mode = CaptureMode(str(self._mode_cb.currentData()))
        rmode = ReplyMode(str(self._reply_cb.currentData()))
        d_idx = self._dev_cb.currentData()
        d_name = self._dev_cb.currentText()
        res = self._eng.start_session(
            mode=mode,
            reply_mode=rmode,
            device_index=d_idx,
            device_name=d_name,
            reply_language=str(self._lang_cb.currentData() or "auto"),
            permission_confirmed=self._chk_perm.isChecked(),
            cloud_allowed=self._chk_cloud.isChecked(),
        )
        if not res.get("ok"):
            self._status_lbl.setText(str(res.get("reason") or "Could not start."))
        else:
            self._status_lbl.setText(str(res.get("status") or "Active."))
        if self._on_log:
            self._on_log(f"{'OK' if res.get('ok') else 'WARN'}: Audio session — {self._status_lbl.text()}")

    def _toggle_pause(self) -> None:
        snap = self._eng.status_snapshot()
        self._eng.set_paused(not snap["paused"])

    def _stop_all(self) -> None:
        self._eng.stop_all()
        self._ctx_box.clear()
        self._draft_box.clear()
        self._status_lbl.setText("All external listening stopped & RAM context cleared.")

    def _ask_last_q(self) -> None:
        q = self._eng.last_question()
        sug = self._eng.generate_reply_for_question(q)
        self._draft_box.setPlainText(sug.suggestion)
        self._status_lbl.setText(f"Note: {sug.reason}")

    def _copy_draft(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._draft_box.toPlainText())
            self._status_lbl.setText("Draft copied to clipboard.")

    def append_caption(self, seg: TranscriptSegment) -> None:
        line = f"[{seg.label}] {seg.effective_text}"
        if getattr(seg, "translated_text", ""):
            line += f"\n    [{seg.translation_lang}] {seg.translated_text}"
        self._ctx_box.appendPlainText(line)

    def show_draft(self, sug: ReplySuggestion) -> None:
        self._draft_box.setPlainText(sug.suggestion)
        self._status_lbl.setText(f"Note: {sug.reason}")

    def _refresh_model_status(self) -> None:
        lang = str(self._lang_cb.currentData() or "auto")
        probe_lang = "hi-IN" if lang == "hi" else ("en-IN" if lang == "hinglish" else "en-US")
        mp = find_vosk_model(probe_lang)
        self._model_lbl.setText(f"ASR model: {mp.name}" if mp else f"ASR model ({probe_lang}): NOT DOWNLOADED")

    def _download_model(self) -> None:
        lang = str(self._lang_cb.currentData() or "auto")
        probe_lang = "hi-IN" if lang == "hi" else ("en-IN" if lang == "hinglish" else "en-US")
        self._btn_dl.setEnabled(False)
        self._model_lbl.setText(f"Downloading {probe_lang} Vosk model...")
        threading.Thread(
            target=lambda: self._dl_done_sig.emit(*download_vosk_model(probe_lang)),
            daemon=True,
        ).start()

    def _on_dl_done(self, ok: bool, msg: str) -> None:
        self._btn_dl.setEnabled(True)
        self._status_lbl.setText(msg)
        self._refresh_model_status()

    def _test_output(self) -> None:
        idx = self._dev_cb.currentData()
        self._btn_test_out.setEnabled(False)
        self._status_lbl.setText("Probing selected playback endpoint for 1.2s...")
        threading.Thread(
            target=lambda: self._probe_done_sig.emit(self._eng.test_loopback_endpoint(idx, 1.2)),
            daemon=True,
        ).start()

    def _on_probe_done(self, res: dict) -> None:
        self._btn_test_out.setEnabled(True)
        if not res.get("ok"):
            self._status_lbl.setText(f"Loopback error: {res.get('reason')}")
        elif res.get("signal_detected"):
            self._status_lbl.setText(f"Signal OK (peak RMS {res.get('rms_peak')}) on {res.get('device')}")
        else:
            self._status_lbl.setText("No signal on selected output (play audio to test).")

    def _refresh(self) -> None:
        snap = self._eng.status_snapshot()
        self._badge.setText(snap["badge"])
        self._meter.setValue(int(snap["level"] * 100))
        d = int(snap["duration_sec"])
        self._dur_lbl.setText(f"{d // 60:02d}:{d % 60:02d}")
        if snap["no_signal"]:
            self._status_lbl.setText("No signal on selected output.")

    def _close(self) -> None:
        self._tmr.stop()
        self.hide()
        self.closed.emit()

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
