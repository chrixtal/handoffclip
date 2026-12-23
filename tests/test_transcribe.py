"""逐字稿時間戳校正與僅本機模式（C03、C06）。不載入語音模型。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401  設定匯入路徑
import transcribe


class Times(unittest.TestCase):
    parts = [(29.6, 32.0), (89.6, 91.8), (149.6, 152.1)]

    def test_sentence_after_silence(self):
        """90 秒說的第二句，起點被還原成 31.98（前一段結尾）→ 要校正到 90 秒。"""
        self.assertAlmostEqual(transcribe._fix_start(31.98, 91.5, self.parts), 90.0)
        self.assertAlmostEqual(transcribe._fix_start(91.7, 152.0, self.parts), 150.0)

    def test_normal_sentences_untouched(self):
        for start, end in ((30.0, 31.6), (31.7, 32.0), (90.0, 91.8), (151.9, 152.1), (30.0, 91.0)):
            self.assertEqual(transcribe._fix_start(start, end, self.parts), start)
        self.assertEqual(transcribe._fix_start(1.0, 2.0, []), 1.0)

    def test_merged_lines_are_split(self):
        """相隔一分鐘的兩句被併成一行：各自重新辨識，各有正確時間；一般句子不重跑。"""
        import numpy as np
        from types import SimpleNamespace as NS
        calls = []

        class Model:
            def transcribe(self, audio, **k):
                calls.append(len(audio) / transcribe.SR)
                return iter([NS(text=f"第{len(calls)}句")]), None
        audio = np.zeros(200 * transcribe.SR, np.float32)
        with mock.patch.object(transcribe, "_model", Model()):
            got = transcribe._lines(NS(start=30.0, end=91.7, text="第一句第二句"), audio, self.parts, {})
            self.assertEqual([(round(t), x) for t, x in got], [(30, "第1句"), (90, "第2句")])
            self.assertTrue(all(c < 4 for c in calls))
            calls.clear()
            self.assertEqual(transcribe._lines(NS(start=30.0, end=31.8, text=" 甲 "), audio, self.parts, {}), [(30.0, "甲")])
            self.assertEqual(transcribe._lines(NS(start=31.98, end=91.5, text="乙"), audio, self.parts, {}), [(90.0, "乙")])
            self.assertEqual(calls, [])

    def test_offline_does_not_download(self):
        d = Path(tempfile.mkdtemp(prefix="mr_model_"))
        with mock.patch.object(transcribe, "MODELS_DIR", d), mock.patch.object(transcribe, "OFFLINE", True), \
                mock.patch("faster_whisper.utils.download_model", side_effect=OSError), \
                mock.patch("huggingface_hub.snapshot_download") as down, mock.patch("huggingface_hub.HfApi") as api:
            with self.assertRaisesRegex(RuntimeError, "僅本機模式"):
                transcribe.ensure_model("medium")
        self.assertFalse(down.called or api.called)
        self.assertEqual(list(d.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
