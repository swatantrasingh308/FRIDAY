"""Regression tests for the bug-audit & improvement pass."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.audio_intelligence import AudioIntelligenceEngine, AudioStreamSource
from core.chrome_bridge import ChromeBridgeServer, get_bridge_info_path
from core.logger import redact_text
from core.secret_store import keyring_available
from ui_lifecycle_win32 import parse_native_event


class BugFixAndImprovementTests(unittest.TestCase):
    def test_logger_redacts_secrets_and_emails(self):
        fake_gem = "AIza" + "SyA1B2C3D4E5F6G7H8I9J0" + "xyz"
        fake_gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0kLmN"
        raw = f"key={fake_gem} gh={fake_gh} email=user@example.com Authorization: Bearer abc.def.ghi"
        red = redact_text(raw)
        self.assertNotIn(fake_gem, red)
        self.assertNotIn(fake_gh, red)
        self.assertNotIn("user@example.com", red)
        self.assertNotIn("abc.def.ghi", red)
        self.assertIn("[REDACTED_GEMINI_KEY]", red)
        self.assertIn("[REDACTED_GITHUB_TOKEN]", red)
        self.assertIn("[REDACTED_EMAIL]", red)

    def test_multi_profile_chrome_bridge(self):
        br = ChromeBridgeServer()
        port = br.start()
        try:
            info = json.loads(get_bridge_info_path().read_text(encoding="utf-8"))
            tok = info["token"]

            s1 = socket.create_connection(("127.0.0.1", port), timeout=2.0)
            s2 = socket.create_connection(("127.0.0.1", port), timeout=2.0)
            s1.sendall((json.dumps({"token": tok, "profile_id": "work-chrome"}) + "\n").encode())
            s2.sendall((json.dumps({"token": tok, "profile_id": "personal-chrome"}) + "\n").encode())
            time.sleep(0.2)

            profiles = set(br.connected_profiles())
            self.assertEqual(profiles, {"work-chrome", "personal-chrome"})

            # Ambiguous hint matching both profiles returns AMBIGUOUS
            res = br.send_command("list_tabs", profile_hint="chrome")
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "AMBIGUOUS")

            s1.close()
            s2.close()
        finally:
            br.stop()

    def test_dynamic_tts_output_reference_echo_suppression(self):
        eng = AudioIntelligenceEngine()
        eng.update_assistant_output_text("I have updated your Android Studio configuration cleanly")
        res = eng.process_transcript(
            AudioStreamSource.SYSTEM_AUDIO,
            "I have updated your Android Studio configuration cleanly",
            is_final=True,
        )
        self.assertIsNone(res)

    def test_mv3_extension_uses_worklet_and_alarms(self):
        ext = ROOT / "extensions" / "friday_chrome_companion"
        manifest = json.loads((ext / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("alarms", manifest["permissions"])
        self.assertIn("storage", manifest["permissions"])
        self.assertTrue((ext / "worklet_processor.js").is_file())
        offscreen_js = (ext / "offscreen.js").read_text(encoding="utf-8")
        self.assertIn("AudioWorkletNode", offscreen_js)
        self.assertNotIn("createScriptProcessor", offscreen_js)

    def test_keyring_check_and_native_event_safe(self):
        self.assertIsInstance(keyring_available(), bool)
        self.assertEqual(parse_native_event(b"other", 0), "")


if __name__ == "__main__":
    unittest.main()
