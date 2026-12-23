"""標記、問題單、會議紀錄與僅本機模式的視窗行為（C04～C06）。"""
import json
import subprocess
import tkinter as tk
import unittest
from unittest import mock

from support import AppCase, app_module

import dialogs
import issue
import issue_ui
import marker_ui
import markers
import notes_ui
from hotkey import parse

session, editor = app_module.session, app_module.editor


class FakeHotkey:
    ok, label = True, "Ctrl+Alt+M"
    last = None

    def __init__(self, combo, fn):
        self.combo, self.fn, self.stopped = combo, fn, False
        FakeHotkey.last = self

    def stop(self):
        self.stopped = True


class Ui(AppCase):
    def setUp(self):
        super().setUp()
        self.opened, self.started = [], []
        for p in (mock.patch.object(app_module.hotkey, "Hotkey", FakeHotkey),
                  mock.patch.object(app_module.monitor_ui, "Toast", lambda *a: None),
                  mock.patch.object(app_module.webbrowser, "open", self.opened.append),
                  mock.patch("os.startfile", self.started.append, create=True)):
            p.start()
            self.addCleanup(p.stop)

    def meeting(self, video=True, seconds=20):
        f = self.out / "2026-12-24_0900_甲廠驗收"
        f.mkdir(parents=True, exist_ok=True)
        run = lambda *a: subprocess.run([editor.FFMPEG, "-y", "-v", "error", *a], check=True, creationflags=editor.NO_WINDOW)
        run("-f", "lavfi", "-i", f"sine=d={seconds}", "-ac", "1", str(f / "audio.m4a"))
        if video:
            run("-f", "lavfi", "-i", f"testsrc2=s=320x180:r=5:d={seconds}", "-i", str(f / "audio.m4a"), "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", "-c:a", "copy", str(f / "video.mp4"))
        self.app.refresh_list(select=f)
        return f

    # ---- C04 ----
    def test_mark_by_button_and_key(self):
        self.assertEqual(self.app.mark_btn["state"], "disabled")
        self.app.toggle_record()
        rec, key = self.app.rec, FakeHotkey.last
        rec.elapsed = lambda: 65.4
        self.app.mark_btn.invoke()
        key.fn()                                    # 快速鍵：記的是按下那一刻，不是畫面處理到的時候
        key.fn()
        rec.elapsed = lambda: 99.0
        self.pump(lambda: self.app.marks == 3)
        self.assertEqual([(m["at_ms"], m["before_ms"], m["after_ms"]) for m in session.load(rec.folder)["markers"]], [(65400, 30000, 15000)] * 3)
        self.assertIn("3", self.app.mark_btn["text"])
        self.app.stop_record()
        self.assertTrue(key.stopped, "停止錄製要放掉快速鍵")
        key.fn()                                    # 晚到的按鍵不可加到下一場
        self.pump()
        self.app.toggle_record()
        self.pump(lambda: True)
        self.assertEqual((self.app.marks, session.load(self.app.rec.folder)["markers"]), (0, []))
        self.app.stop_record()

    def test_settings(self):
        with mock.patch.object(dialogs.MarkSettings, "show", lambda s: (s.destroy(), (10.0, 5.0, "Ctrl+Shift+F9"))[1]):
            self.app.mark_settings()
        saved = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["mark_before"], saved["mark_after"], saved["mark_key"]), (10, 5, "Ctrl+Shift+F9"))
        self.app.toggle_record()
        self.app.add_mark()
        self.assertEqual(FakeHotkey.last.combo, "Ctrl+Shift+F9")
        self.assertEqual(session.load(self.app.rec.folder)["markers"][0]["before_ms"], 10000)
        self.app.stop_record()
        for bad in ("M", "Shift+M", "Ctrl+", "Ctrl+Alt+Home", "Ctrl+A+B"):
            with self.assertRaises(ValueError, msg=bad):
                parse(bad)

    def test_editor_markers(self):
        f = self.meeting()
        self.assertFalse((f / session.META).exists())
        ed = editor.Editor(self.app.root, f)
        self.pump(lambda: ed.env is not None, 15)
        ed.seek(4.0)
        ed.panel.add()
        ed.seek(12.0)
        ed.panel.add()
        self.assertEqual([m["at_ms"] for m in session.load(f)["markers"]], [4000, 12000])
        self.pump(lambda: not ed.panel._quiet)
        first = ed.panel.tree.get_children()[0]
        ed.panel.tree.selection_set(first)
        self.pump(lambda: abs(ed.cursor - 4) < 0.01)
        ed.panel.select_span()
        self.assertEqual((round(ed.start, 1), round(ed.end, 1)), (0.0, 19.0))
        self.assertIn("前面少 26 秒", ed.status_var.get())
        with mock.patch.object(marker_ui.MarkerDialog, "show", lambda s: (s.destroy(), {"kind": "決議", "text": "先修存檔"})[1]):
            ed.panel.edit()
        self.assertEqual(ed.panel.tree.item(first)["values"][1:], ["決議", "先修存檔"])
        self.answer = True
        ed.panel.delete()
        self.assertEqual([m["at_ms"] for m in session.load(f)["markers"]], [12000])
        ed.close()

    def test_trim_blocked_while_transcribing(self):
        f = self.meeting(video=False)
        import threading
        self.gate = threading.Event()
        self.app.run_bg(lambda: self.gate.wait(20), f)
        with mock.patch.object(editor, "Editor") as made:
            self.app.open_editor()                       # 轉逐字稿時也能開檢視視窗
        locked = made.call_args.kwargs["locked"]
        self.assertTrue(locked())
        self.gate.set()
        self.pump()
        self.assertFalse(locked())

    # ---- C05、C06 ----
    def test_issue_window(self):
        f = self.meeting()
        m = markers.add(f, markers.new(10000, text="存檔跳錯誤"))
        w = issue_ui.IssueWindow(self.app.root, f, issue.new(f, m))
        self.pump(lambda: w.img is not None, 15)
        self.assertEqual(w.clip.get(), issue.CLIP_VIDEO)
        ev = lambda x, y: mock.Mock(x=w.x0 + int(x * w.iw), y=w.y0 + int(y * w.ih))
        w._press(ev(0.1, 0.1)), w._move(ev(0.4, 0.5)), w._release(ev(0.4, 0.5))
        self.assertEqual(w.clip.get(), issue.CLIP_AUDIO, "遮蔽後要自動改成不附影片")
        self.assertIn("不能遮蔽", w.clip_note.get())
        w.clip.set(issue.CLIP_VIDEO)
        with mock.patch.object(issue_ui.messagebox, "askyesno", lambda *a, **k: False):
            w.pick_clip()
        self.assertEqual(w.clip.get(), issue.CLIP_AUDIO)
        w.boxes["env"].insert("1.0", "ERP 3.2")
        w.boxes["steps"].insert("1.0", "開啟工單\n存檔")
        w.export()
        self.pump(lambda: not w.busy, 20)
        out = self.started[-1]
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["問題單.html", "問題單.md", "畫面.png", "節錄.m4a"])
        self.assertIn("ERP 3.2", (out / "問題單.md").read_text(encoding="utf-8"))
        w.close()
        self.assertFalse(w.winfo_exists())
        self.assertEqual(issue.load_all(f)[0]["steps"], "開啟工單\n存檔")

    def test_notes_window(self):
        f = self.meeting(video=False)
        markers.add(f, markers.new(3000, kind="待辦", text="修正存檔"))
        self.app.open_notes()
        w = next(x for x in self.app.root.winfo_children() if isinstance(x, notes_ui.NotesWindow))
        self.assertIn("2 格待確認", w.info.get())
        w.export()
        self.assertTrue((f / "會議紀錄" / "會議紀錄.html").exists())
        w.destroy()

    # ---- C06 AI 交接 ----
    def ready(self):
        f = self.meeting(video=False)
        (f / "transcript.txt").write_text("[00:00:01] 機密內容\n", encoding="utf-8")
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append("原本的剪貼簿")
        return f

    def test_handoff_choices(self):
        self.ready()
        answers, seen = iter([None, "copy", "open"]), []

        def show(dlg):
            seen.append(" ".join(c["text"] for c in dlg.body.winfo_children() if isinstance(c, tk.Widget) and "text" in c.keys()))
            dlg.destroy()
            return next(answers)
        with mock.patch.object(dialogs.Handoff, "show", show):
            self.app.send("Claude")
            self.assertEqual((self.app.root.clipboard_get(), self.opened), ("原本的剪貼簿", []))
            self.app.send("Claude")
            self.assertIn("機密內容", self.app.root.clipboard_get())
            self.assertEqual(self.opened, [])
            self.app.send("ChatGPT")
            self.assertEqual(self.opened, ["https://chatgpt.com/"])
        self.assertIn("只在這台電腦上", seen[0])
        self.assertIn("貼上並按送出後", seen[0])

    def test_local_only(self):
        """僅本機模式：不開網站、不複製全文、不下載模型；標記與會議紀錄照常。"""
        f = self.ready()
        self.app.local_var.set(True)
        self.app.apply_local_only()
        self.assertTrue(app_module.transcribe.OFFLINE)
        self.assertTrue(all(b.instate(["disabled"]) for b in self.app.send_btns))
        with mock.patch.object(dialogs.Handoff, "show", side_effect=AssertionError("不該詢問")):
            for site in app_module.SITES:
                self.app.send(site)
                self.app._send(site, f)                  # 轉錄完成後才回來的動作也要擋
        self.app.open_web("https://example.com")
        self.assertEqual((self.app.root.clipboard_get(), self.opened), ("原本的剪貼簿", []))
        markers.add(f, markers.new(1000, kind="決議", text="甲"))
        notes_ui.notes.export(f)
        self.assertTrue(json.loads((self.dir / "config.json").read_text(encoding="utf-8"))["local_only"])
        self.app.root.destroy()
        self.app = self.new_app()                         # 重開仍維持
        self.assertTrue(self.app.local_var.get() and app_module.transcribe.OFFLINE)
        self.app.local_var.set(False)
        self.app.apply_local_only()
        self.assertFalse(app_module.transcribe.OFFLINE)


if __name__ == "__main__":
    unittest.main()
