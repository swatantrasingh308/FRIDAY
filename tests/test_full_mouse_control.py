import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import confirm
from core.mouse_controller import (
    MouseController,
    _reset_rate_limit_for_tests,
    clamp_to_virtual_screen,
    compute_bezier_path,
    is_destructive_label,
    norm_to_screen,
)
from core.screen_grounding import _parse_vision_coords
from windows_skills.desktop_control import CancellationToken


class TestFullMouseControl(unittest.TestCase):
    def setUp(self):
        _reset_rate_limit_for_tests()
        confirm.bind(None, None, None)

    def tearDown(self):
        confirm.resolve(False)
        confirm.bind(None, None, None)

    def test_multi_monitor_norm_and_clamp_math(self):
        # Negative secondary monitor to the left of primary 1440x900
        bounds = {"left": -1920, "top": 0, "width": 3360, "height": 1080}
        self.assertEqual(norm_to_screen(0, 0, bounds), (-1920, 0))
        self.assertEqual(norm_to_screen(1000, 1000, bounds), (1439, 1079))
        self.assertEqual(norm_to_screen(500, 500, bounds), (-240, 540))
        self.assertEqual(clamp_to_virtual_screen(-9999, 9999, bounds), (-1920, 1079))

    def test_bezier_path_endpoints_and_smoothness(self):
        path = compute_bezier_path((100, 100), (800, 500), steps=20)
        self.assertEqual(len(path), 20)
        self.assertEqual(path[-1], (800, 500))
        # Path should progress smoothly rather than jump on step 1
        self.assertLess(path[0][0], 200)
        self.assertGreater(path[0][0], 99)

    def test_toggle_off_lock_cancel_and_rate_limit_guards(self):
        mc_off = MouseController(enabled_fn=lambda: False, dry_run=True)
        r_off = mc_off.click(100, 100)
        self.assertFalse(r_off["ok"])
        self.assertEqual(r_off["reason"], "mouse_control_disabled")

        tok = CancellationToken()
        tok.cancel()
        mc_cancel = MouseController(enabled_fn=lambda: True, cancel_token=tok, dry_run=True)
        self.assertEqual(mc_cancel.move(200, 200)["reason"], "cancelled")

        mc_lock = MouseController(enabled_fn=lambda: True, cancel_token=CancellationToken(), lock_fn=lambda: True, dry_run=True)
        self.assertEqual(mc_lock.drag(10, 10, 200, 200)["reason"], "workstation_locked")

        mc_rl = MouseController(enabled_fn=lambda: True, cancel_token=CancellationToken(), lock_fn=lambda: False, max_actions_per_min=3, dry_run=True)
        self.assertTrue(mc_rl.click(10, 10)["ok"])
        self.assertTrue(mc_rl.click(20, 20)["ok"])
        self.assertTrue(mc_rl.click(30, 30)["ok"])
        r4 = mc_rl.click(40, 40)
        self.assertFalse(r4["ok"])
        self.assertEqual(r4["reason"], "rate_limited")

    def test_destructive_labels_and_smart_click_confirmation_gate(self):
        self.assertTrue(is_destructive_label("Delete File"))
        self.assertTrue(is_destructive_label("Uninstall App"))
        self.assertTrue(is_destructive_label("Buy Now"))
        self.assertTrue(is_destructive_label("Send Email"))
        self.assertFalse(is_destructive_label("Open Downloads"))
        self.assertFalse(is_destructive_label("Play Music"))

        from actions import computer_control as cc
        shown = []
        confirm.bind(show=lambda t, d: shown.append((t, d)), hide=lambda: None, log=lambda m: None)
        with patch.object(cc, "_screen_find", return_value={"found": True, "tier": "uia", "x": 500, "y": 400, "label": "Delete Forever", "confidence": 0.99}):
            res = cc.computer_control({"action": "smart_click", "description": "Delete Forever"})
        self.assertIn("CONFIRMATION_PENDING", res)
        self.assertEqual(len(shown), 1)
        self.assertIn("Delete Forever", shown[0][0])

    def test_vision_json_and_fallback_coord_parsing(self):
        j = _parse_vision_coords('```json\n{"found": true, "x_norm": 420, "y_norm": 610, "label": "Save", "confidence": 0.92}\n```')
        self.assertEqual(j["x_norm"], 420.0)
        self.assertEqual(j["label"], "Save")
        self.assertIsNone(_parse_vision_coords('{"found": false}'))
        fb = _parse_vision_coords("center is 350, 720")
        self.assertEqual((fb["x_norm"], fb["y_norm"]), (350.0, 720.0))


if __name__ == "__main__":
    unittest.main()
