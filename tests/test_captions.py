import unittest

from asr_seams.captions import plain, srt, vtt
from asr_seams.models import Word


def sequence(*tokens):
    return [Word(text, 200 * i, 200 * i + 180, "a", i) for i, text in enumerate(tokens)]


class CaptionTests(unittest.TestCase):
    def test_silence(self):
        self.assertEqual(plain([]), "")
        self.assertEqual(srt([]), "")
        self.assertEqual(vtt([]), "WEBVTT\n\n")

    def test_detached_punctuation_and_repetition(self):
        words = sequence("Wait", ",", "wait", "!", '"', "I", "'m", "here", ".", '"', "(now", ")")
        self.assertEqual(plain(words), 'Wait, wait! "I\'m here." (now)')
        self.assertIn(plain(words), srt(words))

    def test_spacing_for_contractions_hyphens_and_cjk(self):
        words = sequence("I", "ca", "n't", "re", "-", "enter", ".", "你", "好", "，", "世界", "！")
        self.assertEqual(plain(words), "I can't re-enter. 你好，世界！")
        self.assertEqual(
            plain(sequence("「", "あ", "り", "が", "とう", "」", "。")), "「ありがとう」。"
        )
        self.assertEqual(plain(sequence("서울", "여행")), "서울 여행")

    def test_curly_quotes_are_distinct_from_an_apostrophe(self):
        words = sequence("They", "said", "‘", "it", "’", "s", "$", "5", "’", "twice", ".")
        self.assertEqual(plain(words), "They said ‘it’s $5’ twice.")

    def test_absolute_timing_and_hour_rollover(self):
        words = [
            Word("one", 3_599_001, 3_600_025, "a", 0),
            Word("two", 90_060_007, 90_060_012, "b", 0),
        ]
        expected = (
            "1\n00:59:59,001 --> 01:00:00,025\none\n\n2\n25:01:00,007 --> 25:01:00,012\ntwo\n"
        )
        self.assertEqual(srt(words), expected)
        self.assertEqual(vtt(words), "WEBVTT\n\n" + expected.replace(",", "."))

    def test_pause_boundary(self):
        words = [
            Word("one", 0, 100, "a", 0),
            Word("two", 899, 1000, "a", 1),
            Word("three", 1800, 2000, "b", 0),
        ]
        self.assertEqual(
            srt(words),
            "1\n00:00:00,000 --> 00:00:01,000\none two\n\n"
            "2\n00:00:01,800 --> 00:00:02,000\nthree\n",
        )

    def test_duration_split_clips_overlap_without_changing_original_times(self):
        words = [Word("Long", 1500, 7500, "a", 1), Word("reply", 7300, 7970, "b", 1)]
        self.assertEqual(
            srt(words),
            "1\n00:00:01,500 --> 00:00:07,300\nLong\n\n2\n00:00:07,300 --> 00:00:07,970\nreply\n",
        )
        self.assertEqual(words[0].end_ms, 7500)

    def test_line_wrap_and_cue_split_preserve_all_words(self):
        words = sequence(*(["something"] * 21))
        blocks = srt(words).strip().split("\n\n")
        self.assertGreater(len(blocks), 1)
        rendered = []
        for block in blocks:
            lines = block.splitlines()[2:]
            self.assertIn(len(lines), (1, 2))
            self.assertTrue(all(line == line.strip() and len(line) <= 42 for line in lines))
            rendered.extend(lines)
        self.assertEqual(" ".join(rendered), plain(words))

    def test_tied_starts_and_long_tokens_do_not_create_empty_cues(self):
        words = [Word("abc" * 30, 0, 3, "a", i) for i in range(4)]
        blocks = srt(words).strip().split("\n\n")
        self.assertEqual(len(blocks), 1)
        self.assertIn("00:00:00,000 --> 00:00:00,003", blocks[0])
        self.assertEqual(" ".join(blocks[0].splitlines()[2:]), plain(words))

    def test_markup_and_embedded_newlines_remain_literal_text(self):
        words = sequence("<i>demo</i>", "&", "-->", "line\n\nbreak")
        self.assertEqual(plain(words), "<i>demo</i> & --> line break")
        for render in (srt, vtt):
            text = render(words)
            self.assertEqual(text.count("-->"), 1)
            self.assertIn("&lt;i&gt;demo&lt;/i&gt; &amp; --&gt; line break", text)
