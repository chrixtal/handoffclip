"""會議資料夾：命名、建立，以及每場會議的 meeting.json。

meeting.json 存放穩定 ID、錄製時間軸（片段、暫停、缺口）與標記。時間一律是「成品檔案裡的位置」，單位毫秒。
v1.5 以前的會議沒有這個檔案：讀取時只在記憶體裡補出預設值，第一次要寫入（例如加標記）才建立，
不會更動原本的錄音、錄影與逐字稿；刪掉 meeting.json 就回到原狀。
"""
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from i18n import tr

DEFAULT_NAME = tr("會議")
MAX_NAME = 80            # 名稱太長會讓路徑超過 Windows 260 字元限制
META = "meeting.json"
SCHEMA = 1
_lock = threading.RLock()


# ---------------- 命名與建立 ----------------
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


def title_of(folder):
    """資料夾名稱去掉日期時間，當作顯示名稱（改名後會跟著變，所以不可當關聯鍵，關聯請用 id）。"""
    name = Path(folder).name
    return re.sub(r"^\d{4}-\d{2}-\d{2}_\d{4}_", "", name) or name


# ---------------- meeting.json ----------------
def new_id():
    return uuid.uuid4().hex


def write_json(path, data):
    """先寫暫存檔再換上去，寫到一半斷電也不會弄壞原本的檔案。"""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for i in range(5):       # 防毒 / 索引服務偶爾會短暫占用檔案
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 4:
                raise
            time.sleep(0.1)


def _blank(folder):
    return {"schema": SCHEMA, "id": None, "source": "legacy", "state": "done", "duration_ms": None,
            "clips": [], "pauses": [], "gaps": [], "markers": []}


def load(folder):
    """讀取會議資料；沒有 meeting.json（舊版會議）或檔案損壞時回傳預設值，不寫入任何東西。"""
    data = _blank(folder)
    with _lock:
        try:
            data.update(json.loads((Path(folder) / META).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return data


def update(folder, change):
    """讀出 → change(data) → 寫回，整段鎖住。change 直接修改傳入的 dict。回傳更新後的資料。"""
    with _lock:
        path = Path(folder) / META
        data = load(folder)
        if data["id"] is None and path.exists():     # 檔案在但讀不出來：留一份再重建，不直接蓋掉
            path.replace(path.with_name("meeting.damaged.json"))
        data["id"] = data["id"] or new_id()
        change(data)
        write_json(path, data)
        return data


def crop(data, start_ms, end_ms):
    """把會議資料裁成 start～end：標記、暫停、缺口的時間一起平移，範圍外的拿掉。直接修改傳入的 dict。"""
    size = end_ms - start_ms
    data["duration_ms"] = size
    data["trims"] = data.get("trims", []) + [{"start_ms": start_ms, "end_ms": end_ms}]    # 讓之前記下的時間可以換算到剪輯後的位置
    data["pauses"] = [dict(p, at_ms=p["at_ms"] - start_ms) for p in data["pauses"] if start_ms <= p["at_ms"] <= end_ms]
    data["gaps"] = [dict(g, start_ms=max(0, g["start_ms"] - start_ms), end_ms=min(size, (g["end_ms"] or g["start_ms"]) - start_ms))
                    for g in data["gaps"] if g["start_ms"] <= end_ms and (g["end_ms"] or g["start_ms"]) >= start_ms]
    data["clips"] = [dict(c, start_ms=max(0, c["start_ms"] - start_ms),
                          len_ms=min(c["start_ms"] + c["len_ms"], end_ms) - max(c["start_ms"], start_ms))
                     for c in data["clips"] if c.get("len_ms") and c["start_ms"] < end_ms and c["start_ms"] + c["len_ms"] > start_ms]
    data["markers"] = [dict(m, at_ms=m["at_ms"] - start_ms) for m in data["markers"] if start_ms <= m["at_ms"] <= end_ms]


def moved(data, at_ms, seen=0):
    """把第 seen 次剪輯之前記下的時間換算成現在的位置；那一段已經被剪掉時回傳 None。"""
    for t in data.get("trims", [])[seen:]:
        if not t["start_ms"] <= at_ms <= t["end_ms"]:
            return None
        at_ms -= t["start_ms"]
    return at_ms


def ms(sec):
    return int(round(sec * 1000))


def in_use(path):
    """檔案是否還被某個程式開著（例如另一個視窗正在錄）。"""
    try:
        os.rename(path, path)     # 改成同樣的名字：沒有副作用，但檔案被開著時 Windows 會拒絕
        return False
    except OSError:
        return True
