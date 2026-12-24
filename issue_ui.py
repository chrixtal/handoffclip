"""問題單編輯視窗：左邊選圖、遮蔽，右邊填內容，輸出 HTML／Markdown。逐字稿還沒轉好也能用。"""
import base64
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import i18n
from i18n import tr
import editor
import export_doc as doc
import issue
import markers
import session
from tooltip import tip

FONT = i18n.FONT
VIEW_W, VIEW_H = 560, 340
CLIPS = {issue.CLIP_VIDEO: tr("附影片"), issue.CLIP_AUDIO: tr("只附聲音"), issue.CLIP_NONE: tr("不附")}


class IssueWindow(tk.Toplevel):
    def __init__(self, master, folder, data):
        super().__init__(master)
        self.folder, self.data = Path(folder), data
        self.fresh = "updated" not in data       # 還沒存過的新單
        self.title(tr("問題單 — {folder}", folder=self.folder.name))
        self.s = self.winfo_fpixels("1i") / 96
        files = editor.media_files(self.folder)
        self.video = next((f for f in files if f.suffix.lower() in editor.VIDEO_EXT), None)
        src = self.video or (files[0] if files else None)
        self.length = session.ms(editor.probe_duration(src)) if src else 0
        self.lo, self.hi, self.cut = markers.span(data, self.length)
        self.q = queue.Queue()
        self.img = self.photo = self.drag = None
        self.req, self.job, self.busy, self.closed = 0, None, False, False
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        self._left(body).grid(row=0, column=0, sticky="nw", padx=(0, 14))
        self._right(body).grid(row=0, column=1, sticky="nsew")
        row = ttk.Frame(self, padding=(12, 0, 12, 12))
        row.pack(fill="x")
        self.export_btn = tip(ttk.Button(row, text=tr("輸出問題單"), command=self.export),
                              tr("產生 HTML、Markdown 和 zip，放在這場會議的「問題單」資料夾。\n每次輸出都是新的資料夾，不會蓋掉之前的版本。"))
        self.export_btn.pack(side="right")
        ttk.Button(row, text=tr("關閉"), command=self.close).pack(side="right", padx=6)
        tip(ttk.Button(row, text=tr("儲存草稿"), command=self.save), tr("先存起來，之後從同一個標記再開就會接著編輯。")).pack(side="right")
        self.status = tk.StringVar()
        ttk.Label(row, textvariable=self.status, foreground="#555", wraplength=int(520 * self.s)).pack(side="left", fill="x", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.saved = self.collect()
        self.show_clip()
        if self.video:
            self.fetch()
        self.after(80, self.tick)

    # ---------- 版面 ----------
    def _left(self, parent):
        f = ttk.Frame(parent)
        self.w, self.h = int(VIEW_W * self.s), int(VIEW_H * self.s)
        self.canvas = tk.Canvas(f, width=self.w, height=self.h, bg="#263238", highlightthickness=0, cursor="crosshair")
        self.canvas.pack()
        self.use_image = tk.BooleanVar(value=self.data["use_image"] and self.video is not None)
        if self.video:
            tip(self.canvas, tr("在圖上拖曳框出要遮住的地方（人名、客戶名稱、帳號…）。\n輸出時會直接塗黑，收件人無法還原。"))
            for seq, fn in (("<Button-1>", self._press), ("<B1-Motion>", self._move), ("<ButtonRelease-1>", self._release)):
                self.canvas.bind(seq, fn)
            row = ttk.Frame(f)
            row.pack(fill="x", pady=4)
            for label, d in ((tr("−1秒"), -1000), ("−0.2", -200)):
                ttk.Button(row, text=label, width=5, command=lambda d=d: self.move_to(self.data["image_ms"] + d)).pack(side="left", padx=1)
            self.scale = ttk.Scale(row, from_=self.lo, to=max(self.hi - 100, self.lo + 1), command=lambda v: self.move_to(float(v), False))
            self.scale.pack(side="left", fill="x", expand=True, padx=4)
            for label, d in (("+0.2", 200), (tr("+1秒"), 1000)):
                ttk.Button(row, text=label, width=5, command=lambda d=d: self.move_to(self.data["image_ms"] + d)).pack(side="left", padx=1)
            row = ttk.Frame(f)
            row.pack(fill="x")
            ttk.Checkbutton(row, text=tr("附上這張圖"), variable=self.use_image).pack(side="left")
            self.time_var = tk.StringVar()
            ttk.Label(row, textvariable=self.time_var, foreground="#555").pack(side="left", padx=8)
            ttk.Button(row, text=tr("全部取消遮蔽"), command=self.clear).pack(side="right")
            ttk.Button(row, text=tr("取消上一塊"), command=self.undo).pack(side="right", padx=4)
        else:
            self.canvas.create_text(self.w / 2, self.h / 2, text=tr("這場只有錄音，沒有畫面可以附上"), fill="white", font=(FONT, 11))
        box = ttk.LabelFrame(f, text=tr("節錄片段"), padding=6)
        box.pack(fill="x", pady=(8, 0))
        self.clip = tk.StringVar(value=issue.clip_mode(self.data, self.video is not None))
        row = ttk.Frame(box)
        row.pack(fill="x")
        for mode, label in CLIPS.items():
            b = ttk.Radiobutton(row, text=label, value=mode, variable=self.clip, command=self.pick_clip)
            b.pack(side="left", padx=(0, 10))
            if mode == issue.CLIP_VIDEO and not self.video:
                b.state(["disabled"])
        self.before, self.after_ = tk.StringVar(value=f"{self.data['before_ms'] / 1000:g}"), tk.StringVar(value=f"{self.data['after_ms'] / 1000:g}")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(4, 0))
        for label, var in ((tr("標記前"), self.before), (tr("秒，標記後"), self.after_)):
            ttk.Label(row, text=label).pack(side="left")
            e = ttk.Spinbox(row, from_=0, to=600, increment=5, textvariable=var, width=5, command=self.show_clip)
            e.pack(side="left", padx=4)
            e.bind("<FocusOut>", lambda _: self.show_clip())
        ttk.Label(row, text=tr("秒")).pack(side="left")
        self.clip_note = tk.StringVar()
        ttk.Label(box, textvariable=self.clip_note, foreground="#8a4b00", wraplength=self.w - 20).pack(anchor="w", pady=(4, 0))
        return f

    def _right(self, parent):
        f = ttk.Frame(parent)
        f.columnconfigure(1, weight=1)
        self.boxes = {}
        rows = [("title", tr("標題"), 1), ("env", tr("環境與版本"), 2), ("steps", tr("重現步驟\n（一行一步）"), 5), ("expected", tr("預期結果"), 2),
                ("actual", tr("實際結果"), 3), ("quote", tr("現場原話"), 3), ("owner", tr("負責人"), 1), ("due", tr("期限"), 1), ("next", tr("後續處理"), 2)]
        for r, (k, label, h) in enumerate(rows):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="nw", padx=(0, 8), pady=3)
            t = tk.Text(f, width=46, height=h, font=(FONT, 10), wrap=i18n.WRAP, undo=True)
            t.insert("1.0", self.data[k])
            t.grid(row=r, column=1, sticky="nsew", pady=3)
            t.bind("<Tab>", lambda e: (e.widget.tk_focusNext().focus(), "break")[1])
            if h == 1:
                t.bind("<Return>", lambda e: "break")
            else:
                f.rowconfigure(r, weight=h)
            self.boxes[k] = t
        lines = markers.lines_between(markers.transcript(self.folder), self.lo, self.hi)
        self.lines = lines
        b = tip(ttk.Button(f, text=tr("重新帶入這段逐字稿"), command=self.fill_quote), tr("把片段範圍內的逐字稿放進「現場原話」，會取代目前的內容。"))
        b.grid(row=len(rows), column=1, sticky="w")
        if not lines:
            b.state(["disabled"])
            why = tr("這段範圍沒有逐字稿內容，可自行輸入") if markers.transcript(self.folder) else tr("這場還沒轉逐字稿，「現場原話」可自行輸入")
            ttk.Label(f, text=why, foreground="#666").grid(row=len(rows), column=1, sticky="e")
        elif self.fresh and not self.data["quote"].strip():      # 第一次開這張單：先帶入，使用者再刪掉不要的部分
            self.fill_quote()
        ttk.Label(f, text=tr("留白的欄位在輸出時會寫「待確認」。來源只寫會議名稱與時間，不含電腦路徑。"), foreground="#666",
                  wraplength=int(380 * self.s)).grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        return f

    def fill_quote(self):
        self.boxes["quote"].delete("1.0", "end")
        self.boxes["quote"].insert("1.0", "\n".join(t for _, t in self.lines))

    # ---------- 圖片與遮蔽 ----------
    def move_to(self, ms, sync=True):
        self.data["image_ms"] = int(min(max(ms, 0), max(self.length - 100, 0)))
        if sync:
            self.scale.set(self.data["image_ms"])
            return                     # Scale 改變時會再呼叫一次
        self.time_var.set(doc.clock(self.data["image_ms"]))
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(120, self.fetch)

    def fetch(self):
        self.job = None
        self.req += 1
        req, at = self.req, self.data["image_ms"]
        self.time_var.set(doc.clock(at))
        self.scale.config(value=at)
        threading.Thread(target=lambda: self.q.put(("frame", req, doc.frame(self.video, at, 1120))), daemon=True).start()

    def draw(self):
        c = self.canvas
        c.delete("all")
        if not self.img:
            c.create_text(self.w / 2, self.h / 2, text=tr("這個時間點沒有畫面"), fill="white", font=(FONT, 11))
            return
        k = min(self.w / self.img.width, self.h / self.img.height)
        self.iw, self.ih = int(self.img.width * k), int(self.img.height * k)
        self.x0, self.y0 = (self.w - self.iw) // 2, (self.h - self.ih) // 2
        png = doc.png_bytes(doc.redact(self.img, self.data["boxes"]).resize((self.iw, self.ih)))      # 預覽就是遮蔽後的樣子
        self.photo = tk.PhotoImage(data=base64.b64encode(png))
        c.create_image(self.x0, self.y0, image=self.photo, anchor="nw")

    def _pt(self, e):
        return (min(max((e.x - self.x0) / self.iw, 0), 1), min(max((e.y - self.y0) / self.ih, 0), 1))

    def _press(self, e):
        self.drag = self._pt(e) if self.img else None

    def _move(self, e):
        if self.drag:
            (a, b), (x, y) = self.drag, self._pt(e)
            self.canvas.delete("box")
            self.canvas.create_rectangle(self.x0 + a * self.iw, self.y0 + b * self.ih, self.x0 + x * self.iw, self.y0 + y * self.ih,
                                         fill="black", outline="#ff9800", tags="box")

    def _release(self, e):
        if not self.drag:
            return
        (a, b), (x, y) = self.drag, self._pt(e)
        self.drag = None
        if abs(a - x) * self.iw >= 4 and abs(b - y) * self.ih >= 4:
            self.data["boxes"].append([a, b, x, y])
            if self.clip.get() == issue.CLIP_VIDEO:
                self.clip.set(issue.CLIP_AUDIO)         # 影片不能遮蔽：有遮蔽就先不附
                self.data["clip"] = None
        self.draw()
        self.show_clip()

    def undo(self):
        if self.data["boxes"]:
            self.data["boxes"].pop()
            self.draw()
            self.show_clip()

    def clear(self):
        self.data["boxes"].clear()
        self.draw()
        self.show_clip()

    # ---------- 節錄 ----------
    def pick_clip(self):
        if self.clip.get() == issue.CLIP_VIDEO and self.data["boxes"] and not messagebox.askyesno(
                tr("附上影片"), tr("你遮住了圖片的一部分，但影片目前不能遮蔽，附上影片會讓對方看到原本的畫面。\n\n確定要附上影片嗎？"),
                icon="warning", default="no", parent=self):
            self.clip.set(issue.CLIP_AUDIO)
        self.data["clip"] = self.clip.get()
        self.show_clip()

    def show_clip(self):
        try:
            b, a = float(self.before.get()), float(self.after_.get())
            assert 0 <= b <= 600 and 0 <= a <= 600
            self.data["before_ms"], self.data["after_ms"] = int(b * 1000), int(a * 1000)
        except (ValueError, AssertionError):
            self.before.set(f"{self.data['before_ms'] / 1000:g}")
            self.after_.set(f"{self.data['after_ms'] / 1000:g}")
        start, end, cut = markers.span(self.data, self.length)
        note = tr("{time} ～ {time2}，共 {end:.0f} 秒", time=doc.clock(start), time2=doc.clock(end), end=(end - start) / 1000) + (tr("。{cut}", cut=cut) if cut else "")
        if self.data["boxes"]:
            note += tr("\n圖片有遮蔽，影片不能遮蔽，所以預設不附影片。") if self.clip.get() != issue.CLIP_VIDEO else tr("\n注意：影片沒有遮蔽。")
        self.clip_note.set(note)

    # ---------- 存檔與輸出 ----------
    def collect(self):
        d = dict(self.data, use_image=self.use_image.get(), boxes=[list(b) for b in self.data["boxes"]])
        d.update({k: t.get("1.0", "end").strip() for k, t in self.boxes.items()})
        return d

    def save(self, quiet=False):
        self.show_clip()
        self.data = self.collect()
        try:
            issue.save(self.folder, self.data)
        except OSError as e:
            messagebox.showerror(tr("問題單"), tr("無法儲存：{e}", e=e), parent=self)
            return False
        self.saved = self.collect()
        if not quiet:
            self.status.set(tr("已儲存草稿"))
        return True

    def export(self):
        if self.busy or not self.save(quiet=True):
            return
        self.busy = True
        self.export_btn.state(["disabled"])
        self.status.set(tr("輸出中…"))
        data = self.collect()

        def run():
            try:
                self.q.put(("done", *issue.export(self.folder, data)))
            except Exception as e:
                self.q.put(("error", str(e)))
        threading.Thread(target=run, daemon=True).start()

    def tick(self):
        if self.closed:
            return
        while not self.q.empty():
            msg = self.q.get_nowait()
            if msg[0] == "frame" and msg[1] == self.req:
                self.img = msg[2]
                self.draw()
            elif msg[0] in ("done", "error"):
                self.busy = False
                self.export_btn.state(["!disabled"])
                if msg[0] == "error":
                    self.status.set(tr("輸出失敗"))
                    messagebox.showerror(tr("問題單"), msg[1], parent=self)
                else:
                    self.status.set(tr("已輸出到「{msg}」", msg=msg[1].name) + (tr("（{msg}）", msg=tr('、').join(msg[2])) if msg[2] else ""))
                    os.startfile(msg[1])
        self.after(80, self.tick)

    def close(self):
        if self.busy:
            messagebox.showinfo(tr("問題單"), tr("正在輸出，請稍候。"), parent=self)
            return
        if self.collect() != self.saved:
            r = messagebox.askyesnocancel(tr("問題單"), tr("內容還沒儲存，要先儲存草稿嗎？"), parent=self)
            if r is None or (r and not self.save(quiet=True)):
                return
        self.closed = True
        self.destroy()
