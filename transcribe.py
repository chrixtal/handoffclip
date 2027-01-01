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

import i18n
import numpy as np

import speech_models
from i18n import tr

SR = 16000
CHUNK = 5 * 60 * SR      # 每段約 5 分鐘
SEARCH = 10 * SR         # 在切點前後 10 秒內找最安靜處
MODELS_DIR = Path(__file__).resolve().parent / "models"
MODEL_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]

OFFLINE = False          # 僅本機模式：沒有模型時不下載，直接說明

_model = None
_model_key = None         # (名稱, 來源)。只比名稱的話，移除後再加入同名的模型會沿用舊的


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


def _cached(repo):
    """之前已下載到 Hugging Face 快取的模型資料夾。"""
    try:
        import huggingface_hub
        hit = huggingface_hub.try_to_load_from_cache(repo, "model.bin")
        if not isinstance(hit, str):
            return None
        folder = Path(hit).parent              # 上次可能只下載到一半，檔案齊全才算數
        return folder if all((folder / n).exists() for n in ("model.bin", "config.json", "tokenizer.json")) else None
    except Exception:
        return None


def find_model(name):
    """已經在這台電腦上、可以直接用的模型資料夾；沒有就回傳 None。"""
    src = speech_models.source(name)
    if speech_models.is_folder(src):
        return Path(src) if (Path(src) / "model.bin").exists() else None
    local = MODELS_DIR / speech_models.folder_name(name)
    return local if (local / ".complete").exists() else _cached(src)


def ensure_model(name, progress=None):
    """回傳模型資料夾路徑；尚未下載時會下載並回報進度。"""
    found = find_model(name)
    if found:
        return str(found)
    repo, local = speech_models.source(name), MODELS_DIR / speech_models.folder_name(name)
    if speech_models.is_folder(repo):
        raise RuntimeError(tr("找不到模型「{name}」的資料夾：{path}\n請確認資料夾還在，或改選其他模型。", name=name, path=repo))
    if OFFLINE:
        raise RuntimeError(tr("這台電腦還沒有語音模型 {name}。目前是僅本機模式，不會連網下載；請改選已經有的模型，或先取消「僅本機模式」下載一次。", name=name))
    import huggingface_hub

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
                progress(frac, tr("下載語音模型 {name}… {frac:.0f}%（{done:,.0f} / {total:,.0f} MB）", name=name, frac=frac * 100, done=done / 1e6, total=total / 1e6))
            else:
                progress(None, tr("下載語音模型 {name}… 已下載 {done:,.0f} MB", name=name, done=done / 1e6))

    if progress:
        progress(0.0, tr("下載語音模型 {name}…（只有第一次需要）", name=name))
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
        raise RuntimeError(tr("無法讀取音訊：") + r.stderr.decode("utf-8", "replace")[-300:])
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


def _converter(name):
    """中文辨識結果可能繁簡混雜，統一轉成選定的字體。name 是 OpenCC 的設定名稱，空白代表不轉。"""
    if not name:
        return None
    try:
        from opencc import OpenCC
        return OpenCC(name).convert
    except Exception:
        return None


def _fit_features(model):
    """自己加入的模型常常沒附 preprocessor_config.json，會用預設的 80 個頻帶；large-v3 系列要 128 個，不改會直接失敗。"""
    bands = model.model.n_mels
    if model.feature_extractor.mel_filters.shape[0] != bands:
        from faster_whisper.feature_extractor import FeatureExtractor
        model.feature_extractor = FeatureExtractor(feature_size=bands)
    return model


def transcribe(media_path, out_path, model_name="small", language="zh-Hant", progress=None, clock=time.monotonic):
    """把音檔 / 影片轉成帶時間戳的逐字稿文字檔。language 是語言檔代碼或 "auto"。progress(0~1 或 None, 訊息)。
    完成後記下這次的速度，供下次預估時間。clock 用來計時，中途會被暫停時由呼叫端換成不含暫停的時鐘。"""
    global _model, _model_key
    say = progress or (lambda frac, msg: None)

    key = (model_name, speech_models.source(model_name))
    if _model is None or _model_key != key:
        path = ensure_model(model_name, progress)
        say(0.0, tr("載入語音模型 {model_name}…", model_name=model_name))
        from faster_whisper import WhisperModel
        _model = _fit_features(WhisperModel(path, device="cpu", compute_type="int8"))
        _model_key = key

    say(0.0, tr("讀取音訊中…"))
    pcm = _decode(media_path)
    total = len(pcm) / SR
    points = _split_points(pcm)

    kwargs = dict(vad_filter=True, beam_size=5)
    options = i18n.speech()
    pick = options.get(language)
    lang = pick["language"] if pick else None if language == "auto" else language
    convert = _converter(pick.get("convert")) if pick else None
    started = clock()
    say(0.0, tr("轉逐字稿中… 0%（音訊長度 {time}）", time=_fmt(total)))

    with open(out_path, "w", encoding="utf-8") as out:
        for a, b in zip(points, points[1:]):
            audio = pcm[a:b].astype(np.float32) / 32768.0
            opts = dict(kwargs, language=lang)
            if pick and pick.get("prompt"):
                opts["initial_prompt"] = pick["prompt"]
            segments, info = _model.transcribe(audio, **opts)
            if lang is None:
                lang = info.language  # 自動偵測：第一段決定後沿用。同一種語言有兩種字體（繁簡）時，以介面語言為準
                pick = next((options[c] for c in [i18n.LANG, i18n.SOURCE, *options] if c in options and options[c]["language"] == lang), None)
                convert = _converter(pick.get("convert")) if pick else None
            offset = a / SR
            parts = _speech_parts(audio)
            for seg in segments:
                for at, text in _lines(seg, audio, parts, opts):
                    if text:
                        out.write(f"[{_fmt(offset + at)}] {convert(text) if convert else text}\n")
                out.flush()
                _report(say, offset + seg.end, total, clock() - started)
            _report(say, b / SR, total, clock() - started)
    speech_models.learn(model_name, total, clock() - started)
    return out_path


def _report(say, pos, total, elapsed):
    frac = min(pos / total, 1.0) if total else 1.0
    eta = tr("，預估還要 {time}", time=_fmt(elapsed / frac - elapsed)) if frac > 0.02 else ""
    say(frac, tr("轉逐字稿中… {frac:.0f}%（{time} / {time2}{eta}）", frac=frac * 100, time=_fmt(pos), time2=_fmt(total), eta=eta))
