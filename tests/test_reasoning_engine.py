import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.reasoning_engine import (
    ReasoningEngine,
    assess_complexity,
    build_reasoning_plan,
    verify_tool_result,
)


class TestReasoningEngine(unittest.TestCase):
    def test_complexity_router_fast_vs_deep(self):
        fast = assess_complexity("What time is it?")
        self.assertEqual(fast["tier"], "fast")
        self.assertFalse(fast["needs_plan"])

        deep = assess_complexity("Compare these two architectures step by step and then debug the root cause", has_attachments=True)
        self.assertEqual(deep["tier"], "deep")
        self.assertTrue(deep["needs_plan"])
        self.assertGreaterEqual(deep["score"], 0.45)

    def test_grounded_tool_verification_catches_failures_and_pending(self):
        ok = verify_tool_result("open_app", {"ok": True, "verified": True, "detail": "Opened Notepad."})
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["verified"])

        fail = verify_tool_result("iot_control", '{"ok": false, "status": "not_configured", "error": "IoT hub not configured"}')
        self.assertFalse(fail["ok"])
        self.assertEqual(fail["status"], "not_configured")
        self.assertIn("Configure", fail["suggestion"])

        pend = verify_tool_result("computer_settings", "[CONFIRMATION_PENDING] Shutdown awaiting user click.")
        self.assertFalse(pend["ok"])
        self.assertTrue(pend["pending"])

        empty = verify_tool_result("file_processor", "")
        self.assertFalse(empty["ok"])

    def test_fallback_ladder_gemini_to_local_to_offline(self):
        def bad_gemini(*_a, **_kw):
            raise RuntimeError("429 quota")

        eng_local = ReasoningEngine(
            gemini_fn=bad_gemini,
            local_llm_fn=lambda p, **_kw: f"local:{p}",
            offline_fn=lambda p: f"off:{p}",
        )
        r1 = eng_local.reason("Explain recursion")
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["provider"], "local_llm")
        self.assertIn("gemini:429 quota", r1["errors"])

        def bad_local(*_a, **_kw):
            raise RuntimeError("ollama down")

        eng_off = ReasoningEngine(
            gemini_fn=bad_gemini,
            local_llm_fn=bad_local,
            offline_fn=lambda p: "Offline extractive summary.",
        )
        r2 = eng_off.reason("Summarize")
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["provider"], "offline_fallback")

    def test_async_smart_offload_and_plan(self):
        plan = build_reasoning_plan("Check git status and then run tests")
        self.assertGreaterEqual(len(plan["steps"]), 2)

        done = threading.Event()
        got = {}
        eng = ReasoningEngine(gemini_fn=lambda p, **_kw: f"deep:{p}")
        eng.offload_async("Analyze PDF", lambda res: (got.update(res), done.set()))
        self.assertTrue(done.wait(timeout=3.0))
        self.assertTrue(got["ok"])
        self.assertEqual(got["text"], "deep:Analyze PDF")


if __name__ == "__main__":
    unittest.main()
