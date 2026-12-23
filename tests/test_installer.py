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
            z.writestr("MeetingRecorder.exe", b"x")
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


if __name__ == "__main__":
    unittest.main()
