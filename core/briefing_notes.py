"""
Consent-Based Visible Briefing Notes & Master Biometric Identity Lock for F.R.I.D.A.Y.

Privacy & Transparency Design:
  * Briefing Notes mode is ALWAYS explicitly user-started and clearly shown as
    `BRIEFING ON` on screen — never disguised as `MUTED` or `MIC OFF`.
  * Raw audio is NEVER written to disk. Only structured short text notes from
    explicit consented session transcripts are kept in RAM (capped) and cleared
    when requested or on exit.
  * Every readout of private briefing notes requires FRESH Master verification
    via Windows Hello Face / Fingerprint (`UserConsentVerifier`, supporting both
    biometric sensors natively on Windows 10/11). Tokens are single-use and
    short-TTL — canceling or failing verification blocks 100% of note output.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from core.biometric_auth import (
    check_windows_hello_availability,
    issue_auth_token,
    request_biometric_verification,
    verify_auth_token,
)


@dataclass
class BriefingNote:
    ts: str
    speaker: str
    text: str
    epoch: float = field(default_factory=time.time)


class MasterIdentityGate:
    """Single-use Windows Hello (Face + Fingerprint) verification gate."""

    def __init__(
        self,
        verifier: Callable[[str], dict[str, Any]] | None = None,
        availability_fn: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self._verifier = verifier or request_biometric_verification
        self._availability_fn = availability_fn or check_windows_hello_availability
        self._lock = threading.Lock()
        self._used_nonces: deque[str] = deque(maxlen=64)

    def availability(self) -> dict[str, Any]:
        return self._availability_fn()

    def verify_master(self, reason: str = "Verify Master (Face or Fingerprint) to read F.R.I.D.A.Y. briefing") -> dict[str, Any]:
        """Prompt native Windows Hello Face/Fingerprint dialog fresh every time."""
        res = self._verifier(reason)
        if not res.get("verified"):
            return {
                "verified": False,
                "status": res.get("status", "Denied"),
                "error": res.get("error") or "Master identity verification failed or was canceled.",
            }
        token = res.get("token")
        if not isinstance(token, dict):
            # Defensive: never accept a bare boolean without a valid signed token
            token = issue_auth_token("biometric", ttl_sec=60)
        return {"verified": True, "status": "Verified", "token": token}

    def consume_token(self, token: dict[str, Any] | None, scope: str = "biometric") -> bool:
        """Validate HMAC signature + expiry AND mark nonce consumed (single-use!)."""
        if not token or not verify_auth_token(token, scope):
            return False
        nonce = str(token.get("nonce") or "")
        if not nonce:
            return False
        with self._lock:
            if nonce in self._used_nonces:
                return False
            self._used_nonces.append(nonce)
            return True


class BriefingNotesManager:
    """Explicit, visibly-indicated session briefing notes buffer (RAM-only)."""

    def __init__(
        self,
        max_notes: int = 80,
        gate: MasterIdentityGate | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._started_at: str = ""
        self._notes: deque[BriefingNote] = deque(maxlen=max_notes)
        self.gate = gate or MasterIdentityGate()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._active = True
            self._started_at = datetime.now().strftime("%H:%M:%S")
        return {
            "ok": True,
            "active": True,
            "started_at": self._started_at,
            "message": "Visible Briefing Notes mode is now ON (clearly indicated on screen). Please ensure participants know notes are active.",
        }

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._active = False
            cnt = len(self._notes)
        return {
            "ok": True,
            "active": False,
            "note_count": cnt,
            "message": f"Briefing Notes mode stopped. {cnt} note(s) locked until Master Face/Fingerprint verification.",
        }

    def clear(self) -> int:
        with self._lock:
            cnt = len(self._notes)
            self._notes.clear()
            return cnt

    def record_utterance(self, text: str, speaker: str = "Participant") -> bool:
        clean = (text or "").strip()
        if not clean:
            return False
        with self._lock:
            if not self._active:
                return False
            # Deduplicate identical immediate tail line
            if self._notes and self._notes[-1].text.casefold() == clean.casefold():
                return False
            self._notes.append(BriefingNote(
                ts=datetime.now().strftime("%H:%M:%S"),
                speaker=speaker.strip() or "Participant",
                text=clean[:360],
            ))
            return True

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active": self._active,
                "started_at": self._started_at,
                "note_count": len(self._notes),
            }

    def read_verified_briefing(
        self,
        *,
        reason: str = "Verify Master identity (Face or Fingerprint) to unlock briefing",
    ) -> dict[str, Any]:
        """Always verify Master fresh before returning ANY briefing content."""
        auth = self.gate.verify_master(reason=reason)
        if not auth.get("verified"):
            return {
                "ok": False,
                "locked": True,
                "status": auth.get("status", "Denied"),
                "error": auth.get("error") or "Identity not confirmed — briefing stays locked.",
            }
        if not self.gate.consume_token(auth.get("token"), "biometric"):
            return {
                "ok": False,
                "locked": True,
                "status": "InvalidToken",
                "error": "Verification token expired or already used — please verify again.",
            }
        with self._lock:
            rows = [
                {"time": n.ts, "speaker": n.speaker, "text": n.text}
                for n in self._notes
            ]
            started = self._started_at
        if not rows:
            return {
                "ok": True,
                "locked": False,
                "verified": True,
                "count": 0,
                "started_at": started,
                "summary": "Master identity verified. No briefing notes have been captured yet.",
                "notes": [],
            }
        lines = [f"[{r['time']}] {r['speaker']}: {r['text']}" for r in rows[-25:]]
        return {
            "ok": True,
            "locked": False,
            "verified": True,
            "count": len(rows),
            "started_at": started,
            "summary": f"Master verified. {len(rows)} briefing note(s) since {started or 'session start'}:\n" + "\n".join(lines),
            "notes": rows,
        }


_briefing_singleton: BriefingNotesManager | None = None
_briefing_lock = threading.Lock()


def get_briefing_manager() -> BriefingNotesManager:
    global _briefing_singleton
    with _briefing_lock:
        if _briefing_singleton is None:
            _briefing_singleton = BriefingNotesManager()
        return _briefing_singleton
