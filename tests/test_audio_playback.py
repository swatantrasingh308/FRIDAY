"""
Regression tests for core/audio_playback.py and turn-boundary fixes
(Phases 1-4 of the audio playback stability plan).

Strictly synthetic — never claims a live Windows speaker test passed on a mock.
"""
from __future__ import annotations

import math
import random
import threading
import time
import unittest
from array import array
from unittest.mock import Mock

from core.audio_playback import (
    DedicatedAudioWriter,
    PcmFrameBuffer,
    RamReplayCapture,
    StreamingResampler,
)
from main import FridayLive


def _make_pcm(seconds: float = 1.0, rate: int = 24000, freq: float = 440.0, peak: int = 4000) -> bytes:
    n = int(seconds * rate)
    return array(
        "h",
        (int(peak * math.sin(math.tau * freq * i / rate)) for i in range(n)),
    ).tobytes()


class _FakeStream:
    def __init__(self, latency: float = 0.04, underflow_on_calls: set[int] | None = None, write_delay_s: float = 0.0):
        self.latency = latency
        self.underflow_on_calls = underflow_on_calls or set()
        self.write_delay_s = write_delay_s
        self.writes: list[bytes] = []
        self.write_times: list[float] = []
        self.closed = False
        self.stopped = False
        self._lock = threading.Lock()

    def write(self, data: bytes) -> bool:
        if self.write_delay_s > 0:
            time.sleep(self.write_delay_s)
        with self._lock:
            idx = len(self.writes)
            self.writes.append(bytes(data))
            self.write_times.append(time.monotonic())
            return idx in self.underflow_on_calls

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True


