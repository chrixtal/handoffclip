"""Windows 特殊資料夾與安裝資訊（主程式與安裝程式共用）。"""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

import i18n
from edition import EDITION
from places import DIR_NAME, user_dir
from version import APP_NAME, EXE, NAME, OLD_EXES, OLD_NAMES, TAGLINE

EXE_NAME = EXE + ".exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\MeetingRecorder" + EDITION

CSIDL_PROGRAMS, CSIDL_PERSONAL, CSIDL_STARTUP, CSIDL_DESKTOP = 2, 5, 7, 0x10


def special_folder(csidl):
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return Path(buf.value)


def install_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / (DIR_NAME + EDITION)


def data_dir():
    return user_dir()


def names():
    """捷徑可能用過的所有名稱：各語言的名稱與改名前的名稱。"""
    return list(dict.fromkeys(f"{n} {EDITION}".strip() for n in i18n.every(NAME) + OLD_NAMES))


def shortcut_paths():
    return [special_folder(CSIDL_DESKTOP) / f"{APP_NAME}.lnk",
            special_folder(CSIDL_PROGRAMS) / f"{APP_NAME}.lnk"]


def startup_shortcut():
    """開機捷徑。換過語言時，沿用已經存在的那一個，不會變成兩個。"""
    paths = [special_folder(CSIDL_STARTUP) / f"{n}.lnk" for n in names()]
    return next((p for p in paths if p.exists()), paths[0])


def is_ours(lnk):
    """捷徑是不是指向安裝版的本程式。其他語言的名稱可能和別的軟體同名，不能只看檔名就刪。"""
    if not lnk.exists():
        return False
    try:
        import pythoncom
        from win32com.client import Dispatch
        pythoncom.CoInitialize()
        target = Dispatch("WScript.Shell").CreateShortcut(str(lnk)).TargetPath
        return os.path.normcase(target) in {os.path.normcase(str(install_dir() / f"{x}.exe")) for x in [EXE] + OLD_EXES}
    except Exception:
        return False


def all_shortcuts():
    """桌面、開始功能表、開機的所有本程式捷徑（含其他語言與舊名稱）。"""
    return [p for c in (CSIDL_DESKTOP, CSIDL_PROGRAMS, CSIDL_STARTUP) for n in names() if is_ours(p := special_folder(c) / f"{n}.lnk")]


def old_shortcuts():
    """桌面與開始功能表裡，名稱和目前不同的本程式捷徑。"""
    keep = shortcut_paths()
    return [p for p in all_shortcuts() if p not in keep and p.parent in {k.parent for k in keep}]


def renew_startup(exe):
    """更新安裝後，讓原本就有的開機捷徑改用目前的名稱與程式檔。沒有設定過開機自動開啟的就不建立。"""
    old = [p for p in all_shortcuts() if p.parent == special_folder(CSIDL_STARTUP)]
    for p in old:
        p.unlink(missing_ok=True)
    if old:
        make_shortcut(special_folder(CSIDL_STARTUP) / f"{APP_NAME}.lnk", exe, "--minimized")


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
    s.Description = f"{APP_NAME} — {i18n.tr(TAGLINE)}"
    s.Save()
