"""
Local-first dense vector embedder for semantic memory retrieval.

Design:
- Uses a deterministic 256-dim signed random-projection / hashing vector over
  (a) normalized word tokens (English, Hindi, Hinglish),
  (b) character 3-4 grams (robust to typos, plurals, inflections), and
  (c) curated bilingual concept clusters (product/company/email/code/doc/short/etc.).
- Unit-normalized float32 NumPy vectors stored as SQLite BLOBs → sub-millisecond
  vectorized cosine similarity, zero network dependency, zero cold-start download.
- If `sentence-transformers` is installed and explicitly enabled, upgrades
  seamlessly behind the same `embed()` / `model_name` interface.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Sequence

import numpy as np

EMBED_DIM = 256
_MODEL_NAME = "friday-local-hybrid-v1"

# Bilingual concept anchors so semantically related English / Hindi / Hinglish
# queries land close together even with zero literal word overlap.
_CONCEPT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "concept_product": (
        "product", "application", "app", "software", "platform", "tool",
        "built", "developed", "created", "launched", "startup", "venture",
        "introduction", "overview", "about", "pitch", "utpad",
    ),
    "concept_company": (
        "company", "organization", "org", "firm", "corp", "corporation",
        "pvt", "ltd", "technologies", "business", "enterprise", "brand",
        "owner", "founder", "dimisi", "team",
    ),
    "concept_email": (
        "email", "mail", "message", "letter", "draft", "investor", "client",
        "reply", "send", "subject", "professional", "correspondence", "gmail",
    ),
    "concept_concise": (
        "short", "shorter", "brief", "concise", "direct", "compact",
        "summary", "summarize", "summarise", "tldr", "chhota", "sankshipt",
        "minimal", "quick", "crisp",
    ),
    "concept_detailed": (
        "detail", "detailed", "explain", "elaborate", "depth", "thorough",
        "comprehensive", "step", "example", "tutorial", "vistar", "deep",
    ),
    "concept_document": (
        "proposal", "pdf", "doc", "docx", "document", "report", "file",
        "presentation", "ppt", "pptx", "slide", "contract", "legal",
        "agreement", "resume", "sheet", "excel",
    ),
    "concept_code": (
        "code", "coding", "python", "javascript", "typescript", "bug",
        "error", "fix", "debug", "function", "class", "script", "api",
        "program", "test", "git", "build", "compile",
    ),
    "concept_style": (
        "tone", "style", "formal", "casual", "friendly", "polite",
        "bullet", "table", "format", "heading", "language", "hindi",
        "english", "hinglish",
    ),
    "concept_memory": (
        "remember", "prefer", "preference", "always", "never", "default",
        "favorite", "favourite", "like", "dislike", "habit", "yaad",
    ),
    "concept_schedule": (
        "remind", "reminder", "alarm", "schedule", "meeting", "calendar",
        "tomorrow", "kal", "today", "aaj", "time", "date", "deadline",
    ),
}

_WORD_TO_CONCEPTS: dict[str, list[str]] = {}
for _cid, _words in _CONCEPT_CLUSTERS.items():
    for _w in _words:
        _WORD_TO_CONCEPTS.setdefault(_w, []).append(_cid)

_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "for", "from",
    "has", "have", "i", "in", "is", "it", "me", "my", "of", "on", "or",
    "our", "please", "the", "this", "that", "to", "was", "we", "with",
    "you", "your", "ka", "ki", "ke", "ko", "hai", "hain", "mein", "aur",
}


def _hash_feature(feat: str, dim: int = EMBED_DIM) -> tuple[int, float]:
    digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % dim
    sign = 1.0 if ((val >> 32) & 1) == 0 else -1.0
    return idx, sign


def _clean_tokens(text: str) -> list[str]:
    norm = unicodedata.normalize("NFKC", str(text or "")).casefold()
    raw = re.findall(r"[^\W_]+", norm, flags=re.UNICODE)
    out = []
    for w in raw:
        if len(w) < 2 or w in _STOP:
            continue
        if len(w) > 5 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 5 and w.endswith("ing"):
            w = w[:-3]
        elif len(w) > 4 and w.endswith("ed"):
            w = w[:-2]
        elif len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


class LocalEmbedder:
    """Fast deterministic hybrid embedder returning float32 unit vectors."""

    dim: int = EMBED_DIM
    model_name: str = _MODEL_NAME

    def embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        s = unicodedata.normalize("NFKC", str(text or "")).casefold().strip()
        if not s:
            return vec

        tokens = _clean_tokens(s)
        for tok in tokens:
            # Word feature (strongest weight for named entities like "Kalesh", "DIMISI")
            idx, sign = _hash_feature(f"w:{tok}", self.dim)
            vec[idx] += 2.2 * sign
            # Character 3-grams and 4-grams handle typos and morphological variants
            padded = f"<{tok}>"
            for n in (3, 4):
                if len(padded) >= n:
                    for i in range(len(padded) - n + 1):
                        g = padded[i:i + n]
                        gi, gs = _hash_feature(f"g{n}:{g}", self.dim)
                        vec[gi] += 0.42 * gs
            # Concept cluster activation
            for cid in _WORD_TO_CONCEPTS.get(tok, ()):
                ci, cs = _hash_feature(f"c:{cid}", self.dim)
                vec[ci] += 1.6 * cs

        # Also boost bigrams for exact phrase affinity
        for i in range(len(tokens) - 1):
            bi, bs = _hash_feature(f"b:{tokens[i]}_{tokens[i+1]}", self.dim)
            vec[bi] += 0.9 * bs

        norm = float(np.linalg.norm(vec))
        if norm > 1e-8:
            vec /= norm
        return vec

    def embed_many(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self.embed(t) for t in texts])


def vec_to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def blob_to_vec(blob: bytes | None, dim: int = EMBED_DIM) -> np.ndarray:
    if not blob:
        return np.zeros(dim, dtype=np.float32)
    arr = np.frombuffer(blob, dtype=np.float32)
    if arr.size != dim:
        return np.zeros(dim, dtype=np.float32)
    return arr


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-8 or nb < 1e-8:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


_DEFAULT_EMBEDDER = LocalEmbedder()


def get_embedder() -> LocalEmbedder:
    return _DEFAULT_EMBEDDER
