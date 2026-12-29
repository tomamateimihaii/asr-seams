"""Text and subtitle rendering on the merged, absolute timeline."""

from collections.abc import Iterator, Sequence
from html import escape

from .models import Word

_LINE = 42
_DURATION_MS = 6_000
_PAUSE_MS = 800
_OPEN = "([{¿¡«“‘「『（【《〈$€£¥"
_CLOSE = ".,!?:;%)]}»”’…，。！？、：；）》」』】〉"
_JOIN = {"'", "-", "‑", "/"}
_SUFFIX = {"d", "ll", "m", "re", "s", "t", "ve"}


def _compact(char: str) -> bool:
    # Han, kana and their common punctuation. Keep spaces in languages such as Korean.
    return (
        "\u3040" <= char <= "\u30ff"
        or "\u3400" <= char <= "\u9fff"
        or "\U00020000" <= char <= "\U000323af"
        or char in "，。！？、：；（）「」『』【】《》〈〉"
    )


def _pieces(words: Sequence[Word]) -> Iterator[tuple[str, int, int]]:
    """Yield breakable units, retaining any space that belongs before each unit."""
    pieces: list[str] = []
    previous = ""
    attach_next = False
    quoted = False
    start = end = 0
    for word in words:
        # Keep a transcript token from injecting line or cue boundaries.
        text = " ".join(word.text.split())
        if not text:
            continue
        closing_quote = text == '"' and quoted
        attached = (
            attach_next
            or closing_quote
            or text[0] in _CLOSE
            or text.startswith(("'", "n't", "n’t"))
            or text in _JOIN
            or (previous == "’" and text.casefold() in _SUFFIX)
        )
        if pieces and not attached:
            yield "".join(pieces), start, end
            pieces = []
        if not pieces:
            start = end = word.start_ms
            if previous and not (_compact(previous) and _compact(text[0])):
                pieces.append(" ")
        pieces.append(text)
        end = max(end, word.end_ms)
        previous = text[-1]
        attach_next = previous in _OPEN or text in _JOIN or (text == '"' and not quoted)
        if text == '"':
            quoted = not quoted
    if pieces:
        yield "".join(pieces), start, end


def plain(words: Sequence[Word]) -> str:
    """Return one line of transcript text, preserving intentional repetitions."""
    return "".join(piece for piece, _, _ in _pieces(words))


def _cues(words: Sequence[Word]) -> Iterator[tuple[int, int, str]]:
    lines: list[str] = []
    start = end = 0
    for piece, left, right in _pieces(words):
        wrap = bool(lines) and len(lines[-1]) + len(piece) > _LINE
        if (
            lines
            and left > start
            and (
                left - end >= _PAUSE_MS
                or max(end, right) - start > _DURATION_MS
                or (wrap and len(lines) == 2)
            )
        ):
            # Neighboring ASR words sometimes overlap. Clip the caption only,
            # leaving the caller's word timings untouched.
            yield start, min(end, left), "\n".join(lines)
            lines = []
        if not lines:
            start, end = left, right
            lines.append(piece.lstrip())
        elif wrap and len(lines) == 1:
            lines.append(piece.lstrip())
        else:
            lines[-1] += piece
        end = max(end, right)
    if lines:
        yield start, end, "\n".join(lines)


def _clock(ms: int, decimal: str) -> str:
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{decimal}{fraction:03}"


def _render(words: Sequence[Word], decimal: str) -> str:
    blocks = []
    for number, (start, end, text) in enumerate(_cues(words), 1):
        times = f"{_clock(start, decimal)} --> {_clock(end, decimal)}"
        blocks.append(f"{number}\n{times}\n{escape(text, quote=False)}\n")
    return "\n".join(blocks)


def srt(words: Sequence[Word]) -> str:
    """Render numbered SubRip cues using millisecond timestamps."""
    return _render(words, ",")


def vtt(words: Sequence[Word]) -> str:
    """Render WebVTT with a header and numbered cues."""
    return "WEBVTT\n\n" + _render(words, ".")
