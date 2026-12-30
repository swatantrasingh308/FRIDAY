import json
import os
import platform
import sys
import threading
from pathlib import Path

from core.security import atomic_write_json, user_data_dir

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
CONFIG_FILE = CONFIG_DIR / "api_keys.json"
_CFG_LOCK   = threading.RLock()

def _default_os_name() -> str:
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )

def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

def config_exists() -> bool:
    return CONFIG_FILE.exists() or bool(get_gemini_key())

def _read_json_safe(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _write_config(data: dict) -> None:
    with _CFG_LOCK:
        ensure_config_dir()
        atomic_write_json(CONFIG_FILE, data, indent=2)

def save_api_keys(gemini_api_key: str, os_system: str | None = None) -> None:
    key = (gemini_api_key or "").strip()
    if not key:
        return
    stored_secure = False
    try:
        from core.secret_store import set_secret
        stored_secure = set_secret("gemini_api_key", key)
    except Exception:
        stored_secure = False

    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        if os_system:
            data["os_system"] = os_system.strip().lower()
        elif not data.get("os_system"):
            data["os_system"] = _default_os_name()

        if stored_secure:
            # Keep non-secret config in JSON; store secret in OS Credential Manager + DPAPI
            data["gemini_api_key_store"] = "keyring+dpapi"
            data.pop("gemini_api_key", None)
        else:
            data["gemini_api_key"] = key

        _write_config(data)

    # Refresh in-memory cache in core.gemini immediately
    try:
        if "core.gemini" in sys.modules:
            sys.modules["core.gemini"].api_key(refresh=True)
    except Exception:
        pass

def load_api_keys() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"❌ Failed to load api_keys.json: {e}")
        return {}

def get_gemini_key() -> str | None:
    """Resolve Gemini API key across keyring, DPAPI user store, api_keys.json, and env."""
    try:
        from core.secret_store import get_secret, set_secret
        k = get_secret("gemini_api_key")
        if k:
            return k.strip()
    except Exception:
        set_secret = None  # type: ignore

    # Fallback 1: local config/api_keys.json
    local_key = (load_api_keys().get("gemini_api_key") or "").strip()
    if local_key:
        # Auto-sync into keyring + DPAPI so future builds/restarts never lose it
        try:
            from core.secret_store import set_secret as _set_sec
            _set_sec("gemini_api_key", local_key)
        except Exception:
            pass
        return local_key

    # Fallback 2: environment variables
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        ev = (os.environ.get(env_name) or "").strip()
        if ev:
            return ev

    # Fallback 3: user-profile fallback config (e.g. from prior source/packaged install)
    alt = _read_json_safe(user_data_dir() / "api_keys.json").get("gemini_api_key")
    if isinstance(alt, str) and alt.strip():
        return alt.strip()
    return None

def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key.strip()) >= 12)


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'F.R.I.D.A.Y.' if not set."""
    return load_api_keys().get("assistant_name", "F.R.I.D.A.Y.") or "F.R.I.D.A.Y."


def get_owner_name() -> str:
    """Return the configured owner name, defaulting to DIMISI TECHNOLOGIES PVT LTD."""
    return (load_api_keys().get("owner_name") or DEFAULT_OWNER).strip() or DEFAULT_OWNER


def save_owner_name(owner_name: str) -> None:
    """Persist the owner name to config."""
    _patch_config(owner_name=(owner_name or "").strip() or DEFAULT_OWNER)


def get_user_name() -> str:
    """Return the configured user name for addressing."""
    return load_api_keys().get("user_name", "")


def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Persist assistant name and user name to config."""
    _patch_config(
        assistant_name=assistant_name.strip() or "F.R.I.D.A.Y.",
        user_name=user_name.strip(),
    )


# ── Assistant voice ──────────────────────────────────────────────────────────
# Gemini Live prebuilt voices. Names are proper nouns — identical in every
# language, so this list is safe to show verbatim in any locale.
AVAILABLE_VOICES = ["Kore", "Aoede", "Charon", "Puck", "Fenrir"]
DEFAULT_VOICE    = "Kore"
DEFAULT_OWNER    = "DIMISI TECHNOLOGIES PVT LTD"


