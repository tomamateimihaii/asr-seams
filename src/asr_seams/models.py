"""All times use integer milliseconds on the source recording's timeline."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Word:
    text: str
    start_ms: int
    end_ms: int
    clip: str
    index: int

    @property
    def middle(self) -> int:
        return (self.start_ms + self.end_ms) // 2


@dataclass(frozen=True)
class Clip:
    id: str
    offset_ms: int
    duration_ms: int
    words: tuple[Word, ...]

    @property
    def end_ms(self) -> int:
        return self.offset_ms + self.duration_ms
