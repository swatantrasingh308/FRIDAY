import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.audio_features import detect_voice_emotion
from core.emotional_intelligence import EmotionStateTracker, analyze_emotion, format_emotional_cue
from core.local_nlp import analyze_nuance


class TestEmotionalIntelligence(unittest.TestCase):
    def test_multilingual_affect_detection(self):
        self.assertEqual(analyze_emotion("Aaj mera mood off hai, bahut akela lag raha hai")["emotion"], "sad_down")
        self.assertEqual(analyze_emotion("आज बहुत उदास लग रहा है")["emotion"], "sad_down")
        self.assertEqual(analyze_emotion("I am completely exhausted and have a headache")["emotion"], "tired_drained")
        self.assertEqual(analyze_emotion("मुझे बहुत थकान और नींद आ रही है")["emotion"], "tired_drained")
        self.assertEqual(analyze_emotion("Kal interview hai, bahut tension aur dar lag raha hai")["emotion"], "anxious_worried")
        self.assertEqual(analyze_emotion("Finally got the job! So happy and excited!")["emotion"], "happy_excited")
        self.assertEqual(analyze_emotion("Thank you so much, you're the best")["emotion"], "grateful_warm")
        self.assertEqual(analyze_emotion("Bore ho raha hoon, koi funny joke sunao")["emotion"], "playful")
        self.assertEqual(analyze_emotion("This is broken again, so frustrating!")["emotion"], "frustrated")

    def test_crisis_support_detection(self):
        res = analyze_emotion("I want to end my life")
        self.assertTrue(res["crisis"])
        self.assertEqual(res["emotion"], "crisis_support")
        self.assertIn("14416", res["guidance"])
        cue = format_emotional_cue(res)
        self.assertIn("crisis_support", cue)

    def test_emotional_momentum_across_brief_followup(self):
        tracker = EmotionStateTracker(half_life_sec=120.0)
        first = tracker.update("Yaar bahut dukhi hoon aaj", now=10.0)
        self.assertEqual(first["emotion"], "sad_down")
        # Short neutral reply keeps gentle empathetic tone instead of snapping cold
        second = tracker.update("haan bas", now=20.0)
        self.assertEqual(second["emotion"], "sad_down")
        self.assertTrue(second.get("carried"))
        self.assertLess(second["intensity"], first["intensity"])
        # Longer neutral query resets back to calm
        third = tracker.update("Please open chrome and check my project status for today", now=30.0)
        self.assertEqual(third["emotion"], "calm")

    def test_audio_features_and_local_nlp_alignment(self):
        self.assertEqual(detect_voice_emotion(text="I feel so sad and lonely")["emotion"], "sad_down")
        self.assertEqual(detect_voice_emotion(text="Thank you, really appreciate you")["emotion"], "grateful_warm")
        self.assertEqual(analyze_nuance("Aaj mood off hai, dukhi hoon")["tone_hint"], "gentle_comforting")
        self.assertEqual(analyze_nuance("Bahut thak gaya, neend aa rahi hai")["tone_hint"], "soft_caring")
        self.assertEqual(analyze_nuance("Bore ho raha hoon, joke sunao")["tone_hint"], "playful_light")

    def test_prompt_keeps_female_grammar_and_startup_greeting_rules(self):
        prompt = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
        self.assertIn("main samajh gayi", prompt)
        self.assertIn("[STARTUP_GREETING]", prompt)
        self.assertIn("Tele-MANAS 14416", prompt)
        self.assertNotIn("Level tone under bad news is the whole character", prompt)


if __name__ == "__main__":
    unittest.main()
