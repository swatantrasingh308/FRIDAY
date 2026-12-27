"""
Persistent Timestamped Conversation Archive & Auto-Notes Engine for F.R.I.D.A.Y..

Guarantees:
1. Every conversation is written to its own date-and-time-stamped JSON file
   under `%LOCALAPPDATA%\\DIMISI\\F.R.I.D.A.Y.\\conversations\\conversation_YYYY-MM-DD_HH-MM-SS_<id>.json`.
2. Every conversation is automatically saved as structured notes (both in
   `%LOCALAPPDATA%\\DIMISI\\F.R.I.D.A.Y.\\notes\\conversation_note_*.md` and indexed into
   `memory/long_term.json["notes"]`).
3. Previous conversations can be reminded proactively on startup AND searched/
   recalled on demand with exact timestamps and transcript snippets, without
   ever deleting archived files.
4. All writes use crash-safe atomic replacement and secret redaction.
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from core.local_nlp import bm25_scores, phrase_similarity, tokenize
from core.security import (
    atomic_write_json,
    atomic_write_text,
    redact_secrets,
    user_data_dir,
)

_LOCK = threading.RLock()
_MAX_PROMPT_NOTE_KEYS = 25


def conversations_dir() -> Path:
    d = user_data_dir() / "conversations"
    d.mkdir(parents=True, exist_ok=True)
    return d


def notes_dir() -> Path:
    d = user_data_dir() / "notes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _is_private_mode_active() -> bool:
    try:
        from intelligence.engine import AdaptiveIntelligence
        inst = getattr(AdaptiveIntelligence, "_instance", None)
        if inst is not None and getattr(inst, "privacy", None) is not None:
            return bool(inst.privacy.private_mode)
    except Exception:
        pass
    return False


def _clean_text(text: str) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return redact_secrets(s)


def _derive_summary(turns: list[dict], tools_used: list[str]) -> str:
    """Build a concise factual 1-2 sentence summary from recorded turns."""
    user_msgs = [t.get("text", "") for t in turns if t.get("speaker") == "user" and t.get("text")]
    asst_msgs = [t.get("text", "") for t in turns if t.get("speaker") == "assistant" and t.get("text")]
    parts: list[str] = []
    if user_msgs:
        first_u = user_msgs[0][:120]
        if len(user_msgs) == 1:
            parts.append(f"Master asked about: {first_u}.")
        else:
            last_u = user_msgs[-1][:120]
            if last_u == first_u:
                parts.append(f"Master discussed: {first_u}.")
            else:
                parts.append(f"Started with '{first_u}' and later discussed '{last_u}'.")
    elif asst_msgs:
        parts.append(f"Briefing/update shared: {asst_msgs[-1][:140]}.")
    if tools_used:
        parts.append("Tools used: " + ", ".join(tools_used[:5]) + ".")
    return " ".join(parts).strip()[:320]


def _render_markdown_note(record: dict) -> str:
    """Format a conversation record as a readable timestamped Markdown note."""
    lines = [
        f"# Conversation Note — {record.get('date', '')} {record.get('time', '')}",
        "",
        f"- **Conversation ID**: `{record.get('conversation_id', '')}`",
        f"- **Started**: {record.get('started_at', '')}",
        f"- **Last Updated**: {record.get('updated_at', '')}",
        f"- **Assistant**: {record.get('assistant_name', 'F.R.I.D.A.Y.')}",
        f"- **Language**: {record.get('language') or 'English'}",
        f"- **Turns**: {record.get('turn_count', 0)}",
    ]
    tools = record.get("tools_used") or []
    if tools:
        lines.append(f"- **Tools Used**: {', '.join(tools)}")
    lines.extend([
        "",
        "## Summary",
        record.get("summary") or "No summary yet.",
        "",
        "## Notes & Key Exchanges",
    ])
    for t in (record.get("turns") or [])[-30:]:
        ts = t.get("time") or t.get("timestamp", "")
        spk = str(t.get("speaker") or "note").title()
        txt = str(t.get("text") or "").strip()
        if txt:
            lines.append(f"- **[{ts}] {spk}**: {txt}")
    lines.append("")
    return "\n".join(lines)


class ConversationSessionRecorder:
    """Tracks one live conversation and flushes timestamped JSON + notes on every turn."""

    def __init__(
        self,
        *,
        assistant_name: str = "F.R.I.D.A.Y.",
        language: str = "English",
        archive_dir: Path | None = None,
        notes_output_dir: Path | None = None,
        sync_memory_notes: bool = True,
        privacy_check: Callable[[], bool] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self._now_fn = now_fn or datetime.now
        started = self._now_fn()
        self._short_id = uuid.uuid4().hex[:6]
        date_str = started.strftime("%Y-%m-%d")
        time_str = started.strftime("%H-%M-%S")
        self.conversation_id = f"{date_str}_{time_str}_{self._short_id}"
        self._archive_dir = Path(archive_dir) if archive_dir is not None else conversations_dir()
        self._notes_dir = Path(notes_output_dir) if notes_output_dir is not None else notes_dir()
        self._archive_dir.mkdir(parents=True, exist_ok=True)
        self._notes_dir.mkdir(parents=True, exist_ok=True)

        self.json_path = self._archive_dir / f"conversation_{self.conversation_id}.json"
        self.note_path = self._notes_dir / f"conversation_note_{self.conversation_id}.md"
        self.note_key = f"convo_{started.strftime('%Y%m%d_%H%M%S')}_{self._short_id}"

        self._sync_memory_notes = bool(sync_memory_notes)
        self._privacy_check = privacy_check or _is_private_mode_active
        self._lock = threading.RLock()
        self._written = False

        self._record: dict = {
            "schema_version": 1,
            "conversation_id": self.conversation_id,
            "started_at": started.isoformat(timespec="seconds"),
            "updated_at": started.isoformat(timespec="seconds"),
            "date": date_str,
            "time": started.strftime("%H:%M:%S"),
            "assistant_name": str(assistant_name or "F.R.I.D.A.Y.").strip() or "F.R.I.D.A.Y.",
            "language": str(language or "English").strip() or "English",
            "turn_count": 0,
            "turns": [],
            "tools_used": [],
            "note_key": self.note_key,
            "note_file": self.note_path.name,
            "note_text": "",
            "summary": "",
        }

    def set_metadata(self, *, assistant_name: str | None = None, language: str | None = None) -> None:
        with self._lock:
            if assistant_name:
                self._record["assistant_name"] = str(assistant_name).strip()
            if language:
                self._record["language"] = str(language).strip()

    def record_turn(self, speaker: str, text: str, *, source: str = "voice") -> bool:
        """Append one turn (`user`, `assistant`, `system`), flush JSON + notes atomically."""
        cleaned = _clean_text(text)
        if not cleaned:
            return False
        if self._privacy_check():
            return False

        now = self._now_fn()
        spk = str(speaker or "user").strip().lower()
        if spk in ("you", "master", "human"):
            spk = "user"
        elif spk not in ("user", "assistant", "system"):
            spk = "assistant"

        with self._lock:
            turns: list[dict] = self._record["turns"]
            if turns and turns[-1].get("speaker") == spk and turns[-1].get("text") == cleaned:
                return False
            entry = {
                "index": len(turns) + 1,
                "timestamp": now.isoformat(timespec="seconds"),
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"),
                "speaker": spk,
                "text": cleaned[:2000],
                "source": str(source or "voice")[:24],
            }
            turns.append(entry)
            self._record["turn_count"] = len(turns)
            self._record["updated_at"] = now.isoformat(timespec="seconds")
            if not self._record.get("summary") or len(turns) <= 12 or spk == "user":
                self._record["summary"] = _derive_summary(turns, self._record["tools_used"])
            self._flush_locked()
        return True

    def record_tool_use(self, tool_name: str) -> None:
        name = str(tool_name or "").strip()
        if not name or self._privacy_check():
            return
        with self._lock:
            tools: list[str] = self._record["tools_used"]
            if name not in tools:
                tools.append(name)
            self._record["updated_at"] = self._now_fn().isoformat(timespec="seconds")
            if self._record["turns"]:
                self._record["summary"] = _derive_summary(self._record["turns"], tools)
                self._flush_locked()

    def set_summary(self, summary: str, *, language: str = "") -> None:
        cleaned = _clean_text(summary)[:360]
        if not cleaned or self._privacy_check():
            return
        with self._lock:
            self._record["summary"] = cleaned
            if language:
                self._record["language"] = str(language).strip()
            self._record["updated_at"] = self._now_fn().isoformat(timespec="seconds")
            if self._record["turns"]:
                self._flush_locked()

    def _flush_locked(self) -> None:
        md_note = _render_markdown_note(self._record)
        self._record["note_text"] = md_note
        with _LOCK:
            atomic_write_json(self.json_path, self._record, indent=2)
            atomic_write_text(self.note_path, md_note)
            try:
                from memory.session_memory import save_session_record
                save_session_record(self._record)
            except Exception:
                pass
            self._written = True
            if self._sync_memory_notes:
                self._sync_long_term_note_locked()

    def _sync_long_term_note_locked(self) -> None:
        try:
            from memory.memory_manager import _write_memory_atomic, load_memory, update_memory
            summary = self._record.get("summary") or _derive_summary(
                self._record.get("turns") or [], self._record.get("tools_used") or []
            )
            stamp = f"{self._record.get('date', '')} {self._record.get('time', '')}".strip()
            turns_n = int(self._record.get("turn_count") or 0)
            note_val = f"[{stamp} | {turns_n} turns] {summary}"[:320]
            update_memory({"notes": {self.note_key: {"value": note_val}}})

            # Trim older auto-generated `convo_*` keys in long_term.json so the prompt stays fast,
            # while the full JSON & Markdown archives on disk remain intact permanently.
            mem = load_memory()
            notes = mem.get("notes", {})
            if isinstance(notes, dict):
                convo_keys = sorted(k for k in notes if str(k).startswith("convo_"))
                if len(convo_keys) > _MAX_PROMPT_NOTE_KEYS:
                    for old_k in convo_keys[:-_MAX_PROMPT_NOTE_KEYS]:
                        notes.pop(old_k, None)
                    mem["notes"] = notes
                    _write_memory_atomic(mem)
        except Exception:
            pass

    @property
    def has_turns(self) -> bool:
        with self._lock:
            return bool(self._record.get("turns"))

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._record))


# ── Query / Recall / Reminder Helpers ────────────────────────────────────────

def _read_conversation_file(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("conversation_id"):
            data["_file_path"] = str(path)
            return data
    except Exception:
        pass
    return None


def list_conversations(
    limit: int = 10,
    *,
    date_filter: str = "",
    exclude_conversation_id: str = "",
    archive_dir: Path | None = None,
) -> list[dict]:
    """Return archived conversations sorted newest-first without modifying files."""
    root = Path(archive_dir) if archive_dir is not None else conversations_dir()
    if not root.is_dir():
        return []
    files = sorted(root.glob("conversation_*.json"), key=lambda p: p.name, reverse=True)
    df = _resolve_date_filter(date_filter)
    out: list[dict] = []
    for f in files:
        rec = _read_conversation_file(f)
        if not rec:
            continue
        if exclude_conversation_id and rec.get("conversation_id") == exclude_conversation_id:
            continue
        if not rec.get("turns"):
            continue
        if df and rec.get("date") != df:
            continue
        out.append(rec)
        if len(out) >= max(1, int(limit)):
            break
    out.sort(key=lambda r: (r.get("started_at") or "", r.get("conversation_id") or ""), reverse=True)
    return out[: max(1, int(limit))]


def _resolve_date_filter(date_filter: str, now: datetime | None = None) -> str:
    raw = str(date_filter or "").strip().casefold()
    if not raw:
        return ""
    ref = now or datetime.now()
    if raw in ("today", "earlier today"):
        return ref.strftime("%Y-%m-%d")
    if raw == "yesterday":
        return (ref - timedelta(days=1)).strftime("%Y-%m-%d")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    return ""


def search_conversations(
    query: str = "",
    *,
    limit: int = 5,
    date_filter: str = "",
    exclude_conversation_id: str = "",
    archive_dir: Path | None = None,
) -> list[dict]:
    """Search timestamped conversation JSON files by keyword, topic, or date."""
    root = Path(archive_dir) if archive_dir is not None else conversations_dir()
    if not root.is_dir():
        return []

    q = str(query or "").strip()
    inferred_df = _resolve_date_filter(date_filter)
    if not inferred_df:
        q_low = q.casefold()
        if "yesterday" in q_low:
            inferred_df = _resolve_date_filter("yesterday")
        elif "today" in q_low:
            inferred_df = _resolve_date_filter("today")
        else:
            m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", q)
            if m:
                inferred_df = m.group(1)

    all_recs = list_conversations(
        limit=200,
        date_filter=inferred_df,
        exclude_conversation_id=exclude_conversation_id,
        archive_dir=root,
    )
    if not all_recs:
        return []

    # Clean meta words so natural phrasing ("remind me our last conversation yesterday") still returns latest hits cleanly
    stop_meta = {"remind", "previous", "last", "earlier", "conversation", "talked", "discussed", "chat", "history", "about", "today", "yesterday"}
    words = [w for w in tokenize(q) if w not in stop_meta]
    if not words:
        return all_recs[: max(1, int(limit))]

    docs: list[list[str]] = []
    texts: list[str] = []
    for rec in all_recs:
        turn_txt = " ".join(str(t.get("text") or "") for t in (rec.get("turns") or [])[-30:])
        blob = f"{rec.get('date', '')} {rec.get('time', '')} {rec.get('summary', '')} {' '.join(rec.get('tools_used') or [])} {turn_txt}"
        texts.append(blob)
        docs.append(tokenize(blob))

    scores = bm25_scores(words, docs)
    scored: list[tuple[float, int, dict]] = []
    clean_q = " ".join(words)
    for idx, (rec, base) in enumerate(zip(all_recs, scores)):
        sim = phrase_similarity(clean_q, str(rec.get("summary") or "") + " " + texts[idx][:400])
        total = base + 2.0 * sim
        if total > 0:
            # Find up to 3 most relevant turns for concrete grounding
            matches: list[dict] = []
            for t in rec.get("turns") or []:
                tt = str(t.get("text") or "")
                low_tt = tt.casefold()
                if any(w in low_tt for w in words):
                    matches.append(t)
                    if len(matches) >= 3:
                        break
            rec_copy = dict(rec)
            rec_copy["matching_turns"] = matches
            scored.append((total, -idx, rec_copy))

    if not scored:
        return all_recs[: min(3, max(1, int(limit)))]

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [r for _s, _neg_i, r in scored[: max(1, int(limit))]]


def format_conversations_for_recall(
    query: str = "",
    *,
    limit: int = 4,
    date_filter: str = "",
    exclude_conversation_id: str = "",
    archive_dir: Path | None = None,
) -> str:
    """Human/LLM-readable summary of matching saved conversations with exact timestamps."""
    hits = search_conversations(
        query=query,
        limit=limit,
        date_filter=date_filter,
        exclude_conversation_id=exclude_conversation_id,
        archive_dir=archive_dir,
    )
    if not hits:
        return "No saved previous conversations found yet."

    lines = [f"Saved conversations ({len(hits)} match{'es' if len(hits) != 1 else ''}):"]
    for i, rec in enumerate(hits, 1):
        date_s = rec.get("date", "unknown date")
        time_s = rec.get("time", "")
        summary = rec.get("summary") or "(no summary)"
        cnt = rec.get("turn_count", len(rec.get("turns") or []))
        fname = Path(str(rec.get("_file_path") or f"conversation_{rec.get('conversation_id')}.json")).name
        lines.append(f"{i}. [{date_s} at {time_s} | {cnt} turns | file: {fname}] {summary}")
        snippets = rec.get("matching_turns") or (rec.get("turns") or [])[-3:]
        for t in snippets[:3]:
            lines.append(
                f"   - [{t.get('time', '')}] {str(t.get('speaker', '')).title()}: {str(t.get('text', ''))[:160]}"
            )
    return "\n".join(lines)


def get_latest_previous_conversation(
    *,
    exclude_conversation_id: str = "",
    archive_dir: Path | None = None,
    only_unreminded: bool = False,
) -> dict | None:
    """Return the most recent saved conversation (optionally skipping already reminded ones)."""
    recs = list_conversations(
        limit=10,
        exclude_conversation_id=exclude_conversation_id,
        archive_dir=archive_dir,
    )
    for rec in recs:
        if only_unreminded and rec.get("reminded_at"):
            continue
        return rec
    return None


def mark_conversation_reminded(
    conversation_id: str,
    *,
    archive_dir: Path | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> bool:
    """Record `reminded_at` timestamp inside the archived JSON without deleting the file."""
    cid = str(conversation_id or "").strip()
    if not cid:
        return False
    root = Path(archive_dir) if archive_dir is not None else conversations_dir()
    path = root / f"conversation_{cid}.json"
    if not path.is_file():
        return False
    with _LOCK:
        rec = _read_conversation_file(path)
        if not rec:
            return False
        rec.pop("_file_path", None)
        rec["reminded_at"] = (now_fn or datetime.now)().isoformat(timespec="seconds")
        atomic_write_json(path, rec, indent=2)
    return True


def format_recent_conversations_context(
    max_items: int = 3,
    *,
    exclude_conversation_id: str = "",
    archive_dir: Path | None = None,
) -> str:
    """Compact system prompt snippet listing the most recent saved conversations."""
    recs = list_conversations(
        limit=max_items,
        exclude_conversation_id=exclude_conversation_id,
        archive_dir=archive_dir,
    )
    if not recs:
        return ""
    lines = [
        "[PREVIOUS CONVERSATIONS ARCHIVE — every conversation is saved with date & time stamps; "
        "call recall_conversations when the Master asks to be reminded of earlier chats]"
    ]
    for r in recs:
        lines.append(
            f"  • [{r.get('date', '')} {r.get('time', '')}] ({r.get('turn_count', 0)} turns): "
            f"{str(r.get('summary') or '')[:180]}"
        )
    return "\n".join(lines) + "\n"


_SCRIPT_RANGES: list[tuple[str, re.Pattern[str]]] = [
    ("Tamil", re.compile(r"[\u0B80-\u0BFF]")),
    ("Hindi", re.compile(r"[\u0900-\u097F]")),
    ("Arabic", re.compile(r"[\u0600-\u06FF]")),
    ("Japanese", re.compile(r"[\u3040-\u30FF]")),
    ("Korean", re.compile(r"[\uAC00-\uD7AF]")),
]


def detect_text_language(text: str) -> str:
    """Detect script-level language cleanly from a single utterance."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    for lang, pat in _SCRIPT_RANGES:
        if pat.search(raw):
            return lang
    if re.search(r"[A-Za-z]", raw):
        return "English"
    return ""


