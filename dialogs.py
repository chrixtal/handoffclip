"""設定標記、交給 AI 前的確認。"""
import tkinter as tk
from tkinter import ttk

import i18n
from i18n import tr
import hotkey

FONT = i18n.FONT


def fit_window(win, w, h, minw, minh, strict=True):
    """版面排好後設定視窗大小（96 DPI 的像素）。文字較長的語言會自動加寬，strict 代表縮小時也不可以切掉按鈕。"""
    s = win.winfo_fpixels("1i") / 96
    win.update_idletasks()
    need = min(win.winfo_reqwidth(), win.winfo_screenwidth())
    win.geometry(f"{max(int(w * s), need)}x{int(h * s)}")
    win.minsize(max(int(minw * s), need if strict else 0), int(minh * s))


class Dialog(tk.Toplevel):
    """小型對話框的共同外框：Esc 取消，結果放在 self.result。"""

    def __init__(self, master, title):
        super().__init__(master)
        self.withdraw()
        self.title(title)
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        self.body = ttk.Frame(self, padding=16)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda e: self.destroy())

    def show(self):
        m = self.master
        self.update_idletasks()
        self.geometry(f"+{max(0, m.winfo_rootx() + 60)}+{max(0, m.winfo_rooty() + 80)}")
        self.deiconify()
        self.grab_set()
        self.focus_set()
        self.master.wait_window(self)
        return self.result


class MarkSettings(Dialog):
    def __init__(self, master, before, after, combo):
        super().__init__(master, tr("標記設定"))
        f = self.body
        self.before, self.after_, self.combo = tk.StringVar(value=f"{before:g}"), tk.StringVar(value=f"{after:g}"), tk.StringVar(value=combo)
        ttk.Label(f, text=tr("錄製中按「標記」時，要記住前後多長的片段：")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        for r, (label, var) in enumerate(((tr("往前（秒）"), self.before), (tr("往後（秒）"), self.after_)), 1):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Spinbox(f, from_=0, to=600, increment=5, textvariable=var, width=8).grid(row=r, column=1, sticky="w")
        ttk.Label(f, text=tr("快速鍵")).grid(row=3, column=0, sticky="w", pady=(10, 3))
        ttk.Entry(f, textvariable=self.combo, width=20).grid(row=3, column=1, sticky="w", pady=(10, 3))
        ttk.Label(f, text=tr("只在錄製期間有效，視窗縮小也能用。例如 Ctrl+Alt+M、Ctrl+Shift+F9。"), foreground="#555").grid(
            row=4, column=0, columnspan=3, sticky="w")
        self.err = ttk.Label(f, text="", foreground="#c62828", wraplength=420)
        self.err.grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        row = ttk.Frame(f)
        row.grid(row=6, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(row, text=tr("確定"), command=self.ok).pack(side="right")
        ttk.Button(row, text=tr("取消"), command=self.destroy).pack(side="right", padx=6)

    def ok(self):
        try:
            before, after = float(self.before.get()), float(self.after_.get())
            if not (0 <= before <= 600 and 0 <= after <= 600) or before + after < 1:
                raise ValueError
        except ValueError:
            self.err.config(text=tr("秒數請填 0～600，前後加起來至少 1 秒。"))
            return
        try:
            label = hotkey.parse(self.combo.get())[2]
        except ValueError as e:
            self.err.config(text=str(e))
            return
        self.result = (before, after, label)
        self.destroy()


class Handoff(Dialog):
    """交給 AI 前說清楚：複製只在這台電腦；貼上並送出後，內容才會離開。"""

    def __init__(self, master, site, chars, sheets):
        super().__init__(master, tr("交給 {site}", site=site))
        f = self.body
        ttk.Label(f, text=tr("將會議內容交給 {site}", site=site), font=(FONT, 12, "bold")).pack(anchor="w")
        text = (tr("① 複製：把提示詞＋逐字稿（{chars:,} 字）放進剪貼簿。只在這台電腦上，沒有傳出去。\n"
                   "② 開啟 {site} 網頁：本程式不會自動貼上，也不會自動送出。\n"
                   "③ 你在網頁貼上並按送出後，內容才會傳到對方的伺服器。", chars=chars, site=site))
        if sheets:
            text += tr("\n\n關鍵畫面 {sheets} 張只會開啟資料夾，要不要拖進網頁由你決定。這些圖沒有遮蔽，請先看過內容。", sheets=sheets)
        ttk.Label(f, text=i18n.flow(text), justify="left", wraplength=520).pack(anchor="w", pady=10)
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Button(row, text=tr("複製並開啟 {site}", site=site), command=lambda: self.done("open")).pack(side="right")
        ttk.Button(row, text=tr("只複製"), command=lambda: self.done("copy")).pack(side="right", padx=6)
        ttk.Button(row, text=tr("取消"), command=self.destroy).pack(side="right")

    def done(self, r):
        self.result = r
        self.destroy()
