import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.multimodal_router import extract_video_keyframes, process_multimodal_packet


class TestMultimodalUnified(unittest.TestCase):
    def test_fuses_text_doc_and_multi_image_budget(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            doc = base / "notes.txt"
            doc.write_text("Gesture datasets include BEAT and Trinity.", encoding="utf-8")
            img1 = base / "a.png"
            img1.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
            img2 = base / "b.png"
            img2.write_bytes(b"\x89PNG\r\n\x1a\n" + b"1" * 5000)

            with patch("actions.local_vision.analyze_image_local", return_value={"ok": True, "summary": "mock vision"}):
                pkt = process_multimodal_packet(
                    text="Analyze urgently what is in these files!",
                    images=[str(img1), str(img2)],
                    document_paths=[str(doc)],
                    max_image_bytes=1000,  # forces img2 to be skipped safely
                    screen_summary="VS Code open",
                )
            self.assertIn("text", pkt["modalities"])
            self.assertIn("image", pkt["modalities"])
            self.assertIn("document", pkt["modalities"])
            self.assertIn("screen_context", pkt["modalities"])
            self.assertEqual(len(pkt["images"]), 1)
            self.assertTrue(pkt.get("images_skipped"))
            self.assertIn("BEAT", pkt["document_context"])
            self.assertIn("tone_hint", pkt)

    def test_video_missing_ffmpeg_degrades_gracefully(self):
        with tempfile.TemporaryDirectory() as td:
            vid = Path(td) / "clip.mp4"
            vid.write_bytes(b"fake video")
            with patch("shutil.which", return_value=None):
                res = extract_video_keyframes(vid)
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "ffmpeg_missing")
            self.assertIn("ffmpeg", res["error"].lower())


if __name__ == "__main__":
    unittest.main()
