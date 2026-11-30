"""會議錄音工具 安裝程式：把程式解壓到使用者資料夾、建立捷徑、登記到「應用程式與功能」。不需要系統管理員權限。"""
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import winreg
import zipfile
from pathlib import Path
from tkinter import messagebox, ttk

import winpaths

from version import VERSION
PAYLOAD = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "payload.zip"


def make_shortcut(lnk, target):
    from win32com.client import Dispatch
    lnk.parent.mkdir(parents=True, exist_ok=True)
    s = Dispatch("WScript.Shell").CreateShortcut(str(lnk))
    s.TargetPath = str(target)
    s.WorkingDirectory = str(target.parent)
    s.Description = winpaths.APP_NAME
    s.Save()


def install(desktop, progress):
    import pythoncom
    pythoncom.CoInitialize()
    target = winpaths.install_dir()
    if target.exists():
        try:
            shutil.rmtree(target)
        except OSError:
            raise RuntimeError(f"無法更新舊版本，請先關閉「{winpaths.APP_NAME}」再重新安裝。")
    target.mkdir(parents=True)
    with zipfile.ZipFile(PAYLOAD) as z:
        items = z.infolist()
        for i, item in enumerate(items):
            z.extract(item, target)
            if i % 20 == 0:
                progress(i / len(items))
    exe = target / winpaths.EXE_NAME
    desktop_lnk, menu_lnk = winpaths.shortcut_paths()
    make_shortcut(menu_lnk, exe)
    if desktop:
        make_shortcut(desktop_lnk, exe)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, winpaths.UNINSTALL_KEY) as k:
        for name, value in (("DisplayName", winpaths.APP_NAME), ("DisplayVersion", VERSION),
                            ("InstallLocation", str(target)), ("DisplayIcon", str(exe)),
                            ("UninstallString", f'"{exe}" --uninstall')):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)
    progress(1.0)
    return exe


class Setup:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.exe = None
        root.title(f"安裝 {winpaths.APP_NAME}")
        root.resizable(False, False)
        f = ttk.Frame(root, padding=20)
        f.pack()
        ttk.Label(f, text=f"{winpaths.APP_NAME} {VERSION}", font=("Microsoft JhengHei UI", 15, "bold")).pack(anchor="w")
        ttk.Label(f, justify="left", text=(
            "錄下會議聲音與麥克風（可選擇錄螢幕），剪輯後轉成逐字稿，\n"
            "再一鍵送到 Claude 或 ChatGPT 製作會議記錄。\n\n"
            f"安裝位置：{winpaths.install_dir()}\n"
            "不需要系統管理員權限。第一次轉逐字稿時會下載語音模型（需要網路）。")).pack(anchor="w", pady=10)
        self.desktop = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="在桌面建立捷徑", variable=self.desktop).pack(anchor="w")
        self.bar = ttk.Progressbar(f, maximum=1.0, length=440)
        self.bar.pack(pady=12)
        self.status = tk.StringVar()
        ttk.Label(f, textvariable=self.status).pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(10, 0))
        self.btn = ttk.Button(row, text="安裝", command=self.start)
        self.btn.pack(side="right")
        ttk.Button(row, text="取消", command=root.destroy).pack(side="right", padx=6)
        root.after(100, self.tick)

    def start(self):
        if self.exe:
            subprocess.Popen([str(self.exe)], cwd=str(self.exe.parent))
            self.root.destroy()
            return
        self.btn.state(["disabled"])
        self.status.set("安裝中…")

        def run():
            try:
                exe = install(self.desktop.get(), lambda frac: self.q.put(("p", frac)))
                self.q.put(("done", exe))
            except Exception as e:
                self.q.put(("err", str(e)))
        threading.Thread(target=run, daemon=True).start()

    def tick(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "p":
                    self.bar["value"] = val
                elif kind == "done":
                    self.exe = val
                    self.status.set("安裝完成。")
                    self.btn.config(text="完成並啟動")
                    self.btn.state(["!disabled"])
                elif kind == "err":
                    self.status.set("安裝失敗")
                    self.btn.state(["!disabled"])
                    messagebox.showerror("安裝失敗", val)
        except queue.Empty:
            pass
        self.root.after(100, self.tick)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--silent":   # 測試 / 自動部署用
        install(True, lambda frac: None)
        sys.exit()
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    Setup(root)
    root.mainloop()
