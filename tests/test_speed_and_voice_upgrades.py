import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import screen_grounding as sg
from memory.config_manager import get_turn_tuning


class TestSpeedAndVoiceUpgrades(unittest.TestCase):
    def test_fast_jpeg_dramatically_smaller_than_raw_hidpi_png(self):
        # Build a realistic continuous-tone HiDPI screen-sized image
        import os
        img = Image.frombytes("RGB", (2880, 1800), os.urandom(2880 * 1800 * 3))
        png_buf = io.BytesIO()
        img.save(png_buf, format="PNG")
        jpg = sg._encode_fast_jpeg(img, max_width=1280, quality=78)
        self.assertLess(len(jpg), len(png_buf.getvalue()) // 3)
        decoded = Image.open(io.BytesIO(jpg))
        self.assertEqual(decoded.width, 1280)
        self.assertEqual(decoded.height, 800)

    def test_uia_skips_chrome_dom_crawl_for_speed(self):
        with patch.object(sg, "_foreground_proc_and_hwnd", return_value=(1234, "chrome.exe")):
            self.assertIsNone(sg.find_via_uia("Read reviews"))

    def test_ocr_skips_pure_visual_icon_queries(self):
        self.assertIsNone(sg.find_via_ocr("Gmail icon"))
        self.assertIsNone(sg.find_via_ocr("red circle logo"))

    def test_turn_tuning_snappy_defaults(self):
        with patch("memory.config_manager.load_api_keys", return_value={}):
            t = get_turn_tuning()
        self.assertTrue(t["enabled"])
        self.assertEqual(t["silence_ms"], 480)
        self.assertEqual(t["prefix_ms"], 140)

    def test_browser_click_fails_fast_when_page_closed(self):
        import asyncio
        from actions.browser_control import _BrowserSession

        class _ClosedPage:
            def is_closed(self):
                return True

        sess = _BrowserSession("chrome")
        async def _noop_launch():
            return None
        sess._launch = _noop_launch
        sess._page = _ClosedPage()
        sess._context = type("Ctx", (), {"new_page": None})()
        # Override _get_page to return closed page directly (verifying click guard)
        async def _gp():
            return _ClosedPage()
        sess._get_page = _gp
        out = asyncio.run(sess.click(text="Submit"))
        self.assertIn("closed", out.lower())
        self.assertIn("smart_click", out)


if __name__ == "__main__":
    unittest.main()
