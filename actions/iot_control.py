"""Smart Home & IoT Device Control tool (`iot_control`) for F.R.I.D.A.Y. (#34)."""

from __future__ import annotations

import json
from core.iot_hub import get_iot_hub


def iot_control(parameters: dict | None = None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "list") or "list").strip().lower()
    hub = get_iot_hub()

    if action == "status":
        return json.dumps({**hub.hub_status(), "devices": hub.list_devices()}, indent=2)

    if action == "list":
        devs = hub.list_devices(room=str(params.get("room", "")))
        if not devs and not hub.hub_status().get("configured"):
            return json.dumps(hub.hub_status(), indent=2)
        return json.dumps(devs, indent=2)

    if action == "register":
        res = hub.register_device(
            device_id=str(params.get("device_id", "")),
            name=str(params.get("name", "")),
            device_type=str(params.get("device_type", "switch")),
            room=str(params.get("room", "home")),
            webhook_url=str(params.get("webhook_url", "")),
            mqtt_topic=str(params.get("mqtt_topic", "")),
            ha_entity_id=str(params.get("ha_entity_id", "")),
            sensitive=bool(params.get("sensitive", False)),
        )
        return json.dumps(res, indent=2)

    if action == "scene":
        res = hub.run_scene(str(params.get("scene", "") or params.get("device", "")))
        return json.dumps(res, indent=2)

    if action == "control":
        res = hub.control_device(
            device_query=str(params.get("device", "") or params.get("device_id", "")),
            command=str(params.get("command", "on")),
            value=params.get("value"),
            confirmed=bool(params.get("confirmed", False)),
        )
        return json.dumps(res, indent=2)

    return "Unknown action. Use: list | control | register | scene."


TOOL = {
    "name": "iot_control",
    "description": "Control or query connected smart home / IoT devices (lights, plugs, thermostat, locks, focus/sleep scenes).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "list", "control", "register", "scene"]},
            "device": {"type": "STRING", "description": "Device name or ID"},
            "device_id": {"type": "STRING"},
            "name": {"type": "STRING"},
            "device_type": {"type": "STRING"},
            "room": {"type": "STRING"},
            "command": {"type": "STRING", "description": "on | off | brightness | set_temp | lock | unlock"},
            "value": {"type": "NUMBER"},
            "scene": {"type": "STRING", "description": "focus | sleep"},
            "webhook_url": {"type": "STRING"},
            "mqtt_topic": {"type": "STRING"},
            "ha_entity_id": {"type": "STRING"},
            "confirmed": {"type": "BOOLEAN"},
        },
        "required": ["action"],
    },
    "handler": iot_control,
}
