"""
Real-time Accent Recognition (#33) and Voice Emotion Detection (#36) for F.R.I.D.A.Y..

Analyzes both:
  1. 16 kHz mono int16 PCM acoustic features (RMS dynamics, zero-crossing pitch proxy,
     short-time energy bursts, pause ratio)
  2. Lexical/phonetic cues across English variants (en-IN, en-US, en-GB),
     Hindi (hi-IN), Tamil (ta-IN), Hinglish, and Tanglish.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np


_IN_LEX = re.compile(
    r"\b(?:yaar|bhai|sir|madam|kya|acha|accha|theek|thik|haan|nahi|karo|batao|kholo|"
    r"prepone|revert\s+back|do\s+the\s+needful|kindly|only|na|machan|da|anna|vanakkam)\b",
    re.I,
)
_GB_LEX = re.compile(
    r"\b(?:cheers|mate|bloody|queueing|colour|favour|realise|whilst|fortnight|innit|bloke)\b",
    re.I,
)
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_DEVA_RE = re.compile(r"[\u0900-\u097F]")

_FRUSTRATED_WORDS = re.compile(
    r"\b(?:not working|broken|useless|again|stuck|annoying|hate|stupid|worst|fail|failed|bakwas|kharab|gussa|pareshan)\b|गुस्सा|परेशान|खराब",
    re.I,
)
_URGENT_WORDS = re.compile(
    r"\b(?:urgent|asap|quickly|hurry|immediately|emergency|now|fast|jaldi|abhi|turant)\b|जल्दी|तुरंत",
    re.I,
)
_EXCITED_WORDS = re.compile(
    r"\b(?:awesome|amazing|great|perfect|nice|love|super|fantastic|shabash|badiya|badhiya|khush|badhai|mazaa?|semma)\b|खुश|बधाई|शाबाश|बढ़िया",
    re.I,
)
_HESITANT_WORDS = re.compile(
    r"\b(?:maybe|perhaps|not sure|idk|i guess|um+|uh+|hmm|confused|wait|uljhan|shayad)\b|उलझन|शायद",
    re.I,
)
_SAD_WORDS = re.compile(
    r"\b(?:sad|lonely|upset|hurt|depressed|cry|crying|heartbroken|mood\s+off|dukhi|udaas|udas|akela|rona)\b|दुखी|उदास|अकेला|रोना",
    re.I,
)
_TIRED_WORDS = re.compile(
    r"\b(?:tired|exhausted|sleepy|drained|headache|sick|fever|thak\s+gaya|thak\s+gayi|thakan|neend|bukhar|bimar)\b|थक|थकान|नींद|बुखार|बीमार",
    re.I,
)
_ANXIOUS_WORDS = re.compile(
    r"\b(?:worried|anxious|nervous|scared|panic|overthinking|tension|ghabra|chinta|darr|dar\s+lag)\b|डर\s*लग|घबरा|चिंता|टेंशन",
    re.I,
)
_WARM_WORDS = re.compile(
    r"\b(?:thank\s+you|thanks|appreciate|grateful|sweet|shukriya|dhanyavad|pyaari|acchi\s+lagti)\b|शुक्रिया|धन्यवाद|प्यारी",
    re.I,
)
_PLAYFUL_WORDS = re.compile(
    r"\b(?:joke|funny|bored|roast|tease|masti|mazak|chutkula)\b|मज़ाक|मजाक|बोर|चुटकुला",
    re.I,
)


def extract_acoustic_features(pcm: bytes | np.ndarray | None, sample_rate: int = 16000) -> dict[str, float]:
    """Compute lightweight real-time prosody features from 16 kHz PCM."""
    if pcm is None:
        return {"rms": 0.0, "rms_peak": 0.0, "energy_cv": 0.0, "zcr_hz": 0.0, "pause_ratio": 1.0, "duration_sec": 0.0}
    arr = np.frombuffer(pcm, dtype=np.int16) if isinstance(pcm, (bytes, bytearray)) else np.asarray(pcm, dtype=np.int16)
    if arr.size == 0:
        return {"rms": 0.0, "rms_peak": 0.0, "energy_cv": 0.0, "zcr_hz": 0.0, "pause_ratio": 1.0, "duration_sec": 0.0}

    f = arr.astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(f * f)))
    rms_peak = float(np.max(np.abs(f)))

    # 30ms frame energy variance & pause fraction
    win = max(160, int(sample_rate * 0.03))
    n_frames = max(1, len(f) // win)
    trimmed = f[: n_frames * win].reshape(n_frames, win)
    frame_rms = np.sqrt(np.mean(trimmed * trimmed, axis=1))
    mean_fr = float(np.mean(frame_rms)) + 1e-6
    energy_cv = float(np.std(frame_rms) / mean_fr)
    pause_ratio = float(np.mean(frame_rms < 0.012))

    # Zero-crossing rate proxy (tracks higher pitch / voiced tension)
    signs = np.signbit(f)
    zcr = float(np.mean(signs[1:] != signs[:-1])) if len(f) > 1 else 0.0
    zcr_hz = zcr * (sample_rate / 2.0)

    return {
        "rms": round(rms, 4),
        "rms_peak": round(rms_peak, 4),
        "energy_cv": round(energy_cv, 3),
        "zcr_hz": round(zcr_hz, 1),
        "pause_ratio": round(pause_ratio, 3),
        "duration_sec": round(len(f) / float(max(1, sample_rate)), 2),
    }


def detect_accent(
    text: str = "",
    pcm: bytes | np.ndarray | None = None,
    sample_rate: int = 16000,
) -> dict[str, Any]:
    """Recognize speaker accent/locale cues and recommend matching ASR locale."""
    raw = str(text or "").strip()
    feats = extract_acoustic_features(pcm, sample_rate=sample_rate)

    if _TAMIL_RE.search(raw):
        return {"accent": "ta-IN", "family": "Tamil", "confidence": 0.94, "recommended_asr": "en-IN", "features": feats}
    if _DEVA_RE.search(raw):
        return {"accent": "hi-IN", "family": "Hindi", "confidence": 0.94, "recommended_asr": "hi-IN", "features": feats}

    in_hits = len(_IN_LEX.findall(raw))
    gb_hits = len(_GB_LEX.findall(raw))
    if in_hits >= 1:
        mixed = bool(re.search(r"\b(?:bhai|kya|karo|batao|kholo|machan|vanakkam)\b", raw, re.I))
        acc = "hinglish" if mixed and any(k in raw.casefold() for k in ("kya", "karo", "batao", "kholo", "bhai")) else "en-IN"
        conf = min(0.95, 0.72 + 0.08 * in_hits)
        return {"accent": acc, "family": "Indian English / Multilingual", "confidence": round(conf, 2), "recommended_asr": "en-IN", "features": feats}
    if gb_hits >= 1:
        return {"accent": "en-GB", "family": "British English", "confidence": round(min(0.90, 0.70 + 0.08 * gb_hits), 2), "recommended_asr": "en-US", "features": feats}

    # Syllabic cadence clue from frame energy coefficient if PCM is strong
    if feats["rms"] >= 0.02 and feats["energy_cv"] >= 0.85:
        return {"accent": "en-IN", "family": "Syllable-timed English", "confidence": 0.62, "recommended_asr": "en-IN", "features": feats}

    return {"accent": "en-US", "family": "General English", "confidence": 0.68, "recommended_asr": "en-US", "features": feats}


def detect_voice_emotion(
    pcm: bytes | np.ndarray | None = None,
    text: str = "",
    sample_rate: int = 16000,
) -> dict[str, Any]:
    """Fuse PCM prosody features and lexical affect cues into emotion + style advice."""
    raw = str(text or "").strip()
    feats = extract_acoustic_features(pcm, sample_rate=sample_rate)

    scores: dict[str, float] = {
        "calm": 0.45,
        "happy_excited": 0.10,
        "urgent": 0.10,
        "frustrated": 0.10,
        "stressed": 0.10,
        "hesitant": 0.10,
        "sad_down": 0.08,
        "tired_drained": 0.08,
        "anxious_worried": 0.08,
        "grateful_warm": 0.08,
        "playful": 0.08,
    }

    # Lexical evidence
    if _FRUSTRATED_WORDS.search(raw) or "!!!" in raw:
        scores["frustrated"] += 0.55
        scores["stressed"] += 0.25
    if _URGENT_WORDS.search(raw):
        scores["urgent"] += 0.50
        scores["stressed"] += 0.20
    if _EXCITED_WORDS.search(raw) or raw.count("!") == 1:
        scores["happy_excited"] += 0.48
    if _HESITANT_WORDS.search(raw) or "..." in raw:
        scores["hesitant"] += 0.45
    if _SAD_WORDS.search(raw):
        scores["sad_down"] += 0.62
    if _TIRED_WORDS.search(raw):
        scores["tired_drained"] += 0.60
    if _ANXIOUS_WORDS.search(raw):
        scores["anxious_worried"] += 0.58
        scores["stressed"] += 0.18
    if _WARM_WORDS.search(raw):
        scores["grateful_warm"] += 0.56
    if _PLAYFUL_WORDS.search(raw):
        scores["playful"] += 0.56

    # Acoustic evidence (only when real speech energy is present)
    if feats["rms"] >= 0.015:
        if feats["rms"] >= 0.14 or feats["zcr_hz"] >= 1900.0:
            scores["stressed"] += 0.30
            scores["frustrated"] += 0.20
            scores["urgent"] += 0.20
        elif feats["energy_cv"] >= 0.80 and feats["pause_ratio"] < 0.35:
            scores["happy_excited"] += 0.25
        elif feats["pause_ratio"] >= 0.60 and feats["rms"] < 0.045:
            scores["hesitant"] += 0.28
        elif feats["energy_cv"] < 0.55:
            scores["calm"] += 0.25

    emotion = max(scores, key=lambda k: scores[k])
    top_val = scores[emotion]
    total = sum(scores.values()) or 1.0
    conf = round(max(0.35, min(0.96, top_val / total * 1.6)), 2)

    tone_advice = {
        "calm": "balanced",
        "happy_excited": "warm_celebratory",
        "grateful_warm": "warm_affectionate",
        "playful": "playful_light",
        "sad_down": "gentle_comforting",
        "tired_drained": "soft_caring",
        "anxious_worried": "reassuring_steady",
        "urgent": "direct",
        "frustrated": "empathetic_concise",
        "stressed": "calm_structured",
        "hesitant": "guided_friendly",
    }.get(emotion, "balanced")

    return {
        "emotion": emotion,
        "confidence": conf,
        "recommended_tone": tone_advice,
        "features": feats,
    }
