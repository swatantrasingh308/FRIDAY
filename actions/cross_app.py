"""Cross-application data flow tool (`cross_app_flow`)."""

from __future__ import annotations

import json
from typing import Any

from core.cross_app_bus import get_cross_app_bus


def cross_app_flow(parameters: dict | None = None, player=None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "list") or "list").strip().lower()
    channel = str(params.get("channel", "default") or "default").strip()
    data = params.get("data")
    bus = get_cross_app_bus()

    if action == "publish":
        if data is None:
            return "Provide 'data' to publish."
        bus.publish(channel, data, source_app=str(params.get("source_app", "friday")))
        return f"Published data on channel '{channel}'."

    if action == "get":
        it = bus.latest(channel if params.get("channel") else None)
        return json.dumps(it, indent=2, ensure_ascii=False) if it else f"No data on channel '{channel}'."

    if action == "list":
        items = bus.list_recent()
        return json.dumps(items, indent=2, ensure_ascii=False) if items else "Cross-app data bus is empty."

    if action == "clipboard_to_file":
        ok_cb, cb_txt = bus.from_clipboard()
        if not ok_cb or not cb_txt:
            return cb_txt or "Clipboard is empty."
        target = str(params.get("target_path", "") or "").strip()
        if not target:
            return "Provide 'target_path' to save clipboard data."
        bus.publish("clipboard", cb_txt, source_app="clipboard")
        ok_f, msg = bus.pipe_to_file(cb_txt, target, fmt=str(params.get("format", "txt")))
        return msg

    if action == "to_clipboard":
        payload = data if data is not None else (bus.latest(channel) or {}).get("data", "")
        if not payload:
            return "No data to copy to clipboard."
        ok_cb, msg = bus.to_clipboard(str(payload))
        return msg

    if action == "to_vscode":
        target = str(params.get("target_path", "") or "").strip()
        if data is not None and target:
            ok_f, msg = bus.pipe_to_file(data, target, fmt=str(params.get("format", "txt")))
            if not ok_f:
                return msg
        if target:
            from actions.ide_integration import ide_integration
            return ide_integration({"action": "open_file", "path": target})
        return "Provide 'target_path' to hand off to VS Code."

    return "Unknown action. Use: publish | get | list | clipboard_to_file | to_clipboard | to_vscode."


TOOL = {
    "name": "cross_app_flow",
    "description": (
        "Route structured text/JSON/snippets across F.R.I.D.A.Y. tools, system clipboard, local files, "
        "and VS Code safely."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["publish", "get", "list", "clipboard_to_file", "to_clipboard", "to_vscode"],
                "description": "Data routing operation"
            },
            "channel": {"type": "STRING", "description": "Named data channel (default: 'default')"},
            "data": {"type": "STRING", "description": "Text or JSON payload"},
            "target_path": {"type": "STRING", "description": "Local file path for file/VS Code handoff"},
            "format": {"type": "STRING", "description": "txt | json"},
            "source_app": {"type": "STRING", "description": "Origin app label"},
        },
        "required": ["action"],
    },
    "handler": cross_app_flow,
}
