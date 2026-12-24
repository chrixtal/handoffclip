"""錄製中的提示視窗與相關的 Windows 小工具。"""
import ctypes
import tkinter as tk
from ctypes import wintypes
from tkinter import ttk

import i18n
from i18n import tr

user32 = ctypes.windll.user32
FONT = i18n.FONT


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class _Flash(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]


def user_idle():
    """使用者多久沒有動鍵盤滑鼠（秒）。"""
    info = _LastInput(ctypes.sizeof(_LastInput))
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


def _hwnd(win):
    return user32.GetParent(win.winfo_id()) or win.winfo_id()


def flash(win):
    """讓工作列圖示閃爍，直到使用者切回來（視窗縮小時也看得到）。"""
    try:
        f = _Flash(ctypes.sizeof(_Flash), _hwnd(win), 3 | 12, 0, 0)
        user32.FlashWindowEx(ctypes.byref(f))
    except Exception:
        pass


def hide_from_capture(win):
    """這個視窗不會被錄進螢幕錄影（Windows 10 2004 以上；較舊的系統沒有作用）。"""
    try:
        win.update_idletasks()
        user32.SetWindowDisplayAffinity(_hwnd(win), 0x11)
    except Exception:
        pass


class SilencePrompt(tk.Toplevel):
    """錄了很久都沒聲音時的提示。不搶焦點、不會被錄進影片，不影響正在示範的操作。"""

    def __init__(self, master, minutes, on_keep, on_stop):
        super().__init__(master)
        self.title(tr("還要繼續錄嗎？"))
        self.attributes("-topmost", True)
        self.resizable(False, False)
        f = ttk.Frame(self, padding=14)
        f.pack()
        ttk.Label(f, text=tr("已經 {minutes} 分鐘沒有聲音，仍在錄製中。", minutes=minutes), font=(FONT, 11, "bold")).pack(anchor="w")
        self.msg = ttk.Label(f, text="")
        self.msg.pack(anchor="w", pady=(4, 10))
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Button(row, text=tr("繼續錄製"), command=on_keep).pack(side="right")
        ttk.Button(row, text=tr("停止並存檔"), command=on_stop).pack(side="right", padx=6)
        self.protocol("WM_DELETE_WINDOW", on_keep)
        self.update_idletasks()
        x = self.winfo_screenwidth() - self.winfo_reqwidth() - 24
        y = self.winfo_screenheight() - self.winfo_reqheight() - 90
        self.geometry(f"+{x}+{y}")
        hide_from_capture(self)

    def countdown(self, seconds):
        if seconds is None:
            self.msg.config(text=tr("偵測到你正在使用電腦，不會自動停止。"))
        else:
            self.msg.config(text=tr("沒有回應的話，約 {max} 分鐘後自動停止並存檔。", max=max(1, round(seconds / 60))))


class Toast(tk.Toplevel):
    """右下角短暫的小提示：不搶焦點、不會被錄進影片。"""

    def __init__(self, master, text, ms=1600):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        tk.Label(self, text=text, bg="#263238", fg="white", font=(FONT, 11), padx=16, pady=10).pack()
        self.update_idletasks()
        self.geometry(f"+{self.winfo_screenwidth() - self.winfo_reqwidth() - 24}+{self.winfo_screenheight() - self.winfo_reqheight() - 90}")
        hide_from_capture(self)
        self.after(ms, self.destroy)
