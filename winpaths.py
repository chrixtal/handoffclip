"""Windows 特殊資料夾與安裝資訊（主程式與安裝程式共用）。"""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

from edition import EDITION

APP_NAME = f"會議錄音工具 {EDITION}".strip()
DIR_NAME = "MeetingRecorder"                 # 設定與模型的資料夾，各版本共用，換版本不用重新設定
EXE_NAME = "MeetingRecorder.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\MeetingRecorder" + EDITION

CSIDL_PROGRAMS, CSIDL_PERSONAL, CSIDL_STARTUP, CSIDL_DESKTOP = 2, 5, 7, 0x10


def special_folder(csidl):
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return Path(buf.value)


def install_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / (DIR_NAME + EDITION)


def data_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / DIR_NAME


def shortcut_paths():
    return [special_folder(CSIDL_DESKTOP) / f"{APP_NAME}.lnk",
            special_folder(CSIDL_PROGRAMS) / f"{APP_NAME}.lnk"]


def startup_shortcut():
    return special_folder(CSIDL_STARTUP) / f"{APP_NAME}.lnk"


def make_shortcut(lnk, target, args="", workdir=None):
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    lnk = Path(lnk)
    lnk.parent.mkdir(parents=True, exist_ok=True)
    s = Dispatch("WScript.Shell").CreateShortcut(str(lnk))
    s.TargetPath = str(target)
    s.Arguments = args
    s.WorkingDirectory = str(workdir or Path(target).parent)
    s.Description = APP_NAME
    s.Save()
