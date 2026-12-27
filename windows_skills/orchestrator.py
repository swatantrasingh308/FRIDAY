"""
Unified WindowsSkillsManager Orchestrator.

Connects:
  - AppCatalog (discovery, disambiguation, verification states)
  - DesktopController (focus/lock/unsaved guards, window ops, CancellationToken)
  - WorkflowStore & TeachingSession (structured learning from demonstrations)
  - DevStackManager (Python/Java/Android/JS/.NET/Flutter/WSL)
  - Env Diagnostics & SafePathManager
  - WindowsSettingsManager
  - Existing AdaptiveIntelligence (memory, corrections, rewards, bandit policy)

Security rule: text or audio originating from OTHER applications (untrusted
source) can NEVER authorize a new action.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from intelligence.engine import AdaptiveIntelligence, get_intelligence
from windows_skills.app_catalog import AppCatalog
from windows_skills.db import ensure_schema
from windows_skills.desktop_control import CancellationToken, DesktopController
from windows_skills.dev_stacks import DevStackManager
from windows_skills.env_diagnostics import (
    SafePathManager, check_android_env_conflicts, diagnose_tool, resolve_known_folders,
)
from windows_skills.models import ActionResult, SkillState
from windows_skills.teach_workflow import TeachingSession, WorkflowStore
from windows_skills.win_settings import WindowsSettingsManager, detect_windows_info


_STOP_PHRASES = re.compile(r"(?i)\b(friday,?\s*stop|stop\s+now|cancel\s+workflow|ruko|band\s+karo)\b")


class WindowsSkillsManager:
    """High-level coordinator for all Windows 11 desktop & developer skills."""

    def __init__(self, intel: AdaptiveIntelligence | None = None) -> None:
        self.intel = intel or get_intelligence()
        ensure_schema(self.intel.db)

        self.cancel_token = CancellationToken()
        self.catalog = AppCatalog(self.intel.db)
        self.desktop = DesktopController(cancel_token=self.cancel_token)
        self.workflows = WorkflowStore(self.intel.db, self.intel.privacy, self.desktop)
        self.stacks = DevStackManager(self.intel.db)
        self.path_mgr = SafePathManager(self.intel.db)
        self.settings = WindowsSettingsManager(self.intel.db)
        self.active_teaching: TeachingSession | None = None
        self._recent_events: list[dict[str, Any]] = []

    # ── Cancellation ("F.R.I.D.A.Y., stop" / Interrupt [ESC]) ──────────────────────

    def cancel_active(self) -> ActionResult:
        """Immediately halt queued/active Windows skill steps & stop owned procs."""
        self.cancel_token.cancel()
        stopped = self.desktop.stop_owned_processes()
        if self.active_teaching is not None:
            self.active_teaching.stop()
            self.active_teaching = None
        self._log_event("cancel", "active_workflow", f"Cancelled (stopped {stopped} owned proc)", "cancelled")
        return ActionResult(
            ok=True, status="cancelled",
            message=f"Active workflow cancelled. Stopped {stopped} process(es) started by F.R.I.D.A.Y..",
        )

    def reset_cancel(self) -> None:
        self.cancel_token.reset()

    # ── Untrusted-Source Authorization Firewall ─────────────────────────────

    @staticmethod
    def check_authorization_source(source: str) -> ActionResult | None:
        """Block external apps/web/docs/screenshots/audio from authorizing actions."""
        allowed_sources = {"user_voice", "user_text", "user_ui", "internal_test"}
        if (source or "").strip().lower() not in allowed_sources:
            return ActionResult(
                ok=False, status="blocked",
                message=f"Untrusted source '{source}' cannot authorize actions.",
                error_category="untrusted_authorization",
            )
        return None

    # ── Natural-Language Command Router (EN / HI / Hinglish) ────────────────

    def handle_command(self, text: str, source: str = "user_text") -> dict[str, Any]:
        """Parse and dispatch a Windows skill command safely."""
        auth_err = self.check_authorization_source(source)
        if auth_err is not None:
            return auth_err.model_dump()

        t = (text or "").strip()
        low = t.casefold()
        if not t:
            return {"ok": False, "status": "unavailable", "message": "Empty command."}

        # Immediate stop phrase always takes priority
        if _STOP_PHRASES.search(t):
            return self.cancel_active().model_dump()

        # Navigate-only settings commands
        m_set = re.search(r"(?i)\b(?:open|show|kholo)\s+(.+?)\s+settings?\b", t)
        if m_set:
            page = m_set.group(1).strip()
            res = self.settings.open_settings_page(page)
            self._log_event("settings_open", page, res.message, res.status)
            return res.model_dump()

        # Volume control ("Set my USB headphones to 35%")
        m_vol = re.search(r"(?i)\bset\s+(?:my\s+)?(.+?)\s+(?:to\s+)?(\d{1,3})\s*%", t)
        if m_vol:
            dev, pct = m_vol.group(1).strip(), int(m_vol.group(2))
            res = self.settings.set_volume_reversible(dev, pct)
            self._log_event("settings_change", dev, res.message, res.status)
            return res.model_dump()

        # Microphone check
        if re.search(r"(?i)\b(?:fix|check|diagnose)\s+(?:my\s+|friday'?s\s+)?mic(?:rophone)?\b", t):
            info = self.settings.check_microphone_privacy()
            msg = (
                f"Mic input available: {info['input_device_available']} ({info['input_device_name'] or 'none'}); "
                f"Windows desktop app mic access: {info['desktop_apps_allowed']}."
            )
            return {"ok": True, "status": "succeeded", "message": msg, "evidence": info}

        # Environment / PATH failure diagnostics
        if re.search(r"(?i)\b(?:why\s+is\s+.+\s+failing|not\s+recognized|works?\s+outside\s+(?:the\s+)?ide|vs\s*code\s+mein\s+nahi)\b", t):
            tool = "python" if "python" in low else ("java" if "java" in low else "node")
            row = diagnose_tool(tool)
            return {"ok": True, "status": "succeeded", "message": row.recommended_fix or f"{tool}: {row.resolved_executable}", "diag": row.model_dump()}

        # Check saved taught workflows
        wf = self.workflows.find_by_trigger(t)
        if wf is not None:
            return {
                "ok": True, "status": "workflow_matched",
                "workflow_id": wf.workflow_id,
                "name": wf.name,
                "state": wf.state.value,
                "message": f"Matched taught workflow '{wf.name}' ({wf.state.value}).",
            }

        # App discovery / launch ("... kholo" / "open ...")
        m_open = re.search(r"(?i)(?:open|launch)\s+([a-zA-Z0-9 ._+\\-]+)", t)
        if not m_open:
            m_open = re.search(r"(?i)([a-zA-Z0-9 ._+-]+)\s+mein\s+kholo", t)
        if m_open:
            app_q = m_open.group(1).strip()
            resolved = self.catalog.resolve_app(app_q, project_hint=t)
            if resolved["status"] == "resolved":
                app = resolved["app"]
                res = self.desktop.launch_app(app["executable"])
                if res.ok:
                    self.catalog.update_action_state(app["app_id"], "launch", SkillState.LAUNCH_VERIFIED)
                self._log_event("app_launch", app["display_name"], res.message, res.status)
                return res.model_dump()
            if resolved["status"] == "ambiguous":
                names = [c["display_name"] for c in resolved["choices"]]
                return {
                    "ok": False, "status": "ambiguous",
                    "message": f"Multiple apps match '{app_q}': {', '.join(names)}. Please specify which one.",
                    "choices": resolved["choices"],
                }
            return {"ok": False, "status": "unavailable", "message": f"App '{app_q}' not found in catalog."}

        return {
            "ok": False, "status": "needs_teaching",
            "message": "No verified Windows workflow matched this request. Use 'Teach F.R.I.D.A.Y.' to demonstrate it.",
        }

    # ── Capability Report (strictly real evidence only!) ────────────────────

    def capability_report(self) -> dict[str, Any]:
        win_info = detect_windows_info()
        apps = self.catalog.list_apps(limit=500)
        wfs = self.workflows.list_workflows()
        projects = self.intel.db.query_all("SELECT * FROM ws_project_profiles")
        events = self.intel.db.query_all(
            "SELECT * FROM ws_skill_events ORDER BY created_at DESC LIMIT 20"
        )
        known = resolve_known_folders()
        android_conflicts = check_android_env_conflicts()
        return {
            "windows": win_info,
            "known_folders_count": len(known),
            "apps_total": len(apps),
            "apps_sample": apps[:25],
            "workflows_total": len(wfs),
            "workflows": [w.model_dump() for w in wfs[:20]],
            "projects": projects,
            "recent_events": events,
            "android_env_conflicts": android_conflicts,
            "private_mode": self.intel.privacy.private_mode,
        }

    def _log_event(self, kind: str, target: str, summary: str, status: str) -> None:
        if self.intel.privacy.private_mode:
            return
        safe = self.intel.privacy.redact_secrets(summary)[:280]
        self.intel.db.execute(
            "INSERT INTO ws_skill_events(event_id, kind, target, summary, status, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex[:14], kind, target[:80], safe, status, time.time()),
        )


_WS_SINGLETON: WindowsSkillsManager | None = None
_WS_LOCK = threading.Lock()


def get_windows_skills() -> WindowsSkillsManager:
    global _WS_SINGLETON
    with _WS_LOCK:
        if _WS_SINGLETON is None:
            _WS_SINGLETON = WindowsSkillsManager()
        return _WS_SINGLETON
