"""
Indian Spider-Man-themed PyQt6 UI components for F.R.I.D.A.Y.'s Adaptive Intelligence
and Reinforcement Learning system:
  - FeedbackBar: subtle inline response feedback strip beneath the Activity Log
  - IntelligenceOverlay: full Learning & Memory Dashboard accessible from ⚙
All displayed numbers come strictly from live SQLite records — zero fake data.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from ui_theme import (
    Theme, draw_angular_panel, heading_font, mono_font, qcol, ui_font,
)


def _fmt_ts(ts: float) -> str:
    if not ts:
        return "N/A"
    return time.strftime("%d %b %H:%M", time.localtime(ts))


class FeedbackBar(QWidget):
    """Compact translucent strip for immediate response feedback."""

    feedback_triggered = pyqtSignal(str)  # event key

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(4)

        lbl = QLabel("FEEDBACK")
        lbl.setFont(heading_font(6, bold=True, letter_spacing=0.9))
        lbl.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent; border: none;")
        lay.addWidget(lbl)
        lay.addStretch()

        buttons = [
            ("👍", "thumbs_up",  "Good response (+4)",               Theme.GREEN),
            ("👎", "thumbs_down","Poor response (-8)",               Theme.ELECTRIC_RED),
            ("✎",  "correct",    "Correct response",                 Theme.GOLD),
            ("★",  "remember",   "Remember this permanently",        Theme.CYAN),
            ("🗑", "forget",     "Forget matching memory",           Theme.TEXT_MED),
            ("↻",  "regenerate", "Regenerate last request (-4)",     Theme.SAFFRON),
        ]
        for icon, key, tip, hover_col in buttons:
            b = QPushButton(icon)
            b.setFixedSize(26, 22)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(ui_font(9))
            b.setStyleSheet(f"""
                QPushButton {{
                    background: rgba(8, 17, 36, 185);
                    color: {Theme.TEXT_MED};
                    border: 1px solid {Theme.CRIMSON_DARK};
                    border-radius: 4px;
                    padding: 0;
                }}
                QPushButton:hover {{
                    color: {hover_col};
                    border-color: {hover_col};
                    background: rgba(20, 32, 56, 230);
                }}
            """)
            b.clicked.connect(lambda _=False, k=key: self.feedback_triggered.emit(k))
            lay.addWidget(b)


class IntelligenceOverlay(QWidget):
    """Floating Learning & Adaptive Memory dashboard opened from ⚙ Settings."""

    _OW, _OH = 660, 560
    closed = pyqtSignal()

    def __init__(self, intel, on_log=None, parent=None):
        super().__init__(parent)
        self._intel = intel
        self._on_log = on_log
        self.setFixedSize(self._OW, self._OH)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(8)

        # Header row
        hdr = QHBoxLayout()
        title = QLabel("INTELLIGENCE & LEARNING")
        title.setFont(heading_font(12, bold=True, letter_spacing=1.6))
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

        # Live Metrics Grid (real recorded data only)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        self._stat_labels: dict[str, QLabel] = {}
        stat_defs = [
            ("learning_status", "LEARNING", 0, 0),
            ("memory_status",   "MEMORY",   0, 1),
            ("memories_total",  "MEMORIES", 0, 2),
            ("prefs_total",     "PREFERENCES", 0, 3),
            ("corrections",     "CORRECTIONS", 1, 0),
            ("task_success",    "TASK SUCCESS", 1, 1),
            ("feedback_score",  "FEEDBACK AVG", 1, 2),
            ("repeat_err",      "REPEAT ERR", 1, 3),
            ("policy_ver",      "POLICY VER", 2, 0),
            ("last_update",     "LAST UPDATE", 2, 1),
        ]
        for key, label, r, c in stat_defs:
            box = QFrame()
            box.setStyleSheet(f"""
                QFrame {{
                    background: rgba(9, 21, 43, 215);
                    border: 1px solid {Theme.CRIMSON_MUTE};
                    border-radius: 5px;
                }}
            """)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(7, 4, 7, 4)
            bl.setSpacing(1)
            kl = QLabel(label)
            kl.setFont(heading_font(6, bold=True, letter_spacing=0.8))
            kl.setStyleSheet(f"color: {Theme.TEXT_DIM}; border: none; background: transparent;")
            vl = QLabel("—")
            vl.setFont(mono_font(9, bold=True))
            vl.setStyleSheet(f"color: {Theme.CYAN}; border: none; background: transparent;")
            bl.addWidget(kl)
            bl.addWidget(vl)
            self._stat_labels[key] = vl
            grid.addWidget(box, r, c)

        # Autonomy level selector spanning last 2 cells
        aut_box = QFrame()
        aut_box.setStyleSheet(f"""
            QFrame {{
                background: rgba(9, 21, 43, 215);
                border: 1px solid {Theme.CRIMSON_MUTE};
                border-radius: 5px;
            }}
        """)
        al = QVBoxLayout(aut_box)
        al.setContentsMargins(7, 4, 7, 4)
        al.setSpacing(1)
        akl = QLabel("AUTONOMY LEVEL")
        akl.setFont(heading_font(6, bold=True, letter_spacing=0.8))
        akl.setStyleSheet(f"color: {Theme.TEXT_DIM}; border: none; background: transparent;")
        self._aut_combo = QComboBox()
        self._aut_combo.addItems(["L1 — Assisted", "L2 — Semi-Autonomous", "L3 — Advanced (Bounded)"])
        self._aut_combo.setFont(ui_font(8, bold=True))
        self._aut_combo.setStyleSheet(f"""
            QComboBox {{
                background: {Theme.NAVY_DEEP}; color: {Theme.GOLD};
                border: 1px solid {Theme.CRIMSON_DARK}; border-radius: 3px;
                padding: 1px 6px;
            }}
        """)
        self._aut_combo.currentIndexChanged.connect(self._on_autonomy_changed)
        al.addWidget(akl)
        al.addWidget(self._aut_combo)
        grid.addWidget(aut_box, 2, 2, 1, 2)
        root.addLayout(grid)

        # Privacy & Learning Toggle Buttons
        trow = QHBoxLayout()
        trow.setSpacing(6)
        self._btn_learn = self._make_btn("LEARNING: ON")
        self._btn_learn.clicked.connect(self._toggle_learning)
        self._btn_mem = self._make_btn("LONG-TERM: ON")
        self._btn_mem.clicked.connect(self._toggle_memory)
        self._btn_priv = self._make_btn("PRIVATE MODE: OFF")
        self._btn_priv.clicked.connect(self._toggle_private)
        for b in (self._btn_learn, self._btn_mem, self._btn_priv):
            trow.addWidget(b, 1)
        root.addLayout(trow)

        # Granular Privacy & Offline Controls
        prow2 = QHBoxLayout()
        prow2.setSpacing(6)
        self._btn_cvis = self._make_btn("CLOUD VISION: ON")
        self._btn_cvis.clicked.connect(self._toggle_cloud_vision)
        self._btn_clip = self._make_btn("CLIPBOARD: ON")
        self._btn_clip.clicked.connect(self._toggle_clipboard_mon)
        self._btn_shield = self._make_btn("WINDOW SHIELD: ON")
        self._btn_shield.clicked.connect(self._toggle_window_shield)
        self._btn_offline = self._make_btn("OFFLINE MODE: OFF")
        self._btn_offline.clicked.connect(self._toggle_offline_mode)
        for b in (self._btn_cvis, self._btn_clip, self._btn_shield, self._btn_offline):
            prow2.addWidget(b, 1)
        root.addLayout(prow2)

        # Saved Memories Browser
        mlbl = QLabel("SAVED MEMORIES (SELECT TO EDIT OR DELETE)")
        mlbl.setFont(heading_font(7, bold=True, letter_spacing=1.0))
        mlbl.setStyleSheet(f"color: {Theme.TEXT_MED}; background: transparent; border: none;")
        root.addWidget(mlbl)

        srow = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Filter memories...")
        self._search.setFont(ui_font(9))
        self._search.setStyleSheet(f"""
            QLineEdit {{
                background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px;
                padding: 4px 8px;
            }}
        """)
        self._search.textChanged.connect(self._refresh_memories)
        srow.addWidget(self._search, 1)
        add_btn = self._make_btn("+ ADD")
        add_btn.clicked.connect(self._add_memory)
        edit_btn = self._make_btn("EDIT")
        edit_btn.clicked.connect(self._edit_memory)
        del_btn = self._make_btn("DELETE", danger=True)
        del_btn.clicked.connect(self._delete_memory)
        for b in (add_btn, edit_btn, del_btn):
            srow.addWidget(b)
        root.addLayout(srow)

        self._mem_list = QListWidget()
        self._mem_list.setFont(ui_font(9))
        self._mem_list.setStyleSheet(f"""
            QListWidget {{
                background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON_DARK}; border-radius: 5px;
                padding: 4px;
            }}
            QListWidget::item {{ padding: 4px 6px; border-radius: 3px; }}
            QListWidget::item:selected {{ background: rgba(0, 217, 255, 55); color: {Theme.TEXT_PRIMARY}; }}
        """)
        root.addWidget(self._mem_list, 1)

        # Policy rollback + data controls
        prow = QHBoxLayout()
        prow.setSpacing(6)
        self._ver_combo = QComboBox()
        self._ver_combo.setFont(mono_font(8))
        self._ver_combo.setStyleSheet(f"""
            QComboBox {{
                background: {Theme.NAVY_DEEP}; color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px;
                padding: 3px 6px;
            }}
        """)
        prow.addWidget(self._ver_combo, 1)

        btn_rb = self._make_btn("RESTORE VER")
        btn_rb.clicked.connect(self._rollback_policy)
        btn_rst = self._make_btn("RESET POLICY")
        btn_rst.clicked.connect(self._reset_policy)
        btn_exp = self._make_btn("EXPORT JSON")
        btn_exp.clicked.connect(self._export_data)
        btn_clr = self._make_btn("CLEAR HISTORY", danger=True)
        btn_clr.clicked.connect(self._clear_history)
        for b in (btn_rb, btn_rst, btn_exp, btn_clr):
            prow.addWidget(b)
        root.addLayout(prow)

        self.refresh()

    def _make_btn(self, text: str, danger: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(27)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(heading_font(7, bold=True, letter_spacing=0.6))
        bc = Theme.ELECTRIC_RED if danger else Theme.CRIMSON_MUTE
        b.setStyleSheet(f"""
            QPushButton {{
                background: rgba(14, 22, 42, 230); color: {Theme.TEXT_PRIMARY};
                border: 1px solid {bc}; border-radius: 4px; padding: 0 9px;
            }}
            QPushButton:hover {{
                background: {'rgba(229,9,36,90)' if danger else 'rgba(0,217,255,40)'};
                border-color: {Theme.ELECTRIC_RED if danger else Theme.CYAN};
            }}
        """)
        return b

    def _log(self, msg: str) -> None:
        if self._on_log:
            try:
                self._on_log(msg)
            except Exception:
                pass

    def refresh(self) -> None:
        if self._intel is None:
            return
        st = self._intel.dashboard_stats()
        priv = st["privacy"]

        self._stat_labels["learning_status"].setText("ON" if (priv["learning_enabled"] and not priv["private_mode"]) else "OFF")
        self._stat_labels["learning_status"].setStyleSheet(
            f"color: {Theme.GREEN if (priv['learning_enabled'] and not priv['private_mode']) else Theme.ELECTRIC_RED}; border: none; background: transparent;"
        )
        self._stat_labels["memory_status"].setText("PRIVATE" if priv["private_mode"] else ("ON" if priv["long_term_memory_enabled"] else "OFF"))
        self._stat_labels["memories_total"].setText(str(st["total_memories"]))
        self._stat_labels["prefs_total"].setText(str(st["learned_preferences"]))
        self._stat_labels["corrections"].setText(str(st["corrections_total"]))
        self._stat_labels["task_success"].setText(
            f"{st['task_success_rate']:.0f}%" if st["task_success_rate"] is not None else "N/A"
        )
        self._stat_labels["feedback_score"].setText(
            f"{st['feedback_score']:+.1f}" if st["feedback_score"] is not None else "N/A"
        )
        self._stat_labels["repeat_err"].setText(
            f"{st['repeated_error_rate']:.0f}%" if st["repeated_error_rate"] is not None else "0%"
        )
        self._stat_labels["policy_ver"].setText(str(st["policy_version"]))
        self._stat_labels["last_update"].setText(_fmt_ts(st["last_update_ts"]))

        self._aut_combo.blockSignals(True)
        self._aut_combo.setCurrentIndex(max(0, min(2, int(st["autonomy_level"]) - 1)))
        self._aut_combo.blockSignals(False)

        self._btn_learn.setText(f"LEARNING: {'ON' if priv['learning_enabled'] else 'OFF'}")
        self._btn_mem.setText(f"LONG-TERM: {'ON' if priv['long_term_memory_enabled'] else 'OFF'}")
        self._btn_priv.setText(f"PRIVATE MODE: {'ON' if priv['private_mode'] else 'OFF'}")
        self._btn_cvis.setText(f"CLOUD VISION: {'ON' if priv.get('allow_cloud_vision', True) else 'OFF'}")
        self._btn_clip.setText(f"CLIPBOARD: {'ON' if priv.get('allow_clipboard_monitor', True) else 'OFF'}")
        self._btn_shield.setText(f"WINDOW SHIELD: {'ON' if priv.get('sensitive_window_shield', True) else 'OFF'}")
        try:
            from memory.config_manager import get_offline_mode
            self._btn_offline.setText(f"OFFLINE MODE: {'ON' if get_offline_mode() else 'OFF'}")
        except Exception:
            pass

        self._ver_combo.clear()
        for v in st.get("policy_versions", []):
            tag = " [ACTIVE]" if v.get("is_active") else ""
            self._ver_combo.addItem(f"{v['version_id']}{tag}", v["version_id"])

        self._refresh_memories()

    def _refresh_memories(self) -> None:
        self._mem_list.clear()
        if self._intel is None:
            return
        filt = self._search.text().strip().casefold()
        for m in self._intel.memory.list_memories(limit=200):
            line = f"[{m['category']}] {'★ ' if m['pinned'] else ''}{m['content']}"
            if filt and filt not in line.casefold():
                continue
            item = QListWidgetItem(line)
            item.setData(Qt.ItemDataRole.UserRole, m["memory_id"])
            self._mem_list.addItem(item)

    def _on_autonomy_changed(self, idx: int) -> None:
        if self._intel:
            self._intel.autonomy.set_level(idx + 1)
            self._log(f"SYS: Autonomy level set to L{idx + 1}.")

    def _toggle_learning(self) -> None:
        if self._intel:
            self._intel.privacy.set_learning_enabled(not self._intel.privacy._learning_enabled)
            self.refresh()

    def _toggle_memory(self) -> None:
        if self._intel:
            self._intel.privacy.set_long_term_enabled(not self._intel.privacy._long_term_enabled)
            self.refresh()

    def _toggle_private(self) -> None:
        if self._intel:
            nxt = not self._intel.privacy.private_mode
            self._intel.privacy.set_private_mode(nxt)
            self._log(f"SYS: Private conversation mode {'enabled' if nxt else 'disabled'}.")
            self.refresh()

    def _toggle_cloud_vision(self) -> None:
        if self._intel:
            nxt = not self._intel.privacy._allow_cloud_vision
            self._intel.privacy.set_allow_cloud_vision(nxt)
            self._log(f"SYS: Cloud vision capture {'enabled' if nxt else 'local-only'}.")
            self.refresh()

    def _toggle_clipboard_mon(self) -> None:
        if self._intel:
            nxt = not self._intel.privacy._allow_clipboard_monitor
            self._intel.privacy.set_allow_clipboard_monitor(nxt)
            self._log(f"SYS: Clipboard monitoring {'enabled' if nxt else 'disabled'}.")
            self.refresh()

    def _toggle_window_shield(self) -> None:
        if self._intel:
            nxt = not self._intel.privacy._sensitive_window_shield
            self._intel.privacy.set_sensitive_window_shield(nxt)
            self._log(f"SYS: Sensitive window shield {'enabled' if nxt else 'disabled'}.")
            self.refresh()

    def _toggle_offline_mode(self) -> None:
        try:
            from memory.config_manager import get_offline_mode, save_offline_mode
            nxt = not get_offline_mode()
            save_offline_mode(nxt)
            self._log(f"SYS: Offline mode {'enabled' if nxt else 'disabled'}.")
        except Exception as e:
            self._log(f"ERR: Offline toggle failed: {e}")
        self.refresh()

    def _add_memory(self) -> None:
        text, ok = QInputDialog.getText(self, "Add Memory", "Content to remember:")
        if ok and text.strip():
            res = self._intel.memory.save_memory(
                text.strip(), category="notes", importance=0.85,
                confirmed=True, pinned=True, explicit_user_request=True,
            )
            if not res.get("saved"):
                QMessageBox.warning(self, "Memory Blocked", f"Could not save: {res.get('reason')}")
            self.refresh()

    def _edit_memory(self) -> None:
        cur = self._mem_list.currentItem()
        if not cur:
            return
        mid = cur.data(Qt.ItemDataRole.UserRole)
        new_txt, ok = QInputDialog.getText(self, "Edit Memory", "Updated content:")
        if ok and new_txt.strip():
            if not self._intel.memory.edit_memory(mid, new_txt.strip()):
                QMessageBox.warning(self, "Edit Blocked", "Rejected (empty or sensitive content).")
            self.refresh()

    def _delete_memory(self) -> None:
        cur = self._mem_list.currentItem()
        if not cur:
            return
        mid = cur.data(Qt.ItemDataRole.UserRole)
        if self._intel.memory.delete_memory(mid):
            self._log("SYS: Memory deleted (structured + vector index).")
        self.refresh()

    def _rollback_policy(self) -> None:
        vid = self._ver_combo.currentData()
        if vid and self._intel.policy.rollback_to(vid):
            self._log(f"SYS: Learning policy restored to {vid}.")
            self.refresh()

    def _reset_policy(self) -> None:
        vid = self._intel.policy.reset()
        self._log(f"SYS: Learning policy reset ({vid}).")
        self.refresh()

    def _export_data(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Personalization Data",
            str(Path.home() / "friday_intelligence_export.json"),
            "JSON (*.json)",
        )
        if path:
            data = self._intel.export_user_data()
            Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            self._log(f"FILE: Exported intelligence data to {Path(path).name}")

    def _clear_history(self) -> None:
        ans = QMessageBox.question(
            self, "Clear Learning History",
            "Delete all recorded episodes, corrections, interactions, and reward history?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._intel.clear_learning_history()
            self._log("SYS: Learning history cleared.")
            self.refresh()

    def _close(self) -> None:
        self.hide()
        self.closed.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_angular_panel(
            p, QRectF(self.rect()), cut=14.0,
            bg_top=qcol(Theme.PANEL_GLASS, 246),
            bg_bot=qcol(Theme.OBSIDIAN, 250),
            border_color=qcol(Theme.ELECTRIC_RED, 220),
            glow_color=qcol(Theme.CRIMSON, 95),
            accent_corners=True,
        )
        p.end()
