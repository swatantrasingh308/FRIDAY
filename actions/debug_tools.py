"""Interactive debugging & self-diagnostics tool (`debug_assistant`)."""

from __future__ import annotations

import json
from pathlib import Path

from core.debugger import (
    check_python_ast, collect_friday_diagnostics, parse_traceback, trace_python_snippet,
)


def debug_assistant(parameters: dict | None = None, player=None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "diagnostics") or "diagnostics").strip().lower()

    if action == "parse_traceback":
        tb = str(params.get("traceback_text", "") or "").strip()
        if not tb:
            return "Provide 'traceback_text' to parse."
        res = parse_traceback(tb)
        out = json.dumps(res, indent=2)
        if player and hasattr(player, "show_content"):
            player.show_content("DEBUG — TRACEBACK ANALYSIS", out)
        return out

    if action == "check_ast":
        code = str(params.get("code", "") or "")
        fp = str(params.get("file_path", "") or "").strip()
        if not code and fp:
            p = Path(fp).expanduser()
            if not p.is_file():
                return f"File not found: {fp}"
            code = p.read_text(encoding="utf-8", errors="replace")
        if not code:
            return "Provide 'code' or 'file_path' for AST inspection."
        res = check_python_ast(code, filename=fp or "<snippet>")
        out = json.dumps(res, indent=2)
        if player and hasattr(player, "show_content"):
            player.show_content("DEBUG — AST CHECK", out)
        return out

    if action == "trace":
        code = str(params.get("code", "") or "")
        if not code:
            return "Provide 'code' to step-trace."
        res = trace_python_snippet(code)
        out = json.dumps(res, indent=2)
        if player and hasattr(player, "show_content"):
            player.show_content("DEBUG — STEP TRACE", out)
        return out

    if action == "diagnostics":
        rep = collect_friday_diagnostics()
        out = json.dumps(rep, indent=2, default=str)
        if player and hasattr(player, "show_content"):
            player.show_content("F.R.I.D.A.Y. SELF-DIAGNOSTICS", out)
        return out

    return "Unknown action. Use: parse_traceback | check_ast | trace | diagnostics."


TOOL = {
    "name": "debug_assistant",
    "description": (
        "Interactive debugging and live diagnostics tool: parses Python/JS stack traces with source context, "
        "runs static AST bug checks, step-traces Python snippets, or reports F.R.I.D.A.Y. runtime diagnostics."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["parse_traceback", "check_ast", "trace", "diagnostics"],
                "description": "Debugging operation to perform."
            },
            "traceback_text": {"type": "STRING", "description": "Stack trace text to inspect."},
            "code": {"type": "STRING", "description": "Python code snippet for AST check or step trace."},
            "file_path": {"type": "STRING", "description": "Optional Python file path for AST check."},
        },
        "required": ["action"],
    },
    "handler": debug_assistant,
}
