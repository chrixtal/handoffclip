"""雲端輔助 opt-in 測試：不連網，transport 注入假回應。"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cloud_ai

CFG = {"cloud_enabled": True, "cloud_base_url": "https://example.invalid/v1",
       "cloud_model": "test-model", "cloud_api_key": "test-key-not-real"}
TRANSCRIPT = ("[00:01:02] 我們先看這個案子\n"
              "[00:01:20] I has send the file yesterday\n"
              "[00:02:00] The schedule is very tight this week\n"
              "[00:02:30] 好\n")


class TestOptIn(unittest.TestCase):
    def setUp(self):
        os.environ.pop(cloud_ai.ENV_KEY, None)

    def test_default_off(self):
        with self.assertRaises(cloud_ai.CloudDisabled):
            cloud_ai.translate_speech({}, "你好")

    def test_local_only_blocks_even_when_enabled(self):
        with self.assertRaises(cloud_ai.CloudDisabled):
            cloud_ai.translate_speech(CFG, "你好", local_only=True)

    def test_missing_key_blocks(self):
        with self.assertRaises(cloud_ai.CloudDisabled):
            cloud_ai.translate_speech({**CFG, "cloud_api_key": ""}, "你好")

    def test_env_key_wins(self):
        os.environ[cloud_ai.ENV_KEY] = "env-key"
        try:
            self.assertEqual(cloud_ai.settings(CFG)["api_key"], "env-key")
        finally:
            os.environ.pop(cloud_ai.ENV_KEY, None)


class TestGrammar(unittest.TestCase):
    def setUp(self):
        os.environ.pop(cloud_ai.ENV_KEY, None)

    def test_english_lines_extraction(self):
        lines = cloud_ai.english_lines(TRANSCRIPT)
        self.assertEqual([t for _, t in lines],
                         ["I has send the file yesterday",
                          "The schedule is very tight this week"])
        self.assertEqual(lines[0][0], "00:01:20")

    def test_no_english_no_network(self):
        def boom(s, payload):
            raise AssertionError("不該連網")
        out = cloud_ai.grammar_advice(CFG, "[00:00:01] 全中文逐字稿\n", transport=boom)
        self.assertIn("未送出雲端", out)

    def test_grammar_sends_only_english_with_disclaimer(self):
        seen = {}

        def fake(s, payload):
            seen.update(payload)
            return "| 時間 | 原句 | 修正 | 說明 |"
        out = cloud_ai.grammar_advice(CFG, TRANSCRIPT, transport=fake)
        user = seen["messages"][1]["content"]
        self.assertIn("I has send", user)
        self.assertNotIn("我們先看", user)
        self.assertIn("僅供參考", out)
        self.assertNotIn("test-key", str(seen))


class TestTranslate(unittest.TestCase):
    def setUp(self):
        os.environ.pop(cloud_ai.ENV_KEY, None)

    def test_translate(self):
        out = cloud_ai.translate_speech(
            CFG, "我們下週交付", transport=lambda s, p: "We will deliver next week.")
        self.assertEqual(out, "We will deliver next week.")

    def test_empty_input(self):
        with self.assertRaises(cloud_ai.CloudError):
            cloud_ai.translate_speech(CFG, "  ")


if __name__ == "__main__":
    unittest.main()
