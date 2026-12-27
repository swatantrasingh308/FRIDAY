"""
OS Credential Manager + DPAPI persistent secret storage for F.R.I.D.A.Y..

Stores secrets in BOTH Windows Credential Manager (`keyring`) and the
user-scoped DPAPI store (`%LOCALAPPDATA%\\DIMISI\\F.R.I.D.A.Y.\\secrets.dpapi.json`),
so API keys survive directory moves, pyinstaller rebuilds, and credential
cache glitches. Never prints or logs secret values.
"""

from __future__ import annotations

from core.security import load_protected_secret, save_protected_secret

SERVICE_NAME = "DIMISI.F.R.I.D.A.Y..Assistant"


def keyring_available() -> bool:
    try:
        import keyring  # noqa: F401
        return True
    except Exception:
        return False


def get_secret(key: str) -> str | None:
    try:
        import keyring
        val = keyring.get_password(SERVICE_NAME, key)
        if val:
            return val.strip()
    except Exception:
        pass
    val = load_protected_secret(key)
    if val:
        return val.strip()
    return None


def set_secret(key: str, value: str) -> bool:
    val = (value or "").strip()
    if not val:
        return delete_secret(key)

    ok_kr = False
    try:
        import keyring
        keyring.set_password(SERVICE_NAME, key, val)
        ok_kr = True
    except Exception:
        ok_kr = False

    ok_dpapi = save_protected_secret(key, val)
    return ok_kr or ok_dpapi


def delete_secret(key: str) -> bool:
    ok_kr = False
    try:
        import keyring
        keyring.delete_password(SERVICE_NAME, key)
        ok_kr = True
    except Exception:
        ok_kr = False
    ok_dpapi = save_protected_secret(key, "")
    return ok_kr or ok_dpapi
