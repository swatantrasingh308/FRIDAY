"""Customizable Voice Profile management tool (`voice_profile`)."""

from __future__ import annotations

import json

from memory.config_manager import (
    AVAILABLE_VOICES,
    delete_voice_profile,
    get_active_voice_profile,
    get_voice_profiles,
    save_voice_profile,
    set_active_voice_profile,
)


def voice_profile(parameters: dict | None = None, player=None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "list") or "list").strip().lower()

    if action == "list":
        profs = get_voice_profiles()
        active = get_active_voice_profile()
        return json.dumps({
            "active_id": active["id"],
            "available_live_voices": AVAILABLE_VOICES,
            "profiles": profs,
        }, indent=2)

    if action == "select":
        pid = str(params.get("profile_id", "") or "").strip()
        if not pid:
            return "Provide 'profile_id' (e.g., commander, mentor, rapid, bilingual)."
        prof = set_active_voice_profile(pid)
        cb = getattr(player, "on_voice_change", None) if player else None
        if callable(cb):
            try:
                cb()
            except Exception:
                pass
        return f"Voice profile switched to '{prof['name']}' (live_voice={prof['live_voice']}, rate={prof['speech_rate']})."

    if action in ("create", "update", "save"):
        pid = str(params.get("profile_id", "custom") or "custom").strip()
        settings = {}
        for k in ("name", "live_voice", "offline_voice", "speech_rate", "pitch_shift",
                  "tone_style", "verbosity", "language_hint"):
            if k in params and params[k] not in (None, ""):
                settings[k] = params[k]
        prof = save_voice_profile(pid, settings, activate=bool(params.get("activate", True)))
        cb = getattr(player, "on_voice_change", None) if player else None
        if callable(cb) and params.get("activate", True):
            try:
                cb()
            except Exception:
                pass
        return f"Saved voice profile '{prof['id']}' ({prof['name']}, voice={prof['live_voice']}, rate={prof['speech_rate']})."

    if action == "delete":
        pid = str(params.get("profile_id", "") or "").strip()
        if delete_voice_profile(pid):
            return f"Deleted custom voice profile '{pid}'."
        return f"Could not delete '{pid}' (built-in profiles cannot be deleted)."

    return "Unknown action. Use: list | select | save | delete."


TOOL = {
    "name": "voice_profile",
    "description": (
        "List, select, create, customize, or delete F.R.I.D.A.Y. voice profiles (controls Live voice, "
        "offline TTS voice, speaking speed, tone style, and verbosity)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["list", "select", "save", "delete"]},
            "profile_id": {"type": "STRING", "description": "Profile ID (e.g. commander, mentor, rapid, bilingual, or custom name)"},
            "name": {"type": "STRING", "description": "Display name"},
            "live_voice": {"type": "STRING", "description": "Charon | Puck | Kore | Fenrir | Aoede"},
            "speech_rate": {"type": "NUMBER", "description": "Speaking rate multiplier 0.6..1.8"},
            "tone_style": {"type": "STRING", "description": "direct | warm | analytical | friendly"},
            "verbosity": {"type": "STRING", "description": "concise | balanced | detailed"},
            "activate": {"type": "BOOLEAN", "description": "Activate profile immediately (default true)"},
        },
        "required": ["action"],
    },
    "handler": voice_profile,
}
