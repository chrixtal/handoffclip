"""用環境變數指定的語言打開每個視窗，檢查漏翻、被切掉的文字與輸出檔。由 test_i18n.py 對每種語言各開一個程序執行。"""
import re
import subprocess
import sys
import tkinter as tk
import unittest
from tkinter import font, ttk
from unittest import mock

from support import AppCase, app_module

from opencc import OpenCC

import about
import dialogs
import i18n
import installer
import issue
import issue_ui
import marker_ui
import markers
import model_ui
import monitor_ui
import notes
import notes_ui
from i18n import tr

editor = app_module.editor
CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff]")
shot = None                  # 需要畫面截圖時，由外部換成 函式(視窗, 名稱)


def walk(w):
    yield w
    for c in w.winfo_children():
        if not isinstance(c, tk.Toplevel):
            yield from walk(c)


def texts(w):
    """元件上看得到的文字。"""
    if isinstance(w, tk.Menu):
        return [w.entrycget(i, "label") for i in range((w.index("end") or 0) + 1) if w.type(i) not in ("separator", "tearoff")]
    if isinstance(w, ttk.Notebook):
        return [w.tab(t, "text") for t in w.tabs()]
    if isinstance(w, ttk.Treeview):
        return [w.heading(c, "text") for c in w["columns"]] + [str(v) for i in w.get_children() for v in w.item(i, "values")]
    if isinstance(w, ttk.Combobox):
        return [w.get(), *map(str, w["values"])]
    if isinstance(w, tk.Text):
        return [w.get("1.0", "end")]
    if isinstance(w, tk.Listbox):
        return list(w.get(0, "end"))
    try:
        return [str(w.cget("text"))]
    except tk.TclError:
        return []


def clipped(win):
    """放不下的文字：元件實際寬度小於文字需要的寬度，或超出視窗。"""
    out, fonts = [], {}
    if win.winfo_reqwidth() > win.winfo_screenwidth():
        out.append(f"視窗寬 {win.winfo_reqwidth()}，超過螢幕 {win.winfo_screenwidth()}")
    for w in walk(win):
        if isinstance(w, ttk.Treeview):
            f = font.nametofont("TkHeadingFont")
            out += [f"欄位標題 {w.heading(c, 'text')}" for c in w["columns"] if f.measure(w.heading(c, "text")) + 6 > w.column(c, "width")]
            row, need = int(ttk.Style(w).lookup("Treeview", "rowheight") or 20), int(22 * w.winfo_fpixels("1i") / 96)
            if row < need:                  # 預設的 20 不會跟著螢幕縮放，放大到 150% 時字的下緣會被切掉
                out.append(f"清單列高 {row}，應該要 {need}")
            continue
        if not isinstance(w, (ttk.Button, ttk.Label, ttk.Checkbutton, ttk.Radiobutton, tk.Button, tk.Label)) or not w.winfo_ismapped():
            continue
        text = str(w.cget("text"))
        if not text.strip():
            continue
        name = str(w.cget("font")) if "font" in w.keys() else ""
        f = fonts.setdefault(name, font.Font(font=name) if name else font.nametofont("TkDefaultFont"))
        wrap = "wraplength" in w.keys() and int(str(w.cget("wraplength")) or 0)
        need = w.winfo_reqwidth() if wrap else max(f.measure(x) for x in text.split("\n"))
        if isinstance(w, ttk.Button) and str(w.cget("width")):      # 指定了寬度的按鈕：連內距一起算，和自動寬度的同一顆比
            twin = ttk.Button(w.master, text=text, width=-1)
            need = twin.winfo_reqwidth() - 2
            twin.destroy()
        if type(w) is tk.Button:
            need += 8                       # 固定寬度的按鈕，左右至少要留一點空間
        right = w.winfo_rootx() - win.winfo_rootx() + w.winfo_width()
        if str(w.cget("width") or 0) == "1" and isinstance(w, ttk.Label):
            continue                        # 資料夾路徑：本來就允許切掉
        if need > w.winfo_width() + 2 or right > win.winfo_width() + 2 or w.winfo_reqheight() > w.winfo_height() + 2:
            out.append(f"{text[:50]!r} 需要 {need}，只有 {w.winfo_width()}（右緣 {right}／{win.winfo_width()}）")
    return out


