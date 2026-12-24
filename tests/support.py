"""測試共用工具：用暫存資料夾與假的錄音引擎建立 App，不碰使用者的設定、錄音與麥克風。"""
import gc
import json
import shutil
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_module  # noqa: E402


_TK = None


class FakeRecorder:
    """介面與 recorder.Recorder 相同，但只寫小檔案，不碰音訊裝置。"""
    fail_next = 0        # 接下來幾次 start() 要失敗
    instances = []

    def __init__(self, folder, **kw):
        self.folder, self.kw = Path(folder), kw
        self.stopped = self.paused = False
        self.alerts, self.fault, self.level = [], None, (0.0, 0.0)
        FakeRecorder.instances.append(self)

    def start(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        if FakeRecorder.fail_next > 0:
            FakeRecorder.fail_next -= 1
            (self.folder / "_system.wav").write_bytes(b"")
            raise RuntimeError("模擬：音源初始化失敗")

    def levels(self):
        return (0.0, 0.0) if self.paused else self.level

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def elapsed(self):
        return 1.0

    def stop(self):
        self.stopped = True
        audio = self.folder / "audio.m4a"
        if audio.exists():
            raise AssertionError(f"覆寫了既有錄音：{audio}")
        audio.write_text(f"audio of {self.folder.name}", encoding="utf-8")
        return {"audio": audio, "video": None}


class AppCase(unittest.TestCase):
    """每個測試一個全新的 App（視窗隱藏）。"""
    config = {}

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mr_test_"))
        self.out = self.dir / "錄音"
        self.write_config(self.config)
        FakeRecorder.fail_next = 0
        FakeRecorder.instances = []
        self.errors, self.warnings, self.asked, self.answer = [], [], [], False
        self.patches = [
            mock.patch.object(app_module, "CONFIG_PATH", self.dir / "config.json"),
            mock.patch.object(app_module, "PROMPT_PATH", self.dir / "prompt.txt"),
            mock.patch.object(app_module, "DEFAULT_OUT", self.out),
            mock.patch.object(app_module.speech_models, "SPEED_PATH", self.dir / "speed.json"),
            mock.patch.object(app_module.recorder, "Recorder", FakeRecorder),
            mock.patch.object(app_module.recorder, "list_microphones",
                              lambda: [{"name": "測試麥克風", "default": True}]),
            mock.patch.object(app_module.messagebox, "showerror",
                              lambda *a, **k: self.errors.append(a)),
            mock.patch.object(app_module.messagebox, "showinfo", lambda *a, **k: None),
            mock.patch.object(app_module.messagebox, "showwarning", lambda *a, **k: self.warnings.append(a)),
            mock.patch.object(app_module.messagebox, "askyesno", lambda *a, **k: self.asked.append(a) or self.answer),
            mock.patch.object(app_module.monitor_ui, "flash", lambda w: None),
            mock.patch.object(app_module.App, "_transcribe", self.fake_transcribe),
            mock.patch.object(app_module.meetwatch, "current_meeting", lambda: None),
            mock.patch.object(app_module.meetwatch, "mic_busy_by_meeting_app", lambda: False),
        ]
        for p in self.patches:
            p.start()
        self.gate = None          # 設成 threading.Event 可讓轉逐字稿停住（模擬 A 還在轉錄）
        self.app = self.new_app()

    def write_config(self, extra):
        cfg = {"output_dir": str(self.out), "auto_meeting": True, "seen_version": app_module.VERSION, **extra}
        (self.dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    def fake_transcribe(self, folder, model=None):
        self.used_model = model
        if self.gate:
            self.gate.wait(10)
        (folder / "transcript.txt").write_text(f"[00:00:00] 逐字稿 {folder.name}\n", encoding="utf-8")

    def new_app(self):
        # 建立 Tk 直譯器要 1～3 秒，所以整個測試程序共用一個，每個 App 用自己的子視窗當主視窗
        global _TK
        if _TK is None:
            _TK = tk.Tk()
            _TK.withdraw()
        root = tk.Toplevel(_TK)
        root.withdraw()
        root.iconify = lambda: None
        self.clipboard = []                  # 假剪貼簿：不可以蓋掉使用者正在複製的東西
        root.clipboard_clear = self.clipboard.clear
        root.clipboard_append = self.clipboard.append
        root.clipboard_get = lambda: "".join(self.clipboard)
        return app_module.App(root)

    def tearDown(self):
        if self.gate:
            self.gate.set()
        try:
            self.pump()
            self.app.root.destroy()
        except Exception:
            pass
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
        # 用過的視窗變數要在這裡（主執行緒）回收。測試沒有跑 mainloop，留到下一個測試才被背景執行緒回收的話，每個會卡 1 秒
        self.app = None
        gc.collect()

    # ---- 操作 ----
    def pump(self, until=None, timeout=5):
        """跑事件迴圈，直到條件成立（預設：背景工作都做完）。"""
        until = until or (lambda: not self.app.busy)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.root.update()
            if until():
                self.app.root.update()
                return
            time.sleep(0.01)
        self.fail("等待逾時")

    def record(self, name=None, auto=None, wait=True):
        """錄一場。name=None 代表「不碰名稱欄位」。回傳資料夾。"""
        if name is not None:
            self.app.name_var.set(name)
        if auto:
            self.assertTrue(self.app.start_record(auto_name=auto))
        else:
            self.app.toggle_record()
        self.assertIsNotNone(self.app.rec, "沒有成功開始錄製")
        folder = self.app.rec.folder
        self.app.stop_record()
        if wait:
            self.pump()
        return folder

    def sessions(self):
        return sorted(p.name for p in self.out.iterdir())
