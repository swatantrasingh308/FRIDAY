"""Real-time language translation action tool (`translate_text`)."""

from __future__ import annotations

from core.translator import translate_text_realtime


def translate_text(parameters: dict | None = None, **_kwargs) -> str:
    params = parameters or {}
    text = str(params.get("text", "") or "").strip()
    if not text:
        return "Provide text to translate."
    target = str(params.get("target_lang", "en") or "en").strip()
    source = str(params.get("source_lang", "auto") or "auto").strip()
    res = translate_text_realtime(text, target_lang=target, source_lang=source)
    if res.get("ok"):
        return f"[{res['source_lang']} → {res['target_lang']} via {res['engine']}]\n{res['translated']}"
    return f"Could not translate text offline (source={res['source_lang']}, target={res['target_lang']})."


TOOL = {
    "name": "translate_text",
    "description": (
        "Translate text in real time between languages (English, Hindi, Hinglish, Spanish, "
        "French, German, etc.) with LRU caching and offline fallback."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "text": {"type": "STRING", "description": "Source text to translate"},
            "target_lang": {"type": "STRING", "description": "Target language code or name (e.g. 'en', 'hi', 'hinglish', 'es', 'fr')"},
            "source_lang": {"type": "STRING", "description": "Optional source language or 'auto' (default)"},
        },
        "required": ["text", "target_lang"],
    },
    "handler": translate_text,
}
