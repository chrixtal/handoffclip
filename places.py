"""程式與使用者資料放在哪裡。只用標準函式庫，也不建立任何資料夾，讓其他模組（例如介面語言）一開始就能讀設定。"""
import os
import sys
from pathlib import Path

DIR_NAME = "MeetingRecorder"                 # 設定與模型的資料夾，各版本共用，換版本不用重新設定
APP_DIR = Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))            # 圖示、語言檔等跟著程式走的檔案
FROZEN = getattr(sys, "frozen", False)
EXE_DIR = Path(sys.executable).resolve().parent
# 隨身版：exe 旁邊有 portable.txt。設定、模型、錄音全部放在程式資料夾（隨身碟）裡，不寫入電腦
PORTABLE = FROZEN and (EXE_DIR / "portable.txt").exists()


def user_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / DIR_NAME


DATA_DIR = EXE_DIR / "data" if PORTABLE else user_dir() if FROZEN else APP_DIR
CONFIG_PATH = DATA_DIR / "config.json"
