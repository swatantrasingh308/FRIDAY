"""
Dynamic Tool Parameter Learning for F.R.I.D.A.Y..

Learns optimal default parameter values per (tool_name, intent) from real
execution outcomes stored in SQLite (`tool_param_stats`), using Laplace-smoothed
success rates + latency tie-breaking. Never overrides explicit user arguments
and never stores secret/credential parameter values.
"""

from __future__ import annotations

import time
from typing import Any

from core.security import detect_secret
from storage.database import IntelligenceDB

# Only low-risk categorical/enum-style parameters are eligible for auto-defaulting.
_ELIGIBLE_PARAMS = {
    "language", "format", "angle", "mode", "pattern",
    "platform", "app_name", "profile", "target_lang", "strategy",
}


class ToolParameterLearner:
    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db

    def record(
        self,
        tool_name: str,
        intent: str,
        params: dict[str, Any] | None,
        ok: bool,
        latency_ms: float = 0.0,
    ) -> int:
        if not tool_name or not isinstance(params, dict) or not params:
            return 0
        now = time.time()
        it = (intent or "general").strip().lower() or "general"
        recorded = 0
        for k, v in params.items():
            key = str(k).strip().lower()
            if key not in _ELIGIBLE_PARAMS:
                continue
            if not isinstance(v, (str, int, float, bool)):
                continue
            val = str(v).strip()
            if not val or len(val) > 64 or detect_secret(val):
                continue
            row = self.db.query_one(
                "SELECT attempts, successes, avg_latency_ms FROM tool_param_stats "
                "WHERE tool_name=? AND intent=? AND param_name=? AND param_value=?",
                (tool_name, it, key, val),
            )
            if row is None:
                self.db.execute(
                    "INSERT INTO tool_param_stats(tool_name, intent, param_name, param_value, "
                    "attempts, successes, avg_latency_ms, updated_at) VALUES(?, ?, ?, ?, 1, ?, ?, ?)",
                    (tool_name, it, key, val, int(ok), float(latency_ms), now),
                )
            else:
                att = int(row["attempts"]) + 1
                suc = int(row["successes"]) + int(ok)
                avg_l = (float(row["avg_latency_ms"]) * (att - 1) + float(latency_ms)) / att
                self.db.execute(
                    "UPDATE tool_param_stats SET attempts=?, successes=?, avg_latency_ms=?, updated_at=? "
                    "WHERE tool_name=? AND intent=? AND param_name=? AND param_value=?",
                    (att, suc, avg_l, now, tool_name, it, key, val),
                )
            recorded += 1
        return recorded

    def suggest(
        self,
        tool_name: str,
        intent: str = "general",
        min_attempts: int = 2,
        min_success_rate: float = 0.6,
    ) -> dict[str, str]:
        """Return learned best values for omitted optional parameters."""
        it = (intent or "general").strip().lower() or "general"
        rows = self.db.query_all(
            "SELECT param_name, param_value, attempts, successes, avg_latency_ms "
            "FROM tool_param_stats WHERE tool_name=? AND intent IN (?, 'general') AND attempts >= ?",
            (tool_name, it, int(min_attempts)),
        )
        if not rows:
            return {}

        best_per_param: dict[str, tuple[float, str]] = {}
        for r in rows:
            att = max(1, int(r["attempts"]))
            suc = int(r["successes"])
            rate = (suc + 1.0) / (att + 2.0)
            if rate < min_success_rate:
                continue
            lat_penalty = min(0.15, float(r["avg_latency_ms"]) / 20_000.0)
            score = rate - lat_penalty
            p = r["param_name"]
            if p not in best_per_param or score > best_per_param[p][0]:
                best_per_param[p] = (score, r["param_value"])

        return {p: val for p, (_score, val) in best_per_param.items()}

    def apply_defaults(
        self,
        tool_name: str,
        args: dict[str, Any] | None,
        intent: str = "general",
        allowed_keys: set[str] | None = None,
    ) -> dict[str, Any]:
        out = dict(args or {})
        learned = self.suggest(tool_name, intent=intent)
        for k, v in learned.items():
            if allowed_keys is not None and k not in allowed_keys:
                continue
            if not out.get(k):
                out[k] = v
        return out
