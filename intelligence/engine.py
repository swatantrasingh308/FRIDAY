"""
Unified Adaptive Intelligence & Reinforcement Learning facade for F.R.I.D.A.Y..

Ties together:
  - SQLite persistence (storage.database.IntelligenceDB)
  - Privacy & safety guardrails (PrivacyManager)
  - Multi-layer memory (Short-Term, Long-Term, Semantic, Episodic, Ranker)
  - Feedback-driven CorrectionEngine & response verification
  - Deduplicated RewardEngine (explicit + conservative implicit rewards)
  - LinUCB Contextual Bandit LearningPolicy with versioning & rollback
  - IntentClassifier, AutonomyGate (L1/L2/L3), ActionSelector
  - Dynamic PromptOptimizer & User ProfileManager
  - Asynchronous EvaluationEngine (100% real recorded statistics)
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from intelligence.context_extractor import build_context_summary
from intelligence.correction_engine import CorrectionEngine
from intelligence.decision_engine import ActionSelector, AutonomyGate, IntentClassifier
from intelligence.evaluator import EvaluationEngine
from intelligence.learning_policy import STRATEGIES, LinUCBPolicy, encode_context
from intelligence.memory_system import MemorySystem
from intelligence.neural_opt import QuantizedMLP
from intelligence.param_learner import ToolParameterLearner
from intelligence.predictor import TaskPredictor
from intelligence.privacy import PrivacyManager
from intelligence.profile_manager import ProfileManager
from intelligence.prompt_builder import PromptOptimizer
from intelligence.reward_engine import RewardEngine
from storage.database import IntelligenceDB


_DEFAULT_LEGACY_MEMORY = Path(__file__).resolve().parent.parent / "memory" / "long_term.json"


class AdaptiveIntelligence:
    """Thread-safe adaptive learning engine for a local F.R.I.D.A.Y. instance."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        user_id: str = "default",
        project_id: str = "global",
        migrate_legacy: bool = True,
        start_evaluator: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self.user_id = user_id
        self.project_id = project_id

        self.db = IntelligenceDB(db_path=db_path)
        self.privacy = PrivacyManager(self.db)
        self.memory = MemorySystem(self.db, self.privacy)
        self.corrections = CorrectionEngine(self.db, self.privacy)
        self.rewards = RewardEngine(self.db, self.privacy)
        self.policy = LinUCBPolicy(self.db, self.privacy)
        self.intents = IntentClassifier()
        self.autonomy = AutonomyGate(self.db)
        self.actions = ActionSelector(self.db, self.autonomy)
        self.prompts = PromptOptimizer(self.db, self.privacy)
        self.profiles = ProfileManager(self.db, self.privacy)
        self.evaluator = EvaluationEngine(self.db)
        self.param_learner = ToolParameterLearner(self.db)
        self.predictor = TaskPredictor(self.db)
        self.neural_scorer = self._load_neural_scorer()

        if migrate_legacy and _DEFAULT_LEGACY_MEMORY.is_file():
            try:
                self.memory.migrate_legacy_json(_DEFAULT_LEGACY_MEMORY, user_id=self.user_id)
            except Exception:
                pass
        try:
            self.memory.restore_session_thread(user_id=self.user_id)
        except Exception:
            pass

        if start_evaluator:
            self.evaluator.start_background(interval_sec=300.0)

    def _load_neural_scorer(self) -> QuantizedMLP:
        row = self.db.query_one("SELECT weights_blob FROM neural_weights WHERE model_key = 'strategy_mlp'")
        if row and row.get("weights_blob"):
            try:
                return QuantizedMLP.from_compressed(row["weights_blob"])
            except Exception:
                pass
        return QuantizedMLP(in_dim=12, hidden_dim=24, out_dim=len(STRATEGIES))

    def _save_neural_scorer(self) -> None:
        try:
            rep = self.neural_scorer.quantization_report()
            self.db.execute(
                "INSERT INTO neural_weights(model_key, weights_blob, quant_scale, metrics_json, updated_at) "
                "VALUES('strategy_mlp', ?, 1.0, ?, ?) "
                "ON CONFLICT(model_key) DO UPDATE SET weights_blob=excluded.weights_blob, "
                "metrics_json=excluded.metrics_json, updated_at=excluded.updated_at",
                (self.neural_scorer.serialize_compressed(), json.dumps(rep), time.time()),
            )
        except Exception:
            pass

    # ── Turn Preparation Pipeline ───────────────────────────────────────────

    def prepare_turn(
        self,
        user_text: str,
        user_id: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Run the full adaptive pre-turn pipeline quickly (local, <5ms typical)."""
        uid = user_id or self.user_id
        pid = project_id or self.project_id
        raw_text = str(user_text or "").strip()
        if not raw_text:
            return {"interaction_id": "", "intent": "general", "strategy": "concise", "prompt_addendum": ""}

        # 1. Intent + language + multi-step + explicit override + nuance + accent/emotion detection
        ic = self.intents.classify(raw_text)
        intent = ic["primary"]
        lang = ic["language"]
        nuance = ic.get("nuance", {})
        explicit_override = ic.get("explicit_style_override")
        ctx_extracted = build_context_summary(raw_text, extra_files=list(self.memory.short_term.recent_files))
        try:
            from core.audio_features import detect_accent, detect_voice_emotion
            accent_info = detect_accent(raw_text)
            emotion_info = detect_voice_emotion(text=raw_text)
        except Exception:
            accent_info, emotion_info = {}, {}

        # Passively extract standing preferences ("always use pdf", "prefer concise")
        learned_prefs = self.profiles.extract_preferences_from_text(raw_text, user_id=uid)

        # 2. Check if user is correcting the previous response
        corr_info = self.corrections.detect_correction(raw_text)
        if corr_info and not self.privacy.private_mode:
            prev_req = self.memory.short_term.last_user_message
            prev_out = self.memory.short_term.last_assistant_response
            status = "pending_clarification" if corr_info["ambiguous"] else "active"
            self.corrections.record_correction(
                original_request=prev_req,
                original_output=prev_out,
                user_feedback=raw_text,
                error_category=corr_info["error_category"],
                scope=corr_info["scope"],
                project_id=pid,
                user_id=uid,
                status=status,
            )
            self.profiles.record_correction_stat(corr_info["error_category"], user_id=uid)
            # If correction clearly expresses a lasting concise/detailed style, apply to profile + reward
            if corr_info["is_lasting"] and corr_info["error_category"] == "response_length":
                low = raw_text.casefold()
                if any(k in low for k in ("short", "brief", "concise", "direct", "chhota")):
                    self.profiles.update_inferred_style(
                        self.memory.short_term.last_intent or intent, "concise", user_id=uid
                    )
            if self.memory.short_term.last_interaction_id and self.privacy.can_learn():
                ev = "minor_formatting" if corr_info["error_category"] in ("formatting", "response_length") else "incorrect_fact"
                self.give_feedback(
                    ev, interaction_id=self.memory.short_term.last_interaction_id,
                    user_id=uid, source_key=f"auto_corr:{self.memory.short_term.last_interaction_id}:{corr_info['error_category']}"
                )

        # 3. Check conservative natural-language praise/rejection on prior turn
        chat_fb = self.rewards.detect_chat_feedback(raw_text)
        if chat_fb and self.memory.short_term.last_interaction_id and self.privacy.can_learn():
            self.give_feedback(
                chat_fb, interaction_id=self.memory.short_term.last_interaction_id,
                user_id=uid,
                source_key=f"chat_fb:{self.memory.short_term.last_interaction_id}:{chat_fb}",
            )

        # 4. Short-term reference resolution (follow-ups like "make it shorter")
        ref_ctx = self.memory.short_term.resolve_reference(raw_text)
        retrieval_query = raw_text
        if ref_ctx["is_followup"] and ref_ctx["active_objective"]:
            retrieval_query = f"{ref_ctx['active_objective']} {raw_text}"

        # 5. Relevant long-term/semantic memories & applicable corrections
        memories = self.memory.retrieve(retrieval_query, user_id=uid, project_id=pid, limit=6)
        applicable_corrs = self.corrections.get_applicable_corrections(
            retrieval_query, user_id=uid, project_id=pid, limit=4
        )
        profile = self.profiles.get_profile(uid)

        # 6. Build context vector and pick response strategy via LinUCB
        learned_style = profile.get("inferred", {}).get("communication_style", {}).get(intent, "")
        prefers_short = 1.0 if (explicit_override == "concise" or learned_style == "concise") else 0.0
        prefers_detail = 1.0 if (explicit_override == "detailed" or learned_style == "detailed") else 0.0
        ctx_vec = encode_context(
            intent=intent,
            query_text=raw_text,
            language=lang,
            prefers_short=prefers_short,
            prefers_detail=prefers_detail,
            has_correction=bool(applicable_corrs),
        )
        sel = self.policy.select_strategy(
            intent=intent,
            context_vec=ctx_vec,
            explicit_override=explicit_override,
            high_risk=(intent == "application_control"),
        )
        strategy = sel["strategy"]

        # 7. Dynamic adaptive prompt addendum
        prompt_info = self.prompts.build_adaptive_context(
            strategy=strategy,
            short_term_summary=self.memory.short_term.summary_text(max_turns=8),
            memories=memories,
            corrections=applicable_corrs,
            profile=profile,
            explicit_override=explicit_override,
            language=lang,
            nuance=nuance,
            context_summary=ctx_extracted.get("summary", ""),
            voice_emotion=emotion_info,
            accent_info=accent_info,
        )

        # 8. Persist interaction record (unless private mode)
        interaction_id = uuid.uuid4().hex[:14]
        self.memory.short_term.record_user(
            raw_text, interaction_id=interaction_id, intent=intent,
            entities=ctx_extracted.get("entities"),
        )
        if not self.privacy.private_mode:
            safe_txt = self.privacy.redact_secrets(raw_text)[:800]
            self.db.execute(
                "INSERT INTO interactions(interaction_id, user_id, project_id, user_text, "
                "intent, strategy, language, template_id, context_vec, private_flag, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
                (interaction_id, uid, pid, safe_txt, intent, strategy, lang,
                 prompt_info["template_id"], ctx_vec.astype(np.float32).tobytes(), time.time()),
            )
            self.profiles.record_task_observation(intent, lang, user_id=uid)

        return {
            "interaction_id": interaction_id,
            "intent": intent,
            "all_intents": ic["all"],
            "steps": ic["steps"],
            "language": lang,
            "nuance": nuance,
            "context_extracted": ctx_extracted,
            "learned_preferences": learned_prefs,
            "strategy": strategy,
            "strategy_reason": sel["reason"],
            "explicit_override": explicit_override,
            "correction_detected": corr_info,
            "reference_context": ref_ctx,
            "memories": memories,
            "corrections": applicable_corrs,
            "template_id": prompt_info["template_id"],
            "prompt_addendum": prompt_info["prompt_text"],
            "context_vec": ctx_vec,
        }

    # ── Response & Tool Outcome Recording ───────────────────────────────────

    def record_response(
        self,
        interaction_id: str,
        assistant_text: str,
        tool_results: list[dict[str, Any]] | None = None,
        latency_ms: float | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        uid = user_id or self.user_id
        strategy = self.memory.short_term.last_strategy
        user_req = self.memory.short_term.last_user_message
        if interaction_id:
            row = self.db.query_one(
                "SELECT strategy, user_text, intent FROM interactions WHERE interaction_id = ?",
                (interaction_id,),
            )
            if row:
                strategy = row["strategy"]
                user_req = row["user_text"]
        self.memory.short_term.record_assistant(assistant_text, interaction_id=interaction_id, strategy=strategy)

        corrs = self.corrections.get_applicable_corrections(user_req, user_id=uid, limit=4)
        verification = self.corrections.verify_response(
            assistant_text, user_req, tool_results=tool_results, applicable_corrections=corrs
        )

        if interaction_id and not self.privacy.private_mode:
            safe_out = self.privacy.redact_secrets(assistant_text)[:1500]
            tool_ok = None
            if tool_results:
                tool_ok = int(all(tr.get("ok", True) for tr in tool_results))
            self.db.execute(
                "UPDATE interactions SET assistant_text=?, tools_json=?, tool_ok=?, latency_ms=? "
                "WHERE interaction_id=?",
                (safe_out, json.dumps(tool_results or []), tool_ok, latency_ms, interaction_id),
            )
            try:
                self.memory.save_session_thread(user_id=uid)
            except Exception:
                pass
        return verification

    def record_tool_outcome(
        self,
        tool_name: str,
        result_text: str,
        intent: str = "",
        latency_ms: float = 0.0,
        user_id: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Verify tool output honestly and update action stats, param stats & episodic memory."""
        uid = user_id or self.user_id
        it = intent or self.memory.short_term.last_intent or "general"
        ver = self.actions.verify_tool_result(tool_name, result_text)

        if not self.privacy.private_mode:
            if not ver["pending_confirmation"]:
                self.actions.record_outcome(tool_name, it, ok=ver["ok"], latency_ms=latency_ms)
                if params:
                    self.param_learner.record(tool_name, it, params, ok=ver["ok"], latency_ms=latency_ms)
                self.memory.record_episode(
                    task_type=it,
                    summary=f"Tool {tool_name}",
                    status="succeeded" if ver["ok"] else "failed",
                    attempted=tool_name,
                    outcome=ver["summary"],
                    tools=[tool_name],
                    error_text="" if ver["ok"] else ver["summary"],
                    user_id=uid,
                    project_id=self.project_id,
                )
            iid = self.memory.short_term.last_interaction_id
            if iid and self.privacy.can_learn() and not ver["pending_confirmation"]:
                ev = "task_verified" if ver["ok"] else "incorrect_tool"
                self.give_feedback(
                    ev, interaction_id=iid, user_id=uid,
                    source_key=f"tool:{iid}:{tool_name}:{int(ver['ok'])}",
                )
        return ver

    def suggest_next_tasks(self, system_snapshot: dict[str, Any] | None = None, limit: int = 4) -> list[dict[str, Any]]:
        eps = self.memory.recent_episodes(user_id=self.user_id, limit=1)
        last_tool = eps[0]["attempted"] if eps else ""
        last_status = eps[0]["status"] if eps else ""
        return self.predictor.predict(
            last_intent=self.memory.short_term.last_intent,
            last_tool=last_tool,
            last_status=last_status,
            recent_files=list(self.memory.short_term.recent_files),
            system_snapshot=system_snapshot,
            user_id=self.user_id,
            limit=limit,
        )

    # ── Explicit & Implicit Feedback / Policy Learning ──────────────────────

    def give_feedback(
        self,
        event_name: str,
        interaction_id: str = "",
        user_id: str | None = None,
        source_key: str = "",
        custom_value: float | None = None,
        signal_type: str = "explicit",
        override_strategy: str = "",
    ) -> dict[str, Any]:
        """Apply a reward to the interaction's strategy and update LinUCB."""
        uid = user_id or self.user_id
        iid = interaction_id or self.memory.short_term.last_interaction_id
        if not iid:
            return {"recorded": False, "reason": "no_interaction"}
        if not self.privacy.can_learn():
            return {"recorded": False, "reason": "learning_disabled_or_private"}

        row = self.db.query_one(
            "SELECT * FROM interactions WHERE interaction_id = ?", (iid,)
        )
        if row is not None:
            strategy = override_strategy or row["strategy"]
            intent = row["intent"]
            tpl_id = row["template_id"]
            if row["context_vec"]:
                ctx_vec = np.frombuffer(row["context_vec"], dtype=np.float32).astype(np.float64)
            else:
                ctx_vec = encode_context(intent, row["user_text"], row["language"])
        else:
            strategy = override_strategy or self.memory.short_term.last_strategy
            intent = self.memory.short_term.last_intent
            tpl_id = self.prompts.active_template()["template_id"]
            ctx_vec = encode_context(intent, self.memory.short_term.last_user_message)

        rew = self.rewards.record_reward(
            interaction_id=iid,
            event_name=event_name,
            strategy=strategy,
            intent=intent,
            signal_type=signal_type,
            user_id=uid,
            custom_value=custom_value,
            source_key=source_key,
        )
        if not rew.get("recorded"):
            return rew

        pol_upd = self.policy.update(strategy, ctx_vec, rew["normalized"])
        if strategy in STRATEGIES:
            try:
                self.neural_scorer.train_step(ctx_vec, STRATEGIES.index(strategy), rew["normalized"])
                if self.neural_scorer._step % 5 == 0:
                    self._save_neural_scorer()
            except Exception:
                pass
        self.prompts.record_outcome(tpl_id, positive=(rew["raw_value"] > 0))
        if rew["raw_value"] >= 4.0:
            self.profiles.update_inferred_style(intent, strategy, user_id=uid)
        return {"reward": rew, "policy": pol_upd}

    # ── Prompt Block for System Session Connect ─────────────────────────────

    def system_prompt_block(self, user_id: str | None = None) -> str:
        """Compact adaptive intelligence block injected into Gemini Live setup."""
        uid = user_id or self.user_id
        prof = self.profiles.get_profile(uid)
        corrs = self.corrections.get_applicable_corrections("", user_id=uid, limit=4)
        lines: list[str] = ["[ADAPTIVE INTELLIGENCE & PREFERENCES]"]
        styles = prof.get("inferred", {}).get("communication_style", {})
        if styles:
            lines.append(
                "Learned styles by task (current explicit request always overrides): "
                + ", ".join(f"{k}={v}" for k, v in list(styles.items())[:6])
            )
        if corrs:
            lines.append("Active corrections to avoid repeating:")
            for c in corrs:
                fb = self.privacy.sanitize_untrusted(c["user_feedback"])[:140]
                lines.append(f"- [{c['error_category']}] {fb}")
        lines.append(
            "Autonomy level: "
            f"L{self.autonomy.level} — consequential actions always require explicit user confirmation."
        )
        if len(lines) <= 2:
            return ""
        return "\n".join(lines) + "\n"

    # ── Data Management, Export, Wipe, Dashboard Stats ──────────────────────

    def dashboard_stats(self, user_id: str | None = None) -> dict[str, Any]:
        uid = user_id or self.user_id
        rep = self.evaluator.compute_report(user_id=uid)
        rep["learned_preferences"] = self.profiles.count_learned_preferences(uid)
        rep["privacy"] = self.privacy.status_dict()
        rep["autonomy_level"] = self.autonomy.level
        rep["policy_versions"] = self.policy.list_versions(limit=8)
        rep["regression"] = self.policy.detect_regression()
        rep["neural_quantization"] = self.neural_scorer.quantization_report()
        return rep

    def consolidate_memories(
        self,
        *,
        user_id: str | None = None,
        max_age_days: float = 45.0,
        min_importance: float = 0.25,
    ) -> dict[str, Any]:
        """Idle-safe maintenance: expire stale low-importance unpinned/unconfirmed
        memories while strictly protecting pinned and confirmed facts."""
        uid = user_id or self.user_id
        cutoff = time.time() - max(1.0, float(max_age_days)) * 86400.0
        rows = self.db.query_all(
            "SELECT memory_id, pinned, confirmed, importance, last_accessed "
            "FROM memories WHERE user_id = ? AND superseded_by IS NULL",
            (uid,),
        )
        expired = 0
        kept = 0
        for r in rows:
            protected = bool(r.get("pinned")) or bool(r.get("confirmed"))
            stale = float(r.get("last_accessed") or 0.0) < cutoff
            low_imp = float(r.get("importance") or 0.5) < float(min_importance)
            if not protected and stale and low_imp:
                self.db.execute("DELETE FROM memories WHERE memory_id = ?", (r["memory_id"],))
                self.memory._invalidate_cache(r["memory_id"])
                expired += 1
            else:
                kept += 1
        return {"ok": True, "total_checked": len(rows), "expired": expired, "kept": kept}

    def unified_recall(
        self,
        query: str,
        *,
        user_id: str | None = None,
        limit: int = 6,
    ) -> dict[str, Any]:
        """Single merged retriever across semantic SQLite memories, legacy JSON,
        uploaded document knowledge chunks, and timestamped conversation archives."""
        uid = user_id or self.user_id
        q = str(query or "").strip()
        sources: dict[str, Any] = {
            "semantic": [],
            "legacy": "",
            "documents": [],
            "conversations": "",
        }
        try:
            sources["semantic"] = self.memory.retrieve(q, user_id=uid, limit=max(1, limit))
        except Exception:
            pass
        try:
            from memory.memory_manager import search_memory
            sources["legacy"] = search_memory(q, limit=max(1, limit))
        except Exception:
            pass
        try:
            from core.knowledge_store import get_knowledge_store
            sources["documents"] = get_knowledge_store().search(q, limit=min(4, max(1, limit)))
        except Exception:
            pass
        try:
            from core.conversation_archive import format_conversations_for_recall
            sources["conversations"] = format_conversations_for_recall(q, limit=3)
        except Exception:
            pass
        return {"ok": True, "query": q, "sources": sources}

    def summary_for_ui(self, user_id: str | None = None) -> dict[str, Any]:
        uid = user_id or self.user_id
        docs = []
        try:
            from core.knowledge_store import get_knowledge_store
            docs = get_knowledge_store().list_docs()
        except Exception:
            pass
        return {
            "ok": True,
            "stats": self.dashboard_stats(uid),
            "memory_count": len(self.memory.list_memories(uid, limit=500)),
            "knowledge_docs_count": len(docs),
            "knowledge_docs": docs[:20],
            "note": "Adaptive learning uses RAG knowledge chunks, semantic memory consolidation, feedback rewards, and LinUCB strategy adaptation (base LLM weights are not retrained locally).",
        }

    def export_user_data(self, user_id: str | None = None) -> dict[str, Any]:
        uid = user_id or self.user_id
        return {
            "exported_at": time.time(),
            "user_id": uid,
            "profile": self.profiles.get_profile(uid),
            "memories": self.memory.list_memories(uid, limit=1000),
            "corrections": self.db.query_all("SELECT * FROM corrections WHERE user_id = ?", (uid,)),
            "episodes": self.memory.recent_episodes(uid, limit=200),
            "rewards": self.db.query_all("SELECT * FROM rewards WHERE user_id = ?", (uid,)),
            "policy_versions": self.policy.list_versions(limit=20),
        }

    def clear_learning_history(self, user_id: str | None = None) -> None:
        uid = user_id or self.user_id
        for tbl in ("episodes", "corrections", "interactions", "rewards", "autonomy_audit"):
            self.db.clear_table(tbl, user_id=uid)
        self.memory.short_term.clear()

    def close(self) -> None:
        self.evaluator.stop()
        self.db.close()


_SINGLETON: AdaptiveIntelligence | None = None
_SINGLETON_LOCK = threading.Lock()


def get_intelligence() -> AdaptiveIntelligence:
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = AdaptiveIntelligence(migrate_legacy=True, start_evaluator=True)
        return _SINGLETON
