import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.realtime_analytics import RealtimeAnalytics


class TestRealtimeAnalytics(unittest.TestCase):
    def test_ring_buffer_percentiles_and_alert_cooldown(self):
        an = RealtimeAnalytics(max_samples=20, alert_cooldown_sec=60.0)
        for ms in [10, 20, 30, 40, 100]:
            an.record_turn_latency(ms)
        for i in range(25):
            an.record_tool_call("open_app", float(i * 10), ok=(i % 2 == 0))

        snap = an.snapshot()
        self.assertEqual(snap["latency"]["samples"], 5)
        self.assertEqual(snap["latency"]["p50_ms"], 30.0)
        self.assertEqual(snap["tools"]["calls"], 20)  # capped by ring buffer
        self.assertIsInstance(snap["system"]["cpu_pct"], (int, float, type(None)))

        # Audio stutter alert fires once, throttled on second immediate burst
        a1 = an.record_audio_turn({"turn_id": 1, "rebuffer": 3, "underflows_mid": 2, "arrival_ms_p50_p95_max": [20, 180, 250], "buf_ms_min_max": [0, 200]})
        a2 = an.record_audio_turn({"turn_id": 2, "rebuffer": 4, "underflows_mid": 3, "arrival_ms_p50_p95_max": [20, 210, 300], "buf_ms_min_max": [0, 200]})
        self.assertIsNotNone(a1)
        self.assertIsNone(a2)


if __name__ == "__main__":
    unittest.main()
