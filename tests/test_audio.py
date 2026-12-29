from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from asr_seams.audio import split_wav


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.base / "input recording.wav"
        self.dest = self.base / "clip collection"

    def pcm(self, frames, *, rate=10, channels=1, width=2):
        data = bytes(n % 251 for n in range(frames * channels * width))
        with wave.open(str(self.source), "wb") as stream:
            stream.setframerate(rate)
            stream.setnchannels(channels)
            stream.setsampwidth(width)
            stream.writeframes(data)
        return data

    def split(self, **options):
        before = self.source.read_bytes()
        manifest = split_wav(self.source, self.dest, **options)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(manifest, self.dest / "manifest.json")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"format", "clips"})
        self.assertEqual(data["format"], "asr-seams/v1")
        return data["clips"]

    def test_exact_endpoint_does_not_add_overlap_only_clip(self):
        pcm = self.pcm(560)
        clips = self.split()
        self.assertEqual(
            clips,
            [
                {
                    "id": f"clip-{i:04d}",
                    "audio": f"clip-{i:04d}.wav",
                    "transcript": f"clip-{i:04d}.json",
                    "offset_ms": (i - 1) * 26000,
                    "duration_ms": 30000,
                }
                for i in [1, 2]
            ],
        )
        self.assertEqual(len(list(self.dest.iterdir())), 3)
        for clip, start in zip(clips, [0, 260], strict=True):
            with wave.open(str(self.dest / clip["audio"]), "rb") as audio:
                self.assertEqual(audio.readframes(300), pcm[start * 2 : (start + 300) * 2])

    def test_stereo_frame_boundaries_and_partial_last_clip(self):
        rate = 11025
        pcm = self.pcm(rate * 4 + 1, rate=rate, channels=2, width=3)
        clips = self.split(seconds=2, overlap=1)
        self.assertEqual([c["offset_ms"] for c in clips], [0, 1000, 2000, 3000])
        self.assertEqual([c["duration_ms"] for c in clips], [2000, 2000, 2000, 1001])
        for i, clip in enumerate(clips):
            with wave.open(str(self.dest / clip["audio"]), "rb") as audio:
                self.assertEqual(audio.getnchannels(), 2)
                self.assertEqual(audio.getsampwidth(), 3)
                self.assertEqual(audio.getframerate(), rate)
                raw = audio.readframes(rate * 2)
                self.assertEqual(raw, pcm[i * rate * 6 : (i + 2) * rate * 6])

    def test_no_overlap_odd_byte_chunks_reconstruct_input(self):
        original = self.pcm(12, rate=5, width=1)
        clips = self.split(seconds=1, overlap=0)
        self.assertEqual([c["duration_ms"] for c in clips], [1000, 1000, 400])
        restored = bytearray()
        for clip in clips:
            with wave.open(str(self.dest / clip["audio"]), "rb") as audio:
                restored.extend(audio.readframes(audio.getnframes()))
        self.assertEqual(restored, original)

    def test_short_wav_with_multiple_read_blocks(self):
        original = self.pcm(160)
        with patch("asr_seams.audio._BLOCK_BYTES", 13):
            (clip,) = self.split()
        self.assertEqual(clip["duration_ms"], 16000)
        with wave.open(str(self.dest / clip["audio"]), "rb") as audio:
            self.assertEqual(audio.readframes(audio.getnframes()), original)

    def test_bad_windows_rejected_without_writing(self):
        self.pcm(3)
        for length, overlap in [(0, 0), (1.0, 0), (True, 0), (4, -1), (5, 3), (2, 0.5), (2, True)]:
            with self.subTest(length=length, overlap=overlap), self.assertRaises(ValueError):
                self.split(seconds=length, overlap=overlap)
            self.assertFalse(self.dest.exists())

    def test_malformed_and_empty_wav(self):
        self.source.write_bytes(b"not a wav")
        with self.assertRaises(ValueError):
            self.split()
        self.pcm(0)
        with self.assertRaises(ValueError):
            self.split()
        self.assertFalse(self.dest.exists())

    def test_subchunk_extending_past_container(self):
        self.source.write_bytes(b"RIFF\x0c\x00\x00\x00WAVEJUNK\x10\x00\x00\x00")
        with self.assertRaises(ValueError):
            self.split()
        self.assertFalse(self.dest.exists())

    def test_existing_directory_and_source_preserved(self):
        self.pcm(200)
        before = self.source.read_bytes()
        self.dest.mkdir()
        with self.assertRaises(FileExistsError):
            self.split()
        marker = self.dest / "manifest.json"
        marker.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.split()
        self.assertEqual(marker.read_bytes(), b"keep")
        self.assertEqual(self.source.read_bytes(), before)

    def test_truncation_rolls_back_already_written_clips(self):
        self.pcm(540, channels=2)
        truncated = self.source.read_bytes()[:-2]
        self.source.write_bytes(truncated)
        with self.assertRaisesRegex(ValueError, "Truncated"):
            self.split()
        self.assertEqual(self.source.read_bytes(), truncated)
        self.assertFalse(self.dest.exists())

    def test_manifest_failure_keeps_unrelated_files(self):
        self.pcm(320)

        def fail(*args, **kwargs):
            (self.dest / "unrelated.txt").write_bytes(b"keep")
            raise OSError("simulated disk failure")

        with patch("asr_seams.audio.json.dump", side_effect=fail), self.assertRaises(OSError):
            self.split()
        self.assertEqual(list(self.dest.iterdir()), [self.dest / "unrelated.txt"])
