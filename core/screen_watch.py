"""
Permission-gated Continuous Screen Vision helpers for F.R.I.D.A.Y..

Continuous screen streaming only runs when Master explicitly permits it
(`allow_continuous_screen`), F.R.I.D.A.Y. is awake and unmuted, and the foreground
window is not a sensitive screen (passwords, banking, incognito, etc.).
"""
from __future__ import annotations

import io
from typing import Any

from core.security import is_sensitive_window_title

try:
    import numpy as np
    _NP = True
except ImportError:  # pragma: no cover
    _NP = False

try:
    import PIL.Image
    _PIL = True
except ImportError:  # pragma: no cover
    _PIL = False


def can_capture_continuous_screen(
    *,
    master_allowed: bool,
    muted: bool = False,
    awake: bool = True,
    active_window_title: str = "",
    privacy_mgr: Any = None,
) -> tuple[bool, str]:
    """Check all Master-permission, state, and privacy gates before capturing a frame."""
    if not master_allowed:
        return False, "master_permission_required"
    if muted:
        return False, "mic_muted"
    if not awake:
        return False, "assistant_asleep"

    title = str(active_window_title or "").strip()
    if privacy_mgr is not None and hasattr(privacy_mgr, "check_screen_capture_allowed"):
        ok, reason = privacy_mgr.check_screen_capture_allowed(active_window_title=title)
        if not ok:
            return False, str(reason)

    if title and is_sensitive_window_title(title):
        return False, "sensitive_window_shield_triggered"

    return True, "ok"


def compute_frame_signature(img_bytes: bytes) -> bytes:
    """Return a tiny 32x18 grayscale signature for fast screen-change detection."""
    if not img_bytes:
        return b""
    if _PIL:
        try:
            with PIL.Image.open(io.BytesIO(img_bytes)) as im:
                tiny = im.convert("L").resize((32, 18), PIL.Image.BILINEAR)
                return tiny.tobytes()
        except Exception:
            pass
    # Fallback: sample evenly across the raw payload
    step = max(1, len(img_bytes) // 576)
    return img_bytes[::step][:576]


def frames_differ(
    prev_sig: bytes | None,
    curr_sig: bytes | None,
    *,
    mean_diff_threshold: float = 3.5,
) -> bool:
    """Return True when the screen content changed noticeably enough to send a frame."""
    if not curr_sig:
        return False
    if not prev_sig or len(prev_sig) != len(curr_sig):
        return True
    if prev_sig == curr_sig:
        return False

    if _NP:
        a = np.frombuffer(prev_sig, dtype=np.uint8).astype(np.int16)
        b = np.frombuffer(curr_sig, dtype=np.uint8).astype(np.int16)
        return float(np.mean(np.abs(a - b))) >= mean_diff_threshold

    total = sum(abs(x - y) for x, y in zip(prev_sig, curr_sig))
    return (total / len(curr_sig)) >= mean_diff_threshold
