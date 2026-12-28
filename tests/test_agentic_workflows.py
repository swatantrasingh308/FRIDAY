import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.workflow_engine import load_checkpoint, run_workflow_dag


class TestAgenticWorkflows(unittest.TestCase):
    def test_dag_parallel_read_only_and_dependency_order(self):
        order = []
        lock = threading.Lock()
        barrier_hit = threading.Event()
        active_ro = {"n": 0, "max": 0}

        def runner(tool, args):
            if tool.startswith("ro_"):
                with lock:
                    active_ro["n"] += 1
                    active_ro["max"] = max(active_ro["max"], active_ro["n"])
                    if active_ro["n"] >= 2:
                        barrier_hit.set()
                barrier_hit.wait(timeout=0.5)
                time.sleep(0.05)
                with lock:
                    active_ro["n"] -= 1
            with lock:
                order.append(tool)
            return f"ok:{tool}:{args.get('dep', '')}"

        steps = [
            {"step_id": "a", "tool": "ro_1", "read_only": True},
            {"step_id": "b", "tool": "ro_2", "read_only": True},
            {"step_id": "c", "tool": "summarize", "depends_on": ["a", "b"], "args": {"dep": "{{a}}"}},
        ]
        res = run_workflow_dag("parallel_demo", steps, runner)
        self.assertTrue(res["ok"])
        self.assertEqual(active_ro["max"], 2)
        self.assertEqual(order[-1], "summarize")

    def test_retry_checkpoint_resume_and_confirm_gate(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "wf.db"
            attempts = {"n": 0}

            def flaky_runner(tool, _args):
                if tool == "flaky":
                    attempts["n"] += 1
                    if attempts["n"] < 2:
                        return "Error: temporary blip"
                return f"done:{tool}"

            steps = [
                {"step_id": "s1", "tool": "flaky", "retry_max": 1, "reversible": True},
                {"step_id": "s2", "tool": "delete_file", "depends_on": ["s1"], "risk_level": "high"},
            ]
            progress = []
            paused = run_workflow_dag(
                "gated_wf", steps, flaky_runner,
                checkpoint_db=db, run_id="run1",
                confirm_fn=lambda _st: False,
                on_progress=progress.append,
            )
            self.assertFalse(paused["ok"])
            self.assertEqual(paused["status"], "awaiting_confirmation")
            self.assertEqual(attempts["n"], 2)

            cp = load_checkpoint(db, "run1")
            self.assertIsNotNone(cp)
            self.assertEqual(cp["status"], "awaiting_confirmation")

            resumed = run_workflow_dag(
                "gated_wf", steps, flaky_runner,
                checkpoint_db=db, run_id="run1",
                confirm_fn=lambda _st: True,
                resume_state=cp["state"],
            )
            self.assertTrue(resumed["ok"])
            self.assertEqual(attempts["n"], 2)  # s1 was NOT re-executed on resume!

    def test_cycle_detection_and_cancel_event(self):
        bad = [
            {"step_id": "x", "tool": "a", "depends_on": ["y"]},
            {"step_id": "y", "tool": "b", "depends_on": ["x"]},
        ]
        cyc = run_workflow_dag("cyc", bad, lambda t, a: "ok")
        self.assertEqual(cyc["status"], "cycle_detected")

        cancel = threading.Event()
        cancel.set()
        c_res = run_workflow_dag("c", [{"step_id": "a", "tool": "t"}], lambda t, a: "ok", cancel_event=cancel)
        self.assertEqual(c_res["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
