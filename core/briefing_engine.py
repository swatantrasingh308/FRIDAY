"""
Automated Personal Briefing Generator (#35) for F.R.I.D.A.Y..

Synthesizes real workspace/local signals:
  - User identity & preferences + recent cross-session checkpoint
  - Due/upcoming contextual reminders
  - Live system performance / predictive diagnostics highlights
  - Scheduled Google Meet interviews & queue counts (when configured)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psutil

from memory.memory_manager import load_memory, load_session_checkpoint


def generate_personal_briefing(*, include_diagnostics: bool = True) -> dict[str, Any]:
    mem = load_memory()
    ident = mem.get("identity", {}) or {}
    name = (
        (ident.get("owner_nickname", {}) or {}).get("value")
        or (ident.get("name", {}) or {}).get("value")
        or "Sir"
    )
    now = datetime.now()
    hour = now.hour
    salutation = "Good Morning" if hour < 12 else ("Good Afternoon" if hour < 17 else "Good Evening")

    # 1. Contextual reminders
    reminders_list: list[dict[str, Any]] = []
    try:
        from core.contextual_reminders import ContextualReminderEngine
        rem = ContextualReminderEngine()
        reminders_list = rem.list_pending()
    except Exception:
        pass

    # 2. Recent session continuity
    checkpoint = load_session_checkpoint()
    last_goal = str(checkpoint.get("objective") or "").strip()
    sessions = mem.get("sessions") or []
    last_summary = ""
    if isinstance(sessions, list) and sessions:
        last_summary = str((sessions[-1] or {}).get("summary", "")).strip()

    # 3. System health snapshot
    cpu = float(psutil.cpu_percent(interval=None))
    ram = float(psutil.virtual_memory().percent)
    diag_warnings: list[str] = []
    if include_diagnostics:
        try:
            from core.diagnostics_predictor import run_predictive_diagnostics
            diag = run_predictive_diagnostics()
            diag_warnings = [w["message"] for w in diag.get("warnings", [])[:3]]
        except Exception:
            pass

    # 4. Scheduled interviews (Meet host)
    interview_count = 0
    next_candidate = ""
    try:
        from core.meet_interview_host import get_meet_interview_host
        snap = get_meet_interview_host().queue_status()
        interview_count = int(snap.get("waiting_count", 0))
        if snap.get("next_candidate"):
            next_candidate = str(snap["next_candidate"].get("name", ""))
    except Exception:
        pass

    bullets = [f"System health: CPU {cpu:.0f}%, RAM {ram:.0f}%."]
    if reminders_list:
        bullets.append(f"Pending reminders ({len(reminders_list)}): {reminders_list[0].get('message', '')[:90]}")
    if last_goal or last_summary:
        bullets.append(f"Previous context: {(last_goal or last_summary)[:120]}")
    if interview_count:
        bullets.append(f"Google Meet interview queue: {interview_count} waiting" + (f" (next: {next_candidate})" if next_candidate else "") + ".")
    for w in diag_warnings:
        bullets.append(f"Diagnostic alert: {w}")

    md = (
        f"# {salutation}, {name} — Personal Briefing ({now.strftime('%a %b %d, %I:%M %p')})\n\n"
        + "\n".join(f"- {b}" for b in bullets)
    )
    speech = (
        f"{salutation}, {name}. Right now CPU is at {cpu:.0f} percent and memory is at {ram:.0f} percent. "
        + (f"You have {len(reminders_list)} pending reminder. " if reminders_list else "")
        + (f"There are {interview_count} candidates in the Meet interview queue. " if interview_count else "")
    ).strip()

    return {
        "salutation": salutation,
        "recipient": name,
        "generated_at": now.isoformat(timespec="seconds"),
        "reminder_count": len(reminders_list),
        "interview_waiting_count": interview_count,
        "diagnostics_warnings": diag_warnings,
        "markdown": md,
        "speech": speech,
    }
