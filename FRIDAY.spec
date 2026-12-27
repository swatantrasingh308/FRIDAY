# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for FRIDAY Personal AI Assistant (DIMISI TECHNOLOGIES PVT LTD).
Produces a windowed (--noconsole) onedir Windows build at dist/FRIDAY/FRIDAY.exe.
"""

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

def _pkg_modules(pkg: str) -> list[str]:
    mods = [pkg]
    pdir = ROOT / pkg
    if pdir.is_dir():
        for f in sorted(pdir.glob("*.py")):
            if f.stem != "__init__":
                mods.append(f"{pkg}.{f.stem}")
    return mods

# Collect Vosk native DLLs/binaries cleanly if installed
vosk_datas, vosk_bins, vosk_hidden = [], [], []
try:
    vosk_datas, vosk_bins, vosk_hidden = collect_all("vosk")
except Exception:
    pass

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "config" / "friday.ico"), "config"),
    (str(ROOT / "core" / "face_model.obj"), "core"),
    (str(ROOT / "core" / "prompt.txt"), "core"),
    (str(ROOT / "actions"), "actions"),
    (str(ROOT / "plugins"), "plugins"),
    (str(ROOT / "dashboard" / "static"), "dashboard/static"),
    (str(ROOT / "extensions"), "extensions"),
    (str(ROOT / "friday_ui" / "dist"), "friday_ui/dist"),
] + vosk_datas

hiddenimports = list(set(
    [
        "ui", "ui_theme", "ui_widgets", "ui_intelligence", "ui_animations",
        "ui_windows_skills", "ui_wake_settings", "ui_audio_intelligence",
        "ui_lifecycle_win32", "ui_friday_web", "webview", "pythonnet", "clr_loader",
        "bottle", "proxy_tools", "core.logger", "core.secret_store",
        "core.desktop_lifecycle", "core.custom_wake",
        "core.smart_switcher", "core.chrome_bridge", "core.native_host",
        "core.audio_intelligence", "pyaudiowpatch", "keyring",
        "core.action_loader", "core.plugin_loader",
        "core.audio_devices", "core.avatar", "core.avatar_mesh",
        "core.confirm", "core.echo", "core.gemini", "core.hotkey",
        "core.installer", "core.llm_client", "core.local_nlp",
        "core.stt", "core.tts", "core.undo", "core.viseme", "core.wake_word",
        "memory.config_manager", "memory.memory_manager",
        "win32com", "win32com.client", "pythoncom", "pywintypes",
        "pycaw", "comtypes", "pywinauto", "wmi", "sounddevice",
        "psutil", "PIL", "PIL.Image", "cv2", "google.genai",
        "pyzstd", "tomllib", "configparser", "sqlite3", "email.policy", "html.parser",
    ]
    + _pkg_modules("config")
    + _pkg_modules("core")
    + _pkg_modules("memory")
    + _pkg_modules("intelligence")
    + _pkg_modules("storage")
    + _pkg_modules("windows_skills")
    + _pkg_modules("actions")
    + collect_submodules("playwright")
    + collect_submodules("pyee")
    + collect_submodules("core")
    + collect_submodules("memory")
    + collect_submodules("intelligence")
    + collect_submodules("storage")
    + collect_submodules("windows_skills")
    + collect_submodules("actions")
    + vosk_hidden
))

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=vosk_bins,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FRIDAY",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "config" / "friday.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="FRIDAY",
)

# Standalone Chrome Native Messaging Host (console stdio, zero Python required!)
nh_a = Analysis(
    [str(ROOT / "core" / "native_host.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    excludes=["PyQt6", "numpy", "cv2", "PIL", "vosk", "pyaudiowpatch"],
    noarchive=False,
)
nh_pyz = PYZ(nh_a.pure)
nh_exe = EXE(
    nh_pyz,
    nh_a.scripts,
    nh_a.binaries,
    nh_a.datas,
    [],
    name="FridayNativeHost",
    debug=False,
    console=True,
    upx=False,
)
