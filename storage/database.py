"""
Thread-safe SQLite storage backend for F.R.I.D.A.Y.'s Adaptive Intelligence system.

Uses WAL journal mode, foreign-key enforcement, and a process-local RLock so
background evaluation, audio/tool threads, and the Qt UI thread can safely
read/write concurrently without blocking or corrupting data.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any

from core.security import user_data_dir


def _default_db_path() -> Path:
    if getattr(sys, "frozen", False):
        up = user_data_dir() / "friday_intelligence.db"
        if not up.is_file():
            bundled = Path(__file__).resolve().parent / "friday_intelligence.db"
            if bundled.is_file():
                try:
                    up.parent.mkdir(parents=True, exist_ok=True)
                    up.write_bytes(bundled.read_bytes())
                except Exception:
                    pass
        return up
    return Path(__file__).resolve().parent / "friday_intelligence.db"


_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    memory_id      TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL DEFAULT 'default',
    project_id     TEXT NOT NULL DEFAULT 'global',
    category       TEXT NOT NULL,
    memory_key     TEXT NOT NULL DEFAULT '',
    content        TEXT NOT NULL,
    source         TEXT NOT NULL DEFAULT 'conversation',
    created_at     REAL NOT NULL,
    last_accessed  REAL NOT NULL,
    importance     REAL NOT NULL DEFAULT 0.5,
    confidence     REAL NOT NULL DEFAULT 0.7,
    relevance_hint REAL NOT NULL DEFAULT 0.5,
    usage_count    INTEGER NOT NULL DEFAULT 0,
    expires_at     REAL,
    confirmed      INTEGER NOT NULL DEFAULT 0,
    pinned         INTEGER NOT NULL DEFAULT 0,
    superseded_by  TEXT,
    history_json   TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_memories_user_proj ON memories(user_id, project_id);
CREATE INDEX IF NOT EXISTS idx_memories_cat ON memories(category);

CREATE TABLE IF NOT EXISTS memory_vectors (
    memory_id   TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL DEFAULT 'default',
    project_id  TEXT NOT NULL DEFAULT 'global',
    dim         INTEGER NOT NULL,
    vector_blob BLOB NOT NULL,
    model_name  TEXT NOT NULL,
    updated_at  REAL NOT NULL,
    FOREIGN KEY (memory_id) REFERENCES memories(memory_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS episodes (
    episode_id   TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL DEFAULT 'default',
    project_id   TEXT NOT NULL DEFAULT 'global',
    task_type    TEXT NOT NULL,
    summary      TEXT NOT NULL,
    attempted    TEXT NOT NULL DEFAULT '',
    outcome      TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL, -- 'succeeded' | 'failed' | 'rejected' | 'accepted'
    tools_json   TEXT NOT NULL DEFAULT '[]',
    error_text   TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_episodes_user ON episodes(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS corrections (
    correction_id    TEXT PRIMARY KEY,
    user_id          TEXT NOT NULL DEFAULT 'default',
    project_id       TEXT NOT NULL DEFAULT 'global',
    original_request TEXT NOT NULL,
    original_output  TEXT NOT NULL,
    user_feedback    TEXT NOT NULL,
    error_category   TEXT NOT NULL,
    root_cause       TEXT NOT NULL DEFAULT '',
    corrected_output TEXT NOT NULL DEFAULT '',
    scope            TEXT NOT NULL DEFAULT 'task', -- 'task' | 'project' | 'global'
    confidence       REAL NOT NULL DEFAULT 0.7,
    recurrence_count INTEGER NOT NULL DEFAULT 1,
    status           TEXT NOT NULL DEFAULT 'active', -- 'active' | 'resolved' | 'pending_clarification'
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_corr_user_cat ON corrections(user_id, error_category);

CREATE TABLE IF NOT EXISTS interactions (
    interaction_id  TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL DEFAULT 'default',
    project_id      TEXT NOT NULL DEFAULT 'global',
    user_text       TEXT NOT NULL,
    assistant_text  TEXT NOT NULL DEFAULT '',
    intent          TEXT NOT NULL DEFAULT 'general',
    strategy        TEXT NOT NULL DEFAULT 'concise',
    language        TEXT NOT NULL DEFAULT 'en',
    template_id     TEXT NOT NULL DEFAULT 'v1',
    context_vec     BLOB,
    tools_json      TEXT NOT NULL DEFAULT '[]',
    tool_ok         INTEGER,
    latency_ms      REAL,
    private_flag    INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_inter_user_ts ON interactions(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS rewards (
    reward_id       TEXT PRIMARY KEY,
    interaction_id  TEXT NOT NULL,
    user_id         TEXT NOT NULL DEFAULT 'default',
    signal_type     TEXT NOT NULL, -- 'explicit' | 'implicit'
    event_name      TEXT NOT NULL,
    raw_value       REAL NOT NULL,
    normalized      REAL NOT NULL,
    strategy        TEXT NOT NULL,
    intent          TEXT NOT NULL,
    source_key      TEXT NOT NULL UNIQUE, -- prevents duplicate reward updates
    reversed        INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rewards_inter ON rewards(interaction_id);

CREATE TABLE IF NOT EXISTS user_profiles (
    user_id       TEXT PRIMARY KEY,
    profile_json  TEXT NOT NULL DEFAULT '{}',
    updated_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS policy_versions (
    version_id    TEXT PRIMARY KEY,
    algorithm     TEXT NOT NULL,
    state_json    TEXT NOT NULL,
    metrics_json  TEXT NOT NULL DEFAULT '{}',
    is_active     INTEGER NOT NULL DEFAULT 0,
    note          TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_templates (
    template_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    template_text TEXT NOT NULL,
    metrics_json  TEXT NOT NULL DEFAULT '{}',
    is_active     INTEGER NOT NULL DEFAULT 0,
    created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS autonomy_audit (
    audit_id       TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL DEFAULT 'default',
    action_name    TEXT NOT NULL,
    risk_level     TEXT NOT NULL, -- 'low' | 'medium' | 'high'
    autonomy_level INTEGER NOT NULL,
    decision       TEXT NOT NULL, -- 'allow' | 'require_confirmation' | 'deny'
    reason         TEXT NOT NULL,
    created_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS action_stats (
    action_name    TEXT NOT NULL,
    intent         TEXT NOT NULL,
    attempts       INTEGER NOT NULL DEFAULT 0,
    successes      INTEGER NOT NULL DEFAULT 0,
    failures       INTEGER NOT NULL DEFAULT 0,
    avg_latency_ms REAL NOT NULL DEFAULT 0.0,
    updated_at     REAL NOT NULL,
    PRIMARY KEY (action_name, intent)
);

CREATE TABLE IF NOT EXISTS tool_param_stats (
    tool_name      TEXT NOT NULL,
    intent         TEXT NOT NULL DEFAULT 'general',
    param_name     TEXT NOT NULL,
    param_value    TEXT NOT NULL,
    attempts       INTEGER NOT NULL DEFAULT 0,
    successes      INTEGER NOT NULL DEFAULT 0,
    avg_latency_ms REAL NOT NULL DEFAULT 0.0,
    updated_at     REAL NOT NULL,
    PRIMARY KEY (tool_name, intent, param_name, param_value)
);

CREATE TABLE IF NOT EXISTS session_threads (
    thread_id             TEXT PRIMARY KEY,
    user_id               TEXT NOT NULL DEFAULT 'default',
    summary               TEXT NOT NULL DEFAULT '',
    entities_json         TEXT NOT NULL DEFAULT '{}',
    active_objective      TEXT NOT NULL DEFAULT '',
    compressed_turns_blob BLOB,
    updated_at            REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS contextual_reminders (
    reminder_id       TEXT PRIMARY KEY,
    user_id           TEXT NOT NULL DEFAULT 'default',
    title             TEXT NOT NULL DEFAULT '',
    message           TEXT NOT NULL,
    trigger_type      TEXT NOT NULL DEFAULT 'time',
    trigger_spec_json TEXT NOT NULL DEFAULT '{}',
    recurrence        TEXT NOT NULL DEFAULT 'none',
    due_at            REAL,
    status            TEXT NOT NULL DEFAULT 'pending',
    snoozed_until     REAL,
    created_at        REAL NOT NULL,
    fired_at          REAL
);

CREATE INDEX IF NOT EXISTS idx_ctx_rem_status ON contextual_reminders(status, due_at);

CREATE TABLE IF NOT EXISTS neural_weights (
    model_key    TEXT PRIMARY KEY,
    weights_blob BLOB NOT NULL,
    quant_scale  REAL NOT NULL DEFAULT 1.0,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    updated_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS interview_candidates (
    candidate_id           TEXT PRIMARY KEY,
    meeting_code           TEXT NOT NULL DEFAULT '',
    name                   TEXT NOT NULL,
    role                   TEXT NOT NULL DEFAULT '',
    scheduled_time         TEXT NOT NULL DEFAULT '',
    status                 TEXT NOT NULL DEFAULT 'waiting',
    queue_order            INTEGER NOT NULL DEFAULT 0,
    estimated_duration_min INTEGER NOT NULL DEFAULT 20,
    notes                  TEXT NOT NULL DEFAULT '',
    joined_at              REAL,
    greeted                INTEGER NOT NULL DEFAULT 0,
    updated_at             REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cand_meeting ON interview_candidates(meeting_code, queue_order);

CREATE TABLE IF NOT EXISTS interview_events (
    event_id     TEXT PRIMARY KEY,
    meeting_code TEXT NOT NULL DEFAULT '',
    speaker      TEXT NOT NULL DEFAULT '',
    event_type   TEXT NOT NULL DEFAULT 'utterance',
    content      TEXT NOT NULL,
    response     TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS cloud_sync_log (
    sync_id    TEXT PRIMARY KEY,
    provider   TEXT NOT NULL,
    direction  TEXT NOT NULL,
    item_count INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
"""


