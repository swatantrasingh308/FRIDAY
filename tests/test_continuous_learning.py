import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from intelligence.engine import AdaptiveIntelligence


class TestContinuousLearning(unittest.TestCase):
    def test_consolidation_protects_pinned_and_expires_stale_low_value(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "intel.db"
            eng = AdaptiveIntelligence(db_path=db_path, migrate_legacy=False, start_evaluator=False)
            try:
                old_ts = time.time() - 90 * 86400.0
                r_stale = eng.memory.save_memory("temp note", category="notes", memory_key="tmp1", importance=0.1, confirmed=False, pinned=False)
                r_keep = eng.memory.save_memory("Swat prefers concise Hinglish", category="preferences", memory_key="style", importance=0.2, confirmed=True, pinned=True)
                self.assertTrue(r_stale["saved"] and r_keep["saved"])
                eng.db.execute("UPDATE memories SET last_accessed=? WHERE memory_id=?", (old_ts, r_stale["memory_id"]))
                eng.db.execute("UPDATE memories SET last_accessed=? WHERE memory_id=?", (old_ts, r_keep["memory_id"]))

                cons = eng.consolidate_memories(max_age_days=45.0, min_importance=0.25)
                self.assertEqual(cons["expired"], 1)
                self.assertEqual(cons["kept"], 1)

                # Secret detection blocks API keys
                sec = eng.memory.save_memory("GEMINI_API_KEY=AIzaSyDummySecretValueForUnitTest9999999", category="notes")
                self.assertFalse(sec["saved"])

                # Contradiction preserves edit history
                eng.memory.save_memory("Theme is blue", category="preferences", memory_key="theme", confirmed=True)
                upd = eng.memory.save_memory("Theme is gold", category="preferences", memory_key="theme", confirmed=True)
                self.assertEqual(upd["action"], "updated_contradiction")

                # Unified recall & UI summary return structured non-fake output
                rec = eng.unified_recall("concise Hinglish")
                self.assertTrue(rec["ok"])
                self.assertIn("semantic", rec["sources"])

                ui = eng.summary_for_ui()
                self.assertTrue(ui["ok"])
                self.assertIn("not retrained locally", ui["note"])
            finally:
                eng.close()


if __name__ == "__main__":
    unittest.main()
