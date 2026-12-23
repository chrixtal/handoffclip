"""BUG-001 會議名稱生命週期：規格第 01 節 N01–N07（N08 由打包後的 --selftest 在安裝版 / 隨身版各跑一次）。"""
import json
import re
import threading
import unittest
from unittest import mock

from support import AppCase, FakeRecorder, app_module

DEFAULT = r"\d{4}-\d{2}-\d{2}_\d{4}_會議(_\d+)?"


class MeetingName(AppCase):
    def assertDefault(self, folder, pattern=DEFAULT):
        self.assertRegex(folder.name, rf"^{pattern}$")

    def test_N01_second_manual_uses_default(self):
        a = self.record("甲廠驗收")
        self.assertEqual(self.app.name_var.get(), "", "停止後待錄欄位應為空白")
        b = self.record()
        self.assertIn("甲廠驗收", a.name)
        self.assertIn("甲廠驗收", (a / "transcript.txt").read_text(encoding="utf-8"))
        self.assertDefault(b)
        for f in b.iterdir():
            if f.suffix in (".txt", ".json", ".m4a"):
                self.assertNotIn("甲廠驗收", f.read_text(encoding="utf-8"), f.name)

    def test_N01_field_cleared_as_soon_as_recording_starts(self):
        self.app.name_var.set("甲廠驗收")
        self.app.toggle_record()
        self.assertEqual(self.app.name_var.get(), "")
        self.assertIn("甲廠驗收", self.app.status_var.get(), "狀態列仍應顯示當場名稱")
        self.app.stop_record()
        self.pump()

    def test_N02_rename_then_blank(self):
        self.record("甲廠驗收")
        b = self.record("乙廠測試")
        c = self.record()
        self.assertIn("乙廠測試", b.name)
        self.assertDefault(c)

    def test_N02_same_name_twice_never_overwrites(self):
        a = self.record("甲廠驗收")
        b = self.record("甲廠驗收")
        self.assertNotEqual(a, b)
        self.assertEqual((a / "audio.m4a").read_text(encoding="utf-8"), f"audio of {a.name}")
        self.assertEqual((b / "audio.m4a").read_text(encoding="utf-8"), f"audio of {b.name}")

    def test_N03_manual_auto_combinations(self):
        for first, second in ((None, "Zoom"), ("Zoom", None), ("Zoom", "Teams")):
            with self.subTest(first=first, second=second):
                self.record("甲廠驗收", auto=first)
                b = self.record(auto=second)
                self.assertDefault(b, DEFAULT.replace("會議", second or "會議"))

    def test_N03_auto_detect_through_poll(self):
        """走真正的偵測流程（poll_meeting），不是直接呼叫 start_record。"""
        self.record("甲廠驗收")
        with mock.patch.object(app_module.meetwatch, "current_meeting", lambda: "Zoom"):
            self.app.poll_meeting()
            self.app.poll_meeting()
        self.assertIsNotNone(self.app.rec)
        folder = self.app.rec.folder
        self.app.stop_record()
        self.pump()
        self.assertDefault(folder, DEFAULT.replace("會議", "Zoom"))

    def test_N04_failed_start_keeps_name_and_leaves_no_empty_meeting(self):
        FakeRecorder.fail_next = 1
        self.app.name_var.set("甲廠驗收")
        self.app.toggle_record()
        self.assertIsNone(self.app.rec)
        self.assertEqual(self.app.name_var.get(), "甲廠驗收", "開錄失敗應保留輸入")
        self.assertEqual(len(self.errors), 1)
        self.assertEqual(self.sessions(), [], "不可留下空的會議")
        a = self.record()                      # 直接重試
        self.assertIn("甲廠驗收", a.name)
        self.assertEqual(self.app.name_var.get(), "")

    def test_N04_no_source_selected_keeps_name(self):
        for v in (self.app.sys_var, self.app.mic_var, self.app.scr_var):
            v.set(False)
        self.app.name_var.set("甲廠驗收")
        self.app.toggle_record()
        self.assertIsNone(self.app.rec)
        self.assertEqual(self.app.name_var.get(), "甲廠驗收")

    def test_N04_failed_start_does_not_delete_existing_meeting(self):
        a = self.record("甲廠驗收")
        FakeRecorder.fail_next = 1
        self.app.name_var.set("甲廠驗收")
        self.app.toggle_record()
        self.assertEqual(self.sessions(), [a.name])
        self.assertTrue((a / "audio.m4a").exists())

    def test_N05_late_callback_of_A_does_not_touch_B(self):
        self.gate = threading.Event()
        a = self.record("甲廠驗收", wait=False)            # A 還在轉錄
        self.app.name_var.set("乙廠測試")
        self.gate.set()
        self.pump()
        self.assertEqual(self.app.name_var.get(), "乙廠測試", "A 的完成事件不可清掉 B 的輸入")
        self.gate = threading.Event()
        c = self.record("丙廠", wait=False)
        self.app.name_var.set("丁廠")
        self.app.toggle_record()                          # C 還在轉錄時開始錄 D
        d = self.app.rec.folder
        self.gate.set()
        self.pump()
        self.assertEqual(self.app.rec.folder, d)
        self.app.stop_record()
        self.pump()
        self.assertIn("丁廠", d.name)
        for f, n in ((a, "甲廠驗收"), (c, "丙廠"), (d, "丁廠")):
            self.assertIn(n, (f / "transcript.txt").read_text(encoding="utf-8"))

    def test_N06_restart_and_old_config(self):
        a = self.record("甲廠驗收")
        self.app.on_close()
        cfg = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        self.assertNotIn("甲廠驗收", json.dumps(cfg, ensure_ascii=False))
        old = dict(cfg, name="甲廠驗收", meeting_name="甲廠驗收", model="medium", mic=False)
        (self.dir / "config.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        (self.dir / "prompt.txt").write_text("我的提示詞", encoding="utf-8")
        self.app = self.new_app()
        self.assertEqual(self.app.name_var.get(), "")
        self.assertEqual(self.app.model_combo.get(), "medium")
        self.assertFalse(self.app.mic_var.get())
        self.assertEqual(self.app.cfg["output_dir"], str(self.out))
        self.assertEqual((self.dir / "prompt.txt").read_text(encoding="utf-8"), "我的提示詞")
        self.assertIn(a, self.app.sessions)

    def test_N07_rename_old_meeting_does_not_leak(self):
        a = self.record()
        self.app.refresh_list(select=a)
        new = a.name.replace("會議", "丙廠週會")
        with mock.patch.object(app_module, "ask_name", lambda *_: new):
            self.app.rename_selected()
        self.assertIn(new, self.sessions())
        self.assertDefault(self.record())

    def test_N07_blank_and_same_minute(self):
        folders = [self.record(n) for n in ("   ", "　　", "\t", None)]
        self.assertEqual(len(set(folders)), 4)
        for f in folders:
            self.assertDefault(f)
            self.assertTrue((f / "audio.m4a").exists())

    def test_odd_characters_are_safe(self):
        for raw in ('甲/乙:丙*?', "結尾有點. . .", "a\nb", "x" * 300):
            f = self.record(raw)
            self.assertTrue((f / "audio.m4a").exists())
            self.assertTrue(re.match(r"\d{4}-\d{2}-\d{2}_\d{4}_.", f.name))
            self.assertIn(f.name, self.sessions(), "資料夾實際名稱要和程式記錄的一致")


if __name__ == "__main__":
    unittest.main()
