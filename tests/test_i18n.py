"""多語系：語言檔完整、語言的選擇與退路、換語言後舊資料照常可用，以及每種語言實際開過每個視窗。"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from support import ROOT, AppCase, app_module

import about
import i18n
import issue
import markers
from version import VERSION

HERE = Path(__file__).resolve().parent
CODES = [c for c, _ in i18n.available() if c != i18n.SOURCE]


class Files(unittest.TestCase):
    def test_every_language_is_complete(self):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "translate.py"), "check"], capture_output=True, encoding="utf-8",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertGreaterEqual(len(CODES), 3)

    def test_release_notes_in_every_language(self):
        for c in CODES:
            title, body = about._section(about.LOCALES / f"CHANGELOG.{c}.md", VERSION)
            self.assertTrue(title and body, f"locales/CHANGELOG.{c}.md 沒有 v{VERSION}")
        self.assertIn("介面", about.changelog_section("1.8", i18n.SOURCE)[1])

    def test_ui_text_goes_through_tr(self):
        """視窗文字直接寫中文、忘了用 tr() 的話，其他語言就會漏翻。"""
        bad = []
        for f in ROOT.glob("*.py"):
            if f.name in ("selftest.py", "places.py"):
                continue
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"""\b(text|label|title)=f?["'][^"']*[\u4e00-\u9fff]""", line):
                    bad.append(f"{f.name}:{n} {line.strip()[:80]}")
        self.assertEqual(bad, [])


class Choice(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mr_i18n_"))
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.addCleanup(i18n.use, i18n.LANG)
        self.cfg = self.dir / "config.json"
        p = mock.patch.object(i18n.places, "CONFIG_PATH", self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def choose(self, windows, env=""):
        with mock.patch.dict(os.environ, {i18n.ENV: env}), mock.patch.object(i18n, "windows_locale", lambda: windows):
            return i18n.choose()

    def test_new_install_follows_windows(self):
        for win, want in (("zh-TW", "zh-Hant"), ("zh-HK", "zh-Hant"), ("zh-Hant-TW", "zh-Hant"), ("zh-CN", "zh-Hans"), ("zh-SG", "zh-Hans"),
                          ("ja-JP", "ja"), ("en-US", "en"), ("en-GB", "en"), ("de-DE", "en"), ("", "en")):
            self.assertEqual(self.choose(win), want, win)

    def test_setting_wins_and_old_users_stay(self):
        self.cfg.write_text(json.dumps({"model": "small"}), encoding="utf-8")
        self.assertEqual(self.choose("en-US"), "zh-Hant", "v1.7.1 以前的使用者維持繁體中文")
        self.cfg.write_text(json.dumps({"ui_lang": "ja"}), encoding="utf-8")
        self.assertEqual(self.choose("en-US"), "ja")
        self.assertEqual(self.choose("en-US", env="en"), "en")
        self.cfg.write_text(json.dumps({"ui_lang": "auto"}), encoding="utf-8")
        self.assertEqual(self.choose("ja-JP"), "ja")
        self.cfg.write_text(json.dumps({"ui_lang": "xx"}), encoding="utf-8")
        self.assertEqual(self.choose("ja-JP"), "ja", "語言檔被移除時改用 Windows 的語言")
        self.cfg.write_text("壞掉的設定", encoding="utf-8")
        self.assertEqual(self.choose("en-US"), "en")

    def test_drop_in_language_and_broken_translation(self):
        """使用者把語言檔放進資料夾就會出現；漏翻用英文，欄位寫錯也不會當掉。"""
        (self.dir / "ko.json").write_text(json.dumps({"name": "한국어", "windows": ["ko"], "strings": {
            "知道了": "확인", "已標記 {time}（第 {n} 個）": "{wrong} {n}", "就緒": ""}}, ensure_ascii=False), encoding="utf-8")
        (self.dir / "bad.json").write_text("{", encoding="utf-8")
        with mock.patch.object(i18n, "DIRS", [*i18n.DIRS, self.dir]), mock.patch.dict(i18n._all, clear=True):
            self.assertIn(("ko", "한국어"), i18n.available())
            self.assertEqual(self.choose("ko-KR"), "ko")
            i18n.use("ko")
            self.assertEqual(i18n.tr("知道了"), "확인")
            self.assertEqual(i18n.tr("就緒"), "Ready")
            self.assertIn("00:05", i18n.tr("已標記 {time}（第 {n} 個）", time="00:05", n=3))
            self.assertEqual(i18n.tr("沒有人翻過的句子 {a}", a=1), "沒有人翻過的句子 1")
            i18n.use("bad")
            self.assertEqual(i18n.tr("知道了"), "Got it")

    def test_folder_made_in_another_language_is_reused(self):
        i18n.use("en")
        self.assertEqual(i18n.folder(self.dir, issue.OUT).name, i18n.tr(issue.OUT))
        (self.dir / "問題單").mkdir()
        self.assertEqual(i18n.folder(self.dir, issue.OUT).name, "問題單")
        i18n.use("ja")
        self.assertEqual(i18n.folder(self.dir, issue.OUT).name, "問題單")


class Prompt(AppCase):
    def test_only_an_untouched_prompt_is_replaced(self):
        p = self.dir / "prompt.txt"
        i18n.use("en")
        english = i18n.tr(app_module.SOURCE_PROMPT)
        i18n.use("zh-Hant")
        self.assertNotEqual(english, app_module.DEFAULT_PROMPT)
        p.write_text(english, encoding="utf-8")
        app_module.ensure_prompt()
        self.assertEqual(p.read_text(encoding="utf-8"), app_module.DEFAULT_PROMPT)
        p.write_text("我自己寫的", encoding="utf-8")
        app_module.ensure_prompt()
        self.assertEqual(p.read_text(encoding="utf-8"), "我自己寫的")

    def test_menu_saves_choice_and_offers_restart(self):
        self.app.ui_lang.set("ja")
        with mock.patch.object(self.app, "restart") as restart:
            self.app.change_language()
            self.assertEqual((len(self.asked), restart.called), (1, False))
            self.assertEqual(json.loads((self.dir / "config.json").read_text(encoding="utf-8"))["ui_lang"], "ja")
            self.answer = True
            self.app.ui_lang.set("en")
            self.app.change_language()
            self.assertTrue(restart.called)

    def test_old_transcript_language_setting(self):
        for old, new in (("中文", "zh-Hant"), ("English", "en"), ("自動偵測", "auto"), ("ja", "ja")):
            self.write_config({"lang": old})
            self.assertEqual(app_module.load_config()["lang"], new)


class Windows(unittest.TestCase):
    def test_every_window_in_every_language(self):
        """每種語言各開一個程序，因為語言在載入時就決定。"""
        def run(job):
            code, case = job
            r = subprocess.run([sys.executable, "-B", "i18n_windows.py", f"Windows.{case}"], cwd=HERE, capture_output=True, encoding="utf-8", errors="replace",
                               env={**os.environ, i18n.ENV: code, "PYTHONIOENCODING": "utf-8"})
            return code, case, r
        jobs = [(c, t) for t in ("test_every_window", "test_exports") for c in [*CODES, i18n.SOURCE]]
        with ThreadPoolExecutor(4) as ex:
            for code, case, r in ex.map(run, jobs):
                with self.subTest(lang=code, case=case):
                    self.assertEqual(r.returncode, 0, r.stderr[-6000:])


if __name__ == "__main__":
    unittest.main()
