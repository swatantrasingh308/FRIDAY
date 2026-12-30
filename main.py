import platform as _platform
import subprocess as _subprocess

# ── Nuclear: force CREATE_NO_WINDOW on EVERY subprocess call on Windows ───────
# This patches Popen itself, so no per-file flag is needed anywhere.
if _platform.system() == "Windows":
    _OrigPopen = _subprocess.Popen

    class _Popen(_OrigPopen):
        def __init__(self, args, **kw):
            kw["creationflags"] = kw.get("creationflags", 0) | _subprocess.CREATE_NO_WINDOW
            kw.pop("startupinfo", None)   # drop any stale/shared STARTUPINFO
            super().__init__(args, **                       kw)

    _subprocess.Popen = _Popen


# ── Console must survive non-UTF-8 code pages ────────────────────────────────
# Every status line in this file carries an emoji, and on a legacy Windows
# console the active code page is the system one — cp1254 in Turkey, cp1251 in
# Russia, cp932 in Japan. Printing an emoji there raises UnicodeEncodeError, and
# because most of these prints sit inside the receive loop it takes the session
# down on startup. Reconfiguring to UTF-8 with a replacement fallback costs
# nothing and makes the app launch the same way in every locale.
import sys as _sys

# Fast-path child process: native WebView2 F.R.I.D.A.Y. desktop window (no web browser)
if "--friday-webview" in _sys.argv:
    _idx = _sys.argv.index("--friday-webview")
    if _idx + 1 < len(_sys.argv):
        from ui_friday_web import run_webview_window
        raise SystemExit(run_webview_window(_sys.argv[_idx + 1], fullscreen="--fullscreen" in _sys.argv))

for _stream in ("stdout", "stderr"):
    try:
        _s = getattr(_sys, _stream, None)
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass          # pythonw / redirected pipes / anything exotic — never fatal

# ─────────────────────────────────────────────────────────────────────────────

import asyncio
import builtins
import re
import threading
import time
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

import sounddevice as sd
import numpy as np
from google import genai
from google.genai import types
from ui import FridayUI
from memory.memory_manager import (
    load_memory, update_memory, format_memory_for_prompt,
    save_session_summary,
    save_session_checkpoint, format_checkpoint_for_prompt,
    search_memory, set_trim_notifier,
)

# The file-backed tools (open_app, web_search, browser_control, …) are no longer
# imported or declared here — they self-describe via a TOOL dict in their own
# actions/*.py file and are auto-discovered by core.action_loader at startup.
# Only tools that are tied to live-session state stay inline in this file
# (screen_process, close_camera, save_memory, manage_monitor, shutdown_friday,
# system_status).
from actions.screen_processor  import _capture_camera, _capture_screen
from actions.system_monitor    import SystemMonitor, get_system_status
from actions.proactive         import ProactiveEngine
from actions.background_monitor import (
    add_monitor, remove_monitor, list_monitors, check_all as monitor_check_all,
)
from memory.config_manager     import (
    AVAILABLE_VOICES,
    get_active_voice_profile,
    get_audio_prime_ms, get_audio_writer_mode,
    get_brief_enabled, get_continuous_screen_allowed, get_media_resolution, get_offline_mode,
    get_proactive_audio_enabled, get_push_to_talk_enabled, get_thinking_enabled,
    get_translation_target, get_turn_tuning, get_voice,
    get_wake_word_enabled, save_continuous_screen_allowed, save_wake_word_enabled,
    get_input_device, get_output_device,
)
from core.conversation_archive import (
    ConversationSessionRecorder,
    format_conversations_for_recall,
    format_recent_conversations_context,
)
from core.screen_watch import (
    can_capture_continuous_screen,
    compute_frame_signature,
    frames_differ,
)
from core.plugin_loader        import discover_plugins
from core                      import undo as undo_stack
from core                      import confirm as confirm_gate
from core                      import audio_devices
from core.audio_playback       import DedicatedAudioWriter
from core.action_loader        import discover_actions
from core.echo                 import EchoGuard
from core.viseme               import VisemeStream
from core.wake_word            import (
    WakeWordDetector, is_ready as wake_is_ready, install_and_download as wake_install,
)
try:
    from intelligence.engine import get_intelligence
except Exception:
    get_intelligence = None


_EXCEPTION_GROUP = getattr(builtins, "BaseExceptionGroup", ())


class _CompatTaskGroup:
    """Small TaskGroup fallback for Python 3.10, where TaskGroup is absent."""

    def __init__(self):
        self._tasks = []

    async def __aenter__(self):
        return self

    def create_task(self, coro):
        task = asyncio.create_task(coro)
        self._tasks.append(task)
        return task

    async def __aexit__(self, exc_type, exc, tb):
        if exc is not None:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            return False

        done, pending = await asyncio.wait(
            self._tasks, return_when=asyncio.FIRST_EXCEPTION
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
        return False


_TaskGroup = getattr(asyncio, "TaskGroup", _CompatTaskGroup)

# How long the assistant stays awake with no user speech before it auto-sleeps
# again (wake-word mode only).
WAKE_SLEEP_TIMEOUT = 120.0   # seconds (2 minutes)
STARTUP_GREETING = "Hello Swat, what's up for today? How can I help you?"

def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"
LIVE_MODEL          = "models/gemini-3.1-flash-live-preview"
CHANNELS            = 1
SEND_SAMPLE_RATE    = 16000 
RECEIVE_SAMPLE_RATE = 24000
CHUNK_SIZE          = 512   # 32 ms input blocks @ 16 kHz (faster speech turnaround than 64 ms)

# RMS below which 16-bit PCM is treated as room silence; above _LEVEL_FULL it
# reads as a full-height waveform. Tuned so ordinary speech lands mid-range and
# the bars still move for a quiet talker — language- and device-independent.
_LEVEL_FLOOR = 60.0
_LEVEL_FULL  = 2600.0


def _pcm_level(samples) -> float:
    """Map a block of int16 PCM samples to a 0.0–1.0 loudness level for the HUD
    waveform. Returns 0.0 on empty/invalid input so it can never raise."""
    try:
        x = np.asarray(samples, dtype=np.float32)
        if x.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(x * x)))
    except Exception:
        return 0.0
    if rms <= _LEVEL_FLOOR:
        return 0.0
    return min(1.0, (rms - _LEVEL_FLOOR) / (_LEVEL_FULL - _LEVEL_FLOOR))


# ── Viseme extraction ─────────────────────────────────────────────────────────
# The avatar's mouth used to be driven by one RMS value per ~200 ms write batch,
# which is five updates a second averaged over a fifth of a second — it could
# only ever flap. These read the *shape* of each 20 ms slice straight from the
# spectrum of the audio being played, so no transcript, no forced alignment and
# no language assumption: it works the same for Turkish and English.
#
# Two numbers come out. Openness tracks the first formant — F1 climbs as the jaw
# drops, so /a/ reads open and /i/ or /u/ read closed. Width tracks the second —
# F2 is high for spread vowels (/i/, /e/) and low for rounded ones (/u/, /o/).
# Extra time beyond the device's reported output latency before the microphone
# is trusted again: covers room decay and the speaker's own settling.
_TAIL_MARGIN = 0.25

_VIS_WIN = 1024        # ~43 ms analysis window at 24 kHz: enough for formants
_VIS_HOP = 480         # 20 ms between frames, i.e. 50 shapes a second

# Delay from handing the first bytes of a reply to an already-running output
# stream to hearing them: one callback period, plus whatever the DAC adds.
_FIRST_SOUND = CHUNK_SIZE / RECEIVE_SAMPLE_RATE      # ~43 ms
# How far past the device's own buffer the mouth's timeline may drift before it
# is re-anchored. The buffer is the hard limit on how much audio can be queued
# ahead, so anything beyond it plus a margin for clock error is impossible.
_CURSOR_SLACK = 0.15

# Erring early is the safe direction. A viewer tolerates a mouth that moves
# slightly before the sound far better than one that moves after it — the
# broadcast limits are about 45 ms of lag against 125 ms of lead — so where
# this is uncertain it is biased to lead.


def _pcm_visemes(samples, sr: int = 24000, new_start: int = 0):
    """Slice a PCM block into (level, openness, width) frames, one per 20 ms.

    `new_start` lets `RollingVisemeExtractor` pass prior waveform context so
    short 480-sample (20 ms) DedicatedAudioWriter chunks still get a full
    1024-sample formant FFT without returning [].
    """
    try:
        x = np.asarray(samples, dtype=np.float32)
        if x.size == 0:
            return []
        if new_start <= 0 and x.size < _VIS_WIN:
            # Pad short standalone blocks on the right so even single 20 ms
            # chunks emit a valid loudness-gated frame rather than [].
            pad = np.zeros(_VIS_WIN - x.size, dtype=np.float32)
            x = np.concatenate([x, pad])
            emit_end = min(len(samples), x.size)
        else:
            emit_end = x.size
        win = np.hanning(_VIS_WIN).astype(np.float32)
        freqs = np.fft.rfftfreq(_VIS_WIN, 1.0 / sr)
        b_f1_lo = (freqs >= 150) & (freqs < 450)     # F1 of close vowels
        b_f1_hi = (freqs >= 450) & (freqs < 1100)    # F1 of open vowels
        b_f2_bk = (freqs >= 600) & (freqs < 1300)    # F2 of rounded vowels
        b_f2_fr = (freqs >= 1700) & (freqs < 3200)   # F2 of spread vowels
        b_hiss = (freqs >= 3800) & (freqs < 8000)    # fricatives

        out = []
        start_idx = max(0, int(new_start))
        for start in range(start_idx, emit_end, _VIS_HOP):
            level = _pcm_level(x[start:min(emit_end, start + _VIS_HOP)])
            # Prefer a full centered/trailing window ending inside the newly played hop.
            win_end = min(x.size, start + _VIS_HOP)
            win_start = win_end - _VIS_WIN
            if win_start >= 0:
                seg = x[win_start:win_end]
            else:
                seg = np.concatenate([np.zeros(-win_start, dtype=np.float32), x[:win_end]])
            if level <= 0.0:
                out.append((0.0, 0.0, 0.0))
                continue
            mag = np.abs(np.fft.rfft((seg - seg.mean()) * win))
            f1l, f1h = float(mag[b_f1_lo].sum()), float(mag[b_f1_hi].sum())
            f2b, f2f = float(mag[b_f2_bk].sum()), float(mag[b_f2_fr].sum())
            hiss = float(mag[b_hiss].sum())

            openness = f1h / (f1l + f1h + 1e-6)
            width = (f2f - f2b) / (f2f + f2b + 1e-6)
            width *= (1.0 - openness) ** 0.8
            h = hiss / (f1l + f1h + f2b + f2f + hiss + 1e-6)
            openness *= 1.0 - 0.65 * min(1.0, h * 2.5)
            out.append((level,
                        float(min(1.0, max(0.0, openness))),
                        float(min(1.0, max(-1.0, width)))))
        return out
    except Exception:
        return []


class RollingVisemeExtractor:
    """Maintains a tiny tail overlap buffer so 20 ms DedicatedAudioWriter chunks
    (480 samples @ 24 kHz) always feed a full 1024-sample formant FFT window."""

    def __init__(self, win: int = _VIS_WIN, hop: int = _VIS_HOP) -> None:
        self._keep = max(0, int(win) - int(hop))
        self._tail = np.zeros(0, dtype=np.float32)
        self._turn_id: int | None = None

    def reset(self) -> None:
        self._tail = np.zeros(0, dtype=np.float32)
        self._turn_id = None

    def extract(self, pcm, sr: int = 24000, turn_id: int = 0):
        x = np.asarray(pcm, dtype=np.float32)
        if x.size == 0:
            return []
        if self._turn_id != turn_id:
            self._tail = np.zeros(0, dtype=np.float32)
            self._turn_id = turn_id
        prev_len = self._tail.size
        combined = np.concatenate([self._tail, x]) if prev_len else x
        frames = _pcm_visemes(combined, sr=sr, new_start=prev_len)
        if self._keep > 0:
            self._tail = combined[-self._keep:].copy() if combined.size > self._keep else combined.copy()
        return frames


def _describe_tools(declarations) -> str:
    """One line per capability, straight from the live tool declarations.

    Derived rather than written down: the action and plugin registries are
    discovered at startup, so whatever the user has installed is what the model
    is told it can do. Adding a plugin extends this by itself, and removing one
    stops the model from claiming an ability it no longer has.
    """
    lines = []
    for d in declarations or ():
        try:
            name = d.get("name") if isinstance(d, dict) else getattr(d, "name", None)
            desc = (d.get("description") if isinstance(d, dict)
                    else getattr(d, "description", "")) or ""
        except Exception:
            continue
        if not name:
            continue
        desc = " ".join(str(desc).split())
        lines.append(f"- {name}: {desc[:150]}" if desc else f"- {name}")
    return "\n".join(lines)


def _describe_limits(has_vision: bool, has_mic: bool) -> str:
    """The other half of self-knowledge: what is out of reach, and why.

    Derived from how the program is actually built, not from a list of refusals.
    A model that knows its boundaries stops improvising around them, and stating
    them as architecture rather than as rules keeps the answer honest in any
    language.
    """
    out = [
        "- Anything not listed above is outside your reach. Say so in one clause "
        "and offer the nearest thing you can actually do — never mime an action "
        "you cannot take, and never report a result you did not get.",
        "- You act on this machine only. You cannot reach the user's other "
        "devices, accounts or hardware except through the tools listed above.",
        "- You remember what is in the memory block and what has been said this "
        "session. Anything else you were told before is gone unless it was saved.",
    ]
    if has_vision:
        out.append(
            "- Your sight is not continuous. You see nothing until you call a "
            "vision tool, and then only that single frame at that moment — you "
            "cannot watch, monitor or notice something changing on screen.")
    else:
        out.append("- You have no sight at all in this build.")
    if has_mic:
        out.append(
            "- You have three honest mic modes: active (mic ON + voice ON), standby (voice muted; "
            "mic stays ON so you keep hearing and replying in text until 'friday wake up' / "
            "'wake up friday' / 'unmute'), and muted (hard mic off; zero audio captured and you "
            "cannot unmute it yourself). Never claim covert eavesdropping.")
    return "\n".join(out)


def _render_prompt(template: str, values: dict) -> str:
    """Fill {tokens} in the prompt template.

    A plain replace rather than str.format: the file is meant to be edited by
    hand, and a stray brace in someone's own wording must never take the app
    down at startup.
    """
    out = template or ""
    for key, val in values.items():
        out = out.replace("{" + key + "}", str(val))
    return out


def _get_api_key() -> str:
    try:
        from memory.config_manager import get_gemini_key
        k = get_gemini_key()
        if k:
            return k
    except Exception:
        pass
    try:
        with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f).get("gemini_api_key", "")
    except Exception:
        return ""


def _is_auth_key_error(err_str: str) -> bool:
    """True ONLY when Gemini explicitly reports the API key itself is invalid/rejected.
    WebSocket 1007 without an API-key message means payload/schema mismatch, NOT a bad key."""
    low = (err_str or "").lower()
    if any(tok in low for tok in (
        "api key not valid",
        "api_key_invalid",
        "invalid api key",
        "api key expired",
        "api_key_expired",
        "unauthenticated",
        "credentials are invalid",
    )):
        return True
    if "permission_denied" in low and "api key" in low:
        return True
    return False


def _load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception:
        return (
            "You are F.R.I.D.A.Y., an AI assistant owned by DIMISI TECHNOLOGIES PVT LTD. "
            "Be concise, direct, and always use the provided tools to complete tasks. "
            "Never simulate or guess results — always call the appropriate tool."
        )

_CTRL_RE = re.compile(r"<ctrl\d+>", re.IGNORECASE)

# Transcript chunks shorter than this may legitimately repeat ("evet, evet"),
# so only longer ones are treated as duplicates.
_REPEAT_MIN = 12


def _is_repeat_chunk(txt: str, buf: list) -> bool:
    """True if this transcript chunk has already been seen this turn.

    Guards against the API re-sending the tail of a response across the several
    turn_completes a tool-using turn produces.
    """
    if len(txt) < _REPEAT_MIN:
        return bool(buf) and txt == buf[-1]
    joined = " ".join(buf)
    return txt in joined

def _clean_transcript(text: str) -> str:    
    text = _CTRL_RE.sub("", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)
    return text.strip()

