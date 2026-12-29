"""Read local, word-timed transcripts and project them onto the source timeline."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from .models import Clip, Word


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("Nonfinite JSON number")
    return value


def read_json(path: Path) -> Any:
    """Read UTF-8 JSON. Avoid including private input in parse diagnostics."""
    path = Path(path)
    try:
        return json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=_object,
            parse_float=_finite,
            parse_constant=_finite,
        )
    except json.JSONDecodeError as error:
        raise ValueError(
            f"{path.name}: invalid JSON at line {error.lineno}, column {error.colno}"
        ) from None
    except (ValueError, RecursionError):
        raise ValueError(
            f"{path.name}: expected UTF-8 JSON with unique keys and finite numbers"
        ) from None


def _rows(data: Any, source: str) -> Iterator[Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{source}: expected an object with word timings")
    # Some tools include top-level words alongside untimed segment text.
    for field in ("words", "result"):
        if field in data:
            if not isinstance(data[field], list):
                raise ValueError(f"{source}: expected a {field} array")
            yield from data[field]
            return
    segments = data.get("segments")
    if not isinstance(segments, list):
        raise ValueError(f"{source}: expected words, result or segments with word timings")
    for number, segment in enumerate(segments):
        if not isinstance(segment, dict) or not isinstance(segment.get("words"), list):
            raise ValueError(f"{source}: missing words array for segment {number}")
        yield from segment["words"]


def _millis(value: object, duration: int, location: str) -> int:
    if type(value) not in (int, float):
        raise ValueError(f"{location}: expected numeric start and end in seconds")
    ms = Decimal(str(value)) * 1000
    if not 0 <= ms <= duration:
        raise ValueError(f"{location}: timestamp outside clip duration")
    return int(ms.to_integral_value(rounding=ROUND_HALF_UP))


def _words(path: Path, clip_id: str, offset: int, duration: int) -> tuple[Word, ...]:
    words: list[Word] = []
    for index, row in enumerate(_rows(read_json(path), path.name)):
        location = f"{path.name}: word {index}"
        if not isinstance(row, dict) or not isinstance(row.get("word"), str):
            raise ValueError(f"{location}: expected a word string")
        text = " ".join(row["word"].split())
        if not text or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", text):
            raise ValueError(f"{location}: expected nonblank text without control characters")
        start = offset + _millis(row.get("start"), duration, location)
        end = offset + _millis(row.get("end"), duration, location)
        if end <= start:
            raise ValueError(f"{location}: expected positive duration after millisecond rounding")
        if words and (start < words[-1].start_ms or end < words[-1].end_ms):
            raise ValueError(f"{location}: start and end times must be nondecreasing")
        words.append(Word(text, start, end, clip_id, index))
    return tuple(words)


def _filename(value: object, suffix: str, location: str) -> str:
    # Block path/drive components and Windows device names on every platform.
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or value != value.strip()
        or re.search(r'[\\/:*?"<>|]', value)
        or not value.lower().endswith(suffix)
        or not value[: -len(suffix)].strip(". ")
        or re.fullmatch(
            r"con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³]",
            value.partition(".")[0].rstrip(),
            re.IGNORECASE,
        )
    ):
        raise ValueError(f"{location}: expected a plain sibling {suffix} filename")
    return value


def load_manifest(path: Path) -> tuple[Clip, ...]:
    """Read a v1 manifest and each sibling transcript. Audio files are optional."""
    path = Path(path)
    data = read_json(path)
    if not isinstance(data, dict) or data.get("format") != "asr-seams/v1":
        raise ValueError("Expected an asr-seams/v1 manifest")
    rows = data.get("clips")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty clips array")
    folder = path.parent.resolve()
    ids: set[str] = set()
    files = {path.name.casefold()}
    clips: list[Clip] = []
    for index, row in enumerate(rows):
        location = f"clip {index}"
        if not isinstance(row, dict):
            raise ValueError(f"{location}: expected a clip object")
        name, offset, duration = row.get("id"), row.get("offset_ms"), row.get("duration_ms")
        if (
            not isinstance(name, str)
            or not name.isprintable()
            or not name
            or name != name.strip()
            or name in ids
        ):
            raise ValueError(f"{location}: expected a unique, nonblank clip id")
        ids.add(name)
        if type(offset) is not int or offset < 0 or type(duration) is not int or duration < 1:
            raise ValueError(f"{location}: expected integer offset_ms >= 0 and duration_ms > 0")
        if clips:
            previous = clips[-1]
            if offset <= previous.offset_ms or offset + duration <= previous.end_ms:
                raise ValueError(f"{location}: offsets and ends must strictly increase")
            if offset > previous.end_ms:
                raise ValueError(f"{location}: gap between clips")
            if len(clips) > 1 and offset < clips[-2].end_ms:
                raise ValueError(f"{location}: triple overlap is unsupported")

        filename = _filename(row.get("transcript"), ".json", location)
        if filename.casefold() in files:
            raise ValueError(f"{location}: repeated transcript filename")
        files.add(filename.casefold())
        if "audio" in row:
            audio = _filename(row["audio"], ".wav", location)
            if audio.casefold() in files:
                raise ValueError(f"{location}: repeated audio filename")
            files.add(audio.casefold())
        transcript = folder / filename
        if transcript.is_symlink() or transcript.resolve().parent != folder:
            raise ValueError(f"{location}: linked transcripts are unsupported")
        if not transcript.is_file():
            raise ValueError(f"{location}: missing transcript {filename}")
        words = _words(transcript, name, offset, duration)
        clips.append(Clip(name, offset, duration, words))
    return tuple(clips)
