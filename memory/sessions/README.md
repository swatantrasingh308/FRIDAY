# F.R.I.D.A.Y. — Timestamped Session Memory

This folder stores F.R.I.D.A.Y.'s readable session conversation logs inside the project directory.

## File Format
- **Individual sessions:** `session_YYYY-MM-DD_HH-MM-SS_<id>.md`
  - Contains the session date, start/last-updated timestamps, assistant name, language, summary, tools used, and every timestamped turn (`USER` / `F.R.I.D.A.Y.`).
  - Secrets/API keys are automatically redacted before writing.
- **Session index:** `SESSION_INDEX.md`
  - Automatically updated table listing all recorded sessions with date, time, turn count, and summary.

## How F.R.I.D.A.Y. Uses This Folder
Managed by [`memory/session_memory.py`](../session_memory.py) and hooked into [`core/conversation_archive.py`](../../core/conversation_archive.py):
- **Save:** Every turn flushed by `ConversationSessionRecorder` automatically writes/updates the session's timestamped `.md` file and refreshes `SESSION_INDEX.md`.
- **Read:** `read_recent_sessions(limit=5)` and `search_sessions(query)` let F.R.I.D.A.Y. recall past conversations directly from this folder.
- **Privacy:** Private Mode skips recording to disk. Personal `session_*.md` transcripts should remain excluded from public Git commits.
