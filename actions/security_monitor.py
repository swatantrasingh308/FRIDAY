"""Network Security & Threat Monitoring tool (`security_monitor`) for F.R.I.D.A.Y. (#44, #57)."""

from __future__ import annotations

import json
from core.net_security import check_firewall_status, inspect_network_connections, scan_threat_signals


def security_monitor(parameters: dict | None = None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "audit") or "audit").strip().lower()

    if action == "network":
        return json.dumps(inspect_network_connections(limit=int(params.get("limit", 25))), indent=2)
    if action == "firewall":
        return json.dumps(check_firewall_status(), indent=2)
    if action == "scan_text":
        return json.dumps(scan_threat_signals(str(params.get("text", "")), include_network=False), indent=2)
    # Full audit
    net = inspect_network_connections(limit=25)
    fw = check_firewall_status()
    threats = scan_threat_signals(str(params.get("text", "")), include_network=True)
    return json.dumps({
        "listener_count": net.get("listener_count", 0),
        "established_count": net.get("established_count", 0),
        "firewall": fw.get("profiles", {}),
        "alerts": net.get("alerts", []),
        "threats": threats.get("findings", []),
    }, indent=2)


TOOL = {
    "name": "security_monitor",
    "description": "Inspect active network connections/listening ports, check Windows Firewall status, and scan text or system state for security threats.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["audit", "network", "firewall", "scan_text"]},
            "text": {"type": "STRING", "description": "Optional suspicious text or command snippet to scan"},
            "limit": {"type": "INTEGER"},
        },
        "required": ["action"],
    },
    "handler": security_monitor,
}