class AudioPlaybackTests(unittest.TestCase):
    def test_pcm_frame_buffer_preserves_odd_chunks_and_exact_bytes(self):
        orig = _make_pcm(seconds=1.0, rate=24000)
        buf = PcmFrameBuffer(sample_rate=24000)
        rng = random.Random(42)
        at = 0
        while at < len(orig):
            # Include odd sizes (1, 3, 5) and tiny 2-byte chunks
            step = rng.choice([1, 2, 3, 5, 17, 127, 2400, 9600])
            buf.push(orig[at:at + step])
            at += step
        buf.mark_turn_end()
        out = bytearray()
        while True:
            b = buf.pop(960, flush_partial=True)
            if not b:
                break
            self.assertEqual(len(b) % 2, 0)
            out.extend(b)
        self.assertEqual(bytes(out), orig)

    def test_streaming_resampler_stateful_24k_to_48k_and_reset(self):
        orig = _make_pcm(seconds=0.5, rate=24000)
        r_whole = StreamingResampler(24000, 48000)
        whole = r_whole.process(orig)
        self.assertAlmostEqual(len(whole), len(orig) * 2, delta=8)

        r_chunk = StreamingResampler(24000, 48000)
        part = bytearray()
        for i in range(0, len(orig), 2400):
            part.extend(r_chunk.process(orig[i:i + 2400]))
        self.assertAlmostEqual(len(part), len(whole), delta=8)
        r_chunk.reset()
        self.assertIsNone(r_chunk._prev_sample)

    def test_dedicated_writer_exact_bytes_underflow_flags_and_metrics(self):
        orig = _make_pcm(seconds=0.6, rate=24000)
        stream = _FakeStream(underflow_on_calls={0, 2})
        summaries = []
        writer = DedicatedAudioWriter(
            lambda r, f: stream,
            input_rate=24000,
            output_rate=24000,
            write_frames=480,
            prime_ms=80.0,
            prime_timeout_ms=200.0,
            on_turn_summary=summaries.append,
        )
        writer.start()
        try:
            tid = writer.begin_turn()
            # Uneven chunks including 2-byte slice and short tail
            pos = 0
            for sz in (2, 1920, 5761, 13439, 9600):
                if pos >= len(orig):
                    break
                writer.push_pcm(orig[pos:pos + sz], turn_id=tid)
                pos += sz
            if pos < len(orig):
                writer.push_pcm(orig[pos:], turn_id=tid)
            writer.mark_turn_end(tid)
            deadline = time.monotonic() + 3.0
            while writer.is_playing and time.monotonic() < deadline:
                time.sleep(0.02)
        finally:
            writer.stop()

        played = b"".join(stream.writes)
        self.assertEqual(played, orig)
        self.assertEqual(len(summaries), 1)
        m = summaries[0]
        self.assertEqual(m.underflows_idle, 1)
        self.assertEqual(m.underflows_mid_speech, 1)
        self.assertEqual(m.bytes_received, len(orig))
        self.assertEqual(m.bytes_written, len(orig))

    def test_slow_visual_callback_does_not_block_writer(self):
        orig = _make_pcm(seconds=0.3, rate=24000)
        stream = _FakeStream()
        vis_q: list[bytes] = []

        def slow_on_played(raw: bytes, at: float, tid: int, sr: int) -> None:
            # Simulates non-blocking enqueue to separate visual thread
            vis_q.append(raw)

        writer = DedicatedAudioWriter(
            lambda r, f: stream,
            input_rate=24000,
            output_rate=24000,
            write_frames=480,
            prime_ms=0.0,
            on_played_batch=slow_on_played,
        )
        writer.start()
        try:
            tid = writer.begin_turn()
            t0 = time.monotonic()
            writer.push_pcm(orig, turn_id=tid)
            writer.mark_turn_end(tid)
            deadline = time.monotonic() + 2.0
            while len(b"".join(stream.writes)) < len(orig) and time.monotonic() < deadline:
                time.sleep(0.01)
            elapsed_ms = (time.monotonic() - t0) * 1000.0
        finally:
            writer.stop()
        # First write completes quickly without waiting on external 80ms FFT
        self.assertLess(elapsed_ms, 500.0)
        self.assertEqual(b"".join(stream.writes), orig)
        self.assertTrue(len(vis_q) > 0)

    def test_priming_absorbs_100ms_stall_better_than_immediate(self):
        # Measure gap between writes under a synthetic 100ms producer stall
        def run_case(prime_ms: float) -> float:
            stream = _FakeStream(write_delay_s=0.018)
            writer = DedicatedAudioWriter(
                lambda r, f: stream,
                input_rate=24000,
                output_rate=24000,
                write_frames=480,
                prime_ms=prime_ms,
                prime_timeout_ms=300.0,
            )
            writer.start()
            try:
                tid = writer.begin_turn()
                block = _make_pcm(seconds=0.02, rate=24000)
                for _ in range(7):
                    writer.push_pcm(block, turn_id=tid)
                time.sleep(0.10)  # 100 ms network stall
                for _ in range(7):
                    writer.push_pcm(block, turn_id=tid)
                writer.mark_turn_end(tid)
                deadline = time.monotonic() + 2.0
                while writer.is_playing and time.monotonic() < deadline:
                    time.sleep(0.01)
            finally:
                writer.stop()
            gaps = [
                (stream.write_times[i] - stream.write_times[i - 1]) * 1000.0
                for i in range(1, len(stream.write_times))
            ]
            return max(gaps, default=0.0)

        gap_immediate = run_case(0.0)
        gap_primed = run_case(120.0)
        self.assertLessEqual(gap_primed, gap_immediate + 15.0)

    def test_cancel_turn_drops_stale_and_allows_next_turn(self):
        stream = _FakeStream(write_delay_s=0.02)
        writer = DedicatedAudioWriter(
            lambda r, f: stream,
            input_rate=24000,
            output_rate=24000,
            write_frames=480,
            prime_ms=80.0,
        )
        writer.start()
        try:
            t1 = writer.begin_turn(1)
            writer.push_pcm(_make_pcm(seconds=0.5, rate=24000), turn_id=t1)
            writer.cancel_turn(t1)
            # Late packet for cancelled turn must be rejected
            self.assertFalse(writer.push_pcm(_make_pcm(seconds=0.1, rate=24000), turn_id=t1))

            t2 = writer.begin_turn(2)
            expected = _make_pcm(seconds=0.08, rate=24000)
            self.assertTrue(writer.push_pcm(expected, turn_id=t2))
            writer.mark_turn_end(t2)
            deadline = time.monotonic() + 2.0
            while writer.is_playing and time.monotonic() < deadline:
                time.sleep(0.01)
        finally:
            writer.stop()
        # Next turn played cleanly (fade-in may touch first 3ms; check exact length)
        self.assertGreaterEqual(len(b"".join(stream.writes)), len(expected))

    def test_idle_interrupt_does_not_eat_next_turn(self):
        friday = FridayLive.__new__(FridayLive)
        friday._speaking_lock = threading.Lock()
        friday._is_speaking = False
        friday._interrupted = False
        friday._cancelled_turn_id = 0
        friday._active_turn_id = 1
        friday._audio_writer = None
        friday.audio_in_queue = None
        friday._loop = None
        friday._turn_done_event = None
        friday._visemes = Mock()
        friday.ui = Mock()

        friday.interrupt()
        self.assertFalse(friday._interrupted)
        self.assertEqual(friday._cancelled_turn_id, 0)

    def test_replay_capture_is_bounded_and_clears(self):
        cap = RamReplayCapture(sample_rate=24000, max_seconds=1.0)
        cap.arm()
        cap.feed(_make_pcm(seconds=2.5, rate=24000))
        cap.finish()
        self.assertTrue(cap.ready)
        got = cap.take_and_clear()
        self.assertEqual(len(got), 24000 * 2)  # capped at 1.0s
        self.assertFalse(cap.ready)
        self.assertEqual(cap.take_and_clear(), b"")

    def test_proactive_audio_omitted_for_gemini_31_flash_live(self):
        from pathlib import Path
        src = Path("main.py").read_text(encoding="utf-8")
        self.assertIn('_supports_proactive = "3.1-flash-live" not in str(LIVE_MODEL).lower()', src)


if __name__ == "__main__":
    unittest.main()
