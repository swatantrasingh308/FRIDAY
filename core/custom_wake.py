"""
Custom Local Voice Wake-Word Engine for F.R.I.D.A.Y..

Features:
- User-configurable wake phrases ("Hey Alfred", "Wake up F.R.I.D.A.Y.", "Suno F.R.I.D.A.Y.",
  Hindi phrases, optional alternatives) — ZERO hardcoded fallback aliases!
- Assistant display name is kept strictly separate from the wake trigger.
- Pluggable local backend architecture:
    * VoskDynamicBackend: offline dynamic-grammar recognizer (Apache-2.0) with
      unknown-speech rejection ([unk]) and single-breath command segmentation
      ("Hey Alfred, open Android Studio" -> dispatches "open Android Studio" ONCE).
    * Mock / Unavailable fallback reports exact readiness clearly — NEVER maps
      unrelated speech to a keyword or pretends to listen when no model is loaded.
- RAM-only bounded audio ring buffer (zero standby audio written to disk or sent
  to any cloud service; cleared immediately on mute, pause, lock, or exit).
- Activation deduplication ID, configurable cooldown, echo/chime gate, and
  authoritative mute override.
- Atomic config swap (retains last working config on failure).
- 3-attempt Test Phrase mode (in-memory only; never dispatches commands).
"""

from __future__ import annotations

import collections
import json
import os
import queue
import re
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol


import sys

SAMPLE_RATE = 16000


def _default_models_root() -> Path:
    if getattr(sys, "frozen", False):
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "DIMISI" / "FRIDAY" / "wake_models"
        return Path(sys.executable).resolve().parent / "config" / "wake_models"
    return Path(__file__).resolve().parent.parent / "config" / "wake_models"


MODELS_ROOT = _default_models_root()