def resolve_preferred_language(
    memory: dict | None = None,
    *,
    archive_dir: Path | None = None,
    default: str = "English",
) -> str:
    """Determine the user's true preferred language from config + conversation history.

    Prevents stale or accidentally saved languages (such as an erroneous 'Tamil'
    identity tag) from hijacking greetings when user turns in archived history
    show another language.
    """
    try:
        from memory.config_manager import get_preferred_language
        explicit = get_preferred_language()
        if explicit:
            return explicit
    except Exception:
        pass

    counts: dict[str, int] = {}
    recent_user_langs: list[str] = []
    try:
        recs = list_conversations(limit=10, archive_dir=archive_dir)
        for rec in recs:
            for turn in (rec.get("turns") or []):
                if str(turn.get("speaker") or "").lower() != "user":
                    continue
                lang = detect_text_language(turn.get("text", ""))
                if lang:
                    counts[lang] = counts.get(lang, 0) + 1
                    recent_user_langs.append(lang)
    except Exception:
        pass

    if counts:
        # Favor the dominant language actually used by Master across conversation turns;
        # ignore an isolated stale identity tag unless confirmed by actual turns.
        best_lang = max(counts.items(), key=lambda kv: kv[1])[0]
        if best_lang:
            return best_lang

    # Fallback: wake_language / explicit identity only if not conflicting
    mem = memory or {}
    id_entry = (mem.get("identity") or {}).get("language", {})
    mem_lang = (id_entry.get("value", "") if isinstance(id_entry, dict) else str(id_entry)).strip()
    if mem_lang:
        # Guard against erroneous Tamil default when config wake language is non-Tamil (e.g. en-US)
        if mem_lang.casefold() == "tamil":
            try:
                from memory.config_manager import load_api_keys
                wl = str(((load_api_keys().get("launch_wake") or {}).get("wake_language") or "en-US")).casefold()
                if not wl.startswith("ta"):
                    return default
            except Exception:
                return default
        return mem_lang

    return default
