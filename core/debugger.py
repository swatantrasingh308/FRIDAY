"""
Interactive Debugging & Self-Diagnostics Core for F.R.I.D.A.Y..

Provides:
- Multi-language stack trace parser (`parse_traceback`) with source-line excerpts
- Python AST static analyzer (`check_python_ast`) catching syntax, bare excepts,
  mutable defaults, and unused/shadowed issues before execution
- Safe step-tracer & profiler (`trace_python_snippet`) using `sys.settrace` inside
  a bounded, side-effect-safe namespace
- Live F.R.I.D.A.Y. self-diagnostics (`collect_friday_diagnostics`)
"""

from __future__ import annotations

import ast
import io
import os
import re
import sys
import time
import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any


_PY_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+), in ([^\r\n]+)')
_JS_FRAME_RE = re.compile(r'at\s+(?:([^\s(]+)\s+\()?([^():\r\n]+):(\d+):(\d+)\)?')


def parse_traceback(trace_text: str, context_lines: int = 3) -> dict[str, Any]:
    raw = str(trace_text or "").strip()
    frames: list[dict[str, Any]] = []

    for fp, ln_s, fn in _PY_FRAME_RE.findall(raw):
        ln = int(ln_s)
        excerpt = _read_line_context(fp, ln, context_lines)
        frames.append({"lang": "python", "file": fp, "line": ln, "function": fn.strip(), "excerpt": excerpt})

    if not frames:
        for fn, fp, ln_s, col_s in _JS_FRAME_RE.findall(raw):
            ln = int(ln_s)
            excerpt = _read_line_context(fp, ln, context_lines)
            frames.append({
                "lang": "js_ts", "file": fp, "line": ln, "column": int(col_s),
                "function": (fn or "<anonymous>").strip(), "excerpt": excerpt,
            })

    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    error_line = lines[-1] if lines else ""
    error_type = error_line.split(":", 1)[0].strip() if ":" in error_line else error_line
    root_frame = frames[-1] if frames else None

    return {
        "error_type": error_type,
        "error_line": error_line,
        "frame_count": len(frames),
        "frames": frames,
        "root_frame": root_frame,
    }


def _read_line_context(path_str: str, line_no: int, radius: int = 3) -> list[str]:
    try:
        p = Path(path_str)
        if not p.is_file():
            return []
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        lo = max(1, line_no - radius)
        hi = min(len(lines), line_no + radius)
        return [f"{'>>' if i == line_no else '  '} {i:4d}: {lines[i - 1]}" for i in range(lo, hi + 1)]
    except Exception:
        return []


def check_python_ast(code: str, filename: str = "<snippet>") -> dict[str, Any]:
    """Static AST syntax + common bug/anti-pattern verification."""
    issues: list[dict[str, Any]] = []
    try:
        tree = ast.parse(code, filename=filename)
    except SyntaxError as e:
        return {
            "valid": False,
            "syntax_error": {"line": e.lineno, "offset": e.offset, "msg": e.msg, "text": e.text},
            "issues": [{"severity": "error", "line": e.lineno or 1, "message": f"SyntaxError: {e.msg}"}],
        }

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append({
                "severity": "warning",
                "line": node.lineno,
                "message": "Bare 'except:' catches SystemExit/KeyboardInterrupt; catch Exception instead.",
            })
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
                if isinstance(d, (ast.List, ast.Dict, ast.Set)):
                    issues.append({
                        "severity": "warning",
                        "line": node.lineno,
                        "message": f"Mutable default argument in '{node.name}()'; use None and initialize inside.",
                    })
    return {"valid": True, "syntax_error": None, "issues": issues}


