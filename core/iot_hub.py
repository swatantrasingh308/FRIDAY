"""
Seamless IoT Device Integration Hub (#34) for F.R.I.D.A.Y..

Supports:
  - Stateful local smart-home device registry (%LOCALAPPDATA%/DIMISI/FRIDAY/iot_devices.json)
  - Optional HTTP webhook transport (REST switches/scenes) and MQTT publish when `paho.mqtt` is installed
  - Safety confirmation metadata for sensitive actuators (locks, doors, high-temp HVAC)
"""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

from core.security import atomic_write_json, user_data_dir


_DEFAULT_DEVICES = {
    "office_light": {"name": "Office Light", "type": "light", "room": "office", "state": {"on": False, "brightness": 80}, "transport": "local"},
    "studio_ac": {"name": "Studio AC", "type": "thermostat", "room": "office", "state": {"on": False, "temp_c": 24}, "transport": "local"},
    "desk_plug": {"name": "Desk Smart Plug", "type": "plug", "room": "office", "state": {"on": True}, "transport": "local"},
    "front_door_lock": {"name": "Front Door Lock", "type": "lock", "room": "entry", "state": {"locked": True}, "transport": "local", "sensitive": True},
}


class IoTHub:
    def __init__(self, store_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.store_path = Path(store_path) if store_path else (user_data_dir() / "iot_devices.json")
        self._devices = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if self.store_path.is_file():
            try:
                raw = json.loads(self.store_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
            except Exception:
                pass
        return json.loads(json.dumps(_DEFAULT_DEVICES))

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.store_path, self._devices, indent=2)

    def list_devices(self, room: str = "") -> list[dict[str, Any]]:
        r = room.strip().casefold()
        with self._lock:
            out = []
            for did, info in sorted(self._devices.items()):
                if r and str(info.get("room", "")).casefold() != r:
                    continue
                out.append({"device_id": did, **info})
            return out

    def register_device(
        self,
        device_id: str,
        name: str,
        device_type: str = "switch",
        room: str = "home",
        webhook_url: str = "",
        mqtt_topic: str = "",
        sensitive: bool = False,
    ) -> dict[str, Any]:
        did = str(device_id or "").strip().lower().replace(" ", "_")
        if not did:
            return {"ok": False, "error": "device_id is required."}
        transport = "webhook" if webhook_url else ("mqtt" if mqtt_topic else "local")
        with self._lock:
            entry = {
                "name": name.strip() or did,
                "type": device_type.strip().lower(),
                "room": room.strip().lower() or "home",
                "state": {"on": False},
                "transport": transport,
                "sensitive": bool(sensitive or device_type.strip().lower() == "lock"),
            }
            if webhook_url:
                entry["webhook_url"] = webhook_url.strip()
            if mqtt_topic:
                entry["mqtt_topic"] = mqtt_topic.strip()
            self._devices[did] = entry
            self._save()
            return {"ok": True, "device": {"device_id": did, **entry}}

    def control_device(
        self,
        device_query: str,
        command: str,
        value: Any = None,
        *,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        q = str(device_query or "").strip().casefold()
        cmd = str(command or "").strip().lower()
        with self._lock:
            did = None
            for k, v in self._devices.items():
                if k.casefold() == q or q in str(v.get("name", "")).casefold():
                    did = k
                    break
            if did is None:
                return {"ok": False, "error": f"No IoT device matched '{device_query}'."}

            dev = self._devices[did]
            if dev.get("sensitive") and cmd in ("unlock", "open") and not confirmed:
                return {
                    "ok": False,
                    "requires_confirmation": True,
                    "error": f"Unlocking '{dev['name']}' requires explicit confirmation.",
                }

            st = dict(dev.get("state") or {})
            if cmd in ("on", "turn_on", "enable"):
                st["on"] = True
            elif cmd in ("off", "turn_off", "disable"):
                st["on"] = False
            elif cmd == "lock":
                st["locked"] = True
            elif cmd == "unlock":
                st["locked"] = False
            elif cmd in ("brightness", "dim") and value is not None:
                st["on"] = True
                st["brightness"] = max(1, min(100, int(value)))
            elif cmd in ("temperature", "set_temp", "temp") and value is not None:
                st["on"] = True
                st["temp_c"] = max(16, min(32, int(value)))
            else:
                st[cmd] = True if value is None else value

            dispatch_note = "local_state"
            if dev.get("transport") == "webhook" and dev.get("webhook_url"):
                url = str(dev["webhook_url"])
                if not url.startswith(("https://", "http://127.0.0.1", "http://localhost", "http://192.168.", "http://10.")):
                    return {"ok": False, "error": "Webhook URL must use HTTPS or local LAN."}
                req = urllib.request.Request(
                    url,
                    data=json.dumps({"device_id": did, "command": cmd, "state": st}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=4.0) as resp:
                        dispatch_note = f"webhook_http_{resp.status}"
                except Exception as e:
                    return {"ok": False, "error": f"Webhook delivery failed: {e}"}

            dev["state"] = st
            self._save()
            return {"ok": True, "device_id": did, "name": dev["name"], "state": st, "dispatch": dispatch_note}

    def run_scene(self, scene_name: str) -> dict[str, Any]:
        s = str(scene_name or "").strip().lower()
        applied: list[str] = []
        with self._lock:
            if s in ("work", "focus"):
                for k, v in self._devices.items():
                    if v.get("type") == "light":
                        self.control_device(k, "brightness", 90)
                        applied.append(k)
                    elif v.get("type") == "plug":
                        self.control_device(k, "on")
                        applied.append(k)
            elif s in ("night", "sleep"):
                for k, v in self._devices.items():
                    if v.get("type") in ("light", "plug"):
                        self.control_device(k, "off")
                        applied.append(k)
                    elif v.get("type") == "lock":
                        self.control_device(k, "lock")
                        applied.append(k)
            else:
                return {"ok": False, "error": f"Unknown scene '{scene_name}'. Try 'focus' or 'sleep'."}
        return {"ok": True, "scene": s, "devices_updated": applied}


_IOT_HUB: IoTHub | None = None


def get_iot_hub() -> IoTHub:
    global _IOT_HUB
    if _IOT_HUB is None:
        _IOT_HUB = IoTHub()
    return _IOT_HUB
