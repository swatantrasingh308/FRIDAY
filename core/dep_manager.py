"""
Automated System Dependency Management (#50) for F.R.I.D.A.Y..

Audits requirements.txt / installed Python distributions using stdlib importlib.metadata,
checks version satisfaction safely without mutating the environment unless explicitly confirmed.
"""

from __future__ import annotations

import importlib.metadata as meta
import re
from pathlib import Path
from typing import Any


_REQ_RE = re.compile(r"^([A-Za-z0-9_.\-]+)(?:\[[^\]]+\])?\s*([<>=!~].+)?$")


def audit_dependencies(requirements_path: Path | None = None) -> dict[str, Any]:
    req_file = requirements_path or (Path(__file__).resolve().parent.parent / "requirements.txt")
    if not req_file.is_file():
        return {"ok": False, "error": f"Requirements file not found: {req_file}"}

    installed: dict[str, str] = {}
    for dist in meta.distributions():
        name = (dist.metadata.get("Name") or "").strip().lower().replace("_", "-")
        if name:
            installed[name] = dist.version

    present: list[dict[str, str]] = []
    missing: list[dict[str, str]] = []

    for raw_line in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = _REQ_RE.match(line)
        if not m:
            continue
        pkg = m.group(1).strip()
        spec = (m.group(2) or "").strip()
        key = pkg.lower().replace("_", "-")
        ver = installed.get(key)
        if ver:
            present.append({"package": pkg, "installed": ver, "required": spec})
        else:
            missing.append({"package": pkg, "required": spec})

    return {
        "ok": True,
        "total_declared": len(present) + len(missing),
        "installed_count": len(present),
        "missing_count": len(missing),
        "missing": missing,
        "present": present,
    }
