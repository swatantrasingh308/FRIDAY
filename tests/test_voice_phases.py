import math
import sys
import threading
import time
import unittest
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.audio_playback import DedicatedAudioWriter
from core.biometric_auth import issue_auth_token
from core.briefing_notes import BriefingNotesManager, MasterIdentityGate
from core.custom_wake import CustomWakeEngine, find_vosk_model
from core.mic_dsp import MicDSP, filter_ambient_transcript


def _pcm_tone(seconds: float, rate: int = 16000, freq: float = 440.0, amp: int = 4000) -> bytes:
    n = int(seconds * rate)
    return array("h", (int(amp * math.sin(math.tau * freq * i / rate)) for i in range(n))).tobytes()


class TestMicDSPAndTranscriptFilter(unittest.TestCase):
    def test_blocks_korean_cjk_hallucination_keeps_hindi_english(self):
        self.assertEqual(filter_ambient_transcript("응? 알겠어."), "")
        self.assertEqual(filter_ambient_transcript("안녕하세요"), "")
        self.assertEqual(filter_ambient_transcript("Hello Swat, how are you?"), "Hello Swat, how are you?")
        self.assertEqual(filter_ambient_transcript("नमस्ते फ्राइडे, समय बताओ"), "नमस्ते फ्राइडे, समय बताओ")
        self.assertEqual(filter_ambient_transcript("응? 알겠어.", allow_cjk=True), "응? 알겠어.")

    def test_noise_gate_blocks_silence_and_boosts_quiet_speech(self):
        dsp = MicDSP(sample_rate=16000)
        silence = _pcm_tone(0.032, freq=60.0, amp=10)  # realistic quiet room noise (~0.0002 RMS)
        sil_out, active, lvl = dsp.process(silence)
        self.assertFalse(active)
        self.assertEqual(len(sil_out), len(silence))  # continuous stream preserved for Gemini VAD
        self.assertLess(lvl, 0.1)

        # Quiet laptop voice (~0.002 RMS / amp=95) MUST still pass gate & be lifted cleanly
        quiet_voice = _pcm_tone(0.032, freq=400.0, amp=95)
        for _ in range(4):
            out, active, lvl = dsp.process(quiet_voice)
        self.assertTrue(active)
        in_samples = array("h"); in_samples.frombytes(quiet_voice)
        out_samples = array("h"); out_samples.frombytes(out)
        in_rms = math.sqrt(sum(x * x for x in in_samples) / len(in_samples))
        out_rms = math.sqrt(sum(x * x for x in out_samples) / len(out_samples))
        self.assertGreater(out_rms, in_rms * 1.5)
        self.assertLess(max(abs(x) for x in out_samples), 32767)

    def test_highpass_attenuates_low_fan_rumble(self):
        dsp = MicDSP(sample_rate=16000, hp_cutoff_hz=120.0, min_gate_rms=0.0001)
        rumble = _pcm_tone(0.064, freq=30.0, amp=3000)
        out, _act, _lvl = dsp.process(rumble)
        in_s = array("h"); in_s.frombytes(rumble)
        out_s = array("h"); out_s.frombytes(out)
        in_rms = math.sqrt(sum(x * x for x in in_s) / len(in_s))
        out_rms = math.sqrt(sum(x * x for x in out_s) / len(out_s))
        # High-pass reduces 30 Hz strongly compared to 1000 Hz tone
        voice = _pcm_tone(0.064, freq=1000.0, amp=3000)
        dsp.reset()
        out_v, _a, _l = dsp.process(voice)
        v_s = array("h"); v_s.frombytes(out_v)
        v_rms = math.sqrt(sum(x * x for x in v_s) / len(v_s))
        self.assertLess(out_rms / max(1.0, in_rms), v_rms / max(1.0, in_rms))


