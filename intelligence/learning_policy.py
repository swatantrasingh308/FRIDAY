"""
Contextual Bandit Learning Policy (LinUCB) with versioning, cold-start defaults,
conservative low-risk exploration, preference decay, rollback, and regression
detection.

Separate from foundation-model weights: F.R.I.D.A.Y. updates lightweight per-strategy
ridge-regression parameters (A, b) persisted in SQLite so real positive/negative
feedback measurably shifts strategy selection across restarts.
"""

from __future__ import annotations

import json
import math
import time
import uuid
from typing import Any

import numpy as np

from intelligence.privacy import PrivacyManager
from storage.database import IntelligenceDB


STRATEGIES: tuple[str, ...] = (
    "concise",
    "detailed",
    "step_by_step",
    "technical",
    "structured_table",
    "direct_execution",
    "clarification",
    "research_assisted",
)

# Feature layout (d = 12):
# 0: bias
# 1: is_email
# 2: is_coding
# 3: is_document
# 4: is_research
# 5: is_action (app/file/sys/automation)
# 6: is_question_or_explain
# 7: query_complexity (0..1)
# 8: prefers_short_hint (0..1)
# 9: prefers_detail_hint (0..1)
# 10: is_hindi_or_hinglish
# 11: has_recent_correction
FEATURE_DIM = 12

# Cold-start safe defaults per intent
COLD_START_DEFAULTS: dict[str, str] = {
    "general": "concise",
    "information_retrieval": "concise",
    "web_research": "research_assisted",
    "coding": "step_by_step",
    "document_creation": "structured_table",
    "file_management": "direct_execution",
    "email_drafting": "concise",
    "application_control": "direct_execution",
    "system_monitoring": "concise",
    "personal_assistance": "concise",
    "scheduling": "direct_execution",
    "math": "step_by_step",
    "multi_step": "step_by_step",
    "troubleshooting": "step_by_step",
}


def encode_context(
    intent: str,
    query_text: str,
    language: str = "en",
    prefers_short: float = 0.0,
    prefers_detail: float = 0.0,
    has_correction: bool = False,
) -> np.ndarray:
    """Encode interaction context into a fixed 12-dim float64 feature vector."""
    x = np.zeros(FEATURE_DIM, dtype=np.float64)
    it = (intent or "general").lower()
    x[0] = 1.0
    x[1] = 1.0 if it == "email_drafting" else 0.0
    x[2] = 1.0 if it == "coding" else 0.0
    x[3] = 1.0 if it == "document_creation" else 0.0
    x[4] = 1.0 if it in ("web_research", "information_retrieval") else 0.0
    x[5] = 1.0 if it in ("file_management", "application_control", "scheduling", "system_monitoring") else 0.0
    x[6] = 1.0 if "?" in (query_text or "") or it in ("troubleshooting", "math") else 0.0
    wc = len((query_text or "").split())
    x[7] = min(1.0, wc / 32.0)
    x[8] = max(0.0, min(1.0, prefers_short))
    x[9] = max(0.0, min(1.0, prefers_detail))
    x[10] = 1.0 if language in ("hi", "hinglish") else 0.0
    x[11] = 1.0 if has_correction else 0.0
    return x


