"""Unit tests for code-folder timestamped session memory (`memory/session_memory.py`)."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import session_memory


class SessionMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="friday_sess_mem_"))

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_save_index_read_search_and_redact(self) -> None:
        rec = {
            "conversation_id": "abc123",
            "started_at": "2026-12-27T17:30:00",
            "updated_at": "2026-12-27T17:31:15",
            "date": "2026-12-27",
            "time": "17:30:00",
            "assistant_name": "F.R.I.D.A.Y.",
            "language": "Hinglish",
            "turn_count": 2,
            "tools_used": ["open_app"],
            "summary": "Opened VS Code and checked project status.",
            "turns": [
                {"time": "17:30:05", "speaker": "user", "text": "Open VS Code please"},
                {"time": "17:30:08", "speaker": "assistant", "text": "Opening VS Code now."},
            ],
        }
        with patch.object(session_memory, "sessions_dir", return_value=self._tmp):
            out = session_memory.save_session_record(rec)
            self.assertTrue(out.is_file())
            self.assertIn("session_2026-12-27_17-30-00_abc123.md", out.name)

            idx = self._tmp / "SESSION_INDEX.md"
            self.assertTrue(idx.is_file())
            self.assertIn(out.name, idx.read_text(encoding="utf-8"))

            recent = session_memory.read_recent_sessions(limit=3)
            self.assertEqual(len(recent), 1)
            self.assertIn("Opening VS Code now.", recent[0]["content"])

            found = session_memory.search_sessions("VS Code")
            self.assertEqual(len(found), 1)

            ctx = session_memory.build_session_memory_context(limit=2)
            self.assertIn("Opened VS Code", ctx)


if __name__ == "__main__":
    unittest.main()
