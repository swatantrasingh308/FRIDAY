"""
Unified Multimodal LLM Input Fusion Router (Pillar 2) for F.R.I.D.A.Y.

Fuses heterogeneous inputs into one structured context packet:
  - Text + language/nuance
  - Audio PCM (acoustic emotion & accent tone hints)
  - Single or multiple Images (byte-budget capped, local vision fallback)
  - Video (optional keyframe extraction via ffmpeg; honest missing-ffmpeg fallback)
  - Documents (PDF/DOCX/PPTX/XLSX/CSV/code/HTML/ZIP via core.knowledge_store)
  - Live screen summary context
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from core.audio_features import detect_accent, detect_voice_emotion


def _derive_tone_hint(emotion: dict[str, Any], accent: dict[str, Any]) -> str:
    label = str((emotion or {}).get("emotion") or (emotion or {}).get("label") or "").lower()
    if label in ("angry", "frustrated", "stressed", "fear", "urgent"):
        return "calm_empathetic"
    if label in ("excited", "happy", "joy"):
        return "warm_upbeat"
    if label in ("sad", "tired"):
        return "gentle_concise"
    return "steady_balanced"


def extract_video_keyframes(
    video_path: str | Path,
    *,
    max_frames: int = 3,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Extract evenly spaced keyframes from a video when `ffmpeg` is available."""
    vp = Path(video_path)
    if not vp.is_file():
        return {"ok": False, "status": "missing_file", "frames": [], "error": f"Video not found: {vp.name}"}
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return {
            "ok": False,
            "status": "ffmpeg_missing",
            "frames": [],
            "error": "ffmpeg is not installed (optional). Run `winget install Gyan.FFmpeg` to enable video frame/audio extraction.",
        }

    target_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="friday_vid_"))
    target_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(target_dir / "frame_%02d.jpg")
    cmd = [
        ffmpeg_bin, "-y", "-i", str(vp),
        "-vf", "fps=0.5",
        "-frames:v", str(max(1, min(6, int(max_frames)))),
        "-q:v", "5",
        pattern,
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            return {"ok": False, "status": "ffmpeg_error", "frames": [], "error": (r.stderr or "ffmpeg failed")[:300]}
        frames = sorted(str(p) for p in target_dir.glob("frame_*.jpg") if p.is_file())
        return {"ok": bool(frames), "status": "ok" if frames else "no_frames", "frames": frames, "dir": str(target_dir)}
    except Exception as exc:
        return {"ok": False, "status": "ffmpeg_error", "frames": [], "error": str(exc)}


def process_multimodal_packet(
    *,
    text: str = "",
    audio_pcm: bytes | None = None,
    image_path: str | None = None,
    images: list[str] | None = None,
    video_path: str | None = None,
    document_paths: list[str] | None = None,
    screen_summary: str = "",
    sample_rate: int = 16000,
    max_image_bytes: int = 8_000_000,
    max_doc_chars: int = 5000,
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
        out["tone_hint"] = _derive_tone_hint(emotion, accent)
        if audio_pcm is not None:
            modalities.append("audio")

    # Multi-image fusion with strict total byte cap
    img_candidates: list[str] = []
    if image_path:
        img_candidates.append(str(image_path))
    for ip in images or []:
        if ip and str(ip) not in img_candidates:
            img_candidates.append(str(ip))

    if img_candidates:
        modalities.append("image")
        used_bytes = 0
        vision_rows: list[dict[str, Any]] = []
        skipped: list[str] = []
        for ip in img_candidates[:4]:
            p = Path(ip)
            if not p.is_file():
                skipped.append(f"{p.name} (missing)")
                continue
            sz = p.stat().st_size
            if used_bytes + sz > max_image_bytes:
                skipped.append(f"{p.name} (byte_budget)")
                continue
            used_bytes += sz
            try:
                from actions.local_vision import analyze_image_local
                v = analyze_image_local(str(p), task="all")
            except Exception as e:
                v = {"ok": False, "error": str(e)}
            vision_rows.append({"path": str(p), "bytes": sz, "result": v})
        out["images"] = vision_rows
        if skipped:
            out["images_skipped"] = skipped
        if vision_rows:
            # Preserve backwards-compatible single `vision` key
            out["vision"] = vision_rows[0]["result"]

    # Optional video keyframe extraction (honest missing-ffmpeg handling)
    if video_path:
        modalities.append("video")
        vid = extract_video_keyframes(video_path)
        out["video"] = vid

    # Document fusion reusing core.knowledge_store
    if document_paths:
        valid_docs = [str(d) for d in document_paths if d]
        if valid_docs:
            modalities.append("document")
            try:
                from core.knowledge_store import get_knowledge_store
                out["document_context"] = get_knowledge_store().build_context_for_paths(
                    valid_docs, query=out["text"], max_total_chars=max_doc_chars
                )
            except Exception as exc:
                out["document_context"] = ""
                out["document_error"] = str(exc)

    if screen_summary:
        modalities.append("screen_context")
        out["screen_summary"] = str(screen_summary).strip()[:1200]

    return out
