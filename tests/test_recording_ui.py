"""階段 1 的主畫面行為：暫停、異常提示、太久沒聲音、復原（C01、C02）。用假的錄音引擎與可快轉的時鐘。"""
import json
import struct
import time
import unittest
from unittest import mock

from support import AppCase, FakeRecorder, app_module

MIN = 60


class Clock:
    """取代 app.py 看到的 time：可以快轉，不必真的等。"""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


class RecordingUi(AppCase):
    def setUp(self):
        super().setUp()
        self.clock, self.idle, self.mic_busy = Clock(), 0.0, False
        for p in (mock.patch.object(app_module, "time", self.clock),
                  mock.patch.object(app_module.monitor_ui, "user_idle", lambda: self.idle),
                  mock.patch.object(app_module.meetwatch, "mic_busy_by_meeting_app", lambda: self.mic_busy)):
            p.start()
            self.addCleanup(p.stop)

    def forward(self, minutes, step=0.5):
        """快轉，每半分鐘讓程式檢查一次。錄製停止就提早結束，回傳實際經過幾分鐘。"""
        t = 0
        while t < minutes and self.app.rec:
            self.clock.now += step * MIN
            t += step
            rec = self.app.rec
            s, m = rec.levels()
            if s > app_module.SYS_SOUND or m > app_module.MIC_SOUND or rec.paused:
                self.app.last_any_sound = max(self.clock.now, self.app.last_any_sound)
            self.app.poll_meeting()
        return t

    # ---- C01 ----
    def test_pause_button(self):
        self.app.toggle_record()
        rec = self.app.rec
        self.app.toggle_pause()
        self.pump(lambda: self.app.pause_btn["state"] == "normal" and rec.paused)
        self.assertIn("繼續", self.app.pause_btn["text"])
        self.app.root.after(150, lambda: None)
        self.pump(lambda: "已暫停" in self.app.root.title())
        self.app.toggle_pause()
        self.pump(lambda: self.app.pause_btn["state"] == "normal" and not rec.paused)
        self.assertIn("暫停", self.app.pause_btn["text"])
        self.app.toggle_pause()
        self.pump(lambda: rec.paused and not self.app.busy)
        self.app.stop_record()                                # 暫停中也能直接停止
        self.pump()
        self.assertEqual((self.app.pause_btn["state"], rec.stopped), ("disabled", True))
        self.assertIn("暫停", self.app.pause_btn["text"])

    def test_alert_shown_until_stop(self):
        self.app.toggle_record()
        self.app.rec.alerts.append("麥克風從 00:00:05 起沒有錄到：裝置已中斷")
        self.pump(lambda: "麥克風" in self.app.alert_var.get())
        self.assertTrue(self.app.alert_label.winfo_manager())
        self.app.stop_record()
        self.pump()
        self.assertFalse(self.app.alert_label.winfo_manager())
        self.app.toggle_record()                              # 前一場的異常不帶到下一場
        self.pump(lambda: True)
        self.assertEqual(self.app.alert_var.get(), "")
        self.app.stop_record()

    def test_fault_stops_and_saves(self):
        self.app.start_record(auto_name="Teams")
        rec = self.app.rec
        rec.fault = "儲存空間不足（只剩 100 MB）"
        self.pump(lambda: self.app.rec is None and not self.app.busy and self.warnings)
        self.assertTrue((rec.folder / "audio.m4a").exists())
        self.assertIn("空間不足", self.warnings[0][1])
        self.assertTrue(self.app.suppress, "問題還在，不可以馬上又自動開錄")

    def test_low_disk_before_start(self):
        with mock.patch.object(app_module.recorder, "free_minutes", lambda *a: 2):
            self.app.toggle_record()
        self.assertIsNone(self.app.rec)
        self.assertIn("空間不足", self.errors[0][1])
        with mock.patch.object(app_module.recorder, "free_minutes", lambda *a: 30):
            self.app.toggle_record()
            self.assertIsNone(self.app.rec)                   # 使用者選「否」
            self.answer = True
            self.app.toggle_record()
        self.assertIsNotNone(self.app.rec)
        self.app.stop_record()

    # ---- C02 無聲 ----
    def test_silent_demo_not_stopped(self):
        """手動錄無聲教學、使用者一直在操作：提示但不停。"""
        self.app.toggle_record()
        self.assertEqual(self.forward(14), 14)
        self.assertIsNone(self.app.silence)
        self.assertEqual(self.forward(46), 46)
        self.assertIsNotNone(self.app.rec, "無聲教學被停掉了")
        self.assertIsNotNone(self.app.silence)
        self.assertIn("不會自動停止", self.app.silence.msg["text"])
        self.app.keep_recording()
        self.assertIsNone(self.app.silence)
        self.forward(40)
        self.assertIsNone(self.app.silence, "按過繼續後短時間內不該再問")
        self.app.stop_record()

    def test_forgotten_recording_prompts_then_stops(self):
        """手動錄製後離開座位：15 分鐘提示，再 5 分鐘沒回應才停，不會無提示結束。"""
        self.app.toggle_record()
        rec = self.app.rec
        self.idle = 60 * MIN
        self.forward(15)
        self.assertIsNotNone(self.app.silence)
        self.assertIsNotNone(self.app.rec)
        self.assertIn("自動停止", self.app.silence.msg["text"])
        self.assertAlmostEqual(self.forward(30), 5, delta=0.6)
        self.pump()
        self.assertTrue(rec.stopped)
        self.assertIsNone(self.app.silence)

    def test_sound_closes_prompt(self):
        self.app.toggle_record()
        self.forward(16)
        self.assertIsNotNone(self.app.silence)
        self.app.rec.level = (0.5, 0.0)
        self.forward(1)
        self.assertIsNone(self.app.silence)
        self.app.stop_record()

    def test_paused_is_not_silence(self):
        self.app.toggle_record()
        self.app.rec.pause()
        self.idle = 99 * MIN
        self.forward(60)
        self.assertIsNotNone(self.app.rec)
        self.assertIsNone(self.app.silence)
        self.app.stop_record()

    def test_silent_meeting_prompts_then_stops(self):
        self.app.start_record(auto_name="Teams")
        self.mic_busy = True
        self.forward(15)
        self.assertIsNotNone(self.app.silence)
        self.assertIsNotNone(self.app.rec)
        self.forward(6)
        self.assertIsNone(self.app.rec)

    def test_meeting_end_still_auto_stops(self):
        for paused in (False, True):
            self.app.start_record(auto_name="Teams")
            rec = self.app.rec
            self.mic_busy = True
            self.forward(2)
            rec.paused = paused
            self.mic_busy = False
            if paused:
                self.app.last_sys_sound = self.clock.now      # 暫停前還有聲音
            self.assertLessEqual(self.forward(5), 1.0, f"會議結束沒有自動停止（暫停={paused}）")
            self.pump()
            self.assertTrue(rec.stopped)

    # ---- C02 復原 ----
    def test_recovery_offer(self):
        """上次沒有正常結束的錄製：清單標示可復原，啟動時詢問，復原後有檔案且標出缺失。"""
        self.app.root.destroy()
        broken = self.out / "2026-12-24_0900_中斷測試"
        broken.mkdir(parents=True)
        rate = 8000
        head = b"RIFF" + struct.pack("<L", 0xFFFFFFFF) + b"WAVEfmt " + struct.pack("<LHHLLHH", 16, 1, 1, rate, rate * 2, 2, 16)
        (broken / "_system_001.wav").write_bytes(head + b"data" + struct.pack("<L", 0xFFFFFFFF) + b"\0\1" * rate * 3)
        meta = {"schema": 1, "id": "x", "source": "manual", "state": "recording", "beat_ms": 9000,
                "clips": [{"track": "system", "file": "_system_001.wav", "start_ms": 0}]}
        (broken / "meeting.json").write_text(json.dumps(meta), encoding="utf-8")
        normal = self.out / "2026-12-23_0900_正常"
        normal.mkdir()
        (normal / "audio.m4a").write_bytes(b"x")
        self.answer = True
        self.app = self.new_app()
        self.assertIn("可復原", self.app.listbox.get(0))
        self.assertNotIn("可復原", self.app.listbox.get(1))
        self.app.offer_recovery()
        self.assertIn("中斷測試", self.asked[0][1])
        self.pump(timeout=20)
        self.assertTrue((broken / "audio.m4a").exists())
        self.assertFalse((broken / "_system_001.wav").exists())
        self.assertIn("有缺口", self.app.listbox.get(0))
        self.assertTrue(any("異常中斷" in x for x in app_module.finalize.describe(app_module.session.load(broken))))
        self.asked.clear()
        self.app.offer_recovery()
        self.assertEqual(self.asked, [], "已復原的不可以再問")


if __name__ == "__main__":
    unittest.main()
