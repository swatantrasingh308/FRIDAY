"""
Real Pluggable IoT Device Hub (Pillar 7) for F.R.I.D.A.Y.

Honesty & Security Contract:
  * ZERO fake/simulated default smart devices pretending to toggle locally.
  * Real adapters when configured by the user:
      1. Home Assistant REST API (`ha_url` + token from secret_store or `HA_TOKEN` env)
      2. Optional local MQTT publish (`paho.mqtt.client`, lazy-imported)
      3. HTTPS or LAN HTTP webhook (`https://`, `127.0.0.1`, `localhost`, `192.168.*`, `10.*`)
  * When nothing is configured, clearly returns `not_configured` — never fakes success!
  * Sensitive actuators (locks/doors) always require explicit confirmation.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from pathlib import Path
from typing import Any

from core.security import atomic_write_json, user_data_dir

_UNCONFIGURED_MSG = (
    "IoT hub not configured — add Home Assistant URL/token (ha_url + HA_TOKEN), "
    "MQTT broker, or register a device webhook in Settings."
)


def _is_safe_lan_or_https(url: str) -> bool:
    u = str(url or "").strip().lower()
    return u.startswith((
        "https://",
        "http://127.0.0.1",
        "http://localhost",
        "http://192.168.",
        "http://10.",
        "http://172.16.",
    ))


def _load_ha_config() -> tuple[str, str]:
    ha_url = os.environ.get("HA_URL", "").strip().rstrip("/")
    ha_token = os.environ.get("HA_TOKEN", "").strip()
    try:
        from core.secret_store import get_secret
        if not ha_token:
            ha_token = str(get_secret("home_assistant_token") or "").strip()
    except Exception:
        pass
    try:
        from memory.config_manager import load_api_keys
        cfg = load_api_keys()
        if not ha_url:
            ha_url = str(cfg.get("ha_url") or "").strip().rstrip("/")
        if not ha_token:
            ha_token = str(cfg.get("ha_token") or "").strip()
    except Exception:
        pass
    return ha_url, ha_token


class IoTHub:
    def __init__(
        self,
        store_path: Path | None = None,
        *,
        ha_url: str | None = None,
        ha_token: str | None = None,
        http_opener=None,
    ) -> None:
        self._lock = threading.RLock()
        self.store_path = Path(store_path) if store_path else (user_data_dir() / "iot_devices.json")
        self._ha_url_override = ha_url
        self._ha_token_override = ha_token
        self._http_opener = http_opener or urllib.request.urlopen
        self._devices = self._load()

    def _ha_creds(self) -> tuple[str, str]:
        if self._ha_url_override is not None or self._ha_token_override is not None:
            return (str(self._ha_url_override or "").rstrip("/"), str(self._ha_token_override or ""))
        return _load_ha_config()

    def _load(self) -> dict[str, dict[str, Any]]:
        if self.store_path.is_file():
            try:
                raw = json.loads(self.store_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    # Filter out legacy fake unconfigured defaults if user never gave a transport
                    return {
                        k: v for k, v in raw.items()
                        if isinstance(v, dict) and v.get("transport") in ("webhook", "mqtt", "home_assistant")
                    }
            except Exception:
                pass
        return {}

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.store_path, self._devices, indent=2)

    def hub_status(self) -> dict[str, Any]:
        ha_url, ha_token = self._ha_creds()
        ha_ok = bool(ha_url and ha_token and _is_safe_lan_or_https(ha_url))
        dev_count = len(self._devices)
        configured = ha_ok or dev_count > 0
        return {
            "configured": configured,
            "home_assistant_configured": ha_ok,
            "registered_devices": dev_count,
            "message": "Ready" if configured else _UNCONFIGURED_MSG,
        }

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
        ha_entity_id: str = "",
        sensitive: bool = False,
    ) -> dict[str, Any]:
        did = str(device_id or "").strip().lower().replace(" ", "_")
        if not did:
            return {"ok": False, "error": "device_id is required."}
        if webhook_url:
            if not _is_safe_lan_or_https(webhook_url):
                return {"ok": False, "error": "Webhook URL must use HTTPS or local LAN."}
            transport = "webhook"
        elif mqtt_topic:
            transport = "mqtt"
        elif ha_entity_id:
            transport = "home_assistant"
        else:
            return {
                "ok": False,
                "status": "not_configured",
                "error": "Provide webhook_url, mqtt_topic, or ha_entity_id — fake local-only devices are disabled.",
            }
        with self._lock:
            entry: dict[str, Any] = {
                "name": name.strip() or did,
                "type": device_type.strip().lower(),
                "room": room.strip().lower() or "home",
                "state": {},
                "transport": transport,
                "sensitive": bool(sensitive or device_type.strip().lower() == "lock"),
            }
            if webhook_url:
                entry["webhook_url"] = webhook_url.strip()
            if mqtt_topic:
                entry["mqtt_topic"] = mqtt_topic.strip()
            if ha_entity_id:
                entry["ha_entity_id"] = ha_entity_id.strip()
            self._devices[did] = entry
            self._save()
            return {"ok": True, "device": {"device_id": did, **entry}}

    def _call_home_assistant(self, entity_id: str, command: str, value: Any = None) -> dict[str, Any]:
        ha_url, ha_token = self._ha_creds()
        if not (ha_url and ha_token):
            return {"ok": False, "status": "not_configured", "error": _UNCONFIGURED_MSG}
        if not _is_safe_lan_or_https(ha_url):
            return {"ok": False, "error": "Home Assistant URL must use HTTPS or local LAN."}

        domain = entity_id.split(".", 1)[0] if "." in entity_id else "homeassistant"
        cmd = command.lower()
        service = {
            "on": "turn_on", "turn_on": "turn_on", "enable": "turn_on",
            "off": "turn_off", "turn_off": "turn_off", "disable": "turn_off",
            "lock": "lock", "unlock": "unlock",
            "brightness": "turn_on", "dim": "turn_on",
            "temperature": "set_temperature", "set_temp": "set_temperature",
        }.get(cmd, "turn_on")
        payload: dict[str, Any] = {"entity_id": entity_id}
        if cmd in ("brightness", "dim") and value is not None:
            payload["brightness_pct"] = max(1, min(100, int(value)))
        elif cmd in ("temperature", "set_temp") and value is not None:
            payload["temperature"] = max(16, min(32, int(value)))

        endpoint = f"{ha_url}/api/services/{domain}/{service}"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {ha_token}",
            },
            method="POST",
        )
        try:
            with self._http_opener(req, timeout=5.0) as resp:
                status_code = int(getattr(resp, "status", 200))
                return {"ok": 200 <= status_code < 300, "verified": True, "dispatch": f"ha_http_{status_code}", "service": f"{domain}.{service}"}
        except Exception as exc:
            return {"ok": False, "verified": False, "error": f"Home Assistant call failed: {exc}"}

    def _call_mqtt(self, topic: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            import paho.mqtt.publish as publish
        except Exception:
            return {"ok": False, "status": "not_configured", "error": "paho-mqtt is not installed."}
        broker = os.environ.get("MQTT_HOST", "").strip()
        if not broker:
            return {"ok": False, "status": "not_configured", "error": "MQTT_HOST is not configured."}
        try:
            port = int(os.environ.get("MQTT_PORT", "1883"))
            publish.single(topic, json.dumps(payload), hostname=broker, port=port)
            return {"ok": True, "verified": True, "dispatch": f"mqtt:{broker}:{port}"}
        except Exception as exc:
            return {"ok": False, "verified": False, "error": f"MQTT publish failed: {exc}"}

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
        ha_url, ha_token = self._ha_creds()

        with self._lock:
            did = None
            for k, v in self._devices.items():
                if k.casefold() == q or q in str(v.get("name", "")).casefold() or str(v.get("ha_entity_id", "")).casefold() == q:
                    did = k
                    break

            # Allow direct Home Assistant entity ID control when HA is configured
            if did is None:
                if ha_url and ha_token and "." in q:
                    if q.startswith("lock.") and cmd in ("unlock", "open") and not confirmed:
                        return {"ok": False, "requires_confirmation": True, "error": f"Unlocking '{q}' requires explicit confirmation."}
                    return self._call_home_assistant(q, cmd, value)
                if not self._devices and not (ha_url and ha_token):
                    return {"ok": False, "status": "not_configured", "error": _UNCONFIGURED_MSG}
                return {"ok": False, "error": f"No configured IoT device matched '{device_query}'."}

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

            transport = dev.get("transport")
            if transport == "home_assistant":
                res = self._call_home_assistant(str(dev.get("ha_entity_id", "")), cmd, value)
                if not res.get("ok"):
                    return res
                dispatch_note = res.get("dispatch", "home_assistant")
            elif transport == "mqtt":
                res = self._call_mqtt(str(dev.get("mqtt_topic", "")), {"device_id": did, "command": cmd, "state": st})
                if not res.get("ok"):
                    return res
                dispatch_note = res.get("dispatch", "mqtt")
            elif transport == "webhook" and dev.get("webhook_url"):
                url = str(dev["webhook_url"])
                if not _is_safe_lan_or_https(url):
                    return {"ok": False, "error": "Webhook URL must use HTTPS or local LAN."}
                req = urllib.request.Request(
                    url,
                    data=json.dumps({"device_id": did, "command": cmd, "state": st}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with self._http_opener(req, timeout=4.0) as resp:
                        dispatch_note = f"webhook_http_{getattr(resp, 'status', 200)}"
                except Exception as e:
                    return {"ok": False, "verified": False, "error": f"Webhook delivery failed: {e}"}
            else:
                return {"ok": False, "status": "not_configured", "error": _UNCONFIGURED_MSG}

            dev["state"] = st
            self._save()
            return {"ok": True, "verified": True, "device_id": did, "name": dev["name"], "state": st, "dispatch": dispatch_note}

    def run_scene(self, scene_name: str) -> dict[str, Any]:
        if not self._devices:
            return {"ok": False, "status": "not_configured", "error": _UNCONFIGURED_MSG}
        s = str(scene_name or "").strip().lower()
        applied: list[str] = []
        errors: list[str] = []
        with self._lock:
            if s in ("work", "focus"):
                for k, v in self._devices.items():
                    r = None
                    if v.get("type") == "light":
                        r = self.control_device(k, "brightness", 90)
                    elif v.get("type") == "plug":
                        r = self.control_device(k, "on")
                    if r:
                        (applied if r.get("ok") else errors).append(k if r.get("ok") else f"{k}: {r.get('error')}")
            elif s in ("night", "sleep"):
                for k, v in self._devices.items():
                    r = None
                    if v.get("type") in ("light", "plug"):
                        r = self.control_device(k, "off")
                    elif v.get("type") == "lock":
                        r = self.control_device(k, "lock")
                    if r:
                        (applied if r.get("ok") else errors).append(k if r.get("ok") else f"{k}: {r.get('error')}")
            else:
                return {"ok": False, "error": f"Unknown scene '{scene_name}'. Try 'focus' or 'sleep'."}
        return {"ok": not errors, "scene": s, "devices_updated": applied, "errors": errors}


_IOT_HUB: IoTHub | None = None


def get_iot_hub() -> IoTHub:
    global _IOT_HUB
    if _IOT_HUB is None:
        _IOT_HUB = IoTHub()
    return _IOT_HUB
