import json
import unittest
from html.parser import HTMLParser

from asr_seams.page import review_page


class _Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.scripts = []
        self.tags = []
        self.script = False
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == "script":
            self.script = True
            self.scripts.append("")

    def handle_data(self, data):
        if self.script:
            self.scripts[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = False


def _report():
    return {
        "format": "asr-seams/review-v1",
        "source": "a" * 64,
        "tolerance_ms": 350,
        "items": [
            {
                "id": "span-1",
                "start_ms": 7020,
                "end_ms": 7660,
                "left": "café & tea",
                "right": "",
                "suggested": "left",
                "choice": None,
            }
        ],
    }


class PageTests(unittest.TestCase):
    def test_round_trip_unicode_empty_and_decided_readings(self):
        report = _report()
        report["items"].append(
            {**report["items"][0], "id": "span-2", "left": "你好 👋", "choice": "right"}
        )
        expected = json.dumps(report)
        page = _Page(review_page(report))
        self.assertEqual(len(page.scripts), 2)
        self.assertEqual(json.loads(page.scripts[0]), json.loads(expected))
        self.assertEqual(json.dumps(report), expected)
        self.assertIn(("script", {"id": "review-data", "type": "application/json"}), page.tags)

    def test_transcript_cannot_terminate_script_or_add_markup(self):
        report = _report()
        report["items"][0]["right"] = (
            '</ScRiPt><img src="local" onerror="bad()"><script>bad()</script><!--&\u2028'
        )
        report["items"][0]["id"] = '__REPORT__"></form>'
        page = _Page(review_page(report))
        reference = _Page(review_page(_report()))
        self.assertEqual(page.tags, reference.tags)
        self.assertEqual(page.scripts[1:], reference.scripts[1:])
        self.assertEqual(json.loads(page.scripts[0]), report)
        self.assertNotIn("<", page.scripts[0])
        self.assertNotIn("innerHTML", page.scripts[1])

    def test_empty_report_still_has_offline_controls(self):
        report = dict(_report(), items=[])
        page = _Page(review_page(report))
        self.assertEqual(json.loads(page.scripts[0]), report)
        ids = {attrs.get("id") for _, attrs in page.tags}
        self.assertTrue({"save", "progress", "audio", "items"}.issubset(ids))
        self.assertFalse(any("src" in attrs or "href" in attrs for _, attrs in page.tags))
        policy = next(
            attrs["content"]
            for _, attrs in page.tags
            if attrs.get("http-equiv") == "Content-Security-Policy"
        )
        self.assertIn("default-src 'none'", policy)
        self.assertIn("media-src blob:", policy)

    def test_invalid_nonfinite_report_fails_before_download(self):
        with self.assertRaises(ValueError):
            review_page(dict(_report(), tolerance_ms=float("nan")))
