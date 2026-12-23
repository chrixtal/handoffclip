"""會議資料夾：命名規則與建立。

顯示名稱只在「開錄當下」決定一次，之後一律以資料夾為準，不再回頭讀輸入欄位。
"""
import re
from datetime import datetime
from pathlib import Path

DEFAULT_NAME = "會議"
MAX_NAME = 80            # 名稱太長會讓路徑超過 Windows 260 字元限制


def clean_name(text):
    """把使用者輸入整理成可當資料夾名稱的文字；沒有內容時回傳空字串。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", (text or "").strip())
    return name[:MAX_NAME].strip().rstrip(". ")   # Windows 會默默拿掉結尾的點和空白，先處理掉才不會對不上


def create_folder(parent, name, when=None):
    """建立「日期_時間_名稱」資料夾。同一分鐘同名時加上 _2、_3…，絕不沿用既有資料夾（否則會覆寫前一場錄音）。"""
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    base = f"{when or datetime.now():%Y-%m-%d_%H%M}_{clean_name(name) or DEFAULT_NAME}"
    n = 1
    while True:
        folder = parent / (base if n == 1 else f"{base}_{n}")
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            n += 1
