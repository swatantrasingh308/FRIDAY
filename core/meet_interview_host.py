"""
Autonomous Google Meet Interview Host & Real-Time Participant Interaction Engine (#61, #62, #63).

Manages:
  - Interview schedule & candidate queue persistence in `IntelligenceDB` (`interview_candidates`)
  - Exact queue position & deterministic wait-time estimation (never fabricates slots!)
  - Participant arrival detection & non-duplicating personalized vocal greetings
  - Real-time Google Meet audio + caption + video/screen-share correlation
  - Autonomous answers to candidate queries (queue position, wait time, interviewer/role info,
    screen-share walkthrough questions) dispatched via vocal TTS / Live session + optional Meet chat
  - Structured post-interview summarization (#54)
"""

from __future__ import annotations

import csv
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from core.audio_features import detect_accent, detect_voice_emotion
from storage.database import IntelligenceDB


class MeetInterviewHost:
    """Thread-safe Google Meet Autonomous Interview Host."""

    def __init__(self, db: IntelligenceDB | None = None) -> None:
        self._lock = threading.RLock()
        self.db = db or IntelligenceDB()
        self.active: bool = False
        self.meeting_code: str = ""
        self.auto_greet: bool = True
        self.auto_voice_reply: bool = True
        self.auto_chat_reply: bool = False
        self.default_slot_min: int = 20
        self.host_name: str = "F.R.I.D.A.Y."

        self._screen_context: str = ""
        self._screen_updated_at: float = 0.0
        self._participant_states: dict[str, dict[str, Any]] = {}
        self._greeted_names: set[str] = set()
        self._on_speak: Callable[[str], None] | None = None
        self._on_chat: Callable[[str], dict[str, Any]] | None = None

    def bind_callbacks(
        self,
        *,
        on_speak: Callable[[str], None] | None = None,
        on_chat: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        with self._lock:
            if on_speak is not None:
                self._on_speak = on_speak
            if on_chat is not None:
                self._on_chat = on_chat

    # ── Schedule & Queue Management ─────────────────────────────────────────

    def clear_schedule(self, meeting_code: str = "") -> int:
        code = (meeting_code or self.meeting_code or "").strip()
        with self._lock:
            if code:
                cur = self.db.execute("DELETE FROM interview_candidates WHERE meeting_code = ?", (code,))
            else:
                cur = self.db.execute("DELETE FROM interview_candidates")
            self._greeted_names.clear()
            return int(getattr(cur, "rowcount", 0) or 0)

    def add_candidate(
        self,
        name: str,
        *,
        role: str = "",
        scheduled_time: str = "",
        estimated_duration_min: int | None = None,
        status: str = "waiting",
        notes: str = "",
        meeting_code: str = "",
        queue_order: int | None = None,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            return {"ok": False, "error": "Candidate name is required."}
        code = (meeting_code or self.meeting_code or "").strip()
        dur = max(5, int(estimated_duration_min or self.default_slot_min))
        with self._lock:
            if queue_order is None:
                row = self.db.query_one(
                    "SELECT COALESCE(MAX(queue_order), 0) AS m FROM interview_candidates WHERE meeting_code = ?",
                    (code,),
                )
                queue_order = int((row or {}).get("m", 0)) + 1
            cid = uuid.uuid4().hex[:10]
            now = time.time()
            self.db.execute(
                "INSERT INTO interview_candidates("
                "candidate_id, meeting_code, name, role, scheduled_time, status, queue_order, "
                "estimated_duration_min, notes, joined_at, greeted, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?)",
                (cid, code, clean_name, role.strip(), scheduled_time.strip(), status.strip().lower(),
                 int(queue_order), dur, notes.strip(), now),
            )
            return {"ok": True, "candidate_id": cid, "name": clean_name, "queue_order": queue_order}

    def load_schedule(
        self,
        *,
        records: list[dict[str, Any]] | None = None,
        file_path: str | Path | None = None,
        meeting_code: str = "",
        replace: bool = True,
    ) -> dict[str, Any]:
        code = (meeting_code or self.meeting_code or "").strip()
        loaded: list[dict[str, Any]] = []
        if records is not None:
            loaded = list(records)
        elif file_path is not None:
            p = Path(file_path).expanduser().resolve()
            if not p.is_file():
                return {"ok": False, "error": f"Schedule file not found: {p}"}
            if p.suffix.lower() == ".csv":
                with open(p, "r", encoding="utf-8-sig", newline="") as f:
                    loaded = [dict(r) for r in csv.DictReader(f)]
            else:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    loaded = list(raw.get("candidates") or raw.get("schedule") or [])
                elif isinstance(raw, list):
                    loaded = list(raw)

        if not loaded:
            return {"ok": False, "error": "No candidate rows found in schedule input."}

        with self._lock:
            if replace:
                self.clear_schedule(code)
            added = 0
            for idx, row in enumerate(loaded, 1):
                res = self.add_candidate(
                    name=str(row.get("name") or row.get("candidate") or "").strip(),
                    role=str(row.get("role") or row.get("position") or "").strip(),
                    scheduled_time=str(row.get("scheduled_time") or row.get("time") or row.get("slot") or "").strip(),
                    estimated_duration_min=int(row.get("estimated_duration_min") or row.get("duration_min") or self.default_slot_min),
                    status=str(row.get("status") or "waiting").strip().lower(),
                    notes=str(row.get("notes") or "").strip(),
                    meeting_code=code,
                    queue_order=int(row.get("queue_order") or idx),
                )
                if res.get("ok"):
                    added += 1
            return {"ok": True, "loaded": added, "meeting_code": code}

    def list_candidates(self, meeting_code: str = "") -> list[dict[str, Any]]:
        code = (meeting_code or self.meeting_code or "").strip()
        if code:
            return self.db.query_all(
                "SELECT * FROM interview_candidates WHERE meeting_code = ? ORDER BY queue_order ASC, updated_at ASC",
                (code,),
            )
        return self.db.query_all(
            "SELECT * FROM interview_candidates ORDER BY queue_order ASC, updated_at ASC"
        )

    def queue_status(self, meeting_code: str = "") -> dict[str, Any]:
        rows = self.list_candidates(meeting_code)
        waiting = [r for r in rows if r["status"] == "waiting"]
        in_prog = [r for r in rows if r["status"] == "in_progress"]
        done = [r for r in rows if r["status"] == "completed"]
        active_rem = int(in_prog[0].get("estimated_duration_min", self.default_slot_min) // 2) if in_prog else 0

        enriched_waiting: list[dict[str, Any]] = []
        cum_wait = active_rem
        for pos, r in enumerate(waiting, 1):
            enriched_waiting.append({
                **r,
                "position": pos,
                "estimated_wait_min": cum_wait,
            })
            cum_wait += int(r.get("estimated_duration_min") or self.default_slot_min)

        return {
            "active": self.active,
            "meeting_code": meeting_code or self.meeting_code,
            "total": len(rows),
            "in_progress": in_prog,
            "waiting_count": len(enriched_waiting),
            "completed_count": len(done),
            "waiting": enriched_waiting,
            "next_candidate": enriched_waiting[0] if enriched_waiting else None,
        }

    def candidate_status(self, name_query: str, meeting_code: str = "") -> dict[str, Any]:
        q = str(name_query or "").strip().casefold()
        if not q:
            return {"found": False, "error": "Provide candidate name."}
        snap = self.queue_status(meeting_code)
        for c in snap["in_progress"]:
            if q in c["name"].casefold():
                return {"found": True, "status": "in_progress", "position": 0, "estimated_wait_min": 0, "candidate": c}
        for c in snap["waiting"]:
            if q in c["name"].casefold():
                return {
                    "found": True,
                    "status": "waiting",
                    "position": c["position"],
                    "estimated_wait_min": c["estimated_wait_min"],
                    "candidate": c,
                }
        for c in self.list_candidates(meeting_code):
            if q in c["name"].casefold():
                return {"found": True, "status": c["status"], "position": None, "estimated_wait_min": None, "candidate": c}
        return {"found": False}

    def advance_next_candidate(self, meeting_code: str = "") -> dict[str, Any]:
        code = (meeting_code or self.meeting_code or "").strip()
        with self._lock:
            now = time.time()
            snap = self.queue_status(code)
            for cur in snap["in_progress"]:
                self.db.execute(
                    "UPDATE interview_candidates SET status = 'completed', updated_at = ? WHERE candidate_id = ?",
                    (now, cur["candidate_id"]),
                )
            nxt = snap.get("next_candidate")
            if nxt is None:
                return {"ok": True, "started": None, "message": "No more waiting candidates in queue."}
            self.db.execute(
                "UPDATE interview_candidates SET status = 'in_progress', updated_at = ? WHERE candidate_id = ?",
                (now, nxt["candidate_id"]),
            )
            msg = f"Welcome {nxt['name']} — we are ready to begin your interview" + (f" for {nxt['role']}" if nxt.get("role") else "") + "."
            self._emit_host_response(msg, event_type="advance", speaker=nxt["name"])
            return {"ok": True, "started": nxt, "announcement": msg}

    # ── Host Session Control & Participant Interaction (#61, #62, #63) ──────

    def start_hosting(
        self,
        *,
        meeting_code: str = "",
        auto_greet: bool = True,
        auto_voice_reply: bool = True,
        auto_chat_reply: bool = False,
        default_slot_min: int = 20,
    ) -> dict[str, Any]:
        with self._lock:
            self.active = True
            if meeting_code:
                self.meeting_code = meeting_code.strip()
            self.auto_greet = bool(auto_greet)
            self.auto_voice_reply = bool(auto_voice_reply)
            self.auto_chat_reply = bool(auto_chat_reply)
            self.default_slot_min = max(5, int(default_slot_min))
            return self.queue_status()

    def stop_hosting(self) -> dict[str, Any]:
        with self._lock:
            self.active = False
            return {"ok": True, "active": False}

    def set_screen_share_context(self, context_text: str) -> None:
        with self._lock:
            self._screen_context = str(context_text or "").strip()[:2000]
            self._screen_updated_at = time.monotonic()

    def get_screen_share_context(self) -> str:
        with self._lock:
            if self._screen_context and (time.monotonic() - self._screen_updated_at) < 300.0:
                return self._screen_context
            return ""

    def _emit_host_response(self, text: str, *, event_type: str = "reply", speaker: str = "", query: str = "") -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        try:
            self.db.execute(
                "INSERT INTO interview_events(event_id, meeting_code, speaker, event_type, content, response, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex[:12], self.meeting_code, speaker[:80], event_type, query[:500], clean[:1000], time.time()),
            )
        except Exception:
            pass
        if self.auto_voice_reply and self._on_speak:
            try:
                self._on_speak(clean)
            except Exception:
                pass
        if self.auto_chat_reply and self._on_chat:
            try:
                self._on_chat(clean)
            except Exception:
                pass

    def handle_participant_joined(
        self,
        name: str,
        *,
        video_active: bool = True,
        audio_active: bool = False,
    ) -> dict[str, Any]:
        clean = str(name or "").strip()
        if not clean:
            return {"ok": False, "reason": "empty_name"}
        key = clean.casefold()
        with self._lock:
            self._participant_states[key] = {
                "name": clean,
                "video_active": bool(video_active),
                "audio_active": bool(audio_active),
                "last_seen": time.time(),
            }
            if key in self._greeted_names:
                return {"ok": True, "already_greeted": True, "name": clean}
            self._greeted_names.add(key)

            info = self.candidate_status(clean)
            if info.get("found"):
                cand = info["candidate"]
                try:
                    self.db.execute(
                        "UPDATE interview_candidates SET joined_at = COALESCE(joined_at, ?), greeted = 1, updated_at = ? WHERE candidate_id = ?",
                        (time.time(), time.time(), cand["candidate_id"]),
                    )
                except Exception:
                    pass
                pos = info.get("position")
                wait = info.get("estimated_wait_min")
                role = f" for {cand['role']}" if cand.get("role") else ""
                if info["status"] == "in_progress":
                    greeting = f"Hello {clean}, welcome! Your interview session{role} is active now."
                elif pos is not None and wait is not None:
                    wait_str = "shortly" if wait <= 2 else f"about {wait} minutes"
                    greeting = (
                        f"Hello {clean}, welcome! You are number {pos} in the interview queue{role}. "
                        f"Your estimated wait time is {wait_str}."
                    )
                else:
                    greeting = f"Hello {clean}, welcome to the interview meeting{role}."
            else:
                greeting = (
                    f"Hello {clean}, welcome! I'm {self.host_name}, the virtual interview host. "
                    "Please let me know your name or role if you'd like me to check your schedule slot."
                )

            if self.active and self.auto_greet:
                self._emit_host_response(greeting, event_type="greeting", speaker=clean)
            return {"ok": True, "greeted": True, "name": clean, "greeting": greeting, "schedule_match": info.get("found", False)}

    def ingest_meet_dom_state(self, dom_state: dict[str, Any]) -> dict[str, Any]:
        """Process live participant, video, screen-share, and caption telemetry from Chrome MV3."""
        if not isinstance(dom_state, dict):
            return {"ok": False}
        joined: list[dict[str, Any]] = []
        with self._lock:
            if dom_state.get("meeting_code") and not self.meeting_code:
                self.meeting_code = str(dom_state["meeting_code"])
            if dom_state.get("screen_share_summary"):
                self.set_screen_share_context(str(dom_state["screen_share_summary"]))

            for p in (dom_state.get("participants") or []):
                if isinstance(p, dict):
                    pname = str(p.get("name") or "").strip()
                    vid = bool(p.get("video", True))
                    aud = bool(p.get("audio", False))
                else:
                    pname = str(p or "").strip()
                    vid, aud = True, False
                if pname and pname.casefold() not in self._greeted_names:
                    joined.append(self.handle_participant_joined(pname, video_active=vid, audio_active=aud))
        return {"ok": True, "new_greetings": joined}

    def handle_participant_utterance(
        self,
        text: str,
        *,
        speaker: str = "",
        audio_pcm: bytes | None = None,
    ) -> dict[str, Any]:
        """Analyze live spoken candidate question (+ accent/emotion & screen share) and build host reply."""
        q = str(text or "").strip()
        if not q:
            return {"ok": False, "answered": False}
        low = q.casefold()
        accent = detect_accent(q, pcm=audio_pcm)
        emotion = detect_voice_emotion(pcm=audio_pcm, text=q)
        snap = self.queue_status()
        screen_ctx = self.get_screen_share_context()

        reply = ""
        # 1. Screen-sharing visual/code/slide query (#62)
        if re.search(r"\b(see my screen|screen|slide|chart|diagram|code|showing|shared|visible)\b", low):
            if screen_ctx:
                reply = f"Yes, I can see what you're sharing right now: {screen_ctx[:260]}"
            else:
                reply = "Screen sharing context has not been captured yet — please ensure your screen/tab is shared cleanly."

        # 2. Candidate waiting time / list position / turn status (#63)
        elif re.search(r"\b(wait|waiting|how long|my turn|position|queue|list|when|next|status)\b", low):
            target_info = self.candidate_status(speaker) if speaker else {"found": False}
            if not target_info.get("found"):
                for r in self.list_candidates():
                    if r["name"].casefold() in low:
                        target_info = self.candidate_status(r["name"])
                        break
            if snap["total"] == 0:
                reply = "The interview schedule has not been loaded yet, so I cannot confirm exact queue times."
            elif target_info.get("found"):
                cand = target_info["candidate"]
                if target_info["status"] == "in_progress":
                    reply = f"{cand['name']}, you are currently in the active interview slot."
                elif target_info.get("position") is not None:
                    w = int(target_info["estimated_wait_min"] or 0)
                    wait_txt = "about to begin shortly" if w <= 2 else f"approximately {w} minutes"
                    reply = f"{cand['name']}, you are number {target_info['position']} in the waiting list; estimated wait is {wait_txt}."
                else:
                    reply = f"{cand['name']} is marked as '{target_info['status']}'."
            else:
                nxt = snap.get("next_candidate")
                nxt_txt = f" Next up is {nxt['name']}." if nxt else ""
                reply = f"There are currently {snap['waiting_count']} candidates waiting in the queue.{nxt_txt}"

        # 3. Greeting / intro queries
        elif re.search(r"\b(hello|hi|good morning|good afternoon|good evening|vanakkam|namaste|who are you)\b", low):
            reply = (
                f"Hello{' ' + speaker if speaker else ''}! I'm {self.host_name}, hosting the Google Meet interview lobby. "
                + (f"There are {snap['waiting_count']} candidates queued right now." if snap["total"] else "Let me know how I can help while you wait.")
            )

        # 4. General candidate FAQ grounded cleanly
        elif re.search(r"\b(duration|how long is the interview|minutes|schedule|role|camera|mic)\b", low):
            reply = (
                f"Standard interview slots are scheduled for about {self.default_slot_min} minutes each. "
                + (f"Right now {snap['waiting_count']} candidate(s) are waiting ahead." if snap["total"] else "")
            )
        else:
            # Grounded fallback — never invent unverified dates or decisions
            if emotion.get("emotion") in ("stressed", "frustrated"):
                reply = (
                    "Thank you for your patience. The interviewer will be with you as soon as the current conversation wraps up; "
                    + (f"there are {snap['waiting_count']} candidate(s) waiting in the queue." if snap["total"] else "please hang tight.")
                )
            elif screen_ctx:
                reply = f"Noted regarding what's currently shared on screen ({screen_ctx[:140]}). Could you clarify your specific question?"
            else:
                reply = "I heard you clearly. Let me check with the interviewer or share your queue status if you'd like."

        if self.active:
            self._emit_host_response(reply, event_type="qa", speaker=speaker, query=q)

        return {
            "ok": True,
            "answered": True,
            "speaker": speaker,
            "accent": accent.get("accent"),
            "emotion": emotion.get("emotion"),
            "reply": reply,
        }

    def summarize_session(self) -> dict[str, Any]:
        """Structured post-interview/meeting summary (#54, #63)."""
        events = self.db.query_all(
            "SELECT speaker, event_type, content, response, created_at FROM interview_events "
            "WHERE meeting_code = ? ORDER BY created_at ASC LIMIT 80",
            (self.meeting_code,),
        ) if self.meeting_code else self.db.query_all(
            "SELECT speaker, event_type, content, response, created_at FROM interview_events ORDER BY created_at ASC LIMIT 80"
        )
        snap = self.queue_status()
        qa_pairs = [e for e in events if e["event_type"] == "qa"]
        md_lines = [
            f"# Google Meet Interview Host Summary ({self.meeting_code or 'Session'})",
            f"- Completed: {snap['completed_count']} | Waiting: {snap['waiting_count']} | In Progress: {len(snap['in_progress'])}",
            f"- Greetings sent: {len(self._greeted_names)} | Q&A handled: {len(qa_pairs)}",
        ]
        if qa_pairs:
            md_lines.append("\n## Key Participant Questions")
            for item in qa_pairs[-8:]:
                who = item.get("speaker") or "Participant"
                md_lines.append(f"- **{who}**: {item.get('content', '')} -> {item.get('response', '')}")
        return {
            "meeting_code": self.meeting_code,
            "queue": snap,
            "event_count": len(events),
            "qa_count": len(qa_pairs),
            "markdown": "\n".join(md_lines),
        }


_HOST: MeetInterviewHost | None = None
_HOST_LOCK = threading.Lock()


def get_meet_interview_host() -> MeetInterviewHost:
    global _HOST
    with _HOST_LOCK:
        if _HOST is None:
            _HOST = MeetInterviewHost()
        return _HOST
