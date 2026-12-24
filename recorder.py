"""錄音 / 錄影引擎：系統聲音 (WASAPI loopback) + 麥克風 + 螢幕 (ffmpeg gdigrab)。

錄製時間軸 = 實際時間扣掉暫停與睡眠。每次開始 / 續錄 / 裝置重接都產生新的「片段」檔案，
並記下它在時間軸上的起點；停止後由 finalize.py 依時間軸合成 audio.m4a / video.mp4。
片段邊錄邊寫進磁碟，程式被強制結束時，已寫入的部分可以由 finalize.recover() 救回。
"""
import ctypes
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import pyaudiowpatch as pyaudio

from i18n import tr
import finalize
import session

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
NO_WINDOW = 0x08000000  # 不要跳出黑色 console 視窗
MB = 1024 * 1024
RESERVE = 300 * MB      # 停止後合成成品至少要留的空間（錄影另外加上錄影檔大小）
MIC_STALL = 5           # 麥克風幾秒沒送資料就視為中斷（loopback 沒聲音時本來就不送，不能用這個判斷）
LOCK = "_recording.lock"  # 從開始到合成完成都開著，讓另一個程式視窗知道這場還在用（暫停時片段檔是關閉的）
TRACK_NAMES = {"system": tr("會議聲音"), "mic": tr("麥克風"), "screen": tr("錄螢幕")}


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


def free_minutes(folder, screen):
    """目前磁碟大約還能錄幾分鐘（兩軌原始音訊約 24MB/分，錄螢幕另抓 10MB/分且合成時要兩份）。"""
    free = shutil.disk_usage(folder).free - RESERVE
    return max(0, free / MB / (24 + (20 if screen else 0)))


def precheck(folder, system, mic, mic_name=None, screen=False, seconds=1.5):
    """開錄前檢查：實際收一小段聲音（只放暫存資料夾，檢查完就刪）。回傳 [(等級, 說明)]，等級為 ok / warn / fail。"""
    out = []
    try:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f"_check_{os.getpid()}.tmp"
        probe.write_bytes(b"x")
        probe.unlink()
        minutes = free_minutes(folder, screen)
        text = tr("儲存空間：大約還能錄 {minutes:.0f} 小時", minutes=minutes / 60) if minutes >= 120 else tr("儲存空間：大約只能再錄 {minutes:.0f} 分鐘", minutes=minutes)
        out.append(("fail" if minutes < 5 else "warn" if minutes < 120 else "ok", text))
    except OSError as e:
        out.append(("fail", tr("儲存位置無法寫入：{e}", e=e)))
    if screen:
        out.append(_check_screen_grab())
    if system or mic:
        out += _check_audio_devices(system, mic, mic_name, seconds)
    return out


def _check_screen_grab():
    r = subprocess.run([FFMPEG, "-hide_banner", "-f", "gdigrab", "-framerate", "8", "-i", "desktop", "-frames:v", "1",
                        "-f", "null", "-"], capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    return ("ok", tr("螢幕：可以擷取")) if r.returncode == 0 else ("fail", tr("螢幕：無法擷取畫面（可能在鎖定畫面，或被系統權限擋住）"))


def _check_audio_devices(system, mic, mic_name, seconds):
    out, tracks = [], []
    rec = Recorder(tempfile.mkdtemp(prefix="mr_check_"), system=system, mic=mic, mic_name=mic_name)
    rec.p = pyaudio.PyAudio()
    try:
        for key, want in (("system", system), ("mic", mic)):
            if not want:
                continue
            try:
                dev = rec._find_mic() if key == "mic" else rec._find_loopback()
                tracks.append((key, _Track(rec.p, dev, rec.folder / f"{key}.wav", time.monotonic())))
            except Exception as e:
                out.append(("fail", tr("{TRACK_NAMES}：{e}", TRACK_NAMES=TRACK_NAMES[key], e=e)))
        peak, end = {}, time.monotonic() + seconds
        while tracks and time.monotonic() < end:
            time.sleep(0.05)
            for key, trk in tracks:
                peak[key] = max(peak.get(key, 0.0), trk.level)
        for key, trk in tracks:
            trk.close(time.monotonic(), pad=False)
            name = trk.device_name.replace(" [Loopback]", "")
            if key == "mic" and mic_name and trk.device_name != mic_name:
                out.append(("warn", tr("麥克風：找不到「{mic_name}」，會改用「{name}」", mic_name=mic_name, name=name)))
            elif key == "mic" and not trk.frames:
                out.append(("fail", tr("麥克風：「{name}」沒有送出聲音資料，請重新接上或換一支", name=name)))
            elif key == "mic" and peak[key] == 0:
                out.append(("warn", tr("麥克風：「{name}」完全沒有聲音，可能被靜音", name=name)))
            elif key == "mic":
                out.append(("ok", tr("麥克風：「{name}」有收到聲音", name=name)))
            else:      # 沒有播放聲音時收不到資料是正常的，只能說明會錄哪個裝置
                out.append(("ok", tr("會議聲音：錄「{name}」播放的聲音", name=name) + (tr("（目前有聲音）") if peak[key] > 0.001 else tr("（目前沒有播放）"))))
    finally:
        rec.p.terminate()
        shutil.rmtree(rec.folder, ignore_errors=True)
    return out


def _slept():
    """開機以來電腦睡眠的總秒數（time.monotonic 含睡眠，QueryUnbiasedInterruptTime 不含）。"""
    t = ctypes.c_ulonglong()
    ctypes.windll.kernel32.QueryUnbiasedInterruptTime(ctypes.byref(t))
    return time.monotonic() - t.value / 1e7


class _JobLimits(ctypes.Structure):      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION，只用到 LimitFlags
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sets", ctypes.c_size_t * 2),
                ("active", ctypes.c_uint32), ("affinity", ctypes.c_size_t), ("prio", ctypes.c_uint32 * 2),
                ("io", ctypes.c_uint64 * 6), ("mem", ctypes.c_size_t * 4)]


