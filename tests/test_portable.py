"""隨身版換電腦（磁碟代號改變）後，仍可開啟舊錄音、標記與問題單（C03）。

模擬方式：在 A 位置建立資料，整個資料夾搬到 B 位置再開。對程式來說和換磁碟代號一樣，都是絕對路徑變了。
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = r'''
import sys, time, json, subprocess, tkinter as tk
from pathlib import Path
base, step, root_dir = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
sys.path.insert(0, root_dir)
sys.frozen, sys.executable = True, str(base / "MeetingRecorder.exe")
import app, editor, issue, markers, session
app.about.show_whats_new = lambda *a, **k: None
assert app.PORTABLE and app.DATA_DIR == base / "data", app.DATA_DIR
root = tk.Tk(); root.withdraw()
a = app.App(root)
if step == "first":
    assert not a.cfg["auto_meeting"] and a.cfg["screen"]
    f = base / "錄音" / "2026-12-24_0900_甲廠驗收"; f.mkdir(parents=True)
    ff = lambda *x: subprocess.run([editor.FFMPEG, "-y", "-v", "error", *x], check=True, creationflags=editor.NO_WINDOW)
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=5:d=12", "-f", "lavfi", "-i", "sine=d=12", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(f / "video.mp4"))
    ff("-i", str(f / "video.mp4"), "-vn", "-c", "copy", str(f / "audio.m4a"))
    issue.save(f, dict(issue.new(f, markers.add(f, markers.new(6000, 3, 3, text="存檔失敗"))), steps="一\n二"))
    a.save_config()
else:
    a.refresh_list()
    assert any("甲廠驗收" in x for x in a.listbox.get(0, "end")), a.listbox.get(0, "end")
    f = Path(a.cfg["output_dir"]) / "2026-12-24_0900_甲廠驗收"
    assert f.parent == base / "錄音", f
    ed = editor.Editor(root, f)
    end = time.time() + 20
    while ed.env is None and time.time() < end: root.update(); time.sleep(.02)
    assert abs(ed.duration - 12) < .5 and len(ed.panel.tree.get_children()) == 1
    out, _ = issue.export(f, issue.load_all(f)[0])
    assert (out / "畫面.png").exists() and (out / "節錄.mp4").exists()
    ed.close()
root.destroy()
print("ok")
'''


class Portable(unittest.TestCase):
    def run_step(self, base, step):
        r = subprocess.run([sys.executable, "-B", "-c", SCRIPT, str(base), step, str(ROOT)], capture_output=True, encoding="utf-8",
                           errors="replace", env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"}, timeout=60)
        self.assertIn("ok", r.stdout, r.stderr[-1500:])

    def test_moved_to_another_place(self):
        d = Path(tempfile.mkdtemp(prefix="mr_usb_"))
        self.addCleanup(shutil.rmtree, d, True)
        first, second = d.resolve() / "E" / "隨身版", d.resolve() / "F" / "隨身版"
        first.mkdir(parents=True)
        (first / "portable.txt").write_text("x", encoding="utf-8")
        self.run_step(first, "first")
        self.assertEqual(json.loads((first / "data" / "config.json").read_text(encoding="utf-8"))["output_dir"], "錄音")
        for f in first.rglob("*.json"):
            self.assertNotIn("mr_usb_", f.read_text(encoding="utf-8"), f"{f.name} 記了絕對路徑")
        second.parent.mkdir()
        first.rename(second)
        self.run_step(second, "second")


if __name__ == "__main__":
    unittest.main()
