"""
Autonomous decision-making framework:
- Intent recognition (14 categories, multi-intent decomposition, EN/HI/Hinglish)
- Explicit current-instruction style override detection
- Permission & Adaptive Autonomy gate (Level 1 / 2 / 3) — learned preferences
  and repeated approvals NEVER silently expand permissions!
- Candidate action scoring:
    Action Score = 0.35*ExpectedSuccess + 0.25*PreferenceAlignment
                   + 0.15*HistoricalPerf + 0.15*ContextRelevance + 0.10*Efficiency
- Action outcome tracking & honest task failure reporting (zero false claims)
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from storage.database import IntelligenceDB
from core.local_nlp import analyze_nuance


INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email_drafting", re.compile(r"(?i)\b(e-?mail|mail|draft\s+(?:an?\s+)?(?:email|reply|letter)|investor|subject\s+line)\b")),
    ("scheduling", re.compile(r"(?i)\b(remind|reminder|alarm|schedule|meeting|calendar|appointment|yaad\s+dila)\b")),
    ("coding", re.compile(r"(?i)\b(code|python|javascript|typescript|bug|debug|compile|script|function|class|refactor|unit\s+test|git|api)\b")),
    ("document_creation", re.compile(r"(?i)\b(proposal|pdf|docx|pptx|presentation|slide|report|document|contract|resume|summary|summarize|summarise)\b")),
    ("file_management", re.compile(r"(?i)\b(file|folder|open\s+the\s+file|rename|move|copy|delete|archive|zip|extract|kal\s+wali\s+file)\b")),
    ("web_research", re.compile(r"(?i)\b(search|google|browse|website|latest\s+news|look\s+up|research|online)\b")),
    ("application_control", re.compile(r"(?i)\b(open\s+(?:app|chrome|vscode|notepad|calculator|spotify)|launch|close|restart|shutdown|volume|brightness|wifi)\b")),
    ("system_monitoring", re.compile(r"(?i)\b(cpu|ram|memory\s+usage|gpu|temperature|temp|battery|disk|processes|uptime|system\s+status)\b")),
    ("troubleshooting", re.compile(r"(?i)\b(error|failed|crash|not\s+working|broken|fix\s+(?:this|my|the)|troubleshoot|issue|problem)\b")),
    ("math", re.compile(r"(?i)\b(calculate|compute|equation|solve|percent|percentage|\d+\s*[\+\-\*\/×÷]\s*\d+)\b")),
    ("information_retrieval", re.compile(r"(?i)\b(who\s+is|what\s+is|when\s+is|where\s+is|tell\s+me\s+about|introduction\s+for|recall)\b")),
    ("personal_assistance", re.compile(r"(?i)\b(remember|my\s+preference|save\s+this|forget|note\s+that|checklist|todo)\b")),
]

# Consequential actions ALWAYS require explicit human confirmation regardless
# of autonomy level or how many times the user previously approved them.
CONSEQUENTIAL_ACTIONS = {
    "send_email", "send_message", "delete_file", "permanent_delete",
    "purchase", "financial_transaction", "share_sensitive_info",
    "change_security_settings", "install_software", "destructive_command",
    "shutdown", "restart", "toggle_wifi",
}

ROUTINE_REVERSIBLE_ACTIONS = {
    "web_search", "recall_memory", "save_memory", "system_status",
    "file_processor", "weather_report", "open_app", "reminder",
    "volume", "brightness", "undo",
}

_HINGLISH_MARKERS = re.compile(
    r"(?i)\b(karo|kijiye|banao|bana\s+do|dikhao|kholo|batao|kal\s+wali|usko|isko|"
    r"chhota|bada|yaad|rakho|rakhna|mera|meri|hamara|aur|nahi|hai|kya|kaise|thoda|samjhao)\b"
)


def detect_language(text: str) -> str:
    s = str(text or "")
    if re.search(r"[\u0900-\u097F]", s):
        return "hi"
    if _HINGLISH_MARKERS.search(s):
        return "hinglish"
    return "en"


def detect_explicit_style_override(text: str) -> str | None:
    """Detect when the user explicitly requests a strategy for the CURRENT turn.
    Always overrides learned historical preferences."""
    low = (text or "").casefold()
    if re.search(r"\b(detailed|in\s+detail|step[\s\-]by[\s\-]step|thorough|elaborate|comprehensive|vistar)\b", low):
        if "step" in low:
            return "step_by_step"
        return "detailed"
    if re.search(r"\b(short|shorter|brief|concise|tl;?dr|one[\s\-]line|chhota|quick\s+answer)\b", low):
        return "concise"
    if re.search(r"\b(as\s+a\s+table|tabular|table\s+format|structured\s+table|compare\s+in\s+a\s+table)\b", low):
        return "structured_table"
    if re.search(r"\b(technical|deep\s+dive|architecture|low[\s\-]level)\b", low):
        return "technical"
    return None


class IntentClassifier:
    """Fast deterministic intent & multi-intent classifier (EN/HI/Hinglish)."""

    def classify(self, text: str) -> dict[str, Any]:
        s = (text or "").strip()
        if not s:
            return {
                "primary": "general", "all": ["general"], "language": "en",
                "steps": [], "explicit_style_override": None, "nuance": analyze_nuance(""),
            }

        nuance = analyze_nuance(s)
        negated = set(nuance.get("negated_terms", []))
        matched: list[str] = []
        for intent, pat in INTENT_PATTERNS:
            m = pat.search(s)
            if m:
                # Skip intent if its trigger token is directly inside a negation scope
                # (e.g. "don't open chrome, just tell me why it crashed")
                hit_words = set(re.findall(r"[a-z0-9_]+", m.group(0).casefold()))
                if hit_words and negated and hit_words.issubset(negated | {"open", "launch", "use", "run"}):
                    continue
                matched.append(intent)

        # Decompose multi-step requests connected by "and", "then", ","
        steps = self._decompose_steps(s)
        if len(matched) >= 2:
            primary = "multi_step"
        elif matched:
            primary = matched[0]
        else:
            primary = "general"

        return {
            "primary": primary,
            "all": matched or ["general"],
            "language": detect_language(s),
            "steps": steps,
            "explicit_style_override": detect_explicit_style_override(s),
            "nuance": nuance,
        }

    @staticmethod
    def _decompose_steps(text: str) -> list[str]:
        parts = re.split(r"\s*(?:,|\bthen\b|\band\s+(?=[a-z]+)|\baur\b|\bphir\b)\s*", text, flags=re.I)
        cleaned = [p.strip(" .!?") for p in parts if len(p.strip()) >= 5]
        return cleaned if len(cleaned) >= 2 else [text.strip()]


class AutonomyGate:
    """Enforces Level 1 (Assisted), Level 2 (Semi-Autonomous), and
    Level 3 (Advanced Autonomy) permission boundaries."""

    LEVEL_ASSISTED = 1
    LEVEL_SEMI = 2
    LEVEL_ADVANCED = 3

    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db
        self._level = int(self.db.get_setting("autonomy_level", self.LEVEL_SEMI))
        self._authorized_advanced: set[str] = set(
            self.db.get_setting("authorized_advanced_actions", []) or []
        )

    @property
    def level(self) -> int:
        return self._level

    def set_level(self, level: int) -> None:
        self._level = max(1, min(3, int(level)))
        self.db.set_setting("autonomy_level", self._level)

    @staticmethod
    def risk_of(action_name: str) -> str:
        name = (action_name or "").strip().lower()
        if name in CONSEQUENTIAL_ACTIONS or any(
            tok in name for tok in ("delete", "shutdown", "restart", "purchase", "pay", "send_message")
        ):
            return "high"
        if name in ROUTINE_REVERSIBLE_ACTIONS:
            return "low"
        return "medium"

    def evaluate(self, action_name: str, user_id: str = "default") -> dict[str, Any]:
        """Never silently expand permissions based on past approvals."""
        risk = self.risk_of(action_name)
        name = (action_name or "").strip().lower()

        if risk == "high":
            decision = "require_confirmation"
            reason = f"Consequential action '{name}' always requires explicit user confirmation."
        elif self._level == self.LEVEL_ASSISTED:
            decision = "require_confirmation"
            reason = "Autonomy Level 1 (Assisted) requires user approval before executing actions."
        elif self._level == self.LEVEL_SEMI:
            if risk == "low":
                decision = "allow"
                reason = "Routine reversible action permitted at Level 2 (Semi-Autonomous)."
            else:
                decision = "require_confirmation"
                reason = f"Medium-risk action '{name}' requires confirmation at Level 2."
        else:
            # Level 3: still strictly bounded by explicit permissions + high-risk gate
            if risk == "low" or name in self._authorized_advanced:
                decision = "allow"
                reason = "Permitted within explicitly authorized Level 3 boundaries."
            else:
                decision = "require_confirmation"
                reason = f"Action '{name}' is outside explicitly authorized Level 3 permissions."

        self.db.execute(
            "INSERT INTO autonomy_audit(audit_id, user_id, action_name, risk_level, "
            "autonomy_level, decision, reason, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex[:14], user_id, name, risk, self._level, decision, reason, time.time()),
        )
        return {
            "action": name,
            "risk_level": risk,
            "autonomy_level": self._level,
            "decision": decision,
            "reason": reason,
        }


class ActionSelector:
    """Evaluates candidate actions using the 35/25/15/15/10 scoring formula
    AFTER permission filtering."""

    def __init__(self, db: IntelligenceDB, gate: AutonomyGate) -> None:
        self.db = db
        self.gate = gate

    def historical_success_rate(self, action_name: str, intent: str) -> float:
        row = self.db.query_one(
            "SELECT attempts, successes FROM action_stats WHERE action_name=? AND intent=?",
            (action_name, intent),
        )
        if not row or row["attempts"] == 0:
            return 0.65  # neutral cold-start prior
        # Laplace-smoothed success rate
        return (float(row["successes"]) + 1.0) / (float(row["attempts"]) + 2.0)

    def record_outcome(self, action_name: str, intent: str, ok: bool,
                       latency_ms: float = 0.0) -> None:
        now = time.time()
        row = self.db.query_one(
            "SELECT * FROM action_stats WHERE action_name=? AND intent=?",
            (action_name, intent),
        )
        if row is None:
            self.db.execute(
                "INSERT INTO action_stats(action_name, intent, attempts, successes, "
                "failures, avg_latency_ms, updated_at) VALUES(?, ?, 1, ?, ?, ?, ?)",
                (action_name, intent, int(ok), int(not ok), float(latency_ms), now),
            )
        else:
            att = int(row["attempts"]) + 1
            suc = int(row["successes"]) + int(ok)
            fail = int(row["failures"]) + int(not ok)
            avg_l = (float(row["avg_latency_ms"]) * (att - 1) + float(latency_ms)) / att
            self.db.execute(
                "UPDATE action_stats SET attempts=?, successes=?, failures=?, "
                "avg_latency_ms=?, updated_at=? WHERE action_name=? AND intent=?",
                (att, suc, fail, avg_l, now, action_name, intent),
            )

    def rank_candidates(
        self,
        candidates: list[dict[str, Any]],
        intent: str,
        user_id: str = "default",
    ) -> list[dict[str, Any]]:
        """Filter unauthorized actions first, then score eligible ones."""
        ranked: list[dict[str, Any]] = []
        for cand in candidates:
            name = cand.get("name", "")
            perm = self.gate.evaluate(name, user_id=user_id)
            if perm["decision"] == "deny":
                continue
            exp_ok = max(0.0, min(1.0, float(cand.get("expected_success", 0.7))))
            pref = max(0.0, min(1.0, float(cand.get("preference_alignment", 0.5))))
            hist = self.historical_success_rate(name, intent)
            ctx_rel = max(0.0, min(1.0, float(cand.get("context_relevance", 0.7))))
            eff = max(0.0, min(1.0, float(cand.get("efficiency", 0.7))))
            score = (
                0.35 * exp_ok
                + 0.25 * pref
                + 0.15 * hist
                + 0.15 * ctx_rel
                + 0.10 * eff
            )
            ranked.append({
                **cand,
                "score": round(score, 4),
                "historical_rate": round(hist, 4),
                "permission": perm,
            })
        ranked.sort(key=lambda x: x["score"], reverse=True)
        return ranked

    @staticmethod
    def verify_tool_result(tool_name: str, result_text: str) -> dict[str, Any]:
        """Honest verification of whether a tool output actually succeeded."""
        s = str(result_text or "").strip()
        low = s.casefold()
        fail_markers = (
            "failed:", "tool '", "unknown tool", "unavailable", "not found",
            "error:", "could not", "unable to", "exception", "permission denied",
            "timed out", "traceback", "not installed", "no module named",
        )
        pending = "[confirmation_pending]" in low
        failed = (not pending) and any(m in low for m in fail_markers)
        return {
            "name": tool_name,
            "ok": not failed and not pending,
            "pending_confirmation": pending,
            "failed": failed,
            "summary": s[:240],
        }