_job = None


def _die_with_me(proc):
    """讓子行程跟著本程式一起結束。否則本程式被強制關閉時，ffmpeg 會繼續錄下去、占住檔案並用光硬碟。"""
    global _job
    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = ctypes.c_void_p
    if _job is None:
        _job = ctypes.c_void_p(k.CreateJobObjectW(None, None))     # 程式結束時由系統關閉，觸發結束子行程
        info = _JobLimits(flags=0x2000)                            # KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(_job, 9, ctypes.byref(info), ctypes.sizeof(info))
    return bool(k.AssignProcessToJobObject(_job, ctypes.c_void_p(int(proc._handle))))


class _Clock:
    """錄製時間軸。"""

    def __init__(self):
        self.base, self.t0 = 0.0, None

    def run(self, at):
        self.t0 = at

    def hold(self, at):
        if self.t0 is not None:
            self.base += max(0.0, at - self.t0)
            self.t0 = None

    def now(self, at=None):
        return self.base + (max(0.0, (time.monotonic() if at is None else at) - self.t0) if self.t0 is not None else 0.0)


class WavWriter:
    """邊錄邊寫的 WAV。檔頭長度先寫成「未知」，被強制結束也能讀到最後一次寫入的位置，也沒有 4GB 上限。"""

    def __init__(self, path, channels, rate):
        self.f = open(path, "wb", buffering=0)     # 不經過程式內緩衝，寫了就交給系統
        block = channels * 2
        self.f.write(b"RIFF" + struct.pack("<L", 0xFFFFFFFF) + b"WAVEfmt "
                     + struct.pack("<LHHLLHH", 16, 1, channels, rate, rate * block, block, 16)
                     + b"data" + struct.pack("<L", 0xFFFFFFFF))
        self.size = 0

    def write(self, data):
        if self.f.write(data) != len(data):
            raise OSError(28, tr("磁碟空間不足"))
        self.size += len(data)

    def sync(self):
        os.fsync(self.f.fileno())

    def close(self):
        try:
            if self.size < 0xFFFFFF00:
                self.f.seek(4)
                self.f.write(struct.pack("<L", self.size + 36))
                self.f.seek(40)
                self.f.write(struct.pack("<L", self.size))
        finally:
            self.f.close()


