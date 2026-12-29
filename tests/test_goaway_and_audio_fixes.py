import asyncio
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import FridayLive, _is_degenerate_silence_stub, _parse_go_away_seconds


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)

    async def receive(self):
        for r in self._responses:
            yield r


class TestGoAwayAndAudioFixes(unittest.IsolatedAsyncioTestCase):
    def test_parse_go_away_seconds_variants(self):
        self.assertEqual(_parse_go_away_seconds(SimpleNamespace(time_left="5s")), 5.0)
        self.assertEqual(_parse_go_away_seconds(SimpleNamespace(time_left="1m15s")), 30.0)
        self.assertEqual(_parse_go_away_seconds(SimpleNamespace(time_left="12.5s")), 12.5)
        self.assertEqual(_parse_go_away_seconds(SimpleNamespace(time_left=timedelta(seconds=8))), 8.0)
        self.assertEqual(_parse_go_away_seconds(SimpleNamespace(time_left=SimpleNamespace(seconds=3, nanos=500_000_000))), 3.5)
        self.assertEqual(_parse_go_away_seconds(SimpleNamespace(time_left=None)), 5.0)

    def test_degenerate_silence_stub_detection(self):
        self.assertTrue(_is_degenerate_silence_stub(b"\x00\x00"))
        self.assertTrue(_is_degenerate_silence_stub(b"\x00" * 8))
        self.assertFalse(_is_degenerate_silence_stub(b"\x01\x00"))  # non-zero speech sample
        self.assertFalse(_is_degenerate_silence_stub(b"\x00" * 64))  # real silence frame
        self.assertFalse(_is_degenerate_silence_stub(b""))

    def _make_friday(self, responses):
        f = FridayLive.__new__(FridayLive)
        f.session = _FakeSession(responses)
        f._resume_handle = "handle_v1"
        f._go_away_pending = False
        f._reconnect_event = asyncio.Event()
        f._reconnect_keep = False
        f._reconnect_reason = ""
        f._active_turn_id = 1
        f._interrupted = False
        f._cancelled_turn_id = 0
        f._is_speaking = False
        f._turn_done_event = asyncio.Event()
        f._audio_writer = Mock()
        f._visemes = Mock()
        f._dashboard = None
        f.ui = Mock(mic_mode="active")
        return f

    async def test_idle_go_away_triggers_immediate_clean_reconnect_keeping_handle(self):
        resp = SimpleNamespace(
            session_resumption_update=None,
            go_away=SimpleNamespace(time_left="10s"),
            data=None,
            server_content=None,
            tool_call=None,
        )
        f = self._make_friday([resp])
        await f._receive_audio()
        self.assertTrue(f._reconnect_event.is_set())
        self.assertTrue(f._reconnect_keep)
        self.assertEqual(f._reconnect_reason, "session refresh")
        self.assertEqual(f._resume_handle, "handle_v1")

    async def test_2b_silence_stub_skipped_before_real_audio(self):
        stub = SimpleNamespace(
            session_resumption_update=None,
            go_away=None,
            data=b"\x00\x00",
            server_content=None,
            tool_call=None,
        )
        real_pcm = b"\x12\x00" * 200
        real = SimpleNamespace(
            session_resumption_update=None,
            go_away=None,
            data=real_pcm,
            server_content=None,
            tool_call=None,
        )
        tail_zero = SimpleNamespace(
            session_resumption_update=None,
            go_away=SimpleNamespace(time_left="5s"),
            data=b"\x00\x00",
            server_content=SimpleNamespace(
                interrupted=False,
                output_transcription=None,
                input_transcription=None,
                turn_complete=True,
            ),
            tool_call=None,
        )
        f = self._make_friday([stub, real, tail_zero])
        # Mark turn complete cleanly without needing full main.py helpers beyond defaults
        f._last_out_logged = ""
        f._session_log = []
        f._vision_close_pending = False
        f._intel = None
        await f._receive_audio()
        # Leading 2B stub skipped, real chunk pushed, trailing mid-turn 2B kept!
        calls = f._audio_writer.push_pcm.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args[0], real_pcm)
        self.assertEqual(calls[1].args[0], b"\x00\x00")
        self.assertTrue(f._reconnect_event.is_set())


if __name__ == "__main__":
    unittest.main()
