"""Unit tests for English, Hinglish, and Devanagari Hindi viseme mapping."""

import unittest

from core.viseme import VisemeStream, coverage, text_to_visemes


class TestVisemeHindi(unittest.TestCase):
    def test_english_bilabial_and_labiodental(self):
        mama = [v for v, _ in text_to_visemes("Mama baby papa")]
        self.assertIn("MBP", mama)
        self.assertIn("AA", mama)
        self.assertGreaterEqual(mama.count("MBP"), 4)

        fv = [v for v, _ in text_to_visemes("Five very fast")]
        self.assertGreaterEqual(fv.count("FV"), 4)

    def test_hinglish_mixed_text(self):
        text = "Hello Swat, aaj kya plan hai?"
        self.assertGreater(coverage(text), 0.95)
        seq = [v for v, _ in text_to_visemes(text)]
        self.assertIn("AA", seq)
        self.assertIn("MBP", seq)  # 'p' in plan
        self.assertIn("U", seq)    # 'w' in Swat

    def test_devanagari_hindi_closures_and_vowels(self):
        text = "नमस्ते, मैं आपकी कैसे मदद कर सकती हूँ?"
        self.assertGreater(coverage(text), 0.9)
        seq = [v for v, _ in text_to_visemes(text)]
        self.assertIn("TD", seq)    # न, द, त
        self.assertIn("MBP", seq)   # म, मैं, प, मदद
        self.assertIn("E", seq)     # ते, कै, से
        self.assertIn("U", seq)     # हूँ
        self.assertIn("REST", seq)  # comma / question mark pause

    def test_devanagari_nukta_fv_and_o_rounding(self):
        fv_seq = [v for v, _ in text_to_visemes("फ़ोन और वो वापस")]
        self.assertIn("FV", fv_seq)  # फ़, व
        self.assertIn("O", fv_seq)   # ो, औ, ो
        self.assertIn("MBP", fv_seq) # प

    def test_unsupported_script_falls_back_cleanly(self):
        self.assertEqual(text_to_visemes("你好世界"), [])

    def test_viseme_stream_closes_lips_on_hindi_mbp(self):
        stream = VisemeStream()
        stream.feed_text("मम बब पप")
        audio = [(0.6, 0.85, 0.1)] * 12
        frames = stream.frames(audio, hop=0.04)
        closed_frames = [f for f in frames if f[1] < 0.05]
        self.assertGreaterEqual(len(closed_frames), 1)


if __name__ == "__main__":
    unittest.main()
