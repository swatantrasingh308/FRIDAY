"""
Runnable interactive desktop verification checklist for F.R.I.D.A.Y. on Windows 11.
Run from an active user desktop session (NOT a headless service shell):
    python tests/interactive_desktop_verify.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.audio_intelligence import check_app_loopback_capability, list_output_loopback_devices
from core.chrome_bridge import ChromeBridgeServer
from core.secret_store import keyring_available
from core.smart_switcher import Win32WindowBackend


def main() -> int:
    print("=== F.R.I.D.A.Y. INTERACTIVE DESKTOP VERIFICATION ===")
    be = Win32WindowBackend()
    wins = be.enumerate_windows()
    print(f"Visible eligible top-level windows: {len(wins)}")
    for w in wins[:10]:
        print(f"  - [{w.app_id}] pid={w.pid} min={w.is_minimized} max={w.is_maximized} cloaked={w.virtual_desktop_cloaked}")

    devs = list_output_loopback_devices()
    print(f"\nWASAPI loopback endpoints: {len(devs)}")
    for d in devs:
        print(f"  - idx={d['index']} default={d['is_default']} ch={d['channels']} sr={d['sample_rate']} name={d['name']}")

    print("\nSelected-app loopback capability:", check_app_loopback_capability())
    print("OS Credential Manager (keyring) available:", keyring_available())

    br = ChromeBridgeServer()
    port = br.start()
    print(f"Chrome bridge started cleanly on 127.0.0.1:{port}; stopping...")
    br.stop()
    print("DONE.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
