from __future__ import annotations

import json
import subprocess
import sys
import unittest
import wave
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from asr_seams import export, plain, prepare
from asr_seams.cli import main
from asr_seams.workflow import demo


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.draft = self.root / "sample draft"
        self.manifest = self.draft / "sample/manifest.json"
        self.approved = self.draft / "example-decisions.json"
        self.final = self.root / "final"

    def cli(self, *args, status=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([*map(str, args), "--json"])
        self.assertEqual(code, status, (out.getvalue(), err.getvalue()))
        if status == 2:
            self.assertEqual(out.getvalue(), "")
            return json.loads(err.getvalue())["error"]
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue())

    def test_installed_module_without_persistent_files(self):
        proc = subprocess.run(
            [sys.executable, "-O", "-m", "asr_seams", "demo", "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        self.assertEqual(
            json.loads(proc.stdout),
            {
                "input_words": 91,
                "output_words": 69,
                "matched_pairs": 21,
                "reviewed_spans": 3,
                "matches_script": True,
            },
        )

    def test_draft_to_review_and_export(self):
        self.cli("demo", self.draft)
        report = self.cli("join", self.manifest, self.final, "--strict", "--review", self.approved)
        self.assertEqual(report["unresolved"], 0)
        self.assertEqual(report["disagreements"], 3)
        self.assertEqual(report["matched_pairs"], 21)
        self.assertIn("new cheers", (self.draft / "transcript.txt").read_text())
        self.assertEqual(
            {p.name for p in self.final.iterdir()},
            {
                "review.json",
                "review.html",
                "transcript.txt",
                "transcript.json",
                "transcript.vtt",
                "transcript.srt",
            },
        )
        for suffix in ("txt", "srt", "vtt"):
            text = (self.final / f"transcript.{suffix}").read_text(encoding="utf-8")
            self.assertIn("new chairs", text)
            self.assertNotIn("cheers", text)
            self.assertEqual(text.count("meeting starts"), 1)
        self.assertIn("00:00:13,000", (self.final / "transcript.srt").read_text())
        self.assertIn("00:00:13.000", (self.final / "transcript.vtt").read_text())
        raw = json.loads((self.final / "transcript.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["stats"], report)
        self.assertEqual(len(raw["words"]), 69)
        chair = next(w for w in raw["words"] if w["text"] == "chairs")
        self.assertEqual((chair["clip"], chair["start_ms"]), ("clip-0003", 14990))
        self.assertEqual(len(raw["matches"]), 21)
        self.assertTrue(all(i["choice"] for i in raw["reviews"]))

    def test_partial_review_strict_preserves_decisions(self):
        demo(self.draft)
        data = json.loads(self.approved.read_text())
        data["items"][0]["choice"] = None
        self.approved.write_text(json.dumps(data))
        result = self.cli(
            "join", self.manifest, self.final, "--review", self.approved, "--strict", status=1
        )
        self.assertEqual(result["unresolved"], 1)
        self.assertEqual(json.loads((self.final / "review.json").read_text()), data)
        self.assertTrue((self.final / "review.html").is_file())

    def test_context_is_visible_and_review_can_be_resumed(self):
        demo(self.draft)
        data = json.loads(self.approved.read_text(encoding="utf-8"))
        conflict = data["items"][1]
        self.assertIn("put the new", conflict["before"])
        self.assertIn("second", conflict["after"])
        data["items"][2]["choice"] = None
        self.approved.write_text(json.dumps(data))
        export(prepare(self.manifest, review=self.approved), self.final)
        saved = self.final / "review.json"
        resumed = prepare(self.manifest, review=saved)
        self.assertEqual(resumed.transcript.unresolved, 1)
        self.assertIn("new chairs", plain(resumed.transcript.words))

    def test_stale_review_refused_even_for_edit_outside_overlap(self):
        demo(self.draft)
        clip = self.manifest.with_name("clip-0001.json")
        raw = json.loads(clip.read_text())
        raw["result"][0]["word"] = "a"
        clip.write_text(json.dumps(raw))
        message = self.cli("join", self.manifest, self.final, "--review", self.approved, status=2)
        self.assertIn("does not match", message)
        self.assertFalse(self.final.exists())

    def test_reject_modified_review_data_and_invalid_choice(self):
        demo(self.draft)
        for field, value in (
            ("tolerance_ms", 0),
            ("source", "wrong"),
            ("items", []),
            ("choice", "neither"),
            ("left", "edited"),
        ):
            data = json.loads(self.approved.read_text())
            target = data if field in data else data["items"][0]
            target[field] = value
            path = self.root / "altered.json"
            path.write_text(json.dumps(data))
            with self.subTest(field=field), self.assertRaises(ValueError):
                prepare(self.manifest, review=path)

    def test_existing_directory_untouched(self):
        demo(self.draft)
        before = (self.draft / "review.json").read_bytes()
        self.cli("join", self.manifest, self.draft, status=2)
        self.assertEqual((self.draft / "review.json").read_bytes(), before)

    def test_output_failure_removes_only_own_files(self):
        demo(self.draft)
        job = prepare(self.manifest)
        original = Path.open

        def fail(path, *args, **kwargs):
            if path.name == "transcript.vtt":
                (self.final / "keep").write_text("unrelated")
                raise OSError("no space")
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", fail), self.assertRaises(OSError):
            export(job, self.final)
        self.assertEqual([p.name for p in self.final.iterdir()], ["keep"])

    def test_pcm_split_to_mixed_recognizers(self):
        path = self.root / "sample.wav"
        with wave.open(str(path), "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            stream.writeframes(bytes(3 * 16000 * 2))
        info = self.cli("split", path, self.draft, "--seconds", 2, "--overlap", 1)
        manifest = Path(info["manifest"])
        a = [{"word": "A", "start": 0, "end": 0.1}, {"word": " test", "start": 1.1, "end": 1.5}]
        b = [
            {"word": "Test", "start": 0.12, "end": 0.52},
            {"word": "run", "start": 1.6, "end": 1.9},
        ]
        (self.draft / "clip-0001.json").write_text(json.dumps({"segments": [{"words": a}]}))
        (self.draft / "clip-0002.json").write_text(json.dumps({"result": b}))
        self.assertEqual(plain(prepare(manifest).transcript.words), "A test run")
        stats = self.cli("join", manifest, self.final, "--strict")
        self.assertEqual(stats["matched_pairs"], 1)
        self.assertEqual(stats["output_words"], 3)
