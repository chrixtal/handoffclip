"""檢視視窗右側的標記面板，以及編輯標記的對話框。"""
import tkinter as tk
from tkinter import messagebox, ttk

import markers
import session
from dialogs import Dialog
from finalize import clock
from tooltip import tip


class MarkerDialog(Dialog):
    """編輯一個標記。result = 要更新的欄位。"""

    def __init__(self, master, marker, lines):
        super().__init__(master, f"標記 {clock(marker['at_ms'])}")
        f = self.body
        self.m, self.lines = marker, lines
        self.kind = tk.StringVar(value=marker["kind"])
        self.vars = {k: tk.StringVar(value=marker[k]) for k in ("owner", "due")}
        self.before, self.after_ = tk.StringVar(value=f"{marker['before_ms'] / 1000:g}"), tk.StringVar(value=f"{marker['after_ms'] / 1000:g}")
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="類別").grid(row=0, column=0, sticky="w")
        row = ttk.Frame(f)
        row.grid(row=0, column=1, sticky="w", pady=3)
        for k in markers.KINDS:
            ttk.Radiobutton(row, text=k, value=k, variable=self.kind).pack(side="left", padx=(0, 10))
        self.text = self._box(1, "內容", 3, marker["text"])
        for r, (k, label, hint) in enumerate((("owner", "負責人", ""), ("due", "期限", "照會議上說的寫，例如 12/31 或 下週五前")), 2):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w")
            cell = ttk.Frame(f)
            cell.grid(row=r, column=1, sticky="we", pady=3)
            ttk.Entry(cell, textvariable=self.vars[k], width=24).pack(side="left")
            ttk.Label(cell, text=hint, foreground="#666").pack(side="left", padx=6)
        self.quote = self._box(4, "原句", 3, marker["quote"])
        self.fill = tip(ttk.Button(f, text="帶入這段逐字稿", command=self.fill_quote), "把標記前後片段範圍內的逐字稿放進「原句」，再刪掉不要的部分。")
        self.fill.grid(row=5, column=1, sticky="w")
        if not lines:
            self.fill.state(["disabled"])
            ttk.Label(f, text="還沒有逐字稿，也可以自己輸入", foreground="#666").grid(row=5, column=1, sticky="w", padx=(130, 0))
        cell = ttk.Frame(f)
        cell.grid(row=6, column=1, sticky="w", pady=(8, 0))
        ttk.Label(f, text="片段").grid(row=6, column=0, sticky="w", pady=(8, 0))
        for label, var in (("標記前", self.before), ("秒，標記後", self.after_)):
            ttk.Label(cell, text=label).pack(side="left")
            ttk.Spinbox(cell, from_=0, to=600, increment=5, textvariable=var, width=6).pack(side="left", padx=4)
        ttk.Label(cell, text="秒").pack(side="left")
        ttk.Label(f, text="負責人、期限留白時，會議紀錄會寫「待確認」。", foreground="#666").grid(row=7, column=0, columnspan=2, sticky="w", pady=(8, 0))
        row = ttk.Frame(f)
        row.grid(row=8, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(row, text="儲存", command=self.ok).pack(side="right")
        ttk.Button(row, text="取消", command=self.destroy).pack(side="right", padx=6)

    def _box(self, r, label, height, value):
        ttk.Label(self.body, text=label).grid(row=r, column=0, sticky="nw", pady=3, padx=(0, 8))
        t = tk.Text(self.body, width=52, height=height, font=("Microsoft JhengHei UI", 10), wrap="char", undo=True)
        t.insert("1.0", value)
        t.grid(row=r, column=1, sticky="we", pady=3)
        t.bind("<Tab>", lambda e: (t.tk_focusNext().focus(), "break")[1])
        return t

    def fill_quote(self):
        try:
            b, a = float(self.before.get()) * 1000, float(self.after_.get()) * 1000
        except ValueError:
            b, a = self.m["before_ms"], self.m["after_ms"]
        found = markers.lines_between(self.lines, self.m["at_ms"] - b, self.m["at_ms"] + a)
        if found:
            self.quote.delete("1.0", "end")
            self.quote.insert("1.0", "\n".join(t for _, t in found))
        else:
            messagebox.showinfo("標記", "這段範圍沒有逐字稿內容。", parent=self)

    def ok(self):
        try:
            b, a = float(self.before.get()), float(self.after_.get())
            if not (0 <= b <= 600 and 0 <= a <= 600):
                raise ValueError
        except ValueError:
            messagebox.showinfo("標記", "片段秒數請填 0～600。", parent=self)
            return
        self.result = {"kind": self.kind.get(), "text": self.text.get("1.0", "end").strip(), "quote": self.quote.get("1.0", "end").strip(),
                       "before_ms": int(b * 1000), "after_ms": int(a * 1000), **{k: v.get().strip() for k, v in self.vars.items()}}
        self.destroy()


class MarkerPanel(ttk.Frame):
    """標記清單。host 是檢視視窗，需要有 folder、duration、cursor、meta、seek()、set_range()、view_selection()、reload_meta()。"""

    def __init__(self, master, host, before=markers.BEFORE, after=markers.AFTER):
        super().__init__(master)
        self.host, self.before, self.after_ = host, before, after
        ttk.Label(self, text="標記", font=("Microsoft JhengHei UI", 10, "bold")).pack(anchor="w")
        # 按鈕先排在底部：視窗縮小時被壓縮的是清單，不是按鈕
        row = ttk.Frame(self)
        row.pack(side="bottom", fill="x", pady=(2, 0))
        self.issue_btn = tip(ttk.Button(row, text="開問題單…", command=self.issue), "用選取的標記開一張問題單：選一張圖、節錄片段、填重現步驟，輸出 HTML 和 Markdown。\n沒有選標記時，用目前位置。逐字稿還沒轉好也可以先開。")
        self.issue_btn.pack(side="left")
        tip(ttk.Button(row, text="選取片段", command=self.select_span), "把起點、終點設成這個標記的前後片段，可以接著試聽或另存。").pack(side="left", padx=4)
        row = ttk.Frame(self)
        row.pack(side="bottom", fill="x", pady=(4, 0))
        tip(ttk.Button(row, text="＋ 加標記", command=self.add), "在目前位置（橘線）加一個標記。快捷鍵：M").pack(side="left")
        tip(ttk.Button(row, text="編輯…", width=6, command=self.edit), "填寫類別、內容、負責人、期限與原句。也可以在清單上雙擊。").pack(side="left", padx=4)
        tip(ttk.Button(row, text="刪除", width=5, command=self.delete), "刪除選取的標記（錄音不受影響）。快捷鍵：Delete").pack(side="left")
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(box, columns=("t", "k", "x"), show="headings", height=6, selectmode="browse")
        s = self.winfo_fpixels("1i") / 96
        ttk.Style(self).configure("Treeview", rowheight=int(22 * s))
        for c, label, w in (("t", "時間", 66), ("k", "類別", 44), ("x", "內容", 150)):
            self.tree.heading(c, text=label)
            self.tree.column(c, width=int(w * s), stretch=c == "x")
        sb = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.config(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        tip(self.tree, "點一下跳到該處，雙擊編輯。")
        self.tree.bind("<<TreeviewSelect>>", self._picked)
        self.tree.bind("<Double-Button-1>", lambda e: self.edit())
        self.tree.bind("<Delete>", lambda e: self.delete())
        self._quiet = False

    def reload(self, select=None):
        self._quiet = True
        self.tree.delete(*self.tree.get_children())
        for m in self.host.meta["markers"]:
            self.tree.insert("", "end", iid=m["id"], values=(clock(m["at_ms"]), m["kind"], m["text"].replace("\n", " ") or "（未填寫）"))
        if select and self.tree.exists(select):
            self.tree.selection_set(select)
            self.tree.see(select)
        self.after_idle(lambda: setattr(self, "_quiet", False))

    def current(self):
        sel = self.tree.selection()
        return next((m for m in self.host.meta["markers"] if sel and m["id"] == sel[0]), None)

    def _picked(self, _):
        m = self.current()
        if m and not self._quiet:
            self.host.seek(m["at_ms"] / 1000)

    def _need(self):
        m = self.current()
        if not m:
            messagebox.showinfo("標記", "請先在清單選一個標記。", parent=self.host)
        return m

    def _save(self, fn, *a, select=None, **k):
        try:
            fn(self.host.folder, *a, **k)
        except OSError as e:
            messagebox.showerror("標記", f"無法儲存：{e}", parent=self.host)
            return
        self.host.reload_meta()
        self.reload(select)

    def add(self):
        m = markers.new(session.ms(self.host.cursor), self.before, self.after_)
        self._save(markers.add, m, select=m["id"])

    def edit(self):
        m = self._need()
        if m:
            r = MarkerDialog(self.host, m, markers.transcript(self.host.folder)).show()
            if r:
                self._save(markers.change, m["id"], select=m["id"], **r)

    def delete(self):
        m = self._need()
        if m and (not (m["text"] or m["quote"]) or messagebox.askyesno("標記", f"要刪除 {clock(m['at_ms'])} 的標記嗎？", parent=self.host)):
            self._save(markers.remove, m["id"])

    def select_span(self):
        m = self._need()
        if m:
            start, end, cut = markers.span(m, session.ms(self.host.duration))
            self.host.show_span(start / 1000, end / 1000, cut)

    def issue(self):
        import issue
        import issue_ui
        m = self.current()
        old = issue.load_all(self.host.folder)
        same = [x for x in old if m and x["marker_id"] == m["id"]]
        issue_ui.IssueWindow(self.host, self.host.folder, same[-1] if same else issue.new(self.host.folder, m, session.ms(self.host.cursor)))
