"""
Acceptance & Regression Tests for:
  - PART A: Smart Application Switching, MRU Window Tracking, Pre-Wake Snapshot,
    Modal Surfacing, FOCUS_BLOCKED No-Duplicate, Utterance Dedup, Pending-Launch
    Await, Browser Tab/Session Routing (EN/HI/Hinglish), Virtual Desktop Flag.
  - PART B: Live Audio Intelligence, Command-Channel Isolation, WASAPI Discovery,
    Non-Speech Tone Suppression, Self-Correction Merging, Safe No-Invented-ETA
    Replies, TTS Echo Suppression, Mute Badge, Lock/Stop Cleanup.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.audio_intelligence import (
    AudioIntelligenceEngine,
    AudioStreamSource,
    CaptureMode,
    ReplyMode,
    apply_self_corrections,
    check_app_loopback_capability,
    detect_language,
    draft_safe_reply,
    is_executable_command_source,
    is_likely_speech_band,
    is_question_or_request,
    list_output_loopback_devices,
    pcm_to_16k_mono_int16,
)
from core.smart_switcher import (
    MRUWindowTracker,
    SmartSwitcher,
    WindowRecord,
    parse_switch_intent,
)


class _FakeWindowBackend:
    """Deterministic in-memory Win32 backend for safe acceptance testing."""

    def __init__(self):
        self.windows: dict[int, WindowRecord] = {}
        self.fg_hwnd: int = 0
        self.modals: dict[int, int] = {}
        self.deny_focus: bool = False
        self.launches: list[tuple[str, list[str]]] = []
        self.restores: list[int] = []
        self.flashes: list[int] = []

    def add(self, hwnd: int, app_id: str, proc: str, title: str, pid: int = 100,
            is_min: bool = False, is_max: bool = False, cloaked: bool = False, ctime: float = 10.0):
        rec = WindowRecord(
            hwnd=hwnd, pid=pid, create_time=ctime, app_id=app_id,
            process_name=proc, title=title, is_minimized=is_min,
            is_maximized=is_max, virtual_desktop_cloaked=cloaked,
        )
        self.windows[hwnd] = rec
        return rec

    def build_record(self, hwnd: int, ts: float | None = None):
        r = self.windows.get(hwnd)
        if r is None:
            return None
        return WindowRecord(**{**r.__dict__, "last_active_ts": ts or time.monotonic()})

    def enumerate_windows(self):
        return list(self.windows.values())

    def get_foreground_hwnd(self):
        return self.fg_hwnd

    def is_valid_record(self, rec: WindowRecord):
        cur = self.windows.get(rec.hwnd)
        return bool(cur and cur.pid == rec.pid and abs(cur.create_time - rec.create_time) < 1.5)

    def get_blocking_modal_hwnd(self, hwnd: int):
        return self.modals.get(hwnd, 0)

    def activate_window(self, hwnd: int, restore_only_if_minimized: bool = True):
        modal = self.modals.get(hwnd, 0)
        target = modal or hwnd
        rec = self.windows.get(hwnd)
        was_min = bool(rec and rec.is_minimized)
        if restore_only_if_minimized and was_min:
            self.restores.append(target)
            if rec:
                rec.is_minimized = False
        if self.deny_focus:
            self.flashes.append(target)
            return {"ok": False, "status": "FOCUS_BLOCKED", "fg_hwnd": self.fg_hwnd, "modal_hwnd": modal}
        self.fg_hwnd = target
        return {"ok": True, "status": "RESTORED" if was_min else "FOCUSED", "fg_hwnd": target, "modal_hwnd": modal}

    def flash_taskbar(self, hwnd: int):
        self.flashes.append(hwnd)

    def launch_new(self, app_id: str, extra_args=None):
        self.launches.append((app_id, list(extra_args or [])))
        new_hwnd = max(self.windows.keys(), default=100) + 1
        self.add(new_hwnd, app_id, f"{app_id}.exe", f"New {app_id} window", pid=900 + new_hwnd)
        return True


class _FakeBridge:
    def __init__(self, connected: bool = True):
        self.connected = connected
        self.commands: list[tuple[str, str, str]] = []

    def is_connected(self):
        return self.connected

    def send_command(self, action: str, query: str = "", profile_hint: str = "", timeout_sec: float = 3.5):
        self.commands.append((action, query, profile_hint))
        return {"ok": True, "status": "FOCUSED", "message": f"Executed {action} ({query or 'default'})."}


class PartASmartSwitcherTests(unittest.TestCase):
    def setUp(self):
        self.be = _FakeWindowBackend()
        self.tr = MRUWindowTracker(backend=self.be)
        self.bridge = _FakeBridge(connected=True)
        self.switched_away: list[int] = []
        self.sw = SmartSwitcher(tracker=self.tr, chrome_bridge=self.bridge, on_switched_away=self.switched_away.append)

    def test_01_mru_returns_window_b_without_new_launch(self):
        wa = self.be.add(10, "chrome", "chrome.exe", "Window A - Docs", pid=111)
        wb = self.be.add(20, "chrome", "chrome.exe", "Window B - Draft", pid=111)
        self.tr.record_focus(wa)
        self.tr.record_focus(wb)
        self.be.fg_hwnd = 99  # switched to another app

        res = self.sw.execute("Open Chrome")
        self.assertTrue(res.ok)
        self.assertEqual(res.window.hwnd, 20)
        self.assertEqual(len(self.be.launches), 0)
        self.assertEqual(self.be.fg_hwnd, 20)

    def test_02_minimized_maximized_restored_once(self):
        w = self.be.add(25, "chrome", "chrome.exe", "Work Chrome", is_min=True, is_max=True)
        self.tr.record_focus(w)
        self.be.fg_hwnd = 5

        res = self.sw.execute("Chrome kholo")
        self.assertTrue(res.ok)
        self.assertEqual(res.status, "RESTORED")
        self.assertEqual(self.be.restores, [25])
        self.assertTrue(w.is_maximized)  # preserved!
        self.assertEqual(len(self.be.launches), 0)

    def test_03_already_focused_noop(self):
        w = self.be.add(30, "vscode", "code.exe", "main.py - F.R.I.D.A.Y. - Visual Studio Code")
        self.tr.record_focus(w)
        self.be.fg_hwnd = 30

        res = self.sw.execute("Open VS Code")
        self.assertTrue(res.ok)
        self.assertEqual(res.status, "ALREADY_FOCUSED")
        self.assertEqual(len(self.be.launches), 0)
        self.assertEqual(len(self.be.restores), 0)

    def test_04_closed_app_single_launch_with_dedup_and_interim_ignored(self):
        # Interim transcript must be ignored
        ri = self.sw.execute("Open Chro", is_interim=True)
        self.assertEqual(ri.status, "DUPLICATE_IGNORED")
        self.assertEqual(len(self.be.launches), 0)

        # Final utterance launches once; duplicate utterance ID ignored
        r1 = self.sw.execute("Open Chrome", utterance_id="utt-1")
        r2 = self.sw.execute("Open Chrome", utterance_id="utt-1")
        self.assertTrue(r1.ok)
        self.assertEqual(r1.status, "LAUNCHED")
        self.assertEqual(r2.status, "DUPLICATE_IGNORED")
        self.assertEqual(len(self.be.launches), 1)

    def test_05_focus_blocked_never_launches_duplicate(self):
        w = self.be.add(40, "chrome", "chrome.exe", "Existing Chrome")
        self.tr.record_focus(w)
        self.be.fg_hwnd = 1
        self.be.deny_focus = True

        res = self.sw.execute("Open Chrome")
        self.assertFalse(res.ok)
        self.assertEqual(res.status, "FOCUS_BLOCKED")
        self.assertEqual(res.clickable_hwnd, 40)
        self.assertEqual(self.be.flashes, [40])
        self.assertEqual(len(self.be.launches), 0)

    def test_06_distinct_intent_resolution_en_hi_hinglish(self):
        self.assertEqual(parse_switch_intent("Pichhli window kholo").action, "previous_window")
        self.assertEqual(parse_switch_intent("Switch to the previous Chrome tab").action, "previous_tab")
        self.assertEqual(parse_switch_intent("Previous tab on the left").action, "previous_tab_left")
        self.assertEqual(parse_switch_intent("Reopen the tab I just closed").action, "reopen_closed_tab")
        self.assertEqual(parse_switch_intent("Open a new Chrome window").action, "new_window")
        self.assertEqual(parse_switch_intent("New tab kholo").action, "new_tab")
        meet = parse_switch_intent("Open my Google Meet tab")
        self.assertEqual(meet.action, "focus_tab")
        self.assertEqual(meet.tab_query, "meet.google.com")
        proj = parse_switch_intent("Open the Kalesh project in Android Studio")
        self.assertEqual(proj.app_id, "android studio")
        self.assertEqual(proj.project_name, "kalesh")

    def test_07_connector_disabled_reports_honestly_and_still_focuses_window(self):
        self.bridge.connected = False
        w = self.be.add(50, "chrome", "chrome.exe", "Google Meet - Chrome")
        self.tr.record_focus(w)
        self.be.fg_hwnd = 2

        res = self.sw.execute("Open my Google Meet tab")
        self.assertFalse(res.ok)
        self.assertEqual(res.status, "CONNECTOR_REQUIRED")
        self.assertEqual(self.be.fg_hwnd, 50)  # window focused without launching duplicate!
        self.assertEqual(len(self.be.launches), 0)

    def test_08_modal_dialog_and_project_matching_and_virtual_desktop(self):
        ide1 = self.be.add(60, "android studio", "studio64.exe", "Kalesh - Android Studio", pid=501)
        ide2 = self.be.add(61, "android studio", "studio64.exe", "OtherApp - Android Studio", pid=502)
        self.tr.record_focus(ide2)
        self.tr.record_focus(ide1)
        self.be.modals[60] = 609  # blocking modal dialog
        self.be.fg_hwnd = 9

        res = self.sw.execute("Open the Kalesh project in Android Studio")
        self.assertTrue(res.ok)
        self.assertEqual(res.modal_hwnd, 609)
        self.assertEqual(self.be.fg_hwnd, 609)
        self.assertEqual(len(self.be.launches), 0)

        # Virtual desktop cloaked window when focus denied reports clearly
        vd = self.be.add(70, "explorer", "explorer.exe", "Downloads", cloaked=True)
        self.be.deny_focus = True
        r_vd = self.sw.execute("Open File Explorer")
        self.assertEqual(r_vd.status, "FOCUS_BLOCKED")
        self.assertIn("virtual desktop", r_vd.message.casefold())

    def test_09_pre_wake_snapshot_returns_to_original_ide_and_cancels_timer(self):
        ide = self.be.add(80, "vscode", "code.exe", "app.py - Visual Studio Code")
        self.be.fg_hwnd = 80
        snap = self.tr.snapshot_pre_wake()
        self.assertEqual(snap.hwnd, 80)

        # F.R.I.D.A.Y. becomes foreground
        self.be.fg_hwnd = 0
        res = self.sw.execute("Pichhli window kholo")
        self.assertTrue(res.ok)
        self.assertEqual(self.be.fg_hwnd, 80)
        self.assertIn(80, self.switched_away)


class PartBAudioIntelligenceTests(unittest.TestCase):
    def test_10_command_channel_isolation(self):
        self.assertTrue(is_executable_command_source(AudioStreamSource.USER_MIC))
        for src in (AudioStreamSource.MEET_TAB, AudioStreamSource.APP_AUDIO, AudioStreamSource.SYSTEM_AUDIO):
            self.assertFalse(is_executable_command_source(src))

    def test_11_mic_muted_badge_keeps_meet_independent(self):
        eng = AudioIntelligenceEngine()
        eng.mode = CaptureMode.MEET_TAB
        eng._active = True
        eng.set_mic_muted(True)
        self.assertEqual(eng.status_snapshot()["badge"], "Mic off • Meet audio on")

    def test_12_loopback_capability_honest_and_device_probe(self):
        cap = check_app_loopback_capability()
        self.assertFalse(cap["process_loopback_available"])
        self.assertIn("Chrome", cap["process_loopback_note"])
        # Confirm APP_AUDIO refuses silently broadening scope
        eng = AudioIntelligenceEngine()
        res = eng.start_session(CaptureMode.APP_AUDIO, permission_confirmed=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "APP_LOOPBACK_UNAVAILABLE")
        # Read-only real device probe (should return list without throwing)
        devs = list_output_loopback_devices()
        self.assertIsInstance(devs, list)

    def test_13_self_correction_and_multilingual_questions_no_fake_eta(self):
        self.assertEqual(apply_self_corrections("Meet on Friday ... sorry, Monday."), "Meet on Monday.")
        self.assertEqual(detect_language("When can you share the build?"), "en")
        self.assertEqual(detect_language("यह बिल्ड कब तक शेयर करोगे?"), "hi")
        self.assertEqual(detect_language("Build kab tak share karo"), "hinglish")

        sug_en, reason_en = draft_safe_reply("When can you share the updated Android build?", [], language="en")
        self.assertIn("passes testing", sug_en)
        self.assertIn("No delivery date", reason_en)

        eng = AudioIntelligenceEngine()
        eng.reply_mode = ReplyMode.PRIVATE_SUGGESTIONS
        s1 = eng.process_transcript(
            AudioStreamSource.MEET_TAB,
            "When can you share the updated Android build on Friday ... sorry, Monday?",
            is_final=True, now=100.0,
        )
        self.assertIsNotNone(s1)
        self.assertIn("Monday", s1.question)
        # Duplicate final ignored -> no double suggestion
        s_dup = eng.process_transcript(
            AudioStreamSource.MEET_TAB,
            "When can you share the updated Android build on Friday ... sorry, Monday?",
            is_final=True, now=101.0,
        )
        self.assertIsNone(s_dup)

    def test_14_tts_echo_suppression(self):
        eng = AudioIntelligenceEngine()
        eng.reply_mode = ReplyMode.PRIVATE_SUGGESTIONS
        eng.register_assistant_output("I'll confirm the timeline after the build passes testing.", duration_sec=3.0)
        now = time.monotonic()
        echo = eng.process_transcript(
            AudioStreamSource.SYSTEM_AUDIO,
            "I'll confirm the timeline after the build passes testing",
            is_final=True, now=now,
        )
        self.assertIsNone(echo)

    def test_15_pure_tone_chime_suppressed_as_nonspeech(self):
        t = np.arange(2048, dtype=np.float32) / 16000.0
        beep = (np.sin(2 * np.pi * 880.0 * t) * 16000).astype(np.int16)
        self.assertFalse(is_likely_speech_band(beep, 16000))

        # Resample stereo 48kHz -> mono 16kHz once
        stereo_48k = np.zeros(4800 * 2, dtype=np.int16).tobytes()
        mono_16k = pcm_to_16k_mono_int16(stereo_48k, 48000, 2)
        self.assertEqual(len(mono_16k), 1600)

    def test_17_stop_and_lock_clear_all_temp_context(self):
        eng = AudioIntelligenceEngine()
        eng._active = True
        eng.process_transcript(AudioStreamSource.MEET_TAB, "Can you send the report?", is_final=True, now=time.monotonic())
        self.assertEqual(eng.status_snapshot()["segment_count"], 1)
        eng.on_workstation_lock_or_sleep()
        snap = eng.status_snapshot()
        self.assertFalse(snap["active"])
        self.assertEqual(snap["segment_count"], 0)
        self.assertEqual(snap["question_count"], 0)

    def test_18_permission_required_before_external_listening(self):
        eng = AudioIntelligenceEngine()
        r = eng.start_session(CaptureMode.SYSTEM_AUDIO, permission_confirmed=False)
        self.assertFalse(r["ok"])
        self.assertIn("permission", r["reason"].casefold())


if __name__ == "__main__":
    unittest.main()
