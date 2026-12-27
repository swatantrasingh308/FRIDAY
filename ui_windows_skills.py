"""
Indian Spider-Man-themed "Windows Skills" settings overlay for F.R.I.D.A.Y..
Shows:
  - Windows 11 build/edition & live catalog/workflow counts
  - Application Catalog (Discover, Launch verified, Task verified, Needs teaching, Blocked)
  - Project toolchain inspection & "Why is this tool failing?" diagnostics
  - Windows 11 Settings quick open & Microphone Privacy check
  - Teach F.R.I.D.A.Y. controls (Start, Save, Test on copy, Forget, Stop/Cancel)
  - Recent sanitized events
"""

from __future__ import annotations

import threading
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import (
    QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from ui_theme import Theme, draw_angular_panel, heading_font, mono_font, qcol, ui_font
from windows_skills.env_diagnostics import check_android_env_conflicts, diagnose_tool
from windows_skills.win_settings import detect_windows_info


class WindowsSkillsOverlay(QWidget):
    _OW, _OH = 700, 560
    _scan_done_sig = pyqtSignal(dict)
    closed = pyqtSignal()

    def __init__(self, ws_manager, on_log=None, parent=None):
        super().__init__(parent)
        self._ws = ws_manager
        self._on_log = on_log
        self.setFixedSize(self._OW, self._OH)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._scan_done_sig.connect(self._on_scan_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(8)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("WINDOWS SKILLS")
        title.setFont(heading_font(12, bold=True, letter_spacing=1.5))
        title.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;")
        hdr.addWidget(title)
        hdr.addStretch()

        self._win_badge = QLabel("")
        self._win_badge.setFont(mono_font(8, bold=True))
        self._win_badge.setStyleSheet(f"color: {Theme.GOLD}; background: transparent; border: none;")
        hdr.addWidget(self._win_badge)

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

        # Tabs
        self._tabs = QTabWidget()
        self._tabs.setFont(heading_font(8, bold=True, letter_spacing=0.6))
        self._tabs.setStyleSheet(f"""
            QTabWidget::pane {{
                background: {Theme.NAVY_DEEP};
                border: 1px solid {Theme.CRIMSON_MUTE};
                border-radius: 6px;
            }}
            QTabBar::tab {{
                background: rgba(9, 21, 43, 220);
                color: {Theme.TEXT_MED};
                border: 1px solid {Theme.CRIMSON_DARK};
                padding: 5px 12px;
                margin-right: 3px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
            }}
            QTabBar::tab:selected {{
                background: rgba(229, 9, 36, 70);
                color: {Theme.TEXT_PRIMARY};
                border-color: {Theme.ELECTRIC_RED};
            }}
        """)

        self._tabs.addTab(self._build_catalog_tab(), "APP CATALOG")
        self._tabs.addTab(self._build_workflows_tab(), "TEACH && WORKFLOWS")
        self._tabs.addTab(self._build_diag_tab(), "DIAGNOSTICS")
        self._tabs.addTab(self._build_settings_tab(), "WIN SETTINGS")
        root.addWidget(self._tabs, 1)

        # Bottom action strip: Stop / Refresh
        brow = QHBoxLayout()
        self._status_lbl = QLabel("Ready.")
        self._status_lbl.setFont(ui_font(8))
        self._status_lbl.setStyleSheet(f"color: {Theme.TEXT_DIM}; background: transparent; border: none;")
        brow.addWidget(self._status_lbl, 1)
        btn_stop = self._make_btn("■ STOP / CANCEL", danger=True)
        btn_stop.clicked.connect(self._cancel_active)
        brow.addWidget(btn_stop)
        root.addLayout(brow)

        self.refresh_all()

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

    def _make_list(self) -> QListWidget:
        lw = QListWidget()
        lw.setFont(mono_font(8))
        lw.setStyleSheet(f"""
            QListWidget {{
                background: {Theme.OBSIDIAN}; color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON_DARK}; border-radius: 4px;
                padding: 4px;
            }}
            QListWidget::item {{ padding: 4px 6px; border-radius: 3px; }}
            QListWidget::item:selected {{ background: rgba(0, 217, 255, 55); }}
        """)
        return lw

    def _build_catalog_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self._app_filter = QLineEdit()
        self._app_filter.setPlaceholderText("Filter discovered apps...")
        self._app_filter.setFont(ui_font(9))
        self._app_filter.setStyleSheet(f"""
            QLineEdit {{
                background: {Theme.OBSIDIAN}; color: {Theme.TEXT_PRIMARY};
                border: 1px solid {Theme.CRIMSON_MUTE}; border-radius: 4px; padding: 4px 8px;
            }}
        """)
        self._app_filter.textChanged.connect(self._refresh_apps)
        top.addWidget(self._app_filter, 1)
        b_scan = self._make_btn("SCAN APPS")
        b_scan.clicked.connect(self._start_scan)
        b_port = self._make_btn("+ PORTABLE DIR")
        b_port.clicked.connect(self._add_portable_dir)
        top.addWidget(b_scan)
        top.addWidget(b_port)
        lay.addLayout(top)
        self._app_list = self._make_list()
        lay.addWidget(self._app_list, 1)
        return w

    def _build_workflows_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        row = QHBoxLayout()
        b_teach = self._make_btn("TEACH F.R.I.D.A.Y.")
        b_teach.clicked.connect(self._teach_prompt)
        b_forget = self._make_btn("FORGET SELECTED", danger=True)
        b_forget.clicked.connect(self._forget_workflow)
        row.addWidget(b_teach)
        row.addWidget(b_forget)
        row.addStretch()
        lay.addLayout(row)
        self._wf_list = self._make_list()
        lay.addWidget(self._wf_list, 1)
        return w

    def _build_diag_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        row = QHBoxLayout()
        b_run = self._make_btn("WHY IS TOOL FAILING? (CHECK ALL)")
        b_run.clicked.connect(self._run_diagnostics)
        b_proj = self._make_btn("INSPECT PROJECT")
        b_proj.clicked.connect(self._inspect_project)
        row.addWidget(b_run)
        row.addWidget(b_proj)
        row.addStretch()
        lay.addLayout(row)
        self._diag_list = self._make_list()
        lay.addWidget(self._diag_list, 1)
        return w

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        row = QHBoxLayout()
        b_open = self._make_btn("OPEN SELECTED PAGE")
        b_open.clicked.connect(self._open_selected_setting)
        b_mic = self._make_btn("CHECK MIC PRIVACY")
        b_mic.clicked.connect(self._check_mic)
        row.addWidget(b_open)
        row.addWidget(b_mic)
        row.addStretch()
        lay.addLayout(row)
        self._set_list = self._make_list()
        for rec in self._ws.settings.list_settings():
            caps = [k for k in ("open", "read", "change", "verify", "restore") if rec.get(f"can_{k}")]
            it = QListWidgetItem(f"{rec['label']:<24} [{rec['availability']}]  caps: {','.join(caps)}")
            it.setData(Qt.ItemDataRole.UserRole, rec["setting_id"])
            self._set_list.addItem(it)
        lay.addWidget(self._set_list, 1)
        return w

    def _log(self, msg: str) -> None:
        if self._on_log:
            try:
                self._on_log(msg)
            except Exception:
                pass

    def refresh_all(self) -> None:
        info = detect_windows_info()
        short_ed = "Win 11" if info.get("is_windows_11") else info.get("edition", "Windows")
        self._win_badge.setText(f"{short_ed} Build {info['build']} • {info['architecture']}")
        self._refresh_apps()
        self._refresh_workflows()

    def _refresh_apps(self) -> None:
        self._app_list.clear()
        filt = self._app_filter.text().strip().casefold()
        for a in self._ws.catalog.list_apps(limit=300):
            acts = ", ".join(f"{k}:{v}" for k, v in a["supported_actions"].items()) or "Discovered"
            txt = f"{a['display_name']:<32} [{a['discovery_source']}]  {acts}"
            if filt and filt not in txt.casefold():
                continue
            self._app_list.addItem(txt)

    def _refresh_workflows(self) -> None:
        self._wf_list.clear()
        for wf in self._ws.workflows.list_workflows():
            it = QListWidgetItem(f"{wf.name:<28} [{wf.state.value}]  app={wf.app_name or 'any'}  steps={len(wf.steps)}")
            it.setData(Qt.ItemDataRole.UserRole, wf.workflow_id)
            self._wf_list.addItem(it)

    def _start_scan(self) -> None:
        self._status_lbl.setText("Scanning Windows applications off the UI thread...")
        def _work():
            res = self._ws.catalog.discover(include_packaged=True, include_winget=False)
            self._scan_done_sig.emit(res)
        threading.Thread(target=_work, daemon=True).start()

    def _on_scan_finished(self, res: dict) -> None:
        self._status_lbl.setText(f"Scan complete: {res['discovered']} found, {res['saved']} new.")
        self._log(f"OK: Windows app catalog refreshed ({res['discovered']} scanned).")
        self._refresh_apps()

    def _add_portable_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Portable Apps Folder")
        if d:
            found = self._ws.catalog.scan_portable_dirs([d])
            self._status_lbl.setText(f"Added {len(found)} portable app(s) from {Path(d).name}.")
            self._refresh_apps()

    def _teach_prompt(self) -> None:
        win_title, ok = QInputDialog.getText(self, "Teach F.R.I.D.A.Y.", "Target window title (e.g. Notepad):")
        if ok and win_title.strip():
            from windows_skills.teach_workflow import TeachingSession
            self._ws.active_teaching = TeachingSession(win_title.strip(), win_title.strip(), privacy=self._ws.intel.privacy)
            self._status_lbl.setText(f"Teaching session started for '{win_title.strip()}' (private mode respected).")
            self._log(f"SYS: Teaching session ready for '{win_title.strip()}'.")

    def _forget_workflow(self) -> None:
        cur = self._wf_list.currentItem()
        if not cur:
            return
        wid = cur.data(Qt.ItemDataRole.UserRole)
        if self._ws.workflows.forget_workflow(wid):
            self._status_lbl.setText("Workflow forgotten completely.")
            self._refresh_workflows()

    def _run_diagnostics(self) -> None:
        self._diag_list.clear()
        for t in ("python", "node", "java", "javac", "git", "flutter", "dart", "dotnet", "wsl", "adb"):
            r = diagnose_tool(t)
            line = f"{r.tool:<10} [{r.status:<8}] src={r.source:<8} {r.resolved_executable or '<not found>'}"
            self._diag_list.addItem(line)
            if r.recommended_fix:
                self._diag_list.addItem(f"    -> {r.recommended_fix}")
        for conflict in check_android_env_conflicts():
            self._diag_list.addItem(f"ANDROID: {conflict}")
        self._status_lbl.setText("Diagnostics refreshed.")

    def _inspect_project(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Project Root to Inspect")
        if not d:
            return
        rep = self._ws.stacks.inspect_project(d)
        self._diag_list.clear()
        self._diag_list.addItem(f"Project: {rep.project_root}")
        self._diag_list.addItem(f"Stack: {rep.stack}  Branch: {rep.branch or 'n/a'}  Trusted: {rep.trusted}")
        self._diag_list.addItem(f"Selected tool: {rep.selected_tool or '<none>'}")
        self._diag_list.addItem(f"WSL path: {rep.details.get('wsl_path', '')}")
        for iss in rep.issues:
            self._diag_list.addItem(f"ISSUE: {iss}")
        for rec in rep.recommendations:
            self._diag_list.addItem(f"FIX: {rec}")
        self._status_lbl.setText(f"Inspected {Path(d).name} ({rep.stack}).")

    def _open_selected_setting(self) -> None:
        cur = self._set_list.currentItem()
        if not cur:
            return
        sid = cur.data(Qt.ItemDataRole.UserRole)
        res = self._ws.settings.open_settings_page(sid)
        self._status_lbl.setText(res.message)
        self._log(f"SYS: {res.message}")

    def _check_mic(self) -> None:
        info = self._ws.settings.check_microphone_privacy()
        msg = (f"Input: {info['input_device_name'] or 'none'} "
               f"(avail={info['input_device_available']}), "
               f"Desktop mic permission: {info['desktop_apps_allowed']}")
        self._status_lbl.setText(msg)
        self._log(f"SYS: {msg}")

    def _cancel_active(self) -> None:
        res = self._ws.cancel_active()
        self._status_lbl.setText(res.message)
        self._log(f"SYS: {res.message}")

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
