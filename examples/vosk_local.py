"""Transcribe ASR Seams WAV clips with a locally installed Vosk model."""

import argparse
import json
import math
import re
import wave
from pathlib import Path


def _file(folder: Path, name: object, suffix: str) -> Path:
    # Accept plain filenames only, including when a manifest moves between platforms.
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*", name, re.ASCII | re.IGNORECASE)
        or not name.lower().endswith(suffix)
        or re.match(r"(?:con|prn|aux|nul|com\d|lpt\d)\.", name, re.IGNORECASE)
    ):
        raise ValueError(f"Expected a local {suffix} filename")
    path = folder / name
    if path.is_symlink() or path.resolve().parent != folder:
        raise ValueError(f"Linked paths are unsupported ({name})")
    return path


def _jobs(manifest: Path) -> list[tuple[Path, Path]]:
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("format") != "asr-seams/v1":
        raise ValueError("Expected an asr-seams/v1 manifest")
    clips = data.get("clips")
    if not isinstance(clips, list) or not clips:
        raise ValueError("Expected at least one clip")
    folder = manifest.parent.resolve()
    jobs = []
    seen = set()
    for clip in clips:
        if not isinstance(clip, dict):
            raise TypeError("Invalid clip record")
        audio = _file(folder, clip.get("audio"), ".wav")
        target = _file(folder, clip.get("transcript"), ".json")
        for path in (audio, target):
            if path.name.casefold() in seen:
                raise ValueError(f"Repeated filename {path.name}")
            seen.add(path.name.casefold())
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite {target}")
        if not audio.is_file():
            raise FileNotFoundError(audio)
        jobs.append((audio, target))
    return jobs


def _words(raw: str) -> list[dict]:
    packet = json.loads(raw)
    if not isinstance(packet, dict):
        raise TypeError("Invalid Vosk response")
    if packet.get("text") == "" and "result" not in packet:
        return []  # Vosk can omit the word list for silence.
    words = packet.get("result")
    if not isinstance(words, list) or (packet.get("text") and not words):
        raise ValueError("Expected Vosk word timings for all recognized speech")
    for word in words:
        if (
            not isinstance(word, dict)
            or not isinstance(word.get("word"), str)
            or not word["word"].strip()
            or any(
                type(word.get(key)) not in (int, float) or not math.isfinite(word[key])
                for key in ("start", "end")
            )
            or not 0 <= word["start"] < word["end"]
        ):
            raise ValueError("Invalid Vosk word or timestamp")
    return words


def _transcribe(path: Path, model: object) -> str:
    from vosk import KaldiRecognizer

    with wave.open(str(path), "rb") as audio:
        if (
            audio.getcomptype() != "NONE"
            or audio.getnchannels() != 1
            or audio.getsampwidth() != 2
            or audio.getframerate() != 16000
        ):
            raise ValueError(f"{path.name} requires 16 kHz, mono, 16-bit PCM WAV")
        remaining = audio.getnframes()
        if not remaining:
            raise ValueError(f"Empty clip {path.name}")
        # A fresh recognizer keeps timestamps relative to this clip.
        recognizer = KaldiRecognizer(model, audio.getframerate())
        recognizer.SetWords(True)
        words = []
        while remaining:
            count = min(4000, remaining)
            block = audio.readframes(count)
            if len(block) != count * 2:
                raise ValueError(f"Truncated WAV data in {path.name}")
            if recognizer.AcceptWaveform(block):
                words.extend(_words(recognizer.Result()))
            remaining -= count
        words.extend(_words(recognizer.FinalResult()))
    return json.dumps({"result": words}, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--model", type=Path, required=True, help="Local Vosk model directory")
    args = parser.parse_args()
    if not args.model.is_dir():
        parser.error("--model must point to an existing local Vosk model directory")
    try:
        from vosk import Model
    except ImportError:
        parser.error("Install vosk in your Python environment before running this example")

    try:
        jobs = _jobs(args.manifest)
        model = Model(str(args.model.resolve()))
        outputs = []
        for source, target in jobs:
            print(f"Recognizing {source.name}", flush=True)
            outputs.append((target, _transcribe(source, model)))
        # Finish inference before creating any transcript. A bad later clip leaves
        # the folder ready to retry. Exclusive creation also guards against races.
        for target, content in outputs:
            with target.open("x", encoding="utf-8", newline="\n") as file:
                file.write(content)
        print(f"Wrote {len(outputs)} transcripts")
    except Exception as error:  # noqa: BLE001 - Vosk raises plain Exception for native failures.
        parser.error(str(error))


if __name__ == "__main__":
    main()
