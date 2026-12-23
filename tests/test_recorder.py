"""錄音引擎的異常處理：裝置中斷、暫停、睡眠、空間不足、磁碟移除。用假的音訊裝置，不需要硬體。"""
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import winreg
from pathlib import Path
from unittest import mock

import media  # noqa: F401
import finalize
import recorder
import session


class FakeStream:
    """每 0.1 秒送一次固定音量的資料；alive=False 模擬拔除。"""

    def __init__(self, rate, channels, callback):
        self.on = self.alive = True
        self.t = threading.Thread(target=self.run, args=(rate, channels, callback), daemon=True)
        self.t.start()

    def run(self, rate, ch, cb):
        n = rate // 10
        data = (b"\x00\x20" * ch) * n
        nxt = time.monotonic()
        while self.on:
            nxt += 0.1
            time.sleep(max(0, nxt - time.monotonic()))
            if self.alive and self.on:
                cb(data, n, None, 0)

    def is_active(self):
        return self.alive

    def stop_stream(self):
        self.on = False
        self.t.join()

    def close(self):
        pass


class FakeAudio:
    mics = []
    streams = {}

    def get_default_wasapi_loopback(self):
        return {"name": "喇叭", "index": 0, "defaultSampleRate": 8000, "maxInputChannels": 2}

    def get_host_api_info_by_type(self, _):
        return {"index": 9, "defaultInputDevice": 0 if self.mics else -1}

    def get_device_count(self):
        return len(self.mics)

    def get_device_info_by_index(self, i):
        return {"hostApi": 9, "defaultSampleRate": 8000, "maxInputChannels": 1, **self.mics[i]}

    def open(self, rate, channels, stream_callback, input_device_index, **kw):
        s = FakeStream(rate, channels, stream_callback)
        FakeAudio.streams[input_device_index] = s
        return s

    def terminate(self):
        pass


