import unittest

from pinyin import pinyin_line


class PinyinTests(unittest.TestCase):
    def test_tone_marks_and_punctuation(self):
        self.assertEqual(pinyin_line("你好，世界！"), "ní hǎo， shì jiè！")

    def test_phrase_disambiguation(self):
        self.assertEqual(pinyin_line("重庆"), "chóng qìng")


if __name__ == "__main__":
    unittest.main()
