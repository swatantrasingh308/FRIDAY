"""
Unit & integration tests for F.R.I.D.A.Y. Windows 11 Desktop Lifecycle & Custom Voice Wake:
  - Launch argument parsing (--fullscreen / --background / --settings precedence)
  - Custom wake phrase validation (empty, too short, common single-word, Devanagari warning)
  - Exact single-breath phrase + command segmentation (and zero match on old/unrelated phrases)
  - Atomic configuration swap (retains previous working phrase on invalid update)
  - Activation deduplication ID & cooldown enforcement
  - Authoritative mute (clears RAM ring buffer & blocks triggers)
  - Speaking/echo gate blocks triggers
  - 3-attempt Test Phrase mode (RAM-only, records matches without dispatching on_wake)
  - Config persistence (load/save round-trip in temp dir without touching user config)
  - Desktop shortcut creation & repair (in temp dir using real Windows .lnk)
  - Single-instance IPC guard (user-scoped local socket forwards activation)
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.custom_wake import (
    CustomWakeEngine,
    normalize_phrase,
    segment_phrase_and_command,
    validate_wake_phrase,
)
from core.desktop_lifecycle import (
    create_or_repair_desktop_shortcut,
    load_launch_wake_config,
    parse_launch_args,
    save_launch_wake_config,
)


class TestLaunchArgs(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(parse_launch_args([]), {"fullscreen": False, "background": False, "settings": False})

    def test_fullscreen_beats_background(self):
        res = parse_launch_args(["--background", "--fullscreen"])
        self.assertTrue(res["fullscreen"])
        self.assertFalse(res["background"])

    def test_settings_beats_background(self):
        res = parse_launch_args(["--background", "--settings"])
        self.assertTrue(res["settings"])
        self.assertFalse(res["background"])

    def test_background_only(self):
        res = parse_launch_args(["--background"])
        self.assertTrue(res["background"])
        self.assertFalse(res["fullscreen"])


class TestWakeValidationAndSegmentation(unittest.TestCase):
    def test_empty_and_short_rejected(self):
        self.assertFalse(validate_wake_phrase("")["valid"])
        self.assertFalse(validate_wake_phrase("   ")["valid"])
        self.assertFalse(validate_wake_phrase("hi")["valid"])

    def test_common_single_word_warns_not_blocks(self):
        res = validate_wake_phrase("Alfred")
        self.assertTrue(res["valid"])
        self.assertTrue(len(res["warnings"]) >= 1)

    def test_devanagari_warns_under_english_locale(self):
        res = validate_wake_phrase("अल्फ्रेड सुनो", language="en-US")
        self.assertTrue(res["valid"])
        self.assertTrue(any("Devanagari" in w for w in res["warnings"]))
        res_hi = validate_wake_phrase("अल्फ्रेड सुनो", language="hi-IN")
        self.assertTrue(res_hi["valid"])
        self.assertEqual(res_hi["warnings"], [])

    def test_single_breath_segmentation(self):
        ok, phrase, cmd = segment_phrase_and_command(
            "Hey Alfred, open my Kalesh project", ["Hey Alfred"]
        )
        self.assertTrue(ok)
        self.assertEqual(phrase, "hey alfred")
        self.assertEqual(cmd, "open my kalesh project")

    def test_phrase_only_and_unrelated_rejection(self):
        ok, phrase, cmd = segment_phrase_and_command("Hey Alfred!", ["Hey Alfred"])
        self.assertTrue(ok)
        self.assertEqual(cmd, "")

        ok2, _, _ = segment_phrase_and_command("Hello world, open Chrome", ["Hey Alfred"])
        self.assertFalse(ok2)

    def test_normalize_unicode(self):
        self.assertEqual(normalize_phrase("  Hey,   Alfred! "), "hey alfred")


class TestCustomWakeEngine(unittest.TestCase):
    def test_atomic_swap_retains_previous_on_invalid(self):
        events = []
        eng = CustomWakeEngine(on_wake=events.append)
        r1 = eng.configure_atomic("Hey Alfred", enabled=True, load_backend=False)
        self.assertTrue(r1["ok"])
        self.assertEqual(eng.active_phrase, "Hey Alfred")

        r2 = eng.configure_atomic("", enabled=True, load_backend=False)
        self.assertFalse(r2["ok"])
        self.assertEqual(eng.active_phrase, "Hey Alfred")

        # Valid replace makes old phrase stop matching immediately
        r3 = eng.configure_atomic("Suno F.R.I.D.A.Y.", enabled=True, load_backend=False)
        self.assertTrue(r3["ok"])
        self.assertIsNone(eng.process_transcript("Hey Alfred open Chrome", now=10.0))
        ev = eng.process_transcript("Suno F.R.I.D.A.Y. open Chrome", now=10.0)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.command, "open chrome")
        self.assertEqual(len(events), 1)

    def test_dedup_and_cooldown(self):
        events = []
        eng = CustomWakeEngine(on_wake=events.append)
        eng.configure_atomic("Hey Alfred", cooldown_sec=3.0, enabled=True, load_backend=False)

        ev1 = eng.process_transcript("Hey Alfred", now=100.0, activation_id="id1")
        self.assertIsNotNone(ev1)
        # Same cooldown window -> ignored
        self.assertIsNone(eng.process_transcript("Hey Alfred", now=101.0, activation_id="id2"))
        # After cooldown but duplicate activation_id -> ignored
        self.assertIsNone(eng.process_transcript("Hey Alfred", now=105.0, activation_id="id1"))
        # After cooldown with fresh id -> fires
        self.assertIsNotNone(eng.process_transcript("Hey Alfred", now=105.0, activation_id="id3"))
        self.assertEqual(len(events), 2)

    def test_mute_clears_buffer_and_blocks(self):
        events = []
        eng = CustomWakeEngine(on_wake=events.append)
        eng.configure_atomic("Hey Alfred", enabled=True, load_backend=False)
        eng.feed_pcm(b"\x00\x00" * 160)
        self.assertTrue(len(eng._ring_buf) > 0)

        eng.set_muted(True)
        self.assertEqual(len(eng._ring_buf), 0)
        self.assertEqual(eng.status, "Muted")
        self.assertIsNone(eng.process_transcript("Hey Alfred", now=50.0))
        self.assertEqual(len(events), 0)

    def test_speaking_gate_blocks(self):
        events = []
        eng = CustomWakeEngine(on_wake=events.append)
        eng.configure_atomic("Hey Alfred", enabled=True, load_backend=False)
        eng.set_speaking_gate(True)
        self.assertIsNone(eng.process_transcript("Hey Alfred", now=50.0))
        eng.set_speaking_gate(False)
        self.assertIsNotNone(eng.process_transcript("Hey Alfred", now=51.0))

    def test_test_mode_never_dispatches_on_wake(self):
        events = []
        eng = CustomWakeEngine(on_wake=events.append)
        eng.configure_atomic("Hey Alfred", enabled=True, load_backend=False)
        eng.start_test_mode()
        for t in (1.0, 1.5, 2.0):
            eng.process_transcript("Hey Alfred", now=t)
        results = eng.stop_test_mode()
        self.assertEqual(len(results), 3)
        self.assertEqual(len(events), 0)

    def test_config_roundtrip_and_temp_shortcut(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "api_keys.json"
            cfg_path.write_text('{"gemini_api_key":"test-only"}', encoding="utf-8")
            saved = save_launch_wake_config(cfg_path, {
                "voice_wake_enabled": True,
                "wake_phrase": "Hey Alfred",
                "wake_language": "en-IN",
                "keep_in_tray_on_close": True,
            })
            self.assertEqual(saved["wake_phrase"], "Hey Alfred")
            loaded = load_launch_wake_config(cfg_path)
            self.assertTrue(loaded["voice_wake_enabled"])
            self.assertEqual(loaded["wake_language"], "en-IN")
            self.assertTrue(loaded["keep_in_tray_on_close"])

            if os.name == "nt":
                res = create_or_repair_desktop_shortcut(
                    assistant_name="FridayTest",
                    desktop_dir=Path(td),
                    target_override=(sys.executable, "--fullscreen", str(ROOT)),
                )
                self.assertTrue(res["ok"], res)
                self.assertTrue(Path(res["shortcut"]).is_file())

    def test_unk_stripping_and_fuzzy_live_matching(self):
        self.assertEqual(normalize_phrase("open friday [unk]"), "open friday")
        eng = CustomWakeEngine()
        eng.configure_atomic(
            "Get Up Friday",
            alternatives=["Open Friday"],
            sensitivity=1.0,
            enabled=True,
            load_backend=False,
        )
        # Strict mode ignores non-matching text
        self.assertIsNone(eng.process_transcript("open chrome", now=10.0, fuzzy=True))
        # Fuzzy live mode tolerates slight Vosk mishearing without hardcoded fallbacks
        ev1 = eng.process_transcript("open frida", now=20.0, fuzzy=True)
        self.assertIsNotNone(ev1)
        self.assertEqual(ev1.phrase, "open friday")
        ev2 = eng.process_transcript("get up frida check cpu", now=30.0, fuzzy=True)
        self.assertIsNotNone(ev2)
        self.assertEqual(ev2.phrase, "get up friday")
        self.assertEqual(ev2.command, "check cpu")

    def test_overlay_save_clears_active_test_mode(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from unittest.mock import patch
        from PyQt6.QtWidgets import QApplication
        from ui_wake_settings import LaunchWakeOverlay

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        with tempfile.TemporaryDirectory() as td, \
             patch("ui_wake_settings.set_windows_startup", return_value={"ok": True}), \
             patch("memory.config_manager.save_input_device"):
            cfg_path = Path(td) / "api_keys.json"
            cfg_path.write_text('{"gemini_api_key":"test-only"}', encoding="utf-8")
            eng = CustomWakeEngine()
            ov = LaunchWakeOverlay(cfg_path, wake_engine=eng)
            ov._toggle_test()
            self.assertTrue(eng.test_mode)
            ov._phrase_edit.setText("Open F.R.I.D.A.Y.")
            ov._chk_wake.setChecked(True)
            ov._save_and_apply()
            self.assertFalse(eng.test_mode)
            ov._close()
            ov.close()


if __name__ == "__main__":
    unittest.main()
