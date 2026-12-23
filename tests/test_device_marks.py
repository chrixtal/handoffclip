"""真實裝置：10 個標記對得上成品內容，誤差 1 秒內（C04）。右下角的方塊會變換灰階；快速鍵用少見的組合。
只在指名時執行：run_tests.py device_marks"""
import ctypes
import shutil
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import export_doc  # noqa: E402
import finalize  # noqa: E402
import hotkey  # noqa: E402
import markers  # noqa: E402
import recorder  # noqa: E402
import session  # noqa: E402

COMBO, KEYS = "Ctrl+Alt+Shift+F11", (0x11, 0x12, 0x10, 0x7A)


class Marks(unittest.TestCase):
    def test_ten_marks(self):
        d = Path(tempfile.mkdtemp(prefix="mr_marks_"))
        self.addCleanup(shutil.rmtree, d, True)
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        W, H = root.winfo_screenwidth(), root.winfo_screenheight()
        x, y = W - 340, H - 340
        root.geometry(f"200x200+{x}+{y}")
        shade = lambda i: 20 + i * 22
        paint = lambda i: (root.config(bg="#%02x%02x%02x" % ((shade(i),) * 3)), root.update())
        paint(0)
        rec = recorder.Recorder(d / "會議", system=True, mic=False, screen=True)
        rec.start()
        key = hotkey.Hotkey(COMBO, lambda: markers.add(rec.folder, markers.new(session.ms(rec.elapsed()))))
        self.addCleanup(key.stop)
        self.assertTrue(key.ok)
        n = 0

        def event(wait, by_key=False):
            nonlocal n
            n += 1
            if n < 11:
                paint(n)
            if by_key:
                for vk in KEYS:
                    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                for vk in reversed(KEYS):
                    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            else:
                markers.add(rec.folder, markers.new(session.ms(rec.elapsed())))
            time.sleep(wait)

        event(1.2)                      # 片頭
        event(1.2, by_key=True)         # 真的按快速鍵
        for _ in range(3):
            event(0.3)                  # 快速連按
        event(0.6)
        rec.pause()                     # 跨分段
        time.sleep(0.7)
        rec.resume()
        event(1.2)
        event(1.0, by_key=True)
        event(1.0)
        event(0.35)                     # 片尾
        out = rec.stop()
        marks = session.load(rec.folder)["markers"]
        self.assertEqual(len(marks), 10)
        length = session.ms(finalize.media_length(out["video"]))
        s = min(1.0, 1920 / W)
        px = (int((x + 100) * s), int((y + 100) * s))
        raw = __import__("subprocess").run(
            [recorder.FFMPEG, "-v", "error", "-i", str(out["video"]), "-an", "-vf", f"crop=16:16:{px[0] - 8}:{px[1] - 8},scale=1:1,fps=25",
             "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, creationflags=recorder.NO_WINDOW).stdout
        errors = []
        for i, m in enumerate(marks, 1):
            first = next(k for k, v in enumerate(raw) if abs(v - shade(i)) <= 9)
            errors.append(first * 40 - m["at_ms"])
        print("標記位置", [m["at_ms"] for m in marks], "成品長度", length, "\n畫面與標記的差（毫秒）", errors)
        self.assertLess(max(map(abs, errors)), 1000)
        self.assertIn("開頭", markers.span(marks[0], length)[2])
        self.assertIn("結尾", markers.span(marks[-1], length)[2])
        for m in marks:                 # 每個標記都取得到畫面
            self.assertIsNotNone(export_doc.frame(out["video"], min(m["at_ms"], length - 200)))


if __name__ == "__main__":
    unittest.main()
