"""語音模型的選單、預估時間與自訂模型。不下載、不連網，也不真的辨識。"""
import json
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from support import AppCase, app_module
import model_ui
import speech_models as sm
import transcribe

GOOD = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")


class Models(AppCase):
    config = {"auto_meeting": False, "model": "small"}

    def setUp(self):
        super().setUp()
        self.addCleanup(sm.CUSTOM.clear)

    def folder(self, name, files=GOOD):
        d = self.dir / name
        d.mkdir()
        for f in files:
            (d / f).write_bytes(b"x")
        return d

    # ---- 預估時間 ----
    def test_estimate_learns_this_computer(self):
        base = sm.BUILTIN["small"].rate
        self.assertEqual(sm.rate("small"), (base, False))
        sm.learn("small", 600, 600 * base * 2)                    # 這台比參考電腦慢一倍
        self.assertEqual((round(sm.rate("small")[0], 3), sm.rate("small")[1]), (round(base * 2, 3), True))
        r, known = sm.rate("medium")                              # 沒用過的跟著換算
        self.assertAlmostEqual(r, sm.BUILTIN["medium"].rate * 2, places=2)
        self.assertFalse(known)
        for spent in (1.0, 1.0, 1.0, 1.0, 50.0):                  # 偶爾一次特別慢（例如電腦睡眠）不影響
            sm.learn("small", 100, 100 * spent)
        self.assertEqual(sm.rate("small")[0], 1.0)
        with mock.patch.object(sm, "_cpu", return_value="另一台"):    # 隨身版換電腦，重新估
            self.assertEqual(sm.rate("small"), (base, False))

    def test_short_audio_and_broken_file_ignored(self):
        sm.learn("small", 30, 300)
        self.assertFalse(sm.SPEED_PATH.exists())
        sm.SPEED_PATH.write_text("壞掉", encoding="utf-8")
        self.assertFalse(sm.rate("small")[1])
        sm.learn("small", 100, 20)
        self.assertEqual(sm.rate("small"), (0.2, True))

    def test_estimate_text(self):
        with mock.patch.object(sm, "rate", return_value=(0.5, True)):
            self.assertEqual([sm.estimate("small", s) for s in (30, 1440, 9000)], ["不到 1 分鐘", "約 12 分鐘", "約 1 小時 15 分"])
        sm.CUSTOM["mine"] = "a/b"
        self.assertEqual(sm.estimate("mine", 3600), "用過一次才知道")

    # ---- 自訂模型 ----
    def test_check_folder(self):
        good = self.folder("faster-whisper-taiwan")
        self.assertEqual(sm.check(f'"{good}"'), ("taiwan", str(good)))
        with self.assertRaisesRegex(ValueError, "原始格式"):
            sm.check(str(self.folder("raw", ("config.json", "model.safetensors"))))
        with self.assertRaisesRegex(ValueError, "tokenizer.json"):
            sm.check(str(self.folder("part", ("model.bin", "config.json", "vocabulary.json"))))
        for bad in ("", "   ", str(self.dir / "沒有這個")):
            with self.assertRaises(ValueError):
                sm.check(bad)
        sm.CUSTOM["taiwan"] = str(good)
        with self.assertRaisesRegex(ValueError, "已經在清單"):
            sm.check(str(good))
        other = self.dir / "別處"
        other.mkdir()
        self.dir, keep = other, self.dir
        name, _ = sm.check(str(self.folder("faster-whisper-taiwan")))     # 同名不覆蓋
        self.dir = keep
        self.assertEqual(name, "taiwan-2")

    def test_check_hugging_face(self):
        api = mock.Mock()
        api.return_value.model_info = lambda repo, timeout: NS(id=repo, siblings=[NS(rfilename=f) for f in GOOD])
        with mock.patch("huggingface_hub.HfApi", api):
            self.assertEqual(sm.check("https://huggingface.co/Someone/faster-whisper-x/tree/main"), ("x", "Someone/faster-whisper-x"))
            with self.assertRaisesRegex(ValueError, "已經在清單"):
                sm.check("Systran/faster-whisper-small")
        with mock.patch("huggingface_hub.HfApi", side_effect=AssertionError("僅本機模式不可以連網")):
            with self.assertRaisesRegex(ValueError, "僅本機模式"):
                sm.check("Someone/faster-whisper-x", offline=True)
        with mock.patch("huggingface_hub.HfApi", side_effect=OSError("斷網")):
            with self.assertRaisesRegex(ValueError, "連不上"):
                sm.check("Someone/faster-whisper-x")

    def test_find_and_download_custom(self):
        sm.CUSTOM.update(here=str(self.folder("m1")), gone=str(self.dir / "搬走了"), web="Someone/faster-whisper-x")
        with mock.patch.object(transcribe, "MODELS_DIR", self.dir / "models"), mock.patch.object(transcribe, "_cached", return_value=None):
            self.assertEqual(transcribe.ensure_model("here"), sm.CUSTOM["here"])
            with self.assertRaisesRegex(RuntimeError, "找不到模型"):
                transcribe.ensure_model("gone")

            def down(repo, local_dir, allow_patterns):
                self.assertEqual(repo, "Someone/faster-whisper-x")
                (self.dir / "models" / "Someone--faster-whisper-x" / "model.bin").write_bytes(b"x")
            with mock.patch("huggingface_hub.snapshot_download", down), mock.patch("huggingface_hub.HfApi", side_effect=OSError):
                path = transcribe.ensure_model("web")
            self.assertEqual(str(transcribe.find_model("web")), path)

    def test_half_downloaded_cache_is_not_ready(self):
        d = self.folder("cache", ("model.bin", "config.json"))
        with mock.patch("huggingface_hub.try_to_load_from_cache", return_value=str(d / "model.bin")):
            self.assertIsNone(transcribe._cached("a/b"))
            (d / "tokenizer.json").write_bytes(b"x")
            self.assertEqual(transcribe._cached("a/b"), d)

    def test_large_v3_without_preprocessor_config(self):
        from faster_whisper.feature_extractor import FeatureExtractor
        for bands in (80, 128):
            m = transcribe._fit_features(NS(model=NS(n_mels=bands), feature_extractor=FeatureExtractor()))
            self.assertEqual(m.feature_extractor.mel_filters.shape[0], bands)

    # ---- 畫面 ----
    def picker(self, act):
        """開啟選單時自動執行 act(視窗)，代替使用者操作。"""
        def show(dialog):
            self.dialogs.append(dialog)
            act(dialog)
            if dialog.winfo_exists():
                dialog.destroy()
            return dialog.result
        self.dialogs = []
        return mock.patch.object(model_ui.ModelPicker, "show", show)

    def meeting(self):
        folder = self.record("驗收")
        self.app.refresh_list(select=folder)
        return folder

    def test_choose_before_transcribing(self):
        folder = self.meeting()
        (folder / "transcript.txt").unlink(missing_ok=True)
        with mock.patch.object(app_module.editor, "probe_duration", return_value=7200):
            with self.picker(lambda d: d.destroy()):                 # 取消：什麼都不做
                self.app.transcribe_selected()
            self.pump()
            self.assertFalse((folder / "transcript.txt").exists())

            def pick(d):
                self.assertEqual(d.picked(), "small")                 # 預設選主視窗的模型
                self.assertIn("小時", d.table.set("medium", "time"))
                d.table.selection_set("medium")
                d.ok()
            with self.picker(pick):
                self.app.transcribe_selected()
            self.pump()
        self.assertTrue((folder / "transcript.txt").exists())
        self.assertEqual((self.used_model, self.app.model_combo.get()), ("medium", "small"))      # 只用在這一場，不改預設

    def test_add_use_and_remove_custom(self):
        path = self.folder("faster-whisper-taiwan")

        def add(d):
            def fill(a):
                a.text.set(str(path))
                a.ok()
                self.pump(lambda: a.result or not a.winfo_exists())
                return a.result
            with mock.patch.object(model_ui.AddModel, "show", fill):
                d.add()
            self.assertEqual((d.picked(), d.table.set("taiwan", "time")), ("taiwan", "用過一次才知道"))
            d.ok()
        with self.picker(add):
            self.app.choose_model()
        self.assertEqual(self.app.model_combo.get(), "taiwan")
        saved = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["model"], saved["custom_models"]), ("taiwan", {"taiwan": str(path)}))
        sm.CUSTOM.clear()
        self.app.root.destroy()
        self.app = self.new_app()                                  # 重新開啟還在
        self.assertEqual(self.app.model_combo.get(), "taiwan")

        def remove(d):
            d.table.selection_set("small")
            d.update_buttons()
            self.assertTrue(d.drop.instate(["disabled"]))              # 內建的不能移除
            d.table.selection_set("taiwan")
            d.update_buttons()
            with mock.patch.object(model_ui.messagebox, "askyesno", return_value=True):
                d.remove()
        with self.picker(remove):
            self.app.choose_model()
        self.assertEqual(self.app.model_combo.get(), "small")
        self.assertTrue((path / "model.bin").exists())                 # 只從清單移除，不刪檔案
        self.assertEqual(json.loads((self.dir / "config.json").read_text(encoding="utf-8"))["custom_models"], {})


if __name__ == "__main__":
    unittest.main()
