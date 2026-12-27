"""
Advanced Hybrid Search Engine for F.R.I.D.A.Y..

Combines:
- BM25 lexical scoring
- Damerau-Levenshtein / fuzzy token matching (handles typos like 'confg mngr')
- Dense cosine similarity (`intelligence.embeddings`)
- Reciprocal Rank Fusion (RRF) across all signals
- Cached incremental workspace file & symbol search
"""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from core.local_nlp import bm25_scores, fuzzy_ratio, tokenize
from intelligence.embeddings import cosine_similarity, get_embedder

_SKIP_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    "build", "dist", "dist_v2", "dist_release", ".pytest_cache",
}


def rrf_fuse(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion across multiple ranked index lists."""
    fused: dict[int, float] = {}
    for rank_list in rankings:
        for rank_idx, doc_idx in enumerate(rank_list):
            fused[doc_idx] = fused.get(doc_idx, 0.0) + 1.0 / (k + rank_idx + 1)
    return fused


def hybrid_search_records(
    query: str,
    records: list[dict[str, Any]],
    text_key: str = "text",
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Rank arbitrary dicts via BM25 + fuzzy match + vector cosine + RRF."""
    if not records:
        return []
    q = str(query or "").strip()
    if not q:
        return records[:limit]

    q_tokens = tokenize(q)
    docs_raw = [str(r.get(text_key, "")) for r in records]
    docs_tok = [tokenize(d) for d in docs_raw]

    bm25 = bm25_scores(q_tokens, docs_tok) if q_tokens else [0.0] * len(records)

    # Fuzzy token matching for typo tolerance
    fuzzy_scores: list[float] = []
    q_words = re.findall(r"[a-z0-9_]{2,}", q.casefold())
    for d_raw, d_tok in zip(docs_raw, docs_tok):
        if not q_words:
            fuzzy_scores.append(0.0)
            continue
        best_sum = 0.0
        cand_pool = list(set(d_tok + re.findall(r"[a-z0-9_]{2,}", d_raw.casefold())))[:40]
        for qw in q_words:
            best = max((fuzzy_ratio(qw, cw) for cw in cand_pool), default=0.0)
            best_sum += best if best >= 0.65 else 0.0
        fuzzy_scores.append(best_sum / len(q_words))

    # Vector semantic cosine similarity
    embedder = get_embedder()
    q_vec = embedder.embed(q)
    vec_scores = [max(0.0, cosine_similarity(q_vec, embedder.embed(d))) for d in docs_raw]

    r_bm25 = sorted(range(len(records)), key=lambda i: bm25[i], reverse=True)
    r_fuz = sorted(range(len(records)), key=lambda i: fuzzy_scores[i], reverse=True)
    r_vec = sorted(range(len(records)), key=lambda i: vec_scores[i], reverse=True)

    fused = rrf_fuse([
        [i for i in r_bm25 if bm25[i] > 0],
        [i for i in r_fuz if fuzzy_scores[i] > 0.25],
        [i for i in r_vec if vec_scores[i] > 0.12],
    ])

    ranked = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)[:max(1, limit)]
    out: list[dict[str, Any]] = []
    for idx, score in ranked:
        item = dict(records[idx])
        item["score"] = round(score * 30.0 + 0.35 * vec_scores[idx] + 0.25 * fuzzy_scores[idx], 4)
        out.append(item)
    return out


_FILE_CACHE_LOCK = threading.Lock()
_FILE_INDEX_CACHE: dict[str, tuple[float, list[Path]]] = {}


def search_workspace_files(
    query: str,
    root: str | Path | None = None,
    limit: int = 10,
    max_files: int = 2000,
) -> list[dict[str, Any]]:
    """Fast hybrid file search (handles camelCase/snake_case + typos like 'confg mngr')."""
    base = Path(root).expanduser().resolve() if root else Path(__file__).resolve().parent.parent
    if not base.is_dir():
        return []

    cache_key = str(base)
    now = time.monotonic()
    with _FILE_CACHE_LOCK:
        cached = _FILE_INDEX_CACHE.get(cache_key)
        if cached and now < cached[0]:
            files = cached[1]
        else:
            files = []
            for cur, dirs, names in os.walk(base):
                dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith("."))
                for nm in sorted(names):
                    files.append(Path(cur) / nm)
                    if len(files) >= max_files:
                        break
                if len(files) >= max_files:
                    break
            _FILE_INDEX_CACHE[cache_key] = (now + 30.0, files)

    records = []
    for fp in files:
        try:
            rel = str(fp.relative_to(base))
        except Exception:
            rel = str(fp)
        spaced = re.sub(r"[_\-/\\.]+", " ", rel)
        records.append({"path": str(fp), "rel": rel, "text": spaced})

    return hybrid_search_records(query, records, text_key="text", limit=limit)


def rerank_web_results(query: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate and RRF-rerank web search hits by title+snippet relevance."""
    if not results:
        return []
    seen_urls: set[str] = set()
    unique: list[dict[str, Any]] = []
    for r in results:
        u = str(r.get("url") or "").strip().lower().rstrip("/")
        if u and u in seen_urls:
            continue
        if u:
            seen_urls.add(u)
        blob = f"{r.get('title', '')} {r.get('snippet', '')}"
        unique.append({**r, "_blob": blob})
    ranked = hybrid_search_records(query, unique, text_key="_blob", limit=len(unique))
    for item in ranked:
        item.pop("_blob", None)
    return ranked if ranked else results
