"""
Contextual & Recurring Reminder Engine for F.R.I.D.A.Y..

Supports:
- Natural-language relative/absolute time parsing ("in 15 minutes", "tomorrow 9am",
  "tonight at 8", "every day at 09:00", "YYYY-MM-DD HH:MM")
- Contextual triggers:
    - time         (one-shot or daily/weekly recurrence)
    - app_focus    (fires when user focuses target app, e.g. 'chrome', 'vscode')
    - idle_return  (fires when user resumes after idle gap)
    - metric       (fires when cpu/ram/battery condition is met)
- SQLite persistence via `storage.database.IntelligenceDB`
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from storage.database import IntelligenceDB


def parse_natural_time(text: str, now: datetime | None = None) -> tuple[datetime | None, str]:
    """Parse common relative/absolute date-time expressions and detect recurrence."""
    ref = now or datetime.now()
    s = str(text or "").strip()
    low = s.casefold()

    recurrence = "none"
    if re.search(r"\b(every\s+day|daily|roz|har\s+din)\b", low):
        recurrence = "daily"
    elif re.search(r"\b(every\s+week|weekly|har\s+hafte)\b", low):
        recurrence = "weekly"

    # Relative: "in 15 minutes", "in 2 hours", "after 30 mins"
    m_rel = re.search(r"\b(?:in|after)\s+(\d+)\s*(sec|secs|second|seconds|min|mins|minute|minutes|hr|hrs|hour|hours)\b", low)
    if m_rel:
        qty = int(m_rel.group(1))
        unit = m_rel.group(2)
        if unit.startswith("sec"):
            return ref + timedelta(seconds=qty), recurrence
        if unit.startswith("min"):
            return ref + timedelta(minutes=qty), recurrence
        return ref + timedelta(hours=qty), recurrence

    # Explicit ISO YYYY-MM-DD HH:MM
    m_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})\b", low)
    if m_iso:
        try:
            return datetime.strptime(f"{m_iso.group(1)} {m_iso.group(2)}", "%Y-%m-%d %H:%M"), recurrence
        except ValueError:
            pass

    # Time of day: "at 9:30 am", "at 18:00", "at 8pm", "morning"
    hour, minute = None, 0
    m_tm = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", low)
    if m_tm and (":" in m_tm.group(0) or m_tm.group(3) or "at " in m_tm.group(0)):
        h = int(m_tm.group(1))
        minute = int(m_tm.group(2) or 0)
        ampm = m_tm.group(3)
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
        if 0 <= h <= 23 and 0 <= minute <= 59:
            hour = h
    elif "morning" in low or "subah" in low:
        hour, minute = 9, 0
    elif "afternoon" in low or "dopahar" in low:
        hour, minute = 14, 0
    elif "evening" in low or "shaam" in low:
        hour, minute = 18, 0
    elif "tonight" in low or "night" in low or "raat" in low:
        hour, minute = 20, 0

    if hour is not None:
        base_date = ref.date()
        if "tomorrow" in low or "kal" in low:
            base_date = (ref + timedelta(days=1)).date()
        elif "day after" in low or "parso" in low:
            base_date = (ref + timedelta(days=2)).date()
        cand = datetime.combine(base_date, datetime.min.time()).replace(hour=hour, minute=minute)
        if cand <= ref and "tomorrow" not in low and "kal" not in low:
            cand += timedelta(days=1)
        return cand, recurrence

    return None, recurrence


class ContextualReminderEngine:
    def __init__(self, db: IntelligenceDB | None = None) -> None:
        self.db = db or IntelligenceDB()

    def add_reminder(
        self,
        message: str,
        trigger_type: str = "time",
        due_at: float | None = None,
        trigger_spec: dict[str, Any] | None = None,
        recurrence: str = "none",
        title: str = "",
        user_id: str = "default",
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        now = time.time()
        spec_json = json.dumps(trigger_spec or {}, ensure_ascii=False)
        self.db.execute(
            "INSERT INTO contextual_reminders(reminder_id, user_id, title, message, trigger_type, "
            "trigger_spec_json, recurrence, due_at, status, snoozed_until, created_at, fired_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, NULL)",
            (rid, user_id, title[:80], message[:400], trigger_type, spec_json, recurrence, due_at, now),
        )
        return {
            "reminder_id": rid,
            "message": message,
            "trigger_type": trigger_type,
            "trigger_spec": trigger_spec or {},
            "recurrence": recurrence,
            "due_at": due_at,
            "status": "pending",
        }

    def list_reminders(self, status: str = "pending", user_id: str = "default") -> list[dict[str, Any]]:
        if status == "all":
            rows = self.db.query_all(
                "SELECT * FROM contextual_reminders WHERE user_id=? ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            )
        else:
            rows = self.db.query_all(
                "SELECT * FROM contextual_reminders WHERE user_id=? AND status=? ORDER BY COALESCE(due_at, created_at) ASC LIMIT 50",
                (user_id, status),
            )
        for r in rows:
            try:
                r["trigger_spec"] = json.loads(r.get("trigger_spec_json") or "{}")
            except Exception:
                r["trigger_spec"] = {}
        return rows

    def complete_reminder(self, reminder_id: str) -> bool:
        cur = self.db.execute(
            "UPDATE contextual_reminders SET status='completed' WHERE reminder_id=?",
            (reminder_id,),
        )
        return cur.rowcount > 0

    def delete_reminder(self, reminder_id: str) -> bool:
        cur = self.db.execute(
            "DELETE FROM contextual_reminders WHERE reminder_id=?",
            (reminder_id,),
        )
        return cur.rowcount > 0

    def snooze_reminder(self, reminder_id: str, minutes: int = 10) -> bool:
        until = time.time() + max(1, int(minutes)) * 60.0
        cur = self.db.execute(
            "UPDATE contextual_reminders SET status='pending', snoozed_until=?, due_at=? WHERE reminder_id=?",
            (until, until, reminder_id),
        )
        return cur.rowcount > 0

    def evaluate_due(
        self,
        active_app: str = "",
        idle_seconds: float = 0.0,
        metrics: dict[str, Any] | None = None,
        now_ts: float | None = None,
        user_id: str = "default",
    ) -> list[dict[str, Any]]:
        """Evaluate time, app-focus, idle-return, and metric-threshold reminders."""
        now = now_ts if now_ts is not None else time.time()
        pending = self.list_reminders(status="pending", user_id=user_id)
        fired: list[dict[str, Any]] = []
        app_low = (active_app or "").strip().casefold()
        met = metrics or {}

        for r in pending:
            snoozed = r.get("snoozed_until")
            if snoozed and now < float(snoozed):
                continue
            ttype = r.get("trigger_type", "time")
            spec = r.get("trigger_spec") or {}
            hit = False

            if ttype == "time":
                due = r.get("due_at")
                if due is not None and now >= float(due):
                    hit = True
            elif ttype == "app_focus":
                target_app = str(spec.get("app", "")).strip().casefold()
                if target_app and app_low and target_app in app_low:
                    hit = True
            elif ttype == "idle_return":
                min_idle = float(spec.get("min_idle_sec", 300))
                if idle_seconds >= min_idle:
                    hit = True
            elif ttype == "metric":
                key = str(spec.get("metric", "ram_percent"))
                op = str(spec.get("op", ">="))
                thresh = float(spec.get("threshold", 85))
                val = met.get(key)
                if val is not None:
                    v = float(val)
                    if (op == ">=" and v >= thresh) or (op == "<=" and v <= thresh):
                        hit = True

            if hit:
                rec = r.get("recurrence", "none")
                if rec == "daily" and r.get("due_at"):
                    next_due = float(r["due_at"]) + 86400.0
                    self.db.execute(
                        "UPDATE contextual_reminders SET due_at=?, fired_at=? WHERE reminder_id=?",
                        (next_due, now, r["reminder_id"]),
                    )
                elif rec == "weekly" and r.get("due_at"):
                    next_due = float(r["due_at"]) + 7 * 86400.0
                    self.db.execute(
                        "UPDATE contextual_reminders SET due_at=?, fired_at=? WHERE reminder_id=?",
                        (next_due, now, r["reminder_id"]),
                    )
                else:
                    self.db.execute(
                        "UPDATE contextual_reminders SET status='fired', fired_at=? WHERE reminder_id=?",
                        (now, r["reminder_id"]),
                    )
                fired.append(r)

        return fired