TOOL_DECLARATIONS = [
    # ── Inline tools ─────────────────────────────────────────────────────────
    # These stay here (rather than in an actions/*.py TOOL dict) because their
    # handling is woven into live-session state — vision capture/injection,
    # camera stream, memory writes, the monitor engine, and shutdown. All other
    # tools live in their own action file and are auto-discovered by
    # core.action_loader (see FridayLive.__init__).
    {
        "name": "system_status",
        "description": (
            "Returns real-time system metrics: CPU usage, RAM, GPU load, CPU temperature, "
            "uptime, and process count. Use when the user asks about computer performance, "
            "temperature, memory, or resource usage."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "screen_process",
        "description": (
            "Captures the screen or webcam image and lets you analyze it. "
            "MUST be called when user asks what is on screen, what you see, "
            "look at camera, analyze my screen, etc. "
            "You have NO visual ability without this tool. "
            "After the image is captured it is sent directly to you — describe what you see and answer the user's question. "
            "When using camera: the live view stays open until user says close it or calls close_camera."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "close_camera",
        "description": (
            "Closes the live camera view shown on screen. "
            "Call when the user says (in ANY language): close camera, stop camera, "
            "turn off camera, that's creepy, etc."
        ),
        "parameters": {"type": "OBJECT", "properties": {}, "required": []}
    },
    {
        "name": "manage_monitor",
        "description": (
            "Add, remove, or list background monitoring topics. "
            "F.R.I.D.A.Y. checks these topics once a day and alerts the user when there is a new development. "
            "Use 'add' when the user says 'monitor X', 'track X', 'follow X'. "
            "Use 'remove' when the user says 'stop monitoring X'. "
            "Use 'list' when the user asks what is being monitored. "
            "Do NOT add crypto, financial, or trading topics."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type":        "STRING",
                    "description": "add | remove | list",
                },
                "topic": {
                    "type":        "STRING",
                    "description": "Topic to monitor or stop monitoring (e.g. 'space exploration', 'AI news')",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "shutdown_friday",
        "description": (
            "Shuts down the assistant completely. "
            "Call this when the user expresses intent to end the conversation, "
            "close the assistant, say goodbye, or stop F.R.I.D.A.Y.. "
            "The user can say this in ANY language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "save_memory",
        "description": (
            "Save a personal fact to local long-term memory ONLY when the user explicitly "
            "asks you to remember, save, or learn it. Do not infer permission from a "
            "personal detail or save from ordinary conversation. "
            "Do NOT announce that you are saving — just call it silently after the explicit request. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Fatih, pizza, older sister)"},
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "recall_memory",
        "description": (
            "Look up a fact you have stored about the user but which is NOT in "
            "the memory block of your system prompt. "
            "The prompt lists the keys it did not have room for under "
            "'[ALSO REMEMBERED]' — if the user asks about anything named there, "
            "call this FIRST. "
            "Also call it before saying you do not know something personal, and "
            "when the user asks what you remember about them (leave query empty "
            "for everything). "
            "This is a local file search: it is instant and costs nothing."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "Keyword to search for — a name, a topic, a category "
                        "(e.g. 'ayse', 'coffee', 'projects'). "
                        "Leave empty to list everything stored."
                    ),
                },
            },
            "required": [],
        },
    },
    {
        "name": "recall_conversations",
        "description": (
            "Search and retrieve past conversations from timestamped JSON archives "
            "and saved conversation notes. Call this whenever Master asks to be "
            "reminded about previous conversations, what you talked about earlier, "
            "yesterday, on a specific date, or about a past topic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Topic keyword, 'today', 'yesterday', or YYYY-MM-DD date. Leave empty for recent conversations.",
                },
                "limit": {
                    "type": "INTEGER",
                    "description": "Maximum archived conversations to return (default 4).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "set_screen_watch",
        "description": (
            "Enable or disable continuous live screen viewing when Master explicitly "
            "allows or revokes permission (e.g. 'I allow you to see my screen at all times', "
            "'watch my screen continuously', or 'stop watching my screen')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "enabled": {
                    "type": "BOOLEAN",
                    "description": "True when Master grants ongoing permission to see the screen; False to stop.",
                },
                "reason": {
                    "type": "STRING",
                    "description": "Optional brief note describing Master's instruction.",
                },
            },
            "required": ["enabled"],
        },
    },
    {
        "name": "set_mic_mode",
        "description": (
            "Switch F.R.I.D.A.Y.'s voice/mic mode. Use mode='standby' to mute ONLY your "
            "spoken voice output while keeping the microphone ON (so you still hear everything "
            "and answer in Activity Log text). Use mode='active' ONLY when transitioning from "
            "'standby' back to speaking aloud (e.g. 'friday wake up', 'wake up friday', 'unmute'). "
            "Use mode='muted' for hard microphone off. Never use this to unmute a hard-muted mic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "mode": {
                    "type": "STRING",
                    "description": "Target mode: 'active' (from standby only), 'standby' (voice muted, mic ON), or 'muted' (hard mic off).",
                },
            },
            "required": ["mode"],
        },
    },
    {
        "name": "briefing_notes",
        "description": (
            "Manage explicit, visibly-indicated Briefing Notes mode (always shown on screen "
            "as BRIEFING ON — never hidden while muted). Reading notes ALWAYS requires fresh "
            "Master verification via Windows Hello Face/Fingerprint."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "One of: 'start', 'stop', 'read', 'clear', 'status'.",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "undo",
        "description": (
            "Reverse the last change YOU made to this computer — a file you "
            "moved, renamed, created or wrote, or a setting you changed such as "
            "volume, brightness, dark mode or WiFi. "
            "Call this whenever the user says undo, revert, take it back, put it "
            "back, cancel that, or tells you that you did the wrong thing, in ANY "
            "language. "
            "Use action='list' when they ask what can be undone. "
            "This only covers your own actions — it is not the Ctrl+Z of whatever "
            "application is on screen (that is computer_settings with action 'undo')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "undo (default) — reverse the last change | list — show what can be undone",
                },
            },
            "required": [],
        },
    },
]

class _ReconnectSignal(Exception):
    """Raised inside the session TaskGroup to force a clean, voluntary reconnect
    (e.g. the user picked a new voice — the voice is fixed at connect time, so
    the session must be rebuilt).

    Carries `keep_context`: True for an ordinary rebuild, where the stored
    resumption handle is replayed and the conversation continues; False when the
    new session must genuinely start clean (see the voice-change note in
    _on_voice_change)."""

    def __init__(self, keep_context: bool = True):
        super().__init__()
        self.keep_context = keep_context


def _is_reconnect_signal(exc: BaseException) -> bool:
    """True if `exc` is a _ReconnectSignal, or a(n) (Base)ExceptionGroup that
    wraps one — TaskGroup bundles child exceptions into a group."""
    if isinstance(exc, _ReconnectSignal):
        return True
    if _EXCEPTION_GROUP and isinstance(exc, _EXCEPTION_GROUP):
        return any(_is_reconnect_signal(sub) for sub in exc.exceptions)
    return False


def _parse_go_away_seconds(go_away) -> float:
    """Parse Gemini Live GoAway `time_left` into a safe float in [0.5, 30.0]."""
    raw = getattr(go_away, "time_left", None)
    if raw is None:
        return 5.0
    try:
        if isinstance(raw, (int, float)):
            val = float(raw)
        elif hasattr(raw, "total_seconds"):
            val = float(raw.total_seconds())
        elif hasattr(raw, "seconds") and hasattr(raw, "nanos"):
            val = float(raw.seconds) + float(raw.nanos) / 1e9
        else:
            s = str(raw).strip().lower()
            total = 0.0
            matched = False
            for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([hms])", s):
                matched = True
                mult = 3600.0 if unit == "h" else (60.0 if unit == "m" else 1.0)
                total += float(num) * mult
            val = total if matched else float(s)
        return max(0.5, min(30.0, val))
    except Exception:
        return 5.0


def _is_degenerate_silence_stub(pcm_bytes: bytes) -> bool:
    """True for tiny all-zero PCM stubs (e.g. 2-byte handoff packet after vision tool calls)."""
    return bool(pcm_bytes) and len(pcm_bytes) < 16 and not any(pcm_bytes)


def _keep_context_of(exc: BaseException) -> bool:
    """Read `keep_context` off a reconnect signal, unwrapping the group the
    TaskGroup put it in. Defaults to True: an unexpected shape must not silently
    wipe the conversation."""
    if isinstance(exc, _ReconnectSignal):
        return getattr(exc, "keep_context", True)
    if _EXCEPTION_GROUP and isinstance(exc, _EXCEPTION_GROUP):
        for sub in exc.exceptions:
            if _is_reconnect_signal(sub):
                return _keep_context_of(sub)
    return True


