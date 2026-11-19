"""錄音 / 錄影引擎：系統聲音 (WASAPI loopback) + 麥克風 + 螢幕 (ffmpeg gdigrab)。"""
import subprocess
import time
import wave
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pyaudiowpatch as pyaudio

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
NO_WINDOW = 0x08000000  # 不要跳出黑色 console 視窗


def list_microphones():
    """回傳 [{'name':..., 'default':bool}]，只列 WASAPI 的實體輸入裝置。"""
    p = pyaudio.PyAudio()
    try:
        wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_idx = wasapi.get("defaultInputDevice", -1)
        out = []
        for i in range(p.get_device_count()):
            d = p.get_device_info_by_index(i)
            if (d["hostApi"] == wasapi["index"] and d["maxInputChannels"] > 0
                    and not d.get("isLoopbackDevice")):
                out.append({"name": d["name"], "default": i == default_idx})
        return out
    finally:
        p.terminate()


class _Track:
    """一條音軌：把 callback 收到的 PCM 寫進 WAV，並依時間軸補上靜音。

    WASAPI loopback 在電腦沒有播放聲音時不會送資料，所以必須用時鐘補靜音，
    否則系統聲音和麥克風兩軌會對不上。
    """

    def __init__(self, p, device, path, t0):
        self.rate = int(device["defaultSampleRate"])
        self.channels = int(device["maxInputChannels"])
        self.t0 = t0
        self.frames = 0
        self.level = 0.0
        self.wf = wave.open(str(path), "wb")
        self.wf.setnchannels(self.channels)
        self.wf.setsampwidth(2)
        self.wf.setframerate(self.rate)
        self.stream = p.open(
            format=pyaudio.paInt16, channels=self.channels, rate=self.rate,
            input=True, input_device_index=device["index"],
            frames_per_buffer=self.rate // 10, stream_callback=self._callback)

    def _pad_to(self, target_frames):
        gap = target_frames - self.frames
        chunk = self.rate  # 一次補一秒，避免一次配置太大記憶體
        while gap > 0:
            n = min(gap, chunk)
            self.wf.writeframes(b"\x00" * (n * self.channels * 2))
            self.frames += n
            gap -= n

    def _callback(self, in_data, frame_count, time_info, status):
        expected_start = int((time.monotonic() - self.t0) * self.rate) - frame_count
        if expected_start - self.frames > self.rate // 5:  # 落後超過 0.2 秒才補
            self._pad_to(expected_start)
        self.wf.writeframes(in_data)
        self.frames += frame_count
        samples = np.frombuffer(in_data, dtype=np.int16)
        self.level = float(np.abs(samples).max()) / 32768.0 if samples.size else 0.0
        return (None, pyaudio.paContinue)

    def close(self, t_end):
        try:
            self.stream.stop_stream()
            self.stream.close()
        finally:
            self._pad_to(int((t_end - self.t0) * self.rate))
            self.wf.close()


class Recorder:
    def __init__(self, folder, system=True, mic=True, mic_name=None, screen=False):
        self.folder = Path(folder)
        self.want_system, self.want_mic, self.want_screen = system, mic, screen
        self.mic_name = mic_name
        self.p = None
        self.sys_track = self.mic_track = None
        self.screen_proc = self.screen_log = None
        self.t0 = None

    # ---------- 開始 ----------
    def start(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        try:
            if self.want_screen:
                self._start_screen()
            self.p = pyaudio.PyAudio()
            self.t0 = time.monotonic()
            if self.want_system:
                try:
                    dev = self.p.get_default_wasapi_loopback()
                except Exception as e:
                    raise RuntimeError(f"找不到可錄製的系統聲音輸出裝置：{e}")
                self.sys_track = _Track(self.p, dev, self.folder / "_system.wav", self.t0)
            if self.want_mic:
                dev = self._find_mic()
                self.mic_track = _Track(self.p, dev, self.folder / "_mic.wav", self.t0)
        except Exception:
            self._stop_capture()
            raise

    def _find_mic(self):
        wasapi = self.p.get_host_api_info_by_type(pyaudio.paWASAPI)
        if self.mic_name:
            for i in range(self.p.get_device_count()):
                d = self.p.get_device_info_by_index(i)
                if (d["hostApi"] == wasapi["index"] and d["name"] == self.mic_name
                        and d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice")):
                    return d
        idx = wasapi.get("defaultInputDevice", -1)
        if idx < 0:
            raise RuntimeError("找不到麥克風，請確認麥克風已接上，或取消勾選「錄麥克風」。")
        return self.p.get_device_info_by_index(idx)

    def _start_screen(self):
        self.screen_log = open(self.folder / "_screen.log", "wb")
        cmd = [FFMPEG, "-y", "-f", "gdigrab", "-framerate", "8", "-i", "desktop",
               "-vf", "scale='trunc(min(1920,iw)/2)*2':-2",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-g", "16",  # 每 2 秒一個關鍵影格，方便剪輯
               "-pix_fmt", "yuv420p", str(self.folder / "_screen.mkv")]
        self.screen_proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=self.screen_log,
            stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        time.sleep(0.4)
        if self.screen_proc.poll() is not None:
            self.screen_log.close()
            raise RuntimeError("螢幕錄影啟動失敗，詳見資料夾內的 _screen.log")

    # ---------- 即時狀態 ----------
    def levels(self):
        return (self.sys_track.level if self.sys_track else 0.0,
                self.mic_track.level if self.mic_track else 0.0)

    def elapsed(self):
        return time.monotonic() - self.t0 if self.t0 else 0.0

    # ---------- 停止 ----------
    def _stop_capture(self):
        t_end = time.monotonic()
        for tr in (self.sys_track, self.mic_track):
            if tr:
                try:
                    tr.close(t_end)
                except Exception:
                    pass
        if self.p:
            self.p.terminate()
            self.p = None
        if self.screen_proc:
            try:
                self.screen_proc.stdin.write(b"q")
                self.screen_proc.stdin.flush()
                self.screen_proc.wait(timeout=15)
            except Exception:
                self.screen_proc.kill()
            self.screen_proc = None
        if self.screen_log:
            self.screen_log.close()
            self.screen_log = None

    def stop(self):
        """停止擷取並合成輸出檔。回傳 {'audio': Path|None, 'video': Path|None}。"""
        self._stop_capture()
        f = self.folder
        wavs = [w for w in (f / "_system.wav", f / "_mic.wav") if w.exists()]
        audio = video = None

        if wavs:
            audio = f / "audio.m4a"
            cmd = [FFMPEG, "-y"]
            for w in wavs:
                cmd += ["-i", str(w)]
            if len(wavs) == 2:
                cmd += ["-filter_complex",
                        "amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95"]
            cmd += ["-ac", "1", "-ar", "44100", "-c:a", "aac", "-b:a", "64k", str(audio)]
            _run(cmd)

        screen = f / "_screen.mkv"
        if screen.exists():
            video = f / "video.mp4"
            cmd = [FFMPEG, "-y", "-i", str(screen)]
            if audio:
                cmd += ["-i", str(audio), "-map", "0:v", "-map", "1:a"]
            cmd += ["-c", "copy", "-movflags", "+faststart", str(video)]
            _run(cmd)

        # 合成成功才刪暫存檔
        for tmp in wavs + [screen, f / "_screen.log"]:
            try:
                tmp.unlink()
            except OSError:
                pass
        return {"audio": audio, "video": video}


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if r.returncode != 0:
        tail = r.stderr.decode("utf-8", "replace")[-600:]
        raise RuntimeError(f"ffmpeg 處理失敗（原始暫存檔已保留）：\n{tail}")
