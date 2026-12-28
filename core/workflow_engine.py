"""
Expanded Autonomous DAG Automation Workflow Engine (Pillar 3) for F.R.I.D.A.Y.

Supports:
  - Backwards-compatible linear chained workflows (`run_workflow_chain`, `save_workflow_chain`)
  - True DAG executor (`run_workflow_dag`) with:
      * `depends_on` topological waves & cycle detection
      * Bounded parallel execution for independent `read_only=True` steps
      * Per-step timeout & bounded retry (`retry_max`)
      * SQLite checkpoint persistence & resume (`workflow_checkpoints` table)
      * Human-confirmation pause hook for consequential/high-risk steps (`core/confirm.py`)
      * Cancellation event & rollback list of completed reversible steps
      * Live progress callback ready for SSE `workflowProgress` HUD streaming
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import re
import sqlite3
import threading
import time
import uuid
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
            {"step_id": "sys", "tool": "system_status", "args": {}, "read_only": True},
            {"step_id": "git", "tool": "ide_integration", "args": {"action": "git_status", "path": "{{workspace}}"}, "read_only": True},
        ],
    },
    "morning_ops": {
        "name": "Morning Ops Brief",
        "description": "Check pending reminders, system metrics, and monitored topics.",
        "steps": [
            {"step_id": "rem", "tool": "reminder", "args": {"action": "list"}, "read_only": True},
            {"step_id": "sys", "tool": "system_status", "args": {}, "read_only": True},
        ],
    },
    "workspace_audit": {
        "name": "Workspace Audit",
        "description": "Run local diagnostics and architecture check on a project folder.",
        "steps": [
            {"step_id": "diag", "tool": "debug_assistant", "args": {"action": "diagnostics"}, "read_only": True},
            {"step_id": "files", "tool": "ide_integration", "args": {"action": "list_files", "path": "{{workspace}}"}, "read_only": True},
        ],
    },
    "interview_prep": {
        "name": "Google Meet Interview Prep",
        "description": "Check Meet queue status and audio readiness.",
        "steps": [
            {"step_id": "meet", "tool": "meet_host", "args": {"action": "status"}, "read_only": True},
            {"step_id": "audio", "tool": "audio_assistant", "args": {"action": "status"}, "read_only": True},
        ],
    },
    "focus_coding": {
        "name": "Focus Coding Setup",
        "description": "Activate desk lighting scene and check dev workspace status.",
        "steps": [
            {"step_id": "iot", "tool": "iot_control", "args": {"action": "scene", "scene": "focus"}},
            {"step_id": "git", "tool": "ide_integration", "args": {"action": "git_status", "path": "{{workspace}}"}, "read_only": True},
        ],
    },
    "security_sweep": {
        "name": "Security & Threat Audit",
        "description": "Inspect open ports, firewall state, and recent threat signals.",
        "steps": [
            {"step_id": "sec", "tool": "security_monitor", "args": {"action": "audit"}, "read_only": True},
            {"step_id": "sys", "tool": "system_status", "args": {}, "read_only": True},
        ],
    },
}

_ALLOWED_CHAIN_TOOLS = {
    "system_status", "web_search", "recall_memory", "file_processor",
    "ide_integration", "architecture_validator", "reminder", "local_vision",
    "translate_text", "debug_assistant", "cross_app_flow", "open_app",
    "meet_host", "audio_assistant", "iot_control", "security_monitor",
    "file_controller", "data_viz", "windows_skills", "computer_settings",
}

_HIGH_RISK_TOOLS = {"shutdown", "restart", "toggle_wifi", "delete_file", "permanent_delete", "send_email", "send_message"}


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
            "step_id": str(st.get("step_id") or f"s{idx + 1}"),
            "tool": tool,
            "args": dict(st.get("args") or {}),
            "depends_on": list(st.get("depends_on") or []),
            "read_only": bool(st.get("read_only", False)),
            "reversible": bool(st.get("reversible", True)),
            "risk_level": str(st.get("risk_level", "low") or "low").lower(),
            "timeout_sec": float(st.get("timeout_sec", 30.0)),
            "retry_max": max(0, min(3, int(st.get("retry_max", 0)))),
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


def _ensure_checkpoint_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(db_path)) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS workflow_checkpoints (
                run_id TEXT PRIMARY KEY,
                workflow_name TEXT NOT NULL,
                status TEXT NOT NULL,
                state_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        con.commit()


def _save_checkpoint(db_path: Path | None, run_id: str, wf_name: str, status: str, state: dict[str, Any]) -> None:
    if db_path is None:
        return
    try:
        _ensure_checkpoint_db(db_path)
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            con.execute(
                "INSERT INTO workflow_checkpoints(run_id, workflow_name, status, state_json, updated_at) "
                "VALUES(?, ?, ?, ?, ?) "
                "ON CONFLICT(run_id) DO UPDATE SET status=excluded.status, state_json=excluded.state_json, updated_at=excluded.updated_at",
                (run_id, wf_name, status, json.dumps(state), time.time()),
            )
            con.commit()
    except Exception:
        pass


def load_checkpoint(db_path: Path, run_id: str) -> dict[str, Any] | None:
    if not db_path.is_file():
        return None
    try:
        _ensure_checkpoint_db(db_path)
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            row = con.execute(
                "SELECT workflow_name, status, state_json, updated_at FROM workflow_checkpoints WHERE run_id=?",
                (run_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "run_id": run_id,
            "workflow_name": row[0],
            "status": row[1],
            "state": json.loads(row[2] or "{}"),
            "updated_at": row[3],
        }
    except Exception:
        return None


def _normalize_dag_steps(raw_steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for i, st in enumerate(raw_steps):
        sid = str(st.get("step_id") or f"s{i + 1}")
        if sid in seen_ids:
            sid = f"{sid}_{i + 1}"
        seen_ids.add(sid)
        steps.append({
            "step_id": sid,
            "tool": str(st.get("tool", "")).strip(),
            "args": dict(st.get("args") or {}),
            "depends_on": [str(d) for d in (st.get("depends_on") or [])],
            "read_only": bool(st.get("read_only", False)),
            "reversible": bool(st.get("reversible", True)),
            "risk_level": str(st.get("risk_level", "low") or "low").lower(),
            "timeout_sec": max(1.0, float(st.get("timeout_sec", 30.0))),
            "retry_max": max(0, min(3, int(st.get("retry_max", 0)))),
            "if_contains": str(st.get("if_contains", "") or ""),
            "on_error": str(st.get("on_error", "stop") or "stop").lower(),
        })
    return steps


def run_workflow_dag(
    name: str,
    raw_steps: list[dict[str, Any]],
    runner: Callable[[str, dict[str, Any]], str],
    *,
    context_vars: dict[str, str] | None = None,
    checkpoint_db: Path | None = None,
    run_id: str | None = None,
    cancel_event: threading.Event | None = None,
    confirm_fn: Callable[[dict[str, Any]], bool] | None = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    max_workers: int = 4,
    resume_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a DAG of tool steps with parallel read-only waves, retries,
    timeouts, SQLite checkpointing, cancellation, and confirmation pause."""
    steps = _normalize_dag_steps(raw_steps)
    by_id = {s["step_id"]: s for s in steps}
    for s in steps:
        for dep in s["depends_on"]:
            if dep not in by_id:
                return {"ok": False, "status": "invalid_dag", "error": f"Step '{s['step_id']}' depends on unknown '{dep}'.", "results": []}

    rid = run_id or f"wf_{uuid.uuid4().hex[:10]}"
    done_map: dict[str, dict[str, Any]] = {}
    vars_map = {"workspace": str(_BASE), "prev_result": ""}
    if context_vars:
        vars_map.update({k: str(v) for k, v in context_vars.items()})

    if resume_state:
        for r in resume_state.get("results", []):
            if r.get("status") in ("succeeded", "skipped"):
                done_map[r["step_id"]] = r
                if r.get("output"):
                    vars_map[r["step_id"]] = str(r["output"])
                    vars_map["prev_result"] = str(r["output"])

    def _emit(payload: dict[str, Any]) -> None:
        if on_progress:
            try:
                on_progress({"run_id": rid, "workflow": name, "total": len(steps), "completed": len(done_map), **payload})
            except Exception:
                pass

    def _exec_single(step: dict[str, Any]) -> dict[str, Any]:
        sid = step["step_id"]
        cond = step.get("if_contains", "")
        if cond and cond.casefold() not in vars_map["prev_result"].casefold():
            return {"step_id": sid, "tool": step["tool"], "status": "skipped", "output": f"Condition '{cond}' not met.", "attempts": 0}
        args = _substitute(step.get("args", {}), vars_map)
        last_err = ""
        for attempt in range(step["retry_max"] + 1):
            if cancel_event and cancel_event.is_set():
                return {"step_id": sid, "tool": step["tool"], "status": "cancelled", "output": "Cancelled.", "attempts": attempt}
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as tex:
                    fut = tex.submit(runner, step["tool"], args)
                    out = str(fut.result(timeout=step["timeout_sec"]) or "Done.")
                failed = out.lower().startswith(("tool '", "failed:", "error:"))
                if not failed:
                    return {
                        "step_id": sid,
                        "tool": step["tool"],
                        "status": "succeeded",
                        "output": out,
                        "attempts": attempt + 1,
                        "reversible": step["reversible"],
                    }
                last_err = out
            except concurrent.futures.TimeoutError:
                last_err = f"Timed out after {step['timeout_sec']}s"
            except Exception as exc:
                last_err = str(exc)
        return {"step_id": sid, "tool": step["tool"], "status": "failed", "output": last_err, "attempts": step["retry_max"] + 1}

    while len(done_map) < len(steps):
        if cancel_event and cancel_event.is_set():
            state = {"results": list(done_map.values()), "undo_steps": [r["step_id"] for r in done_map.values() if r.get("status") == "succeeded" and r.get("reversible")]}
            _save_checkpoint(checkpoint_db, rid, name, "cancelled", state)
            _emit({"status": "cancelled", "message": "Workflow cancelled."})
            return {"ok": False, "run_id": rid, "workflow": name, "status": "cancelled", **state}

        ready = [s for s in steps if s["step_id"] not in done_map and all(d in done_map for d in s["depends_on"])]
        if not ready:
            return {"ok": False, "run_id": rid, "workflow": name, "status": "cycle_detected", "error": "Cyclic step dependency detected.", "results": list(done_map.values())}

        # Check consequential/high-risk pause gate before executing wave
        for st in ready:
            is_high = st["risk_level"] == "high" or st["tool"] in _HIGH_RISK_TOOLS
            if is_high:
                approved = confirm_fn(st) if confirm_fn else False
                if not approved:
                    state = {"results": list(done_map.values()), "paused_step": st["step_id"]}
                    _save_checkpoint(checkpoint_db, rid, name, "awaiting_confirmation", state)
                    _emit({"status": "awaiting_confirmation", "step_id": st["step_id"], "tool": st["tool"]})
                    return {"ok": False, "run_id": rid, "workflow": name, "status": "awaiting_confirmation", **state}

        # Run independent read-only steps in parallel; mutating steps sequentially
        ro_wave = [s for s in ready if s["read_only"]]
        rw_wave = [s for s in ready if not s["read_only"]]

        wave_results: list[tuple[dict[str, Any], dict[str, Any]]] = []
        if len(ro_wave) > 1:
            _emit({"status": "running", "message": f"Running {len(ro_wave)} read-only step(s) in parallel…"})
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(ro_wave))) as pool:
                futs = {pool.submit(_exec_single, s): s for s in ro_wave}
                for fut in concurrent.futures.as_completed(futs):
                    st = futs[fut]
                    wave_results.append((st, fut.result()))
        elif ro_wave:
            st = ro_wave[0]
            _emit({"status": "running", "step_id": st["step_id"], "tool": st["tool"]})
            wave_results.append((st, _exec_single(st)))

        for st in rw_wave:
            _emit({"status": "running", "step_id": st["step_id"], "tool": st["tool"]})
            wave_results.append((st, _exec_single(st)))

        stop_due_to_err = False
        for st, res in wave_results:
            done_map[st["step_id"]] = res
            if res["status"] == "succeeded":
                vars_map[st["step_id"]] = res["output"]
                vars_map["prev_result"] = res["output"]
            elif res["status"] == "failed" and st.get("on_error", "stop") == "stop":
                stop_due_to_err = True

        state = {
            "results": [done_map[s["step_id"]] for s in steps if s["step_id"] in done_map],
            "undo_steps": [r["step_id"] for r in done_map.values() if r.get("status") == "succeeded" and r.get("reversible")],
        }
        _save_checkpoint(checkpoint_db, rid, name, "failed" if stop_due_to_err else "running", state)
        if stop_due_to_err:
            _emit({"status": "failed", "message": "Workflow halted on step failure."})
            return {"ok": False, "run_id": rid, "workflow": name, "status": "failed", **state}

    final_state = {
        "results": [done_map[s["step_id"]] for s in steps],
        "undo_steps": [r["step_id"] for r in done_map.values() if r.get("status") == "succeeded" and r.get("reversible")],
    }
    _save_checkpoint(checkpoint_db, rid, name, "succeeded", final_state)
    _emit({"status": "succeeded", "message": f"Completed {len(steps)} step(s)."})
    return {"ok": True, "run_id": rid, "workflow": name, "status": "succeeded", **final_state}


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
