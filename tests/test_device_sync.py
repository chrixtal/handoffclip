"""真實裝置：影音對時與暫停（C01）。畫面右下角會閃白框並播放很小聲的提示音。
只在指名時執行：run_tests.py device_sync"""
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path

import numpy as np
import pyaudiowpatch as pyaudio

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import finalize  # noqa: E402
import recorder  # noqa: E402

RATE = 48000


def decode(path, *args):
    return subprocess.run([recorder.FFMPEG, "-v", "error", "-i", str(path), *args, "-"], capture_output=True,
                          stdin=subprocess.DEVNULL, creationflags=recorder.NO_WINDOW).stdout


class Sync(unittest.TestCase):
    def test_beep_and_flash(self):
        d = Path(tempfile.mkdtemp(prefix="mr_sync_"))
        self.addCleanup(shutil.rmtree, d, True)
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        W, H = root.winfo_screenwidth(), root.winfo_screenheight()
        x, y, size = W - 340, H - 340, 200
        root.geometry(f"{size}x{size}+{x}+{y}")
        root.config(bg="black")
        root.update()
        tone = (np.sin(np.arange(int(RATE * 0.4)) * 2 * np.pi * 1000 / RATE) * 0.02 * 32767).astype(np.int16)
        silence = np.zeros(RATE // 100, np.int16)
        state = {"left": np.zeros(0, np.int16)}
        p = pyaudio.PyAudio()

        def feed(_, n, *a):
            buf = state["left"]
            out = np.concatenate([buf[:n], np.zeros(max(0, n - len(buf)), np.int16)])
            state["left"] = buf[n:]
            return (np.repeat(out, 2).tobytes(), pyaudio.paContinue)

        spk = p.get_device_info_by_index(p.get_host_api_info_by_type(pyaudio.paWASAPI)["defaultOutputDevice"])
        out = p.open(format=pyaudio.paInt16, channels=2, rate=int(spk["defaultSampleRate"]), output=True,
                     output_device_index=spk["index"], frames_per_buffer=480, stream_callback=feed)
        rec = recorder.Recorder(d / "會議", system=True, mic=False, screen=True)

        def event():
            at = rec.elapsed()
            state["left"] = tone
            root.config(bg="white")
            root.update()
            time.sleep(0.4)
            root.config(bg="black")
            root.update()
            return at

        rec.start()
        time.sleep(1.5)
        marks = [event()]
        time.sleep(1.2)
        marks.append(event())
        time.sleep(0.8)
        t = threading.Thread(target=rec.pause)
        t.start()
        t.join()
        time.sleep(0.5)
        event()                                # 暫停中的事件：不可以出現在成品裡
        time.sleep(0.8)
        rec.resume()
        time.sleep(1.2)
        marks.append(event())
        time.sleep(1.2)
        marks.append(event())
        time.sleep(1)
        total = rec.elapsed()
        res = rec.stop()
        out.close()
        p.terminate()
        pcm = np.frombuffer(decode(res["video"], "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le"), np.int16).astype(float)
        env = np.abs(pcm[:len(pcm) // 80 * 80].reshape(-1, 80)).max(1)           # 10ms
        # 只看 1kHz 提示音，避開電腦上其他聲音
        k = np.exp(-2j * np.pi * 1000 / 8000 * np.arange(80))
        level = np.abs((pcm[:len(pcm) // 80 * 80].reshape(-1, 80) * k).sum(1)) / 40
        on = level > 150
        heard = [i / 100 for i in range(1, len(on)) if on[i] and not on[max(0, i - 25):i].any()]
        s = min(1.0, 1920 / W)
        cx, cy = int((x + size // 2) * s), int((y + size // 2) * s)
        fps = 25
        px = np.frombuffer(decode(res["video"], "-an", "-vf", f"crop=20:20:{cx - 10}:{cy - 10},scale=1:1,fps={fps}",
                                  "-pix_fmt", "gray", "-f", "rawvideo"), np.uint8)
        white = px > 128
        seen = [i / fps for i in range(1, len(white)) if white[i] and not white[i - 1]]
        fmt = lambda v: "、".join(f"{t:.2f}" for t in v)
        print(f"事件 {fmt(marks)}；聲音 {fmt(heard)}；畫面 {fmt(seen)}；全長 {total:.2f}，成品 {finalize.media_length(res['video']):.2f}")
        self.assertEqual(len(seen), 4, "暫停中的畫面不可被錄到")
        self.assertEqual(len(heard), 4, "暫停中的聲音不可被錄到")
        for m, a, v in zip(marks, heard, seen):
            self.assertLess(abs(a - v), 0.35, "影音不同步")
            self.assertLess(abs(a - m), 0.5, "標記位置和成品對不上")
        self.assertAlmostEqual(finalize.media_length(res["video"]), total, delta=0.4)


if __name__ == "__main__":
    unittest.main()
