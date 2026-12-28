import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.iot_hub import IoTHub
from intelligence.decision_engine import CONSEQUENTIAL_ACTIONS


class _FakeResp:
    def __init__(self, status=200):
        self.status = status
    def __enter__(self):
        return self
    def __exit__(self, *_a):
        return False


class TestSystemAndIoT(unittest.TestCase):
    def test_unconfigured_iot_hub_reports_honestly(self):
        with tempfile.TemporaryDirectory() as td:
            hub = IoTHub(store_path=Path(td) / "iot.json", ha_url="", ha_token="")
            st = hub.hub_status()
            self.assertFalse(st["configured"])
            self.assertIn("not configured", st["message"].lower())
            self.assertEqual(hub.list_devices(), [])

            ctrl = hub.control_device("office_light", "on")
            self.assertFalse(ctrl["ok"])
            self.assertEqual(ctrl["status"], "not_configured")

            # Fake local-only devices are rejected
            bad_reg = hub.register_device("fake_lamp", "Fake Lamp")
            self.assertFalse(bad_reg["ok"])
            self.assertEqual(bad_reg["status"], "not_configured")

    def test_mocked_home_assistant_adapter_and_lock_confirmation(self):
        captured = []

        def fake_open(req, timeout=5.0):
            captured.append((req.full_url, req.headers.get("Authorization"), req.data))
            return _FakeResp(200)

        with tempfile.TemporaryDirectory() as td:
            hub = IoTHub(
                store_path=Path(td) / "iot.json",
                ha_url="http://127.0.0.1:8123",
                ha_token="test_token_only",
                http_opener=fake_open,
            )
            reg = hub.register_device("door", "Entry Lock", device_type="lock", ha_entity_id="lock.entry")
            self.assertTrue(reg["ok"])

            # Sensitive lock requires confirmation
            denied = hub.control_device("door", "unlock", confirmed=False)
            self.assertFalse(denied["ok"])
            self.assertTrue(denied["requires_confirmation"])
            self.assertEqual(len(captured), 0)

            allowed = hub.control_device("door", "unlock", confirmed=True)
            self.assertTrue(allowed["ok"])
            self.assertTrue(allowed["verified"])
            self.assertEqual(len(captured), 1)
            self.assertIn("/api/services/lock/unlock", captured[0][0])

    def test_consequential_os_actions_remain_confirmation_gated(self):
        for act in ("shutdown", "restart", "delete_file", "permanent_delete", "toggle_wifi", "send_email"):
            self.assertIn(act, CONSEQUENTIAL_ACTIONS)


if __name__ == "__main__":
    unittest.main()
