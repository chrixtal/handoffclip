"""擴充掛載點：沒有擴充時一切照常；擴充壞掉也不影響錄製。"""
import sys
import types
import unittest
from unittest import mock

from support import AppCase, app_module

import extensions
import session


class Extensions(AppCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, extensions, "_ext", None)
        self.addCleanup(extensions.errors.clear)

    def test_community_has_no_extension(self):
        with mock.patch.dict(sys.modules):
            sys.modules.pop(extensions.NAME, None)
            self.assertIsNone(extensions.load())
        self.assertEqual(extensions.errors, [])
        self.assertIsNone(extensions.call("menu", None, None))
        bar = self.app.root.nametowidget(self.app.root["menu"])
        labels = [bar.entrycget(i, "label") for i in range(bar.index("end") + 1) if bar.type(i) == "cascade"]
        self.assertEqual(labels, ["設定", "說明"])

    def test_hooks_and_failures(self):
        seen = []

        def broken(app, bar):
            raise RuntimeError("擴充壞了")
        ext = types.SimpleNamespace(menu=broken, ready=lambda app: seen.append("ready"), recorded=lambda app, f: seen.append(f.name))
        self.app.root.destroy()
        with mock.patch.object(extensions, "_ext", ext):
            self.app = self.new_app()
            (self.out / extensions.RESERVED).mkdir(parents=True)
            self.app.name_var.set("甲廠驗收")
            self.app.toggle_record()
            folder = self.app.rec.folder
            self.app.stop_record()
            self.pump()
            self.pump(lambda: len(seen) == 2)
        self.assertEqual(seen, ["ready", folder.name])
        self.assertIn("擴充壞了", extensions.errors[0])
        self.assertEqual([p.name for p in self.app.sessions], [folder.name])        # 保留資料夾不當成會議

    def test_time_after_trims(self):
        data = session.load(self.dir)
        session.crop(data, 10000, 60000)
        session.crop(data, 5000, 20000)
        self.assertEqual(session.moved(data, 18000), 3000)
        self.assertEqual(session.moved(data, 8000, seen=1), 3000)
        self.assertIsNone(session.moved(data, 12000))
        self.assertIsNone(session.moved(data, 40000))


if __name__ == "__main__":
    unittest.main()