class _Track:
    """一條音軌：把 callback 收到的 PCM 寫進 WAV，並依時間軸補上靜音。

    WASAPI loopback 在電腦沒有播放聲音時不會送資料，所以必須用時鐘補靜音，
    否則系統聲音和麥克風兩軌會對不上。
    """

    def __init__(self, p, device, path, t0):
        self.device_name = device["name"]
        self.rate = int(device["defaultSampleRate"])
        self.channels = int(device["maxInputChannels"])
        self.t0 = t0
        self.frames = 0
        self.limit = None        # 暫停 / 停止時的截止點（frame），之後收到的聲音一律丟掉
        self.level = 0.0
        self.error = None
        self.slept = _slept()
        self.last_data = time.monotonic()
        self.mu = threading.Lock()       # 聲音 callback 與監看執行緒都會寫檔
        self.wav = WavWriter(path, self.channels, self.rate)
        try:
            self.stream = p.open(
                format=pyaudio.paInt16, channels=self.channels, rate=self.rate,
                input=True, input_device_index=device["index"],
                frames_per_buffer=self.rate // 10, stream_callback=self._callback)
        except Exception:
            self.wav.close()
            Path(path).unlink(missing_ok=True)
            raise

    def _pad_to(self, target_frames):
        gap = target_frames - self.frames
        chunk = self.rate  # 一次補一秒，避免一次配置太大記憶體
        while gap > 0:
            n = min(gap, chunk)
            self.wav.write(b"\x00" * (n * self.channels * 2))
            self.frames += n
            gap -= n

    def fill_silence(self):
        """電腦沒播放聲音時 loopback 不送資料：定期把靜音寫進檔案，萬一被強制結束，才分得出「安靜」和「沒錄到」。"""
        with self.mu:
            if self.error or self.limit is not None or _slept() - self.slept > 2 or time.monotonic() - self.last_data < 1:
                return
            try:
                self._pad_to(int((time.monotonic() - 0.5 - self.t0) * self.rate))
            except OSError as e:
                self.error = e

    def _callback(self, in_data, frame_count, time_info, status):
        with self.mu:
            return self._receive(in_data, frame_count)

    def _receive(self, in_data, frame_count):
        now = self.last_data = time.monotonic()
        if self.error or _slept() - self.slept > 2:     # 剛睡醒：等監看執行緒重開片段，不要補幾小時的靜音
            return (None, pyaudio.paContinue)
        try:
            expected_start = int((now - self.t0) * self.rate) - frame_count
            if self.limit is not None:
                expected_start = min(expected_start, self.limit)
            if expected_start - self.frames > self.rate // 5:  # 落後超過 0.2 秒才補
                self._pad_to(expected_start)
            if self.limit is not None:
                frame_count = max(0, min(frame_count, self.limit - self.frames))
                in_data = in_data[:frame_count * self.channels * 2]
            if frame_count:
                self.wav.write(in_data)
                self.frames += frame_count
        except OSError as e:
            self.error = e
            return (None, pyaudio.paContinue)
        samples = np.frombuffer(in_data, dtype=np.int16)
        self.level = float(np.abs(samples.astype(np.int32)).max()) / 32768.0 if samples.size else 0.0
        return (None, pyaudio.paContinue)

    def alive(self, mic):
        """裝置是否還在送資料。拔除裝置時 PortAudio 會把串流停掉。"""
        try:
            if not self.stream.is_active():
                return False
        except Exception:
            return False
        return not (mic and time.monotonic() - self.last_data > MIC_STALL)

    def cut(self, t_end):
        """從 t_end 起不再寫入新的聲音（立即生效，不等裝置關閉）。"""
        self.limit = max(0, int((t_end - self.t0) * self.rate))

    def close(self, t_end, pad=True):
        self.cut(t_end)
        try:
            self.stream.stop_stream()
            self.stream.close()
        except Exception:
            pass          # 裝置已經拔掉
        try:
            if pad and not self.error:
                self._pad_to(self.limit)
        except OSError as e:
            self.error = e
        finally:
            try:
                self.wav.close()
            except OSError as e:
                self.error = self.error or e


class _Screen:
    """一段螢幕錄影（一個 ffmpeg 行程）。"""

    def __init__(self, path):
        self.path = Path(path)
        self.log_path = self.path.with_suffix(".log")
        self.log = open(self.log_path, "wb")
        cmd = [FFMPEG, "-y", "-f", "gdigrab", "-framerate", "8", "-i", "desktop",
               "-vf", "scale='trunc(min(1920,iw)/2)*2':-2",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-g", "16",  # 每 2 秒一個關鍵影格，方便剪輯
               # 不預看、每秒寫出一次：被強制結束時最多掉約 1 秒（預設參數短錄影會整段讀不出來）
               "-tune", "zerolatency", "-cluster_time_limit", "1000", "-flush_packets", "1",
               "-pix_fmt", "yuv420p", str(self.path)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=self.log,
                                     stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        _die_with_me(self.proc)
        self.t0 = self._first_frame()

    def _first_frame(self, timeout=10):
        """等第一格畫面，回傳它的 time.monotonic() 時刻。ffmpeg 會在記錄檔寫出「start: <系統時間>」。"""
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.proc.poll() is None:
            m = re.search(rb"start: (\d{9,}\.\d+)", self.log_path.read_bytes())
            if m:
                return time.monotonic() - (time.time() - float(m[1]))
            time.sleep(0.03)
        self.close()
        tail = self.log_path.read_bytes()[-300:].decode("utf-8", "replace").strip()
        raise RuntimeError(tr("螢幕錄影啟動失敗：{x}", x=tail or tr('ffmpeg 沒有回應')))

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        try:
            if self.alive():
                self.proc.stdin.write(b"q")
                self.proc.stdin.flush()
                self.proc.wait(timeout=15)
        except Exception:
            self.proc.kill()
            self.proc.wait()
        finally:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            self.log.close()


class Recorder:
    def __init__(self, folder, system=True, mic=True, mic_name=None, screen=False, source="manual"):
        self.folder = Path(folder)
        self.want = {"system": system, "mic": mic, "screen": screen}
        self.mic_name = mic_name
        self.source = source
        self.p = None
        self.tracks = {}            # "system" / "mic" → _Track
        self.screen = None
        self.clock = _Clock()
        self.lock = threading.RLock()
        self.running = False
        self.paused = False
        self.fault = None           # 無法繼續錄（空間不足、磁碟移除）時的原因，主程式看到就停止
        self.alerts = []            # 要顯示給使用者的異常訊息
        self.clips, self.pauses, self.gaps = [], [], []
        self.open_gaps = {}         # 進行中的缺口：track → gap
        self.devices = None
        self._n = 0
        self._stop = threading.Event()
        self._warned_low = False
        self._lock_file = None

    # ---------- 開始 ----------
    def start(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        try:
            self._lock_file = open(self.folder / LOCK, "wb")
            self._open(strict=True)
        except Exception:
            self._close(time.monotonic())
            self._unlock()
            raise
        self.running = True
        self._save("recording")
        self.monitor = threading.Thread(target=self._watch, daemon=True)
        self.monitor.start()

    def _open(self, strict=False):
        """開啟所有來源，接續時間軸。strict=True 時任何來源失敗就整個放棄；否則缺少的來源記成缺口。"""
        t0 = None
        if self.want["screen"]:
            t0 = self._open_screen(strict)
        # 有錄影時，時間軸從第一格畫面開始，聲音往前補靜音，兩者才會對齊
        self.clock.run(t0 if t0 is not None else time.monotonic())
        self._open_audio(strict)

    def _open_screen(self, strict=False):
        self._n += 1
        path = self.folder / f"_screen_{self._n:03d}.mkv"
        try:
            self.screen = _Screen(path)
        except Exception:
            self.screen = None
            path.unlink(missing_ok=True)
            if strict:
                raise
            self._gap("screen", tr("無法擷取螢幕畫面"))
            return None
        self._add_clip("screen", path, self.clock.now(self.screen.t0))
        self._end_gap("screen")
        return self.screen.t0

    def _open_audio(self, strict=False):
        self.p = pyaudio.PyAudio()
        self.devices = _endpoints()
        for track in ("system", "mic"):
            if not self.want[track]:
                continue
            self._n += 1
            path = self.folder / f"_{track}_{self._n:03d}.wav"
            t0 = time.monotonic()
            try:
                dev = self._find_mic() if track == "mic" else self._find_loopback()
                trk = _Track(self.p, dev, path, t0)
            except Exception as e:
                if strict:
                    raise
                self._gap(track, tr("找不到可用的裝置（{e}）", e=e))
                continue
            self.tracks[track] = trk
            self._add_clip(track, path, self.clock.now(t0), device=trk.device_name)
            self._end_gap(track, trk.device_name)

    def _add_clip(self, track, path, start, **extra):
        self.clips.append({"track": track, "file": path.name, "start_ms": session.ms(start), **extra})

    def _find_loopback(self):
        try:
            return self.p.get_default_wasapi_loopback()
        except Exception as e:
            raise RuntimeError(tr("找不到可錄製的系統聲音輸出裝置：{e}", e=e))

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
            raise RuntimeError(tr("找不到麥克風，請確認麥克風已接上，或取消勾選「麥克風」。"))
        return self.p.get_device_info_by_index(idx)

    def _unlock(self):
        if self._lock_file:
            try:
                self._lock_file.close()
                (self.folder / LOCK).unlink(missing_ok=True)
            except OSError:
                pass          # 磁碟已移除
            self._lock_file = None

    # ---------- 關閉 ----------
    def _close_audio(self, t_end, lost=()):
        for trk in self.tracks.values():
            trk.cut(t_end)                       # 兩軌先一起截止，再慢慢關
        for name, trk in self.tracks.items():
            trk.close(t_end, pad=name not in lost)
            if trk.error and not self.fault:
                self.fault = _disk_reason(trk.error)
        self.tracks = {}
        if self.p:
            self.p.terminate()
            self.p = None

    def _close(self, t_end):
        self.clock.hold(t_end)
        self._close_audio(t_end)
        if self.screen:
            self.screen.close()
            self.screen = None

    # ---------- 缺口 ----------
    def _gap(self, track, reason, at=None, wall=None):
        """track 從現在起沒有錄到。同一來源的缺口進行中時不重複記。"""
        if track in self.open_gaps:
            return
        start = session.ms(self.clock.now() if at is None else at)
        gap = {"track": track, "start_ms": start, "end_ms": None, "reason": reason}
        self.gaps.append(gap)
        self.open_gaps[track] = gap
        self.alerts.append(tr("{TRACK_NAMES}從 {time} 起沒有錄到：{reason}", TRACK_NAMES=TRACK_NAMES[track], time=finalize.clock(start), reason=reason))

    def _end_gap(self, track, device=None):
        gap = self.open_gaps.pop(track, None)
        if gap:
            gap["end_ms"] = session.ms(self.clock.now())
            self.alerts.append(tr("{TRACK_NAMES}已恢復錄製", TRACK_NAMES=TRACK_NAMES[track]) + (tr("（{device}）", device=device) if device else "")
                               + tr("，缺口 {time}～{time2}", time=finalize.clock(gap['start_ms']), time2=finalize.clock(gap['end_ms'])))

    # ---------- 暫停 ----------
    def pause(self):
        now = time.monotonic()
        if self.running and not self.paused:
            for trk in list(self.tracks.values()):
                trk.cut(now)          # 先截止再等鎖：監看執行緒可能正在重開裝置，按下暫停後不可多錄
        with self.lock:
            if self.paused or not self.running:
                return
            self.paused = True
            self._close(now)
            self.pauses.append({"at_ms": session.ms(self.clock.now()), "began": time.time(), "seconds": None})
            self._save("recording")

    def resume(self):
        with self.lock:
            if not self.paused or not self.running:
                return
            try:
                self._open()
            except Exception:
                self._close(time.monotonic())      # 沒接續成功：維持暫停，可以再按一次
                raise
            self.pauses[-1]["seconds"] = round(time.time() - self.pauses[-1]["began"], 1)
            self.paused = False
            self._save("recording")

    # ---------- 監看：裝置、磁碟、睡眠 ----------
    def _watch(self):
        slept, n, changed = _slept(), 0, 0
        # 錄製期間不讓電腦因為閒置而睡眠；錄螢幕時連螢幕也不關。執行緒結束就自動失效，不改系統設定
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 1 | (2 if self.want["screen"] else 0))
        while not self._stop.wait(1.0):
            n += 1
            try:
                with self.lock:
                    if self._stop.is_set() or self.fault:
                        continue
                    if _slept() - slept > 2:
                        self._after_sleep(_slept() - slept)
                        slept = _slept()
                    if not self.paused:
                        self._check_screen(n)
                        changed = self._check_audio(changed, n)
                    if n % 5 == 0:
                        self._check_disk()
                        if not self.fault:
                            self._save("recording", sync=n % 10 == 0)
            except OSError as e:
                self.fault = self.fault or _disk_reason(e)
            except Exception as e:      # 監看本身出錯不可中斷錄製
                self.alerts.append(tr("監看錄製狀態時發生錯誤：{e}", e=e))

    def _after_sleep(self, seconds):
        """睡眠期間沒有錄到東西，時間軸也不計；醒來後開新片段接續。"""
        if self.paused:
            return
        woke = time.monotonic()
        t_end = woke - seconds
        self._close(t_end)
        at = session.ms(self.clock.now())
        self.gaps.append({"track": "all", "start_ms": at, "end_ms": at, "wall_seconds": round(seconds),
                          "reason": tr("電腦睡眠")})
        self.alerts.append(tr("電腦睡眠約 {seconds:.0f} 分鐘，這段時間沒有錄到（位置 {time}）", seconds=seconds / 60, time=finalize.clock(at)))
        self._open()

    def _check_screen(self, n):
        if not self.want["screen"]:
            return
        if self.screen and not self.screen.alive():
            self.screen.close()
            self.screen = None
            self._gap("screen", tr("螢幕擷取中斷（可能是鎖定畫面或系統權限視窗）"))
        if not self.screen and n % 5 == 0:
            self._open_screen()

    def _check_audio(self, changed, n):
        if "system" in self.tracks:
            self.tracks["system"].fill_silence()
        lost = [k for k, trk in self.tracks.items() if not trk.error and not trk.alive(mic=k == "mic")]
        for trk in self.tracks.values():
            if trk.error:
                self.fault = _disk_reason(trk.error)
                return 0
        for k in lost:
            self._gap(k, tr("裝置已中斷"))
        # 有來源缺席或預設喇叭換了：裝置清單有變動（且穩定 2 秒）才重開，避免一直打斷正常的那一軌
        now = _endpoints()
        need = now != self.devices and (any(k in self.open_gaps for k in ("system", "mic"))
                                        or (self.want["system"] and now and now[1] != (self.devices or now)[1])
                                        or self._mic_is_substitute())
        changed = changed + 1 if need else 0
        # 兩軌都沒了就沒有「正常的那一軌」要顧慮，每 10 秒重試一次
        dead = not self.tracks and (self.want["system"] or self.want["mic"]) and n % 10 == 0
        if lost or dead or changed >= 2:
            self._close_audio(time.monotonic(), lost)
            self._open_audio()
            changed = 0
        return changed

    def _mic_is_substitute(self):
        trk = self.tracks.get("mic")
        return bool(trk and self.mic_name and trk.device_name != self.mic_name)

    def _check_disk(self):
        free = shutil.disk_usage(self.folder).free
        need = RESERVE + sum(f.stat().st_size for f in self.folder.glob("_screen_*.mkv"))
        if free < need:
            self.fault = tr("儲存空間不足（只剩 {free:,} MB）", free=free // MB)
        elif free < need * 2 and not self._warned_low:
            self._warned_low = True
            self.alerts.append(tr("儲存空間快滿了（剩 {free:,} MB），低於 {need:,} MB 時會自動停止並存檔", free=free // MB, need=need // MB))

    # ---------- 即時狀態 ----------
    def levels(self):
        trk = self.tracks
        return tuple(trk[k].level if k in trk else 0.0 for k in ("system", "mic"))

    def elapsed(self):
        return self.clock.now()

    def _save(self, state, sync=False):
        if sync:
            for trk in list(self.tracks.values()):
                trk.wav.sync()
        now = session.ms(self.clock.now())

        def change(m):
            if m["source"] == "legacy":
                m["source"] = self.source
                m["created"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            m.update(state=state, clips=self.clips, pauses=self.pauses, gaps=self.gaps, beat_ms=now)
        session.update(self.folder, change)

    # ---------- 停止 ----------
    def stop(self):
        """停止擷取並合成輸出檔。回傳 {'audio': Path|None, 'video': Path|None}。"""
        t_end = time.monotonic()
        for trk in list(self.tracks.values()):
            trk.cut(t_end)
        self._stop.set()
        try:
            return self._finish(t_end)
        finally:
            self._unlock()

    def _finish(self, t_end):
        with self.lock:
            self.running = False
            self._close(t_end)
            for track in list(self.open_gaps):
                self.open_gaps.pop(track)["end_ms"] = session.ms(self.clock.now())
            try:
                self._save("processing")
                session.update(self.folder, lambda m: m.update(duration_ms=session.ms(self.clock.now())))
            except OSError as e:
                raise RuntimeError(tr("{disk_reason}。已寫入的部分保留在原位置，磁碟恢復後可在會議清單按右鍵「復原錄製」。", disk_reason=_disk_reason(e)))
        return finalize.build(self.folder)


def _disk_reason(e):
    if getattr(e, "errno", None) == 28 or getattr(e, "winerror", None) in (39, 112):
        return tr("儲存空間不足，無法繼續寫入")
    return tr("儲存位置無法寫入（磁碟可能已移除）：{e}", e=e)


def _endpoints():
    """(音訊裝置 ID 集合, 預設喇叭 ID)；讀取失敗回傳 None。"""
    import meetwatch
    try:
        return meetwatch.endpoints()
    except Exception:
        return None
