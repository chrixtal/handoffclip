"""打包後的自我檢查（HandoffClip.exe --selftest <輸出檔>）。

安裝版與隨身版都用這一份檢查。所有資料寫在暫存資料夾，不讀寫使用者的設定與錄音，結束後刪除。
"""
import json
import re
import shutil
import tempfile
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path

import about
import editor
import extensions
import finalize
import hotkey
import issue
import keyframes
import markers
import model_ui
import notes
import pacer
import recorder
import session
import speech_models
import worker


def run(app, out_file, only=()):
    """app = 主程式模組（打包後是 __main__，不能再 import 一次）。only = 只跑哪幾部分，空的代表全部。"""
    log = []
    for title, fn in PARTS.items():
        if only and title not in only:
            continue
        d = Path(tempfile.mkdtemp(prefix="mr_selftest_"))
        try:
            fn(app, d, log.append)
        except Exception:
            log.append(f"{title} FAILED\n{traceback.format_exc()}")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    if extensions.has("selftest") and (not only or "extension" in only):
        d = Path(tempfile.mkdtemp(prefix="mr_selftest_"))
        try:
            extensions._ext.selftest(app, d, log.append)
        except Exception:
            log.append(f"extension FAILED\n{traceback.format_exc()}")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    log += [f"extension error: {e}" for e in extensions.errors]
    title, body = about.changelog_section()
    log.append(f"changelog ok: {title}" if body else "changelog MISSING")
    Path(out_file).write_text("\n".join(log), encoding="utf-8")


def _media(app, d, say):
    """錄 3 秒（聲音＋螢幕）→ 逐字稿 → 關鍵畫面 → 另存片段 → 剪輯。"""
    r = recorder.Recorder(d, system=True, mic=bool(recorder.list_microphones()), screen=True)
    r.start()
    time.sleep(3)
    res = r.stop()
    say(f"record ok: {[f.name for f in d.iterdir()]}")
    p = pacer.Pacer()
    with p.turn(lambda why: None):
        worker.run(p, res["audio"], d / "t.txt", "base", "zh-Hant", lambda frac, msg: None)
    say("transcribe ok")
    sheets, _ = keyframes.extract(d / "video.mp4", d)
    say(f"keyframes ok: {len(sheets)} sheet(s)")
    clip = editor.export_clip(d, 0.5, 2.5, d / "clip", precise=True)
    say(f"clip ok: {editor.probe_duration(clip / 'video.mp4'):.1f}s")
    editor.trim_folder(d, 1.0, 2.5)
    say(f"trim ok: {editor.probe_duration(d / 'video.mp4'):.1f}s")


def _record(app, d, say):
    """C01、C02：錄製前檢查、暫停、強制中斷後復原（用錄製中的檔案複本模擬，等同程式突然消失）。"""
    for level, text in recorder.precheck(d, True, bool(recorder.list_microphones()), None, True, seconds=1):
        say(f"  檢查 {level}：{text}")
    r = recorder.Recorder(d / "暫停", system=True, mic=bool(recorder.list_microphones()), screen=True)
    r.start()
    time.sleep(2.5)
    r.pause()
    at = r.elapsed()
    time.sleep(1.5)
    if r.elapsed() != at:
        raise AssertionError("暫停期間時間還在走")
    r.resume()
    time.sleep(2.5)
    crash = d / "中斷"
    shutil.copytree(r.folder, crash, ignore=shutil.ignore_patterns(recorder.LOCK))
    seconds = r.elapsed()
    res = r.stop()
    got = [editor.probe_duration(f) for f in (res["audio"], res["video"])]
    if max(abs(x - seconds) for x in got) > 0.6 or session.load(r.folder)["pauses"][0]["at_ms"] != session.ms(at):
        raise AssertionError(f"暫停後長度不對：預期 {seconds:.1f}，實際 {got}")
    say(f"C01 暫停 ok：錄到 {seconds:.1f}s，聲音 {got[0]:.1f}s、畫面 {got[1]:.1f}s")
    if not finalize.recoverable(crash):
        raise AssertionError("中斷的錄製沒有被認出來")
    out = finalize.recover(crash)
    got = [editor.probe_duration(f) for f in (out["audio"], out["video"])]
    text = finalize.describe(session.load(crash))
    if min(got) < seconds - 2.5 or not any("異常中斷" in x for x in text):
        raise AssertionError(f"復原不完整：{got} {text}")
    say(f"C02 復原 ok：中斷前 {seconds:.1f}s，救回 聲音 {got[0]:.1f}s、畫面 {got[1]:.1f}s")


