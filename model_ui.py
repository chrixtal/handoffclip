"""選擇語音模型：品質、預估時間、有沒有下載過，以及加入自己的模型。"""
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import i18n
import speech_models
import transcribe
from dialogs import Dialog
from i18n import tr


def size_text(mb):
    return f"{mb / 1000:.1f} GB" if mb >= 1000 else f"{mb} MB"


class ModelPicker(Dialog):
    """結果是選到的模型名稱。seconds 是這場錄音的長度；沒有指定會議時，以 1 小時估算並設為預設模型。"""

    def __init__(self, master, current, meeting=None, seconds=None, changed=lambda: None):
        super().__init__(master, tr("選擇語音模型"))
        self.seconds, self.changed, f = seconds or 3600, changed, self.body
        s = self.winfo_fpixels("1i") / 96
        if meeting:
            sec = int(self.seconds)
            head = tr("「{meeting}」長 {time}，要用哪個模型？", meeting=meeting, time=f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}")
        else:
            head = tr("之後的會議要用哪個模型？預估時間以 1 小時的錄音計算。")
        ttk.Label(f, text=i18n.flow(head), wraplength=int(620 * s)).pack(anchor="w", pady=(0, 8))
        cols = [("name", tr("模型"), 110), ("stars", tr("品質"), 80), ("time", tr("預估時間"), 110), ("state", tr("狀態"), 120), ("note", tr("特點"), 260)]
        self.table = t = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        ttk.Style(self).configure("Treeview", rowheight=int(22 * s))
        for key, text, width in cols:
            t.heading(key, text=text, anchor="w")
            t.column(key, width=int(i18n.px(width, text) * s), anchor="w", stretch=key == "note")
        t.pack(fill="both", expand=True)
        t.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())
        t.bind("<Double-Button-1>", lambda e: t.identify_row(e.y) and self.ok())
        self.hint = ttk.Label(f, foreground="#666", wraplength=int(620 * s))
        self.hint.pack(anchor="w", pady=(8, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text=tr("加入模型…"), command=self.add).pack(side="left")
        self.drop = ttk.Button(row, text=tr("移除"), command=self.remove)
        self.drop.pack(side="left", padx=6)
        ttk.Button(row, text=tr("開始轉逐字稿") if meeting else tr("使用這個模型"), command=self.ok).pack(side="right")
        ttk.Button(row, text=tr("取消"), command=self.destroy).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())
        self.fill(current)

    def fill(self, select):
        t = self.table
        t.delete(*t.get_children())
        guess = False
        for name in speech_models.names():
            m = speech_models.BUILTIN.get(name)
            have = transcribe.find_model(name)
            folder = speech_models.is_folder(speech_models.source(name))
            state = tr("可以使用") if have else tr("找不到資料夾") if folder else tr("要下載 {size}", size=size_text(m.size)) if m else tr("第一次會下載")
            r, known = speech_models.rate(name)
            guess = guess or (r is not None and not known)
            time = speech_models.estimate(name, self.seconds) + (" *" if r is not None and not known else "")
            t.insert("", "end", iid=name, values=(name, "★" * m.stars if m else "—", time, state, tr(m.note) if m else tr("自己加入的模型")))
        for key in t["columns"]:                    # 依內容加寬，較長的語言才不會被切掉
            t.column(key, width=max(t.column(key, "width"), int(i18n.px(0, *(t.set(i, key) for i in t.get_children())) * self.winfo_fpixels("1i") / 96)))
        t.config(height=min(10, len(t.get_children())))
        hint = tr("* 推估值。在這台電腦用過一次之後，會改用實際速度計算。") if guess else tr("預估時間依這台電腦最近的實際速度計算。")
        self.hint.config(text=i18n.flow(hint + "\n" + tr("品質是用中文測試錄音比較錯字的結果，實際會因口音與收音而不同。")))
        t.selection_set(select if select in speech_models.names() else "small")
        t.focus(t.selection()[0])
        t.focus_set()
        self.update_buttons()

    def picked(self):
        return next(iter(self.table.selection()), None)

    def update_buttons(self):
        self.drop.state(["!disabled"] if self.picked() in speech_models.CUSTOM else ["disabled"])

    def add(self):
        name = AddModel(self).show()
        if self.winfo_exists():
            self.grab_set()
            if name:
                self.changed()
                self.fill(name)

    def remove(self):
        name = self.picked()
        if name in speech_models.CUSTOM and messagebox.askyesno(tr("移除"), tr("要從清單移除「{name}」嗎？模型檔案會留在電腦裡，不會刪除。", name=name), parent=self):
            del speech_models.CUSTOM[name]
            speech_models.forget(name)
            self.changed()
            self.fill("small")

    def ok(self):
        self.result = self.picked()
        if self.result:
            self.destroy()


class AddModel(Dialog):
    """輸入 Hugging Face 名稱或選資料夾，確認格式正確才加入清單。結果是新的模型名稱。"""

    def __init__(self, master):
        super().__init__(master, tr("加入模型"))
        f, self.q, self.timer = self.body, queue.Queue(), None
        wide = int(460 * self.winfo_fpixels("1i") / 96)
        ttk.Label(f, text=i18n.flow(tr("可以加入 faster-whisper（CTranslate2）格式的模型。輸入 Hugging Face 上的名稱，或選擇電腦裡的模型資料夾。")),
                  wraplength=wide).pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(8, 2))
        self.text = tk.StringVar()
        self.entry = ttk.Entry(row, textvariable=self.text, width=46)
        self.entry.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text=tr("選資料夾…"), command=self.browse).pack(side="left", padx=(6, 0))
        ttk.Label(f, text=tr("例如 {name}", name="Systran/faster-whisper-large-v3"), foreground="#666").pack(anchor="w")
        ttk.Label(f, text=i18n.flow(tr("只加入來源可信的模型。名稱會送到 Hugging Face 查詢，錄音不會上傳。")), foreground="#666", wraplength=wide).pack(anchor="w", pady=(4, 0))
        self.msg = ttk.Label(f, foreground="#c62828", wraplength=wide)
        self.msg.pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(8, 0))
        self.btn = ttk.Button(row, text=tr("加入"), command=self.ok)
        self.btn.pack(side="right")
        ttk.Button(row, text=tr("取消"), command=self.destroy).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())
        self.entry.focus_set()

    def browse(self):
        d = filedialog.askdirectory(parent=self, title=tr("選擇模型資料夾"))
        if d:
            self.text.set(d)

    def ok(self):
        if self.btn.instate(["disabled"]):
            return
        self.btn.state(["disabled"])
        self.msg.config(text=tr("檢查中…"), foreground="#666")
        text, offline = self.text.get(), transcribe.OFFLINE

        def work():                                # 查詢要連網，不可以卡住視窗
            try:
                self.q.put(speech_models.check(text, offline))
            except ValueError as e:
                self.q.put(str(e))
            except Exception as e:
                self.q.put(tr("無法加入：{e}", e=e))
        threading.Thread(target=work, daemon=True).start()
        self.timer = self.after(100, self.poll)

    def poll(self):
        try:
            got = self.q.get_nowait()
        except queue.Empty:
            self.timer = self.after(100, self.poll)
            return
        self.btn.state(["!disabled"])
        if isinstance(got, str):
            self.msg.config(text=i18n.flow(got), foreground="#c62828")
            return
        name, src = got
        speech_models.CUSTOM[name] = src
        self.result = name
        self.destroy()

    def destroy(self):
        if self.timer:                             # 查詢途中關掉視窗，就不再等結果
            self.after_cancel(self.timer)
        super().destroy()
