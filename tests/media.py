"""產生與檢查合成影音素材（不需要麥克風、喇叭或螢幕）。"""
import subprocess

import numpy as np

from support import ROOT  # noqa: F401  （確保匯入路徑）
import recorder

FFMPEG, NO_WINDOW = recorder.FFMPEG, recorder.NO_WINDOW


def ff(*args):
    r = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-y", *map(str, args)],
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace"))
    return r.stdout


def wav(path, seconds, beeps=(), rate=48000, channels=2, freq=1000, crashed=False):
    """靜音中在 beeps（秒）各放 0.2 秒提示音。crashed=True：不更新檔頭，模擬被強制結束。"""
    a = np.zeros(int(seconds * rate), np.float32)
    tone = 0.5 * np.sin(2 * np.pi * freq * np.arange(int(0.2 * rate)) / rate)
    for b in beeps:
        i = int(b * rate)
        a[i:i + len(tone)] = tone[:max(0, len(a) - i)]
    w = recorder.WavWriter(path, channels, rate)
    w.write((np.repeat(a[:, None], channels, 1) * 32767).astype(np.int16).tobytes())
    w.f.close() if crashed else w.close()


def video(path, seconds, color="black", flashes=(), size="640x360"):
    """單色畫面，在 flashes（秒）各閃 0.5 秒白色。"""
    vf = ",".join(f"drawbox=c=white:t=fill:enable='between(t,{f},{f + 0.5})'" for f in flashes) or "null"
    ff("-f", "lavfi", "-i", f"color=c={color}:s={size}:r=8:d={seconds}", "-vf", vf, "-c:v", "libx264",
       "-preset", "ultrafast", "-tune", "zerolatency", "-g", "16", "-pix_fmt", "yuv420p", path)


def beeps(path, freq=1000, rate=16000):
    """回傳音檔裡提示音開始的時間（秒）。用頻率判斷，環境雜音不會誤判。"""
    pcm = np.frombuffer(ff("-i", path, "-vn", "-ac", "1", "-ar", rate, "-f", "s16le", "-"), np.int16) / 32768
    hop = rate // 50
    k = len(pcm) // hop
    ref = np.exp(-2j * np.pi * freq * np.arange(hop) / rate)
    level = np.abs((pcm[:k * hop].reshape(k, hop) * ref).mean(axis=1)) * 2
    on = level > max(0.3 * level.max(), 0.002)
    return [round(i / 50, 2) for i in range(k) if on[i] and not on[max(0, i - 10):i].any()]


def brightness(path, fps=8):
    """回傳每格畫面的平均亮度（依時間等距取樣）。"""
    raw = np.frombuffer(ff("-i", path, "-vf", f"fps={fps},scale=16:16,format=gray", "-f", "rawvideo", "-"), np.uint8)
    return raw.reshape(-1, 256).mean(axis=1)


def flashes(path, fps=8):
    b = brightness(path, fps) > 128
    return [round(i / fps, 2) for i in range(len(b)) if b[i] and (i == 0 or not b[i - 1])]