def _docs(app, d, say):
    """C04～C06：真的錄一小段，用快速鍵標記，輸出遮蔽過的問題單與會議紀錄，並打開相關視窗。"""
    import ctypes
    f = d / "2026-01-01_0900_自我檢查"
    r = recorder.Recorder(f, system=True, mic=False, screen=True)
    r.start()
    key = hotkey.Hotkey("Ctrl+Alt+Shift+F11", lambda: markers.add(f, markers.new(session.ms(r.elapsed()), 2, 1, kind="待辦", text="示範事項")))
    time.sleep(1.5)
    pressed = session.ms(r.elapsed())
    if key.ok:
        for up in (0, 2):
            for vk in (0x11, 0x12, 0x10, 0x7A):
                ctypes.windll.user32.keybd_event(vk, 0, up, 0)
    else:
        say("  快速鍵被占用，改用程式直接標記")
        markers.add(f, markers.new(session.ms(r.elapsed()), 2, 1, kind="待辦", text="示範事項"))
    time.sleep(1.5)
    key.stop()
    r.stop()
    marks = session.load(f)["markers"]
    if len(marks) != 1 or not 0 <= marks[0]["at_ms"] - pressed <= 1000:
        raise AssertionError(f"標記不對：按下時 {pressed}，{marks}")
    say(f"C04 標記 ok：{marks[0]['at_ms'] / 1000:.1f}s")
    data = dict(issue.new(f, marks[0]), steps="步驟一\n步驟二", boxes=[[0, 0, 0.5, 0.5]])
    issue.save(f, data)
    out, _ = issue.export(f, data)
    names = sorted(p.name for p in out.iterdir())
    from PIL import Image
    with Image.open(out / "畫面.png") as img:
        black = img.convert("RGB").crop((0, 0, img.width // 2, img.height // 2)).getextrema()
    if names != ["問題單.html", "問題單.md", "畫面.png", "節錄.m4a"] or black != ((0, 0),) * 3 or not out.with_name(out.name + ".zip").exists():
        raise AssertionError(f"問題單不對：{names} {black}")
    say(f"C05 問題單 ok：{'、'.join(names)}，遮蔽區全黑，沒有附影片")
    n = notes.export(f)
    if "示範事項" not in (n / "會議紀錄.md").read_text(encoding="utf-8") or "待確認" not in (n / "會議紀錄.html").read_text(encoding="utf-8"):
        raise AssertionError("會議紀錄內容不對")
    say("C06 會議紀錄 ok")
    import issue_ui
    import notes_ui
    root = tk.Tk()
    root.withdraw()
    shown = [editor.Editor(root, f), issue_ui.IssueWindow(root, f, issue.load_all(f)[0]), notes_ui.NotesWindow(root, f)]
    end = time.monotonic() + 15
    while time.monotonic() < end and not (shown[0].env is not None and shown[1].img):
        root.update()
        time.sleep(0.02)
    if not shown[1].img:
        raise AssertionError("問題單視窗沒有載入畫面")
    for w in shown[:2]:
        w.close()
    root.destroy()
    say("視窗開啟 ok：檢視／剪輯、問題單、會議紀錄")


class _Swap:
    """暫時換掉模組屬性，離開時復原。"""

    def __init__(self, *items):
        self.items = items

    def __enter__(self):
        self.old = [(o, n, getattr(o, n)) for o, n, _ in self.items]
        for o, n, v in self.items:
            setattr(o, n, v)

    def __exit__(self, *exc):
        for o, n, v in self.old:
            setattr(o, n, v)


class _NoHotkey:
    """自我檢查連錄很多場，不去搶使用者的快速鍵。"""
    ok, label = True, ""

    def __init__(self, *a):
        pass

    def stop(self):
        pass


def _names(app, d, say):
    """BUG-001：會議名稱只用一場（規格 N01–N07）。實際開啟主視窗（隱藏）、用真實音訊裝置各錄約 1 秒。"""
    out, cfg_path = d / "錄音", d / "config.json"
    cfg = {"output_dir": str(out), "seen_version": app.VERSION, "auto_meeting": True,
           "screen": False, "auto_transcribe": True}
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    gate = threading.Event()
    gate.set()
    errors = []

    def fake_transcribe(self, folder, model=None):
        gate.wait(20)
        (folder / "transcript.txt").write_text(f"[00:00:00] {folder.name}\n", encoding="utf-8")

    with _Swap((app, "CONFIG_PATH", cfg_path), (app, "PROMPT_PATH", d / "prompt.txt"), (app, "DEFAULT_OUT", out),
               (app.App, "_transcribe", fake_transcribe),
               (app.messagebox, "showerror", lambda *a, **k: errors.append(a)),
               (app.messagebox, "showinfo", lambda *a, **k: None),
               (app.messagebox, "askyesno", lambda *a, **k: False),
               (app.hotkey, "Hotkey", _NoHotkey),
               (app.meetwatch, "current_meeting", lambda: None),
               (app.meetwatch, "mic_busy_by_meeting_app", lambda: False)):
        tkroot = tk.Tk()
        tkroot.withdraw()

        def window():
            top = tk.Toplevel(tkroot)
            top.withdraw()
            top.iconify = lambda: None
            return app.App(top)

        def pump(a, cond, timeout=30):
            end = time.monotonic() + timeout
            while not cond():
                if time.monotonic() > end:
                    raise RuntimeError("等待逾時")
                a.root.update()
                time.sleep(0.02)

        def record(a, name=None, auto=None, wait=True):
            if name is not None:
                a.name_var.set(name)
            if auto:
                with _Swap((app.meetwatch, "current_meeting", lambda: auto)):
                    a.poll_meeting()
                    a.poll_meeting()
            else:
                a.toggle_record()
            if not a.rec:
                raise RuntimeError(f"沒有成功開始錄製：{errors or a.status_var.get()}")
            folder = a.rec.folder
            end = time.monotonic() + 1.0
            pump(a, lambda: time.monotonic() > end)
            a.stop_record()
            if wait:
                pump(a, lambda: not a.busy)
            return folder

        def check(tag, ok, detail=""):
            if not ok:
                raise AssertionError(f"{tag}：{detail}")
            say(f"{tag} ok")

        def is_default(f, kind="會議"):
            return re.fullmatch(rf"\d{{4}}-\d\d-\d\d_\d{{4}}_{kind}(_\d+)?", f.name) is not None

        a = window()
        f1 = record(a, "甲廠驗收")
        blank = a.name_var.get()
        f2 = record(a)
        check("N01 手動→手動", "甲廠驗收" in f1.name and blank == "" and is_default(f2)
              and "甲廠驗收" in (f1 / "transcript.txt").read_text(encoding="utf-8"), f"{f1.name} / {f2.name}")
        f3, f4 = record(a, "乙廠測試"), record(a)
        f5 = record(a, "乙廠測試")
        check("N02 改名→空白→同名", "乙廠測試" in f3.name and is_default(f4) and f5 != f3, f"{f3.name} / {f4.name} / {f5.name}")
        g1 = record(a, "甲廠驗收", auto="Zoom")
        g2, g3 = record(a, auto="Teams"), record(a)
        check("N03 自動→自動→手動", "甲廠驗收" in g1.name and is_default(g2, "Teams") and is_default(g3),
              f"{g1.name} / {g2.name} / {g3.name}")

        count = len(list(out.iterdir()))

        def broken(self):
            self.folder.mkdir(exist_ok=True)
            raise RuntimeError("模擬：音源初始化失敗")
        a.name_var.set("丙廠")
        with _Swap((recorder.Recorder, "start", broken)):
            a.toggle_record()
        kept = a.name_var.get()
        check("N04 開錄失敗保留輸入", a.rec is None and kept == "丙廠" and len(errors) == 1
              and len(list(out.iterdir())) == count, kept)
        h1 = record(a)
        check("N04 重試成功", "丙廠" in h1.name and a.name_var.get() == "", h1.name)

        gate.clear()
        k1 = record(a, "丁廠", wait=False)
        a.name_var.set("戊廠")
        gate.set()
        pump(a, lambda: not a.busy)
        kept = a.name_var.get()
        k2 = record(a)
        check("N05 晚到的完成事件", kept == "戊廠" and "丁廠" in k1.name and "戊廠" in k2.name, f"{kept} / {k2.name}")

        a.on_close()
        saved = cfg_path.read_text(encoding="utf-8")
        old = dict(json.loads(saved), name="甲廠驗收", model="medium")
        cfg_path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        a = window()
        check("N06 重啟不帶舊名", a.name_var.get() == "" and "甲廠驗收" not in saved
              and a.model_combo.get() == "medium" and f1 in a.sessions, a.name_var.get())

        a.refresh_list(select=f2)
        new = f2.name.replace("會議", "己廠週會")
        with _Swap((app, "ask_name", lambda *_: new)):
            a.rename_selected()
        m1, m2 = record(a, "   "), record(a, "　")
        lengths = [editor.probe_duration(m / "audio.m4a") for m in (m1, m2, out / new)]
        check("N07 改名、全空白、同分鐘連錄", is_default(m1) and is_default(m2) and m1 != m2 and min(lengths) > 0.3,
              f"{m1.name} / {m2.name} / {lengths}")

        folder = d / "faster-whisper-自訂"
        folder.mkdir()
        for n in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
            (folder / n).write_bytes(b"x")
        name, src = speech_models.check(str(folder))
        speech_models.CUSTOM[name] = src
        a.models_changed()
        dialog = model_ui.ModelPicker(a.root, name, f2.name, 3600)         # 視窗不顯示，只檢查內容
        rows = {i: dialog.table.item(i, "values") for i in dialog.table.get_children()}
        chosen = dialog.picked()
        dialog.destroy()
        check("語音模型清單與自訂模型", list(rows) == [*speech_models.BUILTIN, name] and chosen == name
              and json.loads(cfg_path.read_text(encoding="utf-8"))["custom_models"] == {name: src}
              and all(r[1] and r[2] and r[3] for r in rows.values()), rows)
        speech_models.CUSTOM.clear()
        for i, r in rows.items():
            say(f"  模型 {i}：{r[1]}　{r[2]}　{r[3]}")
        a.on_close()
        for p in sorted(out.iterdir()):
            say(f"  檔名 {p.name}")
        tkroot.destroy()


PARTS = {"media": _media, "names": _names, "record": _record, "docs": _docs}