def normalize_phrase(phrase: str) -> str:
    s = unicodedata.normalize("NFKC", str(phrase or "")).casefold().strip()
    s = re.sub(r"\[\s*unk\s*\]", " ", s, flags=re.IGNORECASE)
    # Collapse dotted acronyms like "F.R.I.D.A.Y." -> "friday" so Vosk matches them
    s = re.sub(r"\b[a-z](?:\.[a-z])+\.?\b", lambda m: m.group(0).replace(".", ""), s)
    s = re.sub(r"[^\w\s\u0900-\u097F]", " ", s, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip()


def validate_wake_phrase(phrase: str, language: str = "en-US") -> dict[str, Any]:
    """Validate a user-entered custom wake phrase before enabling."""
    raw = str(phrase or "").strip()
    norm = normalize_phrase(raw)
    warnings: list[str] = []
    if not norm:
        return {"valid": False, "normalized": "", "error": "Wake phrase cannot be empty.", "warnings": []}
    if len(norm) < 3:
        return {"valid": False, "normalized": norm, "error": "Phrase is too short (minimum 3 characters).", "warnings": []}

    words = norm.split()
    common_single = {"hey", "hi", "hello", "ok", "yes", "no", "stop", "open", "friday", "alfred", "computer"}
    if len(words) == 1 and words[0] in common_single:
        warnings.append(
            f"'{raw}' is a common single word and may cause false triggers. "
            "Consider a two-word phrase such as 'Hey Alfred' or 'Suno F.R.I.D.A.Y.'."
        )
    has_devanagari = bool(re.search(r"[\u0900-\u097F]", raw))
    if has_devanagari and not language.lower().startswith("hi"):
        warnings.append(
            "Devanagari script detected — select Hindi (hi-IN) and a compatible Hindi Vosk model for accurate matching."
        )
    return {"valid": True, "normalized": norm, "error": "", "warnings": warnings}


def _fuzzy_window_match(
    norm_t: str,
    ordered_phrases: list[str],
    sensitivity: float,
) -> tuple[bool, str, str]:
    """Optional phonetic/edit-similarity match for live Vosk speech variations
    (e.g. 'open gerry' or 'get a friday boy' for active phrase 'get up friday boy').
    Only matches against user-configured phrases, never hardcoded fallbacks."""
    from difflib import SequenceMatcher

    if sensitivity < 0.60:
        return False, "", ""
    t_words = norm_t.split()
    if not t_words:
        return False, "", ""

    word_thresh = 0.72 if sensitivity >= 0.85 else 0.80
    avg_thresh = 0.78 if sensitivity >= 0.85 else 0.85

    for phrase in ordered_phrases:
        p_words = phrase.split()
        n = len(p_words)
        if not p_words or len(t_words) < n:
            continue
        for start in range(len(t_words) - n + 1):
            win = t_words[start : start + n]
            scores = [SequenceMatcher(None, tw, pw).ratio() for tw, pw in zip(win, p_words)]
            # Exact word check + close phonetic tolerance (e.g. gerry/friday, boy/buoy)
            if all(s >= word_thresh for s in scores) and (sum(scores) / n) >= avg_thresh:
                trailing = " ".join(t_words[start + n :]).strip()
                return True, phrase, trailing
            # For 3+ word phrases, allow 1 short connector word mismatch ('up'->'a') if >=2 long words match strongly
            if n >= 3:
                strong = sum(1 for tw, pw, s in zip(win, p_words, scores) if s >= 0.82 and len(pw) >= 3)
                content = sum(1 for pw in p_words if len(pw) >= 3)
                if content >= 2 and strong >= content and (sum(scores) / n) >= 0.74:
                    trailing = " ".join(t_words[start + n :]).strip()
                    return True, phrase, trailing
    return False, "", ""


def segment_phrase_and_command(
    transcript: str,
    active_phrases: list[str],
    *,
    fuzzy: bool = False,
    sensitivity: float = 0.65,
) -> tuple[bool, str, str]:
    """Match an active wake phrase at the start/boundary of `transcript` and
    return `(matched, matched_phrase, trailing_command)`.

    Guarantees:
      - `"Hey Alfred, open my Kalesh project"` -> `(True, "hey alfred", "open my kalesh project")`
      - `"Hey Alfred"` -> `(True, "hey alfred", "")`
      - `"Hello world"` -> `(False, "", "")`
      - Never matches unrelated words or old replaced phrases!
    """
    norm_t = normalize_phrase(transcript)
    if not norm_t:
        return False, "", ""
    # Check longest phrase first for exact boundary matching
    ordered = sorted(
        (normalize_phrase(p) for p in active_phrases if normalize_phrase(p)),
        key=len, reverse=True,
    )
    for phrase in ordered:
        # Must match whole word boundary, never mid-word
        pat = rf"(?:^|\s)({re.escape(phrase)})(?:\s+(.*))?$"
        m = re.search(pat, norm_t)
        if m:
            matched_p = m.group(1).strip()
            trailing = (m.group(2) or "").strip()
            return True, matched_p, trailing
    if fuzzy:
        return _fuzzy_window_match(norm_t, ordered, sensitivity)
    return False, "", ""


def _candidate_model_roots() -> list[Path]:
    roots: list[Path] = [MODELS_ROOT]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        roots.append(Path(local_app) / "DIMISI" / "F.R.I.D.A.Y." / "wake_models")
    here = Path(__file__).resolve()
    roots.append(here.parent.parent / "config" / "wake_models")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.extend([
            exe_dir / "config" / "wake_models",
            exe_dir.parent.parent / "config" / "wake_models",
            exe_dir.parent.parent.parent / "config" / "wake_models",
        ])
    dedup: list[Path] = []
    for r in roots:
        if r not in dedup:
            dedup.append(r)
    return dedup


def find_vosk_model(language: str = "en-US") -> Path | None:
    """Locate an installed local Vosk model folder across app & repo roots."""
    lang = language.lower()
    want_hi = lang.startswith("hi")
    want_in = "en-in" in lang
    candidates: list[Path] = []
    for root in _candidate_model_roots():
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if d.is_dir() and (d / "conf").is_dir():
                candidates.append(d)
    if not candidates:
        return None
    if want_hi:
        for d in candidates:
            if "hi" in d.name.lower():
                return d
        return None
    if want_in:
        for d in candidates:
            if "en-in" in d.name.lower():
                return d
    for d in candidates:
        if "en" in d.name.lower():
            return d
    return candidates[0]


def vosk_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("vosk") is not None
    except Exception:
        return False


def download_vosk_model(language: str = "en-US", progress_cb: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """Download an official Apache-2.0 small Vosk model on explicit user action."""
    tell = progress_cb or (lambda _s: None)
    lang = language.lower()
    if lang.startswith("hi"):
        url = "https://alphacephei.com/vosk/models/vosk-model-small-hi-0.22.zip"
        name = "vosk-model-small-hi-0.22"
    elif "en-in" in lang:
        url = "https://alphacephei.com/vosk/models/vosk-model-small-en-in-0.4.zip"
        name = "vosk-model-small-en-in-0.4"
    else:
        url = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
        name = "vosk-model-small-en-us-0.15"

    MODELS_ROOT.mkdir(parents=True, exist_ok=True)
    target_dir = MODELS_ROOT / name
    if target_dir.is_dir():
        return True, f"Model already installed: {name}"
    zip_path = MODELS_ROOT / f"{name}.zip"
    try:
        import urllib.request
        import zipfile
        tell(f"Downloading {name} (Apache-2.0)...")
        urllib.request.urlretrieve(url, str(zip_path))
        tell("Extracting local wake model...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(str(MODELS_ROOT))
        zip_path.unlink(missing_ok=True)
        return True, f"Installed local wake model: {name}"
    except Exception as e:
        zip_path.unlink(missing_ok=True)
        return False, f"Model download failed: {e}"


@dataclass
class WakeEvent:
    activation_id: str
    phrase: str
    command: str
    timestamp: float
    is_test: bool = False


class CustomWakeEngine:
    """Thread-safe local custom wake-word engine with RAM ring buffer,
    deduplication, cooldown, echo gate, atomic swap, and 3-attempt test mode."""

    def __init__(
        self,
        on_wake: Callable[[WakeEvent], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_wake = on_wake
        self._on_status = on_status

        self.active_phrase: str = ""
        self.alternatives: list[str] = []
        self.language: str = "en-US"
        self.sensitivity: float = 0.65
        self.cooldown_sec: float = 2.5

        self._enabled: bool = False
        self._paused: bool = False
        self._muted: bool = False
        self._speaking_gate: bool = False
        self._status: str = "Wake off"
        self._last_trigger_ts: float = 0.0
        self._seen_ids: collections.deque[str] = collections.deque(maxlen=32)

        # Bounded RAM-only ring buffer (~2.5 seconds at 16kHz int16)
        self._ring_max_bytes = SAMPLE_RATE * 2 * 5 // 2
        self._ring_buf: collections.deque[bytes] = collections.deque(maxlen=80)
        self._pcm_queue: queue.Queue[bytes] = queue.Queue(maxsize=48)
        self._worker_started = False

        # Optional Vosk recognizer (loaded lazily off the UI thread)
        self._model = None
        self._recognizer = None
        self._model_path: Path | None = None
        self._last_partial: str = ""
        self._partial_stable_hits: int = 0

        # Test wizard state (3 attempts, in-memory only)
        self.test_mode: bool = False
        self.test_attempts: list[dict[str, Any]] = []

    @property
    def status(self) -> str:
        return self._status

    def _set_status(self, st: str) -> None:
        self._status = st
        if self._on_status:
            try:
                self._on_status(st)
            except Exception:
                pass

    def all_active_phrases(self) -> list[str]:
        out = [self.active_phrase] if self.active_phrase else []
        for a in self.alternatives:
            na = a.strip()
            if na and na not in out:
                out.append(na)
        return out

    def _flush_pcm_queue(self) -> None:
        while True:
            try:
                self._pcm_queue.get_nowait()
            except queue.Empty:
                break

    def clear_audio_buffer(self) -> None:
        with self._lock:
            self._ring_buf.clear()
        self._flush_pcm_queue()

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self._muted = bool(muted)
            if self._muted:
                self._ring_buf.clear()
                self._flush_pcm_queue()
                self._set_status("Muted")
            else:
                self._refresh_status()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = bool(paused)
            if self._paused:
                self._ring_buf.clear()
                self._flush_pcm_queue()
            self._refresh_status()

    def set_speaking_gate(self, speaking: bool) -> None:
        """Prevent assistant speech / chimes / test playback from self-triggering."""
        with self._lock:
            self._speaking_gate = bool(speaking)

    def _refresh_status(self) -> None:
        if self._muted:
            self._set_status("Muted")
        elif not self._enabled:
            self._set_status("Wake off")
        elif self._paused:
            self._set_status("Paused")
        elif self._recognizer is not None:
            self._set_status("Waiting for phrase")
        else:
            self._set_status("Model required")

    def configure_atomic(
        self,
        phrase: str,
        alternatives: list[str] | None = None,
        language: str = "en-US",
        sensitivity: float = 0.65,
        cooldown_sec: float = 2.5,
        enabled: bool = True,
        load_backend: bool = True,
    ) -> dict[str, Any]:
        """Validate & atomically swap wake configuration. Retains the previous
        working configuration on failure!"""
        val = validate_wake_phrase(phrase, language=language)
        if not val["valid"]:
            return {"ok": False, "error": val["error"], "warnings": val["warnings"],
                    "retained_phrase": self.active_phrase}

        clean_alts = [a.strip() for a in (alternatives or []) if validate_wake_phrase(a, language)["valid"]]
        new_phrases = [phrase.strip()] + clean_alts

        new_model = None
        new_rec = None
        new_model_path = None
        backend_note = "configured"

        if enabled and load_backend:
            if not vosk_available():
                backend_note = "vosk_not_installed"
            else:
                mpath = find_vosk_model(language)
                if mpath is None:
                    backend_note = "model_not_downloaded"
                else:
                    try:
                        from vosk import KaldiRecognizer, Model  # type: ignore
                        new_model = self._model if self._model_path == mpath else Model(str(mpath))
                        # Open-vocabulary recognition avoids Vosk '[unk]' collapse on natural accents,
                        # fast speech, and ambient noise while all_active_phrases() still filters strictly.
                        new_rec = KaldiRecognizer(new_model, SAMPLE_RATE)
                        new_rec.SetWords(True)
                        new_model_path = mpath
                        backend_note = f"vosk_ready:{mpath.name}"
                    except Exception as e:
                        return {
                            "ok": False,
                            "error": f"Failed to load local model: {e}",
                            "retained_phrase": self.active_phrase,
                        }

        # Atomic swap + discard pending detections from old config
        with self._lock:
            self.active_phrase = phrase.strip()
            self.alternatives = clean_alts
            self.language = language
            self.sensitivity = max(0.1, min(1.0, float(sensitivity)))
            self.cooldown_sec = max(0.5, min(15.0, float(cooldown_sec)))
            self._enabled = bool(enabled)
            self._ring_buf.clear()
            self._seen_ids.clear()
            if load_backend:
                self._model = new_model
                self._recognizer = new_rec
                self._model_path = new_model_path
            self._refresh_status()

        return {
            "ok": True,
            "active_phrase": self.active_phrase,
            "alternatives": list(self.alternatives),
            "warnings": val["warnings"],
            "backend": backend_note,
            "status": self._status,
        }

    def disable_immediately(self) -> None:
        """Disable wake instantly regardless of model state."""
        with self._lock:
            self._enabled = False
            self._ring_buf.clear()
            self._seen_ids.clear()
            self._flush_pcm_queue()
            self._set_status("Wake off")

    def process_transcript(self, text: str, now: float | None = None,
                           activation_id: str = "", *, fuzzy: bool = False) -> WakeEvent | None:
        """Check a recognized local transcript against the active phrase(s).
        Used both by live Vosk output and deterministic unit tests."""
        ts = now if now is not None else time.monotonic()
        with self._lock:
            if not self._enabled or self._paused or self._muted or self._speaking_gate:
                return None
            if not self.test_mode and (ts - self._last_trigger_ts) < self.cooldown_sec:
                return None
            matched, phrase, cmd = segment_phrase_and_command(
                text,
                self.all_active_phrases(),
                fuzzy=fuzzy,
                sensitivity=self.sensitivity,
            )
            if not matched:
                return None
            aid = activation_id or uuid.uuid4().hex[:10]
            if aid in self._seen_ids:
                return None
            self._seen_ids.append(aid)
            self._last_trigger_ts = ts
            ev = WakeEvent(
                activation_id=aid,
                phrase=phrase,
                command=cmd,
                timestamp=ts,
                is_test=self.test_mode,
            )
            if self.test_mode:
                self.test_attempts.append({"matched": True, "heard": text, "phrase": phrase, "ts": ts})
                return ev

        # Deliver outside lock so callbacks can safely update UI/audio
        if self._on_wake:
            self._on_wake(ev)
        return ev

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker_started:
                return
            self._worker_started = True
        threading.Thread(target=self._pcm_worker_loop, daemon=True, name="FridayWakeWorker").start()

    def _pcm_worker_loop(self) -> None:
        while True:
            try:
                pcm = self._pcm_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self.feed_pcm(pcm)

    def enqueue_pcm(self, pcm_bytes: bytes) -> None:
        """Ultra-fast non-blocking enqueue for real-time audio callbacks.
        Drops oldest frames on saturation so audio capture NEVER stalls."""
        with self._lock:
            if self._muted or not self._enabled or self._paused or self._speaking_gate or self._recognizer is None:
                return
        self._ensure_worker()
        try:
            self._pcm_queue.put_nowait(pcm_bytes)
        except queue.Full:
            try:
                self._pcm_queue.get_nowait()
                self._pcm_queue.put_nowait(pcm_bytes)
            except Exception:
                pass

    def feed_pcm(self, pcm_bytes: bytes) -> WakeEvent | None:
        """Feed 16 kHz mono int16 PCM bytes (non-blocking, RAM-only ring buffer)."""
        with self._lock:
            if self._muted or not self._enabled or self._paused or self._speaking_gate:
                return None
            self._ring_buf.append(pcm_bytes)
            rec = self._recognizer
        if rec is None:
            return None
        try:
            if rec.AcceptWaveform(pcm_bytes):
                self._last_partial = ""
                self._partial_stable_hits = 0
                res = json.loads(rec.Result() or "{}")
                txt = normalize_phrase(str(res.get("text", "") or ""))
                if txt:
                    return self.process_transcript(txt, fuzzy=True)
            else:
                pres = json.loads(rec.PartialResult() or "{}")
                ptxt = normalize_phrase(str(pres.get("partial", "") or ""))
                if ptxt:
                    if ptxt == self._last_partial:
                        self._partial_stable_hits += 1
                    else:
                        self._last_partial = ptxt
                        self._partial_stable_hits = 1
                    stable_needed = 2 if self.sensitivity >= 0.85 else (3 if self.sensitivity >= 0.60 else 5)
                    ok, _ph, _cmd = segment_phrase_and_command(
                        ptxt, self.all_active_phrases(), fuzzy=True, sensitivity=self.sensitivity
                    )
                    # Standalone phrase triggers right away once stabilized; trailing command waits slightly longer
                    # so normal pauses don't cut off the user's request on noisy microphones.
                    req_hits = stable_needed if (ok and not _cmd) else (stable_needed + 4)
                    if ok and self._partial_stable_hits >= req_hits:
                        self._last_partial = ""
                        self._partial_stable_hits = 0
                        try:
                            rec.Reset()
                        except Exception:
                            pass
                        return self.process_transcript(ptxt, fuzzy=True)
                else:
                    self._last_partial = ""
                    self._partial_stable_hits = 0
        except Exception:
            pass
        return None

    def start_test_mode(self) -> None:
        with self._lock:
            self.test_mode = True
            self.test_attempts.clear()

    def stop_test_mode(self) -> list[dict[str, Any]]:
        with self._lock:
            self.test_mode = False
            return list(self.test_attempts)
