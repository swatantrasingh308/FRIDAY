"""
Multi-Model / Multimodal Input Processing Router (#56) for F.R.I.D.A.Y..

Fuses heterogeneous inputs (text + image/screen/webcam frames + 16 kHz audio PCM)
into a structured unified context packet with local acoustic, emotion, accent, and
visual pattern analysis before routing to cloud or offline handlers.
"""

from __future__ import annotations

from typing import Any

from core.audio_features import detect_accent, detect_voice_emotion


def process_multimodal_packet(
    *,
    text: str = "",
    audio_pcm: bytes | None = None,
    image_path: str | None = None,
    screen_summary: str = "",
    sample_rate: int = 16000,
) -> dict[str, Any]:
    modalities: list[str] = []
    out: dict[str, Any] = {"modalities": modalities, "text": str(text or "").strip()}

    if out["text"]:
        modalities.append("text")

    if audio_pcm is not None or out["text"]:
        accent = detect_accent(out["text"], pcm=audio_pcm, sample_rate=sample_rate)
        emotion = detect_voice_emotion(pcm=audio_pcm, text=out["text"], sample_rate=sample_rate)
        out["accent"] = accent
        out["emotion"] = emotion
        if audio_pcm is not None:
            modalities.append("audio")

    if image_path:
        modalities.append("image")
        try:
            from actions.local_vision import analyze_image_local
            out["vision"] = analyze_image_local(image_path, task="all")
        except Exception as e:
            out["vision"] = {"ok": False, "error": str(e)}

    if screen_summary:
        modalities.append("screen_context")
        out["screen_summary"] = str(screen_summary).strip()[:1200]

    return out
