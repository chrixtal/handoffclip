"""多語系。程式裡直接寫繁體中文原文，用 tr() 包起來；其他語言放在 locales/<代碼>.json。

    tr("就緒")
    tr("已標記 {time}（第 {n} 個）", time=clock(ms), n=3)

新增一種語言只要多一個 JSON 檔，不用改程式：python tools/translate.py new ko，翻完再跑 python tools/translate.py check。
想先試效果，把檔案放進使用者資料夾的 locales（安裝版是 %LOCALAPPDATA%\\MeetingRecorder\\locales）重開程式即可。

- 找不到翻譯時依序用英文、繁體中文原文，不會出現空白，也不會因為翻譯寫錯而當掉。
- 存進檔案的分類、狀態（例如標記的「問題」）一律存繁體中文原文，只在顯示時翻譯，換語言後舊資料照常可用。
- 語言在程式啟動時決定，切換後要重新開啟程式。
"""
import ctypes
import json
import os

import places

SOURCE = "zh-Hant"                 # 原文的語言
FALLBACK = "en"
ENV = "MEETING_RECORDER_LANG"      # 測試與除錯用，優先於設定
DIRS = [places.RES_DIR / "locales", places.DATA_DIR / "locales"]
_all = {}                          # 代碼 → 完整的語言檔內容


def _read(code):
    if code not in _all:
        data = {"strings": {}}
        for d in DIRS:
            try:
                part = json.loads((d / f"{code}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            strings = {**data["strings"], **{k: v for k, v in part.get("strings", {}).items() if v}}
            data = {**data, **part, "strings": strings}
        _all[code] = data
    return _all[code]


def available():
    """[(代碼, 用該語言寫的名稱)]，原文排第一，其餘依檔案裡的 order。"""
    codes = {f.stem for d in DIRS if d.is_dir() for f in d.glob("*.json")} | {SOURCE}
    return [(c, _read(c).get("name", c)) for c in sorted(codes, key=lambda c: (c != SOURCE, _read(c).get("order", 99), c))]


def windows_locale():
    """Windows 顯示語言，例如 zh-TW、ja-JP。"""
    try:
        buf = ctypes.create_unicode_buffer(85)
        ctypes.windll.kernel32.LCIDToLocaleName(ctypes.windll.kernel32.GetUserDefaultUILanguage(), buf, 85, 0)
        return buf.value
    except Exception:
        return ""


def match(locale):
    """Windows 語言 → 最接近的介面語言。先比完整名稱再比語系，沒有對應的語言用英文。"""
    locale = locale.lower()
    best, size = FALLBACK, 0
    for code, _ in available():
        for w in _read(code).get("windows", []):
            w = w.lower()
            if len(w) > size and (locale == w or locale.startswith(w + "-")):
                best, size = code, len(w)
    return best


def choose():
    """這次要用哪種語言：環境變數 → 設定 → Windows。v1.7.1 以前沒有這個設定，舊使用者維持繁體中文。"""
    codes = {c for c, _ in available()}
    want = os.environ.get(ENV, "")
    if not want:
        try:
            want = json.loads(places.CONFIG_PATH.read_text(encoding="utf-8")).get("ui_lang", SOURCE)
        except (OSError, ValueError, AttributeError):
            want = "auto"
    return want if want in codes else match(windows_locale())


def use(code):
    """切換語言。模組載入時就決定的文字不會跟著變，所以只給程式啟動與測試使用。"""
    global LANG, FONT, WRAP, _chain
    LANG = code
    meta = _read(code)
    FONT = meta.get("font", "Microsoft JhengHei UI")
    WRAP = meta.get("wrap", "char")          # 文字框換行：中日文依字元，英文依單字
    chain = [code] if code.split("-")[0] == SOURCE.split("-")[0] else [code, FALLBACK]
    _chain = [_read(c)["strings"] for c in chain if c != SOURCE]


def add(folder):
    """加入擴充自己的語言檔資料夾。要在擴充載入其他模組之前呼叫。"""
    if folder not in DIRS:
        DIRS.insert(1, folder)
        _all.clear()
        use(LANG)


def tr(text, /, **kw):
    for strings in _chain:
        s = strings.get(text)
        if s:
            try:
                return s.format(**kw) if kw else s
            except (KeyError, IndexError, ValueError):       # 翻譯的欄位寫錯：改用下一個語言
                continue
    return text.format(**kw) if kw else text


def mark(text):
    """標示「這段原文會存進檔案，之後才用 tr() 顯示」，讓 tools/translate.py 收得到。原樣傳回。"""
    return text


def every(text):
    """這段文字在所有語言的寫法。用來認出以其他語言建立的捷徑、資料夾與預設提示詞。"""
    return list(dict.fromkeys([tr(text), text] + [_read(c)["strings"].get(text) or text for c, _ in available()]))


def folder(base, text):
    """base 底下名稱固定的資料夾，例如「輸出」。換過語言也要沿用原本那個，沒有才用目前語言的名稱。"""
    return next((base / n for n in every(text) if (base / n).is_dir()), base / tr(text))


def meta(key, default=None):
    """目前語言檔裡的其他設定，例如 html_fonts。"""
    return _read(LANG).get(key, default)


# ---------------- 逐字稿的語言（和介面語言各自獨立） ----------------
def speech():
    """{代碼: 設定}：name 顯示名稱、language 語音模型的語言代碼、prompt 開頭提示、convert OpenCC 轉換方式。"""
    return {c: _read(c)["speech"] for c, _ in available() if _read(c).get("speech")}


def cells(least, *texts):
    """按鈕寬度（字元數）：至少 least，較長的翻譯自動加寬。中日文一個字算兩格。"""
    return max(least, *(sum(2 if ord(c) > 0x2E80 else 1 for c in t) for t in texts))


def px(least, *texts):
    """清單欄位寬度（96 DPI 的像素）：至少 least，放得下這些文字。"""
    return max(least, 7 * cells(0, *texts) + 14)


def flow(text):
    """會自動換行的長句。Tk 優先在空格斷行，中日文句子裡英數字旁的空格會讓一行還沒滿就換行，所以換成不斷行的空格。"""
    return text.replace(" ", "\u00a0") if WRAP == "char" else text


def apply_fonts(root):
    """讓沒有指定字型的元件也用這個語言的字型，避免日文、簡體中文套到繁體字型的字形。原文維持 Windows 預設。"""
    if LANG == SOURCE:
        return
    from tkinter import font
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont", "TkTooltipFont"):
        try:
            font.nametofont(name, root=root).configure(family=FONT)
        except Exception:
            pass


use(choose())
