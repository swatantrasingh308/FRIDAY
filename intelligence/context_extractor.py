"""
Structured Context Extraction for F.R.I.D.A.Y..

Extracts actionable entities (file paths, URLs, emails, dates/times, code symbols,
numbers, app targets, action items, constraints) from user prompts, documents,
and active desktop context.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from core.local_nlp import analyze_nuance


_WIN_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s\"'<>|]+|\\\\[^\s\"'<>|]+)")
_POSIX_PATH_RE = re.compile(r"(?:^|\s)(~?/[^\s\"'<>|]+)")
_URL_RE = re.compile(r"https?://[^\s<>'\"()]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_TIME_RE = re.compile(r"\b(?:\d{1,2}:\d{2}(?:\s*[ap]m)?|\d{1,2}\s*(?:am|pm)|in\s+\d+\s*(?:sec|secs|second|seconds|min|mins|minute|minutes|hr|hrs|hour|hours))\b", re.I)
_DATE_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|today|tomorrow|tonight|kal|aaj|parso|next\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|week))\b", re.I)
_CODE_SYM_RE = re.compile(r"`([^`]{2,64})`|\b([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\(\)?)\b|\b([a-z_][a-z0-9_]*_[a-z0-9_]+)\b")
_APP_RE = re.compile(r"(?i)\b(chrome|edge|firefox|vs\s*code|vscode|android\s*studio|pycharm|terminal|powershell|cmd|notepad|explorer|whatsapp|telegram|discord|slack|spotify|excel|word|powerpoint)\b")


def extract_entities(text: str) -> dict[str, Any]:
    """Extract structured entities and pragmatic nuance from arbitrary text."""
    s = str(text or "")
    paths = [m.group(0).rstrip(".,;)") for m in _WIN_PATH_RE.finditer(s)]
    for m in _POSIX_PATH_RE.finditer(s):
        cand = m.group(1).rstrip(".,;)")
        if not cand.startswith("//") and ("/" in cand[1:] or "." in cand):
            paths.append(cand)
    urls = [m.group(0).rstrip(".,;)") for m in _URL_RE.finditer(s)]
    emails = list(dict.fromkeys(_EMAIL_RE.findall(s)))
    times = list(dict.fromkeys(m.group(0).strip() for m in _TIME_RE.finditer(s)))
    dates = list(dict.fromkeys(m.group(0).strip() for m in _DATE_RE.finditer(s)))
    apps = list(dict.fromkeys(m.group(1).strip().lower() for m in _APP_RE.finditer(s)))

    symbols: list[str] = []
    for g1, g2, g3 in _CODE_SYM_RE.findall(s):
        sym = (g1 or g2 or g3).strip()
        if sym and sym not in symbols:
            symbols.append(sym)

    nuance = analyze_nuance(s)
    return {
        "paths": list(dict.fromkeys(paths))[:8],
        "urls": list(dict.fromkeys(urls))[:8],
        "emails": emails[:8],
        "times": times[:6],
        "dates": dates[:6],
        "apps": apps[:6],
        "code_symbols": symbols[:10],
        "nuance": nuance,
    }


def extract_action_items(text: str, max_items: int = 8) -> list[str]:
    """Extract action items / commitments / TODO lines from notes or transcripts."""
    items: list[str] = []
    for line in re.split(r"[\r\n;]+", str(text or "")):
        clean = line.strip(" -*\t")
        if len(clean) < 6:
            continue
        if re.match(r"(?i)^(?:todo|action|task|next|fix|remember|deadline|[-*]\s*\[\s*\])[:\s]", clean) or re.search(
            r"(?i)\b(need to|must|should|will send|by tomorrow|deadline|follow up|schedule|remind me|don't forget)\b", clean
        ):
            if clean not in items:
                items.append(clean[:200])
        if len(items) >= max_items:
            break
    return items


def active_desktop_context() -> dict[str, Any]:
    """Best-effort snapshot of active foreground app/window & uploaded file without blocking."""
    ctx: dict[str, Any] = {"active_app": "", "active_title": "", "is_sensitive": False}
    if os.name == "nt":
        try:
            from core.smart_switcher import get_smart_switcher
            from core.security import is_sensitive_window_title
            sw = get_smart_switcher()
            pre = sw.tracker.get_pre_wake()
            if pre is not None:
                ctx["active_app"] = pre.app_id or pre.process_name
                ctx["active_title"] = (pre.title or "")[:100]
                ctx["is_sensitive"] = is_sensitive_window_title(pre.title or "")
        except Exception:
            pass
    return ctx


def build_context_summary(text: str, extra_files: list[str] | None = None) -> dict[str, Any]:
    ents = extract_entities(text)
    desk = active_desktop_context()
    files = list(dict.fromkeys([*(extra_files or []), *ents["paths"]]))[:6]
    summary_bits: list[str] = []
    if desk["active_app"]:
        summary_bits.append(f"Active app: {desk['active_app']}")
    if files:
        summary_bits.append("Files: " + ", ".join(Path(f).name for f in files))
    if ents["apps"]:
        summary_bits.append("Mentioned apps: " + ", ".join(ents["apps"]))
    if ents["dates"] or ents["times"]:
        summary_bits.append("Timing: " + ", ".join(ents["dates"] + ents["times"]))
    if ents["nuance"]["negated_terms"]:
        summary_bits.append("Negated: " + ", ".join(ents["nuance"]["negated_terms"][:4]))
    if ents["nuance"]["modifiers"]:
        summary_bits.append("Nuance: " + ", ".join(ents["nuance"]["modifiers"]))
    return {
        "entities": ents,
        "desktop": desk,
        "files": files,
        "summary": " | ".join(summary_bits),
    }
