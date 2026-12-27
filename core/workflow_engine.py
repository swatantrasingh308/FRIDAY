"""
Expanded Automation Workflow Engine for F.R.I.D.A.Y..

Supports:
- Multi-step chained workflows (`steps: [{tool, args, if_contains, on_error}]`)
- Result passing via `{{prev_result}}` placeholder substitution
- Built-in productivity workflow templates (dev_health_check, morning_ops, workspace_audit)
- Atomic persistence in config/automation_workflows.json
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from core.security import atomic_write_json

_BASE = Path(__file__).resolve().parent.parent
_STORE = _BASE / "config" / "automation_workflows.json"
_LOCK = threading.RLock()

BUILTIN_TEMPLATES: dict[str, dict[str, Any]] = {
    "dev_health_check": {
        "name": "Dev Health Check",
        "description": "Check Git status, run architecture report, and inspect system status.",
        "steps": [
            {"tool": "system_status", "args": {}},
            {"tool": "ide_integration", "args": {"action": "git_status", "path": "{{workspace}}"}},
        ],
    },
    "morning_ops": {
        "name": "Morning Ops Brief",
        "description": "Check pending reminders, system metrics, and monitored topics.",
        "steps": [
            {"tool": "reminder", "args": {"action": "list"}},
            {"tool": "system_status", "args": {}},
        ],
    },
    "workspace_audit": {
        "name": "Workspace Audit",
        "description": "Run local diagnostics and architecture check on a project folder.",
        "steps": [
            {"tool": "debug_assistant", "args": {"action": "diagnostics"}},
            {"tool": "ide_integration", "args": {"action": "list_files", "path": "{{workspace}}"}},
        ],
    },
    "interview_prep": {
        "name": "Google Meet Interview Prep",
        "description": "Check Meet queue status, audio readiness, and generate personal pre-interview brief.",
        "steps": [
            {"tool": "meet_host", "args": {"action": "status"}},
            {"tool": "audio_assistant", "args": {"action": "status"}},
        ],
    },
    "focus_coding": {
        "name": "Focus Coding Setup",
        "description": "Activate desk lighting scene and check dev workspace status.",
        "steps": [
            {"tool": "iot_control", "args": {"action": "scene", "scene": "focus"}},
            {"tool": "ide_integration", "args": {"action": "git_status", "path": "{{workspace}}"}},
        ],
    },
    "security_sweep": {
        "name": "Security & Threat Audit",
        "description": "Inspect open ports, firewall state, and recent threat signals.",
        "steps": [
            {"tool": "security_monitor", "args": {"action": "audit"}},
            {"tool": "system_status", "args": {}},
        ],
    },
}

_ALLOWED_CHAIN_TOOLS = {
    "system_status", "web_search", "recall_memory", "file_processor",
    "ide_integration", "architecture_validator", "reminder", "local_vision",
    "translate_text", "debug_assistant", "cross_app_flow", "open_app",
    "meet_host", "audio_assistant", "iot_control", "security_monitor",
    "file_controller", "data_viz",
}


def _load_chains(store_path: Path | None = None) -> dict[str, dict[str, Any]]:
    p = store_path or _STORE
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_chains(chains: dict[str, dict[str, Any]], store_path: Path | None = None) -> None:
    p = store_path or _STORE
    atomic_write_json(p, chains, indent=2)


def _substitute(obj: Any, vars_map: dict[str, str]) -> Any:
    if isinstance(obj, str):
        out = obj
        for k, v in vars_map.items():
            out = out.replace("{{" + k + "}}", str(v))
        return out
    if isinstance(obj, dict):
        return {k: _substitute(v, vars_map) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_substitute(v, vars_map) for v in obj]
    return obj


def save_workflow_chain(
    name: str,
    steps: list[dict[str, Any]],
    phrase: str = "",
    description: str = "",
    store_path: Path | None = None,
) -> dict[str, Any]:
    clean_name = re.sub(r"\s+", " ", str(name or "").strip())
    if not clean_name:
        raise ValueError("Workflow name is required.")
    if not isinstance(steps, list) or not steps:
        raise ValueError("At least one step is required.")

    validated_steps: list[dict[str, Any]] = []
    for idx, st in enumerate(steps):
        if not isinstance(st, dict):
            raise ValueError(f"Step {idx + 1} must be an object.")
        tool = str(st.get("tool", "")).strip()
        if tool not in _ALLOWED_CHAIN_TOOLS:
            raise ValueError(f"Tool '{tool}' is not allowed in automated chains.")
        validated_steps.append({
            "tool": tool,
            "args": dict(st.get("args") or {}),
            "if_contains": str(st.get("if_contains", "") or ""),
            "on_error": str(st.get("on_error", "stop") or "stop").lower(),
        })

    key = clean_name.casefold()
    with _LOCK:
        chains = _load_chains(store_path)
        chains[key] = {
            "name": clean_name,
            "phrase": str(phrase or clean_name).strip(),
            "description": str(description or "").strip(),
            "steps": validated_steps,
            "updated_at": time.time(),
        }
        _save_chains(chains, store_path)
        return chains[key]


def list_workflow_chains(store_path: Path | None = None) -> dict[str, Any]:
    return {
        "custom_chains": list(_load_chains(store_path).values()),
        "builtin_templates": list(BUILTIN_TEMPLATES.keys()),
    }


def run_workflow_chain(
    name_or_template: str,
    runner: Callable[[str, dict[str, Any]], str],
    context_vars: dict[str, str] | None = None,
    dry_run: bool = False,
    store_path: Path | None = None,
) -> dict[str, Any]:
    key = (name_or_template or "").strip().casefold()
    chains = _load_chains(store_path)
    wf = chains.get(key) or BUILTIN_TEMPLATES.get(key)
    if wf is None:
        # Partial match on phrase or name
        for cand in chains.values():
            if key in cand["name"].casefold() or key in cand.get("phrase", "").casefold():
                wf = cand
                break
    if wf is None:
        return {"ok": False, "error": f"Workflow or template '{name_or_template}' not found.", "results": []}

    vars_map = {"workspace": str(_BASE), "prev_result": ""}
    if context_vars:
        vars_map.update({k: str(v) for k, v in context_vars.items()})

    results: list[dict[str, Any]] = []
    for idx, step in enumerate(wf["steps"], 1):
        cond = step.get("if_contains", "")
        if cond and cond.casefold() not in vars_map["prev_result"].casefold():
            results.append({"step": idx, "tool": step["tool"], "status": "skipped", "output": f"Condition '{cond}' not met."})
            continue
        args = _substitute(step.get("args", {}), vars_map)
        if dry_run:
            results.append({"step": idx, "tool": step["tool"], "status": "dry_run", "args": args})
            continue
        try:
            out = str(runner(step["tool"], args) or "Done.")
            failed = out.lower().startswith(("tool '", "failed:", "error:"))
            results.append({"step": idx, "tool": step["tool"], "status": "failed" if failed else "succeeded", "output": out})
            vars_map["prev_result"] = out
            if failed and step.get("on_error", "stop") == "stop":
                return {"ok": False, "workflow": wf["name"], "results": results}
        except Exception as e:
            results.append({"step": idx, "tool": step["tool"], "status": "failed", "output": str(e)})
            if step.get("on_error", "stop") == "stop":
                return {"ok": False, "workflow": wf["name"], "results": results}

    return {"ok": True, "workflow": wf["name"], "results": results}