def get_voice() -> str:
    """Return the configured Live voice, falling back to the default if unset
    or if the stored value is not a voice we recognise."""
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in AVAILABLE_VOICES else DEFAULT_VOICE


def save_voice(voice_name: str) -> None:
    """Persist the chosen Live voice. Unknown names collapse to the default so a
    bad value can never reach the API and break the session."""
    v = (voice_name or "").strip()
    _patch_config(voice_name=v if v in AVAILABLE_VOICES else DEFAULT_VOICE)


def get_wake_word_enabled() -> bool:
    """Whether local wake-word gating is on (assistant sleeps until 'Hey Jarvis (pretrained wake model)')."""
    return load_api_keys().get("wake_word_enabled", False)


def save_wake_word_enabled(enabled: bool) -> None:
    _patch_config(wake_word_enabled=bool(enabled))


def get_push_to_talk_enabled() -> bool:
    """Hold-a-key-to-speak. When on, the mic is closed unless the chord is held."""
    return load_api_keys().get("push_to_talk_enabled", False)


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", enabled)


HUD_STYLES = ("face", "core")


def get_hud_style() -> str:
    """Which centrepiece the HUD draws: the animated head, or the reactor core.

    Taste, not capability — both render in the same software painter and cost
    about the same. Defaults to the head because that is what DIMISI TECHNOLOGIES PVT LTD shipped
    with; anyone who preferred the older look can switch back in ⚙ and the
    choice survives a restart.
    """
    v = str(load_api_keys().get("hud_style", "face")).strip().lower()
    return v if v in HUD_STYLES else "face"


def save_hud_style(style: str) -> None:
    s = str(style or "").strip().lower()
    _save_flag("hud_style", s if s in HUD_STYLES else "face")


def get_reduced_effects() -> bool:
    """Whether lightweight visual mode is enabled for lower-end systems."""
    return bool(load_api_keys().get("reduced_effects", False))


def save_reduced_effects(enabled: bool) -> None:
    _save_flag("reduced_effects", bool(enabled))


# ── Live-session tuning ──────────────────────────────────────────────────────
# Everything here is optional and has a working default, so an untouched
# config behaves exactly like a configured one. Each value is also a way out:
# if a future model dislikes one of these, set it back and nothing else changes.

def get_thinking_enabled() -> bool:
    """Whether the Live model may spend tokens thinking before it answers.

    Off by default. A voice assistant is judged on how fast it starts talking,
    and the reasoning that actually needs deliberation in this app is delegated
    to the planning tools, which run on a separate non-Live model.
    """
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", enabled)


def get_turn_tuning() -> dict:
    """How eagerly the server decides you have stopped speaking.

    OFF by default, and that default was earned. Cutting turns shorter looks
    like a free speed win and is not: proactive audio has to judge whether an
    utterance was even addressed to the assistant, and a turn clipped early
    gives it less to judge, so it stays quiet — and the reply to your first
    sentence only arrives once your second one has given it enough context.
    That reads as the assistant being a turn behind, which is far worse than
    the fraction of a second the tuning saves.

    Turn it on with "turn_tuning": {"enabled": true} if your own microphone and
    speaking pace suit it. `silence_ms` is the one that is felt: the pause the
    server sits through before accepting your turn is over.
    """
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    return {
        "enabled":    bool(cfg.get("enabled", True)),
        "silence_ms": _int("silence_ms", 480, 200, 3000),
        "prefix_ms":  _int("prefix_ms", 140, 0, 1000),
        # "default" avoids clipping brief pauses mid-sentence while 480 ms feels noticeably snappier.
        "end_sensitivity":   str(cfg.get("end_sensitivity", "default")).lower(),
        "start_sensitivity": str(cfg.get("start_sensitivity", "high")).lower(),
    }


def save_turn_tuning(values: dict) -> None:
    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        cur = data.get("turn_tuning")
        cur = dict(cur) if isinstance(cur, dict) else {}
        cur.update(values or {})
        data["turn_tuning"] = cur
        _write_config(data)


def get_proactive_audio_enabled() -> bool:
    """Whether the model gets to decide an utterance was not aimed at it and
    stay quiet.

    On by default — it is what stops the assistant answering the room. But it
    is also the first thing to switch off if replies ever seem to arrive a turn
    late: what looks like lag is usually the model having judged your previous
    sentence as not addressed to it, and only changing its mind once the next
    one arrives.
    """
    return bool(load_api_keys().get("proactive_audio", True))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", enabled)


MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")


def get_media_resolution() -> str:
    """How finely the model tokenises the screenshots and camera frames it is
    sent. 'medium' keeps on-screen text readable at a fraction of the tokens a
    full-resolution frame costs; 'low' is cheaper still but starts losing small
    text, which is most of what screen captures are for."""
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


def _save_flag(key: str, value) -> None:
    """Read-modify-write one key without disturbing the rest of the config."""
    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        data[key] = bool(value) if isinstance(value, bool) else value
        _write_config(data)


def get_brief_enabled() -> bool:
    return load_api_keys().get("morning_brief_enabled", True)


def save_brief_enabled(enabled: bool) -> None:
    _patch_config(morning_brief_enabled=bool(enabled))


# ── Audio devices ────────────────────────────────────────────────────────────
# Stored as device NAMES, not sounddevice indices. Indices shift every time a
# USB device is plugged in or removed, so a saved index silently starts pointing
# at a different microphone. The empty string means "system default", which is
# both the factory setting and what an unresolvable saved device falls back to —
# so unplugging a headset degrades to the built-in speakers instead of crashing.

def _patch_config(**fields) -> None:
    """Atomic read-modify-write one or more keys in api_keys.json."""
    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        data.update(fields)
        _write_config(data)


def get_input_device() -> str:
    """Microphone device name, or '' for the system default."""
    return (load_api_keys().get("input_device", "") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    """Speaker device name, or '' for the system default."""
    return (load_api_keys().get("output_device", "") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


def get_plugin_enabled(plugin_name: str) -> bool:
    """Plugins are enabled by default the moment they're discovered (opt-out model)."""
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)


# ── Per-plugin settings ("tokens" / connection details) ───────────────────────
# Generic store so a plugin can declare its own config fields (PLUGIN_SETTINGS)
# and the settings UI renders + persists them WITHOUT any core edit — keeping the
# drop-in model intact. Values live under plugin_config[<namespace>][<key>].
# A namespace defaults to the plugin name, but a suite of plugins (e.g. the
# several printer plugins) can share ONE namespace.
def get_plugin_config(namespace: str) -> dict:
    """All stored values for a namespace (empty dict if none set yet)."""
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_plugin_setting(namespace: str, key: str, default=None):
    """A single value from a namespace, or `default` if unset."""
    return get_plugin_config(namespace).get(key, default)


def save_plugin_config(namespace: str, values: dict) -> None:
    """Merge `values` into a namespace's stored config atomically."""
    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        pc = data.get("plugin_config")
        if not isinstance(pc, dict):
            pc = {}
        cur = pc.get(namespace)
        if not isinstance(cur, dict):
            cur = {}
        cur.update(values)
        pc[namespace] = cur
        data["plugin_config"] = pc
        _write_config(data)


def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        plugins_cfg = data.get("plugins_enabled")
        if not isinstance(plugins_cfg, dict):
            plugins_cfg = {}
        plugins_cfg[plugin_name] = enabled
        data["plugins_enabled"] = plugins_cfg
        _write_config(data)


# ── Customizable Voice Profiles ──────────────────────────────────────────────

DEFAULT_VOICE_PROFILES: dict[str, dict] = {
    "commander": {
        "name": "Commander",
        "live_voice": "Kore",
        "offline_engine": "edgetts",
        "offline_voice": "en-US-JennyNeural",
        "speech_rate": 1.0,
        "pitch_shift": 0.0,
        "tone_style": "direct",
        "verbosity": "concise",
        "language_hint": "auto",
    },
    "mentor": {
        "name": "Calm Mentor",
        "live_voice": "Aoede",
        "offline_engine": "edgetts",
        "offline_voice": "en-US-JennyNeural",
        "speech_rate": 0.95,
        "pitch_shift": 0.0,
        "tone_style": "warm",
        "verbosity": "balanced",
        "language_hint": "auto",
    },
    "rapid": {
        "name": "Fast Ops",
        "live_voice": "Kore",
        "offline_engine": "edgetts",
        "offline_voice": "en-IN-NeerjaNeural",
        "speech_rate": 1.12,
        "pitch_shift": 0.0,
        "tone_style": "analytical",
        "verbosity": "concise",
        "language_hint": "auto",
    },
    "bilingual": {
        "name": "Hindi / Hinglish",
        "live_voice": "Aoede",
        "offline_engine": "edgetts",
        "offline_voice": "hi-IN-SwaraNeural",
        "speech_rate": 1.0,
        "pitch_shift": 0.0,
        "tone_style": "friendly",
        "verbosity": "balanced",
        "language_hint": "hinglish",
    },
}


def get_voice_profiles() -> dict[str, dict]:
    profiles = {k: dict(v) for k, v in DEFAULT_VOICE_PROFILES.items()}
    saved = load_api_keys().get("voice_profiles")
    if isinstance(saved, dict):
        for pid, pcfg in saved.items():
            if isinstance(pcfg, dict):
                key = str(pid).strip().lower()
                base = dict(profiles.get(key, DEFAULT_VOICE_PROFILES["commander"]))
                base.update(pcfg)
                profiles[key] = base
    return profiles


def get_active_voice_profile_id() -> str:
    pid = str(load_api_keys().get("active_voice_profile", "commander") or "commander").strip().lower()
    return pid if pid in get_voice_profiles() else "commander"


def get_active_voice_profile() -> dict:
    profiles = get_voice_profiles()
    pid = get_active_voice_profile_id()
    prof = dict(profiles.get(pid, DEFAULT_VOICE_PROFILES["commander"]))
    prof["id"] = pid
    # Honor direct voice_name override if set independently
    explicit_voice = load_api_keys().get("voice_name")
    if explicit_voice in AVAILABLE_VOICES and pid == "commander":
        prof["live_voice"] = explicit_voice
    return prof


def save_voice_profile(profile_id: str, settings: dict, activate: bool = True) -> dict:
    pid = "".join(ch for ch in str(profile_id or "custom").strip().lower() if ch.isalnum() or ch in ("_", "-")) or "custom"
    profiles = get_voice_profiles()
    merged = dict(profiles.get(pid, DEFAULT_VOICE_PROFILES["commander"]))
    for k in ("name", "live_voice", "offline_engine", "offline_voice",
              "speech_rate", "pitch_shift", "tone_style", "verbosity", "language_hint"):
        if k in (settings or {}):
            merged[k] = settings[k]
    if merged.get("live_voice") not in AVAILABLE_VOICES:
        merged["live_voice"] = DEFAULT_VOICE
    try:
        merged["speech_rate"] = max(0.6, min(1.8, float(merged.get("speech_rate", 1.0))))
    except (TypeError, ValueError):
        merged["speech_rate"] = 1.0
    try:
        merged["pitch_shift"] = max(-6.0, min(6.0, float(merged.get("pitch_shift", 0.0))))
    except (TypeError, ValueError):
        merged["pitch_shift"] = 0.0

    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        vp = data.get("voice_profiles")
        if not isinstance(vp, dict):
            vp = {}
        vp[pid] = merged
        data["voice_profiles"] = vp
        if activate:
            data["active_voice_profile"] = pid
            data["voice_name"] = merged["live_voice"]
        _write_config(data)
    return {**merged, "id": pid}


def set_active_voice_profile(profile_id: str) -> dict:
    pid = str(profile_id or "").strip().lower()
    profiles = get_voice_profiles()
    if pid not in profiles:
        pid = "commander"
    prof = profiles[pid]
    _patch_config(
        active_voice_profile=pid,
        voice_name=prof.get("live_voice", DEFAULT_VOICE) if prof.get("live_voice") in AVAILABLE_VOICES else DEFAULT_VOICE,
    )
    return {**prof, "id": pid}


def delete_voice_profile(profile_id: str) -> bool:
    pid = str(profile_id or "").strip().lower()
    if pid in DEFAULT_VOICE_PROFILES:
        return False
    with _CFG_LOCK:
        data = _read_json_safe(CONFIG_FILE)
        vp = data.get("voice_profiles")
        if not isinstance(vp, dict) or pid not in vp:
            return False
        vp.pop(pid, None)
        data["voice_profiles"] = vp
        if data.get("active_voice_profile") == pid:
            data["active_voice_profile"] = "commander"
        _write_config(data)
    return True


# ── Offline / Performance / Translation Preferences ──────────────────────────

def get_offline_mode() -> bool:
    return bool(load_api_keys().get("offline_only", False))


def save_offline_mode(enabled: bool) -> None:
    _patch_config(offline_only=bool(enabled))


def get_auto_perf_tuning() -> bool:
    return bool(load_api_keys().get("auto_perf_tuning", True))


def save_auto_perf_tuning(enabled: bool) -> None:
    _patch_config(auto_perf_tuning=bool(enabled))


def get_translation_target() -> str:
    return str(load_api_keys().get("translation_target", "en") or "en").strip()


def save_translation_target(lang: str) -> None:
    _patch_config(translation_target=str(lang or "en").strip() or "en")


def get_preferred_language() -> str:
    """Explicit preferred greeting/response language configured for Master (e.g. 'English', 'Hindi')."""
    return str(load_api_keys().get("preferred_language", "") or "").strip()


def save_preferred_language(lang: str) -> None:
    _patch_config(preferred_language=str(lang or "").strip())


# ── Taskbar Cursor Control, Cloud Sync, Biometrics & Meet Host ───────────────

def get_allow_taskbar_mouse_control() -> bool:
    return bool(load_api_keys().get("allow_taskbar_mouse_control", True))


def get_full_mouse_control() -> bool:
    return bool(load_api_keys().get("full_mouse_control", True))


def save_full_mouse_control(enabled: bool) -> None:
    _patch_config(full_mouse_control=bool(enabled))


def get_audio_writer_mode() -> str:
    """'dedicated' (default callback-free dedicated writer thread) or 'legacy' (rollback)."""
    v = str(load_api_keys().get("audio_writer_mode", "dedicated") or "dedicated").strip().lower()
    return v if v in ("dedicated", "legacy") else "dedicated"


def get_audio_prime_ms() -> float:
    """Initial jitter-reserve priming in ms before starting a reply (default 200 ms, adaptive)."""
    try:
        v = float(load_api_keys().get("audio_prime_ms", 200.0))
        return max(0.0, min(400.0, v))
    except Exception:
        return 200.0


def get_mic_dsp_enabled() -> bool:
    """Enable 80 Hz high-pass, adaptive noise gate, and soft AGC on microphone input."""
    return bool(load_api_keys().get("mic_dsp_enabled", True))


def save_allow_taskbar_mouse_control(enabled: bool) -> None:
    _patch_config(allow_taskbar_mouse_control=bool(enabled))


def get_biometric_gate_enabled() -> bool:
    return bool(load_api_keys().get("biometric_gate_enabled", False))


def save_biometric_gate_enabled(enabled: bool) -> None:
    _patch_config(biometric_gate_enabled=bool(enabled))


def get_cloud_sync_config() -> dict:
    raw = load_api_keys().get("cloud_sync", {})
    base = {"provider": "onedrive_local", "enabled": False, "encrypt": True, "auto_sync": False, "remote_url": ""}
    if isinstance(raw, dict):
        base.update(raw)
    return base


def save_cloud_sync_config(updates: dict) -> dict:
    cur = get_cloud_sync_config()
    if isinstance(updates, dict):
        cur.update(updates)
    _patch_config(cloud_sync=cur)
    return cur


def get_meet_host_config() -> dict:
    raw = load_api_keys().get("meet_host", {})
    base = {
        "enabled": False,
        "auto_greet": True,
        "auto_voice_reply": True,
        "auto_chat_reply": False,
        "default_slot_min": 20,
        "host_persona": "Warm Interview Host",
        "schedule_path": "",
    }
    if isinstance(raw, dict):
        base.update(raw)
    return base


def save_meet_host_config(updates: dict) -> dict:
    cur = get_meet_host_config()
    if isinstance(updates, dict):
        cur.update(updates)
    _patch_config(meet_host=cur)
    return cur


# ── Continuous Screen Vision (Master-Permission Gated) ───────────────────────

def get_continuous_screen_allowed() -> bool:
    """True only when Master has explicitly allowed F.R.I.D.A.Y. continuous screen vision."""
    return bool(load_api_keys().get("allow_continuous_screen", False))


def save_continuous_screen_allowed(enabled: bool) -> None:
    _patch_config(allow_continuous_screen=bool(enabled))