class TestWakeStandbyAndHardMute(unittest.TestCase):
    def test_friday_wake_up_and_wake_up_friday_trigger_in_standby_only(self):
        hits = []
        eng = CustomWakeEngine(on_wake=hits.append)
        cfg = eng.configure_atomic(
            phrase="friday wake up",
            alternatives=["wake up friday", "hey friday"],
            language="en-IN",
            sensitivity=0.72,
            cooldown_sec=0.5,
            enabled=True,
            load_backend=False,
        )
        self.assertTrue(cfg["ok"])

        ev1 = eng.process_transcript("friday wake up", now=10.0)
        self.assertIsNotNone(ev1)
        ev2 = eng.process_transcript("wake up friday open chrome", now=11.0)
        self.assertIsNotNone(ev2)
        self.assertEqual(ev2.command, "open chrome")

        # Hard mute strictly blocks wake triggers
        eng.set_muted(True)
        ev3 = eng.process_transcript("friday wake up", now=15.0)
        self.assertIsNone(ev3)
        self.assertEqual(len(hits), 2)

    def test_vosk_en_in_model_is_installed_on_disk(self):
        m = find_vosk_model("en-IN")
        self.assertIsNotNone(m, "Expected downloaded vosk-model-small-en-in-0.4 in config/wake_models")


class TestBriefingNotesAndMasterBiometricLock(unittest.TestCase):
    def test_locked_when_biometric_fails_and_single_use_token(self):
        allow_flag = {"ok": False}

        def fake_verifier(_reason: str):
            if allow_flag["ok"]:
                return {"verified": True, "status": "Verified", "token": issue_auth_token("biometric", ttl_sec=60)}
            return {"verified": False, "status": "Canceled", "error": "User canceled Face/Fingerprint check."}

        gate = MasterIdentityGate(verifier=fake_verifier)
        mgr = BriefingNotesManager(gate=gate)

        # Ignored while Briefing Notes mode is OFF
        self.assertFalse(mgr.record_utterance("secret agenda"))

        mgr.start()
        self.assertTrue(mgr.active)
        self.assertTrue(mgr.record_utterance("Launch review moved to Friday 4 PM.", speaker="Room"))

        # Denied verification blocks 100% of note output
        denied = mgr.read_verified_briefing()
        self.assertFalse(denied["ok"])
        self.assertTrue(denied["locked"])
        self.assertNotIn("summary", denied)

        # Valid verification succeeds
        allow_flag["ok"] = True
        ok_res = mgr.read_verified_briefing()
        self.assertTrue(ok_res["ok"])
        self.assertIn("Launch review moved to Friday 4 PM.", ok_res["summary"])

        # Replaying same single-use token is rejected
        tok = issue_auth_token("biometric", ttl_sec=60)
        self.assertTrue(gate.consume_token(tok, "biometric"))
        self.assertFalse(gate.consume_token(tok, "biometric"))

        # Next readout fails again if Master cancels verification
        allow_flag["ok"] = False
        denied_again = mgr.read_verified_briefing()
        self.assertFalse(denied_again["ok"])
        self.assertTrue(denied_again["locked"])


class TestAdaptiveAudioWriterHysteresis(unittest.TestCase):
    def test_brief_gap_under_hysteresis_does_not_trigger_hard_rebuffer(self):
        class _Sink:
            def __init__(self):
                self.writes = []
                self.latency = 0.04
            def write(self, data: bytes) -> bool:
                self.writes.append(data)
                time.sleep(0.025)
                return False
            def stop(self): pass
            def close(self): pass

        summaries = []
        sink = _Sink()
        writer = DedicatedAudioWriter(
            lambda r, f: sink,
            input_rate=24000,
            output_rate=24000,
            write_frames=960,
            prime_ms=160.0,
            prime_timeout_ms=400.0,
            rebuffer_ms=140.0,
            adaptive_prime=True,
            starve_hysteresis_ms=80.0,
            on_turn_summary=summaries.append,
        )
        writer.start()
        try:
            tid = writer.begin_turn()
            blk = _pcm_tone(0.04, rate=24000, amp=3000)
            for _ in range(5):
                writer.push_pcm(blk, turn_id=tid)
            time.sleep(0.05)  # brief 50ms jitter < 80ms hysteresis
            for _ in range(5):
                writer.push_pcm(blk, turn_id=tid)
            writer.mark_turn_end(tid)
            deadline = time.monotonic() + 3.0
            while writer.is_playing and time.monotonic() < deadline:
                time.sleep(0.02)
        finally:
            writer.stop()

        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0].rebuffer_count, 0)
        self.assertEqual(len(b"".join(sink.writes)), len(blk) * 10)


if __name__ == "__main__":
    unittest.main()
