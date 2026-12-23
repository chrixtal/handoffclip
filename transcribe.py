"""本機語音轉文字 (faster-whisper)。音檔不會離開這台電腦。

長錄音會切成約 5 分鐘一段逐段辨識（切點選在附近最安靜的地方），
避免一次把整場會議載進記憶體而發生「Unable to allocate ... GiB」。
"""
import os
import subprocess
import sys
import threading
import time
import types
from fnmatch import fnmatch
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # 用一般 HTTP 下載，才能看得到進度

# faster-whisper 會匯入 PyAV 來解碼檔案；我們自己用 ffmpeg.exe 解碼再傳陣列進去，用不到它。
# PyAV 附帶 GPL 的 libx264 / libx265，因此不打包進成品，這裡放一個空模組讓匯入通過。
sys.modules.setdefault("av", types.ModuleType("av"))

import numpy as np

SR = 16000
CHUNK = 5 * 60 * SR      # 每段約 5 分鐘
SEARCH = 10 * SR         # 在切點前後 10 秒內找最安靜處
MODELS_DIR = Path(__file__).resolve().parent / "models"
MODEL_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]

OFFLINE = False          # 僅本機模式：沒有模型時不下載，直接說明

_model = None
_model_name = None


def _fmt(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _dir_size(path):
    total = 0
    for f in Path(path).rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def ensure_model(name, progress=None):
    """回傳模型資料夾路徑；尚未下載時會下載並回報進度。"""
    from faster_whisper.utils import _MODELS, download_model

    local = MODELS_DIR / name
    if (local / ".complete").exists():
        return str(local)
    try:  # 之前已下載到 Hugging Face 快取的就直接用
        cached = download_model(name, local_files_only=True)
        if (Path(cached) / "model.bin").exists():
            return cached
    except Exception:
        pass

    if OFFLINE:
        raise RuntimeError(f"這台電腦還沒有語音模型 {name}。目前是僅本機模式，不會連網下載；"
                           "請改選已經有的模型，或先取消「僅本機模式」下載一次。")
    import huggingface_hub

    repo = _MODELS[name]
    total = 0
    try:
        info = huggingface_hub.HfApi().model_info(repo, files_metadata=True)
        total = sum(s.size or 0 for s in info.siblings
                    if any(fnmatch(s.rfilename, p) for p in MODEL_FILES))
    except Exception:
        pass

    stop = threading.Event()

    def watch():
        while not stop.wait(0.5):
            done = _dir_size(local)
            if not progress:
                continue
            if total:
                frac = min(done / total, 0.99)
                progress(frac, f"下載語音模型 {name}… {frac * 100:.0f}%"
                               f"（{done / 1e6:,.0f} / {total / 1e6:,.0f} MB）")
            else:
                progress(None, f"下載語音模型 {name}… 已下載 {done / 1e6:,.0f} MB")

    if progress:
        progress(0.0, f"下載語音模型 {name}…（只有第一次需要）")
    local.mkdir(parents=True, exist_ok=True)
    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        huggingface_hub.snapshot_download(repo, local_dir=str(local), allow_patterns=MODEL_FILES)
    finally:
        stop.set()
        t.join()
    (local / ".complete").touch()
    return str(local)


def _decode(media_path):
    """用內建 ffmpeg 把任何音檔 / 影片解成 16kHz 單聲道 int16。"""
    import imageio_ffmpeg

    r = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(media_path),
         "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
        capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("無法讀取音訊：" + r.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(r.stdout, dtype=np.int16)


def _split_points(pcm):
    """回傳切點（取樣索引）清單，含頭尾。"""
    n = len(pcm)
    points = [0]
    frame = SR // 2
    while n - points[-1] > CHUNK + SEARCH:
        target = points[-1] + CHUNK
        lo = target - SEARCH
        win = np.abs(pcm[lo:target + SEARCH].astype(np.int32))
        k = len(win) // frame
        energy = win[:k * frame].reshape(k, frame).mean(axis=1)
        points.append(lo + int(energy.argmin()) * frame + frame // 2)
    points.append(n)
    return points


PAD = 0.4                # 語音偵測會在每段人聲前後各多留 0.4 秒


def _speech_parts(audio):
    """人聲區段 [(起, 訖)]（秒），和辨識時剪掉靜音用的是同一套設定。"""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return [(c["start"] / SR, c["end"] / SR) for c in get_speech_timestamps(audio, VadOptions())]


def _fix_start(start, end, parts):
    """校正落在接點的句子。辨識前會剪掉靜音把人聲接在一起，還原時間時，剛好在接點上的句子起點
    常被算到前一段的結尾，中間隔了一分鐘靜音就會早一分鐘。句子本身延伸到下一段，就以下一段的開頭為準。"""
    for (_, stop), (next_start, _) in zip(parts, parts[1:]):
        if stop - PAD - 0.2 <= start <= stop + 0.05 and end > next_start:
            return next_start + PAD
    return start


GAP = 5                  # 同一行裡隔了這麼多秒的安靜，就拆成兩行


def _pieces(start, end, parts):
    """一行逐字稿如果跨過很長的安靜，回傳各段人聲 [(起, 訖)]；不需要拆時回傳空清單。"""
    out = []
    for a, b in parts:
        a, b = max(a, start - PAD), min(b, end + PAD)
        if b - a < 2 * PAD:
            continue
        if out and a - out[-1][1] <= GAP:
            out[-1][1] = b
        else:
            out.append([a, b])
    return out if len(out) > 1 else []


def _lines(seg, audio, parts, opts):
    """一段辨識結果 → [(秒, 文字)]。相隔很久的兩句話偶爾會被併成一行，這時各段分開重新辨識。"""
    start = _fix_start(seg.start, seg.end, parts)
    lines = []
    for a, b in _pieces(start, seg.end, parts):
        again, _ = _model.transcribe(audio[int(a * SR):int(b * SR)], **dict(opts, vad_filter=False))
        text = "".join(s.text for s in again).strip()
        if not text:
            break
        lines.append((max(start, a + PAD), text))
    else:
        if lines:
            return lines
    return [(start, seg.text.strip())]


def transcribe(media_path, out_path, model_name="small", language="zh", progress=None):
    """把音檔 / 影片轉成帶時間戳的逐字稿文字檔。progress(0~1 或 None, 訊息)。"""
    global _model, _model_name
    say = progress or (lambda frac, msg: None)

    if _model is None or _model_name != model_name:
        path = ensure_model(model_name, progress)
        say(0.0, f"載入語音模型 {model_name}…")
        from faster_whisper import WhisperModel
        _model = WhisperModel(path, device="cpu", compute_type="int8")
        _model_name = model_name

    say(0.0, "讀取音訊中…")
    pcm = _decode(media_path)
    total = len(pcm) / SR
    points = _split_points(pcm)

    kwargs = dict(vad_filter=True, beam_size=5)
    lang = None if language == "auto" else language
    convert = None
    started = time.monotonic()
    say(0.0, f"轉逐字稿中… 0%（音訊長度 {_fmt(total)}）")

    with open(out_path, "w", encoding="utf-8") as out:
        for a, b in zip(points, points[1:]):
            audio = pcm[a:b].astype(np.float32) / 32768.0
            opts = dict(kwargs, language=lang)
            if lang == "zh":
                opts["initial_prompt"] = "以下是繁體中文的會議逐字稿。"
            segments, info = _model.transcribe(audio, **opts)
            if lang is None:
                lang = info.language  # 自動偵測：第一段決定後沿用
            if lang == "zh" and convert is None:
                try:
                    from opencc import OpenCC
                    convert = OpenCC("s2tw").convert  # 簡體 → 繁體
                except Exception:
                    convert = lambda s: s
            offset = a / SR
            parts = _speech_parts(audio)
            for seg in segments:
                for at, text in _lines(seg, audio, parts, opts):
                    if text:
                        out.write(f"[{_fmt(offset + at)}] {convert(text) if convert else text}\n")
                out.flush()
                _report(say, offset + seg.end, total, started)
            _report(say, b / SR, total, started)
    return out_path


def _report(say, pos, total, started):
    frac = min(pos / total, 1.0) if total else 1.0
    elapsed = time.monotonic() - started
    eta = f"，預估還要 {_fmt(elapsed / frac - elapsed)}" if frac > 0.02 else ""
    say(frac, f"轉逐字稿中… {frac * 100:.0f}%（{_fmt(pos)} / {_fmt(total)}{eta}）")
