"""Regression tests proving 480-sample (20 ms) DedicatedAudioWriter chunks
always emit valid live viseme frames instead of returning []."""

import unittest
import numpy as np

from main import RollingVisemeExtractor, _VIS_HOP, _pcm_visemes


class TestVisualWorkerVisemes(unittest.TestCase):
    def _voiced_pcm(self, n: int, freq_hz: float = 550.0, sr: int = 24000) -> np.ndarray:
        t = np.arange(n, dtype=np.float32) / sr
        sig = 0.45 * np.sin(2.0 * np.pi * freq_hz * t) + 0.18 * np.sin(2.0 * np.pi * 1900.0 * t)
        return (sig * 32767.0).astype(np.int16)

    def test_short_480_sample_batch_no_longer_returns_empty(self):
        pcm = self._voiced_pcm(_VIS_HOP)
        frames = _pcm_visemes(pcm, sr=24000)
        self.assertEqual(len(frames), 1)
        lvl, opn, wid = frames[0]
        self.assertGreater(lvl, 0.1)
        self.assertGreater(opn, 0.05)
        self.assertGreaterEqual(wid, -1.0)
        self.assertLessEqual(wid, 1.0)

    def test_rolling_extractor_emits_every_20ms_chunk(self):
        ext = RollingVisemeExtractor()
        emitted = 0
        for _ in range(25):
            pcm = self._voiced_pcm(_VIS_HOP, freq_hz=680.0)
            frames = ext.extract(pcm, sr=24000, turn_id=1)
            self.assertEqual(len(frames), 1)
            self.assertGreater(frames[0][0], 0.1)
            self.assertGreater(frames[0][1], 0.2)
            emitted += len(frames)
        self.assertEqual(emitted, 25)

    def test_silence_and_turn_reset(self):
        ext = RollingVisemeExtractor()
        # Voiced turn 1 builds tail buffer
        ext.extract(self._voiced_pcm(_VIS_HOP), sr=24000, turn_id=1)
        # New turn 2 starting with pure silence must NOT leak energy from turn 1
        silence = np.zeros(_VIS_HOP, dtype=np.int16)
        frames = ext.extract(silence, sr=24000, turn_id=2)
        self.assertEqual(frames, [(0.0, 0.0, 0.0)])


if __name__ == "__main__":
    unittest.main()
