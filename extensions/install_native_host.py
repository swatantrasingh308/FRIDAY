"""
Registers the F.R.I.D.A.Y. Chrome/Edge Companion Native Messaging host for the current user.

Automatically prefers the standalone packaged `FridayNativeHost.exe` when present
(works on Windows PCs without Python installed!), falling back to `python` +
`core/native_host.py` in source mode.

Usage:
    python extensions/install_native_host.py <chrome_extension_id>
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HOST_NAME = "com.dimisi.friday.companion"


def install_native_host(extension_id: str) -> dict:
    ext_id = (extension_id or "").strip()
    if not ext_id or len(ext_id) < 16:
        return {"ok": False, "reason": "Provide the unpacked/store Chrome extension ID."}

    root = Path(__file__).resolve().parent.parent
    install_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DIMISI" / "F.R.I.D.A.Y." / "native_host"
    install_dir.mkdir(parents=True, exist_ok=True)

    # Prefer standalone executable if built alongside FRIDAY.exe
    exe_candidates = [
        Path(sys.executable).resolve().parent / "FridayNativeHost.exe",
        root / "dist" / "F.R.I.D.A.Y." / "FridayNativeHost.exe",
        root / "dist_v2" / "F.R.I.D.A.Y." / "FridayNativeHost.exe",
    ]
    standalone_exe = next((p for p in exe_candidates if p.is_file()), None)

    if standalone_exe is not None:
        host_path = str(standalone_exe)
    else:
        host_script = root / "core" / "native_host.py"
        bat_path = install_dir / "friday_native_host.bat"
        py_exe = sys.executable
        bat_path.write_text(f'@echo off\r\n"{py_exe}" "{host_script}"\r\n', encoding="utf-8")
        host_path = str(bat_path)

    manifest = {
        "name": HOST_NAME,
        "description": "F.R.I.D.A.Y. Companion Native Messaging Host (DIMISI TECHNOLOGIES PVT LTD)",
        "path": host_path,
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ext_id}/"],
    }
    manifest_path = install_dir / f"{HOST_NAME}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if os.name == "nt":
        import winreg
        for key_path in (
            rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}",
            rf"Software\Microsoft\Edge\NativeMessagingHosts\{HOST_NAME}",
        ):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest_path))

    return {
        "ok": True,
        "manifest": str(manifest_path),
        "host_path": host_path,
        "standalone": standalone_exe is not None,
    }


if __name__ == "__main__":
    eid = sys.argv[1] if len(sys.argv) > 1 else ""
    print(install_native_host(eid))
