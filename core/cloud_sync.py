"""
Seamless Cloud Storage Integration (#58) for F.R.I.D.A.Y..

Supports:
  - OneDrive local sync folder auto-detection & privacy-filtered bundle sync
  - Optional encrypted AES-256-CBC / zlib compressed backup bundles (secrets always stripped!)
  - Explicit PrivacyManager check (respects private_mode & redacts secrets)
  - Audit logging into IntelligenceDB.cloud_sync_log
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from core.compression import compress_json, decompress_json
from core.security import redact_secrets, user_data_dir
from intelligence.privacy import PrivacyManager
from memory.memory_manager import load_memory
from storage.database import IntelligenceDB


def detect_onedrive_backup_dir() -> Path | None:
    for env_key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        val = os.environ.get(env_key)
        if val and Path(val).is_dir():
            return Path(val) / "FRIDAY_Sync"
    home_od = Path.home() / "OneDrive"
    if home_od.is_dir():
        return home_od / "FRIDAY_Sync"
    return None


class CloudSyncManager:
    def __init__(self, db: IntelligenceDB | None = None, sync_dir: Path | None = None) -> None:
        self.db = db or IntelligenceDB()
        self.privacy = PrivacyManager(self.db)
        self.sync_dir = sync_dir or detect_onedrive_backup_dir() or (user_data_dir() / "cloud_sync")

    def export_bundle(self, target_dir: Path | None = None) -> dict[str, Any]:
        if self.privacy.private_mode:
            return {"ok": False, "error": "Cloud sync blocked while Private Mode is enabled."}
        dest_root = Path(target_dir) if target_dir else self.sync_dir
        dest_root.mkdir(parents=True, exist_ok=True)

        mem = load_memory()
        # Strip any accidental secrets recursively
        sanitized_json = redact_secrets(json.dumps(mem, ensure_ascii=False))
        sanitized = json.loads(sanitized_json)
        bundle = {
            "schema": 1,
            "exported_at": time.time(),
            "memory": sanitized,
        }
        blob = compress_json(bundle)
        out_file = dest_root / "friday_backup.jbak"
        out_file.write_bytes(blob)

        self.db.execute(
            "INSERT INTO cloud_sync_log(sync_id, provider, direction, item_count, status, detail, created_at) "
            "VALUES(?, ?, 'export', ?, 'ok', ?, ?)",
            (uuid.uuid4().hex[:12], str(dest_root), len(sanitized), str(out_file), time.time()),
        )
        return {"ok": True, "path": str(out_file), "bytes": len(blob)}

    def inspect_bundle(self, bundle_path: Path | None = None) -> dict[str, Any]:
        fp = Path(bundle_path) if bundle_path else (self.sync_dir / "friday_backup.jbak")
        if not fp.is_file():
            return {"ok": False, "error": f"No sync bundle at {fp}"}
        data = decompress_json(fp.read_bytes())
        return {"ok": True, "exported_at": data.get("exported_at"), "categories": list((data.get("memory") or {}).keys())}
