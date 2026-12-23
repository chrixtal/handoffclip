"""真實裝置：錄製中強制結束程式，再復原（C02）。只在指名時執行：run_tests.py device_kill"""
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import finalize  # noqa: E402
import recorder  # noqa: E402
import session  # noqa: E402

CHILD = """
import sys, time
sys.path.insert(0, sys.argv[1])
import recorder
r = recorder.Recorder(sys.argv[2], system=True, mic=True, screen=True)
r.start()
print("GO", r.screen.proc.pid, flush=True)
time.sleep(4); r.pause(); time.sleep(1); r.resume()
print("RESUMED", flush=True)
time.sleep(60)
"""


def alive(pid):
    out = subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/nh"], capture_output=True, creationflags=recorder.NO_WINDOW)
    return str(pid).encode() in out.stdout


class Kill(unittest.TestCase):
    def test_kill_and_recover(self):
        d = Path(tempfile.mkdtemp(prefix="mr_kill_"))
        self.addCleanup(shutil.rmtree, d, True)
        folder = d / "會議"
        p = subprocess.Popen([sys.executable, "-B", "-c", CHILD, str(ROOT), str(folder)],
                             stdout=subprocess.PIPE, creationflags=recorder.NO_WINDOW)
        self.addCleanup(p.kill)
        self.assertTrue(p.stdout.readline().startswith(b"GO"))
        p.stdout.readline()
        time.sleep(5)
        self.assertFalse(finalize.recoverable(folder), "錄製中不可視為可復原")
        beat = session.load(folder)["beat_ms"] / 1000
        t = time.monotonic()
        p.kill()
        p.wait()
        while not finalize.recoverable(folder):               # ffmpeg 應該跟著結束並放開檔案
            self.assertLess(time.monotonic() - t, 5, "強制結束後檔案還被占用")
            time.sleep(0.1)
        out = finalize.recover(folder)
        a, v = finalize.media_length(out["audio"]), finalize.media_length(out["video"])
        p.stdout.close()
        print(f"強制結束：約錄 9 秒（最後心跳 {beat:.1f}），復原 聲音 {a:.1f} 秒、畫面 {v:.1f} 秒")
        self.assertGreater(a, 8)
        self.assertGreater(v, 7)
        self.assertEqual(finalize.raw_files(folder), [])
        text = "\n".join(finalize.describe(session.load(folder)))
        print(text)
        self.assertIn("異常中斷", text)
        self.assertNotIn("會議聲音沒有錄到", text, "電腦沒播放聲音是安靜，不是沒錄到")


if __name__ == "__main__":
    unittest.main()
