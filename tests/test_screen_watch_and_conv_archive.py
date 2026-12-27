import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class ScreenWatchTests(unittest.TestCase):
    def test_continuous_screen_requires_master_permission(self):
        from core.screen_watch import can_capture_continuous_screen

        ok, reason = can_capture_continuous_screen(master_allowed=False)
        self.assertFalse(ok)
        self.assertEqual(reason, "master_permission_required")

    def test_continuous_screen_respects_mute_sleep_and_sensitive_window(self):
        from core.screen_watch import can_capture_continuous_screen

        ok, reason = can_capture_continuous_screen(master_allowed=True, muted=True)
        self.assertFalse(ok)
        self.assertEqual(reason, "mic_muted")

        ok, reason = can_capture_continuous_screen(master_allowed=True, awake=False)
        self.assertFalse(ok)
        self.assertEqual(reason, "assistant_asleep")

        ok, reason = can_capture_continuous_screen(
            master_allowed=True,
            active_window_title="1Password - Master Vault",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "sensitive_window_shield_triggered")

        ok, reason = can_capture_continuous_screen(
            master_allowed=True,
            active_window_title="Visual Studio Code - main.py",
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

    def test_frame_change_detection_ignores_identical_frames(self):
        import io
        import PIL.Image
        from core.screen_watch import compute_frame_signature, frames_differ

        def _make_img(rgb):
            buf = io.BytesIO()
            PIL.Image.new("RGB", (64, 36), rgb).save(buf, format="JPEG")
            return buf.getvalue()

        img_a = _make_img((15, 25, 45))
        img_a2 = _make_img((15, 25, 45))
        img_b = _make_img((210, 220, 235))

        sig_a = compute_frame_signature(img_a)
        sig_a2 = compute_frame_signature(img_a2)
        sig_b = compute_frame_signature(img_b)

        self.assertTrue(frames_differ(None, sig_a))
        self.assertFalse(frames_differ(sig_a, sig_a2))
        self.assertTrue(frames_differ(sig_a, sig_b))

    def test_config_persistence_for_continuous_screen_allowed(self):
        from memory import config_manager

        with tempfile.TemporaryDirectory() as td:
            orig_file = config_manager.CONFIG_FILE
            try:
                config_manager.CONFIG_FILE = Path(td) / "api_keys.json"
                config_manager.CONFIG_FILE.write_text('{"gemini_api_key": "k"}', encoding="utf-8")
                self.assertFalse(config_manager.get_continuous_screen_allowed())
                config_manager.save_continuous_screen_allowed(True)
                self.assertTrue(config_manager.get_continuous_screen_allowed())
                config_manager.save_continuous_screen_allowed(False)
                self.assertFalse(config_manager.get_continuous_screen_allowed())
            finally:
                config_manager.CONFIG_FILE = orig_file


class ConversationArchiveTests(unittest.TestCase):
    def test_per_conversation_timestamped_json_notes_and_secret_redaction(self):
        from core.conversation_archive import (
            ConversationSessionRecorder,
            format_conversations_for_recall,
            get_latest_previous_conversation,
            mark_conversation_reminded,
        )
        from memory import memory_manager

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            conv_dir = td_path / "conversations"
            notes_dir = td_path / "notes"
            mem_file = td_path / "long_term.json"

            orig_mem = memory_manager.MEMORY_PATH
            orig_max_notes = None
            try:
                memory_manager.MEMORY_PATH = mem_file
                mem_file.write_text('{"identity": {"name": {"value": "Master"}}}', encoding="utf-8")

                t1 = datetime(2026, 12, 26, 10, 15, 30)
                rec1 = ConversationSessionRecorder(
                    assistant_name="F.R.I.D.A.Y.",
                    archive_dir=conv_dir,
                    notes_output_dir=notes_dir,
                    sync_memory_notes=True,
                    now_fn=lambda: t1,
                )
                self.assertRegex(
                    rec1.json_path.name,
                    r"^conversation_2026-12-26_10-15-30_[0-9a-f]{6}\.json$",
                )
                self.assertTrue(rec1.record_turn("user", "My key is AIzaSyDTestSecretKey123456789012345 — deploy F.R.I.D.A.Y. now"))
                self.assertTrue(rec1.record_turn("assistant", "Understood, starting release verification."))
                rec1.record_tool_use("open_app")

                self.assertTrue(rec1.json_path.is_file())
                self.assertTrue(rec1.note_path.is_file())

                saved = json.loads(rec1.json_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["date"], "2026-12-26")
                self.assertEqual(saved["time"], "10:15:30")
                self.assertEqual(saved["turn_count"], 2)
                self.assertIn("open_app", saved["tools_used"])
                self.assertNotIn("AIzaSyDTestSecretKey123456789012345", json.dumps(saved))
                self.assertIn("REDACTED", saved["turns"][0]["text"])

                note_md = rec1.note_path.read_text(encoding="utf-8")
                self.assertIn("2026-12-26 10:15:30", note_md)
                self.assertIn("## Notes & Key Exchanges", note_md)

                lt = json.loads(mem_file.read_text(encoding="utf-8"))
                self.assertIn(rec1.note_key, lt.get("notes", {}))
                self.assertIn("2026-12-26 10:15:30", lt["notes"][rec1.note_key]["value"])

                # Second conversation starts later
                t2 = datetime(2026, 12, 27, 9, 0, 5)
                rec2 = ConversationSessionRecorder(
                    assistant_name="F.R.I.D.A.Y.",
                    archive_dir=conv_dir,
                    notes_output_dir=notes_dir,
                    sync_memory_notes=True,
                    now_fn=lambda: t2,
                )
                rec2.record_turn("user", "Remind me what we discussed yesterday about release verification")

                latest = get_latest_previous_conversation(
                    exclude_conversation_id=rec2.conversation_id,
                    archive_dir=conv_dir,
                    only_unreminded=True,
                )
                self.assertIsNotNone(latest)
                self.assertEqual(latest["conversation_id"], rec1.conversation_id)

                self.assertTrue(mark_conversation_reminded(rec1.conversation_id, archive_dir=conv_dir))
                # Marking reminded does NOT delete the archive file, and still allows explicit recall!
                self.assertTrue(rec1.json_path.is_file())
                latest_unreminded = get_latest_previous_conversation(
                    exclude_conversation_id=rec2.conversation_id,
                    archive_dir=conv_dir,
                    only_unreminded=True,
                )
                self.assertIsNone(latest_unreminded)

                recalled = format_conversations_for_recall(
                    "release verification",
                    exclude_conversation_id=rec2.conversation_id,
                    archive_dir=conv_dir,
                )
                self.assertIn("2026-12-26 at 10:15:30", recalled)
                self.assertIn("release verification", recalled.lower())
            finally:
                memory_manager.MEMORY_PATH = orig_mem

    def test_private_mode_blocks_recording(self):
        from core.conversation_archive import ConversationSessionRecorder

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            rec = ConversationSessionRecorder(
                archive_dir=td_path / "conversations",
                notes_output_dir=td_path / "notes",
                sync_memory_notes=False,
                privacy_check=lambda: True,
            )
            self.assertFalse(rec.record_turn("user", "Sensitive off-the-record note"))
            self.assertFalse(rec.json_path.exists())
            self.assertFalse(rec.note_path.exists())


if __name__ == "__main__":
    unittest.main()
