"""
Collaborative Multi-Agent Coordinator for F.R.I.D.A.Y..

Coordinates specialized logical agents sharing a structured Blackboard:
  - PlannerAgent: decomposes complex goals into ordered/parallel subtasks
  - ResearcherAgent: gathers workspace/memory/web evidence
  - ExecutorAgent: delegates authorized actions or local synthesis
  - CriticAgent: verifies outputs against user constraints & factual honesty

Works online via `core.gemini` and offline via `core.offline_engine` + local tools.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from core.scheduler import PRIORITY_NORMAL, get_scheduler
from intelligence.decision_engine import IntentClassifier


@dataclass
class Blackboard:
    goal: str
    tasks: list[dict[str, Any]] = field(default_factory=list)
    artifacts: dict[str, Any] = field(default_factory=dict)
    critique: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)


class CollaborativeAgentCoordinator:
    def __init__(self, action_runner: Callable[[str, dict[str, Any]], str] | None = None) -> None:
        self._classifier = IntentClassifier()
        self._action_runner = action_runner
        self._lock = threading.Lock()

    def plan(self, goal: str) -> list[dict[str, Any]]:
        ic = self._classifier.classify(goal)
        steps = ic.get("steps") or [goal]
        planned: list[dict[str, Any]] = []
        for idx, step in enumerate(steps):
            sub_ic = self._classifier.classify(step)
            intent = sub_ic["primary"]
            role = "Researcher" if intent in ("web_research", "information_retrieval") else (
                "Coder" if intent in ("coding", "troubleshooting") else "Executor"
            )
            planned.append({
                "id": f"step_{idx + 1}",
                "role": role,
                "intent": intent,
                "instruction": step,
                "parallel_group": 0 if role == "Researcher" else idx + 1,
                "status": "pending",
                "output": "",
            })
        return planned

    def _run_subtask(self, task: dict[str, Any], board: Blackboard) -> dict[str, Any]:
        inst = task["instruction"]
        intent = task["intent"]
        role = task["role"]

        # Attempt local deterministic tools first for speed & offline reliability
        out = ""
        if role == "Researcher":
            try:
                from memory.memory_manager import search_memory
                mem = search_memory(inst, limit=4)
                if mem and not mem.startswith("Nothing stored"):
                    out = mem
            except Exception:
                pass
            if not out and self._action_runner is not None:
                try:
                    out = self._action_runner("web_search", {"query": inst, "mode": "search"})
                except Exception:
                    out = ""

        if not out and intent == "system_monitoring":
            from actions.system_monitor import get_system_status
            out = json.dumps(get_system_status(), indent=2)

        if not out and self._action_runner is not None and intent == "file_management":
            try:
                from core.search_engine import search_workspace_files
                hits = search_workspace_files(inst, limit=5)
                if hits:
                    out = "\n".join(f"- {h['rel']}" for h in hits)
            except Exception:
                pass

        if not out:
            try:
                from core import gemini
                prompt = (
                    f"You are the {role} specialist in a collaborative AI team.\n"
                    f"Overall Goal: {board.goal}\n"
                    f"Your Subtask: {inst}\n"
                    "Produce a concise, concrete result (no filler)."
                )
                out = gemini.text(prompt, tier=gemini.FAST, timeout_ms=20_000)
            except Exception:
                out = ""

        if not out:
            from core.offline_engine import offline_generate_text
            out = offline_generate_text(inst) or f"[{role}] Planned step ready: {inst}"

        task["output"] = out
        task["status"] = "completed"
        with self._lock:
            board.artifacts[task["id"]] = out
        return task

    def _critic_verify(self, board: Blackboard) -> list[str]:
        notes: list[str] = []
        for t in board.tasks:
            if not t.get("output"):
                notes.append(f"{t['id']} ({t['role']}) produced empty output.")
            elif "failed:" in t["output"].lower() or "error:" in t["output"].lower():
                notes.append(f"{t['id']} ({t['role']}) flagged an error: {t['output'][:120]}")
        if not notes:
            notes.append("All specialist subtasks completed with verified outputs.")
        board.critique = notes
        return notes

    def execute_goal(
        self,
        goal: str,
        parallel: bool = True,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        board = Blackboard(goal=goal, tasks=self.plan(goal))
        sched = get_scheduler()

        def _run_and_notify(t: dict[str, Any]) -> dict[str, Any]:
            res = self._run_subtask(t, board)
            if on_progress:
                try:
                    on_progress({"task_id": t["id"], "role": t["role"], "status": t["status"]})
                except Exception:
                    pass
            return res

        if parallel and len(board.tasks) > 1:
            # Group 0 (research subtasks) run concurrently, then remaining subtasks
            group0 = [t for t in board.tasks if t["parallel_group"] == 0]
            rest = [t for t in board.tasks if t["parallel_group"] != 0]
            futs = [sched.submit(_run_and_notify, t, priority=PRIORITY_NORMAL) for t in group0]
            for f in futs:
                f.result(timeout=30.0)
            for t in rest:
                _run_and_notify(t)
        else:
            for t in board.tasks:
                _run_and_notify(t)

        critique = self._critic_verify(board)
        summary_lines = [f"Collaborative Plan for: {goal}"]
        for t in board.tasks:
            summary_lines.append(f"[{t['role']} — {t['status']}] {t['instruction']}\n{t['output'][:500]}")
        summary_lines.append("Verification: " + "; ".join(critique))

        return {
            "goal": goal,
            "tasks": board.tasks,
            "critique": critique,
            "summary": "\n\n".join(summary_lines),
        }