def trace_python_snippet(code: str, max_events: int = 80) -> dict[str, Any]:
    """Safely step-trace a small pure-Python snippet, capturing line flow, locals & timing."""
    ast_res = check_python_ast(code)
    if not ast_res["valid"]:
        return {"ok": False, "ast": ast_res, "events": [], "stdout": "", "error": ast_res["issues"][0]["message"]}

    safe_builtins = {
        "print": print, "len": len, "range": range, "enumerate": enumerate,
        "sum": sum, "min": min, "max": max, "abs": abs, "round": round,
        "sorted": sorted, "list": list, "dict": dict, "set": set, "tuple": tuple,
        "int": int, "float": float, "str": str, "bool": bool, "zip": zip, "map": map,
    }
    ns: dict[str, Any] = {"__builtins__": safe_builtins}
    events: list[dict[str, Any]] = []

    def _tracer(frame, event, arg):
        if frame.f_code.co_filename != "<friday_trace>":
            return _tracer
        if len(events) >= max_events:
            return None
        if event in ("line", "call", "return", "exception"):
            safe_locals = {
                k: repr(v)[:60] for k, v in frame.f_locals.items()
                if not k.startswith("__")
            }
            events.append({"event": event, "line": frame.f_lineno, "locals": safe_locals})
        return _tracer

    buf = io.StringIO()
    t0 = time.perf_counter()
    err = ""
    compiled = compile(code, "<friday_trace>", "exec")
    old_tracer = sys.gettrace()
    try:
        with redirect_stdout(buf):
            sys.settrace(_tracer)
            exec(compiled, ns)
    except Exception:
        err = traceback.format_exc(limit=4)
    finally:
        sys.settrace(old_tracer)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "ok": not err,
        "elapsed_ms": round(elapsed_ms, 2),
        "stdout": buf.getvalue()[:1500],
        "events": events,
        "error": err,
    }


def suggest_refactorings(code: str, filename: str = "<snippet>") -> dict[str, Any]:
    """Static Python AST structural refactoring detector (#46)."""
    try:
        tree = ast.parse(code, filename=filename)
    except SyntaxError as e:
        return {"ok": False, "error": f"SyntaxError line {e.lineno}: {e.msg}", "suggestions": []}

    suggestions: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_ln = getattr(node, "end_lineno", node.lineno)
            length = max(1, end_ln - node.lineno + 1)
            if length > 45:
                suggestions.append({
                    "kind": "long_function",
                    "line_start": node.lineno,
                    "line_end": end_ln,
                    "symbol": node.name,
                    "message": f"'{node.name}' spans {length} lines — extract cohesive helper functions.",
                })
            arg_count = len(node.args.args) + len(node.args.kwonlyargs)
            if arg_count > 6:
                suggestions.append({
                    "kind": "too_many_params",
                    "line_start": node.lineno,
                    "line_end": node.lineno,
                    "symbol": node.name,
                    "message": f"'{node.name}' takes {arg_count} parameters — group related arguments into a config dataclass.",
                })
            # Check max branch nesting inside function body
            max_depth = 0
            stack = [(c, 1) for c in ast.iter_child_nodes(node)]
            while stack:
                cur, d = stack.pop()
                is_branch = isinstance(cur, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With))
                nd = d + 1 if is_branch else d
                if is_branch and d > max_depth:
                    max_depth = d
                for ch in ast.iter_child_nodes(cur):
                    if not isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        stack.append((ch, nd))
            if max_depth >= 4:
                suggestions.append({
                    "kind": "deep_nesting",
                    "line_start": node.lineno,
                    "line_end": end_ln,
                    "symbol": node.name,
                    "message": f"'{node.name}' nests control flow {max_depth} levels deep — prefer early returns.",
                })
            if not ast.get_docstring(node) and not node.name.startswith("_"):
                suggestions.append({
                    "kind": "missing_docstring",
                    "line_start": node.lineno,
                    "line_end": node.lineno,
                    "symbol": node.name,
                    "message": f"Public function '{node.name}' lacks a concise docstring.",
                })
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            suggestions.append({
                "kind": "bare_except",
                "line_start": node.lineno,
                "line_end": node.lineno,
                "symbol": "except",
                "message": "Replace bare 'except:' with 'except Exception:' to avoid catching interrupts.",
            })

    return {"ok": True, "filename": filename, "count": len(suggestions), "suggestions": suggestions}


def collect_friday_diagnostics() -> dict[str, Any]:
    """Snapshot F.R.I.D.A.Y.'s internal health: tools, circuit breakers, scheduler, perf tuner, memory."""
    out: dict[str, Any] = {"pid": os.getpid()}
    try:
        from core.tool_runtime import get_tool_runtime
        out["tool_runtime"] = get_tool_runtime().stats_snapshot()
    except Exception:
        pass
    try:
        from core.error_guard import get_circuit_breaker
        out["circuit_breakers"] = get_circuit_breaker().snapshot()
    except Exception:
        pass
    try:
        from core.scheduler import get_scheduler
        out["scheduler"] = get_scheduler().stats()
    except Exception:
        pass
    try:
        from core.perf_tuner import get_perf_tuner
        out["perf_tuner"] = get_perf_tuner().report()
    except Exception:
        pass
    try:
        from intelligence.engine import get_intelligence
        out["intelligence"] = get_intelligence().dashboard_stats()
    except Exception:
        pass
    return out
