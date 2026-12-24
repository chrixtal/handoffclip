"""會議紀錄視窗：依標記整理，逐項補上負責人、期限，再預覽或輸出。"""
import os
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import i18n
from i18n import tr
import markers
import notes
import session
from version import APP_NAME
from dialogs import fit_window
from finalize import clock
from marker_ui import MarkerDialog
from tooltip import tip


class NotesWindow(tk.Toplevel):
    def __init__(self, master, folder):
        super().__init__(master)
        self.folder = Path(folder)
        self.title(tr("會議紀錄 — {folder}", folder=self.folder.name))
        s = self.winfo_fpixels("1i") / 96
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=tr("依標記整理，不經過 AI，也不需要網路。雙擊一項可以改類別、內容、負責人與期限；留白會寫「待確認」。"),
                  foreground="#555", wraplength=int(850 * s)).pack(anchor="w", pady=(0, 6))
        row = ttk.Frame(f)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(row, text=tr("關閉"), command=self.destroy).pack(side="right")
        tip(ttk.Button(row, text=tr("輸出 HTML／Markdown"), command=self.export),
            tr("存到這場會議的「會議紀錄」資料夾。已經輸出過時會另開新資料夾，不蓋掉舊的。")).pack(side="right", padx=6)
        tip(ttk.Button(row, text=tr("預覽"), command=self.preview), tr("用瀏覽器打開這台電腦上的暫存檔，不會上傳。")).pack(side="right")
        ttk.Button(row, text=tr("編輯…"), command=self.edit).pack(side="left")
        self.info = tk.StringVar()
        ttk.Label(row, textvariable=self.info, foreground="#8a4b00").pack(side="left", padx=10)
        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        cols = (("k", tr("類別"), i18n.px(56, *map(tr, markers.KINDS))), ("t", tr("時間"), 72), ("x", tr("內容"), 260), ("o", tr("負責人"), 90), ("d", tr("期限"), 90), ("q", tr("原句"), 240))
        self.tree = ttk.Treeview(box, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        ttk.Style(self).configure("Treeview", rowheight=int(22 * s))
        for c, label, w in cols:
            self.tree.heading(c, text=label)
            self.tree.column(c, width=int(w * s), stretch=c in "xq")
        sb = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.config(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-Button-1>", lambda e: self.edit())
        self.reload()
        fit_window(self, 880, 460, 640, 300, strict=False)

    def reload(self, select=None):
        self.tree.delete(*self.tree.get_children())
        items, blank = notes.collect(self.folder), 0
        for kind, _ in notes.SECTIONS:
            for m in items[kind]:
                need = kind != "重點"
                vals = [m["text"], m["owner"] if need else "—", m["due"] if need else "—"]
                blank += sum(not v for v in vals)
                self.tree.insert("", "end", iid=m["id"], values=(
                    tr(kind), clock(m["at_ms"]), *[v.replace("\n", " ") or markers.TBD for v in vals], m["quote"].replace("\n", " ") or tr("（尚無逐字稿）")))
        n = len(self.tree.get_children())
        self.info.set(tr("{n} 項，還有 {blank} 格待確認", n=n, blank=blank) if n and blank else tr("{n} 項", n=n) if n else tr("這場會議還沒有標記，請到「檢視 / 剪輯」加標記"))
        if select and self.tree.exists(select):
            self.tree.selection_set(select)

    def edit(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(tr("會議紀錄"), tr("請先選一個項目。"), parent=self)
            return
        m = next(x for x in session.load(self.folder)["markers"] if x["id"] == sel[0])
        r = MarkerDialog(self, m, markers.transcript(self.folder)).show()
        if r:
            markers.change(self.folder, m["id"], **r)
            self.reload(m["id"])

    def preview(self):
        f = Path(tempfile.gettempdir()) / f"{APP_NAME}_{tr("預覽")}.html"
        f.write_text(notes.to_html(self.folder), encoding="utf-8")
        os.startfile(f)

    def export(self):
        try:
            out = notes.export(self.folder)
        except OSError as e:
            messagebox.showerror(tr("會議紀錄"), tr("無法輸出：{e}", e=e), parent=self)
            return
        self.info.set(tr("已輸出到「{out}」", out=out.name))
        os.startfile(out)