class FridayLive:
    def __init__(self, ui: FridayUI):
        self.ui             = ui
        self._asst_name     = "JARVI    S"   # updated each session from config
        self.session              = None
        self.audio_in_queue       = None
        self.out_queue            = None
        self._loop                     = None
        self._is_speaking         = False
        self._speaking_lock       = threading.Lock()
        self._phone_active        = False   # True while phone mic is streaming; pauses PC mic
        self._pending_vision       = None    # (img_bytes, mime_type, question, angle) to inject after tool response
        self._vision_cam_active    = False   # True if camera was opened for vision → auto-close after response
        self._vision_close_pending = False   # True after vision injected; next turn_complete closes camera
        self._vision_last_time     = 0.0     # monotonic time of last screen_process call (cooldown guard)
        self._vision_busy          = False   # True while a vision capture/inject cycle is in flight
        self._interrupted          = False   # True while draining audio after user interrupt
        # Transcript-driven mouth shapes for the avatar. Fed from the receive
        # loop as words arrive, drained by the playback loop against the audio.
        self._visemes              = VisemeStream()
        self._last_out_logged      = ""      # de-dupes a re-sent transcript tail
        # Push-to-talk
        self._ptt_enabled          = False
        self._ptt_held             = False
        self._ptt                  = None    # core.hotkey.PushToTalk
        self._out_level            = 0.0     # level of the audio being played right now
        self._echo                 = EchoGuard()
        # `stream.write()` returns when the buffer accepts the audio, not when the
        # speaker has finished with it, so sound is still in the room after the
        # speaking flag drops. Streaming the microphone during that gap is how an
        # assistant ends up answering itself. Measured from the device rather than
        # guessed; see _play_audio.
        self._out_latency          = 0.20    # seconds, replaced with the real value
        self._tail_until           = 0.0     # monotonic time the echo tail expires
        # Wall-clock time at which the audio written next will begin to sound.
        # The mouth is scheduled against this, never against "now": batches are
        # handed to the device far faster than they play, so "now" ran the lips
        # ahead of the words and cut every schedule short. 0 = nothing playing.
        self._play_cursor          = 0.0
        self._conn_gen             = 0
        self._active_turn_id       = 1
        self._audio_writer: DedicatedAudioWriter | None = None
        self._input_overflows      = 0
        self._go_away_pending      = False
        self._cancelled_turn_id    = 0
        self._replay_armed_next    = False
        self.ui.on_push_to_talk   = self.set_push_to_talk
        self.ui.ptt_hold          = self._on_ptt
        self.ui.on_text_command   = self._on_text_command
        self.ui.on_remote_clicked = self._make_remote_key
        self.ui.on_interrupt      = self.interrupt
        self.ui.on_voice_change   = self._on_voice_change     # voice picker → rebuild session
        self.ui.on_audio_device_change = self._on_audio_device_change

        # ── Adaptive Intelligence & Reinforcement Learning Engine ──────────
        self._intel = None
        self._active_interaction_id = ""
        self._active_tool_results: list[dict] = []
        self._emotion_tracker = None
        try:
            from core.emotional_intelligence import EmotionStateTracker
            self._emotion_tracker = EmotionStateTracker()
        except Exception:
            pass
        if get_intelligence is not None:
            try:
                self._intel = get_intelligence()
            except Exception as _ie:
                print(f"[Intelligence] ⚠️ Init skipped: {_ie}")
        self._reconnect_event: asyncio.Event | None = None
        self._reconnect_keep = True   # False → next rebuild drops the resumption handle

        # ── Session resumption ─────────────────────────────────────────
        # The server issues a resumption handle every few seconds and reissues
        # it as the conversation moves on. Before this, session_resumption was
        # switched ON in the config and the update was never read, so the handle
        # was thrown away and EVERY reconnect — a dropped packet, a voice change,
        # switching microphone — started an empty session. "Unlimited sessions"
        # leaked through exactly this hole.
        #
        # Keep the handle in RAM. A new launch starts a fresh Live session,
        # with saved conversations still available for recall on request.
        self._resume_handle: str | None = None
        self._turn_done_event: asyncio.Event | None = None
        self._dashboard     = None
        self._startup_handled  = False
        self._sys_monitor      = SystemMonitor()  # persistent cooldown state
        self._proactive        = ProactiveEngine()
        self._last_user_speech = time.monotonic()  # updated on every user utterance
        self._session_log: list[str] = []          # conversation turns for end-of-session summary
        self._continuous_screen_allowed: bool = get_continuous_screen_allowed()
        self._screen_watch_paused_reason: str = ""
        self._conv_archive = ConversationSessionRecorder(
            assistant_name=getattr(self.ui, "assistant_name", "F.R.I.D.A.Y.")
        )
        self.ui.on_continuous_screen_toggle = self._on_continuous_screen_toggle

        self._enhanced_live = True  # proactive audio; auto-disabled if the server rejects it
        self._tuned_live    = True  # turn-taking / media / thinking knobs; same fallback

        _base_dir = Path(__file__).resolve().parent
        _inline_names = {t["name"] for t in TOOL_DECLARATIONS}

        # File-backed tools: every actions/*.py with a TOOL dict, discovered the
        # same way plugins are. Reserved names = the inline tools above, so an
        # action can never shadow one.
        self._action_registry = discover_actions(
            actions_dir=_base_dir / "actions",
            reserved_names=_inline_names,
            logger=lambda msg: print(f"[Actions] {msg}"),
        )

        # Plugins must not collide with either an inline tool or a discovered action.
        _core_names = _inline_names | self._action_registry.names()
        self._plugin_registry = discover_plugins(
            plugins_dir=_base_dir / "plugins",
            core_tool_names=_core_names,
            # Console gets the full boot transcript; the activity log gets only
            # what the user has to know about. Every plugin loading correctly is
            # the expected case and does not belong in their conversation.
            logger=lambda msg: print(f"[Plugins] {msg}"),
            notify=lambda msg: self.ui.write_log(f"SYS: {msg}"),
        )
        self.ui.get_plugins = self._plugin_registry.list_for_ui
        self.ui.get_plugin_settings = self._plugin_registry.settings_schemas  # ⚙ settings tab
        self.ui.request_say = self.plugin_say   # plugins: mid-task speech channel

        # ── Wake word ────────────────────────────────────────────────────────
        # _awake gates the mic (see _listen_audio) and the background speakers.
        # It is True whenever wake word is OFF, so default behaviour is unchanged.
        self._wake_enabled     = get_wake_word_enabled()
        self._awake            = not self._wake_enabled
        self._wake_detector: WakeWordDetector | None = None
        self._wake_sleep_timeout = WAKE_SLEEP_TIMEOUT
        self._standby_stop = threading.Event()
        self._standby_thread: threading.Thread | None = None

        # Restore the saved push-to-talk preference. Doing it here rather than
        # in __init__ means the hotkey thread only exists once there is a
        # session to talk to.
        if get_push_to_talk_enabled():
            try:
                self.set_push_to_talk(True)
            except Exception as e:
                print(f"[F.R.I.D.A.Y.] ⚠ Push-to-talk unavailable: {e}")
        # UI control surface for the Wake Word settings section.
        self.ui.wake_is_ready    = wake_is_ready          # () -> bool
        self.ui.wake_get_state   = self._wake_state       # () -> dict
        self.ui.on_wake_toggle   = self._ui_wake_toggle   # (enable: bool) -> str
        self.ui.on_wake_manual   = self._ui_wake_manual   # () -> toggle awake/asleep
        self.ui.on_wake_install  = self._ui_wake_install  # () -> (ok, msg)
        self.ui.on_custom_wake_triggered = lambda: (
            print("[CustomWake] Backend wake(show_window=False)"),
            self.wake(reason="voice wake", show_window=False),
        )

        # Load saved Custom Voice Wake config off the startup thread (single audio owner).
        self._init_custom_wake_async()

        # Bind vocal speak callback for Google Meet Interview Host
        try:
            from core.meet_interview_host import get_meet_interview_host
            get_meet_interview_host().bind_callbacks(on_speak=self.speak)
        except Exception:
            pass

    def _apply_emotion_to_ui(self, emo_state: dict) -> None:
        """Forward detected human emotional state to legacy Qt avatar and WebView2 SSE."""
        if not isinstance(emo_state, dict):
            return
        emo_label = str(emo_state.get("emotion") or "calm")
        try:
            _hud = getattr(getattr(self.ui, "_win", None), "hud", None)
            _av = getattr(_hud, "_avatar", None)
            if _av is not None and hasattr(_av, "set_emotion"):
                _av.set_emotion(emo_label)
        except Exception:
            pass
        try:
            _fw = getattr(getattr(self.ui, "_win", None), "_friday_web", None)
            if _fw is not None and hasattr(_fw, "push_emotion"):
                _fw.push_emotion({
                    "emotion": emo_label,
                    "tone": emo_state.get("tone", "balanced"),
                    "intensity": float(emo_state.get("intensity", 0.0) or 0.0),
                    "expression": dict(emo_state.get("expression") or {}),
                })
        except Exception:
            pass

    def _init_custom_wake_async(self) -> None:
        def _boot():
            try:
                from memory.config_manager import CONFIG_FILE
                from core.desktop_lifecycle import resolve_launch_wake_config
                win = getattr(self.ui, "_win", None)
                wake_eng = getattr(win, "_wake_engine", None)
                if wake_eng is None:
                    return
                cfg = resolve_launch_wake_config(CONFIG_FILE)
                from core.custom_wake import find_vosk_model
                has_local_model = find_vosk_model("en-IN") is not None or find_vosk_model("en-US") is not None
                want_wake = bool(cfg.get("voice_wake_enabled")) or has_local_model
                if want_wake:
                    phrase = str(cfg.get("wake_phrase") or "friday wake up")
                    alts = list(cfg.get("wake_alternatives") or ["wake up friday", "hey friday", "utho friday"])
                    lang = str(cfg.get("wake_language") or ("en-IN" if find_vosk_model("en-IN") else "en-US"))
                    sens = float(cfg.get("wake_sensitivity", 0.72))
                    cool = float(cfg.get("wake_cooldown_sec", 2.0))
                    res = wake_eng.configure_atomic(
                        phrase=phrase,
                        alternatives=alts,
                        language=lang,
                        sensitivity=sens,
                        cooldown_sec=cool,
                        enabled=True,
                        load_backend=True,
                    )
                    print(f"[CustomWake] {res}")
                    if res.get("ok"):
                        self.ui.write_log(f"SYS: Custom wake '{res.get('active_phrase')}' — {res.get('status')}")
                    else:
                        self.ui.write_log(f"WARN: Custom wake not started: {res.get('error')}")
            except Exception as _we:
                print(f"[CustomWake] ⚠ Init skipped: {_we}")
        threading.Thread(target=_boot, daemon=True, name="FridayWakeBoot").start()

    def _start_standby_wake_mic(self) -> None:
        """Listen offline/between Live connects so 'Hey F.R.I.D.A.Y.' still wakes & opens F.R.I.D.A.Y.."""
        win = getattr(self.ui, "_win", None)
        cwe = getattr(win, "_wake_engine", None)
        need = bool((cwe is not None and cwe._enabled and cwe._recognizer is not None)
                    or (self._wake_enabled and self._wake_detector is not None))
        if not need:
            return
        if self._standby_thread is not None and self._standby_thread.is_alive():
            return
        self._standby_stop.clear()

        def _standby_loop():
            def _cb(indata, frames, ti, st):
                if self._standby_stop.is_set():
                    return
                if cwe is not None and cwe._enabled and not cwe._paused and not self.ui.muted:
                    try:
                        cwe.enqueue_pcm(indata.tobytes())
                    except Exception:
                        pass
                if self._wake_enabled and not self._awake and self._wake_detector is not None:
                    try:
                        self._wake_detector.feed(indata)
                    except Exception:
                        pass
            try:
                _dev = audio_devices.resolve(get_input_device(), "input")
                with sd.InputStream(
                    samplerate=SEND_SAMPLE_RATE, channels=CHANNELS, dtype="int16",
                    blocksize=CHUNK_SIZE, device=_dev, callback=_cb,
                ):
                    while not self._standby_stop.is_set():
                        time.sleep(0.1)
            except Exception as _se:
                print(f"[StandbyWakeMic] {_se}")

        self._standby_thread = threading.Thread(target=_standby_loop, daemon=True, name="FridayStandbyWake")
        self._standby_thread.start()

    def _stop_standby_wake_mic(self) -> None:
        self._standby_stop.set()
        t = self._standby_thread
        if t is not None and t.is_alive():
            t.join(timeout=1.0)
        self._standby_thread = None

    # ── Wake word: state machine ─────────────────────────────────────────────

    def _wake_state(self) -> dict:
        # A loaded, running detector is definitively ready; otherwise fall back
        # to the cheap on-disk model-file check (no Model construction).
        ready = bool(self._wake_detector and self._wake_detector.ready) or wake_is_ready()
        return {"enabled": self._wake_enabled, "awake": self._awake, "ready": ready}

    def _ensure_wake_detector(self) -> bool:
        """Load the detector once (model loads on first start). Idempotent."""
        if self._wake_detector is None:
            self._wake_detector = WakeWordDetector(
                on_detect=self._on_wake_detected,
                logger=lambda m: print(f"[Wake] {m}"),
                notify=lambda m: self.ui.write_log(f"SYS: {m}"),
            )
        if not self._wake_detector.ready:
            return self._wake_detector.start()
        return True

    def _on_wake_detected(self) -> None:
        """Called from the detector thread when 'Hey Jarvis' is heard."""
        self.wake(reason="wake word")

    def wake(self, reason: str = "wake word", show_window: bool = True) -> None:
        self._last_user_speech = time.monotonic()   # start/refresh the auto-sleep clock
        if show_window and hasattr(self.ui, "activate_window"):
            self.ui.activate_window()
        if self._awake:
            return
        self._awake = True
        if getattr(self.ui, "mic_mode", "active") == "active" and not self.ui.muted:
            self.ui.set_state("LISTENING")
        self.ui.write_log(f"SYS: Awake — {reason}.")

    def sleep(self, reason: str = "timeout") -> None:
        if not self._awake:
            return
        self._awake = False
        self.set_speaking(False)
        self.ui.set_state("SLEEPING")
        self.ui.write_log(f"SYS: Sleeping — {reason}. Say 'Hey Jarvis' to wake me.")

    async def _run_sleep_watch(self) -> None:
        """Auto-sleep after the configured silence window (wake-word mode only)."""
        while True:
            await asyncio.sleep(5)
            if not self._wake_enabled or not self._awake:
                continue
            with self._speaking_lock:
                speaking = self._is_speaking
            if speaking:
                continue
            if (time.monotonic() - self._last_user_speech) > self._wake_sleep_timeout:
                self.sleep(reason="no speech for 2 minutes")

    # ── Wake word: UI callbacks (called from the Qt thread) ──────────────────

    def _ui_wake_toggle(self, enable: bool) -> str:
        """Enable/disable wake word from the settings UI. Returns a status token:
        'enabled' | 'disabled' | 'need_download'."""
        if enable:
            if not wake_is_ready():
                return "need_download"
            self._wake_enabled = True
            save_wake_word_enabled(True)
            self._ensure_wake_detector()
            self.sleep(reason="wake word enabled")
            return "enabled"
        else:
            self._wake_enabled = False
            save_wake_word_enabled(False)
            self.wake(reason="wake word disabled")
            return "disabled"

    def _ui_wake_manual(self) -> None:
        """Manual sleep/wake button in the UI."""
        if not self._wake_enabled:
            return
        if self._awake:
            self.sleep(reason="you tapped sleep")
        else:
            self.wake(reason="you tapped wake")

    def _ui_wake_install(self) -> tuple[bool, str]:
        """Download openwakeword + the model (runs in a UI worker thread)."""
        # Triggered by the user pressing the button, so its progress is exactly
        # what they are waiting to see.
        return wake_install(logger=lambda m: print(f"[Wake] {m}"),
                            notify=lambda m: self.ui.write_log(f"SYS: {m}"))

    def plugin_say(self, instruction: str) -> None:
        """
        Thread-safe speech channel for plugins: lets a plugin ask F.R.I.D.A.Y. to
        say something short WHILE its run() is still executing (plugins block
        their executor thread, so they can't speak through the tool response
        until they finish). The instruction is injected into the Live session
        exactly like a proactive check-in; Gemini phrases it naturally in the
        user's language. Silently a no-op when no session is connected.
        """
        loop = getattr(self, "_loop", None)
        if not loop or not self.session:
            return

        async def _say():
            try:
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": instruction}]},
                    turn_complete=True,
                )
            except Exception as e:
                print(f"[PluginSay] {e}")

        try:
            asyncio.run_coroutine_threadsafe(_say(), loop)
        except Exception as e:
            print(f"[PluginSay] {e}")

    def request_reconnect(self, keep_context: bool = True, reason: str = ""):
        """Thread-safe: ask the run loop to tear down and rebuild the Live
        session. Called from the Qt thread. No-op until the async loop and
        reconnect event exist.

        `keep_context=False` drops the resumption handle so the new session
        starts empty — only for changes the server cannot apply to a resumed
        session."""
        loop = getattr(self, "_loop", None)
        ev   = self._reconnect_event
        self._reconnect_keep   = keep_context
        self._reconnect_reason = reason
        if loop and ev is not None:
            loop.call_soon_threadsafe(ev.set)

    def _on_voice_change(self):
        """Voice picker applied.

        The voice is baked into the session at connect time, so a rebuild is
        required. It is rebuilt WITHOUT the resumption handle on purpose:
        resuming restores the server's own session state, and the safe reading
        is that it restores the voice with it — which would make the picker
        appear to do nothing. Losing context here is acceptable because changing
        voice is a deliberate, rare act; losing it on a dropped packet was not."""
        self.request_reconnect(keep_context=False, reason="new voice")

    def _on_audio_device_change(self):
        """Microphone or speaker changed. Both streams are opened inside the
        session TaskGroup, so they can only be re-opened by rebuilding it —
        but the conversation is kept, which is the whole reason resumption
        landed before this feature did."""
        self.request_reconnect(keep_context=True, reason="audio device")

    async def _watch_reconnect(self):
        """Session-scoped task: when a voluntary reconnect is requested, raise a
        signal that unwinds the TaskGroup so the run loop rebuilds the session."""
        assert self._reconnect_event is not None
        await self._reconnect_event.wait()
        self._reconnect_event.clear()
        keep   = self._reconnect_keep
        reason = getattr(self, "_reconnect_reason", "") or "settings"
        if reason == "session refresh":
            self.ui.write_log("SYS: Refreshing live session seamlessly...")
        else:
            self.ui.write_log(
                f"SYS: Applying {reason} — reconnecting"
                + ("..." if keep else " (starting a fresh conversation)...")
            )
        raise _ReconnectSignal(keep_context=keep)

    def _make_remote_key(self):
        """Called from Qt main thread when user presses Remote Control."""
        if self._dashboard is None:
            self.ui.write_log(
                "SYS: Dashboard unavailable. "
                "Run: pip install fastapi \"uvicorn[standard]\" cryptography"
            )
            return None
        key    = self._dashboard.new_key()
        url    = self._dashboard.get_url()
        manual = self._dashboard.get_manual_url()
        return url, key, f"{url}/auto-login?key={key}", manual

    def _refresh_ui_suggestions(self):
        if self._intel is None or not hasattr(self.ui, "set_suggestions"):
            return
        try:
            import psutil as _ps
            snap = {
                "cpu_percent": _ps.cpu_percent(interval=None),
                "ram_percent": _ps.virtual_memory().percent,
            }
            sugs = self._intel.suggest_next_tasks(system_snapshot=snap, limit=3)
            self.ui.set_suggestions([s.get("command", "") for s in sugs if s.get("command")])
        except Exception:
            pass

    def _on_continuous_screen_toggle(self, enabled: bool) -> bool:
        want = bool(enabled)
        self._continuous_screen_allowed = want
        save_continuous_screen_allowed(want)
        if not want:
            self._screen_watch_paused_reason = "master_permission_revoked"
        else:
            self._screen_watch_paused_reason = ""
        return want

    def _on_text_command(self, text: str):
        if not self._loop:
            return
        # Respect wake-word sleep: a typed command must not be answered while
        # asleep either (the sleep gate is not just for the mic). Wake first with
        # "Hey Jarvis" or the WAKE NOW button.
        if self._wake_enabled and not self._awake:
            self.ui.write_log("SYS: I'm asleep — say 'Hey Jarvis' or tap WAKE NOW first.")
            return

        if text and not str(text).startswith("["):
            try:
                self._conv_archive.record_turn("user", text, source="text")
            except Exception:
                pass

        if not self.session or get_offline_mode():
            def _offline_run():
                try:
                    from core.offline_engine import handle_offline_command
                    reply = handle_offline_command(text, self._action_registry)
                    self.ui.write_log(f"{self._asst_name} (Offline): {reply}")
                    try:
                        self._conv_archive.record_turn("assistant", str(reply), source="offline")
                    except Exception:
                        pass
                except Exception as exc:
                    self.ui.write_log(f"ERR: Offline handler failed — {exc}")
            threading.Thread(target=_offline_run, daemon=True).start()
            return

        payload_text = text
        try:
            from core.emotional_intelligence import format_emotional_cue
            if self._emotion_tracker is not None and not str(text or "").startswith("["):
                emo_state = self._emotion_tracker.update(text)
                self._apply_emotion_to_ui(emo_state)
                emo_cue = format_emotional_cue(emo_state)
                if emo_cue:
                    payload_text = f"{payload_text}\n\n{emo_cue}"
        except Exception:
            pass
        if self._intel is not None:
            try:
                turn = self._intel.prepare_turn(text)
                self._active_interaction_id = turn.get("interaction_id", "")
                self._active_tool_results = []
                # Attach concise adaptive guidance only when memories, corrections, or override apply
                if (turn.get("explicit_override") or turn.get("memories")
                        or turn.get("corrections") or turn.get("reference_context", {}).get("is_followup")
                        or float((turn.get("nuance") or {}).get("urgency", 0.0) or 0.0) >= 0.65):
                    payload_text = f"{text}\n\n{turn['prompt_addendum']}"
            except Exception:
                pass

        # Multi-file context, real document text extraction, learned knowledge RAG,
        # and multimodal image attachment for BOTH user questions and [FILE_UPLOADED] events.
        parts_list: list = []
        attached = list(getattr(self.ui, "current_files", None) or ([] if not self.ui.current_file else [self.ui.current_file]))
        mime_map = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif",
        }
        is_upload_event = str(text or "").startswith("[FILE_UPLOADED]")
        if attached:
            if not is_upload_event:
                if len(attached) > 1:
                    payload_text += "\n\n[ATTACHED_FILES]: " + ", ".join(attached)
                else:
                    payload_text += f"\n\n[ATTACHED_FILE]: {attached[0]}"
                try:
                    from core.knowledge_store import get_knowledge_store
                    doc_ctx = get_knowledge_store().build_context_for_paths(
                        attached, query=text, max_total_chars=6000
                    )
                    if doc_ctx:
                        payload_text += "\n\n" + doc_ctx
                except Exception:
                    pass
            primary = Path(attached[-1])
            ext = primary.suffix.lower()
            if ext in mime_map and primary.is_file():
                try:
                    allow_img = True
                    if self._intel is not None:
                        allow_img, _ = self._intel.privacy.check_screen_capture_allowed("")
                    if allow_img and primary.stat().st_size <= 4_000_000:
                        parts_list.append(types.Part.from_bytes(data=primary.read_bytes(), mime_type=mime_map[ext]))
                except Exception:
                    pass
        elif not is_upload_event and not str(text or "").startswith("["):
            # Retrieve cross-session learned knowledge from previously uploaded files!
            try:
                from core.knowledge_store import get_knowledge_store
                hits = get_knowledge_store().search(text, limit=3, min_score=0.55)
                if hits:
                    kb_lines = [
                        f"- [{h['name']} §{h['chunk_index']}/{h['chunk_count']}] {h['excerpt'][:480]}"
                        for h in hits
                    ]
                    payload_text += "\n\n[LEARNED_DOCUMENT_KNOWLEDGE]\n" + "\n".join(kb_lines)
            except Exception:
                pass

        parts_list.insert(0, {"text": payload_text})
        self._refresh_ui_suggestions()

        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"role": "user", "parts": parts_list},
                turn_complete=True
            ),
            self._loop
        )

    def _tail_active(self) -> bool:
        """True while the speakers may still be finishing our last sentence."""
        return time.monotonic() < self._tail_until

    def set_speaking(self, value: bool):
        value = bool(value)
        with self._speaking_lock:
            if self._is_speaking == value:
                return
            self._is_speaking = value
        # Gate custom local wake engine + register TTS window on audio intelligence
        try:
            _we = getattr(getattr(self.ui, "_win", None), "_wake_engine", None)
            if _we is not None:
                _we.set_speaking_gate(bool(value))
            _ai = getattr(getattr(self.ui, "_win", None), "_audio_intel", None)
            if _ai is not None and value:
                _ai.register_assistant_output(getattr(self, "_last_out_logged", ""), duration_sec=2.0)
        except Exception:
            pass
        if value:
            self._tail_until = 0.0
        else:
            # Hold the guard open across the device's own output latency plus a
            # margin for the room. The microphone is NOT muted during it — the
            # guard still lets a genuine reply through, so answering instantly
            # still works. Only our own echo is dropped.
            self._tail_until = time.monotonic() + self._out_latency + _TAIL_MARGIN
        if not value:
            # The echo history is deliberately NOT cleared here: the tail above
            # still needs it to recognise our own voice. It is dropped when the
            # tail expires. What the guard learned about the room always stays.
            self._out_level = 0.0
        if value:
            self.ui.set_state("SPEAKING")
        elif getattr(self.ui, "mic_mode", "active") == "active" and not self.ui.muted:
            self.ui.set_state("LISTENING")

    def set_push_to_talk(self, enabled: bool) -> str:
        """Turn hold-to-talk on or off. Returns the scope actually achieved."""
        from core.hotkey import PushToTalk

        self._ptt_enabled = bool(enabled)
        self._ptt_held = False
        if not enabled:
            if self._ptt is not None:
                self._ptt.stop()
                self._ptt = None
            return "off"

        if self._ptt is None:
            self._ptt = PushToTalk(self._on_ptt)
        scope = self._ptt.start()
        # A window-scoped chord is a real limitation, not a detail — say it once
        # in the log so nobody wonders why it does nothing while another app is
        # focused. Reporting it must never be able to undo the thing it reports.
        try:
            self.ui.write_log(
                f"SYS: Push-to-talk on — hold {self._ptt.label}"
                + ("." if scope == "global"
                   else " (works while this window is focused)."))
        except Exception:
            pass
        return scope

    def _on_ptt(self, held: bool) -> None:
        """Chord pressed or released — may arrive on the hotkey thread."""
        self._ptt_held = held
        if held:
            # Holding the key is also a way to wake it, so push-to-talk works
            # without having to say the wake word first.
            if self._wake_enabled and not self._awake:
                self._awake = True
                self._last_user_speech = time.monotonic()
        try:
            self.ui.set_state("LISTENING" if held else "SLEEPING")
        except Exception:
            pass

    def interrupt(self, *, server_initiated: bool = False) -> None:
        """Stop F.R.I.D.A.Y. mid-speech: drain active turn only.

        Idle Stop is a safe no-op for audio discard so it never eats the next
        turn's opening audio bytes. Also immediately aborts any in-flight mouse
        move or drag via the shared CancellationToken.
        """
        try:
            from core.mouse_controller import MOUSE_CANCEL_TOKEN
            MOUSE_CANCEL_TOKEN.cancel()
        except Exception:
            pass
        writer = self._audio_writer
        q = self.audio_in_queue
        with self._speaking_lock:
            was_speaking = self._is_speaking
        has_queued = bool(q is not None and not q.empty())
        writer_active = bool(writer is not None and writer.is_playing)
        if not was_speaking and not has_queued and not writer_active:
            # Idle Stop: cancel any in-flight tool skill, but NEVER arm _interrupted!
            try:
                from windows_skills.orchestrator import get_windows_skills
                get_windows_skills().cancel_active()
            except Exception:
                pass
            return

        cancelled_tid = self._active_turn_id
        self._cancelled_turn_id = cancelled_tid
        self._interrupted = True
        try:
            from windows_skills.orchestrator import get_windows_skills
            get_windows_skills().cancel_active()
        except Exception:
            pass
        if writer is not None:
            dropped = writer.cancel_turn(cancelled_tid, server_initiated=server_initiated)
            if dropped:
                print(f"[F.R.I.D.A.Y.] ✋ Interrupted turn {cancelled_tid} — {dropped} bytes discarded")
        if q:
            def _drain() -> None:
                drained = 0
                while True:
                    try:
                        q.get_nowait()
                        drained += 1
                    except Exception:
                        break
                if drained:
                    print(f"[F.R.I.D.A.Y.] ✋ Interrupted — {drained} audio chunks discarded")
            if self._loop and self._loop.is_running():
                try:
                    self._loop.call_soon_threadsafe(_drain)
                except Exception:
                    _drain()
            else:
                _drain()
        self.set_speaking(False)
        # The words we were about to mouth are never going to be spoken now.
        self._visemes.reset()
        self._play_cursor = 0.0     # next batch starts a fresh timeline
        if self._turn_done_event:
            self._turn_done_event.clear()
        if not server_initiated:
            self.ui.write_log("SYS: Interrupted — listening...")

    def arm_neutral_replay(self) -> None:
        """Diagnostic-only: arm bounded 20s RAM-only capture for the next reply."""
        if self._audio_writer is not None:
            self._audio_writer.replay.arm()

    def replay_captured_reply(self) -> bool:
        """Replay captured neutral assistant PCM from RAM with mic forwarding paused."""
        w = self._audio_writer
        if w is None or not w.replay.ready:
            return False
        pcm = w.replay.take_and_clear()
        if not pcm:
            return False
        was_muted = self.ui.muted
        self.ui.muted = True
        try:
            tid = w.begin_turn()
            w.push_pcm(pcm, turn_id=tid)
            w.mark_turn_end(tid)
            return True
        finally:
            def _restore():
                while w.is_playing:
                    time.sleep(0.05)
                self.ui.muted = was_muted
            threading.Thread(target=_restore, daemon=True, name="friday-replay-restore").start()

    def speak(self, text: str):
        if not self._loop or not self.session:
            return
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"role": "user", "parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.speak(f"Sir, {tool_name} encountered an error. {short}")

    def _build_config(self) -> types.LiveConnectConfig:
        from datetime import datetime

        # Load customization from config
        try:
            _cfg = json.loads(open(API_CONFIG_PATH, encoding="utf-8").read())
            self._asst_name = (_cfg.get("assistant_name") or "F.R.I.D.A.Y.").strip()
            _user_name = (_cfg.get("user_name") or "").strip()
            _owner_name = (_cfg.get("owner_name") or "DIMISI TECHNOLOGIES PVT LTD").strip() or "DIMISI TECHNOLOGIES PVT LTD"
        except Exception:
            self._asst_name = "F.R.I.D.A.Y."
            _user_name = ""
            _owner_name = "DIMISI TECHNOLOGIES PVT LTD"

        memory     = load_memory()
        mem_str    = format_memory_for_prompt(memory)
        sys_prompt = _load_system_prompt()

        now      = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT DATE & TIME]\n"
            f"Right now it is: {time_str}\n"
            f"Use this to calculate exact times for reminders.\n\n"
        )

        # Identity injection — overrides any hardcoded name in prompt.txt
        # Address form is a property of the language being spoken, so it is
        # stated as a principle rather than a two-language lookup — the model
        # already knows the respectful register of whatever language it is in.
        _addr = (f"ADDRESS: Always call the user '{_user_name}'."
                 if _user_name
                 else 'ADDRESS: Address the user with the ordinary respectful form '
                      'for a superior in the language you are currently speaking — '
                      '"sir" in English, its everyday equivalent in any other '
                      'language. Never an archaic or aristocratic form, and never '
                      'the form from a different language than the one you are '
                      'speaking in this sentence.')
        identity_ctx = (
            f"[IDENTITY]\n"
            f"Your name is {self._asst_name}. "
            f"Always refer to yourself as {self._asst_name}.\n"
            f"Your gender and voice are female. In Hindi/Hinglish, ALWAYS use feminine first-person verbs "
            f"('main dekh sakti hoon', 'main kar sakti hoon', 'samajh gayi', 'bata deti hoon', 'dekh rahi hoon') "
            f"— NEVER masculine ('sakta hoon', 'gaya', 'deta hoon', 'raha hoon').\n"
            f"Your owner is {_owner_name}.\n"
            f"{_addr}\n\n"
        )

        # Everything the model is told about *itself* is derived here, not
        # written into prompt.txt: the name comes from config, the platform from
        # the host, the capability list from the registries that were just
        # discovered. Rename the assistant, add a plugin or move to another OS
        # and this follows without anyone editing a prompt.
        _all_decls = (TOOL_DECLARATIONS
                      + self._action_registry.get_tool_declarations()
                      + self._plugin_registry.get_tool_declarations())
        _names = {(d.get("name") if isinstance(d, dict) else getattr(d, "name", ""))
                  for d in _all_decls}
        sys_prompt = _render_prompt(sys_prompt, {
            "assistant_name": self._asst_name,
            "owner_name": _owner_name,
            "platform": f"{_platform.system()} {_platform.release()}".strip(),
            "capabilities": _describe_tools(_all_decls),
            "limits": _describe_limits(
                has_vision="screen_process" in _names,
                has_mic=True,
            ),
        })

        voice_prof = get_active_voice_profile()
        voice_name = voice_prof.get("live_voice") or get_voice()
        if voice_name not in AVAILABLE_VOICES:
            voice_name = get_voice()
        voice_ctx = (
            f"[VOICE PROFILE]\n"
            f"Active profile: {voice_prof.get('name', 'Commander')} | "
            f"Tone: {voice_prof.get('tone_style', 'balanced')} | "
            f"Verbosity: {voice_prof.get('verbosity', 'concise')} | "
            f"Rate: {voice_prof.get('speech_rate', 1.0)}x.\n"
        )
        tr_target = get_translation_target()
        if tr_target:
            voice_ctx += f"Active translation target preference: {tr_target}.\n"

        parts = [time_ctx, identity_ctx, voice_ctx]
        try:
            _mem_lang = ""
            _le = memory.get("identity", {}).get("language", {})
            _mem_lang = (_le.get("value", "") if isinstance(_le, dict) else str(_le)).strip()
            self._conv_archive.set_metadata(assistant_name=self._asst_name, language=_mem_lang or "English")
        except Exception:
            pass
        _sw_state = "ENABLED (Master allowed — live screen frames stream continuously)" if self._continuous_screen_allowed else "DISABLED (ask Master or call set_screen_watch when explicitly permitted)"
        parts.append(f"[CONTINUOUS SCREEN VISION STATUS]\nContinuous Screen Vision is {_sw_state}.\n\n")
        if mem_str:
            parts.append(mem_str)
        if not self._resume_handle:
            _cp_block = format_checkpoint_for_prompt(max_turns=6)
            if _cp_block:
                parts.append(_cp_block)
            _arc_block = format_recent_conversations_context(
                max_items=3,
                exclude_conversation_id=self._conv_archive.conversation_id,
            )
            if _arc_block:
                parts.append(_arc_block)
        if self._intel is not None:
            try:
                _ai_block = self._intel.system_prompt_block()
                if _ai_block:
                    parts.append(_ai_block)
            except Exception:
                pass
        parts.append(sys_prompt)

        cfg = dict(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            tools=[{"function_declarations": _all_decls}],
            # Hand back the handle captured from the last session_resumption
            # update. `handle=None` is exactly the old behaviour (ask for
            # handles, start fresh), so the first connect of a run is unchanged.
            session_resumption=types.SessionResumptionConfig(
                handle=self._resume_handle
            ),
            # Sliding-window compression: session never dies from a full context
            # window — F.R.I.D.A.Y. can stay in one conversation for hours
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow(),
            ),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice_name
                    )
                )
            ),
        )
        if self._enhanced_live:
            # Proactive audio is unsupported on gemini-3.1-flash-live-preview
            # per Google's Live API guide; omit it there to avoid setup rejections
            # while keeping scheduled reminders & ProactiveEngine check-ins intact.
            _supports_proactive = "3.1-flash-live" not in str(LIVE_MODEL).lower()
            if _supports_proactive and get_proactive_audio_enabled():
                cfg["proactivity"] = types.ProactivityConfig(proactive_audio=True)

        if self._tuned_live:
            cfg.update(self._tuning_config())

        return types.LiveConnectConfig(**cfg)

    def _tuning_config(self) -> dict:
        """The optional knobs, kept apart so one bad field can be dropped wholesale.

        Every one of these is a preview-API field. If a future model release
        stops accepting any of them the connection fails at setup, so the run
        loop turns `_tuned_live` off and reconnects on the plain config rather
        than leaving the user with an assistant that will not start.
        """
        out: dict = {}

        # How long the server waits through a pause before deciding your turn is
        # over. This — not the size of the prompt — is what most of the delay
        # before a reply actually is, and the default has to suit everybody, so
        # it is necessarily cautious.
        turn = get_turn_tuning()
        if turn.get("enabled", True):
            detect = types.AutomaticActivityDetection(
                silence_duration_ms=turn["silence_ms"],
                prefix_padding_ms=turn["prefix_ms"],
            )
            if turn["end_sensitivity"] == "high":
                detect.end_of_speech_sensitivity = types.EndSensitivity.END_SENSITIVITY_HIGH
            elif turn["end_sensitivity"] == "low":
                detect.end_of_speech_sensitivity = types.EndSensitivity.END_SENSITIVITY_LOW
            if turn["start_sensitivity"] == "high":
                detect.start_of_speech_sensitivity = types.StartSensitivity.START_SENSITIVITY_HIGH
            elif turn["start_sensitivity"] == "low":
                detect.start_of_speech_sensitivity = types.StartSensitivity.START_SENSITIVITY_LOW
            out["realtime_input_config"] = types.RealtimeInputConfig(
                automatic_activity_detection=detect)

        # Screenshots and camera frames are tokenised at this resolution and then
        # stay in the session's context. 'medium' keeps on-screen text legible
        # for a fraction of a full-resolution frame.
        res = get_media_resolution()
        if res != "default":
            out["media_resolution"] = {
                "low":    types.MediaResolution.MEDIA_RESOLUTION_LOW,
                "medium": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
                "high":   types.MediaResolution.MEDIA_RESOLUTION_HIGH,
            }[res]

        # Thinking is left at the server default deliberately. Forcing the budget
        # to zero was measured on gemini-3.1-flash-live over interleaved trials
        # and did not make the first word arrive sooner — this model does not
        # appear to deliberate on the Live path, so pinning the field only adds a
        # way for a future release to behave differently. Set "thinking_enabled"
        # in config/api_keys.json to true to let it reason instead.
        if get_thinking_enabled():
            out["thinking_config"] = types.ThinkingConfig(thinking_budget=-1)

        return out

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        args = dict(fc.args or {})

        print(f"[F.R.I.D.A.Y.] 🔧 {name}  {args}")
        self.ui.set_state("THINKING")


        if name == "save_memory":
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and value:
                update_memory({category: {key: {"value": value}}})
                if self._intel is not None:
                    try:
                        self._intel.memory.save_memory(
                            content=f"{key.replace('_', ' ')}: {value}",
                            category=category,
                            memory_key=key,
                            importance=0.72,
                            confidence=0.88,
                            source="save_memory_tool",
                            confirmed=True,
                        )
                    except Exception:
                        pass
                print(f"[Memory] 💾 save_memory: {category}/{key} = {value}")
            if getattr(self.ui, "mic_mode", "active") == "active" and not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True}
            )

        loop   = asyncio.get_event_loop()
        result = "Done."
        _t0    = time.perf_counter()

        from core.error_guard import (
            format_actionable_error, get_circuit_breaker, preflight_tool,
        )
        from core.tool_runtime import get_tool_runtime
        _cb = get_circuit_breaker()
        _rt = get_tool_runtime()

        try:
            if _cb.is_open(name):
                result = (
                    f"Tool '{name}' is temporarily paused by circuit breaker after repeated failures. "
                    "Use another tool or try again shortly."
                )
            else:
                if self._intel is not None and name not in ("save_memory", "recall_memory", "shutdown_friday"):
                    try:
                        args = self._intel.param_learner.apply_defaults(name, args)
                    except Exception:
                        pass

                args, _preflight_err = preflight_tool(name, args)
                if _preflight_err:
                    result = _preflight_err
                elif name == "recall_memory":
                    # Combine legacy JSON recall + semantic vector recall from SQLite + conversation archive
                    _q = args.get("query", "")
                    result = search_memory(_q, limit=8)
                    if self._intel is not None:
                        try:
                            _sem = self._intel.memory.retrieve(_q, limit=5)
                            if _sem:
                                _extra = "\n".join(
                                    f"- [{m['category']}] {m['content']} (score={m['score']:.2f})"
                                    for m in _sem
                                )
                                result = f"{result}\n\nSemantic matches:\n{_extra}" if result else _extra
                        except Exception:
                            pass
                    _conv_hits = await asyncio.to_thread(
                        format_conversations_for_recall,
                        _q,
                        limit=3,
                        exclude_conversation_id=self._conv_archive.conversation_id,
                    )
                    if _conv_hits and not _conv_hits.startswith("No saved"):
                        result = f"{result}\n\n{_conv_hits}"
                    try:
                        from core.knowledge_store import get_knowledge_store
                        _kb_hits = await asyncio.to_thread(get_knowledge_store().format_for_recall, _q, 4)
                        if _kb_hits:
                            result = f"{result}\n\n{_kb_hits}" if result else _kb_hits
                    except Exception:
                        pass

                elif name == "recall_conversations":
                    _q = str(args.get("query", "") or "").strip()
                    try:
                        _lim = max(1, min(12, int(args.get("limit") or 4)))
                    except (TypeError, ValueError):
                        _lim = 4
                    result = await asyncio.to_thread(
                        format_conversations_for_recall,
                        _q,
                        limit=_lim,
                        exclude_conversation_id=self._conv_archive.conversation_id,
                    )
                    if result and not result.startswith("No saved") and hasattr(self.ui, "show_content"):
                        self.ui.show_content("CONVERSATION HISTORY", result)

                elif name == "set_screen_watch":
                    want = bool(args.get("enabled", False))
                    self._on_continuous_screen_toggle(want)
                    if hasattr(self.ui, "refresh_screen_watch_ui"):
                        self.ui.refresh_screen_watch_ui()
                    self.ui.write_log(
                        "SYS: Continuous screen vision ALLOWED by Master (live stream active)."
                        if want else "SYS: Continuous screen vision STOPPED by Master."
                    )
                    result = (
                        "Continuous screen vision is now ENABLED. Live screen frames are streaming now (sensitive windows auto-shielded)."
                        if want else "Continuous screen vision is now DISABLED."
                    )

                elif name == "set_mic_mode":
                    want = str(args.get("mode", "standby") or "standby").strip().lower()
                    cur_mode = getattr(self.ui, "mic_mode", "active")
                    if want == "active":
                        if cur_mode == "muted":
                            result = "Cannot unmute a hard-muted microphone via tool — user must click the mic button."
                        else:
                            self.ui.mic_mode = "active"
                            result = "Voice output unmuted — speaking aloud again."
                    elif want in ("standby", "muted"):
                        self.ui.mic_mode = want
                        result = (
                            "Voice output muted — microphone stays ON, I'm still listening and replying in text. Say 'friday wake up' or 'unmute' to speak aloud again."
                            if want == "standby"
                            else "Microphone hard muted (off). Press the mic button to re-enable."
                        )
                    else:
                        result = f"Unknown mic mode '{want}'. Use 'standby', 'muted', or 'active' (from standby only)."

                elif name == "briefing_notes":
                    act = str(args.get("action", "status") or "status").strip().lower()
                    from core.briefing_notes import get_briefing_manager
                    mgr = get_briefing_manager()
                    fw = getattr(getattr(self.ui, "_win", None), "_friday_web", None)
                    if act == "start":
                        r = mgr.start()
                        st = mgr.status()
                        if fw is not None:
                            fw.push_briefing_status(st["active"], st["note_count"])
                        result = r["message"]
                    elif act == "stop":
                        r = mgr.stop()
                        st = mgr.status()
                        if fw is not None:
                            fw.push_briefing_status(st["active"], st["note_count"])
                        result = r["message"]
                    elif act == "clear":
                        n = mgr.clear()
                        st = mgr.status()
                        if fw is not None:
                            fw.push_briefing_status(st["active"], st["note_count"])
                        result = f"Cleared {n} briefing note(s)."
                    elif act == "read":
                        r = await loop.run_in_executor(None, mgr.read_verified_briefing)
                        result = r["summary"] if r.get("ok") else f"[BRIEFING_LOCKED] {r.get('error', 'Master Face/Fingerprint verification required.')}"
                    else:
                        st = mgr.status()
                        result = f"Briefing notes mode is {'ON' if st['active'] else 'OFF'} ({st['note_count']} note(s) stored in RAM)."

                elif name == "undo":
                    if str(args.get("action", "")).lower().strip() == "list":
                        items = undo_stack.history()
                        result = ("Things I can undo, most recent first:\n"
                                  + "\n".join(f"{i+1}. {t}" for i, t in enumerate(items))
                                  ) if items else "I have not changed anything I can undo yet."
                    else:
                        result = await loop.run_in_executor(None, undo_stack.undo_last)

                elif name == "screen_process":
                    import time as _t_mod
                    _now = _t_mod.monotonic()
                    _cooldown = 4.0  # seconds — covers echo window after speaking ends
                    angle = args.get("angle", "screen").lower()
                    user_text = args.get("text", "What do you see?")

                    # Privacy shield: block cloud capture during private mode, disabled cloud vision,
                    # or sensitive windows (password managers, incognito, banking)
                    _priv_ok, _priv_reason = (True, "ok")
                    if self._intel is not None:
                        _active_title = ""
                        if angle != "camera":
                            try:
                                from core.desktop_lifecycle import get_foreground_window_info
                                _fg = get_foreground_window_info()
                                _active_title = str((_fg or {}).get("title") or "")
                            except Exception:
                                pass
                        _priv_ok, _priv_reason = self._intel.privacy.check_screen_capture_allowed(
                            active_window_title=_active_title
                        )

                    if not _priv_ok:
                        if _priv_reason == "cloud_vision_disabled" and angle != "camera":
                            img_b, _mime_t = await loop.run_in_executor(None, _capture_screen)
                            from core.local_vision import analyze_image_local
                            loc = await loop.run_in_executor(None, lambda: analyze_image_local(img_b))
                            pat = loc.get("patterns") or {}
                            fac = loc.get("faces") or {}
                            qr = loc.get("qr_codes") or []
                            result = (
                                f"[LOCAL VISION ONLY] {pat.get('width', '?')}x{pat.get('height', '?')} "
                                f"{pat.get('theme', 'unknown')} theme screen, {pat.get('region_count', 0)} UI/text regions, "
                                f"error_banner={pat.get('possible_error_banner', False)}, "
                                f"faces={fac.get('face_count', 0)}, qr_codes={len(qr)}."
                            )
                        else:
                            result = f"[PRIVACY SHIELD] Capture blocked ({_priv_reason}). Ask to disable Private Mode / Window Shield if intended."
                    elif self._vision_busy or (_now - self._vision_last_time) < _cooldown:
                        _wait = max(0, _cooldown - (_now - self._vision_last_time))
                        print(f"[Vision] ⏳ Cooldown active ({_wait:.1f}s remaining) — ignoring duplicate call")
                        result = "Vision is still processing the previous request. I will not call this again."
                    else:
                        self._vision_busy      = True
                        self._vision_last_time = _now
                        if angle == "camera":
                            img_b, mime_t = await loop.run_in_executor(None, _capture_camera)
                            self.ui.start_camera_stream()
                            self._vision_cam_active = True
                            print(f"[Vision] 📷 Camera: {len(img_b):,} bytes")
                            _stall = "camera"
                        else:
                            img_b, mime_t = await loop.run_in_executor(None, _capture_screen)
                            print(f"[Vision] 🖥️  Screen: {len(img_b):,} bytes")
                            _stall = "screen"
                        self._pending_vision = (img_b, mime_t, user_text, angle)
                        result = (
                            f"[VISION_ACTIVE] {_stall.capitalize()} captured and attached to this "
                            f"same exchange. Do not acknowledge and do not answer yet — the image "
                            f"is arriving with this result. Reply once, from what you actually see "
                            f"in it."
                        )

                elif name == "close_camera":
                    self.ui.stop_camera_stream()
                    result = "Camera closed."

                elif name == "system_status":
                    r, _ms, _hit = await loop.run_in_executor(
                        None, lambda: _rt.run_timed("system_status", args, get_system_status)
                    )
                    result = str(r)

                elif name == "manage_monitor":
                    action = args.get("action", "").lower().strip()
                    topic  = args.get("topic", "").strip()
                    if action == "add" and topic:
                        result = await asyncio.to_thread(add_monitor, topic)
                    elif action == "remove" and topic:
                        result = await asyncio.to_thread(remove_monitor, topic)
                    elif action == "list":
                        topics = await asyncio.to_thread(list_monitors)
                        result = ("Monitoring: " + ", ".join(topics)) if topics else "No topics are being monitored."
                    else:
                        result = "Specify action (add/remove/list) and a topic."

                elif name == "shutdown_friday":
                    self.ui.write_log("SYS: Shutdown requested.")
                    async def _do_shutdown():
                        await self._save_session_summary()
                        if self.session:
                            try:
                                await self.session.send_client_content(
                                    turns={"role": "user", "parts": [{"text": "Say a brief natural goodbye to the user."}]},
                                    turn_complete=True,
                                )
                            except Exception:
                                pass
                        await asyncio.sleep(1.5)
                        import os as _os
                        _os._exit(0)
                    asyncio.create_task(_do_shutdown())

                elif self._action_registry.has(name):
                    # file_processor: fall back to the currently-uploaded file when none is given
                    if name == "file_processor" and not args.get("file_path") and self.ui.current_file:
                        args["file_path"] = self.ui.current_file
                    _ctx = {"player": self.ui, "speak": self.speak,
                            "response": None, "session_memory": None}
                    r, _ms, _hit = await loop.run_in_executor(
                        None,
                        lambda: _rt.run_timed(name, args, lambda: self._action_registry.run(name, args, _ctx)),
                    )
                    result = r or "Done."
                    # web_search: mirror results to the on-screen content panel
                    if (name == "web_search" and r
                            and not r.startswith("No results")
                            and not r.startswith("Search failed")):
                        _mode  = args.get("mode", "search")
                        _query = args.get("query") or ", ".join(args.get("items", []))
                        _label = f"{_mode.upper()} — {_query[:38]}" if _query else _mode.upper()
                        self.ui.show_content(_label, r)

                else:
                    if self._plugin_registry.has(name):
                        r, _ms, _hit = await loop.run_in_executor(
                            None,
                            lambda: _rt.run_timed(name, args, lambda: self._plugin_registry.run(name, args, player=self.ui, session_memory=None)),
                        )
                        result = r or "Done."
                    else:
                        result = f"Unknown tool: {name}"

                if str(result).lower().startswith(("tool '", "failed:", "error:")):
                    _cb.record_failure(name, str(result))
                else:
                    _cb.record_success(name)

        except Exception as e:
            _cb.record_failure(name, str(e))
            result = format_actionable_error(name, e)
            traceback.print_exc()
            self.speak_error(name, e)

        if getattr(self.ui, "mic_mode", "active") == "active" and not self.ui.muted:
            self.ui.set_state("LISTENING")

        _elapsed_ms = (time.perf_counter() - _t0) * 1000.0
        print(f"[F.R.I.D.A.Y.] 📤 {name} ({_elapsed_ms:.0f}ms) → {str(result)[:80]}")
        try:
            await asyncio.to_thread(self._conv_archive.record_tool_use, name)
        except Exception:
            pass
        if self._intel is not None and name not in ("save_memory", "recall_memory", "recall_conversations", "set_screen_watch", "shutdown_friday"):
            try:
                _elapsed_ms = (time.perf_counter() - _t0) * 1000.0
                from core.reasoning_engine import verify_tool_result
                _chk = verify_tool_result(name, result)
                from core.realtime_analytics import get_analytics
                _al = get_analytics().record_tool_call(name, _elapsed_ms, bool(_chk.get("ok") or _chk.get("pending")))
                if _al is not None:
                    self.ui.write_log(f"SYS: {_al['message']}")
            except Exception:
                pass
            try:
                _ver = self._intel.record_tool_outcome(
                    name, str(result), params=args, latency_ms=_elapsed_ms
                )
                self._active_tool_results.append(_ver)
            except Exception:
                pass

        # A tool that declared itself NON_BLOCKING also says when its answer may
        # re-enter the conversation. Without this the model finishes whatever it
        # was saying and then reads the result out on top of it — which, for
        # something like a phone call already ringing, is exactly the noise the
        # non-blocking call was meant to avoid. Tools that declared nothing get
        # the API default and behave as they always have.
        _sched = (self._action_registry.scheduling(name)
                  or self._plugin_registry.scheduling(name))
        _extra = {"scheduling": _sched} if _sched else {}
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result},
            **_extra
        )

    async def _send_realtime(self):
        while True:
            msg = await self.out_queue.get()
            kind = msg.get("kind", "audio")
            if kind == "video":
                await self.session.send_realtime_input(
                    video=types.Blob(
                        data=msg["data"],
                        mime_type=msg.get("mime_type", "image/jpeg"),
                    )
                )
            else:
                # Gemini 3.x Live rejects the old realtime_input.media_chunks field
                # (what `media=...` maps to) and closes the socket with a 1007. Send
                # mic / phone PCM through the new `audio` field instead.
                await self.session.send_realtime_input(
                    audio=types.Blob(
                        data=msg["data"],
                        mime_type=msg.get("mime_type", "audio/pcm"),
                    )
                )

    async def _run_continuous_screen_watch(self) -> None:
        """Background stream: continuously sends changed screen frames when Master allows it."""
        last_sig: bytes | None = None
        last_sent_ts = 0.0
        last_block_log = ""
        while True:
            await asyncio.sleep(3.0)
            if not self.session or self._vision_busy:
                continue
            allowed = bool(self._continuous_screen_allowed)
            if not allowed:
                last_sig = None
                last_block_log = ""
                continue

            fg_title = ""
            try:
                from core.desktop_lifecycle import get_foreground_window_info
                fg = await asyncio.to_thread(get_foreground_window_info)
                fg_title = str((fg or {}).get("title") or "")
            except Exception:
                fg_title = ""

            priv_mgr = getattr(self._intel, "privacy", None)
            ok, reason = can_capture_continuous_screen(
                master_allowed=allowed,
                muted=bool(self.ui.muted),
                awake=bool(self._awake),
                active_window_title=fg_title,
                privacy_mgr=priv_mgr,
            )
            self._screen_watch_paused_reason = "" if ok else reason
            if not ok:
                if reason == "sensitive_window_shield_triggered" and last_block_log != reason:
                    last_block_log = reason
                    self.ui.write_log("SYS: Screen vision paused automatically on sensitive window.")
                continue
            last_block_log = ""

            if self.out_queue and self.out_queue.qsize() >= 120:
                continue

            try:
                loop = asyncio.get_event_loop()
                img_b, mime_t = await loop.run_in_executor(None, _capture_screen)
                if not img_b:
                    continue
                sig = compute_frame_signature(img_b)
                now = time.monotonic()
                if not frames_differ(last_sig, sig) and (now - last_sent_ts) < 15.0:
                    continue
                last_sig = sig
                last_sent_ts = now
                if self.out_queue:
                    try:
                        self.out_queue.put_nowait({
                            "kind": "video",
                            "data": img_b,
                            "mime_type": mime_t or "image/jpeg",
                        })
                    except asyncio.QueueFull:
                        pass
            except Exception as _sw_e:
                print(f"[ScreenWatch] ⚠️ Frame skipped: {_sw_e}")

    async def _listen_audio(self):
        print("[F.R.I.D.A.Y.] 🎤 Mic started")
        loop = asyncio.get_event_loop()

        from core.mic_dsp import MicDSP
        from memory.config_manager import get_mic_dsp_enabled
        _mic_dsp = MicDSP(sample_rate=SEND_SAMPLE_RATE, enabled=get_mic_dsp_enabled())

        def _safe_put_audio(payload: dict) -> None:
            q = self.out_queue
            if q is None:
                return
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    pass

        import queue as _queue

        _raw_mic_q: _queue.Queue[bytes] = _queue.Queue(maxsize=48)
        _mic_stop = threading.Event()
        _last_meter_ts = 0.0

        def _process_mic_chunk(raw_bytes: bytes) -> None:
            nonlocal _last_meter_ts
            mic_mode = getattr(self.ui, "mic_mode", "muted" if self.ui.muted else "active")
            if mic_mode == "muted":
                return  # Hard mic off: zero audio processed or buffered anywhere

            with self._speaking_lock:
                friday_speaking = self._is_speaking

            # ── Custom Local Wake Engine (RAM-only, runs ONLY in standby/sleep) ──
            in_sleep_or_standby = (mic_mode == "standby") or (self._wake_enabled and not self._awake)
            if in_sleep_or_standby and not friday_speaking:
                _cwe = getattr(getattr(self.ui, "_win", None), "_wake_engine", None)
                if _cwe is not None and _cwe._enabled and not _cwe._paused:
                    try:
                        _cwe.enqueue_pcm(raw_bytes)
                    except Exception:
                        pass

            # ── Wake-word gate ───────────────────────────────────────────────
            indata = None
            if self._wake_enabled and not self._awake:
                det = self._wake_detector
                if det is not None:
                    indata = np.frombuffer(raw_bytes, dtype=np.int16).reshape(-1, CHANNELS)
                    det.feed(indata)
                return

            if friday_speaking:
                return

            # ── Echo tail ────────────────────────────────────────────────────
            if self._tail_active():
                try:
                    indata = np.frombuffer(raw_bytes, dtype=np.int16).reshape(-1, CHANNELS)
                    if not self._echo.is_user_speech(
                            indata, SEND_SAMPLE_RATE, _pcm_level(indata)):
                        return
                    self._tail_until = 0.0      # a real voice ends the tail early
                except Exception:
                    return
            elif self._echo._hist:
                self._echo.reset()

            # ── Push-to-talk ─────────────────────────────────────────────────
            if self._ptt_enabled and not self._ptt_held:
                return

            if not self.ui.muted and not self._phone_active:
                try:
                    clean_bytes, speech_active, lvl = _mic_dsp.process(raw_bytes)
                except Exception:
                    indata = indata if indata is not None else np.frombuffer(raw_bytes, dtype=np.int16).reshape(-1, CHANNELS)
                    clean_bytes, speech_active, lvl = raw_bytes, True, _pcm_level(indata)

                # Throttle UI waveform updates (~20 Hz) off the PortAudio realtime thread
                now_m = time.monotonic()
                if (now_m - _last_meter_ts) >= 0.05:
                    _last_meter_ts = now_m
                    try:
                        self.ui.set_audio_level(lvl)
                        _win = getattr(self.ui, "_win", None)
                        if _win is not None and hasattr(_win, "push_wake_meter_level"):
                            _win.push_wake_meter_level(lvl)
                    except Exception:
                        pass

                # ALWAYS stream conditioned audio (including soft-attenuated silence frames)!
                # Dropping frames broke Gemini Live's server-side VAD end_of_speech detection,
                # causing replies to stall or never trigger.
                try:
                    loop.call_soon_threadsafe(
                        _safe_put_audio,
                        {"data": clean_bytes, "mime_type": "audio/pcm"},
                    )
                except RuntimeError:
                    pass

        def _mic_dsp_worker() -> None:
            while not _mic_stop.is_set():
                try:
                    raw_chunk = _raw_mic_q.get(timeout=0.1)
                except _queue.Empty:
                    continue
                try:
                    _process_mic_chunk(raw_chunk)
                except Exception:
                    pass

        def callback(indata, frames, time_info, status):
            # Keep PortAudio realtime C callback ultra-lightweight to prevent input_overflow spikes.
            if status and getattr(status, "input_overflow", False):
                self._input_overflows += 1
            if getattr(self.ui, "mic_mode", "muted" if self.ui.muted else "active") == "muted":
                return
            try:
                _raw_mic_q.put_nowait(indata.tobytes())
            except _queue.Full:
                try:
                    _raw_mic_q.get_nowait()
                    _raw_mic_q.put_nowait(indata.tobytes())
                except Exception:
                    pass

        try:
            def _open_mic(dev):
                try:
                    return sd.InputStream(
                        samplerate=SEND_SAMPLE_RATE,
                        channels=CHANNELS,
                        dtype="int16",
                        blocksize=CHUNK_SIZE,
                        latency="high",
                        device=dev,
                        callback=callback,
                    )
                except Exception:
                    return sd.InputStream(
                        samplerate=SEND_SAMPLE_RATE,
                        channels=CHANNELS,
                        dtype="int16",
                        blocksize=CHUNK_SIZE,
                        device=dev,
                        callback=callback,
                    )

            # Which microphone. resolve() returns None for "system default" and
            # for a saved device that is no longer present — so a headset
            # unplugged since the last run falls back to the built-in mic
            # instead of raising on startup and taking the session with it.
            _mic_name = get_input_device()
            _mic_dev  = audio_devices.resolve(_mic_name, "input")
            if _mic_dev is not None:
                print(f"[F.R.I.D.A.Y.] 🎤 Input device: {_mic_name}")
            try:
                _mic_stream = _open_mic(_mic_dev)
            except Exception as _e:
                # A device the picker listed but the driver will not open right
                # now — exclusive mode, a webcam already in use, a virtual mic
                # whose source went away. Chosen hardware failing must never
                # mean the assistant cannot hear at all.
                if _mic_dev is None:
                    raise
                print(f"[F.R.I.D.A.Y.] ⚠️  Mic '{_mic_name}' failed: {_e} — using default")
                self.ui.write_log(
                    f"SYS: Microphone '{_mic_name}' unavailable — using system default."
                )
                _mic_stream = _open_mic(None)

            _dsp_thread = threading.Thread(target=_mic_dsp_worker, name="friday-mic-dsp", daemon=True)
            _dsp_thread.start()
            try:
                with _mic_stream:
                    print("[F.R.I.D.A.Y.] 🎤 Mic stream open")
                    while True:
                        await asyncio.sleep(0.1)
            finally:
                _mic_stop.set()
                _dsp_thread.join(timeout=1.0)
        except Exception as e:
            print(f"[F.R.I.D.A.Y.] ❌ Mic: {e}")
            raise

    async def _flush_pending_vision(self) -> bool:
        """Send a captured frame immediately after its tool response.

        The frame is already in hand by the time `screen_process` returns — the
        capture happened inside the tool call. The old flow still made the model
        speak a turn first and only injected the image on that turn's
        turn_complete, which cost a whole extra round trip AND produced two
        spoken answers: one improvised without the picture, then the real one.
        Sending it here means the model has the tool result and the image before
        it generates anything, so the user gets one answer, sooner.
        """
        if not (self._pending_vision and self.session):
            return False

        import base64 as _b64
        img_b, mime_t, question, angle = self._pending_vision
        self._pending_vision = None
        b64 = _b64.b64encode(img_b).decode("ascii")
        print(f"[Vision] 📤 {len(img_b):,} bytes (angle={angle}) → main session")

        # Label the source. Without it the image arrives carrying nothing but
        # the user's own sentence, and a screenshot of this app — which has a
        # face in the middle of it — got read as a photo of the user. What the
        # label *means* is explained once, in the generated [SELF] block.
        src = ("[IMAGE SOURCE: WEBCAM]" if angle == "camera"
               else "[IMAGE SOURCE: SCREEN CAPTURE]")
        await self.session.send_client_content(
            turns={"role": "user", "parts": [
                {"inline_data": {"mime_type": mime_t, "data": b64}},
                {"text": f"{src}\n\n{question}"},
            ]},
            turn_complete=True,
        )

        if self._vision_cam_active:
            # Camera: stay busy until F.R.I.D.A.Y. has finished speaking the answer,
            # then close the preview.
            self._vision_cam_active    = False
            self._vision_close_pending = True
        else:
            self._vision_busy = False
        return True

    async def _receive_audio(self):
        print("[F.R.I.D.A.Y.] 👂 Recv started")
        out_buf, in_buf = [], []
        _turn_has_audio = False
        _go_away_task: asyncio.Task | None = None

        def _trigger_go_away_reconnect() -> None:
            self._go_away_pending = False
            self._reconnect_keep = True
            self._reconnect_reason = "session refresh"
            if self._reconnect_event is not None:
                self._reconnect_event.set()

        async def _go_away_deadline(wait_sec: float) -> None:
            try:
                await asyncio.sleep(wait_sec)
                if self._go_away_pending:
                    print(f"[F.R.I.D.A.Y.] 🔁 GoAway deadline ({wait_sec:.1f}s) reached — closing cleanly before 1008.")
                    _trigger_go_away_reconnect()
            except asyncio.CancelledError:
                pass

        try:
            while True:
                async for response in self.session.receive():

                    # ── Session resumption ───────────────────────────────────
                    # The server sends this periodically. `resumable` goes false
                    # while a turn is mid-flight — replaying a handle from that
                    # moment is what the flag exists to prevent — so only
                    # resumable handles are kept. This is three lines and it is
                    # the entire fix for "every reconnect forgets everything".
                    _sru = getattr(response, "session_resumption_update", None)
                    if _sru is not None:
                        if getattr(_sru, "resumable", False) and getattr(_sru, "new_handle", None):
                            if self._resume_handle is None:
                                print("[F.R.I.D.A.Y.] 🔗 Session resumption armed")
                            self._resume_handle = _sru.new_handle

                    # ── GoAway handling (graceful reconnect before server 1008 cutoff) ──
                    _ga = getattr(response, "go_away", None)
                    if _ga is not None:
                        _left = _parse_go_away_seconds(_ga)
                        _deadline = max(0.25, min(_left - 1.5, 10.0))
                        _turn_busy = bool(out_buf or in_buf or _turn_has_audio or self._is_speaking)
                        if not _turn_busy:
                            print(f"[F.R.I.D.A.Y.] 🔁 Server GoAway (idle, time_left={_left:.1f}s) — refreshing cleanly now.")
                            _trigger_go_away_reconnect()
                            return
                        if not self._go_away_pending:
                            self._go_away_pending = True
                            print(f"[F.R.I.D.A.Y.] 🔁 Server GoAway (time_left={_left:.1f}s) — closing after turn or in {_deadline:.1f}s.")
                            _go_away_task = asyncio.create_task(_go_away_deadline(_deadline))

                    _audio_data = response.data
                    if _audio_data:
                        # Skip degenerate 2-byte all-zero handoff stubs emitted right after camera/screen tool calls
                        if not _turn_has_audio and _is_degenerate_silence_stub(_audio_data):
                            continue
                        _turn_has_audio = True
                        _tid = self._active_turn_id
                        _voice_silenced = getattr(self.ui, "mic_mode", "active") in ("standby", "muted")
                        if _voice_silenced or (self._interrupted and self._cancelled_turn_id == _tid):
                            pass  # Speaker-muted (mic still ON) or cancelled turn: drop audio output only
                        else:
                            if self._turn_done_event and self._turn_done_event.is_set():
                                self._turn_done_event.clear()
                            _writer = self._audio_writer
                            if _writer is not None:
                                _writer.push_pcm(_audio_data, turn_id=_tid)
                            else:
                                # Legacy rollback path: split into ~50 ms chunks
                                _SLICE = 2400
                                for _i in range(0, len(_audio_data), _SLICE):
                                    self.audio_in_queue.put_nowait(_audio_data[_i : _i + _SLICE])

                    if response.server_content:
                        sc = response.server_content

                        # Server-side interruption (barge-in/cancellation from Gemini Live)
                        if getattr(sc, "interrupted", False):
                            self.interrupt(server_initiated=True)
                            out_buf = []
                            _turn_has_audio = False
                            self._active_turn_id += 1
                            self._interrupted = False
                            if self._audio_writer is not None:
                                self._audio_writer.begin_turn(self._active_turn_id)
                            continue

                        if sc.output_transcription and sc.output_transcription.text:
                            txt = _clean_transcript(sc.output_transcription.text)
                            # A turn that involves a tool call passes through
                            # several turn_completes, and the API re-sends the
                            # tail of the transcript across them. Comparing only
                            # against the previous chunk missed that — once
                            # out_buf had been flushed and emptied, the repeat
                            # sailed straight back in, which logged the answer
                            # twice AND made the avatar mouth it twice.
                            if txt and not _is_repeat_chunk(txt, out_buf):
                                out_buf.append(txt)
                                # Hand the words to the mouth as they arrive, so
                                # the avatar can form the consonants the audio
                                # alone cannot show. Pure string work — it adds
                                # nothing measurable to the response path.
                                self._visemes.feed_text(txt)

                        if sc.input_transcription and sc.input_transcription.text:
                            from core.mic_dsp import filter_ambient_transcript
                            txt = filter_ambient_transcript(_clean_transcript(sc.input_transcription.text))
                            if txt:
                                in_buf.append(txt)
                                self._last_user_speech = time.monotonic()
                                # Instant voice-output unmute when user says wake phrase in standby (mic ON, speaker OFF)
                                if getattr(self.ui, "mic_mode", "active") == "standby":
                                    if re.search(
                                        r"(?i)\b(friday\s+wake\s+up|wake\s+up\s+friday|unmute|speak\s+again|turn\s+on\s+(?:your\s+)?voice|awaz\s+on|awaz\s+chalu|bolna\s+shuru|bolo\s+friday|jago\s+friday|utho\s+friday)\b|बोलो\s*फ्राइडे|आवा[ज़ज]\s*चालू|जागो\s*फ्राइडे|उठो\s*फ्राइडे",
                                        txt,
                                    ):
                                        self.ui.mic_mode = "active"
                                        self.ui.write_log("SYS: Voice output restored — listening & speaking.")
                                # If visible consent-based Briefing Notes mode is ON, record short text note in RAM
                                try:
                                    from core.briefing_notes import get_briefing_manager
                                    _bm = get_briefing_manager()
                                    if _bm.active:
                                        _bm.record_utterance(txt, speaker="Room")
                                        _fw = getattr(getattr(self.ui, "_win", None), "_friday_web", None)
                                        if _fw is not None:
                                            _st = _bm.status()
                                            _fw.push_briefing_status(_st["active"], _st["note_count"])
                                except Exception:
                                    pass

                        if sc.turn_complete:
                            print("[F.R.I.D.A.Y.] ✅ Turn complete")
                            if self._turn_done_event:
                                self._turn_done_event.set()

                            if self._audio_writer is not None:
                                self._audio_writer.mark_turn_end(self._active_turn_id)

                            _turn_has_audio = False

                            # Advance turn ID so any next reply gets a clean timeline
                            # even if the prior turn was interrupted.
                            self._active_turn_id += 1

                            # Graceful GoAway reconnect once turn finishes
                            if self._go_away_pending:
                                if _go_away_task is not None and not _go_away_task.done():
                                    _go_away_task.cancel()
                                    _go_away_task = None
                                _trigger_go_away_reconnect()
                                return

                            # If this turn_complete ends an interrupted response, clear the
                            # flag and skip all further processing for that turn.
                            if self._interrupted:
                                self._interrupted = False
                                in_buf  = []
                                out_buf = []
                                self._visemes.reset()
                                continue

                            full_in = " ".join(in_buf).strip()
                            if full_in:
                                _low_in = re.sub(r"[^\w\s]", " ", full_in.casefold())
                                _aname = (self._asst_name or "friday").strip().casefold()
                                _wake_phrases = [
                                    f"open {_aname}", f"show {_aname}", f"hey {_aname}",
                                    f"wake up {_aname}", "open friday", "show friday",
                                ]
                                _cwe = getattr(getattr(self.ui, "_win", None), "_wake_engine", None)
                                if _cwe is not None and _cwe._enabled:
                                    for _ap in _cwe.all_active_phrases():
                                        _np = re.sub(r"[^\w\s]", " ", _ap.casefold()).strip()
                                        if _np and _np not in _wake_phrases:
                                            _wake_phrases.append(_np)
                                if any(p in _low_in for p in _wake_phrases) and hasattr(self.ui, "activate_window"):
                                    self.ui.activate_window()
                                self._last_out_logged = ""   # new exchange
                                self.ui.write_log(f"You: {full_in}")
                                self._session_log.append(f"User: {full_in}")
                                try:
                                    await asyncio.to_thread(self._conv_archive.record_turn, "user", full_in, source="voice")
                                except Exception:
                                    pass
                                if self._intel is not None:
                                    try:
                                        _t = self._intel.prepare_turn(full_in)
                                        self._active_interaction_id = _t.get("interaction_id", "")
                                        self._active_tool_results = []
                                        if self._emotion_tracker is not None:
                                            _es = self._emotion_tracker.update(full_in)
                                            self._apply_emotion_to_ui(_es)
                                        else:
                                            from core.audio_features import detect_voice_emotion
                                            _emo = detect_voice_emotion(text=full_in).get("emotion", "calm")
                                            self._apply_emotion_to_ui({"emotion": _emo, "tone": "balanced", "intensity": 0.6})
                                    except Exception:
                                        pass
                                if self._dashboard:
                                    asyncio.create_task(self._dashboard.broadcast({
                                        "type": "log", "speaker": "user",
                                        "text": full_in,
                                        "ts": datetime.now().isoformat(),
                                    }))
                            in_buf = []

                            full_out = " ".join(out_buf).strip()
                            # Second line of defence: even if a repeat slips
                            # into a *fresh* buffer after a flush, never log the
                            # same answer (or a tail of it) twice in a row.
                            if full_out and len(full_out) >= _REPEAT_MIN and self._last_out_logged:
                                if full_out in self._last_out_logged:
                                    full_out = ""
                            if full_out:
                                self._last_out_logged = full_out
                                try:
                                    _ai = getattr(getattr(self.ui, "_win", None), "_audio_intel", None)
                                    if _ai is not None:
                                        _ai.update_assistant_output_text(full_out)
                                except Exception:
                                    pass
                                self.ui.write_log(f"{self._asst_name}: {full_out}")
                                self._session_log.append(f"{self._asst_name}: {full_out}")
                                try:
                                    await asyncio.to_thread(self._conv_archive.record_turn, "assistant", full_out, source="voice")
                                except Exception:
                                    pass
                                try:
                                    save_session_checkpoint(self._session_log[-10:], reason="turn")
                                except Exception:
                                    pass
                                if self._intel is not None:
                                    try:
                                        self._intel.record_response(
                                            self._active_interaction_id,
                                            full_out,
                                            tool_results=list(self._active_tool_results),
                                        )
                                        self._active_tool_results = []
                                    except Exception:
                                        pass
                                try:
                                    from core.emotional_intelligence import analyze_emotion
                                    _out_emo = analyze_emotion(text=full_out)
                                    if _out_emo.get("emotion") != "calm":
                                        self._apply_emotion_to_ui(_out_emo)
                                except Exception:
                                    pass
                                if self._dashboard:
                                    asyncio.create_task(self._dashboard.broadcast({
                                        "type": "log", "speaker": "friday",
                                        "text": full_out,
                                        "ts": datetime.now().isoformat(),
                                    }))
                            out_buf = []

                            if self._vision_close_pending:
                                # This turn_complete IS the vision answer — close camera + release busy flag
                                self._vision_close_pending = False
                                self._vision_busy = False
                                async def _cam_close():
                                    await asyncio.sleep(2.0)
                                    self.ui.stop_camera_stream()
                                asyncio.create_task(_cam_close())

                    if response.tool_call:
                        from core.tool_runtime import ToolRuntime
                        calls = list(response.tool_call.function_calls)
                        for fc in calls:
                            print(f"[F.R.I.D.A.Y.] 📞 {fc.name}")
                        if len(calls) > 1 and all(ToolRuntime.is_parallel_safe(fc.name) for fc in calls):
                            fn_responses = list(await asyncio.gather(*(self._execute_tool(fc) for fc in calls)))
                        else:
                            fn_responses = []
                            i = 0
                            while i < len(calls):
                                if ToolRuntime.is_parallel_safe(calls[i].name):
                                    j = i + 1
                                    while j < len(calls) and ToolRuntime.is_parallel_safe(calls[j].name):
                                        j += 1
                                    if j - i > 1:
                                        fn_responses.extend(await asyncio.gather(*(self._execute_tool(fc) for fc in calls[i:j])))
                                        i = j
                                        continue
                                fn_responses.append(await self._execute_tool(calls[i]))
                                i += 1
                        await self.session.send_tool_response(
                            function_responses=fn_responses
                        )
                        await self._flush_pending_vision()
        except Exception as e:
            print(f"[F.R.I.D.A.Y.] ❌ Recv: {e}")
            traceback.print_exc()
            raise
        finally:
            if _go_away_task is not None and not _go_away_task.done():
                _go_away_task.cancel()

    async def _play_audio(self):
        print("[F.R.I.D.A.Y.] 🔊 Play started")

        _spk_name = get_output_device()
        _dev_info = audio_devices.resolve_info(_spk_name, "output")
        _spk_dev  = _dev_info["index"]
        _host_api = _dev_info["host_api"]
        if _spk_dev is not None:
            print(f"[F.R.I.D.A.Y.] 🔊 Output device: {_spk_name} ({_host_api})")

        _writer_mode = get_audio_writer_mode()
        if _writer_mode == "dedicated":
            await self._play_audio_dedicated(_spk_name, _spk_dev, _host_api)
            return

        # ── Legacy rollback writer (kept intact for A/B comparison) ──────────
        def _open_spk(dev):
            st = sd.RawOutputStream(
                samplerate=RECEIVE_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_SIZE,
                device=dev,
            )
            st.start()
            return st

        try:
            stream = _open_spk(_spk_dev)
        except Exception as _e:
            # A chosen output that the host API accepts by name but refuses to
            # open (exclusive mode, wrong sample rate, device asleep) must not
            # cost the user their voice. Fall back to the default and say so.
            if _spk_dev is None:
                raise
            print(f"[F.R.I.D.A.Y.] ⚠️  Output device '{_spk_name}' failed: {_e} — using default")
            self.ui.write_log(f"SYS: Speaker '{_spk_name}' unavailable — using system default.")
            stream = _open_spk(None)

        # Ask the device how far behind the speakers actually are, rather than
        # assuming. This is what the echo tail is sized from, so a machine with a
        # large audio buffer gets a correspondingly longer guard — and one with a
        # tiny buffer is not penalised with a delay it does not need.
        try:
            lat = float(getattr(stream, "latency", 0.0) or 0.0)
            if 0.0 < lat < 1.0:
                self._out_latency = lat
            print(f"[F.R.I.D.A.Y.] 🔊 Output latency {self._out_latency*1000:.0f} ms "
                  f"→ echo tail {(self._out_latency + _TAIL_MARGIN)*1000:.0f} ms")
        except Exception:
            pass

        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        self.audio_in_queue.get(),
                        timeout=0.1
                    )
                except asyncio.TimeoutError:
                    if (
                        self._turn_done_event
                        and self._turn_done_event.is_set()
                        and self.audio_in_queue.empty()
                    ):
                        self.set_speaking(False)
                        self._turn_done_event.clear()
                    continue

                self.set_speaking(True)

                # Batch all immediately-available chunks into one write to reduce
                # thread-pool round-trips (was one asyncio.to_thread per 50ms slice).
                # Cap at ~200 ms so interrupt() still stops audio within ~200 ms.
                batch = bytearray(chunk)
                while len(batch) < 9600:   # 9600 bytes ≈ 200 ms at 24 kHz / 16-bit mono
                    try:
                        batch.extend(self.audio_in_queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break

                # Drive the HUD waveform and the avatar's mouth from FRIDAY's
                # own voice. The batch is up to 200 ms long, so we hand over a
                # *schedule* of 20 ms viseme frames instead of a single averaged
                # level and let the HUD play it out in step with the audio.
                try:
                    pcm = np.frombuffer(bytes(batch), dtype=np.int16)
                    hop = _VIS_HOP / RECEIVE_SAMPLE_RATE
                    frames = _pcm_visemes(pcm, sr=RECEIVE_SAMPLE_RATE)
                    # When does this batch become audible? The stream was
                    # started at launch and its callback has been pulling
                    # silence ever since, so the first bytes of a reply reach
                    # the speaker about one callback period later — NOT one
                    # buffer later. `stream.latency` reports the buffer's
                    # capacity, which is how much can be queued ahead, and on
                    # Windows that is commonly 300-500 ms. Anchoring on it put
                    # the entire schedule a buffer late; that is the half second
                    # of lag, and it grew with whatever the device reported.
                    #
                    # After the anchor nothing needs measuring: the device
                    # consumes at exactly realtime, so each batch sounds one
                    # batch-duration after the one before it. The cursor is
                    # re-anchored only when it leaves the range physically
                    # possible — behind `now` means the device drained and this
                    # batch starts a fresh stretch of speech, while further
                    # ahead than the buffer can hold means it has drifted.
                    now = time.time()
                    horizon = self._out_latency + _CURSOR_SLACK
                    if not (now <= self._play_cursor <= now + horizon):
                        self._play_cursor = now + _FIRST_SOUND
                    at = self._play_cursor
                    # Advance by the batch's own duration whether or not it
                    # yielded frames, so a block too short to analyse cannot
                    # shift everything after it out of step with the audio.
                    self._play_cursor += pcm.size / RECEIVE_SAMPLE_RATE
                    if frames:
                        frames = self._visemes.frames(frames, hop)
                        self.ui.push_visemes(frames, hop, at)
                        # Barge-in needs to know what we are playing, not just
                        # how loud: the guard subtracts this from the microphone.
                        self._out_level = max(f[0] for f in frames)
                        self._echo.note_output(pcm, RECEIVE_SAMPLE_RATE,
                                               self._out_level)
                    else:
                        lvl = _pcm_level(pcm)
                        self.ui.set_audio_level(lvl)
                        self._out_level = lvl
                        self._echo.note_output(pcm, RECEIVE_SAMPLE_RATE, lvl)
                except Exception:
                    pass

                try:
                    await asyncio.to_thread(stream.write, bytes(batch))
                except (RuntimeError, asyncio.CancelledError):
                    break   # executor shutting down — exit cleanly
        except Exception as e:
            print(f"[F.R.I.D.A.Y.] ❌ Play: {e}")
            raise
        finally:
            self.set_speaking(False)
            stream.stop()
            stream.close()

    async def _play_audio_dedicated(self, _spk_name: str, _spk_dev, _host_api: str):
        """Dedicated writer thread + decoupled visual/echo worker (Phase 2)."""
        import queue as _queue

        vis_q: _queue.Queue = _queue.Queue(maxsize=64)
        vis_stop = threading.Event()

        def _visual_worker() -> None:
            rolling = RollingVisemeExtractor()
            while not vis_stop.is_set():
                try:
                    raw_in, at_wall, tid, sr = vis_q.get(timeout=0.1)
                except _queue.Empty:
                    continue
                # Coalesce backlog under heavy CPU so visemes never stall or fall seconds behind audio
                skipped = 0
                while skipped < 6:
                    try:
                        raw_in, at_wall, tid, sr = vis_q.get_nowait()
                        skipped += 1
                    except _queue.Empty:
                        break
                t0 = time.monotonic()
                try:
                    pcm = np.frombuffer(raw_in, dtype=np.int16)
                    hop = _VIS_HOP / sr
                    frames = rolling.extract(pcm, sr=sr, turn_id=tid)
                    if frames:
                        frames = self._visemes.frames(frames, hop)
                        self.ui.push_visemes(frames, hop, at_wall, turn_id=tid)
                        self._out_level = max(f[0] for f in frames)
                        self._echo.note_output(pcm, sr, self._out_level)
                    else:
                        lvl = _pcm_level(pcm)
                        self.ui.set_audio_level(lvl)
                        self._out_level = lvl
                        self._echo.note_output(pcm, sr, lvl)
                except Exception:
                    pass
                finally:
                    dt_ms = (time.monotonic() - t0) * 1000.0
                    w = self._audio_writer
                    if w is not None and w._metrics is not None and w._metrics.turn_id == tid:
                        w._metrics.viseme_cost_ms.append(dt_ms)

        vis_thread = threading.Thread(target=_visual_worker, name="friday-audio-visual", daemon=True)
        vis_thread.start()

        def _enqueue_visual(raw_in: bytes, at_wall: float, tid: int, sr: int) -> None:
            # Drop oldest obsolete visual frame rather than ever stalling audio!
            try:
                if vis_q.full():
                    try:
                        vis_q.get_nowait()
                    except _queue.Empty:
                        pass
                vis_q.put_nowait((raw_in, at_wall, tid, sr))
            except Exception:
                pass

        def _open_stream(out_rate: int, write_frames: int):
            def _open_one(dev):
                st = sd.RawOutputStream(
                    samplerate=out_rate,
                    channels=CHANNELS,
                    dtype="int16",
                    blocksize=write_frames,
                    device=dev,
                )
                st.start()
                return st
            try:
                return _open_one(_spk_dev)
            except Exception as _e:
                if _spk_dev is None:
                    raise
                print(f"[F.R.I.D.A.Y.] ⚠️  Output device '{_spk_name}' failed: {_e} — using default")
                self.ui.write_log(f"SYS: Speaker '{_spk_name}' unavailable — using system default.")
                return _open_one(None)

        def _on_summary(metrics) -> None:
            metrics.input_overflows = self._input_overflows
            self._input_overflows = 0
            try:
                from core.realtime_analytics import get_analytics
                alert = get_analytics().record_audio_turn(metrics.summary_dict())
                if alert is not None:
                    self.ui.write_log(f"SYS: {alert['message']}")
            except Exception:
                pass
            print(metrics.format_summary())

        def _on_error(msg: str) -> None:
            print(f"[F.R.I.D.A.Y.] ⚠️  AudioWriter: {msg}")
            try:
                self.ui.write_log(f"SYS: Audio output issue — {msg}")
            except Exception:
                pass

        try:
            import google.genai as _genai_mod
            _sdk_ver = str(getattr(_genai_mod, "__version__", ""))
        except Exception:
            _sdk_ver = ""

        # Prefer low-jitter Windows WASAPI 48 kHz output (resampled cleanly by StreamingResampler)
        _out_rate = RECEIVE_SAMPLE_RATE
        _write_frames = 1440  # 60 ms @ 24 kHz fallback
        _wasapi = audio_devices.resolve_wasapi_output(_spk_name)
        if _wasapi is not None:
            _spk_dev = _wasapi["index"]
            _host_api = _wasapi["host_api"]
            _out_rate = int(_wasapi["samplerate"])
            _write_frames = 2880  # 60 ms @ 48 kHz on WASAPI
            print(f"[F.R.I.D.A.Y.] 🔊 Switched to low-jitter {_host_api}: {_wasapi['name']} ({_out_rate} Hz)")

        writer = DedicatedAudioWriter(
            _open_stream,
            input_rate=RECEIVE_SAMPLE_RATE,
            output_rate=_out_rate,
            write_frames=_write_frames,
            prime_ms=get_audio_prime_ms(),     # default 200 ms adaptive jitter cushion
            prime_timeout_ms=450.0,
            rebuffer_ms=140.0,
            adaptive_prime=True,
            starve_hysteresis_ms=60.0,
            on_played_batch=_enqueue_visual,
            on_speaking_change=self.set_speaking,
            on_turn_summary=_on_summary,
            on_error=_on_error,
            host_api=_host_api,
            device_index=_spk_dev,
            conn_gen=self._conn_gen,
            sdk_version=_sdk_ver,
            effective_voice=get_voice(),
            model=LIVE_MODEL,
            api_version="v1alpha" if self._enhanced_live else "v1beta",
        )
        self._audio_writer = writer
        writer.start()
        try:
            while True:
                await asyncio.sleep(0.25)
                if writer.reported_latency_s > 0.0:
                    self._out_latency = writer.reported_latency_s
        except asyncio.CancelledError:
            raise
        finally:
            self._audio_writer = None
            vis_stop.set()
            writer.stop(timeout=2.0)
            self.set_speaking(False)

    async def _send_startup_greeting(self) -> None:
        """Greet once on a foreground launch, using the normal Live voice."""
        if self._startup_handled or self.session is None:
            return

        # A quiet launch must stay quiet on later reconnects, too. Reuse the
        # existing preference so anyone who disabled startup speech stays opted out.
        self._startup_handled = True
        window = getattr(self.ui, "_win", None)
        if window is not None:
            bg_launch = bool(getattr(window, "_is_background_launch", False))
            fw = getattr(window, "_friday_web", None)
            fw_open = bool(
                fw is not None
                and not bg_launch
                and getattr(fw, "is_window_open", lambda: False)() is True
            )
            visible = bool(window.isVisible()) or fw_open
        else:
            visible = True
        if not self._awake or not visible:
            return
        if not get_brief_enabled():
            return

        prompt = (
            "[STARTUP_GREETING] Say only the following line verbatim in English. "
            "Do not use tools or add anything. Then wait for the user.\n"
            + STARTUP_GREETING
        )
        await self.session.send_client_content(
            turns={"role": "user", "parts": [{"text": prompt}]},
            turn_complete=True,
        )

    # ── Session memory ──────────────────────────────────────────────────────────

    async def _save_session_summary(self) -> None:
        """Summarise the current session in 1-2 sentences and save to long_term.json."""
        log = self._session_log
        if len(log) < 3:          # need at least one exchange to be worth saving
            return
        self._session_log = []    # reset immediately so the next session starts clean

        memory = load_memory()
        lang_entry = memory.get("identity", {}).get("language", {})
        lang = (lang_entry.get("value", "") if isinstance(lang_entry, dict) else str(lang_entry)).strip()
        lang = lang or "English"

        convo = "\n".join(log[-40:])   # cap at last 40 turns to stay within token budget
        prompt = (
            f"Summarize this conversation in 1-2 sentences in {lang}. "
            "Focus on what the user accomplished or discussed. "
            "Output ONLY the summary text, nothing else:\n\n" + convo
        )
        try:
            from core import gemini
            summary = await asyncio.to_thread(
                gemini.text, prompt, gemini.SMART, None, 30_000,
            )
            if summary:
                save_session_summary(summary, lang)
                await asyncio.to_thread(self._conv_archive.set_summary, summary, language=lang)
            if self._intel is not None:
                self._intel.memory.save_session_thread()
        except Exception as e:
            print(f"[Memory] ⚠️ Session summary failed: {e}")

    async def _run_reminders_and_tuning(self) -> None:
        """Evaluate contextual reminders and automated performance tuning."""
        from core.contextual_reminders import ContextualReminderEngine
        from core.perf_tuner import get_perf_tuner
        from memory.config_manager import get_auto_perf_tuning
        eng = ContextualReminderEngine()
        last_tune = 0.0
        while True:
            await asyncio.sleep(25)
            now = time.monotonic()
            # 1. Contextual reminders (time, app focus, idle, metric threshold)
            try:
                import psutil as _ps
                active_app = ""
                try:
                    from core.desktop_lifecycle import get_foreground_window_info
                    active_app = str((get_foreground_window_info() or {}).get("process") or "")
                except Exception:
                    pass
                idle_sec = max(0.0, now - float(self._last_user_speech or now))
                metrics = {
                    "cpu_percent": float(_ps.cpu_percent(interval=None)),
                    "ram_percent": float(_ps.virtual_memory().percent),
                }
                due = await asyncio.to_thread(
                    eng.evaluate_due, active_app=active_app, idle_seconds=idle_sec, metrics=metrics
                )
                for rem in due:
                    msg = f"[CONTEXTUAL REMINDER] {rem.get('message', '')}"
                    self.ui.write_log(f"REMINDER: {rem.get('message', '')}")
                    if self.session and self._awake:
                        with self._speaking_lock:
                            speaking = self._is_speaking
                        if not speaking:
                            try:
                                await self.session.send_client_content(
                                    turns={"role": "user", "parts": [{"text": f"Announce this reminder naturally: {rem.get('message', '')}"}]},
                                    turn_complete=True,
                                )
                            except Exception:
                                pass
            except Exception as _re:
                print(f"[Reminders] ⚠️ {_re}")

            # 2. Automated performance tuning + predictive task refresh (every 60s)
            if (now - last_tune) >= 60.0:
                last_tune = now
                try:
                    if get_auto_perf_tuning():
                        rep = await asyncio.to_thread(get_perf_tuner().apply_runtime_tuning)
                        if hasattr(self.ui, "set_hud_interval"):
                            self.ui.set_hud_interval(int(rep.get("hud_interval_ms", 16)))
                    self._refresh_ui_suggestions()
                except Exception:
                    pass

    # ── System monitor ──────────────────────────────────────────────────────────

    async def _run_system_monitor(self) -> None:
        """Background task: voice alerts when metrics exceed thresholds."""
        while True:
            await asyncio.sleep(10)
            alert = await asyncio.to_thread(self._sys_monitor.check)
            if not alert or not self.session or not self._awake:
                continue
            # Don't interrupt an active conversation
            with self._speaking_lock:
                speaking = self._is_speaking
            if speaking or (time.monotonic() - self._last_user_speech) < 10:
                continue
            try:
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": alert}]},
                    turn_complete=True,
                )
            except Exception as e:
                print(f"[Monitor] ⚠️ Could not send alert: {e}")

    # ── Background monitor ──────────────────────────────────────────────────────

    async def _run_background_monitor(self) -> None:
        """Check user-configured topics once per day; speak alerts when new headlines appear."""
        await asyncio.sleep(300)          # wait 5 min after startup before first check
        while True:
            if self.session and self._awake:
                # Don't interrupt if user spoke recently or F.R.I.D.A.Y. is mid-sentence
                with self._speaking_lock:
                    speaking = self._is_speaking
                recent_speech = (time.monotonic() - self._last_user_speech) < 30
                if not speaking and not recent_speech:
                    try:
                        alerts = await asyncio.to_thread(monitor_check_all)
                        memory = load_memory()
                        lang_e = memory.get("identity", {}).get("language", {})
                        lang   = (lang_e.get("value", "") if isinstance(lang_e, dict) else str(lang_e)).strip() or "English"
                        for alert in alerts:
                            msg = (
                                f"{alert}\n\n"
                                f"Inform the user about this development naturally in {lang}. "
                                "One brief sentence only."
                            )
                            await self.session.send_client_content(
                                turns={"role": "user", "parts": [{"text": msg}]},
                                turn_complete=True,
                            )
                            print("[F.R.I.D.A.Y.] Monitor alert sent.")
                            await asyncio.sleep(6)   # gap between consecutive alerts
                    except Exception as e:
                        print(f"[Monitor] ⚠️ Background check error: {e}")
            await asyncio.sleep(1800)     # check every 30 minutes

    # ── Proactive mode ──────────────────────────────────────────────────────────

    async def _run_proactive_mode(self) -> None:
        """
        Background task: periodically checks if the user has been silent long enough,
        then hands time + memory context to Gemini so it can decide what (if anything)
        to say proactively. No hardcoded rules — Gemini makes the call.
        """
        while True:
            await asyncio.sleep(60)   # evaluate once per minute

            if not self.session or not self._awake:
                continue

            with self._speaking_lock:
                speaking = self._is_speaking
            if speaking:
                continue

            if not self._proactive.should_trigger(self._last_user_speech):
                continue

            self._proactive.mark_triggered()

            try:
                memory       = await asyncio.to_thread(load_memory)
                monitors     = await asyncio.to_thread(list_monitors)
                recent_turns = self._session_log[-8:] if self._session_log else []
                prompt = self._proactive.build_prompt(
                    memory       = memory,
                    monitors     = monitors or None,
                    recent_turns = recent_turns or None,
                )
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": prompt}]},
                    turn_complete=True,
                )
                print("[F.R.I.D.A.Y.] Proactive check-in.")
            except Exception as e:
                print(f"[Proactive] ⚠️ {e}")

    # ── Phone audio relay ────────────────────────────────────────────────────────

    async def _relay_phone_audio(self) -> None:
        """Forward phone mic PCM chunks from dashboard queue into the Gemini Live session."""
        q = self._dashboard._phone_audio_queue
        while True:
            try:
                chunk = await asyncio.wait_for(q.get(), timeout=1.0)
            except asyncio.TimeoutError:
                # No audio for 1 s → phone mic inactive, give PC mic back
                self._phone_active = False
                continue
            self._phone_active = True   # phone is streaming — silence PC mic
            with self._speaking_lock:
                speaking = self._is_speaking
            if not speaking and not self.ui.muted:
                try:
                    self.out_queue.put_nowait(chunk)
                except asyncio.QueueFull:
                    pass

    def _on_phone_connected(self) -> None:
        self.ui.write_log("SYS: Phone connected via Remote Dashboard.")
        self.ui.notify_phone_connected()

    # ── dashboard command relay ─────────────────────────────────────────────

    async def _process_dashboard_commands(self) -> None:
        while True:
            try:
                text = await asyncio.wait_for(
                    self._dashboard._command_queue.get(), timeout=0.5
                )
                if not text:
                    continue
                # Wait up to 8s for session to become ready after a wake
                for _ in range(80):
                    if self.session:
                        break
                    await asyncio.sleep(0.1)
                if self.session:
                    # A remote command is deliberate control and the phone user
                    # has no desktop WAKE button — so it wakes F.R.I.D.A.Y. if asleep.
                    if self._wake_enabled and not self._awake:
                        self.wake(reason="remote command")
                    await self.session.send_client_content(
                        turns={"role": "user", "parts": [{"text": text}]},
                        turn_complete=True,
                    )
                    self.ui.write_log(f"[Web]: {text}")
                else:
                    print(f"[Dashboard] Dropped command (no session): {text}")
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                print(f"[Dashboard] Command error: {e}")
                await asyncio.sleep(0.5)

    # ── main loop ───────────────────────────────────────────────────────────

    async def run(self):
        self._loop = asyncio.get_event_loop()
        self._reconnect_event = asyncio.Event()

        # ── Wire the shared core services to the interface ───────────────────
        # The confirmation gate is useless without a way to ask, and a memory
        # trim is invisible without a way to say so. Both are bound once here
        # rather than passed down through every action signature.
        confirm_gate.bind(
            show = self.ui.show_confirm,
            hide = self.ui.hide_confirm,
            log  = self.ui.write_log,
        )
        set_trim_notifier(self.ui.write_log)

        # Tell the device picker the exact rates the streams open at, from the
        # constants that actually open them — so it can never list a device that
        # cannot be opened at them.
        audio_devices.configure(SEND_SAMPLE_RATE, RECEIVE_SAMPLE_RATE)

        # Enumerate audio devices off-thread. The settings drawer must never pay
        # for host-API enumeration on the Qt thread.
        audio_devices.prefetch()

        # Start dashboard (optional — needs: pip install fastapi "uvicorn[standard]" cryptography)
        try:
            from dashboard.server import DashboardServer
            self._dashboard = DashboardServer()
            self._dashboard.set_connect_callback(self._on_phone_connected)
            asyncio.create_task(self._dashboard.serve())
            # Runs for the whole lifetime, not just inside an active session
            asyncio.create_task(self._process_dashboard_commands())
        except Exception as e:
            print(f"[Dashboard] Disabled: {e}")
            self._dashboard = None

        while True:
            try:
                self._stop_standby_wake_mic()
                print("[F.R.I.D.A.Y.] Connecting...")
                self.ui.set_state("THINKING")
                _resumed_with = self._resume_handle is not None
                config = self._build_config()

                # Fresh client on every reconnect — avoids stale HTTP session state
                # v1alpha carries proactive audio; if it gets rejected we fall
                # back to v1beta.
                client = genai.Client(
                    api_key=_get_api_key(),
                    http_options={"api_version": "v1alpha" if self._enhanced_live else "v1beta"}
                )

                async with (
                    client.aio.live.connect(model=LIVE_MODEL, config=config) as session,
                    _TaskGroup() as tg,
                ):
                    self.session          = session
                    self.audio_in_queue   = asyncio.Queue()
                    self.out_queue        = asyncio.Queue(maxsize=200)
                    self._turn_done_event = asyncio.Event()

                    # Reset transient state that must not carry over from a previous session
                    self._pending_vision       = None
                    self._vision_cam_active    = False
                    self._vision_close_pending = False
                    self._vision_busy          = False
                    self._vision_last_time     = 0.0
                    self._interrupted          = False
                    self._go_away_pending      = False
                    self._conn_gen            += 1
                    self._active_turn_id      += 1
                    self._cancelled_turn_id    = 0

                    print("[F.R.I.D.A.Y.] Connected.")
                    if _resumed_with:
                        # Say it plainly: the difference between "it reconnected"
                        # and "it reconnected and still knows what we were doing"
                        # is the whole point, and it is invisible otherwise.
                        self.ui.write_log("SYS: Reconnected — conversation restored.")

                    # Wake word: if enabled, come up ASLEEP (mic gated, silent)
                    # until the user says "Hey Jarvis" or taps wake in the UI.
                    if self._wake_enabled:
                        self._ensure_wake_detector()
                        self._awake = False
                        self.ui.set_state("SLEEPING")
                        self.ui.write_log("SYS: F.R.I.D.A.Y. online — sleeping. Say 'Hey Jarvis' to wake me.")
                    else:
                        self._awake = True
                        self.ui.set_state("LISTENING")
                        self.ui.write_log("SYS: F.R.I.D.A.Y. online.")

                    if self._dashboard:
                        await self._dashboard.broadcast({"type": "status", "state": "active"})

                    self._reconnect_event.clear()  # ignore requests from before this session
                    tg.create_task(self._watch_reconnect())
                    tg.create_task(self._send_realtime())
                    tg.create_task(self._listen_audio())
                    tg.create_task(self._receive_audio())
                    tg.create_task(self._play_audio())
                    tg.create_task(self._run_system_monitor())
                    tg.create_task(self._run_background_monitor())
                    tg.create_task(self._run_proactive_mode())
                    tg.create_task(self._run_sleep_watch())
                    tg.create_task(self._run_reminders_and_tuning())
                    tg.create_task(self._run_continuous_screen_watch())
                    if self._dashboard:
                        tg.create_task(self._relay_phone_audio())

                    await self._send_startup_greeting()

            except KeyboardInterrupt:
                raise
            except SystemExit:
                raise
            except BaseException as e:
                # Catches both Exception and BaseExceptionGroup (Python 3.11+
                # TaskGroup raises BaseExceptionGroup when tasks are cancelled
                # externally, which `except Exception` would miss, letting the
                # exception escape the while-loop and causing asyncio.run() to
                # start shutdown — resulting in "executor after shutdown" errors).
                # Voluntary reconnect (voice change) — not an error. Rebuild the
                # session immediately with no backoff and no scary logs.
                if _is_reconnect_signal(e):
                    print("[F.R.I.D.A.Y.] Voluntary reconnect requested.")
                    if not _keep_context_of(e):
                        # A deliberate clean slate (voice change) — drop the
                        # handle so the next connect really does start empty.
                        self._resume_handle = None
                    self._conn_backoff = 0
                    continue

                # A resumption handle the server will not accept — expired, or
                # belonging to a session it has since dropped. Without this, the
                # same dead handle would be replayed on every retry and the
                # assistant would never come back at all: the feature meant to
                # survive a reconnect would be the thing preventing one. Drop it
                # once and let the next attempt start clean.
                if _resumed_with and (
                    "resum" in str(e).lower()
                    or "handle" in str(e).lower()
                    or "INVALID_ARGUMENT" in str(e)
                    or "NOT_FOUND" in str(e)
                ):
                    print("[F.R.I.D.A.Y.] 🔗 Resumption handle rejected — restoring from local session checkpoint")
                    if self._session_log:
                        save_session_checkpoint(self._session_log[-10:], reason="resumption_rejected")
                    self.ui.write_log("SYS: Live handle expired — continuing smoothly from local context checkpoint.")
                    self._resume_handle = None
                    self._conn_backoff = 0
                    continue

                err_str = str(e)
                print(f"[F.R.I.D.A.Y.] Error ({type(e).__name__}): {e}")
                traceback.print_exc()

                # Turn-taking / media / thinking knobs rejected by the server
                # (preview API drift) — drop them first, because they are the
                # newest fields and the cheapest to lose. Proactive audio is
                # tried again on the next pass if the error persists.
                if self._tuned_live and (
                    "INVALID_ARGUMENT" in err_str
                    or "Unknown name" in err_str
                    or "unexpected keyword" in err_str
                    or "realtime_input" in err_str.lower()
                    or "media_resolution" in err_str.lower()
                    or "thinking" in err_str.lower()
                ):
                    self._tuned_live = False
                    print("[F.R.I.D.A.Y.] Live tuning rejected — reconnecting without it.")
                    continue

                # Proactive audio rejected by the server (preview API drift) —
                # drop it and reconnect with the plain config.
                if self._enhanced_live and (
                    "INVALID_ARGUMENT" in err_str
                    or "proactiv" in err_str.lower()
                    or "Unknown name" in err_str
                    or "unexpected keyword" in err_str
                ):
                    self._enhanced_live = False
                    self.ui.write_log(
                        "SYS: Proactive audio unavailable — reconnecting without it."
                    )
                    continue

                # Invalid API key — only prompt re-configuration on explicit key rejection
                if _is_auth_key_error(err_str):
                    self.ui.write_log("ERR: API key rejected — please verify or update your key.")
                    self.ui.set_state("SLEEPING")
                    self.ui.prompt_reconfig()
                    while not self.ui._win._ready:
                        await asyncio.sleep(1)
                    print("[F.R.I.D.A.Y.] New API key saved — reconnecting...")
                    self._conn_backoff = 3
                    continue

                # WebSocket 1007 / protocol argument mismatch (NOT an invalid API key):
                # step down preview flags or resumption handle gracefully.
                if "1007" in err_str:
                    if self._tuned_live:
                        self._tuned_live = False
                        self._conn_backoff = 1
                        continue
                    if self._enhanced_live:
                        self._enhanced_live = False
                        self._conn_backoff = 1
                        continue
                    if self._resume_handle is not None:
                        self._resume_handle = None
                        self._conn_backoff = 1
                        continue

                # Network / timeout errors — log clearly and back off
                is_net_err = any(k in err_str for k in (
                    "TimeoutError", "timed out", "getaddrinfo", "CancelledError",
                    "ConnectionRefusedError", "OSError", "Cannot connect",
                ))
                if is_net_err:
                    _conn_backoff = min(getattr(self, "_conn_backoff", 3) * 2, 60)
                    self._conn_backoff = _conn_backoff
                    self.ui.write_log(
                        f"NET: Connection failed — retrying in {_conn_backoff}s. "
                        "(a VPN may be required)"
                    )
                else:
                    self._conn_backoff = 3
            finally:
                self.session = None
                # Only save if there was a real conversation (≥3 turns)
                if len(self._session_log) >= 3:
                    asyncio.create_task(self._save_session_summary())
                self._start_standby_wake_mic()

            self.set_speaking(False)
            self.ui.set_state("SLEEPING")

            if self._dashboard:
                await self._dashboard.broadcast({"type": "status", "state": "sleeping"})

            delay = getattr(self, "_conn_backoff", 3)
            print(f"[F.R.I.D.A.Y.] Reconnecting in {delay}s...")
            await asyncio.sleep(delay)

