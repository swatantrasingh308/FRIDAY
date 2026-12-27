"""
Ask-on-Demand Meeting / Audio Context Tool for F.R.I.D.A.Y. (`audio_assistant`).

Supports:
  - last_question: returns the last detected remote question
  - summarize: summarizes the last 60 seconds of captured playback context
  - suggest_reply: drafts one concise honest reply (no invented dates/claims)
  - status: returns active source badge & capability report
  - stop_all: halts all external capture & clears temporary RAM context

Remote audio is strictly context-only and NEVER calls this or any other tool.
"""

from __future__ import annotations

from core.audio_intelligence import check_app_loopback_capability, get_audio_intelligence


def audio_assistant(parameters=None, response=None, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action", "status") or "status").strip().casefold()
    language = str(params.get("language", "auto") or "auto").strip().casefold()
    eng = get_audio_intelligence()

    if action == "stop_all":
        eng.stop_all()
        return "Stopped all external audio listening and cleared temporary context."

    if action == "last_question":
        q = eng.last_question()
        return f"Last detected question: {q}"

    if action == "summarize":
        import json as _json
        return _json.dumps(eng.summarize_meeting_structured(), indent=2)

    if action == "suggest_reply":
        q = eng.last_question()
        if q.startswith("No question"):
            return q
        sug = eng.generate_reply_for_question(q)
        return f"Suggested reply ({sug.language}): {sug.suggestion} — Reason: {sug.reason}"

    snap = eng.status_snapshot()
    cap = check_app_loopback_capability()
    return (
        f"Audio status: {snap['badge']} | active={snap['active']} | "
        f"questions={snap['question_count']} | segments={snap['segment_count']} | "
        f"selected_app_loopback={cap['process_loopback_available']}."
    )


TOOL = {
    "name": "audio_assistant",
    "description": (
        "Query the active user-authorized live meeting/playback audio context (ask on demand). "
        "Actions: 'last_question' ('what did they just ask?'), 'summarize' ('summarize the last minute'), "
        "'suggest_reply' ('suggest a short reply' / 'iska short answer batao'), "
        "'status', or 'stop_all' ('stop all listening'). Never sends external messages automatically."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["last_question", "summarize", "suggest_reply", "status", "stop_all"],
                "description": "Action to run on the temporary session audio buffer."
            },
            "language": {
                "type": "STRING",
                "description": "Optional reply language hint: auto, en, hi, or hinglish."
            }
        },
        "required": ["action"]
    },
    "handler": audio_assistant,
}
