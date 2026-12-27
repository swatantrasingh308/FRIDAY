"""
Comprehensive regression & feature suite verifying:
1. Durable Gemini API key persistence (keyring + DPAPI + config preservation, non-destructive setup, non-auth 1007 handling)
2. All 30 requested AI system upgrades across core, intelligence, actions, and UI modules.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class DurableGeminiKeyTests(unittest.TestCase):
    def test_key_persists_across_config_clear_and_non_destructive_save(self):
        import memory.config_manager as cm
        fake_key = "AQ." + "TestKeyPersist1234567890abcdefghijk"
        mem_vault: dict[str, str] = {}
        dpapi_vault: dict[str, str] = {}

        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            cfg_dir.mkdir(parents=True, exist_ok=True)
            cfg_file = cfg_dir / "api_keys.json"
            user_dir = Path(tmp) / "appdata"
            user_dir.mkdir(parents=True, exist_ok=True)
            cfg_file.write_text(json.dumps({
                "assistant_name": "F.R.I.D.A.Y.",
                "ui_color": "#00d4ff",
                "voice_name": "Charon",
                "gemini_api_key": "",
            }), encoding="utf-8")

            def _set_sec(name, val):
                mem_vault[name] = val
                dpapi_vault[name] = val
                return True

            def _get_sec(name):
                return mem_vault.get(name) or dpapi_vault.get(name) or ""

            with (
                patch.object(cm, "CONFIG_FILE", cfg_file),
                patch.object(cm, "CONFIG_DIR", cfg_dir),
                patch.object(cm, "user_data_dir", return_value=user_dir),
                patch("core.secret_store.set_secret", side_effect=_set_sec),
                patch("core.secret_store.get_secret", side_effect=_get_sec),
            ):
                cm.save_api_keys(fake_key, os_system="windows")
                self.assertTrue(cm.is_configured())
                saved = json.loads(cfg_file.read_text(encoding="utf-8"))
                # Existing keys MUST be preserved
                self.assertEqual(saved["assistant_name"], "F.R.I.D.A.Y.")
                self.assertEqual(saved["ui_color"], "#00d4ff")
                self.assertEqual(saved["voice_name"], "Charon")
                self.assertEqual(cm.get_gemini_key(), fake_key)

                # Even if api_keys.json is overwritten/cleared externally, get_gemini_key recovers from secret/DPAPI store
                cfg_file.write_text(json.dumps({"assistant_name": "F.R.I.D.A.Y."}), encoding="utf-8")
                self.assertEqual(cm.get_gemini_key(), fake_key)
                self.assertTrue(cm.is_configured())

    def test_is_auth_key_error_does_not_falsely_flag_1007_protocol(self):
        import main as friday_main
        self.assertFalse(friday_main._is_auth_key_error("1007 None. Invalid frame payload data"))
        self.assertFalse(friday_main._is_auth_key_error("WebSocket closed 1007 invalid argument in setup"))
        self.assertTrue(friday_main._is_auth_key_error("API key not valid. Please pass a valid API key. (API_KEY_INVALID)"))


class ThirtyUpgradesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self._dbs: list = []

    def tearDown(self) -> None:
        for db in self._dbs:
            try:
                db.close()
            except Exception:
                pass
        self._tmp.cleanup()

    def _open_db(self, name: str):
        from storage.database import IntelligenceDB
        db = IntelligenceDB(self.tmp_dir / name)
        self._dbs.append(db)
        return db

    def test_01_nlp_nuance_and_decision_engine(self):
        from core.local_nlp import analyze_nuance, fuzzy_ratio
        from intelligence.decision_engine import IntentClassifier

        self.assertGreater(fuzzy_ratio("configuration", "configuraton"), 0.85)
        n1 = analyze_nuance("My build broke again right now, fix urgently!!")
        self.assertGreaterEqual(n1["urgency"], 0.6)
        self.assertEqual(n1["sentiment"], "negative")
        n2 = analyze_nuance("Do NOT delete that file, wait maybe later")
        self.assertIn("negated", n2["modifiers"])
        self.assertIn("hedged", n2["modifiers"])
        self.assertTrue(len(n2["negated_terms"]) >= 1)

        ic = IntentClassifier().classify("Do not delete main.py, just explain the traceback quickly!")
        self.assertIn("nuance", ic)
        self.assertIn("negated", ic["nuance"]["modifiers"])

    def test_02_tool_runtime_cache_and_parallel_classification(self):
        from core.tool_runtime import ToolRuntime
        rt = ToolRuntime()
        calls = {"n": 0}
        def _work():
            calls["n"] += 1
            return f"ok-{calls['n']}"
        r1, _ms1, hit1 = rt.run_timed("system_status", {}, _work)
        r2, _ms2, hit2 = rt.run_timed("system_status", {}, _work)
        self.assertFalse(hit1)
        self.assertTrue(hit2)
        self.assertEqual(r1, r2)
        self.assertEqual(calls["n"], 1)
        self.assertTrue(ToolRuntime.is_parallel_safe("web_search"))
        self.assertFalse(ToolRuntime.is_parallel_safe("file_controller"))

    def test_03_04_multi_turn_memory_and_context_extraction(self):
        from intelligence.memory_system import MemorySystem
        from intelligence.privacy import PrivacyManager
        from intelligence.context_extractor import extract_entities, extract_action_items, build_context_summary

        db = self._open_db("intel.db")
        pm = PrivacyManager(db)
        ms = MemorySystem(db, pm)
        ms.short_term.record_user("Review config/settings.json and remind me tomorrow to email dev@example.com")
        ms.short_term.record_assistant("I will check config/settings.json.")
        ms.save_session_thread(user_id="u1")

        ms2 = MemorySystem(db, pm)
        self.assertGreater(ms2.restore_session_thread(user_id="u1"), 0)
        self.assertIn("config/settings.json", ms2.short_term.last_user_message)

        ents = extract_entities("Open https://example.com and check C:\\work\\app.py with dev@example.com")
        self.assertTrue(ents["urls"])
        self.assertTrue(ents["emails"])
        self.assertTrue(ents["paths"])
        items = extract_action_items("Please refactor app.py; also remind me to run tests")
        self.assertGreaterEqual(len(items), 1)
        summary = build_context_summary("Please check app.py", ["app.py"])
        self.assertIsInstance(summary, dict)
        self.assertIn("entities", summary)

    def test_05_proactive_error_guard(self):
        from core.error_guard import CircuitBreaker, preflight_tool, format_actionable_error, retry_with_backoff

        cb = CircuitBreaker(failure_threshold=2, recovery_sec=30.0)
        cb.record_failure("flaky_api", "503")
        self.assertFalse(cb.is_open("flaky_api"))
        cb.record_failure("flaky_api", "503")
        self.assertTrue(cb.is_open("flaky_api"))

        attempts = {"n": 0}
        def _flaky():
            attempts["n"] += 1
            if attempts["n"] < 2:
                raise TimeoutError("timed out")
            return "recovered"
        self.assertEqual(retry_with_backoff(_flaky, retries=2, base_delay=0.01), "recovered")
        _p, err = preflight_tool("file_processor", {"file_path": str(self.tmp_dir / "missing_xyz.pdf")})
        self.assertIsNotNone(err)
        self.assertIn("pip install", format_actionable_error("demo", ImportError("No module named 'xyzmod'")))

    def test_06_18_local_vision_and_visual_pattern_matching(self):
        import cv2
        from core.local_vision import analyze_image_local, match_template_pattern

        scene = np.zeros((160, 160, 3), dtype=np.uint8)
        cv2.rectangle(scene, (60, 50), (100, 90), (0, 220, 255), -1)
        tmpl = scene[50:90, 60:100].copy()

        ok, enc = cv2.imencode(".png", scene)
        self.assertTrue(ok)
        res = analyze_image_local(enc.tobytes(), include_faces=False)
        self.assertEqual(res["patterns"]["theme"], "dark")
        self.assertEqual(len(res["dhash"]), 16)

        m = match_template_pattern(scene, tmpl, min_confidence=0.8)
        self.assertTrue(m["matched"])
        self.assertGreaterEqual(m["confidence"], 0.9)

    def test_07_expanded_automation_workflows(self):
        from core.workflow_engine import save_workflow_chain, list_workflow_chains, run_workflow_chain

        store = self.tmp_dir / "workflows.json"
        save_workflow_chain(
            "daily_check",
            steps=[
                {"tool": "system_status", "args": {}},
                {"tool": "reminder", "args": {"action": "list", "note": "{{prev_result}}"}},
            ],
            store_path=store,
        )
        listed = list_workflow_chains(store_path=store)
        self.assertEqual(len(listed["custom_chains"]), 1)
        seen = []
        def _runner(tool, args):
            seen.append((tool, args))
            return f"{tool}_ok"
        out = run_workflow_chain("daily_check", _runner, store_path=store)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["results"]), 2)
        self.assertEqual(seen[1][1]["note"], "system_status_ok")

    def test_08_voice_profiles_and_tts_rate(self):
        import memory.config_manager as cm
        from core.tts import EdgeTTSEngine, _rate_float_to_edge_str

        self.assertEqual(_rate_float_to_edge_str(1.2), "+20%")
        self.assertEqual(_rate_float_to_edge_str(0.8), "-20%")
        eng = EdgeTTSEngine(voice="en-US-GuyNeural", rate="+15%")
        self.assertEqual(eng.rate, "+15%")

        cfg_dir = self.tmp_dir / "cfg_vp"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        cfg = cfg_dir / "api_keys.json"
        with patch.object(cm, "CONFIG_FILE", cfg), patch.object(cm, "CONFIG_DIR", cfg_dir):
            cm.save_voice_profile("briefing", {"live_voice": "Kore", "speech_rate": 1.15, "tone_style": "crisp"})
            prof = cm.get_active_voice_profile()
            self.assertEqual(prof["live_voice"], "Kore")
            self.assertAlmostEqual(prof["speech_rate"], 1.15)
            self.assertIn("commander", cm.get_voice_profiles())

    def test_09_more_file_types_and_local_parsing(self):
        from actions.file_processor import _detect_type, file_processor

        toml_p = self.tmp_dir / "app.toml"
        toml_p.write_text('[app]\nname = "F.R.I.D.A.Y."\nversion = 2\n', encoding="utf-8")
        nb_p = self.tmp_dir / "analysis.ipynb"
        nb_p.write_text(json.dumps({"cells": [{"cell_type": "code", "source": ["print(42)"]}], "metadata": {"kernelspec": {"language": "python"}}}), encoding="utf-8")
        html_p = self.tmp_dir / "page.html"
        html_p.write_text("<html><body><h1>Hello World</h1><a href='https://x.com'>Link</a></body></html>", encoding="utf-8")
        srt_p = self.tmp_dir / "subs.srt"
        srt_p.write_text("1\n00:00:01,000 --> 00:00:02,000\nFirst subtitle line\n", encoding="utf-8")
        eml_p = self.tmp_dir / "mail.eml"
        eml_p.write_text("From: a@test.com\nTo: b@test.com\nSubject: Demo\n\nBody hello.", encoding="utf-8")
        ics_p = self.tmp_dir / "cal.ics"
        ics_p.write_text("BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Sync\nDTSTART:20261227T090000Z\nEND:VEVENT\nEND:VCALENDAR\n", encoding="utf-8")
        jsonl_p = self.tmp_dir / "rows.jsonl"
        jsonl_p.write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
        db_p = self.tmp_dir / "sample.sqlite"
        con = sqlite3.connect(str(db_p))
        con.execute("CREATE TABLE items(id INT, name TEXT)")
        con.execute("INSERT INTO items VALUES (1, 'one')")
        con.commit()
        con.close()
        ep_p = self.tmp_dir / "book.epub"
        with zipfile.ZipFile(ep_p, "w") as zf:
            zf.writestr("ch1.html", "<html><body>Chapter One text</body></html>")

        self.assertEqual(_detect_type(toml_p), "config")
        self.assertEqual(_detect_type(nb_p), "notebook")
        self.assertEqual(_detect_type(html_p), "html")
        self.assertEqual(_detect_type(srt_p), "subtitle")
        self.assertEqual(_detect_type(eml_p), "email")
        self.assertEqual(_detect_type(ics_p), "calendar")
        self.assertEqual(_detect_type(jsonl_p), "jsonl")
        self.assertEqual(_detect_type(db_p), "database")
        self.assertEqual(_detect_type(ep_p), "ebook")

        self.assertIn("TOML", file_processor({"file_path": str(toml_p), "action": "validate"}))
        self.assertIn("1 cells", file_processor({"file_path": str(nb_p), "action": "info"}))
        self.assertIn("https://x.com", file_processor({"file_path": str(html_p), "action": "links"}))
        self.assertIn("1 cues", file_processor({"file_path": str(srt_p), "action": "info"}))
        self.assertIn("Subject: Demo", file_processor({"file_path": str(eml_p), "action": "info"}))
        self.assertIn("Sync", file_processor({"file_path": str(ics_p), "action": "list"}))
        self.assertIn("2 valid records", file_processor({"file_path": str(jsonl_p), "action": "validate"}))
        self.assertIn("items (1 rows)", file_processor({"file_path": str(db_p), "action": "info"}))
        self.assertIn("1 readable sections", file_processor({"file_path": str(ep_p), "action": "info"}))

    def test_10_realtime_translation(self):
        from core.translator import translate_text_realtime
        res = translate_text_realtime("hello", target_lang="hi", source_lang="en", prefer_offline=True)
        self.assertEqual(res["translated"], "नमस्ते")
        res2 = translate_text_realtime("Namaste", target_lang="en", source_lang="hinglish", prefer_offline=True)
        self.assertEqual(res2["translated"], "Hello")

    def test_11_13_15_preferences_predictor_and_param_learning(self):
        from intelligence.privacy import PrivacyManager
        from intelligence.profile_manager import ProfileManager
        from intelligence.param_learner import ToolParameterLearner
        from intelligence.predictor import TaskPredictor

        db = self._open_db("adapt.db")
        pm = ProfileManager(db, PrivacyManager(db))
        pm.extract_preferences_from_text("Please always reply in bullet points and keep responses concise")
        self.assertEqual(pm.get_effective_preference("response_style", ""), "bullets")

        pl = ToolParameterLearner(db)
        for _ in range(3):
            pl.record("code_helper", "coding", {"language": "python"}, ok=True, latency_ms=120.0)
        applied = pl.apply_defaults("code_helper", {}, intent="coding")
        self.assertEqual(applied.get("language"), "python")

        pred = TaskPredictor(db)
        sugs = pred.predict(recent_files=["app.py"], system_snapshot={"ram_percent": 90})
        self.assertGreaterEqual(len(sugs), 2)

    def test_12_system_metric_insights(self):
        from actions.system_monitor import get_system_status
        ins = get_system_status()
        self.assertIn("health_score", ins)
        self.assertIn("disk", ins)
        self.assertIsInstance(ins["top_processes"], list)

    def test_14_27_29_security_compression_and_privacy(self):
        from core.security import atomic_write_json, redact_secrets, is_sensitive_window_title, safe_resolve_within
        from core.compression import compress_json, decompress_json, quantize_vector_int8, dequantize_vector_int8
        from intelligence.privacy import PrivacyManager

        p = self.tmp_dir / "state.json"
        atomic_write_json(p, {"ok": True})
        self.assertTrue(json.loads(p.read_text(encoding="utf-8"))["ok"])

        sample = "key=AQ.SecretToken1234567890abcdef and mail=test@user.org"
        red = redact_secrets(sample, include_pii=True)
        self.assertNotIn("AQ.SecretToken", red)
        self.assertNotIn("test@user.org", red)
        self.assertTrue(is_sensitive_window_title("1Password - Vault"))
        with self.assertRaises(ValueError):
            safe_resolve_within(Path("C:/Windows/System32/drivers/etc/hosts"), [self.tmp_dir])

        blob = compress_json({"items": list(range(100)), "msg": "hello" * 20})
        self.assertEqual(decompress_json(blob)["items"][50], 50)
        q, sc = quantize_vector_int8(np.array([0.5, -0.25, 1.0], dtype=np.float32))
        rec = dequantize_vector_int8(q, sc)
        self.assertAlmostEqual(float(rec[2]), 1.0, places=1)

        db = self._open_db("priv.db")
        pc = PrivacyManager(db)
        pc.set_allow_cloud_vision(False)
        ok, reason = pc.check_screen_capture_allowed("Notepad")
        self.assertFalse(ok)
        self.assertEqual(reason, "cloud_vision_disabled")

    def test_16_cross_app_data_flow(self):
        from core.cross_app_bus import CrossAppDataBus
        bus = CrossAppDataBus()
        bus.publish("research", {"topic": "AI"}, source_app="browser")
        latest = bus.latest("research")
        self.assertEqual(latest["source_app"], "browser")
        out_f = self.tmp_dir / "pipe.txt"
        with patch("core.cross_app_bus.safe_resolve_within", return_value=out_f):
            ok, _msg = bus.pipe_to_file("piped content", out_f)
            self.assertTrue(ok)
            self.assertEqual(out_f.read_text(encoding="utf-8"), "piped content")

    def test_17_offline_capability(self):
        from core.offline_engine import summarize_offline, handle_offline_command
        text = "Python is fast for prototyping. F.R.I.D.A.Y. runs offline diagnostics cleanly. Always check AST before saving files. Tests prevent regressions."
        s = summarize_offline(text, max_sentences=2)
        self.assertTrue(len(s) > 10)
        res = handle_offline_command("check system status cpu and ram")
        self.assertIn("Offline System Status", res)

    def test_19_contextual_reminders(self):
        from core.contextual_reminders import ContextualReminderEngine, parse_natural_time

        dt, rec = parse_natural_time("every day at 09:00")
        self.assertIsNotNone(dt)
        self.assertEqual(rec, "daily")

        db = self._open_db("rem.db")
        eng = ContextualReminderEngine(db)
        eng.add_reminder("Check Docker containers", trigger_type="app_focus", trigger_spec={"app": "vscode"})
        eng.add_reminder("High memory alert", trigger_type="metric", trigger_spec={"metric": "ram_percent", "op": ">=", "threshold": 80})
        fired = eng.evaluate_due(active_app="Code.exe (vscode)", metrics={"ram_percent": 92.0})
        self.assertEqual(len(fired), 2)

    def test_20_21_code_ast_validation_and_debugger(self):
        from actions.code_helper import _validate_and_fix_code
        from core.debugger import check_python_ast, parse_traceback, trace_python_snippet, collect_friday_diagnostics

        code, note = _validate_and_fix_code("def add(a, b):\n    return a + b\n", "python", "add numbers", model=None)
        self.assertIn("passed", note.lower())

        bad = check_python_ast("def broken(:\n  pass")
        self.assertFalse(bad["valid"])
        tr = trace_python_snippet("x = 2\ny = x * 3\nprint(y)")
        self.assertTrue(tr["ok"])
        self.assertIn("6", tr["stdout"])
        tb = parse_traceback('Traceback (most recent call last):\n  File "demo.py", line 4, in f\nValueError: bad input')
        self.assertEqual(tb["error_type"], "ValueError")
        diag = collect_friday_diagnostics()
        self.assertIn("tool_runtime", diag)
        self.assertIn("perf_tuner", diag)

    def test_22_23_hybrid_search_and_neural_opt(self):
        from core.search_engine import hybrid_search_records, rerank_web_results
        from intelligence.neural_opt import QuantizedMLP, batch_cosine_topk, optimize_runtime_threads

        recs = [
            {"id": 1, "text": "Configuration manager saves Gemini API key safely"},
            {"id": 2, "text": "Weekend pizza recipe with mozzarella"},
        ]
        hits = hybrid_search_records("configuraton gemini api", recs, text_key="text", limit=2)
        self.assertEqual(hits[0]["id"], 1)
        rr = rerank_web_results("python fastapi tutorial", [{"title": "Cooking pasta"}, {"title": "Python FastAPI official guide"}])
        self.assertIn("FastAPI", rr[0]["title"])

        mlp = QuantizedMLP(in_dim=8, hidden_dim=12, out_dim=4)
        loss = mlp.train_step(np.ones(8, dtype=np.float32), target_idx=2, reward=1.0)
        self.assertGreaterEqual(loss, 0.0)
        out = mlp.forward(np.ones(8, dtype=np.float32), quantized=True)
        self.assertEqual(out.shape, (4,))
        top = batch_cosine_topk(np.array([1.0, 0.0]), np.array([[1.0, 0.0], [0.0, 1.0]]), top_k=1)
        self.assertEqual(top[0][0], 0)
        self.assertGreaterEqual(optimize_runtime_threads()["inference_threads"], 1)

    def test_24_scheduler(self):
        from core.scheduler import IntelligentScheduler, PRIORITY_HIGH, PRIORITY_LOW

        sched = IntelligentScheduler(max_workers=2)
        try:
            f1 = sched.submit(lambda x: x * 2, 21, priority=PRIORITY_HIGH, task_key="double_21")
            f2 = sched.submit(lambda: "low", priority=PRIORITY_LOW)
            self.assertEqual(f1.result(timeout=5.0), 42)
            self.assertEqual(f2.result(timeout=5.0), "low")
            self.assertGreaterEqual(sched.stats()["completed"], 2)
        finally:
            sched.shutdown()

    def test_25_26_ui_animations_and_multimodal_widgets(self):
        from PyQt6.QtWidgets import QApplication, QWidget
        from ui_animations import animate_overlay_in
        from ui import FileDropZone

        app = QApplication.instance() or QApplication([])
        w = QWidget()
        animate_overlay_in(w, reduced_effects=True)
        self.assertTrue(w.isVisible())
        w.close()

        fz = FileDropZone()
        f1 = self.tmp_dir / "a.txt"
        f2 = self.tmp_dir / "b.png"
        f1.write_text("hi", encoding="utf-8")
        f2.write_bytes(b"png")
        fz._files = [str(f1), str(f2)]
        fz._set_file(str(f2))
        self.assertEqual(len(fz.current_files()), 2)
        fz.close()
        self.assertIsNotNone(app)

    def test_28_30_collaborative_agents_and_auto_perf_tuning(self):
        from intelligence.agent_collab import CollaborativeAgentCoordinator
        from core.perf_tuner import AutoPerformanceTuner

        coord = CollaborativeAgentCoordinator()
        with patch("core.gemini.text", return_value="Mocked collaborative specialist output."), \
             patch("core.offline_engine.offline_generate_text", return_value="Offline specialist output."):
            res = coord.execute_goal("Check system metrics and search local files", parallel=True)
        self.assertGreaterEqual(len(res["tasks"]), 1)
        self.assertTrue(res["summary"])

        tuner = AutoPerformanceTuner()
        rep = tuner.apply_runtime_tuning()
        self.assertIn(rep["tier"], ("high_perf", "balanced", "power_saver"))
        self.assertGreaterEqual(rep["hud_interval_ms"], 16)

    def test_voice_open_friday_self_activation_and_alternatives(self):
        from actions.open_app import open_app
        from core.custom_wake import CustomWakeEngine

        calls = {"activated": 0}
        class _DummyUI:
            def activate_window(self):
                calls["activated"] += 1
        res = open_app({"app_name": "F.R.I.D.A.Y."}, player=_DummyUI())
        self.assertEqual(calls["activated"], 1)
        self.assertIn("open and active", res.lower())

        heard = []
        eng = CustomWakeEngine(on_wake=heard.append)
        cfg = eng.configure_atomic(
            "Hey F.R.I.D.A.Y.",
            alternatives=["Open F.R.I.D.A.Y.", "Show F.R.I.D.A.Y."],
            enabled=True,
            load_backend=False,
        )
        self.assertTrue(cfg["ok"])
        ev = eng.process_transcript("open friday and check cpu", now=20.0)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.phrase, "open friday")
        self.assertEqual(len(heard), 1)


if __name__ == "__main__":
    unittest.main()
