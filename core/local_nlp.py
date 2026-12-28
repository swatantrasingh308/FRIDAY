"""Small deterministic NLP + nuance analysis helpers; no model download or network access."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Any


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "for", "from",
    "i", "in", "is", "it", "me", "my", "of", "on", "or", "please", "the",
    "this", "to", "with", "you", "your",
}

_NEGATIONS = {
    "not", "no", "never", "dont", "don't", "do not", "didnt", "didn't",
    "doesnt", "doesn't", "wont", "won't", "cant", "can't", "cannot",
    "without", "stop", "avoid", "skip", "except", "nahi", "mat", "na", "bina",
}

_URGENT_WORDS = {
    "urgent", "asap", "immediately", "now", "right now", "emergency",
    "critical", "crash", "crashed", "broken", "stuck", "hurry", "quick",
    "quickly", "fast", "jaldi", "abhi", "turant", "fatafat",
}

_FRUSTRATION_WORDS = {
    "again", "still", "broken", "wrong", "useless", "annoying", "stuck",
    "wtf", "fail", "failed", "failing", "crash", "terrible", "bad",
    "why won't", "doesn't work", "not working", "galat", "bekar", "kyun nahi",
}

_POSITIVE_WORDS = {
    "thanks", "thank", "great", "awesome", "good", "nice", "perfect",
    "love", "excellent", "clean", "fast", "helpful", "super", "cool",
    "works", "worked", "shukriya", "dhanyavad", "badhiya", "mast", "sahi",
}

_NEGATIVE_WORDS = {
    "bad", "wrong", "broke", "broken", "error", "bug", "fail", "failed", "slow",
    "crash", "crashed", "ugly", "hate", "terrible", "worse", "worst", "issue", "problem",
    "galat", "kharab", "bekar", "dikkat",
}

_POLITE_WORDS = {
    "please", "kindly", "could you", "would you", "thanks", "thank you",
    "kijiye", "kripaya", "shukriya", "zara",
}

_HEDGES = {
    "maybe", "perhaps", "might", "possibly", "probably", "not sure",
    "i think", "guess", "roughly", "around", "shayad", "lagta hai",
}


def tokenize(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", str(text or "")).casefold()
    words = re.findall(r"[^\W_]+", normalized, flags=re.UNICODE)
    tokens = []
    for word in words:
        if word in _STOPWORDS or len(word) < 2:
            continue
        if len(word) > 5 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 5 and word.endswith("ing"):
            word = word[:-3]
            if len(word) > 2 and word[-1] == word[-2]:
                word = word[:-1]
        elif len(word) > 4 and word.endswith("ed"):
            word = word[:-2]
        elif len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        tokens.append(word)
    return tokens


def bm25_scores(query: list[str], documents: list[list[str]], k1: float = 1.5,
                b: float = 0.75) -> list[float]:
    if not query or not documents:
        return [0.0] * len(documents)
    doc_counts = [Counter(doc) for doc in documents]
    doc_freq = Counter(token for doc in doc_counts for token in doc)
    avg_length = sum(sum(doc.values()) for doc in doc_counts) / max(1, len(doc_counts))
    scores = []
    for counts in doc_counts:
        length = sum(counts.values())
        score = 0.0
        for token in query:
            frequency = counts.get(token, 0)
            if not frequency:
                continue
            inverse_frequency = math.log(
                1 + (len(documents) - doc_freq[token] + 0.5) / (doc_freq[token] + 0.5)
            )
            denominator = frequency + k1 * (1 - b + b * length / max(avg_length, 1))
            score += inverse_frequency * frequency * (k1 + 1) / denominator
        scores.append(score)
    return scores


def phrase_similarity(query: str, candidate: str) -> float:
    query_tokens = tokenize(query)
    candidate_tokens = tokenize(candidate)
    if not query_tokens or not candidate_tokens:
        return 0.0
    query_set = set(query_tokens)
    candidate_set = set(candidate_tokens)
    overlap = len(query_set & candidate_set)
    if not overlap:
        return 0.0
    precision = overlap / len(candidate_set)
    recall = overlap / len(query_set)
    return 2 * precision * recall / (precision + recall)


def levenshtein_distance(a: str, b: str) -> int:
    s1 = str(a or "")
    s2 = str(b or "")
    if s1 == s2:
        return 0
    if not s1:
        return len(s2)
    if not s2:
        return len(s1)
    if len(s1) < len(s2):
        s1, s2 = s2, s1
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1, 1):
        curr = [i]
        for j, c2 in enumerate(s2, 1):
            cost = 0 if c1 == c2 else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def fuzzy_ratio(a: str, b: str) -> float:
    s1 = unicodedata.normalize("NFKC", str(a or "")).casefold().strip()
    s2 = unicodedata.normalize("NFKC", str(b or "")).casefold().strip()
    if not s1 or not s2:
        return 0.0
    if s1 == s2:
        return 1.0
    dist = levenshtein_distance(s1, s2)
    return max(0.0, 1.0 - dist / max(len(s1), len(s2)))


def analyze_nuance(text: str) -> dict[str, Any]:
    """Extract pragmatic nuance: negation scope, conditionals, contrast,
    urgency, frustration, politeness, hedging, and valence."""
    raw = str(text or "").strip()
    low = unicodedata.normalize("NFKC", raw).casefold()
    words = re.findall(r"[^\W_']+", low, flags=re.UNICODE)

    negated_terms: list[str] = []
    for i, w in enumerate(words):
        if w in _NEGATIONS or (i + 1 < len(words) and f"{w} {words[i + 1]}" in _NEGATIONS):
            window = words[i + 1 : i + 5]
            negated_terms.extend(tok for tok in window if tok not in _STOPWORDS and tok not in _NEGATIONS)

    # Hindi post-verbal negation ("chrome mat kholo", "save nahi karna")
    for m in re.finditer(r"([a-z0-9_\u0900-\u097f]+)\s+(?:mat|nahi|na)\b", low):
        negated_terms.append(m.group(1))

    negated_terms = list(dict.fromkeys(negated_terms))[:10]

    conditionals = re.findall(
        r"(?i)\b(?:if|unless|when|whenever|provided that|in case|agar)\s+([^,.;!?]+)",
        raw,
    )
    contrast_clauses = re.findall(
        r"(?i)\b(?:but|except|instead of|rather than|however|lekin|par|magar)\s+([^.;!?]+)",
        raw,
    )

    pos_hits = sum(1 for w in words if w in _POSITIVE_WORDS)
    neg_hits = sum(1 for w in words if w in _NEGATIVE_WORDS)
    urg_hits = sum(1 for u in _URGENT_WORDS if u in low)
    frust_hits = sum(1 for f in _FRUSTRATION_WORDS if f in low)
    pol_hits = sum(1 for p in _POLITE_WORDS if p in low)
    hedge_hits = sum(1 for h in _HEDGES if h in low)

    if "!" in raw:
        urg_hits += 1
    if raw.isupper() and len(raw) >= 8:
        urg_hits += 1
        frust_hits += 1

    # Flip positive words preceded closely by negation ("not good", "not working")
    if negated_terms:
        for t in negated_terms:
            if t in _POSITIVE_WORDS:
                pos_hits = max(0, pos_hits - 1)
                neg_hits += 1

    raw_val = (pos_hits - neg_hits) / max(1, pos_hits + neg_hits) if (pos_hits + neg_hits) else 0.0
    valence = max(-1.0, min(1.0, raw_val))
    urgency = min(1.0, urg_hits * 0.34)
    frustration = min(1.0, frust_hits * 0.35)
    politeness = min(1.0, pol_hits * 0.4)
    uncertainty = min(1.0, hedge_hits * 0.4 + (0.2 if "?" in raw and hedge_hits else 0.0))

    if pos_hits > 0 and neg_hits > 0:
        sentiment = "mixed"
    elif valence >= 0.25:
        sentiment = "positive"
    elif valence <= -0.25:
        sentiment = "negative"
    else:
        sentiment = "neutral"

    modifiers: list[str] = []
    if negated_terms:
        modifiers.append("negated")
    if conditionals:
        modifiers.append("conditional")
    if contrast_clauses:
        modifiers.append("contrast")
    if urgency >= 0.34:
        modifiers.append("urgent")
    if uncertainty >= 0.4:
        modifiers.append("hedged")
    if re.search(r"(?i)\b(vs|versus|compare|better than|difference between)\b", low):
        modifiers.append("comparative")

    if re.search(r"\b(?:sad|lonely|upset|hurt|depressed|mood off|dukhi|udaas|akela|rona)\b|दुखी|उदास|अकेला", low):
        tone_hint = "gentle_comforting"
    elif re.search(r"\b(?:tired|exhausted|sleepy|headache|sick|fever|thak|neend|bukhar)\b|थक|नींद|बुखार", low):
        tone_hint = "soft_caring"
    elif re.search(r"\b(?:worried|anxious|nervous|scared|tension|ghabra|chinta|darr)\b|डर|घबरा|चिंता|टेंशन", low):
        tone_hint = "reassuring_steady"
    elif frustration >= 0.4:
        tone_hint = "empathetic_concise"
    elif urgency >= 0.5:
        tone_hint = "rapid_direct"
    elif re.search(r"\b(?:joke|funny|bored|masti|mazak|chutkula)\b|मज़ाक|बोर", low):
        tone_hint = "playful_light"
    elif valence >= 0.5 and pos_hits >= 1:
        tone_hint = "warm_celebratory"
    elif politeness >= 0.4 and uncertainty >= 0.4:
        tone_hint = "reassuring_clear"
    else:
        tone_hint = "steady_neutral"

    return {
        "sentiment": sentiment,
        "valence": round(valence, 3),
        "urgency": round(urgency, 3),
        "frustration": round(frustration, 3),
        "politeness": round(politeness, 3),
        "uncertainty": round(uncertainty, 3),
        "negated_terms": negated_terms,
        "conditionals": [c.strip() for c in conditionals[:4]],
        "contrast_clauses": [c.strip() for c in contrast_clauses[:4]],
        "modifiers": modifiers,
        "tone_hint": tone_hint,
    }


# ── Multilingual Hindi / Hinglish / English Cross-Lingual Helpers (Pillar 4) ──

_BILINGUAL_CANON: dict[str, str] = {
    "mera": "my", "meri": "my", "mere": "my", "hamara": "our",
    "plan": "plan", "plaan": "plan", "yojana": "plan", "yojna": "plan",
    "madad": "help", "sahayata": "help", "kholo": "open", "kholna": "open",
    "band": "close", "karo": "do", "batao": "tell", "samjhao": "explain",
    "yaad": "remember", "smaran": "remember", "samay": "time", "waqt": "time",
    "mausam": "weather", "file": "file", "fail": "file", "dastavez": "document",
    "awaaz": "voice", "awaz": "voice", "shant": "calm", "ruko": "wait",
    "bada": "large", "chhota": "small", "salah": "advice", "rananiti": "strategy",
}


def transliterate_devanagari(text: str) -> str:
    """Deterministically transliterate Devanagari Hindi to Latin phonetic text
    reusing `core.viseme`'s battle-tested mapper when present."""
    raw = str(text or "")
    if not re.search(r"[\u0900-\u097F]", raw):
        return raw
    try:
        from core.viseme import _transliterate_devanagari
        return _transliterate_devanagari(raw)
    except Exception:
        return raw


def cross_lingual_tokens(text: str) -> list[str]:
    """Normalize English, Hinglish, and Hindi Devanagari into shared search tokens
    so 'मेरा प्लान' matches 'mera plan' and 'my plan'."""
    raw = str(text or "")
    trans = transliterate_devanagari(raw)
    base_toks = tokenize(trans)
    out: list[str] = []
    for tok in base_toks:
        out.append(tok)
        canon = _BILINGUAL_CANON.get(tok)
        if canon and canon != tok:
            out.append(canon)
        # Phonetic light fold for Devanagari long vowels (e.g. 'plaan' / 'plan', 'my' / 'mera')
        folded = re.sub(r"([aeiou])\1+", r"\1", tok)
        if folded != tok and len(folded) >= 2:
            out.append(folded)
            if folded in _BILINGUAL_CANON:
                out.append(_BILINGUAL_CANON[folded])
    return list(dict.fromkeys(out))


def cross_lingual_similarity(query: str, candidate: str) -> float:
    qt = set(cross_lingual_tokens(query))
    ct = set(cross_lingual_tokens(candidate))
    if not qt or not ct:
        return 0.0
    ov = len(qt & ct)
    if not ov:
        return 0.0
    return (2.0 * ov) / (len(qt) + len(ct))