class IntelligenceDB:
    """Thread-safe wrapper around SQLite for all persistent learning data."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.path = Path(db_path) if db_path is not None else _default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = self._open_verified_conn()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def _open_verified_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.path),
            check_same_thread=False,
            timeout=15.0,
        )
        conn.row_factory = sqlite3.Row
        try:
            chk = conn.execute("PRAGMA quick_check").fetchone()
            if chk and str(chk[0]).lower() != "ok":
                raise sqlite3.DatabaseError(f"quick_check failed: {chk[0]}")
        except Exception as e:
            conn.close()
            corrupt = self.path.with_suffix(f".corrupt.{int(time.time())}.db")
            try:
                self.path.replace(corrupt)
                print(f"[Storage] 🛟 Corrupted DB moved to {corrupt.name}; recreating cleanly ({e}).")
            except Exception:
                pass
            conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=15.0)
            conn.row_factory = sqlite3.Row
        return conn

    def execute(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def executemany(self, sql: str, seq: list[tuple]) -> None:
        with self._lock:
            self._conn.executemany(sql, seq)
            self._conn.commit()

    def query_all(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def query_one(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )

    def clear_table(self, table: str, user_id: str | None = None) -> None:
        allowed = {
            "memories", "memory_vectors", "episodes", "corrections",
            "interactions", "rewards", "policy_versions", "autonomy_audit",
            "action_stats", "tool_param_stats", "session_threads",
            "contextual_reminders", "neural_weights",
            "interview_candidates", "interview_events", "cloud_sync_log",
        }
        if table not in allowed:
            raise ValueError(f"Unsupported table: {table}")
        if user_id and table not in ("policy_versions", "action_stats", "tool_param_stats", "neural_weights"):
            self.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        else:
            self.execute(f"DELETE FROM {table}")

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
