import json
import tempfile
import unittest
from pathlib import Path

from asr_seams.models import Word
from asr_seams.reader import load_manifest, read_json


def item(start, end, text="word"):
    return {"start": start, "end": end, "word": text}


def clip(name="a", offset=0, duration=1000):
    return {"id": name, "offset_ms": offset, "duration_ms": duration, "transcript": f"{name}.json"}


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = self.base / "manifest.json"
        for name in ("a", "b", "c"):
            self.write(name, {"words": []})

    def write(self, name, data):
        (self.base / f"{name}.json").write_text(json.dumps(data), encoding="utf-8-sig")

    def load(self, *rows):
        self.write("manifest", {"format": "asr-seams/v1", "clips": list(rows) or [clip()]})
        return load_manifest(self.manifest)

    def test_formats_on_one_timeline_with_optional_audio(self):
        self.write("a", {"words": [item(0, 0.9, " First ")], "segments": [{"text": "else"}]})
        self.write(
            "b",
            {
                "segments": [
                    {"words": [item(0, 0.25, "two\t\nwords")]},
                    {"words": [item(0.2505, 0.4, "café")]},
                ]
            },
        )
        self.write("c", {"result": [dict(item(0.1, 1, "end"), conf=0.99)]})
        a, b, c = self.load(dict(clip(), audio="unused.wav"), clip("b", 500), clip("c", 1500))
        self.assertEqual(a.words, (Word("First", 0, 900, "a", 0),))
        self.assertEqual(
            b.words, (Word("two words", 500, 750, "b", 0), Word("café", 751, 900, "b", 1))
        )
        self.assertEqual(c.words, (Word("end", 1600, 2500, "c", 0),))

    def test_explicit_silence(self):
        for key in ("words", "result", "segments"):
            self.write("a", {key: []})
            self.assertEqual(self.load()[0].words, ())

    def test_malformed_json_diagnostics_do_not_repeat_content(self):
        for raw in (
            b'{"secret": 1, "secret": 2}',
            b'{"a":{"secret":1,"secret":2}}',
            b'"secret\xff"',
            b'{"secret":}',
            b"NaN",
            b"-Infinity",
            b"1e500",
        ):
            self.manifest.write_bytes(raw)
            with self.assertRaises(ValueError) as caught:
                read_json(self.manifest)
            self.assertNotIn("secret", str(caught.exception))
            self.assertIn("manifest.json", str(caught.exception))

    def test_missing_word_data_including_untimed_segments(self):
        for data in (
            {"text": "speech"},
            {"segments": [{"text": "speech"}]},
            {"words": None},
            {"result": {}},
            [],
            {"words": [None]},
        ):
            self.write("a", data)
            with self.assertRaises(ValueError):
                self.load()

    def test_invalid_times_or_text_fail_with_location(self):
        for row in (
            item(0.9, 0.8),
            item(0, 1.0001),
            item(-0.0001, 0.9),
            item(0, 0.0001),
            item("0", 1),
            item(False, 1),
            item(0, True),
            item(0, 1, ""),
            item(0, 1, None),
            item(0, 1, "a\0b"),
            item(0, 1, "\ud800"),
        ):
            self.write("a", {"words": [row]})
            with self.assertRaisesRegex(ValueError, "a.json: word 0"):
                self.load()

    def test_tied_and_overlapping_word_times_allowed_but_order_required(self):
        self.write("a", {"words": [item(0.1, 0.5), item(0.1, 0.5), item(0.3, 0.7)]})
        self.assertEqual(len(self.load()[0].words), 3)
        for second in (item(0.05, 0.6), item(0.2, 0.4)):
            self.write("a", {"words": [item(0.1, 0.5), second]})
            with self.assertRaisesRegex(ValueError, "nondecreasing"):
                self.load()

    def test_version_and_clip_fields(self):
        for data in (
            None,
            {},
            {"format": "asr-seams/v1", "clips": []},
            {"format": "asr-seams/v2", "clips": [clip()]},
        ):
            self.write("manifest", data)
            with self.assertRaises(ValueError):
                load_manifest(self.manifest)
        for row in (
            None,
            {},
            clip(offset=-1),
            clip(offset=True),
            clip(duration=0),
            clip(duration=1.5),
            dict(clip(), id=" "),
            dict(clip(), id=4),
        ):
            with self.assertRaises(ValueError):
                self.load(row)

    def test_contiguous_and_half_overlap_valid_but_gaps_and_triple_coverage_rejected(self):
        self.assertEqual(len(self.load(clip(), clip("b", 500), clip("c", 1000))), 3)
        for extra in (
            (clip("b", 500), clip("c", 999)),
            (clip("b", 0),),
            (clip("b", 500, 500),),
            (clip("b", 1001),),
        ):
            with self.assertRaises(ValueError):
                self.load(clip(), *extra)

    def test_duplicate_clip_ids_and_reused_paths_rejected(self):
        for row in (
            dict(clip("b", 500), id="a"),
            dict(clip("b", 500), transcript="A.json"),
            dict(clip("b", 500), audio="A.wav"),
        ):
            with self.assertRaises(ValueError):
                self.load(dict(clip(), audio="a.wav"), row)

    def test_only_plain_sibling_transcripts_accepted(self):
        for filename in (
            "../a.json",
            "sub/a.json",
            r"sub\a.json",
            "C:a.json",
            "/a.json",
            ".json",
            "NUL.json",
            "manifest.json",
            "absent.json",
            "a.txt",
            None,
        ):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                self.load(dict(clip(), transcript=filename))

    def test_linked_transcript_rejected(self):
        try:
            (self.base / "link.json").symlink_to(self.base / "a.json")
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symlinks unavailable: {error}")
        with self.assertRaisesRegex(ValueError, "linked"):
            self.load(dict(clip(), transcript="link.json"))