def main():
    # Ensure windowless launches (PyInstaller console=False or pythonw.exe) always have
    # writable stdout/stderr streams so print() or libraries never fail on NoneType.
    if sys.stdout is None or sys.stderr is None:
        try:
            from core.security import user_data_dir
            log_dir = user_data_dir() / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_f = open(log_dir / "runtime.log", "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = log_f
            if sys.stderr is None:
                sys.stderr = log_f
        except Exception:
            import os as _os
            devnull = open(_os.devnull, "w", encoding="utf-8")
            if sys.stdout is None:
                sys.stdout = devnull
            if sys.stderr is None:
                sys.stderr = devnull

    from PyQt6.QtWidgets import QApplication
    from core.desktop_lifecycle import SingleInstanceGuard, parse_launch_args

    args = parse_launch_args()
    if args["settings"]:
        action = "settings"
    elif args["background"]:
        action = "background"
    elif args["fullscreen"]:
        action = "fullscreen"
    else:
        action = "activate"

    # Initialize QApplication early so single-instance IPC runs BEFORE audio/backend!
    app = QApplication.instance() or QApplication(sys.argv)
    guard = SingleInstanceGuard()
    if not guard.try_acquire_or_forward(action):
        # Another F.R.I.D.A.Y. instance already exists and was signaled to activate.
        return

    ui = FridayUI(
        "face.png",
        fullscreen=args["fullscreen"],
        background=args["background"],
        open_settings=args["settings"],
    )
    guard.activation_received.connect(ui._win.handle_ipc_activation)

    def runner():
        ui.wait_for_api_key()
        friday = FridayLive(ui)
        try:
            asyncio.run(friday.run())
        except KeyboardInterrupt:
            print("\n🔴 Shutting down...")
        except Exception:
            traceback.print_exc()

    threading.Thread(target=runner, daemon=True).start()
    try:
        ui.root.mainloop()
    finally:
        guard.release()

if __name__ == "__main__":
    main()