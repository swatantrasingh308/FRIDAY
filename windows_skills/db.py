"""
Additive, reversible SQLite schema extension for Windows 11 desktop skills.
Shares `storage/friday_intelligence.db` via IntelligenceDB so backups/exports
stay unified, and provides `rollback_migration()` to cleanly drop only the
tables added by this module without touching existing memories or learning data.
"""

from __future__ import annotations

from storage.database import IntelligenceDB


_WS_TABLES = (
    "ws_app_catalog",
    "ws_workflows",
    "ws_workflow_runs",
    "ws_env_changes",
    "ws_settings_changes",
    "ws_project_profiles",
    "ws_skill_events",
)

_WS_SCHEMA = """
CREATE TABLE IF NOT EXISTS ws_app_catalog (
    app_id               TEXT PRIMARY KEY,
    display_name         TEXT NOT NULL,
    aliases_json         TEXT NOT NULL DEFAULT '[]',
    publisher            TEXT NOT NULL DEFAULT '',
    executable           TEXT NOT NULL DEFAULT '',
    install_dir          TEXT NOT NULL DEFAULT '',
    version              TEXT NOT NULL DEFAULT '',
    architecture         TEXT NOT NULL DEFAULT '',
    discovery_source     TEXT NOT NULL DEFAULT '',
    is_packaged          INTEGER NOT NULL DEFAULT 0,
    is_portable          INTEGER NOT NULL DEFAULT 0,
    supported_actions    TEXT NOT NULL DEFAULT '{}',
    required_permissions TEXT NOT NULL DEFAULT '[]',
    last_verified_at     REAL NOT NULL DEFAULT 0,
    updated_at           REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_workflows (
    workflow_id           TEXT PRIMARY KEY,
    name                  TEXT NOT NULL,
    triggers_json         TEXT NOT NULL DEFAULT '[]',
    app_id                TEXT NOT NULL DEFAULT '',
    app_name              TEXT NOT NULL DEFAULT '',
    app_version           TEXT NOT NULL DEFAULT '',
    locale                TEXT NOT NULL DEFAULT 'en-US',
    project_scope         TEXT NOT NULL DEFAULT 'global',
    variables_json        TEXT NOT NULL DEFAULT '{}',
    steps_json            TEXT NOT NULL DEFAULT '[]',
    side_effects_json     TEXT NOT NULL DEFAULT '[]',
    success_criteria      TEXT NOT NULL DEFAULT '',
    verification_json     TEXT NOT NULL DEFAULT '{}',
    failure_history_json  TEXT NOT NULL DEFAULT '[]',
    state                 TEXT NOT NULL DEFAULT 'Needs teaching',
    reviewed              INTEGER NOT NULL DEFAULT 0,
    created_at            REAL NOT NULL,
    updated_at            REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_workflow_runs (
    run_id       TEXT PRIMARY KEY,
    workflow_id  TEXT NOT NULL,
    app_version  TEXT NOT NULL DEFAULT '',
    method       TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL,
    elapsed_ms   REAL NOT NULL DEFAULT 0,
    evidence     TEXT NOT NULL DEFAULT '{}',
    error_text   TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_env_changes (
    change_id    TEXT PRIMARY KEY,
    scope        TEXT NOT NULL,  -- 'user' | 'machine' | 'project' | 'simulated'
    var_name     TEXT NOT NULL,
    old_value    TEXT,
    old_type     TEXT NOT NULL DEFAULT 'REG_EXPAND_SZ',
    new_value    TEXT NOT NULL,
    added_dir    TEXT NOT NULL DEFAULT '',
    undone       INTEGER NOT NULL DEFAULT 0,
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_settings_changes (
    change_id    TEXT PRIMARY KEY,
    setting_id   TEXT NOT NULL,
    target       TEXT NOT NULL DEFAULT '',
    old_value    TEXT NOT NULL,
    new_value    TEXT NOT NULL,
    status       TEXT NOT NULL,
    undone       INTEGER NOT NULL DEFAULT 0,
    created_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_project_profiles (
    project_root   TEXT PRIMARY KEY,
    project_name   TEXT NOT NULL,
    stack          TEXT NOT NULL DEFAULT 'unknown',
    branch         TEXT NOT NULL DEFAULT '',
    preferred_ide  TEXT NOT NULL DEFAULT '',
    trusted        INTEGER NOT NULL DEFAULT 0,
    config_json    TEXT NOT NULL DEFAULT '{}',
    updated_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_skill_events (
    event_id    TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    target      TEXT NOT NULL DEFAULT '',
    summary     TEXT NOT NULL,
    status      TEXT NOT NULL,
    created_at  REAL NOT NULL
);
"""


def ensure_schema(db: IntelligenceDB) -> None:
    """Create Windows Skills tables idempotently without altering existing tables."""
    with db._lock:
        db._conn.executescript(_WS_SCHEMA)
        db._conn.commit()
    db.set_setting("ws_schema_version", "1.0.0")


def rollback_migration(db: IntelligenceDB) -> list[str]:
    """Reversibly drop ONLY Windows Skills extension tables."""
    dropped: list[str] = []
    with db._lock:
        for tbl in _WS_TABLES:
            db._conn.execute(f"DROP TABLE IF EXISTS {tbl}")
            dropped.append(tbl)
        db._conn.execute("DELETE FROM settings WHERE key = 'ws_schema_version'")
        db._conn.commit()
    return dropped
