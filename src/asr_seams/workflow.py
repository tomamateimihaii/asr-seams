"""Review exchanges, report generation and the bundled offline rehearsal."""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_left
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .align import Transcript, join
from .audio import _discard
from .captions import plain, srt, vtt
from .models import Clip
from .reader import load_manifest, read_json

_SAMPLE = Path(__file__).parent / "sample"
_SCRIPT = (
    "the next train leaves the station at seven in the morning "
    "please bring the blue folder and the list of names "
    "the meeting starts at nine and ends at ten "
    "we have three questions for the team "
    "first where should we put the new chairs "
    "second when can we open the front door "
    "finally who will call the office after lunch "
    "please check the calendar before you leave today"
)


@dataclass(frozen=True)
class Review:
    transcript: Transcript
    report: dict[str, Any]


def _signature(clips: Sequence[Clip]) -> str:
    fingerprint = hashlib.sha256()
    for clip in clips:
        # Bind decisions even to words outside overlaps. Relocating the files
        # is harmless, while changing times, order, labels or text is material.
        fingerprint.update(json.dumps(asdict(clip), separators=(",", ":")).encode())
        fingerprint.update(b"\n")
    return fingerprint.hexdigest()


def _report(transcript: Transcript, signature: str, tolerance: int) -> dict[str, Any]:
    # Keep nearby draft text visible when a reviewer lacks the original audio.
    # Context is informational and stays fixed across partial review exports.
    words = transcript.words
    starts = [w.start_ms for w in words]

    def nearby(start: int, end: int) -> dict[str, str]:
        begin = bisect_left(starts, start)
        stop = bisect_left(starts, end)
        return {
            "before": plain(words[max(0, begin - 6) : begin]),
            "after": plain(words[stop : stop + 6]),
        }

    return {
        "format": "asr-seams/review-v1",
        "source": signature,
        "tolerance_ms": tolerance,
        "items": [
            {
                "id": item.id,
                "start_ms": item.start_ms,
                "end_ms": item.end_ms,
                "left": plain(item.left),
                "right": plain(item.right),
                **nearby(item.start_ms, item.end_ms),
                "suggested": item.suggested,
                "choice": item.choice,
            }
            for item in transcript.reviews
        ],
    }


def _decisions(data: Any, expected: dict[str, Any]) -> dict[str, str]:
    if (
        not isinstance(data, dict)
        or set(data) != set(expected)
        or not isinstance(data["items"], list)
    ):
        raise ValueError("Expected an ASR Seams review file")
    for key in ("format", "source", "tolerance_ms"):
        if data[key] != expected[key]:
            raise ValueError("Review does not match these transcripts or timing tolerance")
    if len(data["items"]) != len(expected["items"]):
        raise ValueError("Review items missing or added. Change only the choice fields.")
    decisions: dict[str, str] = {}
    for item, original in zip(data["items"], expected["items"], strict=True):
        if (
            not isinstance(item, dict)
            or (item | {"choice": None}) != original
            or "choice" not in item
        ):
            raise ValueError("Review text, timing or order changed. Change only the choice fields.")
        if item["choice"] is not None:
            if item["choice"] not in ("left", "right", "both"):
                raise ValueError("Each choice must be left, right, both or null")
            decisions[item["id"]] = item["choice"]
    return decisions


def prepare(manifest: Path, *, tolerance_ms: int = 350, review: Path | None = None) -> Review:
    """Load word results, align them and optionally apply verified review choices."""
    clips = load_manifest(manifest)
    signature = _signature(clips)
    transcript = join(clips, tolerance_ms=tolerance_ms)
    report = _report(transcript, signature, tolerance_ms)
    if review is not None:
        decisions = _decisions(read_json(review), report)
        transcript = join(clips, tolerance_ms=tolerance_ms, choices=decisions)
        for item in report["items"]:
            item["choice"] = decisions.get(item["id"])
    return Review(transcript, report)


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def summary(transcript: Transcript) -> dict[str, int]:
    return {
        "input_words": transcript.input_words,
        "matched_pairs": len(transcript.matches),
        "disagreements": len(transcript.reviews),
        "unresolved": transcript.unresolved,
        "output_words": len(transcript.words),
    }


def export(review: Review, destination: Path, *, demo_files: bool = False) -> None:
    """Write an exclusive output directory. Original transcript files stay untouched."""
    from .page import review_page

    result = review.transcript
    document = {
        "format": "asr-seams/transcript-v1",
        "source": review.report["source"],
        "tolerance_ms": review.report["tolerance_ms"],
        "stats": summary(result),
        "words": [asdict(word) for word in result.words],
        "matches": [asdict(match) for match in result.matches],
        "reviews": [asdict(item) for item in result.reviews],
    }
    text = plain(result.words)
    files = {
        "transcript.txt": text + "\n" if text else "",
        "transcript.srt": srt(result.words),
        "transcript.vtt": vtt(result.words),
        "transcript.json": _json(document),
        "review.json": _json(review.report),
        "review.html": review_page(review.report),
    }
    if demo_files:
        for path in _SAMPLE.glob("*.json"):
            files["sample/" + path.name] = path.read_text(encoding="utf-8")
        files["example-decisions.json"] = _json(_example_choices(review.report))

    with ExitStack() as rollback:
        destination = Path(destination)
        destination.mkdir()
        rollback.callback(_discard, destination, destination.lstat(), True)
        if demo_files:
            subfolder = destination / "sample"
            subfolder.mkdir()
            rollback.callback(_discard, subfolder, subfolder.lstat(), True)
        for name, body in files.items():
            output = destination / name
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                rollback.callback(_discard, output, output.lstat())
                stream.write(body)
        rollback.pop_all()


def _example_choices(report: dict[str, Any]) -> dict[str, Any]:
    answers = {("where", ""): "left", ("cheers", "chairs"): "right", ("will", ""): "left"}
    items = [item | {"choice": answers[(item["left"], item["right"])]} for item in report["items"]]
    return report | {"items": items}


def demo(destination: Path | None = None) -> dict[str, int | bool]:
    """Check all words against the authored script after applying three human choices."""
    manifest = _SAMPLE / "manifest.json"
    draft = prepare(manifest)
    choices = _decisions(_example_choices(draft.report), draft.report)
    reviewed = join(load_manifest(manifest), choices=choices)
    if reviewed.unresolved or plain(reviewed.words) != _SCRIPT or len(choices) != 3:
        raise RuntimeError("Demo transcript differs from the original script")
    if destination is not None:
        export(draft, destination, demo_files=True)
    return {
        "input_words": draft.transcript.input_words,
        "matched_pairs": len(draft.transcript.matches),
        "reviewed_spans": len(choices),
        "output_words": len(reviewed.words),
        "matches_script": True,
    }
