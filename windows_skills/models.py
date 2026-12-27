"""
Typed Pydantic models for F.R.I.D.A.Y.'s Windows 11 desktop skills system.
All action requests are strictly validated outside the language model.
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class SkillState(str, Enum):
    DISCOVERED      = "Discovered"
    LAUNCH_VERIFIED = "Launch verified"
    TASK_VERIFIED   = "Task verified"
    NEEDS_TEACHING  = "Needs teaching"
    BLOCKED         = "Blocked"


class ControlMethod(str, Enum):
    API_CLI     = "api_cli"
    WIN_API_PS  = "win_api_ps"
    UIA         = "uia"
    SHORTCUT    = "shortcut"
    VISION      = "vision"
    MANUAL      = "manual"


class AppRecord(BaseModel):
    app_id: str
    display_name: str
    aliases: list[str] = Field(default_factory=list)
    publisher: str = ""
    executable: str = ""            # exe path or AppUserModelID
    install_dir: str = ""
    version: str = ""
    architecture: str = ""
    discovery_source: str = ""      # registry | start_menu | appx | winget | locator | portable | running
    is_packaged: bool = False
    is_portable: bool = False
    supported_actions: dict[str, str] = Field(default_factory=dict)  # action -> SkillState value
    required_permissions: list[str] = Field(default_factory=list)
    last_verified_at: float = 0.0
    updated_at: float = Field(default_factory=time.time)


class ActionSpec(BaseModel):
    action_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str
    target: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    method: ControlMethod = ControlMethod.API_CLI
    prerequisites: list[str] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)
    permission_scope: str = "ordinary_user"
    success_check: str = ""
    timeout_sec: float = 30.0
    recovery_option: str = ""
    reversible: bool = True
    requires_confirmation: bool = False


class ActionResult(BaseModel):
    ok: bool
    status: Literal[
        "succeeded", "failed", "cancelled", "blocked",
        "pending_confirmation", "needs_teaching", "paused_focus_lost",
        "paused_locked", "pending_restart", "unavailable", "policy_managed",
        "unverified",
    ]
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    method_used: str = ""
    elapsed_ms: float = 0.0
    undo_id: str = ""
    error_category: str = ""


class WorkflowStep(BaseModel):
    step_id: int
    label: str
    action_type: Literal[
        "open_app", "focus_window", "invoke_control", "set_value",
        "send_shortcut", "file_save_as", "file_copy", "verify_file",
        "verify_window", "wait_state",
    ]
    selector: dict[str, Any] = Field(default_factory=dict)  # control_type, name, automation_id, parent
    params: dict[str, Any] = Field(default_factory=dict)
    is_parameterized: bool = False
    param_name: str = ""
    expected_state: str = ""


class WorkflowSpec(BaseModel):
    workflow_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:14])
    name: str
    trigger_phrases: list[str] = Field(default_factory=list)
    app_id: str = ""
    app_name: str = ""
    app_version: str = ""
    locale: str = "en-US"
    project_scope: str = "global"
    variables: dict[str, str] = Field(default_factory=dict)  # var_name -> default or description
    steps: list[WorkflowStep] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)
    success_criteria: str = ""
    verification_evidence: dict[str, Any] = Field(default_factory=dict)
    failure_history: list[dict[str, Any]] = Field(default_factory=list)
    state: SkillState = SkillState.NEEDS_TEACHING
    reviewed: bool = False
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class EnvDiagRow(BaseModel):
    tool: str
    expected_version: str = ""
    resolved_executable: str = ""
    source: str = ""               # process | user | machine | venv | ide | alias | shim | missing
    affected_scope: str = ""
    status: str = "ok"             # ok | missing | mismatch | shadowed | conflict | stale
    recommended_fix: str = ""


class SettingRecord(BaseModel):
    setting_id: str
    label: str
    uri: str                       # ms-settings:...
    category: str
    can_open: bool = True
    can_read: bool = False
    can_change: bool = False
    can_verify: bool = False
    can_restore: bool = False
    availability: str = "available"  # available | unavailable | policy_managed


class StackReport(BaseModel):
    project_root: str
    stack: str
    branch: str = ""
    trusted: bool = False
    interpreters: list[str] = Field(default_factory=list)
    selected_tool: str = ""
    sdk_root: str = ""
    issues: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    verified: bool = False
    details: dict[str, Any] = Field(default_factory=dict)
