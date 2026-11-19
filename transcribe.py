"""本機語音轉文字 (faster-whisper)。音檔不會離開這台電腦。

長錄音會切成約 5 分鐘一段逐段辨識（切點選在附近最安靜的地方），
避免一次把整場會議載進記憶體而發生「Unable to allocate ... GiB」。
"""
import os
import subprocess
import threading
import time
from fnmatch import fnmatch
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # 用一般 HTTP 下載，才能看得到進度

import numpy as np

SR = 16000
CHUNK = 5 * 60 * SR      # 每段約 5 分鐘
SEARCH = 10 * SR         # 在切點前後 10 秒內找最安靜處
MODELS_DIR = Path(__file__).resolve().parent / "models"
MODEL_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]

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
            for seg in segments:
                text = seg.text.strip()
                if not text:
                    continue
                if convert:
                    text = convert(text)
                out.write(f"[{_fmt(offset + seg.start)}] {text}\n")
                out.flush()
                _report(say, offset + seg.end, total, started)
            _report(say, b / SR, total, started)
    return out_path


def _report(say, pos, total, started):
    frac = min(pos / total, 1.0) if total else 1.0
    elapsed = time.monotonic() - started
    eta = f"，預估還要 {_fmt(elapsed / frac - elapsed)}" if frac > 0.02 else ""
    say(frac, f"轉逐字稿中… {frac * 100:.0f}%（{_fmt(pos)} / {_fmt(total)}{eta}）")