class Case(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="mr_rec_"))
        self.ends = (frozenset({"a", "b"}), "a")
        FakeAudio.streams = {}
        FakeAudio.mics = [{"name": "耳機麥克風", "index": 1}, {"name": "內建麥克風", "index": 2}]
        for p in (mock.patch.object(recorder.pyaudio, "PyAudio", FakeAudio),
                  mock.patch.object(recorder, "_endpoints", lambda: self.ends)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.d, True)

    def wait(self, cond, timeout=8):
        end = time.monotonic() + timeout
        while not cond():
            self.assertLess(time.monotonic(), end, "等待逾時")
            time.sleep(0.02)

    def start(self, **kw):
        r = recorder.Recorder(self.d / "會議", mic_name="耳機麥克風", **kw)
        r.start()
        return r

    def test_pause_adds_nothing(self):
        r = self.start()
        time.sleep(1)
        r.pause()
        at = r.elapsed()
        size = sum(f.stat().st_size for f in finalize.raw_files(r.folder))
        time.sleep(1.2)
        self.assertEqual(r.elapsed(), at, "暫停期間時間軸不可前進")
        self.assertEqual(sum(f.stat().st_size for f in finalize.raw_files(r.folder)), size, "暫停期間不可寫入聲音")
        r.resume()
        time.sleep(1)
        end = r.elapsed()
        out = r.stop()
        self.assertAlmostEqual(finalize.media_length(out["audio"]), end, delta=0.2)
        self.assertAlmostEqual(end, 2.0, delta=0.5)
        m = session.load(r.folder)
        self.assertEqual(len(m["pauses"]), 1)
        self.assertGreater(m["pauses"][0]["seconds"], 1)

    def test_other_window_leaves_session_alone(self):
        """暫停時片段檔是關閉的；另一個程式視窗不可以把這場當成可復原而動到檔案。"""
        r = self.start()

        time.sleep(0.6)
        r.pause()
        self.assertTrue(finalize.raw_files(r.folder))
        self.assertFalse(finalize.recoverable(r.folder))
        r.resume()
        time.sleep(0.3)
        r.stop()
        self.assertFalse((r.folder / recorder.LOCK).exists())
        self.assertFalse(finalize.recoverable(r.folder))

    def test_stop_while_paused(self):
        r = self.start()
        time.sleep(0.8)
        r.pause()
        out = r.stop()
        self.assertAlmostEqual(finalize.media_length(out["audio"]), 0.8, delta=0.3)

    def test_unplugged_mic_falls_back_then_returns(self):
        r = self.start()
        time.sleep(0.5)
        FakeAudio.streams[1].alive = False                 # 拔掉耳機
        FakeAudio.mics = FakeAudio.mics[1:]
        self.wait(lambda: 2 in FakeAudio.streams)
        self.wait(lambda: any("已恢復" in a and "內建麥克風" in a for a in r.alerts))
        self.assertTrue(any("麥克風從" in a and "沒有錄到" in a for a in r.alerts), r.alerts)
        FakeAudio.mics = [{"name": "耳機麥克風", "index": 1}] + FakeAudio.mics
        old = FakeAudio.streams.pop(1)
        self.ends = (frozenset({"a", "b", "c"}), "a")      # 插回來
        self.wait(lambda: 1 in FakeAudio.streams and FakeAudio.streams[1] is not old)
        r.stop()
        gaps = session.load(r.folder)["gaps"]
        self.assertEqual([g["track"] for g in gaps], ["mic"])
        self.assertIsNotNone(gaps[0]["end_ms"])

    def test_no_mic_left_keeps_system_sound(self):
        r = self.start()
        time.sleep(0.5)
        FakeAudio.mics = []
        FakeAudio.streams[1].alive = False
        self.wait(lambda: "mic" in r.open_gaps)
        time.sleep(1)
        self.assertIsNone(r.fault)
        self.assertGreater(r.levels()[0], 0, "會議聲音要繼續錄")
        r.stop()
        g = session.load(r.folder)["gaps"][0]
        self.assertGreater(g["end_ms"], g["start_ms"])

    def test_default_speaker_change_is_followed(self):
        r = self.start(mic=False)
        first = FakeAudio.streams[0]
        self.ends = (frozenset({"a", "b"}), "b")
        self.wait(lambda: FakeAudio.streams[0] is not first)
        r.stop()

    def test_sleep_is_not_recorded_as_silence(self):
        r = self.start()
        time.sleep(1.2)
        real, base = recorder._slept, time.monotonic
        with mock.patch.object(recorder, "_slept", lambda: real() + 3600), \
                mock.patch.object(recorder.time, "monotonic", lambda: base() + 3600):
            self.wait(lambda: any("睡眠" in a for a in r.alerts))
            time.sleep(1)
            self.assertLess(r.elapsed(), 10, "睡眠一小時不可算進錄製長度")
            out = r.stop()
        self.assertLess(finalize.media_length(out["audio"]), 10)
        self.assertEqual(session.load(r.folder)["gaps"][0]["reason"], "電腦睡眠")

    def test_low_disk_warns_then_faults(self):
        r = self.start()
        usage = shutil.disk_usage(self.d)
        with mock.patch.object(recorder.shutil, "disk_usage", lambda p: usage._replace(free=400 * recorder.MB)):
            self.wait(lambda: r.alerts)
            self.assertIn("快滿了", r.alerts[0])
            self.assertIsNone(r.fault)
        with mock.patch.object(recorder.shutil, "disk_usage", lambda p: usage._replace(free=100 * recorder.MB)):
            self.wait(lambda: r.fault)
        self.assertIn("空間不足", r.fault)
        self.assertTrue(r.stop()["audio"].exists(), "預留空間足以完成存檔")

    def test_write_error_keeps_data_and_recovers(self):
        """磁碟寫滿：後續寫入全部失敗，已寫入的部分可復原。"""
        r = self.start()
        time.sleep(1.5)
        with mock.patch.object(recorder.WavWriter, "write", side_effect=OSError(28, "No space left")), \
                mock.patch.object(session, "write_json", side_effect=OSError(28, "No space left")):
            self.wait(lambda: r.fault)
            self.assertIn("空間不足", r.fault)
            with self.assertRaisesRegex(RuntimeError, "復原錄製"):
                r.stop()
        self.assertTrue(finalize.recoverable(r.folder))
        out = finalize.recover(r.folder)
        self.assertGreater(finalize.media_length(out["audio"]), 1)

    def test_removed_disk(self):
        """用 subst 掛一個測試磁碟機，錄到一半移除，再接回來復原。"""
        disk = self.d / "disk"
        disk.mkdir()
        run = lambda *a: subprocess.run(["subst", *a], capture_output=True, creationflags=recorder.NO_WINDOW).returncode
        # 離線的網路磁碟在檔案系統裡看起來像不存在，要另外查登記，不可以去動使用者的磁碟代號
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Network", 0, winreg.KEY_READ) as k:
            taken = {winreg.EnumKey(k, i).upper() for i in range(winreg.QueryInfoKey(k)[0])}
        letter = next((c for c in "YXWVUT" if c not in taken and not Path(f"{c}:\\").exists()
                       and run(f"{c}:", str(disk)) == 0), None)
        if not letter:
            self.skipTest("沒有可用的磁碟代號")
        mounted = [True]
        self.addCleanup(lambda: mounted[0] and run(f"{letter}:", "/d"))     # 只移除這個測試自己掛的
        r = recorder.Recorder(Path(f"{letter}:\\會議"), mic_name="耳機麥克風")
        r.start()
        time.sleep(1.5)
        self.assertEqual(run(f"{letter}:", "/d"), 0)
        mounted[0] = False
        self.wait(lambda: r.fault, 12)
        with self.assertRaisesRegex(RuntimeError, "磁碟可能已移除"):
            r.stop()
        self.assertEqual(run(f"{letter}:", str(disk)), 0)
        mounted[0] = True
        out = finalize.recover(Path(f"{letter}:\\會議"))
        self.assertGreater(finalize.media_length(out["audio"]), 1)


if __name__ == "__main__":
    unittest.main()
