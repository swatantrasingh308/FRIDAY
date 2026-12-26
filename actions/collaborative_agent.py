"""Collaborative multi-agent task orchestrator tool (`collaborative_task`)."""

from __future__ import annotations

from intelligence.agent_collab import CollaborativeAgentCoordinator


def collaborative_task(parameters: dict | None = None, player=None, **_kwargs) -> str:
    params = parameters or {}
    goal = str(params.get("goal", "") or "").strip()
    if not goal:
        return "Provide a 'goal' for the collaborative agents."
    parallel = bool(params.get("parallel", True))

    def _runner(tool_name: str, args: dict) -> str:
        if tool_name == "web_search":
            from actions.web_search import web_search
            return web_search(args)
        return ""

    coord = CollaborativeAgentCoordinator(action_runner=_runner)
    res = coord.execute_goal(goal, parallel=parallel)
    if player and hasattr(player, "show_content"):
        player.show_content("COLLABORATIVE AGENT RESULT", res["summary"])
    return res["summary"]


TOOL = {
    "name": "collaborative_task",
    "description": (
        "Run complex multi-part tasks using collaborative specialist agents (Planner, Researcher, "
        "Coder/Executor, Critic/Verifier) sharing a unified blackboard."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "goal": {"type": "STRING", "description": "Complex multi-step goal to solve collaboratively"},
            "parallel": {"type": "BOOLEAN", "description": "Run independent research subtasks in parallel (default true)"},
        },
        "required": ["goal"],
    },
    "handler": collaborative_task,
}
