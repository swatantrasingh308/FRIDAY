"""
Predictive Task & Next-Action Suggestion Engine for F.R.I.D.A.Y..

Learns sequential task transitions from real SQLite episodes/interactions,
combines them with active context (recent files, failed actions, time of day,
system metrics), and returns ranked next-step suggestions.
"""

from __future__ import annotations

import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from storage.database import IntelligenceDB


class TaskPredictor:
    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db

    def predict(
        self,
        last_intent: str = "",
        last_tool: str = "",
        last_status: str = "",
        recent_files: list[str] | None = None,
        system_snapshot: dict[str, Any] | None = None,
        user_id: str = "default",
        limit: int = 4,
    ) -> list[dict[str, Any]]:
        suggestions: list[dict[str, Any]] = []
        seen_cmds: set[str] = set()

        def _add(title: str, command: str, reason: str, confidence: float) -> None:
            key = command.casefold().strip()
            if key in seen_cmds:
                return
            seen_cmds.add(key)
            suggestions.append({
                "title": title,
                "command": command,
                "reason": reason,
                "confidence": round(max(0.0, min(1.0, confidence)), 2),
            })

        # 1. Contextual error-recovery suggestions
        if last_status == "failed" and last_tool:
            if last_tool in ("code_helper", "dev_agent", "ide_integration"):
                _add("Debug failure", "Analyze the last code error and suggest a fix", "Recent dev tool failed", 0.90)
            else:
                _add("Run diagnostics", f"Diagnose why {last_tool} failed", "Last tool reported an error", 0.84)

        # 2. Active file-type suggestions
        for fpath in (recent_files or [])[:2]:
            p = Path(fpath)
            ext = p.suffix.lower()
            if ext in (".py", ".js", ".ts", ".java", ".cpp", ".go", ".rs"):
                _add(f"Review {p.name}", f"Review {p.name} for bugs and improvements", "Recently loaded code file", 0.86)
            elif ext in (".pdf", ".docx", ".txt", ".md", ".pptx", ".epub"):
                _add(f"Summarize {p.name}", f"Summarize {p.name} key points and action items", "Recently loaded document", 0.85)
            elif ext in (".csv", ".xlsx", ".json", ".sqlite", ".db"):
                _add(f"Analyze {p.name}", f"Analyze {p.name} and show summary statistics", "Recently loaded dataset", 0.85)
            elif ext in (".png", ".jpg", ".jpeg", ".webp"):
                _add(f"Inspect {p.name}", f"Detect objects and extract text from {p.name}", "Recently loaded image", 0.82)

        # 3. System health insights
        snap = system_snapshot or {}
        if float(snap.get("ram_percent", snap.get("mem", 0)) or 0) >= 85:
            _add("Inspect high RAM", "Check system status and top memory-using processes", "Memory usage above 85%", 0.88)
        elif float(snap.get("cpu_percent", snap.get("cpu", 0)) or 0) >= 85:
            _add("Inspect high CPU", "Check which processes are driving high CPU load", "CPU load above 85%", 0.88)

        # 4. Learned Markov / sequence transitions from real recorded episodes
        rows = self.db.query_all(
            "SELECT task_type, attempted, status FROM episodes WHERE user_id=? "
            "ORDER BY created_at DESC LIMIT 60",
            (user_id,),
        )
        if rows:
            next_counts: Counter[tuple[str, str]] = Counter()
            # rows are newest-first, so i+1 preceded i
            for i in range(len(rows) - 1):
                prev_r = rows[i + 1]
                curr_r = rows[i]
                if last_intent and prev_r["task_type"] == last_intent:
                    next_counts[(curr_r["task_type"], curr_r["attempted"])] += 2
                elif last_tool and prev_r["attempted"] == last_tool:
                    next_counts[(curr_r["task_type"], curr_r["attempted"])] += 2
                else:
                    next_counts[(curr_r["task_type"], curr_r["attempted"])] += 1

            for (nt, tool), cnt in next_counts.most_common(4):
                if tool and tool != last_tool:
                    _add(
                        f"Follow up: {tool.replace('_', ' ')}",
                        f"Run {tool.replace('_', ' ')} for {nt.replace('_', ' ')}",
                        f"Frequent workflow pattern ({cnt}x)",
                        min(0.82, 0.50 + cnt * 0.08),
                    )

        # 5. Time-of-day helpful defaults when slots remain
        hour = datetime.now().hour
        if 6 <= hour < 11:
            _add("Morning check", "Check today's reminders and system status", "Morning workflow", 0.58)
        elif 17 <= hour < 22:
            _add("Session wrap-up", "List pending reminders and summarize today's progress", "Evening wrap-up", 0.55)

        suggestions.sort(key=lambda s: s["confidence"], reverse=True)
        return suggestions[:max(1, int(limit))]
