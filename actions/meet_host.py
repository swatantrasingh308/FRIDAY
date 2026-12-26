"""
Google Meet Autonomous Interview Host & Live Screen/Audio Interaction Tool (`meet_host`, #61-#63).
"""

from __future__ import annotations

import json
from core.meet_interview_host import get_meet_interview_host


def meet_host(parameters: dict | None = None, speak=None, player=None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "status") or "status").strip().lower()
    host = get_meet_interview_host()

    if speak is not None:
        host.bind_callbacks(on_speak=speak)

    def _chat_sender(msg: str) -> dict:
        from core.chrome_bridge import get_chrome_bridge
        return get_chrome_bridge().send_command("meet_send_chat", query=msg)

    host.bind_callbacks(on_chat=_chat_sender)

    if action == "load_schedule":
        recs = params.get("candidates")
        if isinstance(recs, str):
            try:
                recs = json.loads(recs)
            except Exception as e:
                return f"Invalid candidates JSON: {e}"
        res = host.load_schedule(
            records=recs if isinstance(recs, list) else None,
            file_path=params.get("file_path"),
            meeting_code=str(params.get("meeting_code", "")),
            replace=bool(params.get("replace", True)),
        )
        return json.dumps(res, indent=2)

    if action == "add_candidate":
        res = host.add_candidate(
            name=str(params.get("name", "") or params.get("candidate", "")),
            role=str(params.get("role", "")),
            scheduled_time=str(params.get("scheduled_time", "")),
            estimated_duration_min=int(params.get("duration_min", 20)) if params.get("duration_min") else None,
            notes=str(params.get("notes", "")),
            meeting_code=str(params.get("meeting_code", "")),
        )
        return json.dumps(res, indent=2)

    if action == "start_host":
        snap = host.start_hosting(
            meeting_code=str(params.get("meeting_code", "")),
            auto_greet=bool(params.get("auto_greet", True)),
            auto_voice_reply=bool(params.get("auto_voice_reply", True)),
            auto_chat_reply=bool(params.get("auto_chat_reply", False)),
            default_slot_min=int(params.get("duration_min", 20)),
        )
        try:
            from core.chrome_bridge import get_chrome_bridge
            get_chrome_bridge().send_command("meet_set_host_mode", query="arm")
        except Exception:
            pass
        return json.dumps(snap, indent=2)

    if action == "stop_host":
        res = host.stop_hosting()
        try:
            from core.chrome_bridge import get_chrome_bridge
            get_chrome_bridge().send_command("meet_set_host_mode", query="disarm")
        except Exception:
            pass
        return json.dumps(res, indent=2)

    if action in ("status", "queue_status"):
        return json.dumps(host.queue_status(str(params.get("meeting_code", ""))), indent=2)

    if action == "candidate_status":
        return json.dumps(host.candidate_status(str(params.get("name", "") or params.get("candidate", ""))), indent=2)

    if action == "greet":
        res = host.handle_participant_joined(
            str(params.get("name", "") or params.get("candidate", "")),
            video_active=bool(params.get("video_active", True)),
            audio_active=bool(params.get("audio_active", False)),
        )
        return json.dumps(res, indent=2)

    if action == "next_candidate":
        return json.dumps(host.advance_next_candidate(str(params.get("meeting_code", ""))), indent=2)

    if action == "answer_question":
        res = host.handle_participant_utterance(
            str(params.get("question", "") or params.get("text", "")),
            speaker=str(params.get("speaker", "") or params.get("name", "")),
        )
        return json.dumps(res, indent=2)

    if action in ("screen_interaction", "update_screen_context"):
        ctx = str(params.get("screen_context", "") or params.get("text", "")).strip()
        if ctx:
            host.set_screen_share_context(ctx)
        if params.get("question"):
            res = host.handle_participant_utterance(
                str(params["question"]),
                speaker=str(params.get("speaker", "")),
            )
            return json.dumps(res, indent=2)
        return json.dumps({"ok": True, "screen_context": host.get_screen_share_context()}, indent=2)

    if action == "summarize":
        return json.dumps(host.summarize_session(), indent=2)

    if action in ("send_meet_chat", "set_meet_mic", "admit_waiting", "join_meeting"):
        from core.chrome_bridge import get_chrome_bridge
        cmd_map = {
            "send_meet_chat": "meet_send_chat",
            "set_meet_mic": "meet_set_mic",
            "admit_waiting": "meet_admit_waiting",
            "join_meeting": "meet_click_join",
        }
        q = str(params.get("text", "") or params.get("name", "") or params.get("state", "") or "")
        return json.dumps(get_chrome_bridge().send_command(cmd_map[action], query=q), indent=2)

    return "Unknown action for meet_host."


TOOL = {
    "name": "meet_host",
    "description": (
        "Autonomous Google Meet Interview Host: manage interview schedules & waiting queues, greet joining candidates, "
        "answer live audio/screen-sharing questions with queue positions/wait times, control Meet host actions, and summarize meetings."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": [
                    "load_schedule", "add_candidate", "start_host", "stop_host",
                    "queue_status", "candidate_status", "greet", "next_candidate",
                    "answer_question", "screen_interaction", "summarize",
                    "send_meet_chat", "set_meet_mic", "admit_waiting", "join_meeting",
                ],
            },
            "meeting_code": {"type": "STRING"},
            "file_path": {"type": "STRING", "description": "CSV or JSON interview schedule file"},
            "candidates": {"type": "STRING", "description": "JSON array of candidate objects"},
            "name": {"type": "STRING", "description": "Candidate name"},
            "role": {"type": "STRING"},
            "scheduled_time": {"type": "STRING"},
            "duration_min": {"type": "INTEGER"},
            "notes": {"type": "STRING"},
            "question": {"type": "STRING"},
            "speaker": {"type": "STRING"},
            "screen_context": {"type": "STRING"},
            "text": {"type": "STRING"},
            "auto_greet": {"type": "BOOLEAN"},
            "auto_voice_reply": {"type": "BOOLEAN"},
            "auto_chat_reply": {"type": "BOOLEAN"},
        },
        "required": ["action"],
    },
    "handler": meet_host,
}
