"""
Multi-layer intelligent memory architecture for F.R.I.D.A.Y.:
- ShortTermMemory: active conversation turns, objective, task chain, files,
  temporary instructions, pronoun/reference resolution, interrupted tasks.
- LongTermMemory: persistent SQLite store scoped by user_id & project_id with
  duplicate detection, consolidation, contradiction detection, correction
  history, expiration, pin protection, and full edit/delete.
- SemanticMemory: dense NumPy vector index backed by SQLite BLOBs with cosine
  similarity search and instant cache invalidation on delete/update.
- EpisodicMemory: records task attempts, actions taken, verified outcomes,
  failures, and user acceptances/rejections.
- MemoryRanker: configurable weighted ranking formula:
    Score = 0.35*Semantic + 0.25*Importance + 0.15*Recency
            + 0.15*Confidence + 0.10*UsageFrequency
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from core.compression import compress_json, decompress_json
from intelligence.embeddings import (
    EMBED_DIM, blob_to_vec, cosine_similarity, get_embedder, vec_to_blob,
)
from intelligence.neural_opt import batch_cosine_topk
from intelligence.privacy import PrivacyManager
from storage.database import IntelligenceDB


MEMORY_CATEGORIES = {
    "identity", "preferences", "communication_style", "languages",
    "professional", "company", "applications", "projects",
    "recurring_tasks", "document_formats", "corrections", "workflows",
    "personal", "relationships", "wishes", "notes",
}


class MemoryRecord(BaseModel):
    memory_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:16])
    user_id: str = "default"
    project_id: str = "global"
    category: str = "notes"
    memory_key: str = ""
    content: str
    source: str = "conversation"
    created_at: float = Field(default_factory=time.time)
    last_accessed: float = Field(default_factory=time.time)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    relevance_hint: float = Field(default=0.5, ge=0.0, le=1.0)
    usage_count: int = 0
    expires_at: float | None = None
    confirmed: bool = False
    pinned: bool = False
    superseded_by: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)


class MemoryRanker:
    """Configurable weighted memory scoring (normalized to [0, 1])."""

    def __init__(self, weights: dict[str, float] | None = None) -> None:
        self.weights = weights or {
            "semantic": 0.35,
            "importance": 0.25,
            "recency": 0.15,
            "confidence": 0.15,
            "usage": 0.10,
        }

    def score(self, semantic_sim: float, importance: float,
              last_accessed: float, confidence: float, usage_count: int,
              now: float | None = None) -> float:
        now = now or time.time()
        sem = max(0.0, min(1.0, float(semantic_sim)))
        imp = max(0.0, min(1.0, float(importance)))
        conf = max(0.0, min(1.0, float(confidence)))
        age_days = max(0.0, (now - float(last_accessed)) / 86400.0)
        rec = math.exp(-age_days / 30.0)  # smooth 30-day half-life decay
        use = min(1.0, math.log1p(max(0, int(usage_count))) / math.log1p(25))
        w = self.weights
        return (
            w["semantic"] * sem
            + w["importance"] * imp
            + w["recency"] * rec
            + w["confidence"] * conf
            + w["usage"] * use
        )


# ── Short-Term Working Memory ────────────────────────────────────────────────

_FOLLOWUP_RE = re.compile(
    r"(?i)\b(it|that|this|those|them|previous\s+one|same\s+(?:format|one|thing)|"
    r"make\s+it|convert\s+it|shorter|longer|add\s+(?:our|the|more)|change\s+(?:it|the)|"
    r"usko|isko|usse|isse|wahi|purana|kal\s+wali|pehle\s+wala|dobara)\b"
)


@dataclass
class TaskFrame:
    task_id: str
    objective: str
    steps: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    status: str = "active"  # 'active' | 'interrupted' | 'completed'
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class ShortTermMemory:
    """In-session context window holding active task, files, and references."""

    def __init__(self, max_turns: int = 24) -> None:
        self._lock = threading.RLock()
        self.turns: deque[dict[str, Any]] = deque(maxlen=max_turns)
        self.recent_files: deque[str] = deque(maxlen=10)
        self.temp_instructions: list[str] = []
        self.entities: dict[str, list[str]] = {
            "files": [], "apps": [], "projects": [], "urls": [], "people": [],
        }
        self.active_task: TaskFrame | None = None
        self.interrupted_tasks: deque[TaskFrame] = deque(maxlen=5)
        self.last_assistant_response: str = ""
        self.last_user_message: str = ""
        self.last_interaction_id: str = ""
        self.last_strategy: str = "concise"
        self.last_intent: str = "general"

    def update_entities(self, extracted: dict[str, Any] | None) -> None:
        if not extracted:
            return
        with self._lock:
            for src_key, dst_key in (("paths", "files"), ("apps", "apps"), ("urls", "urls")):
                for val in extracted.get(src_key, []) or []:
                    v = str(val).strip()
                    if v:
                        lst = self.entities.setdefault(dst_key, [])
                        if v in lst:
                            lst.remove(v)
                        lst.insert(0, v)
                        del lst[8:]
            for f in self.entities.get("files", [])[:3]:
                self.add_file(f)

    def record_user(self, text: str, interaction_id: str = "",
                    intent: str = "general", entities: dict[str, Any] | None = None) -> None:
        with self._lock:
            now = time.time()
            self.turns.append({"role": "user", "text": text, "ts": now,
                               "interaction_id": interaction_id, "intent": intent})
            self.last_user_message = text
            self.last_intent = intent
            if interaction_id:
                self.last_interaction_id = interaction_id
            if entities:
                self.update_entities(entities)

            if self._is_followup(text) and self.active_task is not None:
                self.active_task.steps.append(text)
                self.active_task.updated_at = now
            elif intent in ("document_creation", "email_drafting", "coding",
                            "multi_step", "file_management", "web_research",
                            "troubleshooting"):
                if self.active_task is not None and self.active_task.status == "active":
                    # Park unfinished task if switching away
                    self.active_task.status = "interrupted"
                    self.interrupted_tasks.appendleft(self.active_task)
                self.active_task = TaskFrame(
                    task_id=uuid.uuid4().hex[:10],
                    objective=text,
                    steps=[text],
                )

    def record_assistant(self, text: str, interaction_id: str = "",
                         strategy: str = "concise") -> None:
        with self._lock:
            self.turns.append({"role": "assistant", "text": text,
                               "ts": time.time(), "interaction_id": interaction_id,
                               "strategy": strategy})
            self.last_assistant_response = text
            self.last_strategy = strategy

    def add_file(self, path: str) -> None:
        if not path:
            return
        with self._lock:
            if path in self.recent_files:
                self.recent_files.remove(path)
            self.recent_files.appendleft(path)
            if self.active_task is not None:
                if path not in self.active_task.artifacts:
                    self.active_task.artifacts.append(path)

    def add_temp_instruction(self, text: str) -> None:
        with self._lock:
            t = text.strip()
            if t and t not in self.temp_instructions:
                self.temp_instructions.append(t)
                if len(self.temp_instructions) > 8:
                    self.temp_instructions.pop(0)

    def mark_task_interrupted(self) -> None:
        with self._lock:
            if self.active_task is not None and self.active_task.status == "active":
                self.active_task.status = "interrupted"
                self.interrupted_tasks.appendleft(self.active_task)
                self.active_task = None

    def mark_task_completed(self) -> None:
        with self._lock:
            if self.active_task is not None:
                self.active_task.status = "completed"
                self.active_task = None

    def resolve_reference(self, text: str) -> dict[str, Any]:
        """Resolve follow-up references ('it', 'that', 'usko', 'previous one')
        against the active task, recent files, and last turn."""
        with self._lock:
            is_follow = self._is_followup(text)
            ctx: dict[str, Any] = {
                "is_followup": is_follow,
                "active_objective": self.active_task.objective if self.active_task else "",
                "active_steps": list(self.active_task.steps) if self.active_task else [],
                "recent_files": list(self.recent_files)[:3],
                "recent_apps": list(self.entities.get("apps", []))[:3],
                "recent_urls": list(self._urls_snapshot()),
                "last_response_excerpt": self.last_assistant_response[:240],
                "temp_instructions": list(self.temp_instructions),
                "interrupted_task": (
                    self.interrupted_tasks[0].objective if self.interrupted_tasks else ""
                ),
            }
            return ctx

    def _urls_snapshot(self) -> list[str]:
        return list(self.entities.get("urls", []))[:3]

    def summary_text(self, max_turns: int = 8) -> str:
        with self._lock:
            lines: list[str] = []
            if self.active_task is not None:
                lines.append(f"Active task: {self.active_task.objective}")
                if len(self.active_task.steps) > 1:
                    lines.append("Follow-up steps: " + " -> ".join(self.active_task.steps[-4:]))
            if self.recent_files:
                lines.append("Recent files: " + ", ".join(Path(f).name for f in list(self.recent_files)[:4]))
            if self.entities.get("apps"):
                lines.append("Recent apps: " + ", ".join(self.entities["apps"][:4]))
            if self.temp_instructions:
                lines.append("Session instructions: " + "; ".join(self.temp_instructions[-3:]))
            if self.turns:
                tail = list(self.turns)[-max_turns:]
                for t in tail:
                    who = "User" if t["role"] == "user" else "Assistant"
                    lines.append(f"{who}: {t['text'][:180]}")
            return "\n".join(lines)

    @staticmethod
    def _is_followup(text: str) -> bool:
        return bool(_FOLLOWUP_RE.search(text or ""))

    def clear(self) -> None:
        with self._lock:
            self.turns.clear()
            self.recent_files.clear()
            self.temp_instructions.clear()
            self.entities = {"files": [], "apps": [], "projects": [], "urls": [], "people": []}
            self.active_task = None
            self.interrupted_tasks.clear()
            self.last_assistant_response = ""
            self.last_user_message = ""


# ── Unified Persistent Memory System (Long-Term + Semantic + Episodic) ───────

class MemorySystem:
    """Multi-layer memory manager backed by SQLite + local NumPy vector search."""

    def __init__(self, db: IntelligenceDB, privacy: PrivacyManager,
                 ranker: MemoryRanker | None = None) -> None:
        self.db = db
        self.privacy = privacy
        self.ranker = ranker or MemoryRanker()
        self.embedder = get_embedder()
        self.short_term = ShortTermMemory()
        self._vec_lock = threading.RLock()
        self._vec_cache: dict[str, tuple[str, str, np.ndarray]] = {}
        self._load_vector_cache()

    def _load_vector_cache(self) -> None:
        with self._vec_lock:
            self._vec_cache.clear()
            rows = self.db.query_all(
                "SELECT memory_id, user_id, project_id, vector_blob FROM memory_vectors"
            )
            for r in rows:
                self._vec_cache[r["memory_id"]] = (
                    r["user_id"], r["project_id"], blob_to_vec(r["vector_blob"], EMBED_DIM)
                )

    def _invalidate_cache(self, memory_id: str | None = None) -> None:
        with self._vec_lock:
            if memory_id is None:
                self._vec_cache.clear()
            else:
                self._vec_cache.pop(memory_id, None)

    # ── Add / Deduplicate / Consolidate / Contradiction Handling ────────────

    def save_memory(
        self,
        content: str,
        category: str = "notes",
        memory_key: str = "",
        user_id: str = "default",
        project_id: str = "global",
        importance: float = 0.6,
        confidence: float = 0.8,
        source: str = "conversation",
        confirmed: bool = False,
        pinned: bool = False,
        ttl_days: float | None = None,
        explicit_user_request: bool = False,
    ) -> dict[str, Any]:
        """Persist a memory with privacy gating, duplicate detection,
        contradiction handling, and vector indexing."""
        allowed, reason = self.privacy.can_persist_memory(
            content, explicit_user_request=explicit_user_request
        )
        if not allowed:
            return {"saved": False, "reason": reason}

        clean_content = self.privacy.sanitize_untrusted(content).strip()
        if not clean_content:
            return {"saved": False, "reason": "empty_content"}

        cat = category.strip().lower() if category else "notes"
        if cat not in MEMORY_CATEGORIES:
            cat = "notes"
        now = time.time()
        expires_at = (now + ttl_days * 86400.0) if (ttl_days and not pinned) else None
        vec = self.embedder.embed(f"{cat} {memory_key} {clean_content}")

        # 1. Key-based contradiction / update detection (same user, project, cat, key)
        if memory_key:
            existing = self.db.query_one(
                "SELECT * FROM memories WHERE user_id = ? AND project_id = ? "
                "AND category = ? AND memory_key = ? AND superseded_by IS NULL",
                (user_id, project_id, cat, memory_key),
            )
            if existing is not None:
                if existing["content"].strip().casefold() == clean_content.casefold():
                    # Duplicate — bump usage & confirm if explicit
                    new_conf = min(1.0, max(existing["confidence"], confidence) + 0.05)
                    self.db.execute(
                        "UPDATE memories SET last_accessed=?, usage_count=usage_count+1, "
                        "confidence=?, confirmed=MAX(confirmed, ?), pinned=MAX(pinned, ?) "
                        "WHERE memory_id=?",
                        (now, new_conf, int(confirmed), int(pinned), existing["memory_id"]),
                    )
                    return {"saved": True, "action": "deduplicated", "memory_id": existing["memory_id"]}
                # Contradiction / correction — keep history & update content cleanly
                hist = json.loads(existing["history_json"] or "[]")
                hist.append({
                    "previous_content": existing["content"],
                    "replaced_at": now,
                    "source": source,
                })
                hist = hist[-12:]
                self.db.execute(
                    "UPDATE memories SET content=?, last_accessed=?, importance=?, "
                    "confidence=?, confirmed=MAX(confirmed, ?), pinned=MAX(pinned, ?), "
                    "history_json=?, source=? WHERE memory_id=?",
                    (clean_content, now, max(existing["importance"], importance),
                     max(confidence, 0.85 if confirmed else confidence),
                     int(confirmed), int(pinned), json.dumps(hist), source,
                     existing["memory_id"]),
                )
                self._upsert_vector(existing["memory_id"], user_id, project_id, vec, now)
                return {
                    "saved": True, "action": "updated_contradiction",
                    "memory_id": existing["memory_id"],
                    "previous_content": existing["content"],
                }

        # 2. Semantic duplicate detection (near-identical text under same user+project+cat)
        candidates = self.db.query_all(
            "SELECT m.memory_id, m.content, m.importance, m.confidence, v.vector_blob "
            "FROM memories m JOIN memory_vectors v ON m.memory_id = v.memory_id "
            "WHERE m.user_id=? AND m.project_id=? AND m.category=? AND m.superseded_by IS NULL",
            (user_id, project_id, cat),
        )
        for c in candidates:
            sim = cosine_similarity(vec, blob_to_vec(c["vector_blob"], EMBED_DIM))
            if sim >= 0.93:
                self.db.execute(
                    "UPDATE memories SET last_accessed=?, usage_count=usage_count+1, "
                    "importance=MAX(importance, ?), confirmed=MAX(confirmed, ?) WHERE memory_id=?",
                    (now, importance, int(confirmed), c["memory_id"]),
                )
                return {"saved": True, "action": "consolidated", "memory_id": c["memory_id"]}

        # 3. Insert fresh memory record + vector
        rec = MemoryRecord(
            user_id=user_id,
            project_id=project_id,
            category=cat,
            memory_key=memory_key.strip(),
            content=clean_content,
            source=source,
            created_at=now,
            last_accessed=now,
            importance=importance,
            confidence=confidence,
            expires_at=expires_at,
            confirmed=confirmed,
            pinned=pinned,
        )
        self.db.execute(
            "INSERT INTO memories(memory_id, user_id, project_id, category, memory_key, "
            "content, source, created_at, last_accessed, importance, confidence, "
            "relevance_hint, usage_count, expires_at, confirmed, pinned, superseded_by, history_json) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (rec.memory_id, rec.user_id, rec.project_id, rec.category, rec.memory_key,
             rec.content, rec.source, rec.created_at, rec.last_accessed, rec.importance,
             rec.confidence, rec.relevance_hint, rec.usage_count, rec.expires_at,
             int(rec.confirmed), int(rec.pinned), None, "[]"),
        )
        self._upsert_vector(rec.memory_id, user_id, project_id, vec, now)
        return {"saved": True, "action": "created", "memory_id": rec.memory_id}

    def _upsert_vector(self, memory_id: str, user_id: str, project_id: str,
                       vec: np.ndarray, now: float) -> None:
        self.db.execute(
            "INSERT INTO memory_vectors(memory_id, user_id, project_id, dim, vector_blob, "
            "model_name, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(memory_id) DO UPDATE SET vector_blob=excluded.vector_blob, "
            "project_id=excluded.project_id, updated_at=excluded.updated_at",
            (memory_id, user_id, project_id, EMBED_DIM, vec_to_blob(vec),
             self.embedder.model_name, now),
        )
        with self._vec_lock:
            self._vec_cache[memory_id] = (user_id, project_id, vec)

    # ── Semantic + Ranked Retrieval ─────────────────────────────────────────

    def retrieve(self, query: str, user_id: str = "default",
                 project_id: str = "global", categories: list[str] | None = None,
                 limit: int = 8, min_score: float = 0.16) -> list[dict[str, Any]]:
        """Retrieve memories strictly isolated to `user_id` (plus global/project
        scope), ranked by the weighted Memory Score formula."""
        now = time.time()
        q_vec = self.embedder.embed(query)
        q_norm = float(np.linalg.norm(q_vec))

        if project_id == "global":
            rows = self.db.query_all(
                "SELECT * FROM memories WHERE user_id = ? AND superseded_by IS NULL "
                "AND (expires_at IS NULL OR expires_at > ?)",
                (user_id, now),
            )
        else:
            rows = self.db.query_all(
                "SELECT * FROM memories WHERE user_id = ? AND project_id IN ('global', ?) "
                "AND superseded_by IS NULL AND (expires_at IS NULL OR expires_at > ?)",
                (user_id, project_id, now),
            )

        if not rows:
            return []

        cat_set = {c.lower() for c in categories} if categories else None
        q_words = set(re.findall(r"[a-z0-9]{3,}", (query or "").casefold()))

        scored: list[dict[str, Any]] = []
        with self._vec_lock:
            for r in rows:
                if cat_set and r["category"].lower() not in cat_set:
                    continue
                entry = self._vec_cache.get(r["memory_id"])
                if entry is not None and q_norm > 1e-8:
                    sim = max(0.0, cosine_similarity(q_vec, entry[2]))
                else:
                    sim = 0.0
                # Light lexical boost for exact proper-noun matches (e.g. "Kalesh")
                hay = f"{r['memory_key']} {r['content']}".casefold()
                if q_words:
                    hits = sum(1 for w in q_words if w in hay)
                    if hits:
                        sim = min(1.0, sim + 0.25 * (hits / len(q_words)))
                total = self.ranker.score(
                    semantic_sim=sim,
                    importance=r["importance"],
                    last_accessed=r["last_accessed"],
                    confidence=r["confidence"],
                    usage_count=r["usage_count"],
                    now=now,
                )
                if total >= min_score or (sim >= 0.25):
                    item = dict(r)
                    item["semantic_score"] = round(sim, 4)
                    item["score"] = round(total, 4)
                    item["confirmed"] = bool(r["confirmed"])
                    item["pinned"] = bool(r["pinned"])
                    scored.append(item)

        scored.sort(key=lambda x: x["score"], reverse=True)
        top = scored[:max(1, limit)]

        # Update access metadata only when not in private mode
        if top and not self.privacy.private_mode:
            for it in top:
                self.db.execute(
                    "UPDATE memories SET last_accessed=?, usage_count=usage_count+1 WHERE memory_id=?",
                    (now, it["memory_id"]),
                )
        return top

    # ── Edit / Delete / Forget (purges DB + vector + cache) ─────────────────

    def edit_memory(self, memory_id: str, new_content: str,
                    importance: float | None = None,
                    pinned: bool | None = None,
                    user_id: str = "default") -> bool:
        row = self.db.query_one(
            "SELECT * FROM memories WHERE memory_id = ? AND user_id = ?",
            (memory_id, user_id),
        )
        if row is None:
            return False
        secret = self.privacy.detect_secret(new_content)
        if secret:
            return False
        clean = self.privacy.sanitize_untrusted(new_content).strip()
        if not clean:
            return False
        now = time.time()
        hist = json.loads(row["history_json"] or "[]")
        hist.append({"previous_content": row["content"], "replaced_at": now, "source": "user_edit"})
        imp = row["importance"] if importance is None else max(0.0, min(1.0, float(importance)))
        pin = row["pinned"] if pinned is None else int(bool(pinned))
        self.db.execute(
            "UPDATE memories SET content=?, importance=?, pinned=?, confirmed=1, "
            "last_accessed=?, history_json=? WHERE memory_id=?",
            (clean, imp, pin, now, json.dumps(hist[-12:]), memory_id),
        )
        vec = self.embedder.embed(f"{row['category']} {row['memory_key']} {clean}")
        self._upsert_vector(memory_id, user_id, row["project_id"], vec, now)
        return True

    def delete_memory(self, memory_id: str, user_id: str | None = None) -> bool:
        if user_id:
            row = self.db.query_one(
                "SELECT memory_id FROM memories WHERE memory_id = ? AND user_id = ?",
                (memory_id, user_id),
            )
            if row is None:
                return False
        self.db.execute("DELETE FROM memory_vectors WHERE memory_id = ?", (memory_id,))
        cur = self.db.execute("DELETE FROM memories WHERE memory_id = ?", (memory_id,))
        self._invalidate_cache(memory_id)
        return cur.rowcount > 0

    def forget_matching(self, query: str, user_id: str = "default") -> int:
        matches = self.retrieve(query, user_id=user_id, limit=5, min_score=0.35)
        count = 0
        for m in matches:
            if m.get("semantic_score", 0.0) >= 0.40 or query.casefold() in m["content"].casefold():
                if self.delete_memory(m["memory_id"], user_id=user_id):
                    count += 1
        return count

    def list_memories(self, user_id: str = "default", limit: int = 150) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT * FROM memories WHERE user_id = ? AND superseded_by IS NULL "
            "ORDER BY pinned DESC, last_accessed DESC LIMIT ?",
            (user_id, limit),
        )
        for r in rows:
            r["confirmed"] = bool(r["confirmed"])
            r["pinned"] = bool(r["pinned"])
        return rows

    def count_memories(self, user_id: str = "default") -> int:
        row = self.db.query_one(
            "SELECT COUNT(*) AS n FROM memories WHERE user_id = ? AND superseded_by IS NULL",
            (user_id,),
        )
        return int(row["n"]) if row else 0

    # ── Episodic Memory (verified outcomes) ─────────────────────────────────

    def record_episode(self, task_type: str, summary: str, status: str,
                       attempted: str = "", outcome: str = "",
                       tools: list[str] | None = None,
                       error_text: str = "", user_id: str = "default",
                       project_id: str = "global") -> str | None:
        if self.privacy.private_mode:
            return None
        ep_id = uuid.uuid4().hex[:14]
        safe_outcome = self.privacy.redact_secrets(outcome)[:500]
        safe_err = self.privacy.redact_secrets(error_text)[:400]
        self.db.execute(
            "INSERT INTO episodes(episode_id, user_id, project_id, task_type, summary, "
            "attempted, outcome, status, tools_json, error_text, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ep_id, user_id, project_id, task_type, summary[:300], attempted[:300],
             safe_outcome, status, json.dumps(tools or []), safe_err, time.time()),
        )
        return ep_id

    def recent_episodes(self, user_id: str = "default", task_type: str | None = None,
                        limit: int = 8) -> list[dict[str, Any]]:
        if task_type:
            return self.db.query_all(
                "SELECT * FROM episodes WHERE user_id = ? AND task_type = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (user_id, task_type, limit),
            )
        return self.db.query_all(
            "SELECT * FROM episodes WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )

    # ── One-time idempotent migration from legacy memory/long_term.json ─────

    def migrate_legacy_json(self, json_path: Path, user_id: str = "default") -> int:
        if not json_path.is_file():
            return 0
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            return 0
        if not isinstance(data, dict):
            return 0
        imported = 0
        for cat, items in data.items():
            if not isinstance(items, dict):
                continue
            for key, entry in items.items():
                val = entry.get("value", "") if isinstance(entry, dict) else str(entry or "")
                val = str(val).strip()
                if not val:
                    continue
                res = self.save_memory(
                    content=f"{key.replace('_', ' ')}: {val}",
                    category=cat if cat in MEMORY_CATEGORIES else "notes",
                    memory_key=key,
                    user_id=user_id,
                    importance=0.8 if cat == "identity" else 0.65,
                    confidence=0.85,
                    source="legacy_migration",
                    confirmed=(cat == "identity"),
                    pinned=(cat == "identity"),
                )
                if res.get("saved") and res.get("action") == "created":
                    imported += 1
        if imported:
            return imported
        return imported

    # ── Multi-Turn Compressed Thread Persistence ────────────────────────────

    def save_session_thread(self, thread_id: str = "active", user_id: str = "default") -> bool:
        if self.privacy.private_mode:
            return False
        turns = [
            {
                "role": t["role"],
                "text": self.privacy.redact_secrets(str(t["text"]))[:400],
                "intent": t.get("intent", ""),
                "ts": t.get("ts", 0.0),
            }
            for t in list(self.short_term.turns)
        ]
        blob = compress_json(turns, level=6)
        obj = self.short_term.active_task.objective if self.short_term.active_task else ""
        ents = json.dumps(self.short_term.entities, ensure_ascii=False)
        summary = self.short_term.summary_text(max_turns=6)[:1000]
        self.db.execute(
            "INSERT INTO session_threads(thread_id, user_id, summary, entities_json, "
            "active_objective, compressed_turns_blob, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(thread_id) DO UPDATE SET summary=excluded.summary, "
            "entities_json=excluded.entities_json, active_objective=excluded.active_objective, "
            "compressed_turns_blob=excluded.compressed_turns_blob, updated_at=excluded.updated_at",
            (thread_id, user_id, summary, ents, obj, blob, time.time()),
        )
        return True

    def restore_session_thread(self, thread_id: str = "active", user_id: str = "default") -> int:
        row = self.db.query_one(
            "SELECT * FROM session_threads WHERE thread_id = ? AND user_id = ?",
            (thread_id, user_id),
        )
        if row is None:
            return 0
        turns = decompress_json(row.get("compressed_turns_blob") or b"", default=[]) or []
        with self.short_term._lock:
            if not self.short_term.turns and isinstance(turns, list):
                for t in turns[-16:]:
                    if isinstance(t, dict) and t.get("text"):
                        self.short_term.turns.append(t)
                        role = t.get("role")
                        if role == "user":
                            self.short_term.last_user_message = str(t["text"])
                            if t.get("intent"):
                                self.short_term.last_intent = str(t["intent"])
                        elif role == "assistant":
                            self.short_term.last_assistant_response = str(t["text"])
            try:
                ents = json.loads(row.get("entities_json") or "{}")
                if isinstance(ents, dict):
                    for k, lst in ents.items():
                        if isinstance(lst, list):
                            self.short_term.entities[k] = list(lst)[:8]
            except Exception:
                pass
            obj = (row.get("active_objective") or "").strip()
            if obj and self.short_term.active_task is None:
                self.short_term.active_task = TaskFrame(
                    task_id=uuid.uuid4().hex[:10], objective=obj, steps=[obj],
                )
        return len(turns)
