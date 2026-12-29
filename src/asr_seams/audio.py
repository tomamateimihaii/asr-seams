"""Frame-aligned PCM WAV clips with absolute offsets for word-level transcription."""

from __future__ import annotations

import json
import os
import struct
import wave
from contextlib import ExitStack, suppress
from pathlib import Path

_BLOCK_BYTES = 256 * 1024


def _discard(path: Path, original: os.stat_result, directory: bool = False) -> None:
    # A different owner may have replaced an output or added a sibling file.
    # Only undo what we created, and never recursively delete a directory.
    with suppress(OSError):
        if os.path.samestat(original, path.lstat()):
            if directory:
                path.rmdir()
            else:
                path.unlink()


def _write_clip(
    source: wave.Wave_read, path: Path, start: int, count: int, rollback: ExitStack
) -> None:
    source.setpos(start)
    frame_size = source.getnchannels() * source.getsampwidth()
    block = max(1, _BLOCK_BYTES // frame_size)
    with path.open("xb") as stream:
        rollback.callback(_discard, path, path.lstat())
        with wave.open(stream, "wb") as target:
            target.setnchannels(source.getnchannels())
            target.setsampwidth(source.getsampwidth())
            target.setframerate(source.getframerate())
            target.setnframes(count)
            while count:
                frames = min(count, block)
                data = source.readframes(frames)
                if len(data) != frames * frame_size:
                    raise ValueError("Truncated WAV data before the declared end")
                target.writeframesraw(data)
                count -= frames


def split_wav(source: Path, destination: Path, *, seconds: int = 30, overlap: int = 4) -> Path:
    """Create a new clip directory and return its manifest path.

    Both settings use whole seconds. Keeping the overlap at most half a clip
    prevents three simultaneous windows. Only the last endpoint needs rounding.
    """
    if type(seconds) is not int or seconds <= 0:
        raise ValueError("seconds must be a positive integer")
    if type(overlap) is not int or overlap < 0 or overlap * 2 > seconds:
        raise ValueError("overlap must be an integer from zero to half the clip length")

    destination = Path(destination)
    manifest = destination / "manifest.json"
    clips: list[dict[str, str | int]] = []
    with ExitStack() as rollback:
        try:
            with Path(source).open("rb") as stream, wave.open(stream, "rb") as audio:
                rate = audio.getframerate()
                total = audio.getnframes()
                size = audio.getnchannels() * audio.getsampwidth()
                if not total:
                    raise ValueError("No complete frames in WAV file")
                if (
                    rate <= 0
                    or audio.getcomptype() != "NONE"
                    or audio.getsampwidth() not in (1, 2, 3, 4)
                    or size > 65535
                    or rate * size > 0xFFFFFFFF
                ):
                    raise ValueError("Expected uncompressed PCM WAV with a valid frame rate")

                destination.mkdir()
                rollback.callback(_discard, destination, destination.lstat(), True)
                start = 0
                while start < total:
                    stop = min(total, start + seconds * rate)
                    name = f"clip-{len(clips) + 1:04d}"
                    path = destination / f"{name}.wav"
                    _write_clip(audio, path, start, stop - start, rollback)
                    offset = start * 1000 // rate
                    clips.append(
                        {
                            "id": name,
                            "audio": path.name,
                            "transcript": f"{name}.json",
                            "offset_ms": offset,
                            "duration_ms": (stop * 1000 + rate - 1) // rate - offset,
                        }
                    )
                    if stop == total:
                        break
                    start = stop - overlap * rate
                if audio.readframes(1):
                    raise ValueError("Incomplete final PCM frame")
        # A WAV subchunk extending outside its RIFF container can raise
        # RuntimeError when the standard library seeks past that chunk.
        except (wave.Error, EOFError, struct.error, RuntimeError) as exc:
            raise ValueError("Expected a complete uncompressed PCM WAV file") from exc

        with manifest.open("x", encoding="utf-8", newline="\n") as output:
            rollback.callback(_discard, manifest, manifest.lstat())
            json.dump({"format": "asr-seams/v1", "clips": clips}, output, indent=2)
            output.write("\n")
        rollback.pop_all()
    return manifest
