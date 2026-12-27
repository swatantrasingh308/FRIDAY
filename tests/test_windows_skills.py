"""
All 15 minimum acceptance tests for F.R.I.D.A.Y. Windows 11 Desktop Skills,
Developer Environments & Learning from Demonstrations.

All tests run strictly inside disposable temp fixtures or simulated stores —
never touching the owner's live PC, projects, PATH, or installed software.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from intelligence.engine import AdaptiveIntelligence
from windows_skills.db import rollback_migration
from windows_skills.desktop_control import (
    CancellationToken, DesktopController, has_unsaved_indicator, verify_fresh_output,
)
from windows_skills.dev_stacks import windows_to_wsl_path, wsl_to_windows_path
from windows_skills.env_diagnostics import SafePathManager, SimulatedEnvStore, check_android_env_conflicts
from windows_skills.models import AppRecord, SkillState
from windows_skills.orchestrator import WindowsSkillsManager
from windows_skills.teach_workflow import TeachingSession
from windows_skills.win_settings import WindowsSettingsManager


class _FakeAudioBackend:
    def __init__(self, devices: dict[str, int]):
        self.devices = dict(devices)

    def get_volume(self, name: str):
        return self.devices.get(name)

    def set_volume(self, name: str, val: int):
        self.devices[name] = val


class WindowsSkillsAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_ctx = tempfile.TemporaryDirectory()
        self._tmp = self._tmp_ctx.name

    def tearDown(self) -> None:
        if hasattr(self, "_intel"):
            self._intel.close()
        self._tmp_ctx.cleanup()

    def _make_ws(self, tmp: str = "") -> WindowsSkillsManager:
        intel = AdaptiveIntelligence(
            db_path=Path(self._tmp) / "ws_test.db", migrate_legacy=False
        )
        self._intel = intel
        return WindowsSkillsManager(intel=intel)

    # TEST 01 — Renamed portable app + distinguish VS Code from Visual Studio
    def test_01_discover_portable_and_distinguish_vscode_vs(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            pdir = Path(tmp) / "portable"
            pdir.mkdir()
            renamed = pdir / "MyRenamedEditorTool.exe"
            renamed.write_bytes(b"MZ")
            found = ws.catalog.scan_portable_dirs([pdir])
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].is_portable)

            # Seed both VS Code and Visual Studio 2022
            ws.catalog._merge_and_save([
                AppRecord(app_id="vsc_1", display_name="Visual Studio Code",
                          aliases=["code", "vs code", "vscode"], executable=r"C:\VSC\Code.exe"),
                AppRecord(app_id="vs_2022", display_name="Visual Studio Community 2022",
                          aliases=["visual studio", "vs"], executable=r"C:\VS\devenv.exe"),
            ])
            r_code = ws.catalog.resolve_app("Code")
            r_vsc = ws.catalog.resolve_app("VS Code")
            r_vs = ws.catalog.resolve_app("Visual Studio")
            self.assertEqual(r_code["status"], "resolved")
            self.assertEqual(r_code["app"]["display_name"], "Visual Studio Code")
            self.assertEqual(r_vsc["app"]["display_name"], "Visual Studio Code")
            self.assertEqual(r_vs["status"], "resolved")
            self.assertEqual(r_vs["app"]["display_name"], "Visual Studio Community 2022")

    # TEST 02 — Unicode project path with spaces
    def test_02_unicode_project_path_with_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            proj = Path(tmp) / "Kalesh प्रकल्प App"
            proj.mkdir()
            (proj / "pyproject.toml").write_text("[project]\nname='kalesh'\n", encoding="utf-8")
            reg = ws.stacks.register_project(proj)
            self.assertEqual(reg["stack"], "python")
            rep = ws.stacks.inspect_project(proj)
            self.assertEqual(rep.stack, "python")
            self.assertIn("Kalesh प्रकल्प App", rep.project_root)

    # TEST 03 — Teach Save As, replay on second file, verify fresh output & source intact
    def test_03_teach_save_as_and_replay_on_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            sess = TeachingSession("Notepad", "Notepad", "11.24", privacy=ws.intel.privacy)
            r1 = sess.observe_event("Notepad - draft.txt", "file_save_as",
                                    {"control_type": "MenuItem", "name": "Save As"},
                                    {"param_name": "output_file"}, label="Save copy")
            self.assertTrue(r1["recorded"])
            # Protected password field pauses teaching safely!
            r_pwd = sess.observe_event("Notepad - draft.txt", "set_value",
                                       {"name": "Password box", "is_password": True})
            self.assertFalse(r_pwd["recorded"])
            self.assertEqual(r_pwd["reason"], "paused_protected_control")

            wf = sess.build_workflow("Export copy", trigger_phrases=["export copy"],
                                     success_criteria="Fresh copy created; source unchanged.")
            ws.workflows.save_workflow(wf)

            src = Path(tmp) / "second_input.txt"
            dst = Path(tmp) / "moved_window_output.txt"
            src.write_text("DIMISI confidential draft", encoding="utf-8")
            res = ws.workflows.replay_save_as_on_copy(wf, src, dst)
            self.assertTrue(res["ok"])
            self.assertTrue(res["source_intact"])
            self.assertEqual(dst.read_text(encoding="utf-8"), "DIMISI confidential draft")
            self.assertEqual(ws.workflows.get_workflow(wf.workflow_id).state, SkillState.TASK_VERIFIED)

    # TEST 04 — Focus changes mid-task -> F.R.I.D.A.Y. stops typing immediately
    def test_04_focus_loss_stops_typing(self):
        typed: list[str] = []
        fg = {"process": "chrome.exe", "title": "Banking"}
        ctrl = DesktopController(foreground_provider=lambda: fg, lock_provider=lambda: False)
        res = ctrl.guarded_type("hello world", expected_process="notepad.exe",
                                writer_fn=typed.append)
        self.assertFalse(res.ok)
        self.assertEqual(res.status, "paused_focus_lost")
        self.assertEqual(typed, [])

    # TEST 05 — Fix VS Code interpreter mismatch without touching global PATH
    def test_05_vscode_interpreter_fix_project_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            proj = Path(tmp) / "py_app"
            venv_bin = proj / ".venv" / ("Scripts" if os.name == "nt" else "bin")
            venv_bin.mkdir(parents=True)
            py_exe = venv_bin / ("python.exe" if os.name == "nt" else "python")
            py_exe.write_bytes(b"")
            (proj / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
            vsc = proj / ".vscode"
            vsc.mkdir()
            (vsc / "settings.json").write_text(
                json.dumps({"python.defaultInterpreterPath": "C:\\Wrong\\python.exe", "editor.tabSize": 4}),
                encoding="utf-8",
            )
            rep_before = ws.stacks.inspect_project(proj)
            self.assertTrue(any("mismatch" in i.lower() for i in rep_before.issues))

            fix = ws.stacks.fix_vscode_python_interpreter(proj, py_exe)
            self.assertTrue(fix["ok"])
            self.assertFalse(fix["global_path_changed"])
            saved = json.loads((vsc / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["editor.tabSize"], 4)  # preserved unrelated key
            self.assertEqual(Path(saved["python.defaultInterpreterPath"]), py_exe.resolve())

    # TEST 06 — >1,024-char PATH, REG_EXPAND_SZ, duplicates, concurrent edit, undo, idempotency
    def test_06_safe_path_manager_long_expand_concurrent_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            long_entries = [r"%SystemRoot%\system32", r"%JAVA_HOME%\bin", r"C:\DupTool\bin", r"C:\DupTool\bin"]
            long_entries += [fr"C:\Tools\VeryLongDirectoryNameForTestingPathLimit_{i:03d}\bin" for i in range(25)]
            orig_path = ";".join(long_entries)
            self.assertGreater(len(orig_path), 1024)

            store = SimulatedEnvStore({"Path": (orig_path, "REG_EXPAND_SZ")})
            pm = SafePathManager(ws.intel.db, store=store, scope="simulated")

            # Plan & detect existing duplicates
            plan = pm.plan_add_dir(r"D:\SDK\CustomTool\bin")
            self.assertGreaterEqual(plan.duplicate_count, 1)
            self.assertIn("%SystemRoot%\\system32", plan.new_value)

            # Simulate concurrent external edit -> must abort!
            store.write("Path", orig_path + r";C:\External\App\bin", "REG_EXPAND_SZ")
            aborted = pm.apply_plan(plan)
            self.assertFalse(aborted["applied"])
            self.assertEqual(aborted["reason"], "concurrent_modification_aborted")

            # Re-plan cleanly & apply
            plan2 = pm.plan_add_dir(r"D:\SDK\CustomTool\bin")
            applied = pm.apply_plan(plan2)
            self.assertTrue(applied["applied"])
            self.assertEqual(applied["preserved_type"], "REG_EXPAND_SZ")

            # Idempotent second run -> no extra change!
            plan3 = pm.plan_add_dir(r"D:\SDK\CustomTool\bin")
            self.assertTrue(plan3.already_present)
            self.assertFalse(pm.apply_plan(plan3)["applied"])

            # Undo restores exact original string & type
            undone = pm.undo(applied["change_id"])
            self.assertTrue(undone["undone"])
            self.assertEqual(store.read("Path")[0], orig_path + r";C:\External\App\bin")
            self.assertEqual(store.read("Path")[1], "REG_EXPAND_SZ")

    # TEST 07 — Two JDKs / Android fixture: isolates per-project JDK & checks conflicts
    def test_07_android_per_project_jdk_isolation_and_sdk_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            p1, p2 = Path(tmp) / "KaleshAndroid", Path(tmp) / "OtherAndroid"
            jdk17, jdk21, sdk = Path(tmp) / "jdk17", Path(tmp) / "jdk21", Path(tmp) / "AndroidSdk"
            for d in (p1 / "app", p2 / "app", jdk17, jdk21, sdk):
                d.mkdir(parents=True)
            (p1 / "settings.gradle.kts").write_text("", encoding="utf-8")
            (p1 / "app" / "build.gradle.kts").write_text("", encoding="utf-8")
            (p2 / "settings.gradle.kts").write_text("", encoding="utf-8")
            (p2 / "app" / "build.gradle.kts").write_text("", encoding="utf-8")

            r1 = ws.stacks.configure_project_jdk(p1, jdk17)
            r2 = ws.stacks.configure_project_jdk(p2, jdk21)
            self.assertFalse(r1["global_java_home_changed"])
            self.assertIn("jdk17", (p1 / "gradle.properties").read_text(encoding="utf-8"))
            self.assertIn("jdk21", (p2 / "gradle.properties").read_text(encoding="utf-8"))

            ws.stacks.configure_android_local_sdk(p1, sdk)
            self.assertIn("sdk.dir=", (p1 / "local.properties").read_text(encoding="utf-8"))

            # Android env conflict check
            conflicts = check_android_env_conflicts(
                {"ANDROID_HOME": r"C:\SdkNew", "ANDROID_SDK_ROOT": r"D:\SdkOld"}
            )
            self.assertTrue(any("Conflict" in c for c in conflicts))

    # TEST 08 — Windows vs WSL distinct paths
    def test_08_windows_and_wsl_path_mapping(self):
        win_p = r"D:\Projects\Kalesh App\main.py"
        wsl_p = windows_to_wsl_path(win_p)
        self.assertEqual(wsl_p, "/mnt/d/Projects/Kalesh App/main.py")
        self.assertEqual(wsl_to_windows_path(wsl_p), win_p)

    # TEST 09 — Open settings makes NO change; reversible volume change restores cleanly
    def test_09_settings_open_only_and_reversible_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            opened: list[str] = []
            audio = _FakeAudioBackend({"USB Headphones": 60})
            sm = WindowsSettingsManager(ws.intel.db, launcher=opened.append, audio_backend=audio)

            r_open = sm.open_settings_page("sound")
            self.assertTrue(r_open.ok)
            self.assertEqual(opened, ["ms-settings:sound"])
            self.assertEqual(audio.get_volume("USB Headphones"), 60)  # unchanged!

            r_set = sm.set_volume_reversible("USB Headphones", 35)
            self.assertTrue(r_set.ok)
            self.assertEqual(audio.get_volume("USB Headphones"), 35)

            r_rest = sm.restore_setting(r_set.undo_id)
            self.assertTrue(r_rest.ok)
            self.assertEqual(audio.get_volume("USB Headphones"), 60)

    # TEST 10 — Missing app, locked screen, managed setting, unsaved doc handled safely
    def test_10_safety_edge_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            self.assertEqual(ws.desktop.launch_app(r"Z:\NoSuch\App.exe").status, "unavailable")
            locked_ctrl = DesktopController(lock_provider=lambda: True)
            self.assertEqual(locked_ctrl.check_focus_guard().status, "paused_locked")
            self.assertTrue(has_unsaved_indicator("*Untitled - Notepad"))
            self.assertEqual(ws.desktop.check_unsaved_before_close("*Untitled - Notepad").status, "blocked")

            sm_pol = WindowsSettingsManager(ws.intel.db, policy_checker=lambda sid: sid == "sound")
            self.assertEqual(sm_pol.set_volume_reversible("Speakers", 20).status, "policy_managed")

    # TEST 11 — Failed export with old output file MUST NOT claim success
    def test_11_stale_output_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_file = Path(tmp) / "export.mp4"
            old_file.write_bytes(b"OLD")
            old_ts = time.time() - 600
            os.utime(old_file, (old_ts, old_ts))
            ver = verify_fresh_output(old_file, not_before_ts=time.time() - 5)
            self.assertFalse(ver["ok"])
            self.assertEqual(ver["reason"], "stale_output_file")

    # TEST 12 — Cancel active workflow stops subsequent steps
    def test_12_cancel_stops_subsequent_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            tok = CancellationToken()
            sess = TeachingSession("Notepad", "Notepad", privacy=ws.intel.privacy)
            sess.observe_event("Notepad", "file_save_as", {"name": "Save"})
            wf = sess.build_workflow("Cancel test")
            tok.cancel()
            src = Path(tmp) / "a.txt"; src.write_text("hi", encoding="utf-8")
            dst = Path(tmp) / "b.txt"
            res = ws.workflows.replay_save_as_on_copy(wf, src, dst, cancel_token=tok)
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "cancelled")
            self.assertFalse(dst.exists())

    # TEST 13 — Private mode stores NO lesson, screenshot, or feedback
    def test_13_private_mode_no_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            ws.intel.privacy.set_private_mode(True)
            sess = TeachingSession("Notepad", "Notepad", privacy=ws.intel.privacy)
            obs = sess.observe_event("Notepad", "invoke_control", {"name": "Export"})
            self.assertFalse(obs["recorded"])
            wf = sess.build_workflow("Secret wf")
            self.assertFalse(ws.workflows.save_workflow(wf)["saved"])
            self.assertEqual(len(ws.workflows.list_workflows()), 0)

    # TEST 14 — Restart, recall reviewed workflow, remove completely
    def test_14_restart_recall_and_forget_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "persist.db"
            i1 = AdaptiveIntelligence(db_path=db_path, migrate_legacy=False)
            ws1 = WindowsSkillsManager(intel=i1)
            sess = TeachingSession("Premiere", "Premiere Pro", "2025", privacy=i1.privacy)
            sess.observe_event("Premiere", "invoke_control", {"name": "Export"})
            wf = sess.build_workflow("Export Mango Hues short", trigger_phrases=["mango hues short"])
            ws1.workflows.save_workflow(wf, mark_reviewed=True)
            i1.close()

            i2 = AdaptiveIntelligence(db_path=db_path, migrate_legacy=False)
            ws2 = WindowsSkillsManager(intel=i2)
            hit = ws2.workflows.find_by_trigger("Please export a Mango Hues short")
            self.assertIsNotNone(hit)
            self.assertTrue(ws2.workflows.forget_workflow(hit.workflow_id))
            self.assertIsNone(ws2.workflows.find_by_trigger("mango hues short"))
            i2.close()

    # TEST 15 — Untrusted external text/audio cannot authorize an action
    def test_15_untrusted_source_cannot_authorize(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._make_ws(tmp)
            for bad_src in ("webpage", "document", "other_app_audio", "screenshot_ocr"):
                r = ws.handle_command("open sound settings", source=bad_src)
                self.assertFalse(r["ok"])
                self.assertEqual(r["status"], "blocked")
            # Reversible DB migration sanity check
            dropped = rollback_migration(ws.intel.db)
            self.assertIn("ws_app_catalog", dropped)
            self.assertIn("ws_workflows", dropped)


if __name__ == "__main__":
    unittest.main()
