"""擴充掛載點。Community 不含任何擴充，也不需要擴充就能完整建置與使用。

執行環境裡如果有名為 meeting_recorder_ext 的套件就載入它；沒有就什麼都不做。
擴充只能「多加」功能：載入或執行失敗只會記在 errors，不影響錄製、逐字稿與匯出。

擴充可以提供的函式（都是選用）：
    menu(app, menubar)        在「說明」之前加自己的選單
    buttons(app, row)         在會議清單下方加按鈕
    ready(app)                主視窗建立完成
    recorded(app, folder)     一場會議的成品完成（畫面執行緒）
    selftest(app, dir, say)   打包後自我檢查的額外項目
"""
import importlib
import traceback

NAME = "meeting_recorder_ext"
RESERVED = "_projects"          # 錄音資料夾裡保留給擴充存資料的名稱，不列入會議清單
errors = []
_ext = None


def load():
    global _ext
    try:
        _ext = importlib.import_module(NAME)
    except ModuleNotFoundError as e:
        if e.name != NAME:                # 擴充本身在，但它缺了別的東西
            errors.append(traceback.format_exc())
    except Exception:
        errors.append(traceback.format_exc())
    return _ext


def has(hook):
    return callable(getattr(_ext, hook, None))


def call(hook, *args):
    if not has(hook):
        return None
    try:
        return getattr(_ext, hook)(*args)
    except Exception:
        errors.append(traceback.format_exc())
        return None
