"""Time-constrained word alignment for adjacent overlapping recognition windows."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from .models import Clip, Word

# Strip only formatting, never signs, decimal points inside numbers or currency.
_EDGE = " \t!?;:\"'“”‘’()[]{}«»。！？、，：；…"
_LIMIT = 512


@dataclass(frozen=True)
class Match:
    left: Word
    right: Word
    kept: str
    shift_ms: int


@dataclass(frozen=True)
class Disagreement:
    id: str
    start_ms: int
    end_ms: int
    left: tuple[Word, ...]
    right: tuple[Word, ...]
    suggested: str
    choice: str | None


@dataclass(frozen=True)
class Transcript:
    words: tuple[Word, ...]
    matches: tuple[Match, ...]
    reviews: tuple[Disagreement, ...]
    input_words: int

    @property
    def unresolved(self) -> int:
        return sum(item.choice is None for item in self.reviews)


def _key(word: Word) -> str:
    text = unicodedata.normalize("NFC", word.text.casefold())
    return text.lstrip(_EDGE).rstrip(_EDGE + ".,") or text


def _pairs(left: list[Word], right: list[Word], tolerance: int) -> list[tuple[int, int]]:
    """Maximize monotone pairs, then minimize total midpoint drift."""
    n, m = len(left), len(right)
    if max(n, m) > _LIMIT:
        raise ValueError(f"Overlap exceeds {_LIMIT} words on one side. Use shorter overlaps.")
    a = list(map(_key, left))
    b = list(map(_key, right))
    # Keep one byte of backtracking state per cell and two rows of scores.
    moves = [bytearray(m + 1) for _ in range(n + 1)]
    previous = [(0, 0)] * (m + 1)
    for i, first in enumerate(left, start=1):
        row = [(0, 0)] * (m + 1)
        for j, second in enumerate(right, start=1):
            row[j], moves[i][j] = (previous[j], 1) if previous[j] >= row[j - 1] else (row[j - 1], 2)
            if a[i - 1] != b[j - 1]:
                continue
            # Adjacent repetitions such as "go go" are two distinct events.
            delta = abs(first.middle - second.middle)
            if delta > tolerance or min(first.end_ms, second.end_ms) <= max(
                first.start_ms, second.start_ms
            ):
                continue
            count, score = previous[j - 1]
            candidate = count + 1, score - delta
            if candidate > row[j]:
                row[j], moves[i][j] = candidate, 3
        previous = row

    matches = []
    i, j = n, m
    while i and j:
        move = moves[i][j]
        if move == 3:
            matches.append((i - 1, j - 1))
        if move in (1, 3):
            i -= 1
        if move in (2, 3):
            j -= 1
    return matches[::-1]


def _review(
    a: list[Word],
    b: list[Word],
    cut: int,
    choices: Mapping[str, str],
) -> tuple[Disagreement, list[Word]]:
    start = min(w.start_ms for w in a + b)
    end = max(w.end_ms for w in a + b)
    if not b:
        suggested = "left"
    elif not a:
        suggested = "right"
    elif max(w.end_ms for w in a) <= b[0].start_ms or max(w.end_ms for w in b) <= a[0].start_ms:
        suggested = "both"
    else:
        suggested = "left" if (start + end) // 2 < cut else "right"
    content = json.dumps([[asdict(w) for w in words] for words in (a, b)], separators=(",", ":"))
    identity = hashlib.sha256(content.encode()).hexdigest()[:20]
    choice = choices.get(identity)
    if choice is not None and choice not in ("left", "right", "both"):
        raise ValueError(f"Invalid choice for {identity}. Use left, right or both.")
    selected = {"left": a, "right": b, "both": a + b}[choice or suggested]
    return Disagreement(identity, start, end, tuple(a), tuple(b), suggested, choice), selected


def join(
    clips: Sequence[Clip],
    *,
    tolerance_ms: int = 350,
    choices: Mapping[str, str] | None = None,
) -> Transcript:
    """Merge validated clips. Keep the two original readings for each unaligned span."""
    if not clips:
        raise ValueError("At least one clip is required")
    if type(tolerance_ms) is not int or tolerance_ms < 0:
        raise ValueError("tolerance_ms must be a nonnegative integer")
    decisions = choices if choices is not None else {}
    output = list(clips[0].words)
    floor = 0
    matches: list[Match] = []
    reviews: list[Disagreement] = []
    for previous, incoming in zip(clips, clips[1:]):
        start, end = incoming.offset_ms, previous.end_ms
        if start == end:
            floor = len(output)
            output.extend(incoming.words)
            continue
        if start > end:
            raise ValueError("Gap between clip windows")
        cut = (start + end) // 2
        # Include words crossing an edge. A split can cut through a word.
        lo = len(output)
        while lo > floor and output[lo - 1].end_ms > start:
            lo -= 1
        hi = 0
        while hi < len(incoming.words) and incoming.words[hi].start_ms < end:
            hi += 1
        a, b = output[lo:], list(incoming.words[:hi])
        pairs = _pairs(a, b, tolerance_ms)
        merged: list[Word] = []
        last_i = last_j = 0
        for i, j in [*pairs, (len(a), len(b))]:
            if last_i != i or last_j != j:
                item, picked = _review(a[last_i:i], b[last_j:j], cut, decisions)
                reviews.append(item)
                merged.extend(picked)
            if i < len(a):
                # Prefer the spelling and timing farther from the cut edge.
                first, second = a[i], b[j]
                word = first if first.middle + second.middle < 2 * cut else second
                matches.append(Match(first, second, word.clip, abs(first.middle - second.middle)))
                merged.append(word)
            last_i, last_j = i + 1, j + 1
        output[lo:] = sorted(merged, key=lambda w: w.start_ms)
        # A long token can touch two different overlap windows. Assign it
        # to the first only, so it cannot merge two disjoint occurrences.
        floor = len(output)
        output.extend(incoming.words[hi:])

    if set(decisions) - {item.id for item in reviews}:
        raise ValueError("A decision no longer matches this input. Generate a fresh review.")
    return Transcript(
        tuple(output), tuple(matches), tuple(reviews), sum(len(c.words) for c in clips)
    )
