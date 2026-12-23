"""合成與復原（C01 暫停對時、C02 中斷復原、C03 舊檔相容）。全部用合成素材。"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import media
import finalize
import session


class Case(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="mr_fin_"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def meta(self, clips, **kw):
        kw = {"state": "processing", "source": "manual", **kw}
        session.update(self.d, lambda m: m.update(clips=clips, **kw))

    def near(self, got, want, tol=0.15):
        self.assertEqual(len(got), len(want), f"{got} vs {want}")
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, delta=tol)

    def clip(self, track, n, start):
        return {"track": track, "file": f"_{track}_{n:03d}.{'mkv' if track == 'screen' else 'wav'}", "start_ms": int(start * 1000)}

    def test_two_tracks_and_screen(self):
        media.wav(self.d / "_system_001.wav", 10, [2, 7], freq=1000)
        media.wav(self.d / "_mic_002.wav", 9.7, [4], rate=44100, channels=1, freq=2500)
        media.video(self.d / "_screen_003.mkv", 10.5, flashes=[2, 7])
        self.meta([self.clip("system", 1, 0), self.clip("mic", 2, 0.3), self.clip("screen", 3, 0)], duration_ms=10000)
        out = finalize.build(self.d)
        self.near(media.beeps(out["audio"], 1000), [2, 7])
        self.near(media.beeps(out["audio"], 2500), [4.3])
        self.near(media.flashes(out["video"]), [2, 7])
        self.assertAlmostEqual(finalize.media_length(out["video"]), 10, delta=0.3)
        self.assertEqual(finalize.raw_files(self.d), [], "成功後原始片段應清掉")
        self.assertEqual(session.load(self.d)["state"], "done")

    def test_pause_and_resume_stay_in_sync(self):
        """三次暫停：每段錄影都比聲音多 0.6 秒（ffmpeg 收尾），接起來不可累積誤差。"""
        clips, want = [], []
        for i in range(4):
            media.wav(self.d / f"_system_{i * 2 + 1:03d}.wav", 5, [1])
            media.video(self.d / f"_screen_{i * 2 + 2:03d}.mkv", 5.6, flashes=[1])
            clips += [self.clip("system", i * 2 + 1, i * 5), self.clip("screen", i * 2 + 2, i * 5)]
            want.append(i * 5 + 1)
        self.meta(clips, duration_ms=20000)
        out = finalize.build(self.d)
        self.near(media.beeps(out["audio"]), want)
        self.near(media.flashes(out["video"]), want, 0.2)
        self.assertAlmostEqual(finalize.media_length(out["video"]), 20, delta=0.3)

    def test_device_gap_is_filled_and_screen_size_change(self):
        """麥克風缺 3～6 秒；畫面在 5 秒處中斷 1 秒，之後解析度不同。"""
        media.wav(self.d / "_system_001.wav", 12, [1, 11])
        media.wav(self.d / "_mic_002.wav", 3, [2], freq=2500, channels=1)
        media.wav(self.d / "_mic_003.wav", 6, [1], freq=2500, channels=1, rate=16000)
        media.video(self.d / "_screen_004.mkv", 5, flashes=[1])
        media.video(self.d / "_screen_005.mkv", 6.5, flashes=[2], size="800x600")
        self.meta([self.clip("system", 1, 0), self.clip("mic", 2, 0), self.clip("mic", 3, 6),
                   self.clip("screen", 4, 0), self.clip("screen", 5, 6)], duration_ms=12000)
        out = finalize.build(self.d)
        self.near(media.beeps(out["audio"], 1000), [1, 11])
        self.near(media.beeps(out["audio"], 2500), [2, 7])
        self.near(media.flashes(out["video"]), [1, 8], 0.2)

    def test_recover_after_kill_reports_missing_part(self):
        media.wav(self.d / "_system_001.wav", 20, [5, 15], crashed=True)
        media.wav(self.d / "_mic_002.wav", 12, [8], freq=2500, crashed=True)
        self.meta([self.clip("system", 1, 0), self.clip("mic", 2, 0)], state="recording", beat_ms=25000)
        self.assertTrue(finalize.recoverable(self.d))
        out = finalize.recover(self.d)
        self.near(media.beeps(out["audio"], 1000), [5, 15])
        self.near(media.beeps(out["audio"], 2500), [8])
        m = session.load(self.d)
        self.assertEqual(m["state"], "recovered")
        text = "\n".join(finalize.describe(m))
        self.assertIn("00:00:12 ～ 00:00:20　麥克風沒有錄到", text)
        self.assertIn("00:00:20　全部來源沒有錄到：中斷前來不及寫入（約 5 秒）", text)    # 位置不可超出成品長度
        self.assertIn("錄製異常中斷", text)

    def test_recover_leftovers_of_old_version(self):
        """v1.5 以前中斷留下的檔案：沒有 meeting.json、檔名沒有編號、WAV 用標準檔頭。"""
        media.wav(self.d / "_system.wav", 6, [3])
        media.wav(self.d / "_mic.wav", 6, [4], freq=2500)
        media.video(self.d / "_screen.mkv", 6.3, flashes=[3])
        out = finalize.recover(self.d)
        self.near(media.beeps(out["audio"], 1000), [3])
        self.near(media.flashes(out["video"]), [3])

    def test_failed_build_keeps_raw_and_can_retry(self):
        media.wav(self.d / "_system_001.wav", 5, [1])
        self.meta([self.clip("system", 1, 0)], duration_ms=5000)
        real = finalize.FFMPEG
        try:
            finalize.FFMPEG = str(self.d / "不存在.exe")
            with self.assertRaises(Exception):
                finalize.build(self.d)
        finally:
            finalize.FFMPEG = real
        self.assertEqual([f.name for f in finalize.raw_files(self.d)], ["_system_001.wav"])
        self.assertFalse((self.d / "audio.m4a").exists())
        self.assertTrue(finalize.recover(self.d)["audio"].exists())

    def test_file_in_use_is_not_recoverable(self):
        media.wav(self.d / "_system_001.wav", 1)
        with open(self.d / "_system_001.wav", "ab"):
            self.assertFalse(finalize.recoverable(self.d), "另一個視窗正在錄的會議不可拿來復原")
        self.assertTrue(finalize.recoverable(self.d))

    def test_legacy_meeting_is_read_only_until_first_write(self):
        (self.d / "audio.m4a").write_bytes(b"x")
        m = session.load(self.d)
        self.assertIsNone(m["id"])
        self.assertEqual([f.name for f in self.d.iterdir()], ["audio.m4a"], "只讀取不可寫入任何檔案")
        a = session.update(self.d, lambda m: m["markers"].append({"t_ms": 1}))
        b = session.update(self.d, lambda m: None)
        self.assertEqual(a["id"], b["id"])
        (self.d / session.META).unlink()
        self.assertEqual((self.d / "audio.m4a").read_bytes(), b"x")

    def test_damaged_meta_is_kept_aside(self):
        (self.d / session.META).write_text("{壞掉", encoding="utf-8")
        session.update(self.d, lambda m: None)
        self.assertEqual((self.d / "meeting.damaged.json").read_text(encoding="utf-8"), "{壞掉")
        self.assertTrue(json.loads((self.d / session.META).read_text(encoding="utf-8"))["id"])


if __name__ == "__main__":
    unittest.main()
