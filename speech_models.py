"""語音模型：有哪些可以選、品質、在這台電腦上大約要多久。不載入辨識套件，主視窗一開始就能用。

每次轉完逐字稿都會記下實際速度，之後的預估就用這台電腦自己的數字。
"""
import json
import os
import platform
import re
from collections import namedtuple
from pathlib import Path
from statistics import median

import places
from i18n import mark, tr

Model = namedtuple("Model", "repo size stars rate note")        # rate：每 1 秒錄音要辨識幾秒
# rate 與 stars 來自 2026-12 在 4 核心筆電（i5-1135G7）的實測：兩段中文合成語音，共 3 分鐘、607 字，一女聲一男聲。
# 錯字率 base 10%、small 5%、medium 3%、large-v3-turbo 5%（兩段差很多：7% 與 2.5%）。rate 只用來推算還沒用過的模型
BUILTIN = {
    "base": Model("Systran/faster-whisper-base", 148, 2, 0.23, mark("最快。錯字較多，適合先看大意")),
    "small": Model("Systran/faster-whisper-small", 486, 3, 0.77, mark("速度和品質平衡，一般會議用這個")),
    "medium": Model("Systran/faster-whisper-medium", 1530, 4, 1.43, mark("錯字最少，適合重要的會議")),
    "large-v3-turbo": Model("mobiuslabsgmbh/faster-whisper-large-v3-turbo", 1620, 3, 1.53, mark("和 medium 一樣久，正確率較不穩定")),
}
CUSTOM = {}                                   # 使用者加入的：名稱 → 模型資料夾或 Hugging Face 名稱
SPEED_PATH = places.DATA_DIR / "speed.json"
KEEP = 5                                      # 每個模型記最近幾次的速度，取中位數，偶爾一次特別慢不影響
REPO = re.compile(r"^[\w.-]+/[\w.-]+$")


def names():
    return [*BUILTIN, *CUSTOM]


def source(name):
    """模型來源：資料夾路徑或 Hugging Face 名稱。"""
    return BUILTIN[name].repo if name in BUILTIN else CUSTOM.get(name, name)


def is_folder(src):
    return not REPO.match(src)


def folder_name(name):
    """下載後放在 models 底下的哪個資料夾。"""
    return name if name in BUILTIN else source(name).replace("/", "--")


# ---------------- 預估時間 ----------------
def _cpu():
    """隨身版會換電腦，速度要分開記。只記處理器型號，不記電腦名稱。"""
    return f"{platform.processor()} x{os.cpu_count()}"


def _load():
    try:
        data = json.loads(SPEED_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    try:
        SPEED_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass                                  # 記不下來只影響預估，不可以讓轉好的逐字稿失敗


def learn(name, audio, spent):
    """記下這次的實際速度。太短的錄音誤差大，不採用。"""
    if audio < 60 or spent <= 0:
        return
    data = _load()
    mine = data.setdefault(_cpu(), {})
    mine[name] = [*mine.get(name, []), round(spent / audio, 4)][-KEEP:]
    _save(data)


def forget(name):
    data = _load()
    for mine in data.values():
        mine.pop(name, None)
    _save(data)


def rate(name):
    """(每秒錄音要幾秒, 是不是這台電腦實際用過)。沒用過的依其他模型的實際速度推算；自訂模型沒用過就無法推算。"""
    mine = {k: median(v) for k, v in _load().get(_cpu(), {}).items() if v}
    if name in mine:
        return mine[name], True
    if name not in BUILTIN:
        return None, False
    scale = [v / BUILTIN[k].rate for k, v in mine.items() if k in BUILTIN]
    return BUILTIN[name].rate * (median(scale) if scale else 1.0), False


def estimate(name, seconds):
    """這個模型轉 seconds 秒的錄音大約多久，例如「約 12 分鐘」。"""
    r, _ = rate(name)
    if r is None:
        return tr("用過一次才知道")
    minutes = round(r * seconds / 60)
    if minutes < 1:
        return tr("不到 1 分鐘")
    if minutes < 60:
        return tr("約 {m} 分鐘", m=minutes)
    return tr("約 {h} 小時 {m} 分", h=minutes // 60, m=minutes % 60)


# ---------------- 加入自己的模型 ----------------
def _check_files(files):
    """faster-whisper 用的是 CTranslate2 格式，缺檔時先說清楚，不要等到轉逐字稿才失敗。"""
    need = [n for n in ("model.bin", "config.json", "tokenizer.json") if n not in files]
    if not any(f.startswith("vocabulary.") for f in files):
        need.append("vocabulary.txt")
    if "model.bin" in need and any(f.endswith((".safetensors", ".pt")) or f == "pytorch_model.bin" for f in files):
        raise ValueError(tr("這是原始格式的 Whisper 模型，不能直接使用。請找名稱裡有 faster-whisper 或 CT2 的版本。"))
    if need:
        raise ValueError(tr("這不是 faster-whisper 格式的模型，缺少：{files}", files=tr("、").join(need)))


def check(text, offline=False):
    """確認使用者輸入的模型可以用，回傳 (名稱, 來源)。不能用就丟出 ValueError，內容可以直接給使用者看。"""
    text = text.strip().strip('"')
    text = re.sub(r"^https?://huggingface\.co/([^/]+/[^/?#]+).*$", r"\1", text)
    if not text:
        raise ValueError(tr("請輸入模型名稱，或選擇模型資料夾。"))
    if Path(text).is_dir():
        _check_files({f.name for f in Path(text).iterdir()})
        src = str(Path(text).resolve())
    elif REPO.match(text):
        if offline:
            raise ValueError(tr("目前是僅本機模式，不會連網查詢。請改選電腦裡的模型資料夾，或先取消「僅本機模式」。"))
        import huggingface_hub
        from huggingface_hub.errors import RepositoryNotFoundError
        try:
            info = huggingface_hub.HfApi().model_info(text, timeout=20)
        except RepositoryNotFoundError:
            raise ValueError(tr("Hugging Face 上找不到「{name}」，或是需要登入才能下載。", name=text)) from None
        except Exception as e:
            raise ValueError(tr("連不上 Hugging Face：{e}", e=str(e)[:200])) from None
        _check_files({s.rfilename for s in info.siblings})
        src = info.id
    else:
        raise ValueError(tr("找不到這個資料夾。Hugging Face 的模型名稱格式是「作者/模型」。"))
    if src in [source(n) for n in names()]:
        raise ValueError(tr("這個模型已經在清單裡了。"))
    base = re.sub(r"^faster-whisper-", "", Path(src).name) or "model"
    name, i = base, 2
    while name in names():
        name, i = f"{base}-{i}", i + 1
    return name, src
