"""
Code-folder Timestamped Session Memory for F.R.I.D.A.Y.

Saves and reads readable Markdown session conversation logs inside:
    <repo_root>/memory/sessions/session_YYYY-MM-DD_HH-MM-SS_<id>.md
and maintains:
    <repo_root>/memory/sessions/SESSION_INDEX.md

All writes are atomic, thread-safe, and secret-redacted.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

try:
    from core.security import atomic_write_text, redact_secrets
except Exception:  # pragma: no cover - safe standalone fallback
    def redact_secrets(text: str) -> str:
        return str(text or "")

    def atomic_write_text(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)


_LOCK = threading.RLock()


def sessions_dir() -> Path:
    """Return `<repo_root>/memory/sessions`, creating it if needed."""
    d = Path(__file__).resolve().parent / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_stamp(iso_str: str) -> str:
    raw = str(iso_str or "").strip()
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.strftime("%Y-%m-%d_%H-%M-%S")
        except Exception:
            pass
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def format_session_markdown(record: dict) -> str:
    """Render one session record as a clean, timestamped Markdown file."""
    cid = str(record.get("conversation_id") or "session")
    started = str(record.get("started_at") or datetime.now().isoformat(timespec="seconds"))
    updated = str(record.get("updated_at") or started)
    date_lbl = str(record.get("date") or started[:10])
    time_lbl = str(record.get("time") or (started[11:19] if len(started) >= 19 else ""))
    assistant = str(record.get("assistant_name") or "F.R.I.D.A.Y.")
    lang = str(record.get("language") or "English")
    turns = record.get("turns") or []
    tools = record.get("tools_used") or []
    summary = redact_secrets(str(record.get("summary") or "No summary recorded yet."))

    lines = [
        f"# F.R.I.D.A.Y. Session — {date_lbl} {time_lbl}",
        "",
        f"- **Session ID:** `{cid}`",
        f"- **Started:** {started}",
        f"- **Last Updated:** {updated}",
        f"- **Assistant:** {assistant}",
        f"- **Language:** {lang}",
        f"- **Turns:** {record.get('turn_count', len(turns))}",
    ]
    if tools:
        lines.append(f"- **Tools Used:** {', '.join(str(t) for t in tools)}")
    lines.extend([
        "",
        "## Summary",
        summary,
        "",
        "## Conversation Transcript",
    ])
    if not turns:
        lines.append("_No turns recorded._")
    else:
        for t in turns:
            ts = str(t.get("time") or t.get("timestamp") or "").strip()
            spk = str(t.get("speaker") or "note").upper()
            txt = redact_secrets(re.sub(r"\s+", " ", str(t.get("text") or "")).strip())
            if txt:
                lines.append(f"- **[{ts}] {spk}:** {txt}")
    lines.append("")
    return "\n".join(lines)


def save_session_record(record: dict) -> Path:
    """Persist a timestamped session `.md` file inside `memory/sessions/` and refresh the index."""
    with _LOCK:
        d = sessions_dir()
        cid = re.sub(r"[^A-Za-z0-9_\-]", "", str(record.get("conversation_id") or "default"))[:24] or "default"
        stamp = _safe_stamp(str(record.get("started_at") or ""))
        out_path = d / f"session_{stamp}_{cid}.md"
        atomic_write_text(out_path, format_session_markdown(record))
        rebuild_session_index()
        return out_path


def rebuild_session_index() -> Path:
    """Rebuild `memory/sessions/SESSION_INDEX.md` from all saved `session_*.md` files."""
    with _LOCK:
        d = sessions_dir()
        files = sorted(
            (p for p in d.glob("session_*.md") if p.name.upper() != "SESSION_INDEX.MD"),
            reverse=True,
        )
        lines = [
            "# F.R.I.D.A.Y. — Session Memory Index",
            "",
            f"_Last updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_",
            "",
            f"**Total Saved Sessions:** {len(files)}",
            "",
            "| Date & Time | Session File | Turns | Summary |",
            "|---|---|---|---|",
        ]
        for f in files[:200]:
            text = f.read_text(encoding="utf-8", errors="ignore")
            started_m = re.search(r"\*\*Started:\*\*\s*(.+)", text)
            turns_m = re.search(r"\*\*Turns:\*\*\s*(\d+)", text)
            sum_m = re.search(r"## Summary\s*\n+([^\n#]+)", text)
            started = started_m.group(1).strip() if started_m else f.stem
            turns = turns_m.group(1).strip() if turns_m else "0"
            summary = (sum_m.group(1).strip() if sum_m else "").replace("|", "/")[:110]
            lines.append(f"| {started} | [{f.name}]({f.name}) | {turns} | {summary} |")
        lines.append("")
        idx = d / "SESSION_INDEX.md"
        atomic_write_text(idx, "\n".join(lines))
        return idx


def list_sessions(limit: int = 20) -> list[Path]:
    """Return newest saved session Markdown files."""
    d = sessions_dir()
    return sorted(
        (p for p in d.glob("session_*.md") if p.name.upper() != "SESSION_INDEX.MD"),
        reverse=True,
    )[:max(1, limit)]


def read_recent_sessions(limit: int = 5, max_chars: int = 4000) -> list[dict]:
    """Read recent session transcripts from `memory/sessions/`."""
    out: list[dict] = []
    for p in list_sessions(limit=limit):
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
            out.append({
                "file": p.name,
                "path": str(p),
                "content": content[:max_chars],
            })
        except Exception:
            continue
    return out


def search_sessions(query: str, limit: int = 5) -> list[dict]:
    """Simple case-insensitive keyword search across all saved `session_*.md` files."""
    q = str(query or "").strip().lower()
    if not q:
        return read_recent_sessions(limit=limit)
    tokens = [tok for tok in re.findall(r"[a-z0-9\u0900-\u097F]+", q) if len(tok) >= 2]
    scored: list[tuple[int, Path, str]] = []
    for p in sessions_dir().glob("session_*.md"):
        if p.name.upper() == "SESSION_INDEX.MD":
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        low = text.lower()
        score = sum(low.count(tok) for tok in tokens) if tokens else (1 if q in low else 0)
        if score > 0:
            scored.append((score, p, text))
    scored.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    return [
        {"file": p.name, "path": str(p), "score": sc, "content": txt[:2000]}
        for sc, p, txt in scored[:max(1, limit)]
    ]


def build_session_memory_context(limit: int = 3, max_chars: int = 1800) -> str:
    """Compact recap string for system prompt injection from recent sessions."""
    sessions = read_recent_sessions(limit=limit, max_chars=700)
    if not sessions:
        return ""
    parts = ["[RECENT SESSION MEMORY (memory/sessions/)]"]
    for s in sessions:
        sum_m = re.search(r"## Summary\s*\n+([^\n#]+)", s["content"])
        started_m = re.search(r"\*\*Started:\*\*\s*(.+)", s["content"])
        started = started_m.group(1).strip() if started_m else s["file"]
        summary = sum_m.group(1).strip() if sum_m else "Saved conversation."
        parts.append(f"- {started}: {summary}")
    return "\n".join(parts)[:max_chars]
