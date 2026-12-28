import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_nlp import (
    analyze_nuance,
    cross_lingual_similarity,
    cross_lingual_tokens,
    transliterate_devanagari,
)
from core.mic_dsp import filter_ambient_transcript


class TestMultilingualNLP(unittest.TestCase):
    def test_cross_lingual_hindi_hinglish_english_match(self):
        tr = transliterate_devanagari("मेरा प्लान")
        self.assertTrue(len(tr) > 0)
        sim_hi_hl = cross_lingual_similarity("मेरा प्लान", "mera plan")
        sim_hl_en = cross_lingual_similarity("mera plan", "my plan")
        self.assertGreater(sim_hi_hl, 0.3)
        self.assertGreater(sim_hl_en, 0.3)
        self.assertIn("plan", cross_lingual_tokens("योजना"))

    def test_hinglish_negation_and_nuance(self):
        n = analyze_nuance("Chrome mat kholo, sirf status jaldi batao!")
        self.assertIn("chrome", n["negated_terms"])
        self.assertGreaterEqual(n["urgency"], 0.34)
        self.assertIn("negated", n["modifiers"])

    def test_ambient_hallucination_guard(self):
        self.assertEqual(filter_ambient_transcript("응? 알겠어."), "")
        self.assertEqual(filter_ambient_transcript("आज का मौसम बताओ"), "आज का मौसम बताओ")
        self.assertEqual(filter_ambient_transcript("Tell me the status"), "Tell me the status")


if __name__ == "__main__":
    unittest.main()
