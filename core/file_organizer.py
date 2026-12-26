"""
Intelligent File Organization (#39) with Dry-Run Preview & Atomic Undo.

Categorizes cluttered folders (Downloads, Desktop, workspace dumps) into clean
semantic buckets (Documents, Code, Images, Audio, Video, Archives, Data, Installers, Other)
with safe boundary checks inside user-owned directories and full undo rollback.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from core.security import atomic_write_json, user_data_dir


_EXT_CATEGORIES: dict[str, set[str]] = {
    "Documents": {".pdf", ".docx", ".doc", ".txt", ".md", ".rtf", ".odt", ".pptx", ".ppt", ".epub"},
    "Data": {".csv", ".xlsx", ".xls", ".json", ".jsonl", ".parquet", ".sqlite", ".db", ".yaml", ".yml", ".toml", ".xml"},
    "Code": {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".c", ".cpp", ".h", ".go", ".rs", ".ps1", ".sh", ".html", ".css", ".sql"},
    "Images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"},
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
    "Archives": {".zip", ".7z", ".rar", ".tar", ".gz", ".zst"},
    "Installers": {".exe", ".msi", ".msix", ".whl"},
}


def classify_file_category(path: Path) -> str:
    ext = path.suffix.lower()
    for cat, exts in _EXT_CATEGORIES.items():
        if ext in exts:
            return cat
    return "Other"


def _undo_log_path() -> Path:
    return user_data_dir() / "file_organize_undo.json"


def _is_safe_target_dir(folder: Path) -> bool:
    try:
        resolved = folder.expanduser().resolve()
        home = Path.home().resolve()
        if not resolved.is_dir() or resolved == home or resolved == resolved.anchor:
            return False
        return resolved.is_relative_to(home) or resolved.is_relative_to(Path(os.environ.get("TEMP", str(home))).resolve())
    except Exception:
        return False


import os


def plan_organization(folder_path: str | Path) -> dict[str, Any]:
    root = Path(folder_path).expanduser().resolve()
    if not _is_safe_target_dir(root):
        return {"ok": False, "error": f"Folder must be a safe non-root directory under your profile: {root}"}
    moves: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    for entry in sorted(root.iterdir()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        cat = classify_file_category(entry)
        dest_dir = root / cat
        dest = dest_dir / entry.name
        if dest == entry:
            continue
        moves.append({"src": str(entry), "dest": str(dest), "category": cat})
        counts[cat] = counts.get(cat, 0) + 1
    return {"ok": True, "root": str(root), "total": len(moves), "by_category": counts, "moves": moves}


def organize_folder(folder_path: str | Path, *, dry_run: bool = False) -> dict[str, Any]:
    plan = plan_organization(folder_path)
    if not plan.get("ok") or dry_run:
        return {**plan, "dry_run": dry_run}
    executed: list[dict[str, str]] = []
    for item in plan["moves"]:
        src = Path(item["src"])
        dest = Path(item["dest"])
        if not src.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        final_dest = dest
        idx = 1
        while final_dest.exists():
            final_dest = dest.with_name(f"{dest.stem}_{idx}{dest.suffix}")
            idx += 1
        shutil.move(str(src), str(final_dest))
        executed.append({"src": str(src), "dest": str(final_dest), "category": item["category"]})

    try:
        ulp = _undo_log_path()
        ulp.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(ulp, {"root": plan["root"], "moves": executed}, indent=2)
    except Exception:
        pass
    return {"ok": True, "dry_run": False, "moved": len(executed), "by_category": plan["by_category"]}


def undo_last_organization() -> dict[str, Any]:
    ulp = _undo_log_path()
    if not ulp.is_file():
        return {"ok": False, "error": "No file organization undo history available."}
    data = json.loads(ulp.read_text(encoding="utf-8"))
    restored = 0
    for item in reversed(data.get("moves") or []):
        dest = Path(item["dest"])
        src = Path(item["src"])
        if dest.is_file() and not src.exists():
            shutil.move(str(dest), str(src))
            restored += 1
    ulp.unlink(missing_ok=True)
    return {"ok": True, "restored": restored}
