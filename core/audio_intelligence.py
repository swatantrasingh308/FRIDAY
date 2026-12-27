"""
Live Audio Intelligence Engine for F.R.I.D.A.Y. (Part B).

Handles:
  - Dedicated tagged streams: USER_MIC, MEET_TAB, APP_AUDIO, SYSTEM_AUDIO, ASSISTANT_OUTPUT
  - Real Windows WASAPI shared-mode loopback capture via PyAudioWPatch (USB, Bluetooth,
    speakers, headphones, non-default communications outputs)
  - Honest selected-application capability checks (never labels whole Chrome process "Meet only")
  - Sample conversion / downmixing / resampling to 16 kHz mono int16 once per stream
  - Streaming VAD + optional local Vosk ASR (en-US, en-IN, hi-IN)
  - Bounded 90-second RAM-only rolling context (NEVER persisted, NEVER fed to RL/long-term memory)
  - English / Hindi / Hinglish question detection, self-correction merging
    ("Friday ... sorry, Monday."), and non-speech alert/music suppression
  - Strict command-channel isolation: remote audio is CONTEXT-ONLY (cannot invoke tools!)
  - TTS output tagging & playback echo suppression (never replies to itself!)
  - 4 reply modes: ask_on_demand | private_suggestions | read_aloud | meet_chat_draft
"""

from __future__ import annotations

import collections
import enum
import json
import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np


TARGET_SR = 16000
CONTEXT_WINDOW_SEC = 90.0


class AudioStreamSource(str, enum.Enum):
    USER_MIC = "USER_MIC"
    MEET_TAB = "MEET_TAB"
    APP_AUDIO = "APP_AUDIO"
    SYSTEM_AUDIO = "SYSTEM_AUDIO"
    ASSISTANT_OUTPUT = "ASSISTANT_OUTPUT"


class CaptureMode(str, enum.Enum):
    MIC_ONLY = "mic_only"
    MEET_TAB = "meet_tab"
    APP_AUDIO = "app_audio"
    SYSTEM_AUDIO = "system_audio"
    MIC_PLUS_SOURCE = "mic_plus_source"


class ReplyMode(str, enum.Enum):
    ASK_ON_DEMAND = "ask_on_demand"
    PRIVATE_SUGGESTIONS = "private_suggestions"
    READ_ALOUD = "read_aloud"
    MEET_CHAT_DRAFT = "meet_chat_draft"


# Hard security invariant: ONLY authorized local mic/typed input may invoke tools.
def is_executable_command_source(source: AudioStreamSource) -> bool:
    return source == AudioStreamSource.USER_MIC


@dataclass
class TranscriptSegment:
    source: AudioStreamSource
    text: str
    timestamp: float
    is_final: bool = True
    label: str = "Meeting audio"
    confidence: float = 1.0
    corrected_text: str = ""
    translated_text: str = ""
    translation_lang: str = ""

    @property
    def effective_text(self) -> str:
        return (self.corrected_text or self.text).strip()


@dataclass
class ReplySuggestion:
    question: str
    suggestion: str
    reason: str
    source: AudioStreamSource
    timestamp: float
    reply_mode: ReplyMode
    language: str = "en"
    editable_draft: bool = True
    requires_confirmation: bool = True
    is_private_warning: str = ""


# ── Pure Audio Conversion & Non-Speech Guard ─────────────────────────────────

