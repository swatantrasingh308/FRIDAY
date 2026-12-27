"""
Offline Capability Engine for F.R.I.D.A.Y..

Ensures F.R.I.D.A.Y. stays helpful even with zero internet or exhausted cloud quota:
- Fast network connectivity probe with short TTL cache
- Local LLM generation fallback via `core.llm_client` (Ollama / LM Studio / Jan)
- Deterministic extractive text summarizer (BM25/TF sentence scoring)
- Local offline intent & command router for typed commands when Live API is down
"""

from __future__ import annotations

import re
import socket
import threading
import time
from typing import Any

from core.local_nlp import tokenize


_NET_LOCK = threading.Lock()
_NET_CACHE: tuple[float, bool] = (0.0, True)


def is_online(timeout: float = 1.2, force: bool = False) -> bool:
    global _NET_CACHE
    now = time.monotonic()
    with _NET_LOCK:
        if not force and now < _NET_CACHE[0]:
            return _NET_CACHE[1]
    ok = False
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                ok = True
                break
        except OSError:
            continue
    with _NET_LOCK:
        _NET_CACHE = (now + 15.0, ok)
    return ok


def summarize_offline(text: str, max_sentences: int = 4) -> str:
    """Extractive local summary using term-frequency + position weighting."""
    raw = str(text or "").strip()
    if not raw:
        return "Nothing to summarize."
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", raw) if len(s.strip()) >= 18]
    if len(sents) <= max_sentences:
        return " ".join(sents) if sents else raw[:400]

    freq: dict[str, int] = {}
    sent_tokens = [tokenize(s) for s in sents]
    for toks in sent_tokens:
        for t in toks:
            freq[t] = freq.get(t, 0) + 1
    if not freq:
        return " ".join(sents[:max_sentences])

    max_f = max(freq.values())
    scored: list[tuple[float, int, str]] = []
    for idx, (s, toks) in enumerate(zip(sents, sent_tokens)):
        tf_score = sum(freq[t] / max_f for t in toks) / max(1, len(toks) ** 0.5)
        pos_bonus = 0.25 if idx == 0 else (0.12 if idx == len(sents) - 1 else 0.0)
        scored.append((tf_score + pos_bonus, idx, s))

    top = sorted(scored, key=lambda x: x[0], reverse=True)[:max_sentences]
    top.sort(key=lambda x: x[1])
    return "\n".join(f"- {s}" for _sc, _i, s in top)


def offline_generate_text(prompt: str, system: str | None = None) -> str:
    """Attempt local Ollama/OpenAI LLM first; gracefully fall back to deterministic local processing."""
    p = str(prompt or "").strip()
    if not p:
        return ""
    try:
        from core.llm_client import call_llm_text, ensure_ollama_running
        if ensure_ollama_running(timeout=2):
            out = call_llm_text(p, system=system, timeout=30)
            if out and out.strip():
                return out.strip()
    except Exception:
        pass

    low = p.casefold()
    if any(k in low for k in ("summarize", "summary", "tldr", "key points")):
        # Summarize the body after the first colon/newline if present
        body = p.split("\n", 1)[1] if "\n" in p else p
        return summarize_offline(body)
    return ""


def handle_offline_command(text: str, action_registry=None) -> str | None:
    """Direct local execution path when the Gemini Live socket is offline."""
    raw = str(text or "").strip()
    low = raw.casefold()
    if not raw:
        return None

    # 1. System metrics
    if any(k in low for k in ("system status", "cpu", "ram", "gpu", "battery", "disk", "temperature")):
        from actions.system_monitor import get_system_status
        st = get_system_status()
        parts = [f"CPU {st['cpu_percent']}%", f"RAM {st['ram_percent']}% ({st['ram_used_gb']}/{st['ram_total_gb']} GB)"]
        if st.get("gpu_percent") is not None:
            parts.append(f"GPU {st['gpu_percent']}%")
        if st.get("cpu_temp_c") is not None:
            parts.append(f"Temp {st['cpu_temp_c']}°C")
        if st.get("battery_percent") is not None:
            parts.append(f"Battery {st['battery_percent']}%")
        return "Offline System Status: " + " | ".join(parts)

    # 2. Local conversation history & memory recall
    if any(k in low for k in (
        "previous conversation", "last conversation", "earlier conversation",
        "what did we talk", "talked about", "discussed earlier", "conversation history",
        "remind me what we",
    )):
        from core.conversation_archive import format_conversations_for_recall
        return format_conversations_for_recall(raw, limit=4)

    if any(k in low for k in ("what do you remember", "recall", "my memory")):
        from memory.memory_manager import search_memory
        q = re.sub(r"(?i)^(what do you remember about|recall|search memory for)\s*", "", raw).strip()
        return search_memory(q)

    # 3. Local app switching / opening
    if low.startswith(("open ", "launch ", "switch to ")):
        if action_registry and action_registry.has("open_app"):
            app = re.sub(r"(?i)^(open|launch|switch to)\s+", "", raw).strip()
            return action_registry.run("open_app", {"app_name": app, "intent": raw}, {})

    # 4. Local reminders
    if any(k in low for k in ("remind me", "list reminders", "show reminders")):
        if action_registry and action_registry.has("reminder"):
            act = "list" if ("list" in low or "show" in low) else "add"
            return action_registry.run("reminder", {"action": act, "natural_text": raw, "message": raw}, {})

    # 5. Local file search
    if low.startswith(("find file ", "search files ")):
        from core.search_engine import search_workspace_files
        q = re.sub(r"(?i)^(find file|search files)\s+", "", raw).strip()
        hits = search_workspace_files(q)
        if not hits:
            return f"No local files matched '{q}'."
        return "Matching files:\n" + "\n".join(f"- {h['path']} (score={h['score']:.2f})" for h in hits[:8])

    # 6. Local LLM fallback
    llm_out = offline_generate_text(raw)
    if llm_out:
        return llm_out

    return None
