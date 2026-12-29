import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import confirm
from ui_friday_web import _EventHub, _FridayHTTPServer


class TestConfirmBridge(unittest.TestCase):
    def tearDown(self):
        confirm.resolve(False)
        confirm.bind(None, None, None)

    def test_pending_info_and_http_confirm_gate(self):
        shown = []
        hidden = []
        logs = []
        ran = threading.Event()
        answers = []

        confirm.bind(
            show=lambda t, d: shown.append((t, d)),
            hide=lambda: hidden.append(True),
            log=logs.append,
        )

        msg = confirm.request("restart", "Restart this computer", "Save your open work first.", lambda: (ran.set() or "Restarting"))
        self.assertIn("CONFIRMATION_PENDING", msg)
        info = confirm.pending_info()
        self.assertEqual(info, {"title": "Restart this computer", "detail": "Save your open work first."})
        self.assertEqual(confirm.pending_title(), "Restart this computer")

        with tempfile.TemporaryDirectory() as td:
            hub = _EventHub()
            srv = _FridayHTTPServer(
                directory=Path(td),
                hub=hub,
                on_command=lambda t, f: None,
                on_action=lambda k: None,
                on_feedback=lambda t, e: None,
                on_confirm=lambda acc: (answers.append(acc), confirm.resolve(acc)),
                get_status=lambda: {"pending_confirm": confirm.pending_info()},
            )
            try:
                # Health endpoint surfaces active pending_confirm
                with urllib.request.urlopen(f"{srv.url}api/health", timeout=3.0) as r:
                    hp = json.loads(r.read().decode("utf-8"))
                self.assertEqual(hp["pending_confirm"]["title"], "Restart this computer")

                # Non-boolean payload is rejected (400)
                bad_req = urllib.request.Request(
                    f"{srv.url}api/confirm",
                    data=json.dumps({"accepted": "yes"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req, timeout=3.0)
                self.assertEqual(ctx.exception.code, 400)

                # Boolean true approves and runs the parked action off-thread
                ok_req = urllib.request.Request(
                    f"{srv.url}api/confirm",
                    data=json.dumps({"accepted": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(ok_req, timeout=3.0) as r:
                    res = json.loads(r.read().decode("utf-8"))
                self.assertTrue(res["ok"])
                self.assertTrue(ran.wait(timeout=2.0))
                self.assertEqual(answers, [True])
                self.assertIsNone(confirm.pending_info())
                self.assertTrue(hidden)
            finally:
                srv.close()

    def test_cancel_does_not_execute_action(self):
        executed = []
        confirm.bind(show=lambda t, d: None, hide=lambda: None, log=lambda m: None)
        confirm.request("shutdown", "Shut down this computer", "Closes all apps.", lambda: executed.append("boom") or "bye")
        confirm.resolve(False)
        time.sleep(0.05)
        self.assertEqual(executed, [])
        self.assertIsNone(confirm.pending_info())


if __name__ == "__main__":
    unittest.main()