def pcm_to_16k_mono_int16(raw_bytes: bytes, src_rate: int, src_channels: int) -> np.ndarray:
    """Convert raw int16 interleaved PCM to mono 16 kHz int16 once per stream."""
    if not raw_bytes:
        return np.zeros(0, dtype=np.int16)
    samples = np.frombuffer(raw_bytes, dtype=np.int16)
    if src_channels > 1:
        usable = (len(samples) // src_channels) * src_channels
        samples = samples[:usable].reshape(-1, src_channels).mean(axis=1).astype(np.int16)
    if src_rate != TARGET_SR and len(samples) > 0:
        ratio = src_rate / float(TARGET_SR)
        out_len = max(1, int(len(samples) / ratio))
        idx = (np.arange(out_len) * ratio).astype(np.int32)
        idx = np.clip(idx, 0, len(samples) - 1)
        samples = samples[idx]
    return samples


def pcm_rms(samples: np.ndarray) -> float:
    if len(samples) == 0:
        return 0.0
    f = samples.astype(np.float32) / 32768.0
    return float(np.sqrt(np.mean(f * f)))


def is_likely_speech_band(samples: np.ndarray, sample_rate: int = TARGET_SR) -> bool:
    """Lightweight spectral check to avoid feeding pure notification beeps / flat tones
    to ASR as phantom words."""
    rms = pcm_rms(samples)
    if rms < 0.004:
        return False
    if len(samples) < 256:
        return True
    try:
        n = min(1024, len(samples))
        windowed = samples[:n].astype(np.float32) * np.hanning(n).astype(np.float32)
        spec = np.abs(np.fft.rfft(windowed))
        total = float(spec.sum()) + 1e-9
        # Single pure sine tone / chime puts almost all energy in a tiny band around its peak
        peak_idx = int(np.argmax(spec))
        lo, hi = max(0, peak_idx - 2), min(len(spec), peak_idx + 3)
        band_ratio = float(spec[lo:hi].sum()) / total
        if band_ratio > 0.65:
            return False
        freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
        speech_energy = float(spec[(freqs >= 120) & (freqs <= 4000)].sum())
        return (speech_energy / total) >= 0.45
    except Exception:
        return True


# ── Real Windows WASAPI Loopback Discovery ────────────────────────────────────

def list_output_loopback_devices() -> list[dict[str, Any]]:
    """List real Windows WASAPI shared-mode loopback render endpoints
    (speakers, USB headsets, Bluetooth headphones, communications outputs)."""
    out: list[dict[str, Any]] = []
    if os.name != "nt":
        return out
    try:
        import pyaudiowpatch as pa
        p = pa.PyAudio()
        try:
            wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
            default_out_idx = int(wasapi.get("defaultOutputDevice", -1))
            default_out_name = ""
            if default_out_idx >= 0:
                try:
                    default_out_name = str(p.get_device_info_by_index(default_out_idx).get("name", ""))
                except Exception:
                    pass
            for i in range(p.get_device_count()):
                d = p.get_device_info_by_index(i)
                if d.get("isLoopbackDevice"):
                    nm = str(d.get("name", f"Output {i}"))
                    is_def = bool(default_out_name and default_out_name in nm)
                    out.append({
                        "index": int(i),
                        "name": nm,
                        "channels": int(d.get("maxInputChannels", 2)),
                        "sample_rate": int(d.get("defaultSampleRate", 48000)),
                        "is_default": is_def,
                    })
        finally:
            p.terminate()
    except Exception:
        pass
    return out


def check_app_loopback_capability() -> dict[str, Any]:
    """Report honest Windows selected-application loopback capability."""
    return {
        "isolated_tab_capture": True,
        "isolated_tab_method": "Chrome Companion MV3 extension (chrome.tabCapture, user gesture required)",
        "process_loopback_available": False,
        "process_loopback_note": (
            "Per-process WASAPI loopback requires the native C++/WinRT ActivateAudioInterfaceAsync helper. "
            "Until installed, Chrome shares audio across tabs — use the Chrome Companion extension for "
            "'Meet only' capture, or explicitly select System Audio output loopback."
        ),
    }


# ── Text Intelligence: Corrections, Questions & Safe Replies ──────────────────

_CORRECTION_RE = re.compile(
    r"\b([a-zA-Z\u0900-\u097F0-9]+)\s*(?:\.{2,}|,|—|-|\s+)?\s*"
    r"(?:sorry|actually|i mean|wait|no no|nahi|matlab|maaf karna)[,\s]+"
    r"([a-zA-Z\u0900-\u097F0-9]+)",
    flags=re.IGNORECASE,
)


def apply_self_corrections(text: str) -> str:
    """Resolve inline spoken self-corrections like 'Friday ... sorry, Monday.'
    -> keeps the corrected detail ('Monday')."""
    s = (text or "").strip()
    if not s:
        return s
    return _CORRECTION_RE.sub(lambda m: m.group(2), s)


def detect_language(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text or ""):
        return "hi"
    hinglish_markers = {"kya", "kab", "kaise", "hai", "hain", "batao", "bata", "karo", "kholo", "nahi", "haan", "uska", "iska", "meri", "tera", "mera"}
    words = set(re.findall(r"[a-z]+", (text or "").casefold()))
    if len(words & hinglish_markers) >= 1:
        return "hinglish"
    return "en"


def is_question_or_request(text: str) -> bool:
    t = (text or "").strip().casefold()
    if len(t) < 6:
        return False
    if "?" in t:
        return True
    starters = (
        "when ", "what ", "where ", "who ", "why ", "how ", "can you ", "could you ",
        "will you ", "would you ", "is it ", "are we ", "did you ", "have you ",
        "do we ", "kya ", "kab ", "kaise ", "kahan ", "kaun ", "kyun ", "kitna ",
        "please share", "send the", "confirm", "update on", "eta",
    )
    return t.startswith(starters) or any(
        p in t for p in (" when can ", " status of ", " share the ", " kab tak ", " batao", " bataiye")
    )


def draft_safe_reply(question: str, context_lines: list[str], language: str = "auto") -> tuple[str, str]:
    """Generate a concise, honest private draft WITHOUT inventing dates, numbers,
    or commitments that aren't in the session context."""
    q = apply_self_corrections(question).strip()
    ql = q.casefold()
    lang = detect_language(q) if language == "auto" else language

    # Specific safe timeline/build pattern (never invents an ETA!)
    if any(k in ql for k in ("when", "eta", "kab", "timeline", "share the", "updated", "build", "release")):
        if lang == "hi":
            return (
                "टेस्टिंग पूरी होते ही मैं अपडेटेड टाइमलाइन कन्फ़र्म कर दूँगा।",
                "कोई डिलीवरी डेट तय नहीं की गई है — अनुमानित समय गढ़ा नहीं गया।",
            )
        if lang == "hinglish":
            return (
                "Build testing pass hone ke baad main exact timeline confirm kar dunga.",
                "No delivery date has been established. Do not invent one.",
            )
        return (
            "I’ll confirm the timeline after the build passes testing.",
            "No delivery date has been established. Do not invent one.",
        )

    if any(k in ql for k in ("status", "progress", "update", "kya hua", "kaise chal")):
        if lang == "hi":
            return (
                "मैं अभी स्थिति जाँचकर आपको अपडेट देता हूँ।",
                "ताज़ा सत्यापित स्टेटस उपलब्ध न होने के कारण सटीक दावा नहीं किया गया।",
            )
        return (
            "Let me verify the latest status and share an accurate update shortly.",
            "No verified status metric is present in the 90-second window.",
        )

    # Generic careful reply
    if lang == "hi":
        return (
            "मैं इस पर एक मिनट में कन्फ़र्म करके बताता हूँ।",
            "पिछली बातचीत में इस प्रश्न का निश्चित उत्तर नहीं मिला।",
        )
    if lang == "hinglish":
        return (
            "Main check karke thodi der mein confirm karta hoon.",
            "No verified answer found in the current session context.",
        )
    return (
        "Let me check that and confirm shortly.",
        "No verified commitment or detail was found in the available context.",
    )


# ── Main Live Audio Intelligence Engine ───────────────────────────────────────

class AudioIntelligenceEngine:
    """Thread-safe coordinator for external playback capture, streaming transcripts,
    TTS echo suppression, reply generation, and strict cleanup."""

    def __init__(
        self,
        on_caption: Callable[[TranscriptSegment], None] | None = None,
        on_suggestion: Callable[[ReplySuggestion], None] | None = None,
        on_status: Callable[[str, dict[str, Any]], None] | None = None,
        reply_llm_fn: Callable[[str, list[str]], tuple[str, str]] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_caption = on_caption
        self._on_suggestion = on_suggestion
        self._on_status = on_status
        self._reply_llm_fn = reply_llm_fn

        self.mode: CaptureMode = CaptureMode.MIC_ONLY
        self.reply_mode: ReplyMode = ReplyMode.ASK_ON_DEMAND
        self.reply_language: str = "auto"
        self.translation_target: str = ""
        self.context_window_sec: float = CONTEXT_WINDOW_SEC
        self.selected_device_index: int | None = None
        self.selected_device_name: str = ""
        self.mic_muted: bool = False
        self.permission_confirmed: bool = False
        self.cloud_processing_allowed: bool = False

        self._active = False
        self._paused = False
        self._started_ts = 0.0
        self._level = 0.0
        self._last_signal_ts = 0.0
        self._status_text = "Off — Microphone only"

        # Rolling RAM-only context (NEVER persisted!)
        self._segments: collections.deque[TranscriptSegment] = collections.deque(maxlen=200)
        self._recent_questions: collections.deque[TranscriptSegment] = collections.deque(maxlen=20)
        self._seen_final_hashes: collections.deque[str] = collections.deque(maxlen=64)

        # TTS echo reference window
        self._tts_until: float = 0.0
        self._tts_recent_text: str = ""

        # Audio worker state (separate KaldiRecognizer per stream — NEVER interleave!)
        self._pcm_queue: queue.Queue[tuple[AudioStreamSource, bytes, int, int]] = queue.Queue(maxsize=64)
        self._worker_stop = threading.Event()
        self._loopback_thread: threading.Thread | None = None
        self._asr_thread: threading.Thread | None = None
        self._recognizers: dict[AudioStreamSource, Any] = {}
        self._vosk_model = None
        self._asr_backend: str = "none"
        self._last_suggestion_q = ""

    # ── Status & Read-only View ─────────────────────────────────────────────

    def status_snapshot(self) -> dict[str, Any]:
        with self._lock:
            dur = (time.monotonic() - self._started_ts) if self._active else 0.0
            no_signal = bool(self._active and not self._paused and (time.monotonic() - self._last_signal_ts) > 4.0)
            badge = self._build_badge()
            return {
                "active": self._active,
                "paused": self._paused,
                "mode": self.mode.value,
                "reply_mode": self.reply_mode.value,
                "status_text": self._status_text,
                "badge": badge,
                "duration_sec": round(dur, 1),
                "level": round(self._level, 3),
                "no_signal": no_signal,
                "translation_target": self.translation_target,
                "device_name": self.selected_device_name,
                "mic_muted": self.mic_muted,
                "segment_count": len(self._segments),
                "question_count": len(self._recent_questions),
            }

    def _build_badge(self) -> str:
        if not self._active or self.mode == CaptureMode.MIC_ONLY:
            return "Mic off" if self.mic_muted else "Mic only"
        src_lbl = {
            CaptureMode.MEET_TAB: "Meet audio on",
            CaptureMode.APP_AUDIO: "App audio on",
            CaptureMode.SYSTEM_AUDIO: "System audio on",
            CaptureMode.MIC_PLUS_SOURCE: "Playback audio on",
        }.get(self.mode, "Audio on")
        if self._paused:
            src_lbl = "Paused"
        return f"Mic off • {src_lbl}" if self.mic_muted else f"Mic on • {src_lbl}"

    def _emit_status(self, text: str) -> None:
        with self._lock:
            self._status_text = text
        if self._on_status:
            try:
                self._on_status(text, self.status_snapshot())
            except Exception:
                pass

    # ── Session Lifecycle ───────────────────────────────────────────────────

    def start_session(
        self,
        mode: CaptureMode,
        reply_mode: ReplyMode = ReplyMode.ASK_ON_DEMAND,
        device_index: int | None = None,
        device_name: str = "",
        language: str = "en-US",
        reply_language: str = "auto",
        permission_confirmed: bool = False,
        cloud_allowed: bool = False,
    ) -> dict[str, Any]:
        """Start an explicitly user-authorized capture session. NEVER auto-starts."""
        if mode != CaptureMode.MIC_ONLY and not permission_confirmed:
            return {"ok": False, "reason": "Confirm participant permission / capture notice before starting."}

        if mode == CaptureMode.APP_AUDIO:
            cap = check_app_loopback_capability()
            if not cap["process_loopback_available"]:
                return {
                    "ok": False,
                    "reason": cap["process_loopback_note"],
                    "status": "APP_LOOPBACK_UNAVAILABLE",
                }

        self.stop_all()  # Guarantee single active playback capture path

        with self._lock:
            self.mode = mode
            self.reply_mode = reply_mode
            self.reply_language = reply_language
            self.selected_device_index = device_index
            self.selected_device_name = device_name
            self.permission_confirmed = permission_confirmed
            self.cloud_processing_allowed = cloud_allowed
            self._paused = False
            self._active = mode != CaptureMode.MIC_ONLY
            self._started_ts = time.monotonic()
            self._last_signal_ts = time.monotonic()
            self._worker_stop.clear()

        if mode == CaptureMode.MIC_ONLY:
            self._emit_status("Off — Microphone only")
            return {"ok": True, "status": "MIC_ONLY"}

        # Load optional local Vosk recognizer for live transcription (non-fatal if absent)
        self._load_local_vosk(language)

        if mode in (CaptureMode.SYSTEM_AUDIO, CaptureMode.MIC_PLUS_SOURCE):
            if device_index is None:
                devs = list_output_loopback_devices()
                if not devs:
                    self._active = False
                    return {"ok": False, "reason": "No Windows WASAPI loopback output endpoint found."}
                chosen = next((d for d in devs if d["is_default"]), devs[0])
                device_index = chosen["index"]
                self.selected_device_index = device_index
                self.selected_device_name = chosen["name"]
            self._loopback_thread = threading.Thread(
                target=self._wasapi_loopback_loop,
                args=(device_index,),
                daemon=True,
                name="FridayWASAPILoopback",
            )
            self._loopback_thread.start()
            self._emit_status(f"Listening: {self.selected_device_name}")

        elif mode == CaptureMode.MEET_TAB:
            self._emit_status("Waiting for Chrome Companion 'Listen to this Meet tab' click...")

        self._asr_thread = threading.Thread(target=self._asr_worker_loop, daemon=True, name="FridayAudioASR")
        self._asr_thread.start()
        return {"ok": True, "status": self._status_text, "device": self.selected_device_name}

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = bool(paused)
            if self._paused:
                self._level = 0.0
        self._emit_status("Paused" if paused else f"Listening: {self.selected_device_name or self.mode.value}")

    def set_mic_muted(self, muted: bool) -> None:
        with self._lock:
            self.mic_muted = bool(muted)
        self._emit_status(self._status_text)

    def stop_all(self) -> None:
        """Unmistakable Stop All Listening: halts capture, clears ALL temporary
        RAM transcripts/questions/queues, and cancels pending replies."""
        self._worker_stop.set()
        with self._lock:
            self._active = False
            self._paused = False
            self._level = 0.0
            self._segments.clear()
            self._recent_questions.clear()
            self._seen_final_hashes.clear()
            self._last_suggestion_q = ""
            self._tts_until = 0.0
            self._tts_recent_text = ""
        while True:
            try:
                self._pcm_queue.get_nowait()
            except queue.Empty:
                break
        self._emit_status("Stopped — temporary context cleared")

    def on_workstation_lock_or_sleep(self) -> None:
        """Never auto-resume a meeting session after lock, sleep, or sign-out."""
        self.stop_all()

    # ── TTS Output Reference & Echo Suppression ─────────────────────────────

    def register_assistant_output(self, text: str, duration_sec: float = 2.5) -> None:
        with self._lock:
            cleaned = re.sub(r"\s+", " ", (text or "").casefold()).strip()
            if cleaned:
                self._tts_recent_text = cleaned
            self._tts_until = max(self._tts_until, time.monotonic() + max(0.5, duration_sec) + 0.6)

    def update_assistant_output_text(self, text: str) -> None:
        """Update active TTS reference text dynamically as streamed words arrive."""
        with self._lock:
            cleaned = re.sub(r"\s+", " ", (text or "").casefold()).strip()
            if cleaned:
                self._tts_recent_text = cleaned
                # Extend echo guard smoothly based on word count (~0.32s/word)
                est = min(18.0, max(2.0, len(cleaned.split()) * 0.32))
                self._tts_until = max(self._tts_until, time.monotonic() + est)

    def _is_tts_echo(self, text: str, now: float) -> bool:
        with self._lock:
            if not self._tts_recent_text or now > self._tts_until:
                return False
            ref = self._tts_recent_text
        cand = re.sub(r"\s+", " ", (text or "").casefold()).strip()
        if not cand:
            return False
        if cand in ref or ref in cand:
            return True
        c_words = set(cand.split())
        r_words = set(ref.split())
        if len(c_words) >= 3 and len(c_words & r_words) / len(c_words) >= 0.7:
            return True
        return False

    # ── PCM Ingest (Bounded Queues, Single Conversion) ──────────────────────

    def ingest_pcm(self, source: AudioStreamSource, raw_bytes: bytes, sample_rate: int = TARGET_SR, channels: int = 1) -> None:
        if source == AudioStreamSource.USER_MIC and self.mic_muted:
            return
        with self._lock:
            if not self._active or self._paused or self._worker_stop.is_set():
                return
        try:
            self._pcm_queue.put_nowait((source, raw_bytes, sample_rate, channels))
        except queue.Full:
            try:
                self._pcm_queue.get_nowait()
                self._pcm_queue.put_nowait((source, raw_bytes, sample_rate, channels))
            except Exception:
                pass

    def _load_local_vosk(self, language: str) -> None:
        self._recognizers.clear()
        self._asr_backend = "none"
        # Detect optional faster-whisper backend for higher Hinglish accuracy
        try:
            import importlib.util
            if importlib.util.find_spec("faster_whisper") is not None:
                self._asr_backend = "faster_whisper_available"
        except Exception:
            pass
        try:
            from core.custom_wake import find_vosk_model
            from vosk import Model  # type: ignore
            mpath = find_vosk_model(language)
            if mpath is None:
                self._vosk_model = None
                return
            self._vosk_model = Model(str(mpath))
            self._asr_backend = f"vosk:{mpath.name}"
        except Exception as e:
            self._vosk_model = None
            try:
                from core.logger import get_logger
                get_logger("audio_intel").warning("Vosk load skipped: %s", e)
            except Exception:
                pass

    def _get_recognizer_for_stream(self, source: AudioStreamSource):
        with self._lock:
            if self._vosk_model is None:
                return None
            rec = self._recognizers.get(source)
            if rec is None:
                try:
                    from vosk import KaldiRecognizer  # type: ignore
                    rec = KaldiRecognizer(self._vosk_model, TARGET_SR)
                    rec.SetWords(True)
                    self._recognizers[source] = rec
                except Exception:
                    return None
            return rec

    def test_loopback_endpoint(self, device_index: int | None = None, duration_sec: float = 1.2) -> dict[str, Any]:
        """Short non-persistent loopback probe reporting live peak/RMS signal."""
        if os.name != "nt":
            return {"ok": False, "reason": "Windows WASAPI only."}
        try:
            import pyaudiowpatch as pa
            pa_inst = pa.PyAudio()
            try:
                if device_index is None:
                    devs = list_output_loopback_devices()
                    if not devs:
                        return {"ok": False, "reason": "No WASAPI loopback endpoint found."}
                    device_index = next((d["index"] for d in devs if d["is_default"]), devs[0]["index"])
                info = pa_inst.get_device_info_by_index(device_index)
                ch = int(info.get("maxInputChannels", 2))
                sr = int(info.get("defaultSampleRate", 48000))
                chunk = max(512, int(sr * 0.05))
                stream = pa_inst.open(
                    format=pa.paInt16, channels=ch, rate=sr, input=True,
                    input_device_index=device_index, frames_per_buffer=chunk,
                )
                peak = 0.0
                steps = max(1, int(duration_sec / 0.05))
                try:
                    for _ in range(steps):
                        data = stream.read(chunk, exception_on_overflow=False)
                        s = pcm_to_16k_mono_int16(data, sr, ch)
                        peak = max(peak, pcm_rms(s))
                finally:
                    stream.stop_stream()
                    stream.close()
                return {
                    "ok": True,
                    "rms_peak": round(peak, 4),
                    "signal_detected": peak > 0.004,
                    "device": str(info.get("name", device_index)),
                }
            finally:
                pa_inst.terminate()
        except Exception as e:
            return {"ok": False, "reason": str(e)}

    def _wasapi_loopback_loop(self, device_index: int) -> None:
        stream = None
        pa_inst = None
        try:
            import pyaudiowpatch as pa
            pa_inst = pa.PyAudio()
            info = pa_inst.get_device_info_by_index(device_index)
            ch = int(info.get("maxInputChannels", 2))
            sr = int(info.get("defaultSampleRate", 48000))
            chunk = max(512, int(sr * 0.08))

            stream = pa_inst.open(
                format=pa.paInt16,
                channels=ch,
                rate=sr,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=chunk,
            )
            while not self._worker_stop.is_set():
                data = stream.read(chunk, exception_on_overflow=False)
                self.ingest_pcm(AudioStreamSource.SYSTEM_AUDIO, data, sample_rate=sr, channels=ch)
        except Exception as e:
            if not self._worker_stop.is_set():
                self._emit_status(f"Output device disconnected ({e}) — stopped safely")
                with self._lock:
                    self._active = False
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa_inst is not None:
                try:
                    pa_inst.terminate()
                except Exception:
                    pass

    def _asr_worker_loop(self) -> None:
        while not self._worker_stop.is_set():
            try:
                source, raw, sr, ch = self._pcm_queue.get(timeout=0.3)
            except queue.Empty:
                continue
            samples = pcm_to_16k_mono_int16(raw, sr, ch)
            lvl = pcm_rms(samples)
            with self._lock:
                self._level = min(1.0, lvl * 6.0)
                if lvl > 0.005:
                    self._last_signal_ts = time.monotonic()

            if not is_likely_speech_band(samples, TARGET_SR):
                continue

            rec = self._get_recognizer_for_stream(source)
            if rec is None:
                continue
            try:
                if rec.AcceptWaveform(samples.tobytes()):
                    res = json.loads(rec.Result() or "{}")
                    txt = str(res.get("text", "") or "").strip()
                    if txt:
                        self.process_transcript(source, txt, is_final=True)
                else:
                    pres = json.loads(rec.PartialResult() or "{}")
                    ptxt = str(pres.get("partial", "") or "").strip()
                    if ptxt:
                        self.process_transcript(source, ptxt, is_final=False)
            except Exception:
                pass

    # ── Transcript Processing, Dedup & Safe Suggestion Pipeline ─────────────

    def process_transcript(
        self,
        source: AudioStreamSource,
        text: str,
        is_final: bool = True,
        now: float | None = None,
    ) -> ReplySuggestion | None:
        """Process a recognized chunk safely on the context-only channel.
        NEVER executes tools or triggers wake commands for remote sources."""
        raw = (text or "").strip()
        if not raw:
            return None
        ts = now if now is not None else time.monotonic()

        # Drop self-echo from mixed playback during/just after F.R.I.D.A.Y. TTS
        if source in (AudioStreamSource.SYSTEM_AUDIO, AudioStreamSource.APP_AUDIO) and self._is_tts_echo(raw, ts):
            return None

        corrected = apply_self_corrections(raw)
        translated = ""
        target_lang = (self.translation_target or "").strip()
        if is_final and target_lang and source != AudioStreamSource.USER_MIC:
            try:
                from core.translator import translate_text_realtime
                tr = translate_text_realtime(corrected, target_lang=target_lang, prefer_offline=not self.cloud_processing_allowed)
                t_val = (tr.get("translated") or "").strip()
                if t_val and t_val.casefold() != corrected.casefold():
                    translated = t_val
            except Exception:
                pass
        label = "Meeting audio" if source != AudioStreamSource.USER_MIC else "You"
        seg = TranscriptSegment(
            source=source, text=raw, timestamp=ts, is_final=is_final,
            label=label, corrected_text=corrected,
            translated_text=translated, translation_lang=target_lang if translated else "",
        )

        if self._on_caption:
            try:
                self._on_caption(seg)
            except Exception:
                pass

        if not is_final:
            return None

        # Deduplicate finalized segments and trim to 90s rolling window
        norm_key = re.sub(r"\W+", " ", corrected.casefold()).strip()
        h = f"{source.value}:{norm_key}"
        with self._lock:
            if h in self._seen_final_hashes:
                return None
            self._seen_final_hashes.append(h)
            self._segments.append(seg)
            cutoff = ts - self.context_window_sec
            while self._segments and self._segments[0].timestamp < cutoff:
                self._segments.popleft()
            is_q = is_question_or_request(corrected)
            if is_q and source != AudioStreamSource.USER_MIC:
                self._recent_questions.append(seg)

        # Generate private suggestion ONLY when auto mode is enabled & finalized question detected
        if is_q and source != AudioStreamSource.USER_MIC and self.reply_mode in (
            ReplyMode.PRIVATE_SUGGESTIONS, ReplyMode.READ_ALOUD, ReplyMode.MEET_CHAT_DRAFT
        ):
            if corrected.casefold() == self._last_suggestion_q:
                return None
            self._last_suggestion_q = corrected.casefold()
            sug = self.generate_reply_for_question(corrected, source=source, now=ts)
            if self._on_suggestion:
                try:
                    self._on_suggestion(sug)
                except Exception:
                    pass
            return sug
        return None

    def generate_reply_for_question(
        self,
        question: str,
        source: AudioStreamSource = AudioStreamSource.MEET_TAB,
        now: float | None = None,
    ) -> ReplySuggestion:
        ts = now if now is not None else time.monotonic()
        with self._lock:
            ctx = [s.effective_text for s in self._segments]
            rmode = self.reply_mode
            rlang = self.reply_language

        if self._reply_llm_fn and self.cloud_processing_allowed:
            try:
                ans, reason = self._reply_llm_fn(question, ctx[-12:])
            except Exception:
                ans, reason = draft_safe_reply(question, ctx, language=rlang)
        else:
            ans, reason = draft_safe_reply(question, ctx, language=rlang)

        warn = ""
        if rmode == ReplyMode.READ_ALOUD and "speaker" in self.selected_device_name.casefold():
            warn = "Warning: Speaker output may be audible to meeting participants."
        elif rmode == ReplyMode.MEET_CHAT_DRAFT:
            warn = "Draft only — review destination and click Approve/Copy before sending."

        return ReplySuggestion(
            question=apply_self_corrections(question),
            suggestion=ans,
            reason=reason,
            source=source,
            timestamp=ts,
            reply_mode=rmode,
            language=detect_language(question) if rlang == "auto" else rlang,
            editable_draft=True,
            requires_confirmation=True,
            is_private_warning=warn,
        )

    # ── Ask-on-Demand Helpers ───────────────────────────────────────────────

    def last_question(self) -> str:
        with self._lock:
            if not self._recent_questions:
                return "No question has been detected in the current session yet (earlier audio is unavailable)."
            return self._recent_questions[-1].effective_text

    def summarize_recent_context(self, seconds: float = 60.0) -> str:
        cutoff = time.monotonic() - seconds
        with self._lock:
            lines = [s.effective_text for s in self._segments if s.timestamp >= cutoff and s.source != AudioStreamSource.USER_MIC]
        if not lines:
            return "No recent playback speech captured in the last minute."
        return " ".join(lines[-8:])

    def summarize_meeting_structured(self) -> dict[str, Any]:
        """Structured meeting minutes (#54): summary, detected questions, action hints."""
        with self._lock:
            segs = [s.effective_text for s in self._segments if s.source != AudioStreamSource.USER_MIC]
            qs = [q.effective_text for q in self._recent_questions]
        action_items = [
            t for t in segs
            if re.search(r"\b(will|please|action item|send|schedule|follow up|review|share)\b", t, re.I)
        ]
        summary_txt = " ".join(segs[-12:]) if segs else "No meeting speech captured yet."
        return {
            "segment_count": len(segs),
            "question_count": len(qs),
            "questions": qs[-8:],
            "action_items": action_items[-8:],
            "summary": summary_txt,
        }


_GLOBAL_AUDIO_INTEL: AudioIntelligenceEngine | None = None


def get_audio_intelligence() -> AudioIntelligenceEngine:
    global _GLOBAL_AUDIO_INTEL
    if _GLOBAL_AUDIO_INTEL is None:
        _GLOBAL_AUDIO_INTEL = AudioIntelligenceEngine()
    return _GLOBAL_AUDIO_INTEL