class Windows(AppCase):
    config = {"auto_meeting": False}

    def look(self, win, name):
        """顯示在畫面外，檢查有沒有放不下或沒翻譯的文字。"""
        win.update_idletasks()
        if not shot:                         # 螢幕外的視窗 Windows 不會畫出內容，截圖時才放在螢幕上
            win.geometry("+-6000+50")
        win.deiconify()
        for _ in range(3):
            win.update()
        if shot:
            shot(win, name)
        with self.subTest(window=name):
            self.assertEqual(clipped(win), [], f"{name}（{i18n.LANG}）有放不下的文字")
        seen = [win.title()] + [t for w in walk(win) for t in texts(w)]
        with self.subTest(untranslated=name):
            self.assertEqual([t for t in seen if self.foreign(t)], [], f"{name}（{i18n.LANG}）有沒翻譯的文字")

    def foreign(self, t):
        """是不是還留著別的語言。語言名稱、測試用的麥克風名稱與暫存路徑不算。"""
        for x in ("繁體中文", "简体中文", "日本語", "测试麦克风", "測試麥克風", str(self.out)):
            t = t.replace(x, "")
        if i18n.LANG == "en":
            return CJK.search(t)
        if i18n.LANG == "zh-Hans":
            return OpenCC("t2s").convert(t) != t
        return i18n.LANG == "ja" and re.search("會議|錄音|逐字稿|儲存|專案|這|标记|录音", t)

    def meeting(self):
        f = self.out / "2026-12-24_0900_Demo"
        f.mkdir(parents=True)
        run = lambda *a: subprocess.run([editor.FFMPEG, "-y", "-v", "error", *a], check=True, creationflags=editor.NO_WINDOW)
        run("-f", "lavfi", "-i", "testsrc2=s=320x180:r=5:d=20", "-f", "lavfi", "-i", "sine=d=20", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(f / "video.mp4"))
        run("-i", str(f / "video.mp4"), "-vn", "-c:a", "copy", str(f / "audio.m4a"))
        (f / "transcript.txt").write_text("[00:00:08] The save button shows an error\n[00:00:12] Fix it by Friday\n", encoding="utf-8")
        for n, kind in enumerate(markers.KINDS):
            markers.add(f, markers.new(3000 + 3000 * n, kind=kind, text="Save error" if n else ""))
        self.app.refresh_list(select=f)
        return f

    def test_every_window(self):
        f, root = self.meeting(), self.app.root
        with mock.patch.object(dialogs.Dialog, "show", lambda d: self.look(d, type(d).__name__) or d.destroy()):
            self.look(root, "main")
            with mock.patch.object(app_module.hotkey, "Hotkey", mock.Mock(return_value=mock.Mock(ok=True, label="Ctrl+Alt+M"))):
                self.app.toggle_record()
            self.app.marks = 11
            with mock.patch.object(monitor_ui, "Toast"):
                self.app.add_mark()
            self.look(root, "recording")
            self.app.stop_record()
            self.pump()
            self.app.refresh_list(select=f)
            dialogs.MarkSettings(root, 5, 10, "Ctrl+Alt+M").show()
            dialogs.Handoff(root, "ChatGPT", 12345, 3).show()
            model_ui.ModelPicker(root, "small", "2026-12-24_0900_Demo", 7265).show()
            model_ui.ModelPicker(root, "small").show()
            model_ui.AddModel(root).show()
            m = markers.add(f, markers.new(10000, text="Save error"))
            marker_ui.MarkerDialog(root, m, markers.transcript(f)).show()
            for make, name in ((lambda: editor.Editor(root, f), "editor"), (lambda: issue_ui.IssueWindow(root, f, issue.new(f, m)), "issue"), (lambda: notes_ui.NotesWindow(root, f), "notes")):
                w = make()
                self.pump(lambda: not hasattr(w, "img") or w.img is not None, 60)
                self.look(w, name)
                w.destroy()
            d = editor.SaveDialog(root, f, 1, 5)
            self.look(d, "save")
            d.destroy()
        with mock.patch.object(about.webbrowser, "open"):
            for fn, name in ((about.show_about, "about"), (about.show_whats_new, "news")):
                fn(root)
                w = [c for c in root.winfo_children() if isinstance(c, tk.Toplevel)][-1]
                self.look(w, name)
                w.destroy()
        p = monitor_ui.SilencePrompt(root, 15, lambda: None, lambda: None)
        self.look(p, "silence")
        p.destroy()
        top = tk.Toplevel(root)
        installer.Setup(top)
        self.look(top, "setup")
        top.destroy()

    def test_exports(self):
        f = self.meeting()
        m = markers.add(f, markers.new(10000, text="Save error"))
        out, _ = issue.export(f, issue.new(f, m))[:2]
        done = [out, notes.export(f)]
        files = [p for d in done for p in d.rglob("*")]
        self.assertGreater(len(files), 3)
        self.assertTrue((out / tr("畫面.png")).exists())
        for p in files:
            if p.suffix in (".html", ".md"):
                text = p.read_text(encoding="utf-8")
                if p.suffix == ".html":
                    self.assertIn(f'<html lang="{i18n.LANG}">', text)
                else:                                       # 圖片與片段的連結要對得到檔案
                    for link in re.findall(r"\]\(([^)]+)\)", text):
                        self.assertTrue((p.parent / link).exists(), link)
                if i18n.LANG == "en":
                    self.assertIsNone(CJK.search(text), p.name)
            if i18n.LANG == "en":
                self.assertIsNone(CJK.search(str(p.relative_to(f))))
        self.assertEqual(markers.load(f)[-1]["kind"] if hasattr(markers, "load") else m["kind"], "重點", "檔案裡要存原文")


if __name__ == "__main__":
    sys.exit(unittest.main())
