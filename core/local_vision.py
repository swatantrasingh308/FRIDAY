"""
Local Computer Vision & Visual Pattern Recognition Engine for F.R.I.D.A.Y..

Runs 100% locally & offline using OpenCV + NumPy + Pillow (no cloud upload):
- Face & eye detection (built-in OpenCV Haar cascades)
- Perceptual image hashing (dhash) & frame-to-frame motion/change detection
- QR / barcode detection & decoding (cv2.QRCodeDetector)
- UI layout / bounding-box / text-region localization (morphological contours)
- Red error/alert banner visual pattern heuristic + dark/light theme classifier
- Multi-scale template matching (cv2.matchTemplate) for UI icon/button localization
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np

try:
    import cv2
    _CV2 = True
except ImportError:
    _CV2 = False

try:
    from PIL import Image
    _PIL = True
except ImportError:
    _PIL = False


def load_bgr(source: str | Path | bytes | np.ndarray) -> np.ndarray:
    if isinstance(source, np.ndarray):
        return source
    if isinstance(source, (bytes, bytearray)):
        if _CV2:
            arr = np.frombuffer(source, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is not None:
                return img
        if _PIL:
            im = Image.open(io.BytesIO(source)).convert("RGB")
            return np.asarray(im)[:, :, ::-1].copy()
        raise RuntimeError("Neither cv2 nor PIL could decode image bytes.")

    p = Path(source).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Image file not found: {p}")
    if _CV2:
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is not None:
            return img
    if _PIL:
        im = Image.open(p).convert("RGB")
        return np.asarray(im)[:, :, ::-1].copy()
    raise RuntimeError(f"Could not read image: {p}")


def perceptual_dhash(img_bgr: np.ndarray, hash_size: int = 8) -> str:
    """Compute a 64-bit difference hash (robust to scale & compression)."""
    if _CV2:
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
        resized = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    else:
        gray = img_bgr.mean(axis=2).astype(np.uint8) if img_bgr.ndim == 3 else img_bgr
        im = Image.fromarray(gray).resize((hash_size + 1, hash_size))
        resized = np.asarray(im)
    diff = resized[:, 1:] > resized[:, :-1]
    bits = "".join("1" if b else "0" for b in diff.flatten())
    return f"{int(bits, 2):0{hash_size * hash_size // 4}x}"


def hash_distance(h1: str, h2: str) -> int:
    return (int(h1, 16) ^ int(h2, 16)).bit_count()


def detect_faces_and_eyes(img_bgr: np.ndarray) -> dict[str, Any]:
    if not _CV2:
        return {"available": False, "faces": [], "eyes": 0, "reason": "opencv-python not installed"}
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    face_xml = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    eye_xml = str(Path(cv2.data.haarcascades) / "haarcascade_eye.xml")
    face_cls = cv2.CascadeClassifier(face_xml)
    eye_cls = cv2.CascadeClassifier(eye_xml)

    faces_raw = face_cls.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(36, 36)) if not face_cls.empty() else ()
    faces: list[dict[str, int]] = []
    eye_count = 0
    for (x, y, w, h) in faces_raw:
        faces.append({"x": int(x), "y": int(y), "w": int(w), "h": int(h)})
        if not eye_cls.empty():
            roi = gray[y : y + h, x : x + w]
            eyes = eye_cls.detectMultiScale(roi, scaleFactor=1.1, minNeighbors=4, minSize=(12, 12))
            eye_count += len(eyes)
    return {"available": True, "face_count": len(faces), "faces": faces, "eyes_detected": eye_count}


def detect_qr_codes(img_bgr: np.ndarray) -> list[dict[str, Any]]:
    if not _CV2:
        return []
    det = cv2.QRCodeDetector()
    out: list[dict[str, Any]] = []
    try:
        ok, decoded_info, points, _ = det.detectAndDecodeMulti(img_bgr)
        if ok and decoded_info:
            for idx, txt in enumerate(decoded_info):
                if txt:
                    pts = points[idx].tolist() if points is not None and idx < len(points) else []
                    out.append({"text": txt, "points": pts})
            if out:
                return out
    except Exception:
        pass
    txt, pts, _ = det.detectAndDecode(img_bgr)
    if txt:
        out.append({"text": txt, "points": pts.tolist() if pts is not None else []})
    return out


def detect_ui_and_text_regions(img_bgr: np.ndarray, max_regions: int = 20) -> dict[str, Any]:
    """Detect rectangular UI blocks, text-dense regions, red alert banners, and theme."""
    h, w = img_bgr.shape[:2]
    b, g, r = img_bgr[:, :, 0].astype(np.float32), img_bgr[:, :, 1].astype(np.float32), img_bgr[:, :, 2].astype(np.float32)
    luma = float(np.mean(0.114 * b + 0.587 * g + 0.299 * r))
    theme = "dark" if luma < 110.0 else "light"

    # Dominant RGB color
    mean_rgb = [int(np.mean(r)), int(np.mean(g)), int(np.mean(b))]
    red_alert_mask = (r > 170) & (g < 85) & (b < 85)
    red_ratio = float(np.mean(red_alert_mask))

    regions: list[dict[str, Any]] = []
    if _CV2:
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        grad = cv2.Sobel(gray, cv2.CV_8U, 1, 0, ksize=3)
        _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(9, w // 90), 3))
        closed = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[tuple[int, int, int, int, int]] = []
        for cnt in contours:
            rx, ry, rw, rh = cv2.boundingRect(cnt)
            area = rw * rh
            if rw >= 28 and rh >= 10 and area < 0.85 * w * h:
                boxes.append((area, rx, ry, rw, rh))
        boxes.sort(key=lambda t: t[0], reverse=True)
        for area, rx, ry, rw, rh in boxes[:max_regions]:
            regions.append({"x": rx, "y": ry, "w": rw, "h": rh, "area": area})

    return {
        "width": int(w),
        "height": int(h),
        "theme": theme,
        "mean_luma": round(luma, 1),
        "dominant_rgb": mean_rgb,
        "red_alert_ratio": round(red_ratio, 4),
        "possible_error_banner": red_ratio > 0.015,
        "text_or_ui_regions": regions,
        "region_count": len(regions),
    }


def detect_motion_or_change(img_a: np.ndarray, img_b: np.ndarray, threshold: float = 0.04) -> dict[str, Any]:
    """Compare two frames/screenshots locally via perceptual hash + pixel delta."""
    ha = perceptual_dhash(img_a)
    hb = perceptual_dhash(img_b)
    dist = hash_distance(ha, hb)
    b_res = img_b
    if img_a.shape[:2] != img_b.shape[:2] and _CV2:
        b_res = cv2.resize(img_b, (img_a.shape[1], img_a.shape[0]))
    if img_a.shape[:2] == b_res.shape[:2]:
        diff = np.abs(img_a.astype(np.int16) - b_res.astype(np.int16))
        changed_frac = float(np.mean(np.mean(diff, axis=2) > 22))
    else:
        changed_frac = min(1.0, dist / 64.0)
    return {
        "dhash_a": ha,
        "dhash_b": hb,
        "dhash_distance": dist,
        "changed_fraction": round(changed_frac, 4),
        "changed": changed_frac >= threshold or dist >= 6,
    }


def match_template_pattern(scene_bgr: np.ndarray, template_bgr: np.ndarray, min_confidence: float = 0.78) -> dict[str, Any]:
    """Multi-scale local visual pattern matching using OpenCV normalized cross-correlation."""
    if not _CV2:
        return {"matched": False, "reason": "opencv-python not installed"}
    s_gray = cv2.cvtColor(scene_bgr, cv2.COLOR_BGR2GRAY) if scene_bgr.ndim == 3 else scene_bgr
    t_gray = cv2.cvtColor(template_bgr, cv2.COLOR_BGR2GRAY) if template_bgr.ndim == 3 else template_bgr
    best: dict[str, Any] = {"matched": False, "confidence": 0.0}
    for scale in (0.75, 0.9, 1.0, 1.15, 1.3):
        tw = max(8, int(t_gray.shape[1] * scale))
        th = max(8, int(t_gray.shape[0] * scale))
        if tw >= s_gray.shape[1] or th >= s_gray.shape[0]:
            continue
        t_scaled = cv2.resize(t_gray, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(s_gray, t_scaled, cv2.TM_CCOEFF_NORMED)
        _min_v, max_v, _min_l, max_l = cv2.minMaxLoc(res)
        if max_v > best["confidence"]:
            best = {
                "matched": bool(max_v >= min_confidence),
                "confidence": round(float(max_v), 4),
                "x": int(max_l[0]),
                "y": int(max_l[1]),
                "w": int(tw),
                "h": int(th),
                "center_x": int(max_l[0] + tw // 2),
                "center_y": int(max_l[1] + th // 2),
                "scale": scale,
            }
    return best


def analyze_image_local(source: str | Path | bytes | np.ndarray, include_faces: bool = True) -> dict[str, Any]:
    """Run full local vision analysis pipeline on an image, screen capture, or camera frame."""
    img = load_bgr(source)
    patterns = detect_ui_and_text_regions(img)
    qr = detect_qr_codes(img)
    faces = detect_faces_and_eyes(img) if include_faces else {"face_count": 0, "faces": [], "eyes_detected": 0}
    return {
        "dhash": perceptual_dhash(img),
        "patterns": patterns,
        "qr_codes": qr,
        "faces": faces,
    }
