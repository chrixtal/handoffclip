"""標記、問題單、會議紀錄的內容與輸出（C04～C06）。素材都是程式產生的測試影像。"""
import hashlib
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from PIL import Image

from support import app_module

import export_doc
import issue
import markers
import notes

editor, session = app_module.editor, app_module.session


class Docs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="mr_docs_"))
        # 左上角是純紅色塊（代表敏感資訊），其餘是測試圖
        subprocess.run([editor.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=10:d=60", "-f", "lavfi", "-i", "sine=d=60",
                        "-vf", "drawbox=x=0:y=0:w=160:h=90:color=red:t=fill", "-c:v", "libx264", "-preset", "ultrafast", "-g", "20",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "1", str(cls.base / "video.mp4")], check=True, creationflags=editor.NO_WINDOW)
        subprocess.run([editor.FFMPEG, "-v", "error", "-i", str(cls.base / "video.mp4"), "-vn", "-c", "copy", str(cls.base / "audio.m4a")],
                       check=True, creationflags=editor.NO_WINDOW)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, True)

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="mr_doc_"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.f = self.d / "2026-12-24_0900_甲廠驗收"
        self.f.mkdir()
        for n in ("audio.m4a", "video.mp4"):
            shutil.copy2(self.base / n, self.f / n)

    def transcript(self):
        (self.f / "transcript.txt").write_text("[00:00:05] 先看登入畫面\n[00:00:20] 按下存檔會跳錯誤\n[00:00:28] 這個由小陳週五前修好\n[00:00:50] 謝謝大家\n",
                                               encoding="utf-8")

    # ---- C04 ----
    def test_span_truncates_and_tells(self):
        m = markers.new(10000)
        self.assertEqual(markers.span(m, 60000), (0, 25000, "前面少 20 秒（已到開頭）"))
        self.assertEqual(markers.span(markers.new(55000), 60000), (25000, 60000, "後面少 10 秒（已到結尾）"))
        self.assertEqual(markers.span(markers.new(40000), 60000), (10000, 55000, ""))
        s, e, note = markers.span(markers.new(99000), 60000)           # 停止前一刻按下，比成品長一點點
        self.assertEqual((s, e), (30000, 60000))
        self.assertIn("結尾", note)

    def test_more_than_40_markers_kept(self):
        """自動關鍵畫面最多 40 格，人工標記不受影響。"""
        for i in range(60):
            markers.add(self.f, markers.new(i * 1000, text=f"事件{i}"))
        self.assertEqual(len(session.load(self.f)["markers"]), 60)
        md = notes.to_md(self.f)
        self.assertTrue(all(f"事件{i} " in md for i in range(60)))
        data = issue.new(self.f, session.load(self.f)["markers"][59])
        self.assertIsNotNone(export_doc.frame(self.f / "video.mp4", data["image_ms"]))

    def test_same_time_markers_are_separate(self):
        a, b = markers.add(self.f, markers.new(5000)), markers.add(self.f, markers.new(5000))
        markers.change(self.f, a["id"], text="甲")
        markers.remove(self.f, b["id"])
        self.assertEqual([m["text"] for m in session.load(self.f)["markers"]], ["甲"])

    # ---- C05 ----
    def full_issue(self):
        m = markers.add(self.f, markers.new(22000, kind="問題", text="存檔跳錯誤"))
        return dict(issue.new(self.f, m), env="Windows 11\nERP 3.2.1", steps="1. 開啟工單\n2、輸入 <數量>\n按下存檔", expected="存檔成功",
                    actual="跳出錯誤 | 視窗", quote="按下存檔會跳錯誤", owner="小陳")

    def test_issue_without_transcript(self):
        """還沒轉錄也能開單；輸出在別台電腦可以直接開，不夾帶整場原檔，也沒有本機路徑。"""
        data = self.full_issue()
        issue.save(self.f, data)
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.f.glob("*.m*4*")}
        out, warn = issue.export(self.f, data)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["問題單.html", "問題單.md", "畫面.png", "節錄.mp4"])
        away = self.d / "另一台電腦"
        with zipfile.ZipFile(out.with_name(out.name + ".zip")) as z:
            z.extractall(away)
        page = next(away.rglob("問題單.html"))
        html, md = page.read_text(encoding="utf-8"), page.with_suffix(".md").read_text(encoding="utf-8")
        for text in ("存檔跳錯誤", "ERP 3.2.1", "存檔成功", "小陳", "甲廠驗收", "00:00:22"):
            self.assertIn(text, html)
            self.assertIn(text, md)
        self.assertIn("<li>開啟工單</li><li>輸入 &lt;數量&gt;</li><li>按下存檔</li>", html)
        self.assertIn("1. 開啟工單\n2. 輸入 &lt;數量&gt;\n3. 按下存檔", md)
        self.assertIn("待確認", html)                                      # 期限與後續沒填
        for link in re.findall(r'(?:src|href)="([^"]+)"', html) + re.findall(r"\]\(([^)]+)\)", md):
            self.assertTrue(link.startswith("data:image/png") or (page.parent / link).exists(), link[:60])
        everything = b"".join(p.read_bytes() for p in away.rglob("*") if p.is_file())
        for leak in (str(self.d), str(self.d).replace("\\", "/"), "Users", str(Path.home())):
            self.assertNotIn(leak.encode("utf-8"), everything)
        self.assertNotRegex(html, r"https?://")
        self.assertAlmostEqual(editor.probe_duration(page.parent / "節錄.mp4"), 22 + 15, delta=0.3)
        self.assertEqual(warn, ["節錄前面少 8 秒（已到開頭）"])
        self.assertIn("前面少 8 秒", html)
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.f.glob("*.m*4*")})

    def test_reopen_and_no_overwrite(self):
        data = self.full_issue()
        issue.save(self.f, data)
        again = issue.load_all(self.f)[0]
        self.assertEqual((again["id"], again["steps"], again["meeting_id"]), (data["id"], data["steps"], session.load(self.f)["id"]))
        a, _ = issue.export(self.f, again)
        (a / "問題單.md").write_text("人工修改", encoding="utf-8")
        b, _ = issue.export(self.f, again)
        self.assertNotEqual(a, b)
        self.assertEqual((a / "問題單.md").read_text(encoding="utf-8"), "人工修改")

    def test_audio_only(self):
        (self.f / "video.mp4").unlink()
        out, _ = issue.export(self.f, self.full_issue())
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["問題單.html", "問題單.md", "節錄.m4a"])

    # ---- C06 遮蔽 ----
    def test_redaction_removes_pixels(self):
        """遮蔽後：匯出的圖、HTML 內嵌圖都不含原本的內容；影片預設不附。"""
        data = self.full_issue()
        data["boxes"] = [[0, 0, 0.25, 0.25]]
        out, _ = issue.export(self.f, data)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["問題單.html", "問題單.md", "畫面.png", "節錄.m4a"])
        import base64
        html = (out / "問題單.html").read_text(encoding="utf-8")
        embedded = base64.b64decode(re.search(r'data:image/png;base64,([^"]+)"', html)[1])
        self.assertEqual(html.count("data:image"), 1)
        for png in ((out / "畫面.png").read_bytes(), embedded):
            img = Image.open(BytesIO(png))
            self.assertEqual(img.info, {})
            corner = img.convert("RGB").crop((0, 0, 160, 90))
            self.assertEqual(corner.getextrema(), ((0, 0),) * 3)
            thumb = img.convert("RGB").resize((160, 90), Image.LANCZOS).crop((0, 0, 39, 21))
            self.assertLess(max(hi for _, hi in thumb.getextrema()), 30)
        self.assertNotIn("<video", html)
        red = export_doc.frame(self.f / "video.mp4", data["image_ms"]).getpixel((20, 20))
        self.assertGreater(red[0], 200, "測試素材的敏感區應該是紅色")

    # ---- C06 會議紀錄 ----
    def test_notes_from_markers(self):
        self.transcript()
        markers.add(self.f, markers.new(30000, kind="待辦", text="修正存檔錯誤", owner="小陳", due="週五前"))
        markers.add(self.f, markers.new(22000, kind="決議", text="先修存檔再驗收"))
        markers.add(self.f, markers.new(52000, kind="待辦"))
        html, md = notes.to_html(self.f), notes.to_md(self.f)
        self.assertIn("| 修正存檔錯誤 | 小陳 | 週五前 | [00:00:28] 「這個由小陳週五前修好」 |", md)
        self.assertIn("| 先修存檔再驗收 | 待確認 | 待確認 | [00:00:20] 「按下存檔會跳錯誤」 |", md)
        self.assertIn("| 待確認 | 待確認 | 待確認 | [00:00:50] 「謝謝大家」 |", md)
        self.assertLess(md.index("決議事項"), md.index("待辦事項"))
        for text in ("2026-12-24 09:00", "修正存檔錯誤", "「這個由小陳週五前修好」"):
            self.assertIn(text, html)
        self.assertNotRegex(html, r"https?://")
        a, b = notes.export(self.f), notes.export(self.f)
        self.assertNotEqual(a, b)

    def test_notes_without_transcript_or_markers(self):
        self.assertIn("沒有標記", notes.to_md(self.f))
        self.assertFalse((self.f / session.META).exists(), "只是看看不可以動到舊會議")
        markers.add(self.f, markers.new(1000, kind="決議", text="甲"))
        self.assertIn("尚無逐字稿", notes.to_md(self.f))

    def test_trim_moves_issue(self):
        data = self.full_issue()
        issue.save(self.f, data)
        editor.trim_folder(self.f, 20, 40)
        moved = issue.load_all(self.f)[0]
        self.assertEqual((moved["at_ms"], moved["image_ms"], moved["use_image"]), (2000, 2000, True))
        self.assertEqual(session.load(self.f)["markers"][0]["at_ms"], 2000)
        self.assertEqual(issue.load_all(self.f / editor.BACKUP)[0]["at_ms"], 22000)


if __name__ == "__main__":
    unittest.main()
