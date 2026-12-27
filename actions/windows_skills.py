"""Auto-discovered Gemini Live tool wrapping F.R.I.D.A.Y.'s Windows 11 Skills system."""

from __future__ import annotations

import json
from windows_skills.orchestrator import get_windows_skills
from windows_skills.env_diagnostics import diagnose_tool


def windows_skills_handler(parameters: dict, player=None, speak=None,
                           response=None, session_memory=None) -> str:
    ws = get_windows_skills()
    action = str(parameters.get("action", "command")).strip().lower()
    target = str(parameters.get("target", "") or "").strip()

    if action == "discover_apps":
        res = ws.catalog.discover(include_packaged=True, include_winget=False)
        return json.dumps(res, ensure_ascii=False)
    if action == "resolve_app":
        return json.dumps(ws.catalog.resolve_app(target), ensure_ascii=False)
    if action == "inspect_project":
        rep = ws.stacks.inspect_project(target)
        return rep.model_dump_json()
    if action == "diagnose_tool":
        row = diagnose_tool(target or "python")
        return row.model_dump_json()
    if action == "open_settings":
        return ws.settings.open_settings_page(target).model_dump_json()
    if action == "check_mic":
        return json.dumps(ws.settings.check_microphone_privacy(), ensure_ascii=False)
    if action == "cancel":
        return ws.cancel_active().model_dump_json()
    if action == "report":
        return json.dumps(ws.capability_report(), ensure_ascii=False, default=str)[:3000]
    if action == "command":
        return json.dumps(ws.handle_command(target, source="user_voice"), ensure_ascii=False, default=str)
    return f"Unknown windows_skills action: {action}"


TOOL = {
    "name": "windows_skills",
    "description": (
        "Operate Windows 11 applications, discover installed/portable software, "
        "inspect developer project stacks (Python/Java/Android/JS/.NET/Flutter/WSL), "
        "diagnose PATH/environment tool failures, navigate ms-settings pages, check "
        "microphone privacy, recall/run taught workflows, or stop active workflows. "
        "Supports English, Hindi, and Hinglish commands."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "One of: command, discover_apps, resolve_app, inspect_project, "
                    "diagnose_tool, open_settings, check_mic, cancel, report."
                ),
            },
            "target": {
                "type": "STRING",
                "description": "App name, project folder path, tool name, settings page, or natural command.",
            },
        },
        "required": ["action"],
    },
    "handler": windows_skills_handler,
}
