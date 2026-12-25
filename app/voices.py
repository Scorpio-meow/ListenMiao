from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np

from .files import write_atomic
from .identity import ADMIN_ID
from .transcript import plain_line

log = logging.getLogger(__name__)

_MAX_RECORDER_MEMBERS = 128
_MAX_VOICE_MEMBERS = 256
_MAX_OWNER_VOICES = 200
_MAX_VOICES = 1000
_MAX_OWNER_MEMBERS = 8192
_MAX_MEMBERS = 40960
_VECTOR_DECIMALS = 4
_WEIGHT_DECIMALS = 2


class VoiceLibraryFull(RuntimeError):
    pass


class VoiceprintMismatch(ValueError):
    pass


class VoiceUnlike(ValueError):
    def __init__(self, owner: str, similarity: float) -> None:
        super().__init__(owner, similarity)
        self.owner = owner
        self.similarity = similarity


def _vector_keys(vectors: np.ndarray) -> list[bytes]:
    return [row.tobytes() for row in np.rint(vectors.astype(np.float64) * 10**_VECTOR_DECIMALS).astype(np.int32)]


def _rounded(values: np.ndarray, decimals: int) -> np.ndarray:
    return np.round(values.astype(np.float64), decimals)


@dataclass(frozen=True)
class Voiceprint:
    vectors: np.ndarray
    weights: np.ndarray

    def similarity(self, other: Voiceprint) -> float:
        summed = (self.weights @ self.vectors) @ (other.weights @ other.vectors)
        return float(summed / (self.weights.sum() * other.weights.sum()))

    @property
    def length(self) -> int:
        return self.vectors.shape[-1]

    def only(self, keep: list[int]) -> Voiceprint:
        return Voiceprint(vectors=self.vectors[keep], weights=self.weights[keep])

    def without(self, seen: set[bytes]) -> Voiceprint | None:
        keep = np.array([key not in seen for key in _vector_keys(self.vectors)])
        if not keep.any():
            return None
        return Voiceprint(vectors=self.vectors[keep], weights=self.weights[keep])

    def __add__(self, other: Voiceprint) -> Voiceprint:
        return Voiceprint(
            vectors=np.concatenate([self.vectors, other.vectors]),
            weights=np.concatenate([self.weights, other.weights]),
        )

    def to_json(self) -> dict:
        return {
            "vectors": _rounded(self.vectors, _VECTOR_DECIMALS).tolist(),
            "weights": _rounded(self.weights, _WEIGHT_DECIMALS).tolist(),
        }

    def as_stored(self) -> Voiceprint:
        return Voiceprint(
            vectors=_rounded(self.vectors, _VECTOR_DECIMALS).astype(np.float32),
            weights=_rounded(self.weights, _WEIGHT_DECIMALS).astype(np.float32),
        )

    @classmethod
    def from_json(cls, data: dict) -> Voiceprint:
        return cls(
            vectors=np.asarray(data["vectors"], dtype=np.float32),
            weights=np.asarray(data["weights"], dtype=np.float32),
        )


@dataclass(frozen=True)
class Match:
    voice_id: str
    name: str
    similarity: float


