"""
Secure Biometric Authentication Integration (#40) for F.R.I.D.A.Y..

Uses Windows Hello (`Windows.Security.Credentials.UI.UserConsentVerifier`) when running on
Windows 11/10 with biometric/PIN hardware configured, producing an ephemeral HMAC-SHA256
challenge verification token. Never fabricates or silently bypasses failed checks.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import subprocess
import time
from typing import Any


_SESSION_SECRET = secrets.token_bytes(32)


def check_windows_hello_availability() -> dict[str, Any]:
    if os.name != "nt":
        return {"available": False, "status": "NotWindows", "reason": "Windows Hello is Windows-only."}
    ps = (
        "$ErrorActionPreference='Stop';"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
        "[void][Windows.Security.Credentials.UI.UserConsentVerifier,Windows.Security.Credentials.UI,ContentType=WindowsRuntime];"
        "$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'}|Select-Object -First 1;"
        "$op=[Windows.Security.Credentials.UI.UserConsentVerifier]::CheckAvailabilityAsync();"
        "$netTask=$asTask.MakeGenericMethod([Windows.Security.Credentials.UI.UserConsentVerifierAvailability]).Invoke($null,@($op));"
        "$netTask.Wait(-1)|Out-Null;"
        "Write-Output $netTask.Result.ToString()"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        status = (r.stdout or "").strip() or "Unavailable"
        return {
            "available": status == "Available",
            "status": status,
            "reason": "" if status == "Available" else (r.stderr.strip() or status),
        }
    except Exception as e:
        return {"available": False, "status": "Error", "reason": str(e)}


def issue_auth_token(scope: str, *, ttl_sec: int = 300) -> dict[str, Any]:
    exp = int(time.time()) + max(30, int(ttl_sec))
    nonce = secrets.token_hex(8)
    payload = f"{scope}:{exp}:{nonce}".encode("utf-8")
    sig = hmac.new(_SESSION_SECRET, payload, hashlib.sha256).hexdigest()
    return {"scope": scope, "expires_at": exp, "nonce": nonce, "signature": sig}


def verify_auth_token(token: dict[str, Any], scope: str) -> bool:
    if not isinstance(token, dict):
        return False
    if token.get("scope") != scope or int(token.get("expires_at", 0)) < int(time.time()):
        return False
    payload = f"{scope}:{token.get('expires_at')}:{token.get('nonce')}".encode("utf-8")
    expected = hmac.new(_SESSION_SECRET, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(str(token.get("signature", "")), expected)


def request_biometric_verification(reason: str = "Authorize sensitive F.R.I.D.A.Y. action") -> dict[str, Any]:
    """Prompt native Windows Hello consent dialog and return a signed token on verification."""
    avail = check_windows_hello_availability()
    if not avail.get("available"):
        return {
            "verified": False,
            "status": avail.get("status", "Unavailable"),
            "error": avail.get("reason") or "Windows Hello biometric/PIN verification is not available.",
        }
    safe_reason = reason.replace("'", " ").replace('"', " ")[:120]
    ps = (
        "$ErrorActionPreference='Stop';"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
        "[void][Windows.Security.Credentials.UI.UserConsentVerifier,Windows.Security.Credentials.UI,ContentType=WindowsRuntime];"
        "$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'}|Select-Object -First 1;"
        f"$op=[Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync('{safe_reason}');"
        "$netTask=$asTask.MakeGenericMethod([Windows.Security.Credentials.UI.UserConsentVerificationResult]).Invoke($null,@($op));"
        "$netTask.Wait(-1)|Out-Null;"
        "Write-Output $netTask.Result.ToString()"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        res = (r.stdout or "").strip()
        if res == "Verified":
            return {"verified": True, "status": "Verified", "token": issue_auth_token("biometric")}
        return {"verified": False, "status": res or "Canceled", "error": f"Biometric verification returned '{res or 'Canceled'}'."}
    except Exception as e:
        return {"verified": False, "status": "Error", "error": str(e)}
