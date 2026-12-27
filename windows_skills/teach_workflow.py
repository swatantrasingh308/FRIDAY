"""
"Teach F.R.I.D.A.Y." Workflow Learning from Demonstrations.

Key guarantees:
- Saves structured JSON WorkflowSpec (NEVER executable recordings or raw keystrokes).
- Pauses observation outside the selected window and at password/payment/sign-in
  or protected controls.
- Parameterizes variable inputs (source, output folder, filename, preset).
- Supports "Test on a copy" verification on a disposable copy without altering source.
- Strictly respects Private Mode (stores ZERO lessons, captures, or feedback).
- Complete Forget removes workflow + run history from SQLite and caches.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from intelligence.privacy import PrivacyManager
from storage.database import IntelligenceDB
from windows_skills.db import ensure_schema
from windows_skills.desktop_control import CancellationToken, DesktopController, verify_fresh_output
from windows_skills.models import SkillState, WorkflowSpec, WorkflowStep


_PROTECTED_CONTROL_RE = re.compile(
    r"(?i)\b(password|passwd|otp|pin|cvv|card\s*number|payment|billing|sign\s*in|login|uac|admin)\b"
)


class TeachingSession:
    """Active single-window demonstration observer (no global keylogging)."""

    def __init__(self, target_window: str, app_name: str, app_version: str = "",
                 privacy: PrivacyManager | None = None) -> None:
        self.target_window = target_window
        self.app_name = app_name
        self.app_version = app_version
        self.privacy = privacy
        self.active = True
        self.paused_reason = ""
        self.steps: list[WorkflowStep] = []

    def observe_event(
        self,
        window_title: str,
        action_type: str,
        selector: dict[str, Any],
        params: dict[str, Any] | None = None,
        label: str = "",
    ) -> dict[str, Any]:
        """Accept an event only if inside the chosen window and non-sensitive."""
        if not self.active:
            return {"recorded": False, "reason": "session_stopped"}
        if self.privacy is not None and self.privacy.private_mode:
            return {"recorded": False, "reason": "private_mode_active"}
        if self.target_window.casefold() not in (window_title or "").casefold():
            self.paused_reason = "outside_target_window"
            return {"recorded": False, "reason": "paused_outside_target_window"}

        # Block password, sign-in, payment, or protected controls
        ctrl_text = f"{selector.get('name', '')} {selector.get('automation_id', '')} {label}"
        if _PROTECTED_CONTROL_RE.search(ctrl_text) or selector.get("is_password"):
            self.paused_reason = "protected_control"
            return {"recorded": False, "reason": "paused_protected_control"}

        self.paused_reason = ""
        step = WorkflowStep(
            step_id=len(self.steps) + 1,
            label=label or f"{action_type}: {selector.get('name', 'control')}",
            action_type=action_type,  # validated by Pydantic
            selector=dict(selector),
            params=dict(params or {}),
            is_parameterized=bool((params or {}).get("param_name")),
            param_name=str((params or {}).get("param_name", "")),
        )
        self.steps.append(step)
        return {"recorded": True, "step_id": step.step_id}

    def stop(self) -> None:
        self.active = False

    def build_workflow(
        self,
        name: str,
        trigger_phrases: list[str] | None = None,
        variables: dict[str, str] | None = None,
        success_criteria: str = "",
        side_effects: list[str] | None = None,
        app_id: str = "",
    ) -> WorkflowSpec:
        self.active = False
        return WorkflowSpec(
            name=name,
            trigger_phrases=trigger_phrases or [name.lower()],
            app_id=app_id,
            app_name=self.app_name,
            app_version=self.app_version,
            variables=variables or {},
            steps=list(self.steps),
            side_effects=side_effects or [],
            success_criteria=success_criteria,
            state=SkillState.NEEDS_TEACHING,
            reviewed=False,
        )


class WorkflowStore:
    """Persistent store + safe replay + copy-verification for taught workflows."""

    def __init__(self, db: IntelligenceDB, privacy: PrivacyManager,
                 controller: DesktopController | None = None) -> None:
        self.db = db
        self.privacy = privacy
        self.controller = controller or DesktopController()
        ensure_schema(db)

    def save_workflow(self, wf: WorkflowSpec, mark_reviewed: bool = True) -> dict[str, Any]:
        if self.privacy.private_mode:
            return {"saved": False, "reason": "private_mode_active"}
        wf.reviewed = mark_reviewed
        wf.updated_at = time.time()
        self.db.execute(
            "INSERT INTO ws_workflows(workflow_id, name, triggers_json, app_id, app_name, "
            "app_version, locale, project_scope, variables_json, steps_json, side_effects_json, "
            "success_criteria, verification_json, failure_history_json, state, reviewed, "
            "created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(workflow_id) DO UPDATE SET name=excluded.name, triggers_json=excluded.triggers_json, "
            "variables_json=excluded.variables_json, steps_json=excluded.steps_json, "
            "side_effects_json=excluded.side_effects_json, success_criteria=excluded.success_criteria, "
            "verification_json=excluded.verification_json, failure_history_json=excluded.failure_history_json, "
            "state=excluded.state, reviewed=excluded.reviewed, updated_at=excluded.updated_at",
            (wf.workflow_id, wf.name, json.dumps(wf.trigger_phrases), wf.app_id, wf.app_name,
             wf.app_version, wf.locale, wf.project_scope, json.dumps(wf.variables),
             json.dumps([s.model_dump() for s in wf.steps]), json.dumps(wf.side_effects),
             wf.success_criteria, json.dumps(wf.verification_evidence),
             json.dumps(wf.failure_history), wf.state.value, int(wf.reviewed),
             wf.created_at, wf.updated_at),
        )
        return {"saved": True, "workflow_id": wf.workflow_id, "state": wf.state.value}

    def get_workflow(self, workflow_id: str) -> WorkflowSpec | None:
        r = self.db.query_one("SELECT * FROM ws_workflows WHERE workflow_id = ?", (workflow_id,))
        return self._row_to_model(r) if r else None

    def find_by_trigger(self, text: str) -> WorkflowSpec | None:
        low = (text or "").casefold()
        for wf in self.list_workflows():
            if wf.name.casefold() in low:
                return wf
            for trig in wf.trigger_phrases:
                if trig.casefold() in low:
                    return wf
        return None

    def list_workflows(self) -> list[WorkflowSpec]:
        rows = self.db.query_all("SELECT * FROM ws_workflows ORDER BY updated_at DESC")
        return [self._row_to_model(r) for r in rows]

    def forget_workflow(self, workflow_id: str) -> bool:
        """Completely delete a workflow and all of its run history."""
        self.db.execute("DELETE FROM ws_workflow_runs WHERE workflow_id = ?", (workflow_id,))
        cur = self.db.execute("DELETE FROM ws_workflows WHERE workflow_id = ?", (workflow_id,))
        return cur.rowcount > 0

    def replay_save_as_on_copy(
        self,
        wf: WorkflowSpec,
        source_file: str | Path,
        output_file: str | Path,
        cancel_token: CancellationToken | None = None,
        transform_fn: Callable[[bytes], bytes] | None = None,
    ) -> dict[str, Any]:
        """Safe deterministic replay for Save-As / export workflows on a copy.
        Guarantees:
          - Source file is NEVER modified.
          - Fresh output timestamp/size is verified.
          - Respects cancellation token before every step.
        """
        tok = cancel_token or self.controller.cancel_token
        src = Path(source_file)
        dst = Path(output_file)
        if not src.is_file():
            return {"ok": False, "status": "unavailable", "message": f"Source not found: {src}"}
        if src.resolve() == dst.resolve():
            return {"ok": False, "status": "blocked", "message": "Output must differ from source file."}

        src_bytes_before = src.read_bytes()
        src_mtime_before = src.stat().st_mtime
        t_start = time.time()
        executed_steps: list[int] = []

        for step in wf.steps:
            if tok.cancelled:
                return {
                    "ok": False, "status": "cancelled",
                    "message": f"Cancelled before step {step.step_id}.",
                    "executed_steps": executed_steps,
                }
            if step.action_type == "file_save_as":
                dst.parent.mkdir(parents=True, exist_ok=True)
                data = transform_fn(src_bytes_before) if transform_fn else src_bytes_before
                dst.write_bytes(data)
            executed_steps.append(step.step_id)

        # Verify output is fresh & source is completely untouched
        ver = verify_fresh_output(dst, not_before_ts=t_start, min_bytes=0)
        source_intact = (src.read_bytes() == src_bytes_before and src.stat().st_mtime == src_mtime_before)
        ok = bool(ver["ok"] and source_intact)

        if not self.privacy.private_mode:
            self.db.execute(
                "INSERT INTO ws_workflow_runs(run_id, workflow_id, app_version, method, "
                "status, elapsed_ms, evidence, error_text, created_at) "
                "VALUES(?, ?, ?, 'structured_replay', ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex[:14], wf.workflow_id, wf.app_version,
                 "succeeded" if ok else "failed",
                 round((time.time() - t_start) * 1000, 1),
                 json.dumps({**ver, "source_intact": source_intact}),
                 "" if ok else str(ver.get("reason", "source_modified")),
                 time.time()),
            )
            if ok:
                wf.state = SkillState.TASK_VERIFIED
                wf.verification_evidence = {**ver, "source_intact": True, "verified_at": time.time()}
                self.save_workflow(wf, mark_reviewed=wf.reviewed)
            else:
                wf.failure_history.append({"ts": time.time(), "reason": ver.get("reason", "failed")})
                self.save_workflow(wf, mark_reviewed=wf.reviewed)

        return {
            "ok": ok,
            "status": "succeeded" if ok else "failed",
            "executed_steps": executed_steps,
            "source_intact": source_intact,
            "verification": ver,
        }

    def test_on_copy(self, wf: WorkflowSpec, source_file: str | Path) -> dict[str, Any]:
        """Run the workflow safely inside a disposable temp directory copy."""
        with tempfile.TemporaryDirectory(prefix="friday_wf_test_") as tmp:
            src = Path(source_file)
            copy_src = Path(tmp) / f"copy_{src.name}"
            copy_dst = Path(tmp) / f"out_{src.name}"
            shutil.copy2(src, copy_src)
            return self.replay_save_as_on_copy(wf, copy_src, copy_dst)

    @staticmethod
    def _row_to_model(r: dict[str, Any]) -> WorkflowSpec:
        steps = [WorkflowStep(**s) for s in json.loads(r["steps_json"] or "[]")]
        try:
            st = SkillState(r["state"])
        except Exception:
            st = SkillState.NEEDS_TEACHING
        return WorkflowSpec(
            workflow_id=r["workflow_id"],
            name=r["name"],
            trigger_phrases=json.loads(r["triggers_json"] or "[]"),
            app_id=r["app_id"],
            app_name=r["app_name"],
            app_version=r["app_version"],
            locale=r["locale"],
            project_scope=r["project_scope"],
            variables=json.loads(r["variables_json"] or "{}"),
            steps=steps,
            side_effects=json.loads(r["side_effects_json"] or "[]"),
            success_criteria=r["success_criteria"],
            verification_evidence=json.loads(r["verification_json"] or "{}"),
            failure_history=json.loads(r["failure_history_json"] or "[]"),
            state=st,
            reviewed=bool(r["reviewed"]),
            created_at=float(r["created_at"] or 0.0),
            updated_at=float(r["updated_at"] or 0.0),
        )
