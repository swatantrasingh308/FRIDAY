"""
Local Vision & Visual Pattern Recognition Tool (`local_vision`).
100% offline/local — analyzes screen captures, webcam frames, or image files
without uploading pixels to the cloud.
"""

from __future__ import annotations

import json
from typing import Any

from core.local_vision import analyze_image_local, load_bgr, match_template_pattern


def local_vision(parameters: dict | None = None, **_kwargs) -> str:
    params = parameters or {}
    mode = str(params.get("mode", "analyze") or "analyze").strip().lower()
    source_type = str(params.get("source", "file") or "file").strip().lower()
    image_path = str(params.get("image_path", "") or "").strip()
    template_path = str(params.get("template_path", "") or "").strip()

    try:
        if source_type == "screen" or (not image_path and source_type != "camera"):
            from actions.screen_processor import _capture_screen
            img_bytes, _ = _capture_screen()
            img_src: Any = img_bytes
        elif source_type == "camera":
            from actions.screen_processor import _capture_camera
            img_bytes, _ = _capture_camera()
            img_src = img_bytes
        else:
            img_src = image_path

        if mode == "match_pattern":
            if not template_path:
                return "Provide 'template_path' to match a visual pattern."
            scene = load_bgr(img_src)
            tmpl = load_bgr(template_path)
            res = match_template_pattern(scene, tmpl)
            return json.dumps(res, indent=2)

        report = analyze_image_local(img_src, include_faces=(mode in ("analyze", "faces")))
        if mode == "qr":
            return json.dumps({"qr_codes": report["qr_codes"]}, indent=2)
        if mode == "faces":
            return json.dumps(report["faces"], indent=2)
        if mode == "patterns":
            return json.dumps(report["patterns"], indent=2)
        return json.dumps(report, indent=2)
    except Exception as e:
        return f"Local vision analysis failed: {e}"


TOOL = {
    "name": "local_vision",
    "description": (
        "Run 100% offline local computer vision and visual pattern recognition on an image file, "
        "screen capture, or webcam frame: detects faces/eyes, QR codes, UI/text layout boxes, "
        "dark/light theme, red error banners, perceptual hashes, and template pattern matching."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {
                "type": "STRING",
                "enum": ["analyze", "faces", "qr", "patterns", "match_pattern"],
                "description": "Local vision operation to perform."
            },
            "source": {
                "type": "STRING",
                "enum": ["file", "screen", "camera"],
                "description": "Where to read the image from (default: file if image_path given, else screen)."
            },
            "image_path": {"type": "STRING", "description": "Path to image file when source='file'."},
            "template_path": {"type": "STRING", "description": "Template image path for match_pattern mode."}
        },
        "required": []
    },
    "handler": local_vision,
}
