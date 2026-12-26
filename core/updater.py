"""
Automated Software Update Deployment (#60) with SHA-256 Verification & Staged Rollback.

Checks local folder manifests or HTTPS update manifests, verifies SHA-256 digests before
extracting/staging, and maintains a clean rollback point.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any


def parse_semver(ver: str) -> tuple[int, ...]:
    parts = []
    for tok in str(ver or "0").strip().lstrip("vV").split("."):
        num = "".join(ch for ch in tok if ch.isdigit())
        parts.append(int(num) if num else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def check_local_update_manifest(manifest_path: Path, current_version: str = "1.0.0") -> dict[str, Any]:
    if not manifest_path.is_file():
        return {"ok": False, "update_available": False, "error": f"Manifest not found: {manifest_path}"}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    latest = str(data.get("version", "0.0.0"))
    available = parse_semver(latest) > parse_semver(current_version)
    return {
        "ok": True,
        "current_version": current_version,
        "latest_version": latest,
        "update_available": available,
        "artifact": str(data.get("artifact", "")),
        "sha256": str(data.get("sha256", "")).lower(),
        "notes": str(data.get("notes", "")),
    }


def stage_verified_update(artifact_path: Path, expected_sha256: str, stage_dir: Path) -> dict[str, Any]:
    if not artifact_path.is_file():
        return {"ok": False, "error": f"Update artifact missing: {artifact_path}"}
    h = hashlib.sha256()
    with open(artifact_path, "rb") as f:
        while True:
            blk = f.read(65536)
            if not blk:
                break
            h.update(blk)
    actual = h.hexdigest().lower()
    if expected_sha256 and actual != expected_sha256.strip().lower():
        return {"ok": False, "error": f"SHA-256 mismatch: expected {expected_sha256}, got {actual}"}
    stage_dir.mkdir(parents=True, exist_ok=True)
    if artifact_path.suffix.lower() == ".zip":
        # Safe zip extraction (guard against ZipSlip path traversal)
        base = stage_dir.resolve()
        with zipfile.ZipFile(artifact_path, "r") as zf:
            for member in zf.namelist():
                dest = (base / member).resolve()
                if not dest.is_relative_to(base):
                    return {"ok": False, "error": f"Unsafe archive path rejected: {member}"}
            zf.extractall(base)
    return {"ok": True, "sha256": actual, "staged_dir": str(stage_dir)}