@dataclass(frozen=True)
class _Voice:
    record: dict
    voiceprint: Voiceprint | None
    encoded: bytes

    @classmethod
    def of(cls, record: dict, voiceprint: Voiceprint | None) -> _Voice:
        data = record if voiceprint is None else {**record, "voiceprint": voiceprint.to_json()}
        return cls(record, voiceprint, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    @property
    def id(self) -> str:
        return self.record["id"]

    @property
    def name(self) -> str:
        return self.record["name"]

    @property
    def owner(self) -> str:
        return self.record.get("owner", ADMIN_ID)

    @property
    def length(self) -> int | None:
        return self.voiceprint.length or None if self.voiceprint is not None else None

    @property
    def recorders(self) -> list[str]:
        count = len(self.voiceprint.weights) if self.voiceprint is not None else 0
        recorders = self.record.get("recorders", [])
        return recorders if len(recorders) == count else [self.owner] * count

    @cached_property
    def by_owner(self) -> Voiceprint:
        own = [i for i, who in enumerate(self.recorders) if who == self.owner]
        return self.voiceprint.only(own) if own else self.voiceprint


def _voiceprints_as_arrays(data: dict) -> dict | Voiceprint:
    return Voiceprint.from_json(data) if data.keys() == {"vectors", "weights"} else data


def _load(path: Path) -> list[_Voice]:
    if not path.exists():
        return []
    voices = []
    for stored in json.loads(path.read_text(encoding="utf-8"), object_hook=_voiceprints_as_arrays)["voices"]:
        voiceprint = stored.pop("voiceprint", None)
        voices.append(_Voice.of({**stored, "name": plain_line(stored["name"]) or stored["name"]}, voiceprint))
    return voices


def _usual_length(voices: list[_Voice]) -> int | None:
    lengths = Counter(voice.length for voice in voices if voice.length is not None)
    return lengths.most_common(1)[0][0] if lengths else None


class VoiceLibrary:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._voices = _load(path)
        self._usual_length = _usual_length(self._voices)
        self._model_length: int | None = None

    @property
    def vector_length(self) -> int | None:
        return self._model_length if self._model_length is not None else self._usual_length

    def expect_length(self, length: int) -> None:
        with self._lock:
            if length == self._model_length:
                return
            self._model_length = length
            unusable = sum(voice.length not in (None, length) for voice in self._voices)
        if unusable:
            log.warning("語者庫有 %d 人的聲紋是別的模型產生的，不再用來認人，請重新記住他們的聲音", unusable)

    def _outdated(self, voice: _Voice) -> bool:
        return voice.length is None or voice.length != self.vector_length

    def _save(self, voices: list[_Voice]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        parts = [part for voice in voices for part in (b",", voice.encoded)][1:]
        write_atomic(self._path, b"".join([b'{"voices":[', *parts, b"]}"]))
        self._voices = voices
        self._usual_length = _usual_length(voices)

    def snapshot(self) -> list[_Voice]:
        with self._lock:
            return self._voices

    def restore(self, voice_id: str, before: list[_Voice]) -> None:
        previous = [voice for voice in before if voice.id == voice_id]
        with self._lock:
            self._save([kept for voice in self._voices for kept in (previous if voice.id == voice_id else [voice])])

    def entries(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": v.id,
                    "name": v.name,
                    "samples": 0 if self._outdated(v) else v.record["samples"],
                    "outdated": self._outdated(v),
                    "created_at": v.record["created_at"],
                    "updated_at": v.record["updated_at"],
                    "owner": v.owner,
                }
                for v in self._voices
            ]

    def _known(self) -> list[tuple[str, str, Voiceprint]]:
        with self._lock:
            return [(v.id, v.name, v.voiceprint) for v in self._voices if not self._outdated(v)]

    def ranking(self, voiceprints: dict[str, Voiceprint]) -> dict[str, list[Match]]:
        with self._lock:
            known = [voice for voice in self._voices if not self._outdated(voice)]
        return {
            speaker_id: sorted(
                (
                    Match(
                        voice_id=voice.id,
                        name=voice.name,
                        similarity=max(voiceprint.similarity(voice.voiceprint), voiceprint.similarity(voice.by_owner)),
                    )
                    for voice in known
                    if voice.length == voiceprint.length
                ),
                key=lambda match: match.similarity,
                reverse=True,
            )
            for speaker_id, voiceprint in voiceprints.items()
        }

    def closer_voice(
        self, name: str, voiceprint: Voiceprint, same_recording: Iterable[Voiceprint]
    ) -> tuple[Match, float] | None:
        known = [entry for entry in self._known() if entry[2].length == voiceprint.length]
        own = next(((voice_id, stored) for voice_id, known_name, stored in known if known_name == name), None)
        if own is None:
            return None
        seen = {key for other in same_recording for key in _vector_keys(other.vectors)}
        others = [
            Match(voice_id=voice_id, name=other_name, similarity=voiceprint.similarity(rest))
            for voice_id, other_name, stored in known
            if other_name != name and (rest := stored.without(seen)) is not None
        ]
        if not others:
            return None
        closest = max(others, key=lambda match: match.similarity)
        own_similarity = voiceprint.similarity(own[1])
        if closest.similarity <= own_similarity:
            return None
        log.info(
            "要記進語者庫 %s 的聲紋比較像 %s（相似度 %.3f 對 %.3f）",
            own[0],
            closest.voice_id,
            closest.similarity,
            own_similarity,
        )
        return closest, own_similarity

    @staticmethod
    def match(ranking: dict[str, list[Match]], threshold: float) -> dict[str, Match]:
        candidates = [
            (match.similarity, speaker_id, match.voice_id, match.name)
            for speaker_id, ranked in ranking.items()
            for match in ranked
            if match.similarity >= threshold
        ]
        matches: dict[str, Match] = {}
        taken: set[str] = set()
        for similarity, speaker_id, voice_id, name in sorted(candidates, reverse=True):
            if speaker_id in matches or voice_id in taken:
                continue
            matches[speaker_id] = Match(voice_id=voice_id, name=name, similarity=similarity)
            taken.add(voice_id)
        return matches

    def _require_room(self, owner: str) -> None:
        if len(self._voices) >= _MAX_VOICES:
            raise VoiceLibraryFull(f"語者庫已達上限 {_MAX_VOICES} 人，請先刪除不需要的人")
        if sum(voice.owner == owner for voice in self._voices) >= _MAX_OWNER_VOICES:
            raise VoiceLibraryFull(f"你記住的人已達上限 {_MAX_OWNER_VOICES} 位，請先刪除不需要的人")

    def _room(self, voice: _Voice | None, name: str, others: int, recorder: str, wanted: int) -> int:
        in_voice = min(_MAX_RECORDER_MEMBERS, _MAX_VOICE_MEMBERS - others)
        if in_voice <= 0:
            raise VoiceLibraryFull(f"「{name}」的聲紋已經存滿，而且都是別人記住的，沒辦法再加入")
        replaced = voice.recorders.count(recorder) if voice is not None else 0
        elsewhere = [v.recorders for v in self._voices if v is not voice]
        own_room = _MAX_OWNER_MEMBERS - sum(recorders.count(recorder) for recorders in elsewhere)
        shared_room = _MAX_MEMBERS - sum(map(len, elsewhere)) - others
        room = min(in_voice, max(replaced, min(own_room, shared_room)))
        if room >= min(in_voice, wanted):
            return room
        if own_room < shared_room:
            raise VoiceLibraryFull(f"你記住的聲音樣本已達上限 {_MAX_OWNER_MEMBERS} 個，請先刪除不需要的人")
        raise VoiceLibraryFull(f"語者庫的聲音樣本已達上限 {_MAX_MEMBERS} 個，請先刪除不需要的人")

    def _add_samples(
        self, voice: _Voice | None, name: str, voiceprint: Voiceprint, recorder: str
    ) -> tuple[Voiceprint, list[str]]:
        kept = voice if voice is not None and not self._outdated(voice) else None
        seen = set(_vector_keys(kept.voiceprint.vectors)) if kept is not None else set()
        new = []
        for i, key in enumerate(_vector_keys(voiceprint.vectors)):
            if key not in seen:
                seen.add(key)
                new.append(i)
        recorders = kept.recorders if kept is not None else []
        if not new:
            return kept.voiceprint, recorders
        added = voiceprint.only(new).as_stored()
        room = self._room(voice, name, len(recorders) - recorders.count(recorder), recorder, len(new))
        combined = kept.voiceprint + added if kept is not None else added
        recorders = [*recorders, *[recorder] * len(new)]
        dropped = set([i for i, who in enumerate(recorders) if who == recorder][:-room])
        keep = [i for i in range(len(recorders)) if i not in dropped]
        return combined.only(keep), [recorders[i] for i in keep]

    @staticmethod
    def _require_alike(voice: _Voice, after: Voiceprint, recorders: list[str], recorder: str, threshold: float) -> None:
        added = after.without(set(_vector_keys(voice.voiceprint.vectors)))
        if added is None:
            return
        left = after.only([i for i, who in enumerate(recorders) if who == recorder])
        similarity = min(added.similarity(voice.by_owner), left.similarity(voice.by_owner))
        if similarity < threshold:
            log.info("要記進語者庫 %s 的聲紋和它不像（相似度 %.3f）", voice.id, similarity)
            raise VoiceUnlike(voice.owner, similarity)

    def remember(self, name: str, voiceprint: Voiceprint, owner: str, threshold: float | None = None) -> dict:
        now = time.time()
        with self._lock:
            if self.vector_length not in (None, voiceprint.length):
                raise VoiceprintMismatch(
                    "這段聲紋是別的聲紋模型產生的，不能記進目前的語者庫；請重新辨識這段錄音再記住聲音"
                )
            existing = next((voice for voice in self._voices if voice.name == name), None)
            if existing is None:
                self._require_room(owner)
                record = {"id": secrets.token_hex(16), "name": name, "created_at": now, "owner": owner}
            else:
                record = existing.record
            usable = existing is not None and not self._outdated(existing)
            samples = record["samples"] if usable else 0
            stored, recorders = self._add_samples(existing, name, voiceprint, owner)
            if usable and existing.owner != owner and threshold is not None:
                self._require_alike(existing, stored, recorders, owner, threshold)
            voice = _Voice.of({**record, "samples": samples + 1, "recorders": recorders, "updated_at": now}, stored)
            self._save(
                [voice if v is existing else v for v in self._voices]
                if existing is not None
                else [*self._voices, voice]
            )
            log.info("語者庫記住聲紋 %s（第 %d 次）", voice.id, samples + 1)
            return {"id": voice.id, "name": voice.name, "samples": samples + 1}

    def delete(self, voice_id: str) -> bool:
        with self._lock:
            remaining = [voice for voice in self._voices if voice.id != voice_id]
            if len(remaining) == len(self._voices):
                return False
            self._save(remaining)
            log.info("語者庫刪除聲紋 %s", voice_id)
            return True
