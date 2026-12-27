"""
Enhanced Network Security Monitoring (#44) & Real-Time Threat Detection (#57) for F.R.I.D.A.Y..

Read-only host & content inspection:
  - Active TCP/UDP connections & listening ports via psutil
  - Suspicious high-risk / unexpected listener detection
  - Windows Defender Firewall profile check (read-only)
  - Text/script/prompt-injection/macro threat inspection
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Any

import psutil


_RISKY_PORTS = {23: "Telnet (cleartext)", 4444: "Common reverse-shell port", 5555: "Exposed ADB TCP port", 31337: "BackOrifice legacy port"}

_THREAT_TEXT_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("prompt_injection", re.compile(r"(?i)(?:ignore\s+previous\s+instructions|system\s+override|reveal\s+api[_\s]?key)"), "high"),
    ("encoded_ps", re.compile(r"(?i)powershell(?:\.exe)?\s+.*(?:-enc|-encodedcommand|frombase64string|iex\s*\()"), "high"),
    ("curl_pipe_shell", re.compile(r"(?i)(?:curl|wget|iwr)\s+[^\n]+\|\s*(?:sh|bash|iex)"), "high"),
    ("credential_exfil", re.compile(r"(?i)(?:api_keys\.json|secrets\.dpapi|id_rsa|\.env)\b.*(?:upload|post|send|webhook)"), "medium"),
]


def inspect_network_connections(limit: int = 40) -> dict[str, Any]:
    """Audit active sockets & listening ports cleanly using psutil."""
    listeners: list[dict[str, Any]] = []
    established: list[dict[str, Any]] = []
    alerts: list[str] = []

    proc_cache: dict[int, str] = {}
    try:
        conns = psutil.net_connections(kind="inet")
    except Exception as e:
        return {"ok": False, "error": str(e), "listeners": [], "established": [], "alerts": []}

    for c in conns:
        pid = int(c.pid or 0)
        if pid and pid not in proc_cache:
            try:
                proc_cache[pid] = psutil.Process(pid).name()
            except Exception:
                proc_cache[pid] = ""
        pname = proc_cache.get(pid, "")
        laddr = f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else ""
        raddr = f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else ""

        if c.status == "LISTEN" and c.laddr:
            entry = {"port": int(c.laddr.port), "addr": c.laddr.ip, "pid": pid, "process": pname}
            listeners.append(entry)
            if entry["port"] in _RISKY_PORTS:
                alerts.append(f"Risky listening port {entry['port']} ({_RISKY_PORTS[entry['port']]}) by {pname or pid}")
            elif entry["addr"] in ("0.0.0.0", "::") and entry["port"] not in (80, 443, 8000, 8001, 5353):
                if len(alerts) < 8:
                    alerts.append(f"Wildcard listener on {laddr} ({pname or 'unknown'})")
        elif c.status == "ESTABLISHED" and c.raddr and not c.raddr.ip.startswith(("127.", "::1")):
            established.append({"local": laddr, "remote": raddr, "pid": pid, "process": pname})

    return {
        "ok": True,
        "listener_count": len(listeners),
        "established_count": len(established),
        "listeners": listeners[:limit],
        "established": established[:limit],
        "alerts": alerts,
    }


def check_firewall_status() -> dict[str, Any]:
    if os.name != "nt":
        return {"ok": False, "profiles": {}, "note": "Windows firewall check only applies on Windows."}
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-NetFirewallProfile | Select-Object Name,Enabled | ConvertTo-Json"],
            capture_output=True, text=True, timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if r.returncode != 0:
            return {"ok": False, "profiles": {}, "error": r.stderr.strip()}
        import json
        raw = json.loads(r.stdout or "[]")
        if isinstance(raw, dict):
            raw = [raw]
        profs = {str(x.get("Name", "")): bool(x.get("Enabled")) for x in raw}
        disabled = [k for k, v in profs.items() if not v]
        return {"ok": True, "profiles": profs, "disabled": disabled}
    except Exception as e:
        return {"ok": False, "profiles": {}, "error": str(e)}


def scan_threat_signals(text: str = "", *, include_network: bool = True) -> dict[str, Any]:
    """Inspect untrusted text/commands and optional network state for security threats."""
    findings: list[dict[str, Any]] = []
    raw = str(text or "")
    for name, pat, sev in _THREAT_TEXT_PATTERNS:
        if pat.search(raw):
            findings.append({"category": name, "severity": sev, "detail": f"Matched suspicious pattern '{name}'"})

    net_summary: dict[str, Any] = {}
    if include_network:
        net_summary = inspect_network_connections(limit=20)
        for alert in net_summary.get("alerts", []):
            findings.append({"category": "network_listener", "severity": "medium", "detail": alert})

    return {
        "threat_detected": bool(findings),
        "finding_count": len(findings),
        "findings": findings,
        "network": net_summary,
    }
