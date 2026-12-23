"""逾兩小時的錄製在斷網狀態下轉逐字稿、擷取關鍵畫面、另存片段（C03）。內容由 Windows 內建語音合成，不用真實錄音。
只在指名時執行（約 2～4 分鐘）：run_tests.py device_long"""
import hashlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import editor  # noqa: E402
import keyframes  # noqa: E402
import recorder  # noqa: E402
import transcribe  # noqa: E402

SR = 16000
TOTAL = 125 * 60
SHORT = ["伺服器已經重新啟動", "請確認訂單數量", "下週安排設備驗收", "報表格式需要調整"]
LONG = "接下來說明產線系統的操作流程，首先開啟工單畫面，選擇機台編號，然後輸入數量，最後按下確認並且列印標籤"


def speak(texts, folder):
    """用 SAPI 合成 16kHz 單聲道語音，回傳 [int16 陣列]。"""
    lines = ["$v = New-Object -ComObject SAPI.SpVoice",
             "$zh = $v.GetVoices() | ? { $_.GetDescription() -match 'Chinese|Hanhan' } | select -First 1; if ($zh) { $v.Voice = $zh }"]
    for i, t in enumerate(texts):
        lines.append(f"$f = New-Object -ComObject SAPI.SpFileStream; $f.Format.Type = 18; $f.Open('{folder}\\s{i}.wav', 3);"
                     f" $v.AudioOutputStream = $f; [void]$v.Speak('{t}'); $f.Close()")
    ps = folder / "say.ps1"
    ps.write_text("\n".join(lines), encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)], check=True,
                   creationflags=recorder.NO_WINDOW)
    out = []
    for i in range(len(texts)):
        with wave.open(str(folder / f"s{i}.wav")) as w:
            assert w.getframerate() == SR
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16)
        loud = np.flatnonzero(np.abs(a) > 300)
        out.append(a[loud[0]:loud[-1]])
    return out


class Long(unittest.TestCase):
    def test_two_hours_offline(self):
        d = Path(tempfile.mkdtemp(prefix="mr_long_"))
        self.addCleanup(shutil.rmtree, d, True)
        folder = d / "2026-12-24_0900_長會議"
        folder.mkdir()
        *short, long = speak(SHORT + [LONG], d)
        pcm = (np.random.default_rng(1).normal(0, 12, TOTAL * SR)).astype(np.int16)      # 一點點底噪
        said = []
        for sec in range(30, TOTAL - 30, 60):       # 每分鐘一句，避開分段附近（分段附近另外放長句）
            a = short[(sec // 60) % len(short)]
            pcm[sec * SR:sec * SR + len(a)] = a
            said.append((sec, SHORT[(sec // 60) % len(SHORT)]))
        for sec in range(300, TOTAL - 30, 300):     # 每個分段點都壓在一句長話中間
            s = int((sec - len(long) / SR / 2) * SR)
            pcm[s:s + len(long)] = long
            said.append((s / SR, LONG))
        with wave.open(str(d / "in.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        video = folder / "video.mp4"
        subprocess.run([recorder.FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"testsrc=s=640x360:r=2:d={TOTAL}", "-i", str(d / "in.wav"),
                        "-c:v", "libx264", "-preset", "ultrafast", "-g", "4", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
                        "-shortest", str(video)], check=True, creationflags=recorder.NO_WINDOW)
        audio = folder / "audio.m4a"
        subprocess.run([recorder.FFMPEG, "-v", "error", "-i", str(video), "-vn", "-c", "copy", str(audio)], check=True,
                       creationflags=recorder.NO_WINDOW)
        before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (audio, video)}
        tried = []

        def blocked(*a, **k):
            tried.append(a[1:] if a and isinstance(a[0], socket.socket) else a)
            raise OSError("模擬斷網")

        points = transcribe._split_points(transcribe._decode(audio))
        self.assertEqual(points, sorted(set(points)))
        self.assertGreater(len(points), 24)
        with mock.patch.object(socket.socket, "connect", blocked), mock.patch.object(socket, "getaddrinfo", blocked), \
                mock.patch.object(transcribe, "MODELS_DIR", ROOT / "models"):
            t = time.monotonic()
            transcribe.transcribe(audio, folder / "transcript.txt", model_name="small")
            took = time.monotonic() - t
            sheets, _ = keyframes.extract(video, folder, duration=editor.probe_duration(video))
            dest = d / "片段"
            editor.export_clip(folder, 7000, 7030, dest)
        self.assertEqual(tried, [], "斷網時不應該嘗試連線")
        lines = [(int(h) * 3600 + int(m) * 60 + int(s), x) for h, m, s, x in
                 re.findall(r"\[(\d+):(\d+):(\d+)\] (.*)", (folder / "transcript.txt").read_text(encoding="utf-8"))]
        missing = [s for s, _ in said if not any(abs(t - s) <= 2 for t, _ in lines)]      # 時間誤差 2 秒內才算找到
        starts = "接下來說明"
        cut = [x for _, x in lines if starts in x]
        extra = [(t, x) for t, x in lines if not any(s - 3 <= t <= s + (14 if x0 == LONG else 5) for s, x0 in said)]
        print(f"125 分鐘、{len(points) - 1} 段，轉錄 {took:.0f} 秒；放入 {len(said)} 句，漏 {len(missing)} 句 {missing[:5]}，"
              f"多出 {len(extra)} 行 {extra[:3]}；分段點長句開頭出現 {len(cut)}/24 次；關鍵畫面 {len(sheets)} 張；連線嘗試 {len(tried)} 次")
        self.assertEqual(missing, [])
        self.assertEqual(extra, [])
        self.assertAlmostEqual(len(cut), 24, delta=2)
        self.assertTrue(sheets)
        self.assertAlmostEqual(editor.probe_duration(dest / "audio.m4a"), 30, delta=0.6)
        self.assertIn("00:00:", (dest / "transcript.txt").read_text(encoding="utf-8"))
        self.assertEqual(before, {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (audio, video)}, "另存不可更動原檔")


if __name__ == "__main__":
    unittest.main()
