"""
Core AI & Reasoning Engine for F.R.I.D.A.Y. (Pillar 1).

Reuses existing repo modules without duplicating them:
  - core.gemini (tiered Live -> REST SMART/FAST ladder + timeouts)
  - core.llm_client (optional Ollama / OpenAI-compatible fallback when configured)
  - core.error_guard (circuit breaker awareness & actionable errors)
  - core.local_nlp (nuance, negation, conditionals, complexity cues)
  - core.offline_engine (offline fallback when no cloud/local LLM responds)

Design:
  1. Fast Complexity Router (<1ms local): routes simple commands/Q&A straight
     to Live voice; flags multi-step logic, debugging, comparisons, and long
     document synthesis for `plan -> verify -> execute -> reflect`.
  2. Grounded Tool Result Verification: checks real tool outputs before
     claiming completion, catching errors, locks, pending confirmations, and
     unconfigured adapters honestly.
  3. Non-blocking Async Deep Reasoning Offload: runs heavy SMART-tier analysis
     off the Live voice event loop so audio playback never stalls.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable

from core.local_nlp import analyze_nuance

_DEEP_RE = re.compile(
    r"(?i)\b(compare|versus|\bvs\b|architect(?:ure)?|debug|root\s+cause|trace|refactor|"
    r"step[\s\-]by[\s\-]step|analyze|analyse|synthesiz|multi[\s\-]step|trade[\s\-]?off|"
    r"plan\s+out|design\s+a|review\s+all|benchmark|prove|explain\s+why|optimize|"
    r"tulna|vishleshan|rananiti|samjhao\s+detail|step\s+wise)\b|तुलना|विश्लेषण|रणनीति|कारण"
)
_MULTI_ACTION_RE = re.compile(
    r"(?i)\b(and\s+then|after\s+that|first\s+.+\s+then|both\s+.+\s+and|followed\s+by|uske\s+baad|phir|aur\s+phir)\b|उसके\s+बाद|फिर"
)

_FAIL_MARKERS = (
    "error:", "failed:", "traceback", "exception:", "unavailable",
    "not configured", "not installed", "could not", "cannot ", "denied",
    "refused", "timed out", "circuit breaker",
)
_PENDING_MARKERS = ("[confirmation_pending]", "[briefing_locked]", "requires explicit confirmation")


def assess_complexity(query: str, *, has_attachments: bool = False) -> dict[str, Any]:
    """Classify query complexity locally (<1 ms) into 'fast' or 'deep'."""
    raw = str(query or "").strip()
    if not raw:
        return {"tier": "fast", "score": 0.0, "reasons": [], "needs_plan": False}

    nuance = analyze_nuance(raw)
    score = 0.0
    reasons: list[str] = []

    if len(raw) >= 180:
        score += 0.30
        reasons.append("long_prompt")
    if _DEEP_RE.search(raw):
        score += 0.45
        reasons.append("analytical_intent")
    if _MULTI_ACTION_RE.search(raw):
        score += 0.35
        reasons.append("multi_step_chain")
    if has_attachments:
        score += 0.25
        reasons.append("attachments_present")
    if "conditional" in nuance.get("modifiers", []):
        score += 0.20
        reasons.append("conditional_logic")
    if "comparative" in nuance.get("modifiers", []):
        score += 0.20
        reasons.append("comparative")
    if raw.count("?") >= 2 or raw.count("\n") >= 3:
        score += 0.20
        reasons.append("multi_part")

    score = min(1.0, round(score, 3))
    tier = "deep" if score >= 0.45 else "fast"
    return {
        "tier": tier,
        "score": score,
        "reasons": reasons,
        "needs_plan": tier == "deep",
        "tone_hint": nuance.get("tone_hint", "steady_neutral"),
        "modifiers": nuance.get("modifiers", []),
    }


def verify_tool_result(tool_name: str, raw_result: Any) -> dict[str, Any]:
    """Ground truth check over any tool response before claiming success."""
    if isinstance(raw_result, dict):
        ok_field = raw_result.get("ok")
        status = str(raw_result.get("status", "")).lower()
        err = str(raw_result.get("error", "") or "")
        if ok_field is False or status in ("failed", "error", "blocked", "unavailable", "not_configured"):
            return {
                "tool": tool_name,
                "ok": False,
                "verified": False,
                "pending": False,
                "status": status or "failed",
                "summary": err or str(raw_result.get("detail") or raw_result.get("message") or raw_result)[:240],
                "suggestion": _suggest_recovery(tool_name, err or status),
            }
        if raw_result.get("requires_confirmation") or raw_result.get("locked"):
            return {
                "tool": tool_name,
                "ok": False,
                "verified": False,
                "pending": True,
                "status": "pending_confirmation",
                "summary": str(raw_result.get("error") or raw_result.get("message") or "Awaiting user approval.")[:240],
                "suggestion": "Ask the user to confirm or verify identity before retrying.",
            }
        return {
            "tool": tool_name,
            "ok": True,
            "verified": bool(raw_result.get("verified", True)),
            "pending": False,
            "status": status or "succeeded",
            "summary": str(raw_result.get("detail") or raw_result.get("message") or raw_result.get("summary") or "Completed.")[:240],
            "suggestion": "",
        }

    text = str(raw_result or "").strip()
    low = text.casefold()
    if any(m in low for m in _PENDING_MARKERS):
        return {
            "tool": tool_name,
            "ok": False,
            "verified": False,
            "pending": True,
            "status": "pending_confirmation",
            "summary": text[:240],
            "suggestion": "Wait for user confirmation / biometric verification.",
        }
    # Check JSON strings emitted by tools such as iot_control
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and ("ok" in parsed or "status" in parsed):
                return verify_tool_result(tool_name, parsed)
        except Exception:
            pass

    if not text:
        return {
            "tool": tool_name,
            "ok": False,
            "verified": False,
            "pending": False,
            "status": "empty_result",
            "summary": f"Tool '{tool_name}' returned an empty result.",
            "suggestion": "Retry once or check logs before confirming completion.",
        }

    if any(m in low for m in _FAIL_MARKERS):
        return {
            "tool": tool_name,
            "ok": False,
            "verified": False,
            "pending": False,
            "status": "failed",
            "summary": text[:240],
            "suggestion": _suggest_recovery(tool_name, text),
        }

    return {
        "tool": tool_name,
        "ok": True,
        "verified": True,
        "pending": False,
        "status": "succeeded",
        "summary": text[:240],
        "suggestion": "",
    }


def _suggest_recovery(tool_name: str, error_text: str) -> str:
    low = (error_text or "").casefold()
    if "not configured" in low:
        return f"Configure credentials or settings for '{tool_name}' before retrying."
    if "timed out" in low or "timeout" in low:
        return f"Retry '{tool_name}' with a narrower scope or check network connectivity."
    if "circuit breaker" in low:
        return f"Wait briefly before retrying '{tool_name}', or use an alternate tool."
    if "not installed" in low or "ffmpeg" in low:
        return "Install the missing local dependency reported above, or use a fallback mode."
    return f"Report the exact failure from '{tool_name}' honestly without claiming success."


def build_reasoning_plan(query: str, *, context_summary: str = "", available_tools: list[str] | None = None) -> dict[str, Any]:
    """Build a lightweight structured plan (plan -> verify -> execute -> reflect)."""
    cx = assess_complexity(query, has_attachments=("attached" in context_summary.casefold()))
    steps: list[dict[str, Any]] = []
    q = str(query or "").strip()
    clauses = [c.strip() for c in re.split(r"(?i)\b(?:and\s+then|after\s+that|phir|aur\s+phir)\b|;\s*", q) if c.strip()]
    if len(clauses) <= 1:
        steps.append({"step": 1, "phase": "understand", "goal": q[:180], "verify": "Check grounded data or tool return before answering."})
        if cx["needs_plan"]:
            steps.append({"step": 2, "phase": "execute_and_verify", "goal": "Gather facts / invoke required tools and verify return values.", "verify": "No unverified claims."})
            steps.append({"step": 3, "phase": "reflect", "goal": "Synthesize a concise, clear response matching the user's language.", "verify": "Directly answers all sub-questions."})
    else:
        for i, clause in enumerate(clauses[:6], 1):
            steps.append({"step": i, "phase": "execute_and_verify", "goal": clause[:180], "verify": "Confirm step succeeded before moving on."})
    return {
        "complexity": cx,
        "steps": steps,
        "available_tools_count": len(available_tools or []),
        "created_at": time.time(),
    }


def _default_gemini_call(prompt: str, system: str = "", tier: str = "smart", timeout_ms: int = 30_000) -> str:
    from core import gemini
    full = f"{system}\n\n{prompt}".strip() if system else prompt
    model_tier = gemini.SMART if tier == "smart" else gemini.FAST
    return str(gemini.text(full, tier=model_tier, timeout_ms=timeout_ms) or "").strip()


def _default_local_llm_call(prompt: str, system: str = "", timeout: int = 45) -> str:
    from core.llm_client import call_llm_text
    return str(call_llm_text(prompt, system=system or None, timeout=timeout) or "").strip()


def _default_offline_call(prompt: str) -> str:
    from core.offline_engine import summarize_offline
    return str(summarize_offline(prompt, max_sentences=4) or "").strip()


class ReasoningEngine:
    """Unified provider ladder: Gemini (SMART/FAST) -> Local LLM (Ollama/OpenAI) -> Offline."""

    def __init__(
        self,
        *,
        gemini_fn: Callable[..., str] | None = None,
        local_llm_fn: Callable[..., str] | None = None,
        offline_fn: Callable[[str], str] | None = None,
        enable_local_llm_fallback: bool = False,
    ) -> None:
        self._gemini_fn = gemini_fn or _default_gemini_call
        self._local_llm_fn = local_llm_fn or _default_local_llm_call
        self._offline_fn = offline_fn or _default_offline_call
        # Only hit local HTTP LLM automatically when explicitly enabled/mocked
        self._enable_local_llm = enable_local_llm_fallback or (local_llm_fn is not None)

    def reason(
        self,
        prompt: str,
        *,
        system: str = "",
        tier: str = "smart",
        timeout_ms: int = 30_000,
    ) -> dict[str, Any]:
        """Run synchronous structured reasoning across the fallback ladder."""
        t0 = time.perf_counter()
        errors: list[str] = []

        # 1. Primary: Gemini tiered ladder
        try:
            out = self._gemini_fn(prompt, system=system, tier=tier, timeout_ms=timeout_ms)
            if out and out.strip():
                return {
                    "ok": True,
                    "provider": f"gemini:{tier}",
                    "text": out.strip(),
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "errors": errors,
                }
        except Exception as exc:
            errors.append(f"gemini:{exc}")

        # 2. Secondary: Optional local Ollama / OpenAI-compatible server
        if self._enable_local_llm:
            try:
                out = self._local_llm_fn(prompt, system=system, timeout=max(5, timeout_ms // 1000))
                if out and out.strip():
                    return {
                        "ok": True,
                        "provider": "local_llm",
                        "text": out.strip(),
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        "errors": errors,
                    }
            except Exception as exc:
                errors.append(f"local_llm:{exc}")

        # 3. Deterministic offline extractive fallback (never hangs, always honest)
        try:
            out = self._offline_fn(prompt)
            if out and out.strip():
                return {
                    "ok": True,
                    "provider": "offline_fallback",
                    "text": out.strip(),
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "errors": errors,
                }
        except Exception as exc:
            errors.append(f"offline:{exc}")

        return {
            "ok": False,
            "provider": "none",
            "text": "",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "errors": errors,
        }

    def offload_async(
        self,
        prompt: str,
        on_done: Callable[[dict[str, Any]], None],
        *,
        system: str = "",
        tier: str = "smart",
        timeout_ms: int = 45_000,
    ) -> threading.Thread:
        """Run deep reasoning off the Live audio thread so speech never stalls."""
        def _worker():
            res = self.reason(prompt, system=system, tier=tier, timeout_ms=timeout_ms)
            try:
                on_done(res)
            except Exception:
                pass

        t = threading.Thread(target=_worker, name="friday-deep-reason", daemon=True)
        t.start()
        return t


_SINGLETON: ReasoningEngine | None = None
_LOCK = threading.Lock()


def get_reasoning_engine() -> ReasoningEngine:
    global _SINGLETON
    with _LOCK:
        if _SINGLETON is None:
            _SINGLETON = ReasoningEngine()
        return _SINGLETON
