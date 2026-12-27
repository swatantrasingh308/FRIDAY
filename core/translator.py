"""
Real-Time Language Translation Engine for F.R.I.D.A.Y..

Features:
- Thread-safe LRU cache for sub-millisecond repeated translations
- Offline bilingual phrasebook (English <-> Hindi / Hinglish / Spanish / French / German)
- Fast Gemini / local LLM fallback for full natural-sentence translation
- Language auto-detection (Devanagari, Hinglish, Latin-script cues)
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

from core.local_nlp import tokenize
from intelligence.decision_engine import detect_language


_CACHE_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple[str, str, str], str] = OrderedDict()
_CACHE_MAX = 512

# Compact offline bilingual glossary for instant zero-network translation
_OFFLINE_PHRASES: dict[tuple[str, str], dict[str, str]] = {
    ("en", "hi"): {
        "hello": "नमस्ते",
        "thank you": "धन्यवाद",
        "good morning": "सुप्रभात",
        "good night": "शुभ रात्रि",
        "how are you": "आप कैसे हैं",
        "yes": "हाँ",
        "no": "नहीं",
        "please": "कृपया",
        "sorry": "माफ़ कीजिए",
        "done": "हो गया",
        "wait": "रुकिए",
        "help": "मदद",
    },
    ("en", "hinglish"): {
        "hello": "Namaste",
        "thank you": "Shukriya",
        "good morning": "Good morning",
        "how are you": "Kaise ho?",
        "yes": "Haan",
        "no": "Nahi",
        "please": "Please / Zara",
        "sorry": "Maaf karna",
        "done": "Ho gaya",
        "wait": "Ruko",
    },
    ("hi", "en"): {
        "नमस्ते": "Hello",
        "धन्यवाद": "Thank you",
        "हाँ": "Yes",
        "नहीं": "No",
        "कृपया": "Please",
        "मदद": "Help",
    },
    ("hinglish", "en"): {
        "namaste": "Hello",
        "shukriya": "Thank you",
        "haan": "Yes",
        "nahi": "No",
        "ruko": "Wait",
        "ho gaya": "Done",
        "kaise ho": "How are you?",
        "kya haal hai": "How are you?",
        "samjhao": "Explain",
        "kholo": "Open",
    },
}


def _norm_lang(lang: str) -> str:
    s = (lang or "en").strip().casefold()
    aliases = {
        "english": "en", "en-us": "en", "en-in": "en",
        "hindi": "hi", "hi-in": "hi",
        "hinglish": "hinglish",
        "spanish": "es", "espanol": "es",
        "french": "fr", "francais": "fr",
        "german": "de", "deutsch": "de",
        "turkish": "tr", "japanese": "ja",
    }
    return aliases.get(s, s or "en")


def translate_text_realtime(
    text: str,
    target_lang: str = "en",
    source_lang: str = "auto",
    prefer_offline: bool = False,
) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {"ok": False, "translated": "", "source_lang": source_lang, "target_lang": target_lang, "engine": "none"}

    src = detect_language(raw) if source_lang in ("", "auto") else _norm_lang(source_lang)
    tgt = _norm_lang(target_lang)
    if src == tgt:
        return {"ok": True, "translated": raw, "source_lang": src, "target_lang": tgt, "engine": "passthrough"}

    ck = (raw, src, tgt)
    with _CACHE_LOCK:
        hit = _CACHE.get(ck)
        if hit is not None:
            _CACHE.move_to_end(ck)
            return {"ok": True, "translated": hit, "source_lang": src, "target_lang": tgt, "engine": "cache"}

    # Check exact offline phrasebook first (zero latency)
    book = _OFFLINE_PHRASES.get((src, tgt), {})
    low = raw.casefold().strip(" .!?")
    if low in book:
        ans = book[low]
        _store_cache(ck, ans)
        return {"ok": True, "translated": ans, "source_lang": src, "target_lang": tgt, "engine": "offline_phrasebook"}

    # Cloud / local LLM translation
    if not prefer_offline:
        try:
            from core import gemini
            prompt = (
                f"Translate the following text from {src} to {tgt}. "
                "Preserve meaning, tone, technical terms, and formatting. "
                "Output ONLY the translated text:\n\n" + raw
            )
            out = gemini.text(prompt, tier=gemini.FAST, timeout_ms=12_000, cache_ttl=300.0)
            if out:
                _store_cache(ck, out)
                return {"ok": True, "translated": out, "source_lang": src, "target_lang": tgt, "engine": "gemini"}
        except Exception:
            pass

    # Local LLM offline fallback
    try:
        from core.offline_engine import offline_generate_text
        out = offline_generate_text(
            f"Translate from {src} to {tgt}. Output ONLY the translation:\n{raw}"
        )
        if out:
            _store_cache(ck, out)
            return {"ok": True, "translated": out, "source_lang": src, "target_lang": tgt, "engine": "local_llm"}
    except Exception:
        pass

    # Word-by-word offline glossary fallback if available
    if book:
        words = raw.split()
        mapped = [book.get(w.casefold().strip(".,!?"), w) for w in words]
        cand = " ".join(mapped)
        if cand != raw:
            return {"ok": True, "translated": cand, "source_lang": src, "target_lang": tgt, "engine": "offline_glossary"}

    return {
        "ok": False,
        "translated": raw,
        "source_lang": src,
        "target_lang": tgt,
        "engine": "unavailable",
    }


def _store_cache(ck: tuple[str, str, str], val: str) -> None:
    with _CACHE_LOCK:
        _CACHE[ck] = val
        _CACHE.move_to_end(ck)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
