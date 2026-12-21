from __future__ import annotations

import re
from dataclasses import asdict, dataclass

_INVISIBLE = re.compile(
    "[\x00-\x1f\x7f-\x9f\u00ad\u0600-\u0605\u061c\u06dd\u070f\u180e\u200b-\u200f\u202a-\u202e"
    "\u2060-\u206f\ufe00-\ufe0f\ufeff\ufff9-\ufffb\ud800-\udfff\U000110bd\U0001d173-\U0001d17a"
    "\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)
_WHITESPACE = re.compile(r"\s+")


def visible(text: str) -> str:
    return _INVISIBLE.sub("", text)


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
