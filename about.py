"""「關於」與「本版更新內容」視窗。更新內容直接讀 CHANGELOG.md（打包時一起放進安裝版）。"""
import re
import sys
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

from version import APP_NAME, CHANGELOG_URL, GITHUB_URL, VERSION

CHANGELOG = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "CHANGELOG.md"
FONT = "Microsoft JhengHei UI"


def changelog_section(version=VERSION):
    """回傳 CHANGELOG.md 裡某一版的 (標題, 內容)，找不到回傳 (None, "")。"""
    try:
        text = CHANGELOG.read_text(encoding="utf-8")
    except OSError:
        return None, ""
    m = re.search(rf"^## v{re.escape(version)}\b.*$", text, re.M)
    if not m:
        return None, ""
    end = re.search(r"^## ", text[m.end():], re.M)
    body = text[m.end(): m.end() + end.start() if end else len(text)]
    return m.group(0)[3:].strip(), body.strip()


def _plain(md):
    """把 Markdown 轉成好讀的純文字（粗體、行內程式碼記號拿掉，清單改成圓點）。"""
    md = re.sub(r"\*\*(.+?)\*\*", r"\1", md)
    md = re.sub(r"`([^`]+)`", r"\1", md)
    md = re.sub(r"^(\s*)- ", lambda m: m.group(1) + "• ", md, flags=re.M)
    return md


def _link(parent, text, url, open_url=webbrowser.open):
    lbl = tk.Label(parent, text=text, fg="#1565c0", cursor="hand2", font=(FONT, 10, "underline"))
    lbl.bind("<Button-1>", lambda e: open_url(url))
    return lbl


def _dialog(master, title):
    win = tk.Toplevel(master)
    win.title(title)
    win.transient(master)
    win.resizable(False, False)
    return win


def _center(win, master):
    win.update_idletasks()
    x = master.winfo_rootx() + (master.winfo_width() - win.winfo_width()) // 2
    y = master.winfo_rooty() + (master.winfo_height() - win.winfo_height()) // 3
    win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    win.grab_set()
    win.focus_set()


def show_whats_new(master, first_time=False):
    """顯示本版更新內容。first_time=True 表示是更新後第一次開啟。"""
    title, body = changelog_section()
    win = _dialog(master, f"{APP_NAME} v{VERSION} 更新內容")
    f = ttk.Frame(win, padding=16)
    f.pack(fill="both", expand=True)
    head = f"已更新到 v{VERSION}" if first_time else f"v{VERSION} 更新內容"
    ttk.Label(f, text=head, font=(FONT, 14, "bold")).pack(anchor="w")
    if title:
        ttk.Label(f, text=title, foreground="#666").pack(anchor="w", pady=(0, 8))
    box = ttk.Frame(f)
    box.pack(fill="both", expand=True)
    txt = tk.Text(box, wrap="char", width=64, height=min(22, max(8, body.count("\n") + 3)),
                  font=(FONT, 10), relief="flat", padx=8, pady=6, background="#f7f7f7")
    sb = ttk.Scrollbar(box, command=txt.yview)
    txt.config(yscrollcommand=sb.set)
    txt.insert("1.0", _plain(body) if body else "（找不到這一版的更新說明）")
    txt.config(state="disabled")
    txt.pack(side="left", fill="both", expand=True)
    sb.pack(side="left", fill="y")
    row = ttk.Frame(f)
    row.pack(fill="x", pady=(10, 0))
    _link(row, "完整更版紀錄（GitHub）", CHANGELOG_URL).pack(side="left")
    ok = ttk.Button(row, text="知道了", command=win.destroy)
    ok.pack(side="right")
    win.bind("<Return>", lambda e: win.destroy())
    win.bind("<Escape>", lambda e: win.destroy())
    _center(win, master)
    ok.focus_set()
    return win


def show_about(master, open_url=webbrowser.open):
    win = _dialog(master, f"關於 {APP_NAME}")
    f = ttk.Frame(win, padding=20)
    f.pack()
    ttk.Label(f, text=f"{APP_NAME}  v{VERSION}", font=(FONT, 15, "bold")).pack(anchor="w")
    ttk.Label(f, justify="left", text=(
        "錄下會議聲音與麥克風（可選擇錄螢幕），在這台電腦上轉成逐字稿，\n"
        "剪輯、擷取關鍵畫面後，一鍵送到 Claude 或 ChatGPT 製作會議記錄。\n\n"
        "• 會議開始自動錄製、結束自動停止\n"
        "• 語音辨識在本機進行，音檔不會上傳\n"
        "• 波形縮放剪輯、另存片段\n"
        "• 關鍵畫面拼貼圖，省 token 又保留畫面資訊\n\n"
        "授權：GNU AGPL-3.0-or-later（第三方元件見 THIRD_PARTY_NOTICES.md）\n"
        "原始碼、使用說明、問題回報：")).pack(anchor="w", pady=(8, 2))
    _link(f, GITHUB_URL, GITHUB_URL, open_url).pack(anchor="w")
    row = ttk.Frame(f)
    row.pack(fill="x", pady=(16, 0))
    ttk.Button(row, text="本版更新內容", command=lambda: (win.destroy(), show_whats_new(master))).pack(side="left")
    ok = ttk.Button(row, text="關閉", command=win.destroy)
    ok.pack(side="right")
    win.bind("<Escape>", lambda e: win.destroy())
    _center(win, master)
    ok.focus_set()
    return win
