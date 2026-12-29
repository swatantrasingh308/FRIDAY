"""
Smart Live Launcher for F.R.I.D.A.Y. (Zero-rebuild Desktop Launch).

Why this exists:
  - Avoids 6-minute PyInstaller `.exe` rebuilds after every `git pull` or edit.
  - Launches `main.py` directly inside the repo `.venv` (normal windowed mode by default;
    F11 or the HUD FULLSCREEN button toggles fullscreen anytime).
  - Checks whether any frontend source file under `friday_ui/src`, `friday_ui/index.html`,
    or `friday_ui/package.json` is newer than `friday_ui/dist/index.html`.
      * Up-to-date  -> 0 sec overhead, launches immediately.
      * Stale/missing -> runs `npm run build` (~1 sec, hidden console) before launching.
"""

from __future__ import annotations

import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = ROOT / "friday_ui"
DIST_INDEX = UI_DIR / "dist" / "index.html"
MAIN_PY = ROOT / "main.py"


def _latest_mtime(paths: list[Path]) -> float:
    latest = 0.0
    for p in paths:
        if not p.exists():
            continue
        if p.is_file():
            try:
                latest = max(latest, p.stat().st_mtime)
            except OSError:
                pass
        elif p.is_dir():
            for child in p.rglob("*"):
                if child.is_file():
                    try:
                        latest = max(latest, child.stat().st_mtime)
                    except OSError:
                        pass
    return latest


def ui_needs_build() -> bool:
    if not DIST_INDEX.is_file():
        return True
    try:
        dist_mtime = DIST_INDEX.stat().st_mtime
    except OSError:
        return True
    src_mtime = _latest_mtime([
        UI_DIR / "src",
        UI_DIR / "index.html",
        UI_DIR / "package.json",
        UI_DIR / "vite.config.js",
    ])
    return src_mtime > dist_mtime


def rebuild_ui_if_needed() -> bool:
    if not ui_needs_build():
        return False
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        return False
    kwargs: dict = {"cwd": str(UI_DIR), "check": False}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    res = subprocess.run([npm, "run", "build"], **kwargs)
    return res.returncode == 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--check-only" in args:
        print(f"UI_NEEDS_BUILD={ui_needs_build()}")
        print(f"MAIN_EXISTS={MAIN_PY.is_file()}")
        print(f"DIST_INDEX_EXISTS={DIST_INDEX.is_file()}")
        return 0

    os.chdir(str(ROOT))
    rebuild_ui_if_needed()

    # Hand off cleanly to main.py in-process (keeps pythonw windowless behaviour intact).
    sys.argv = [str(MAIN_PY), *args]
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    runpy.run_path(str(MAIN_PY), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
