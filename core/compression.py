"""
Efficient Data Compression Utilities for F.R.I.D.A.Y..

Supports:
- Adaptive byte & JSON payload compression using zstd (`pyzstd` when present)
  with transparent stdlib `zlib` fallback (tagged magic header so any version
  reads back cleanly).
- Float16 / int8 vector compression & decompression for embeddings.
- Budget-targeted adaptive JPEG/WebP image compression for low-latency vision.
"""

from __future__ import annotations

import io
import json
import zlib
from typing import Any

import numpy as np

try:
    import pyzstd  # type: ignore
    _ZSTD = True
except Exception:
    _ZSTD = False

_MAGIC_ZSTD = b"JRZ1"
_MAGIC_ZLIB = b"JZL1"
_MAGIC_RAW  = b"JRW0"


def compress_bytes(data: bytes, level: int = 6, min_size: int = 128) -> bytes:
    """Compress `data` only if it actually shrinks; prefixes a 4-byte framing header."""
    if not data:
        return _MAGIC_RAW
    if len(data) < min_size:
        return _MAGIC_RAW + data
    compressed = None
    header = _MAGIC_ZLIB
    if _ZSTD:
        try:
            compressed = pyzstd.compress(data, level_or_option=min(9, max(1, int(level))))
            header = _MAGIC_ZSTD
        except Exception:
            compressed = None
    if compressed is None:
        compressed = zlib.compress(data, level=min(9, max(1, int(level))))
        header = _MAGIC_ZLIB
    if len(compressed) + 4 < len(data):
        return header + compressed
    return _MAGIC_RAW + data


def decompress_bytes(payload: bytes) -> bytes:
    """Decompress payload produced by `compress_bytes` (or pass through legacy raw bytes)."""
    if not payload:
        return b""
    head = payload[:4]
    body = payload[4:]
    if head == _MAGIC_ZSTD:
        if not _ZSTD:
            raise RuntimeError("zstd payload encountered but pyzstd is not installed.")
        return pyzstd.decompress(body)
    if head == _MAGIC_ZLIB:
        return zlib.decompress(body)
    if head == _MAGIC_RAW:
        return body
    # Legacy uncompressed or plain zlib stream fallback
    try:
        return zlib.decompress(payload)
    except Exception:
        return payload


def compress_json(obj: Any, level: int = 6) -> bytes:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return compress_bytes(raw, level=level, min_size=96)


def decompress_json(payload: bytes, default: Any = None) -> Any:
    if not payload:
        return default
    raw = decompress_bytes(payload)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return default


def quantize_vector_int8(vec: np.ndarray) -> tuple[bytes, float]:
    """Symmetric int8 quantization (4x smaller than float32) with cosine fidelity."""
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return b"", 1.0
    max_abs = float(np.max(np.abs(arr)))
    if max_abs < 1e-12:
        return np.zeros(arr.size, dtype=np.int8).tobytes(), 1.0
    scale = max_abs / 127.0
    q = np.clip(np.rint(arr / scale), -127, 127).astype(np.int8)
    return q.tobytes(), scale


def dequantize_vector_int8(blob: bytes, scale: float) -> np.ndarray:
    if not blob:
        return np.zeros(0, dtype=np.float32)
    q = np.frombuffer(blob, dtype=np.int8).astype(np.float32)
    return q * float(scale)


def compress_image_bytes(
    img_bytes: bytes,
    max_width: int = 1280,
    max_height: int = 720,
    target_kb: int = 180,
    initial_quality: int = 82,
    min_quality: int = 45,
) -> tuple[bytes, str]:
    """Adaptively resize & JPEG-compress images toward a byte budget for fast vision I/O."""
    try:
        from PIL import Image
    except ImportError:
        return img_bytes, "image/png"

    try:
        img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        img.thumbnail((max(160, max_width), max(120, max_height)), Image.BILINEAR)
        budget = max(16, int(target_kb)) * 1024
        q = max(min_quality, min(95, int(initial_quality)))
        best = b""
        while q >= min_quality:
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=q, optimize=True)
            best = buf.getvalue()
            if len(best) <= budget or q == min_quality:
                break
            q = max(min_quality, q - 12)
        return best, "image/jpeg"
    except Exception:
        return img_bytes, "image/png"
