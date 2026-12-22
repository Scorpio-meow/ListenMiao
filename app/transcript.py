from __future__ import annotations

import re
from dataclasses import asdict, dataclass

_INVISIBLE_RANGES = (
    (0x00, 0x1F),
    (0x7F, 0x9F),
    (0xAD, 0xAD),
    (0x34F, 0x34F),
    (0x600, 0x605),
    (0x61C, 0x61C),
    (0x6DD, 0x6DD),
    (0x70F, 0x70F),
    (0x890, 0x891),
    (0x8E2, 0x8E2),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x2800, 0x2800),
    (0x3164, 0x3164),
    (0xD800, 0xDFFF),
    (0xFDD0, 0xFDEF),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFFB),
    (0x110BD, 0x110BD),
    (0x110CD, 0x110CD),
    (0x13430, 0x1343F),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
    *((plane + 0xFFFE, plane + 0xFFFF) for plane in range(0, 0x110000, 0x10000)),
)
_INVISIBLE = dict.fromkeys(code for first, last in _INVISIBLE_RANGES for code in range(first, last + 1))
_WHITESPACE = re.compile(r"\s+")


def visible(text: str) -> str:
    return text.translate(_INVISIBLE)


def plain_line(text: str) -> str:
    return " ".join(visible(_WHITESPACE.sub(" ", text)).split())


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str
    speaker: str | None


@dataclass(frozen=True)
class Speaker:
    id: str
    name: str
    seconds: float
    voice_id: str | None
    similarity: float | None


@dataclass(frozen=True)
class Transcript:
    text: str
    segments: list[Segment]
    audio_seconds: float
    processing_seconds: float
    speakers: list[Speaker] | None
    speakers_error: str | None

    def to_dict(self) -> dict:
        return asdict(self)

    def speaker_name(self, speaker_id: str | None) -> str | None:
        return next((s.name for s in self.speakers or [] if s.id == speaker_id), None)

    @classmethod
    def from_dict(cls, data: dict) -> Transcript:
        speakers = data.get("speakers")
        return cls(
            text=data["text"],
            segments=[
                Segment(start=s["start"], end=s["end"], text=s["text"], speaker=s.get("speaker"))
                for s in data["segments"]
            ],
            audio_seconds=data["audio_seconds"],
            processing_seconds=data["processing_seconds"],
            speakers=[Speaker(**s) for s in speakers] if speakers is not None else None,
            speakers_error=data.get("speakers_error"),
        )
