"""安裝程式：在暫存路徑與測試用登錄機碼下跑真正的安裝流程（含覆蓋安裝），不影響這台電腦已安裝的版本。"""
import shutil
import tempfile
import unittest
import winreg
import zipfile
from pathlib import Path
from unittest import mock

import support  # noqa: F401  設定匯入路徑
import installer
import winpaths
from version import VERSION


class Install(unittest.TestCase):
    def test_install_and_upgrade(self):
        d = Path(tempfile.mkdtemp(prefix="mr_inst_"))
        self.addCleanup(shutil.rmtree, d, True)
        key = r"Software\MeetingRecorderInstallTest"
        self.addCleanup(lambda: winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key))
        payload = d / "payload.zip"
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr(winpaths.EXE_NAME, b"x")
            z.writestr("_internal/a.txt", "a")
        app = d / "程式" / "MeetingRecorder"
        for p in (mock.patch.object(installer, "PAYLOAD", payload), mock.patch.object(winpaths, "UNINSTALL_KEY", key),
                  mock.patch.object(winpaths, "install_dir", lambda: app),
                  mock.patch.object(winpaths, "shortcut_paths", lambda: [d / "桌面.lnk", d / "選單.lnk"])):
            p.start()
            self.addCleanup(p.stop)
        seen = []
        exe = installer.install(True, seen.append)
        (app / "舊版才有的檔案.txt").write_text("x", encoding="utf-8")
        installer.install(True, seen.append)
        self.assertTrue(exe.exists() and (d / "桌面.lnk").exists() and (d / "選單.lnk").exists())
        self.assertFalse((app / "舊版才有的檔案.txt").exists())
        self.assertEqual(seen[-1], 1.0)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            self.assertEqual(winreg.QueryValueEx(k, "DisplayVersion")[0], VERSION)

    def test_renamed_program_takes_over_old_shortcuts(self):
        """從改名前的版本更新：舊名稱、舊程式檔的捷徑換成新的；別人的同名捷徑不動。"""
        d = Path(tempfile.mkdtemp(prefix="mr_ren_"))
        self.addCleanup(shutil.rmtree, d, True)
        key = r"Software\MeetingRecorderRenameTest"
        self.addCleanup(lambda: winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key))
        payload, app = d / "payload.zip", d / "MeetingRecorder"
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr(winpaths.EXE_NAME, b"new")
        where = {c: d / str(c) for c in (winpaths.CSIDL_DESKTOP, winpaths.CSIDL_PROGRAMS, winpaths.CSIDL_STARTUP)}
        for p in (mock.patch.object(installer, "PAYLOAD", payload), mock.patch.object(winpaths, "UNINSTALL_KEY", key),
                  mock.patch.object(winpaths, "install_dir", lambda: app), mock.patch.object(winpaths, "special_folder", where.get)):
            p.start()
            self.addCleanup(p.stop)
        app.mkdir()
        old_exe, other = app / "MeetingRecorder.exe", d / "other.exe"
        old_exe.write_bytes(b"old")
        other.write_bytes(b"x")
        suffix = f" {winpaths.EDITION}".rstrip()
        old = [w / f"會議錄音工具{suffix}.lnk" for w in where.values()]
        for lnk in old:
            winpaths.make_shortcut(lnk, old_exe, "--minimized" if lnk.parent == where[winpaths.CSIDL_STARTUP] else "")
        foreign = where[winpaths.CSIDL_DESKTOP] / f"Meeting Recorder{suffix}.lnk"
        winpaths.make_shortcut(foreign, other)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "會議錄音工具")
        self.assertEqual(installer.installed_name(), "會議錄音工具")

        exe = installer.install(True, lambda frac: None)
        from win32com.client import Dispatch
        for w in where.values():
            lnk = w / f"{winpaths.APP_NAME}.lnk"
            self.assertTrue(lnk.exists(), lnk)
            s = Dispatch("WScript.Shell").CreateShortcut(str(lnk))
            self.assertEqual(Path(s.TargetPath).name, winpaths.EXE_NAME)
            self.assertEqual(s.Arguments, "--minimized" if w == where[winpaths.CSIDL_STARTUP] else "")
        self.assertEqual([p.name for p in old if p.exists()], [])
        self.assertTrue(foreign.exists() and exe.exists() and not old_exe.exists())
        self.assertEqual(installer.installed_name(), winpaths.APP_NAME)

        for lnk in winpaths.all_shortcuts():          # 解除安裝會刪掉的
            lnk.unlink()
        installer.install(True, lambda frac: None)       # 沒有設定開機自動開啟的人，更新後不可以多出來
        self.assertEqual(list(where[winpaths.CSIDL_STARTUP].iterdir()), [])
        self.assertTrue(foreign.exists())


if __name__ == "__main__":
    unittest.main()
