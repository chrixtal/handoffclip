"""剪輯與會議時間軸資料：另存、直接剪短、舊會議相容（C03）。"""
import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import app_module

editor, session = app_module.editor, app_module.session


class Edit(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="mr_edit_"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.f = self.d / "2026-12-24_0900_測試"
        self.f.mkdir()
        subprocess.run([editor.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=d=20", "-ac", "1", str(self.f / "audio.m4a")],
                       check=True, creationflags=editor.NO_WINDOW)
        (self.f / "transcript.txt").write_text("[00:00:02] 甲\n[00:00:08] 乙\n[00:00:15] 丙\n", encoding="utf-8")

    def meta(self):
        def change(m):
            m.update(source="manual", duration_ms=20000,
                     clips=[{"track": "system", "start_ms": 0, "len_ms": 9000}, {"track": "system", "start_ms": 9000, "len_ms": 11000}],
                     pauses=[{"at_ms": 9000, "seconds": 5}],
                     gaps=[{"track": "mic", "start_ms": 3000, "end_ms": 7000, "reason": "裝置已中斷"},
                           {"track": "mic", "start_ms": 18000, "end_ms": 19000, "reason": "裝置已中斷"}],
                     markers=[{"id": "a", "at_ms": 2000}, {"id": "b", "at_ms": 10000}])
        return session.update(self.f, change)

    def test_export_keeps_original(self):
        old = self.meta()
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.f.iterdir()}
        dest = editor.export_clip(self.f, 5, 15, self.d / "片段")
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.f.iterdir()})
        m = session.load(dest)
        self.assertNotEqual(m["id"], old["id"])
        self.assertEqual((m["clip_of"]["id"], m["clip_of"]["start_ms"], m["duration_ms"]), (old["id"], 5000, 10000))
        self.assertEqual([(g["start_ms"], g["end_ms"]) for g in m["gaps"]], [(0, 2000)])
        self.assertEqual([x["at_ms"] for x in m["markers"]], [5000])
        self.assertEqual([x["at_ms"] for x in m["pauses"]], [4000])
        self.assertEqual([(c["start_ms"], c["len_ms"]) for c in m["clips"]], [(0, 4000), (4000, 6000)])
        self.assertEqual((dest / "transcript.txt").read_text(encoding="utf-8"), "[00:00:03] 乙\n")

    def test_trim_shifts_and_backs_up(self):
        old = self.meta()
        editor.trim_folder(self.f, 5, 15)
        m = session.load(self.f)
        self.assertEqual((m["id"], m["duration_ms"], [x["id"] for x in m["markers"]]), (old["id"], 10000, ["b"]))
        self.assertEqual(session.load(self.f / editor.BACKUP), old)

    def test_legacy_folder_untouched(self):
        """v1.5 以前的會議沒有 meeting.json：讀取、剪輯都不可以自動產生。"""
        self.assertEqual((session.load(self.f)["source"], session.load(self.f)["markers"]), ("legacy", []))
        dest = editor.export_clip(self.f, 5, 15, self.d / "片段")
        editor.trim_folder(self.f, 5, 15)
        self.assertFalse((self.f / session.META).exists() or (dest / session.META).exists())


if __name__ == "__main__":
    unittest.main()