class LinUCBPolicy:
    """Persistent contextual bandit policy with version snapshots & rollback."""

    def __init__(
        self,
        db: IntelligenceDB,
        privacy: PrivacyManager,
        alpha: float = 0.25,
        learning_rate: float = 1.0,
        decay: float = 0.995,
        min_samples_for_learned: int = 2,
    ) -> None:
        self.db = db
        self.privacy = privacy
        self.alpha = float(alpha)
        self.learning_rate = float(learning_rate)
        self.decay = float(decay)
        self.min_samples = int(min_samples_for_learned)

        self.version_id: str = "v1"
        self.A: dict[str, np.ndarray] = {}
        self.b: dict[str, np.ndarray] = {}
        self.counts: dict[str, int] = {}
        self.reward_sums: dict[str, float] = {}
        self.last_updated: float = time.time()
        self._load_or_init()

    def _fresh_state(self) -> None:
        self.A = {s: np.eye(FEATURE_DIM, dtype=np.float64) for s in STRATEGIES}
        self.b = {s: np.zeros(FEATURE_DIM, dtype=np.float64) for s in STRATEGIES}
        self.counts = {s: 0 for s in STRATEGIES}
        self.reward_sums = {s: 0.0 for s in STRATEGIES}
        self.last_updated = time.time()

    def _serialize(self) -> dict[str, Any]:
        return {
            "alpha": self.alpha,
            "learning_rate": self.learning_rate,
            "decay": self.decay,
            "A": {s: self.A[s].tolist() for s in STRATEGIES},
            "b": {s: self.b[s].tolist() for s in STRATEGIES},
            "counts": dict(self.counts),
            "reward_sums": dict(self.reward_sums),
            "last_updated": self.last_updated,
        }

    def _deserialize(self, data: dict[str, Any]) -> None:
        self._fresh_state()
        for s in STRATEGIES:
            if s in data.get("A", {}):
                arr = np.asarray(data["A"][s], dtype=np.float64)
                if arr.shape == (FEATURE_DIM, FEATURE_DIM):
                    self.A[s] = arr
            if s in data.get("b", {}):
                vec = np.asarray(data["b"][s], dtype=np.float64)
                if vec.shape == (FEATURE_DIM,):
                    self.b[s] = vec
            self.counts[s] = int(data.get("counts", {}).get(s, 0))
            self.reward_sums[s] = float(data.get("reward_sums", {}).get(s, 0.0))
        self.last_updated = float(data.get("last_updated", time.time()))

    def _load_or_init(self) -> None:
        row = self.db.query_one(
            "SELECT * FROM policy_versions WHERE is_active = 1 ORDER BY created_at DESC LIMIT 1"
        )
        if row is not None:
            try:
                self.version_id = row["version_id"]
                self._deserialize(json.loads(row["state_json"]))
                return
            except Exception:
                pass
        self._fresh_state()
        self.version_id = "v1"
        self._save_snapshot(note="Initial cold-start LinUCB policy")

    def _save_snapshot(self, note: str = "", new_version: bool = False) -> str:
        if new_version:
            existing_n = self.db.query_one("SELECT COUNT(*) AS n FROM policy_versions")
            n = int(existing_n["n"]) if existing_n else 0
            self.version_id = f"v{n + 1}"
            self.db.execute("UPDATE policy_versions SET is_active = 0")
        metrics = {
            "total_updates": sum(self.counts.values()),
            "mean_reward": round(self.overall_mean_reward(), 4),
            "counts": dict(self.counts),
        }
        now = time.time()
        self.db.execute(
            "INSERT INTO policy_versions(version_id, algorithm, state_json, metrics_json, "
            "is_active, note, created_at) VALUES(?, 'LinUCB', ?, ?, 1, ?, ?) "
            "ON CONFLICT(version_id) DO UPDATE SET state_json=excluded.state_json, "
            "metrics_json=excluded.metrics_json, is_active=1, created_at=excluded.created_at",
            (self.version_id, json.dumps(self._serialize()), json.dumps(metrics), note, now),
        )
        return self.version_id

    def score_strategies(
        self,
        context_vec: np.ndarray,
        allowed: list[str] | None = None,
        explore: bool = True,
    ) -> dict[str, float]:
        """Compute UCB score for each permitted strategy."""
        x = np.asarray(context_vec, dtype=np.float64).reshape(-1)
        arms = [s for s in (allowed or list(STRATEGIES)) if s in STRATEGIES]
        scores: dict[str, float] = {}
        for s in arms:
            A_inv = np.linalg.inv(self.A[s])
            theta = A_inv @ self.b[s]
            mean = float(theta @ x)
            bonus = float(self.alpha * math.sqrt(max(0.0, float(x @ A_inv @ x)))) if explore else 0.0
            scores[s] = mean + bonus
        return scores

    def select_strategy(
        self,
        intent: str,
        context_vec: np.ndarray,
        allowed: list[str] | None = None,
        explicit_override: str | None = None,
        high_risk: bool = False,
    ) -> dict[str, Any]:
        """Select the best strategy.
        1. Explicit current user instruction ALWAYS wins.
        2. Uses cold-start default until `min_samples` observations exist.
        3. Disables exploration for consequential / high-risk actions."""
        if explicit_override and explicit_override in STRATEGIES:
            return {
                "strategy": explicit_override,
                "reason": "explicit_user_override",
                "scores": {},
            }

        arms = [s for s in (allowed or list(STRATEGIES)) if s in STRATEGIES]
        total_obs = sum(self.counts.get(s, 0) for s in arms)
        default_arm = COLD_START_DEFAULTS.get(intent, "concise")
        if default_arm not in arms and arms:
            default_arm = arms[0]

        scores = self.score_strategies(context_vec, allowed=arms, explore=(not high_risk))
        if total_obs < self.min_samples:
            return {
                "strategy": default_arm,
                "reason": "cold_start_default",
                "scores": {k: round(v, 4) for k, v in scores.items()},
            }

        best = max(scores.items(), key=lambda kv: kv[1])[0]
        return {
            "strategy": best,
            "reason": "linucb_policy",
            "scores": {k: round(v, 4) for k, v in scores.items()},
        }

    def update(self, strategy: str, context_vec: np.ndarray,
               normalized_reward: float) -> dict[str, Any]:
        """Apply one LinUCB update (with gentle forgetting decay for drift)."""
        if not self.privacy.can_learn():
            return {"updated": False, "reason": "learning_disabled_or_private"}
        if strategy not in STRATEGIES:
            return {"updated": False, "reason": "unknown_strategy"}

        x = np.asarray(context_vec, dtype=np.float64).reshape(-1)
        r = max(-1.0, min(1.0, float(normalized_reward)))

        # Apply subtle preference decay so old stale habits fade slowly
        if self.decay < 1.0:
            self.A[strategy] = np.eye(FEATURE_DIM) + self.decay * (self.A[strategy] - np.eye(FEATURE_DIM))
            self.b[strategy] = self.decay * self.b[strategy]

        self.A[strategy] += self.learning_rate * np.outer(x, x)
        self.b[strategy] += self.learning_rate * (r * x)
        self.counts[strategy] = self.counts.get(strategy, 0) + 1
        self.reward_sums[strategy] = self.reward_sums.get(strategy, 0.0) + r
        self.last_updated = time.time()

        total = sum(self.counts.values())
        # Snapshot a new policy version every 10 updates for clean rollback
        new_ver = (total % 10 == 0)
        self._save_snapshot(note=f"Updated after {strategy} (r={r:+.2f})", new_version=new_ver)
        return {
            "updated": True,
            "version_id": self.version_id,
            "strategy": strategy,
            "count": self.counts[strategy],
            "mean_reward": round(self.reward_sums[strategy] / max(1, self.counts[strategy]), 4),
        }

    def overall_mean_reward(self) -> float:
        total_n = sum(self.counts.values())
        if total_n == 0:
            return 0.0
        return sum(self.reward_sums.values()) / total_n

    def list_versions(self, limit: int = 12) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT version_id, algorithm, metrics_json, is_active, note, created_at "
            "FROM policy_versions ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        for r in rows:
            r["is_active"] = bool(r["is_active"])
            try:
                r["metrics"] = json.loads(r["metrics_json"] or "{}")
            except Exception:
                r["metrics"] = {}
        return rows

    def rollback_to(self, version_id: str) -> bool:
        row = self.db.query_one(
            "SELECT * FROM policy_versions WHERE version_id = ?", (version_id,)
        )
        if row is None:
            return False
        self._deserialize(json.loads(row["state_json"]))
        self.version_id = version_id
        self.db.execute("UPDATE policy_versions SET is_active = 0")
        self.db.execute("UPDATE policy_versions SET is_active = 1 WHERE version_id = ?", (version_id,))
        return True

    def reset(self) -> str:
        self._fresh_state()
        return self._save_snapshot(note="Policy reset to cold-start defaults", new_version=True)

    def detect_regression(self, window: int = 8) -> dict[str, Any]:
        """Flag if recent rewards dropped sharply below historical mean."""
        rows = self.db.query_all(
            "SELECT normalized FROM rewards WHERE reversed = 0 "
            "ORDER BY created_at DESC LIMIT ?",
            (window * 2,),
        )
        if len(rows) < window * 2:
            return {"regressed": False, "reason": "insufficient_data"}
        recent = sum(float(r["normalized"]) for r in rows[:window]) / window
        prior = sum(float(r["normalized"]) for r in rows[window:]) / window
        return {
            "regressed": (prior - recent) > 0.35,
            "recent_mean": round(recent, 3),
            "prior_mean": round(prior, 3),
        }
