"""
Intelligent feedback-driven error correction and repeated-mistake prevention.

Detects direct and indirect user corrections (English, Hindi, Hinglish),
classifies the error across 13 categories, identifies scope (one-time task
edit vs persistent preference rule), records corrections in SQLite, tracks
recurrences, and performs pre-response verification checks.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from intelligence.privacy import PrivacyManager
from storage.database import IntelligenceDB


ERROR_CATEGORIES = (
    "factual_accuracy", "user_intent", "response_length", "communication_tone",
    "formatting", "incorrect_memory", "wrong_action", "wrong_tool",
    "failed_automation", "missing_information", "unnecessary_repetition",
    "language_preference", "incorrect_assumption",
)

# Direct & indirect correction signals (English + Hindi + Hinglish)
_CORRECTION_TRIGGER_RE = re.compile(
    r"(?i)("
    r"\bthat(?:'s|\s+is)\s+(?:wrong|incorrect|not\s+right|false)\b|"
    r"\bi\s+already\s+told\s+you\b|"
    r"\bdon'?t\s+do\s+(?:this|that)\s+again\b|"
    r"\byou\s+misunderstood(?:\s+me)?\b|"
    r"\bmake\s+it\s+(?:shorter|longer|simpler|brief|concise|formal|casual)\b|"
    r"\bkeep\s+(?:my|it|them|responses?|emails?)\s+(?:short|brief|direct|concise|detailed|formal|casual)\b|"
    r"\btoo\s+(?:long|complicated|verbose|formal|casual|short)\b|"
    r"\bno,?\s+i\s+meant\b|"
    r"\bremember\s+this\s+next\s+time\b|"
    r"\bwhy\s+are\s+you\s+repeating\b|"
    r"\bstop\s+repeating\b|"
    r"\bactually,?\s+(?:it\s+is|it'?s|the\s+name\s+is|use|it\s+should\s+be)\b|"
    r"\bnot\s+[a-z0-9_]+,?\s+(?:it'?s|use|i\s+said)\b|"
    r"\bnext\s+time\b|"
    r"\balways\s+(?:use|keep|write|reply|answer|speak)\b|"
    r"\bnever\s+(?:use|do|say|write)\b|"
    r"\bgalat\s+hai\b|\byaad\s+rakhna\b|\bchhota\s+rakho\b|\bdobara\s+mat\b"
    r")"
)

_LASTING_RULE_RE = re.compile(
    r"(?i)\b(always|never|from\s+now\s+on|remember\s+this|next\s+time|"
    r"my\s+\w+\s+emails?|i\s+prefer|keep\s+my|yaad\s+rakhna|hamesha|kabhi\s+mat)\b"
)

_ONE_TIME_EDIT_RE = re.compile(
    r"(?i)\b(this\s+one|make\s+it\s+shorter|make\s+it\s+longer|right\s+now|"
    r"just\s+this\s+time|for\s+this\s+draft|rewrite\s+this|isko|usko)\b"
)


class CorrectionEngine:
    """Persistent error analysis, correction memory, and verification guard."""

    def __init__(self, db: IntelligenceDB, privacy: PrivacyManager) -> None:
        self.db = db
        self.privacy = privacy

    def detect_correction(self, user_text: str) -> dict[str, Any] | None:
        """Return structured correction info if `user_text` corrects F.R.I.D.A.Y.."""
        txt = (user_text or "").strip()
        if not txt or not _CORRECTION_TRIGGER_RE.search(txt):
            return None

        category = self.classify_error(txt)
        is_lasting = bool(_LASTING_RULE_RE.search(txt))
        is_local = bool(_ONE_TIME_EDIT_RE.search(txt)) and not is_lasting

        # Ambiguous correction: vague disapproval without clear rule/replacement
        low = txt.casefold()
        ambiguous = (
            low in ("that's wrong", "thats wrong", "wrong", "no", "you misunderstood me",
                    "that is wrong", "incorrect", "galat hai")
            or (len(txt.split()) <= 4 and "make it" not in low and "short" not in low)
        )

        scope = "global" if is_lasting else ("task" if is_local else "project")
        return {
            "detected": True,
            "error_category": category,
            "scope": scope,
            "is_lasting": is_lasting,
            "ambiguous": ambiguous,
            "feedback": txt,
            "root_cause": self._infer_root_cause(category),
        }

    @staticmethod
    def classify_error(text: str) -> str:
        low = (text or "").casefold()
        if re.search(r"\b(short|shorter|brief|concise|too\s+long|verbose|longer|chhota|direct)\b", low):
            return "response_length"
        if re.search(r"\b(tone|formal|casual|polite|rude|professional|friendly)\b", low):
            return "communication_tone"
        if re.search(r"\b(bullet|table|markdown|format|heading|list|structure)\b", low):
            return "formatting"
        if re.search(r"\b(hindi|english|hinglish|language|bhasha)\b", low):
            return "language_preference"
        if re.search(r"\b(repeat|repeating|already\s+told|said\s+that|dobara)\b", low):
            return "unnecessary_repetition"
        if re.search(r"\b(tool|search|browser|wrong\s+app)\b", low):
            return "wrong_tool"
        if re.search(r"\b(opened|deleted|clicked|wrong\s+action|don'?t\s+do\s+that)\b", low):
            return "wrong_action"
        if re.search(r"\b(failed|broken|didn'?t\s+work|automation)\b", low):
            return "failed_automation"
        if re.search(r"\b(forgot|wrong\s+name|incorrect\s+name|memory|remember\s+this|company\s+name)\b", low):
            return "incorrect_memory"
        if re.search(r"\b(misunderstood|i\s+meant|different|not\s+what\s+i\s+asked)\b", low):
            return "user_intent"
        if re.search(r"\b(missing|forgot\s+to\s+include|left\s+out|add\s+our)\b", low):
            return "missing_information"
        if re.search(r"\b(assumed|assumption|don'?t\s+assume)\b", low):
            return "incorrect_assumption"
        return "factual_accuracy"

    @staticmethod
    def _infer_root_cause(category: str) -> str:
        causes = {
            "factual_accuracy": "Unverified or outdated claim presented without source check.",
            "user_intent": "Ambiguous phrasing interpreted without confirming context.",
            "response_length": "Mismatch between learned/default verbosity and user preference.",
            "communication_tone": "Register did not match task-specific style preference.",
            "formatting": "Output layout differed from user formatting expectation.",
            "incorrect_memory": "Outdated or conflicting stored fact retrieved.",
            "wrong_action": "Action executed without matching user goal or constraint.",
            "wrong_tool": "Suboptimal tool selected for the user intent.",
            "failed_automation": "Tool execution failed or lacked verification.",
            "missing_information": "Required detail omitted from output.",
            "unnecessary_repetition": "Redundant restatement of already-shared information.",
            "language_preference": "Reply language did not match current message preference.",
            "incorrect_assumption": "Unconfirmed assumption made instead of asking concisely.",
        }
        return causes.get(category, "General quality mismatch.")

    def record_correction(
        self,
        original_request: str,
        original_output: str,
        user_feedback: str,
        error_category: str = "",
        corrected_output: str = "",
        scope: str = "task",
        project_id: str = "global",
        user_id: str = "default",
        confidence: float = 0.80,
        status: str = "active",
    ) -> dict[str, Any]:
        """Store or increment a correction record (skips in private mode or secrets)."""
        if self.privacy.private_mode:
            return {"stored": False, "reason": "private_mode_active"}
        if self.privacy.detect_secret(user_feedback) or self.privacy.detect_secret(corrected_output):
            return {"stored": False, "reason": "blocked_sensitive_content"}

        cat = error_category or self.classify_error(user_feedback)
        now = time.time()
        safe_req = self.privacy.redact_secrets(original_request)[:500]
        safe_out = self.privacy.redact_secrets(original_output)[:700]
        safe_fb = self.privacy.sanitize_untrusted(user_feedback)[:500]
        safe_corr = self.privacy.sanitize_untrusted(corrected_output)[:700]

        # Check for repeated mistake of same category + similar feedback
        existing = self.db.query_one(
            "SELECT * FROM corrections WHERE user_id=? AND project_id=? "
            "AND error_category=? AND LOWER(user_feedback)=LOWER(?) AND status='active'",
            (user_id, project_id, cat, safe_fb),
        )
        if existing is not None:
            new_rec = int(existing["recurrence_count"]) + 1
            new_conf = min(1.0, float(existing["confidence"]) + 0.08)
            self.db.execute(
                "UPDATE corrections SET recurrence_count=?, confidence=?, updated_at=?, "
                "corrected_output=CASE WHEN ?!='' THEN ? ELSE corrected_output END "
                "WHERE correction_id=?",
                (new_rec, new_conf, now, safe_corr, safe_corr, existing["correction_id"]),
            )
            return {
                "stored": True,
                "repeated": True,
                "correction_id": existing["correction_id"],
                "recurrence_count": new_rec,
                "error_category": cat,
            }

        cid = uuid.uuid4().hex[:14]
        self.db.execute(
            "INSERT INTO corrections(correction_id, user_id, project_id, original_request, "
            "original_output, user_feedback, error_category, root_cause, corrected_output, "
            "scope, confidence, recurrence_count, status, created_at, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (cid, user_id, project_id, safe_req, safe_out, safe_fb, cat,
             self._infer_root_cause(cat), safe_corr, scope, confidence, status, now, now),
        )
        return {
            "stored": True,
            "repeated": False,
            "correction_id": cid,
            "recurrence_count": 1,
            "error_category": cat,
        }

    def get_applicable_corrections(self, query: str, user_id: str = "default",
                                   project_id: str = "global",
                                   limit: int = 5) -> list[dict[str, Any]]:
        """Retrieve relevant active global/project corrections to prevent repeat mistakes."""
        rows = self.db.query_all(
            "SELECT * FROM corrections WHERE user_id = ? AND status = 'active' "
            "AND (scope = 'global' OR (scope = 'project' AND project_id IN ('global', ?))) "
            "ORDER BY recurrence_count DESC, confidence DESC, updated_at DESC LIMIT 30",
            (user_id, project_id),
        )
        if not rows:
            return []
        q_tokens = set(re.findall(r"[a-z0-9]{3,}", (query or "").casefold()))
        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            hay = f"{r['original_request']} {r['user_feedback']} {r['corrected_output']} {r['error_category']}".casefold()
            overlap = sum(1 for tok in q_tokens if tok in hay) if q_tokens else 0
            # Global style/length/memory rules always carry baseline relevance
            base = 0.55 if r["scope"] == "global" else 0.25
            s = base + 0.45 * (overlap / max(1, len(q_tokens))) + 0.1 * min(5, r["recurrence_count"])
            scored.append((s, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in scored[:limit]]

    def count_corrections(self, user_id: str = "default") -> int:
        row = self.db.query_one(
            "SELECT COUNT(*) AS n FROM corrections WHERE user_id = ?", (user_id,)
        )
        return int(row["n"]) if row else 0

    def repeated_error_count(self, user_id: str = "default") -> int:
        row = self.db.query_one(
            "SELECT COALESCE(SUM(CASE WHEN recurrence_count > 1 THEN recurrence_count - 1 ELSE 0 END), 0) AS n "
            "FROM corrections WHERE user_id = ?",
            (user_id,),
        )
        return int(row["n"]) if row else 0

    def verify_response(
        self,
        response_text: str,
        user_request: str,
        tool_results: list[dict[str, Any]] | None = None,
        applicable_corrections: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Lightweight pre-output verification gate checking for false completion
        claims, style regressions, and known correction violations."""
        issues: list[str] = []
        resp_low = (response_text or "").casefold()

        # 1. Never allow claiming success when a tool actually failed
        if tool_results:
            failed = [tr for tr in tool_results if not tr.get("ok", True)]
            if failed and re.search(r"\b(done|completed|sent|saved successfully|deleted successfully|finished)\b", resp_low):
                issues.append(
                    f"Tool failure detected ({failed[0].get('name', 'tool')}); "
                    "response must not claim completion."
                )

        # 2. Check known concise-length preference violation
        for corr in (applicable_corrections or []):
            if corr.get("error_category") == "response_length":
                fb = (corr.get("user_feedback") or "").casefold()
                if any(k in fb for k in ("short", "brief", "concise", "direct")):
                    if "detailed" not in (user_request or "").casefold() and len(response_text.split()) > 160:
                        issues.append("Response exceeds learned concise-length preference.")
            if corr.get("error_category") == "incorrect_memory" and corr.get("corrected_output"):
                # Flag if response contains the old wrong phrase when recorded
                prev_out = corr.get("original_output", "").strip()
                if prev_out and len(prev_out) <= 60 and prev_out.casefold() in resp_low:
                    issues.append("Response may repeat a previously corrected fact.")

        return {
            "ok": len(issues) == 0,
            "issues": issues,
            "checked_at": time.time(),
        }
