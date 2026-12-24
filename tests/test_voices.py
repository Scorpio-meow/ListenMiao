import json

import numpy as np
import pytest

from app.voices import VoiceLibrary, Voiceprint


def _unit(*values: float) -> np.ndarray:
    vector = np.asarray(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def _print(*vectors: np.ndarray, weight: float = 10.0) -> Voiceprint:
    return Voiceprint(vectors=np.stack(vectors), weights=np.full(len(vectors), weight, dtype=np.float32))


ALICE = _unit(1, 0, 0)
BOB = _unit(0, 1, 0)


def test_similarity_is_weighted_average_of_pairs():
    assert _print(ALICE).similarity(_print(ALICE)) == pytest.approx(1.0)
    assert _print(ALICE).similarity(_print(BOB)) == pytest.approx(0.0)
    assert _print(ALICE, BOB).similarity(_print(ALICE)) == pytest.approx(0.5)


def test_voiceprint_round_trips_through_json():
    original = _print(ALICE, BOB)
    restored = Voiceprint.from_json(json.loads(json.dumps(original.to_json())))
    assert restored.similarity(original) == pytest.approx(original.similarity(original), abs=1e-3)


def test_remember_adds_samples_and_persists(tmp_path):
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    first = library.remember("Alice", _print(ALICE), "admin")
    second = library.remember("Alice", _print(ALICE), "admin")
    assert first["id"] == second["id"]
    assert second["samples"] == 2
    reloaded = VoiceLibrary(path)
    [entry] = reloaded.entries()
    assert entry["name"] == "Alice"
    assert entry["samples"] == 2
    assert entry["outdated"] is False


def test_match_assigns_each_voice_to_at_most_one_speaker(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "admin")
    library.remember("Bob", _print(BOB), "admin")
    speakers = {
        "S1": _print(_unit(0.9, 0.1, 0)),
        "S2": _print(_unit(0.95, 0.05, 0)),
        "S3": _print(_unit(0.05, 1, 0)),
    }
    matches = library.match(library.ranking(speakers), threshold=0.7)
    assert matches["S2"].name == "Alice"
    assert matches["S3"].name == "Bob"
    assert "S1" not in matches


def test_match_respects_threshold(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "admin")
    assert library.match(library.ranking({"S1": _print(_unit(1, 1, 0))}), threshold=0.8) == {}


def test_outdated_voices_are_listed_but_not_matched(tmp_path):
    path = tmp_path / "voices.json"
    legacy = {"id": "old", "name": "Carol", "samples": 3, "created_at": 1.0, "updated_at": 2.0, "vector": [1, 0, 0]}
    path.write_text(json.dumps({"voices": [legacy]}), encoding="utf-8")
    library = VoiceLibrary(path)
    [entry] = library.entries()
    assert entry["outdated"] is True
    assert entry["samples"] == 0
    assert library.match(library.ranking({"S1": _print(ALICE)}), threshold=0.1) == {}
    assert library.unlike_voice("Carol", _print(BOB), "bob", 0.7) is None
    assert library.remember("Carol", _print(ALICE), "admin")["samples"] == 1
    assert library.entries()[0]["outdated"] is False


def test_delete_removes_only_known_voices(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    voice = library.remember("Alice", _print(ALICE), "admin")
    assert library.delete("missing") is False
    assert library.delete(voice["id"]) is True
    assert library.entries() == []


def test_ranking_lists_every_voice_from_most_to_least_similar(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    alice = library.remember("Alice", _print(ALICE), "admin")
    bob = library.remember("Bob", _print(BOB), "admin")
    [first, second] = library.ranking({"S1": _print(_unit(1, 0.2, 0))})["S1"]
    assert (first.voice_id, second.voice_id) == (alice["id"], bob["id"])
    assert first.similarity > second.similarity


def test_closer_voice_reports_another_person_who_sounds_more_alike(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "admin")
    bob = library.remember("Bob", _print(BOB), "admin")
    mostly_bob = _print(_unit(0.2, 1, 0))
    other, own = library.closer_voice("Alice", mostly_bob, [mostly_bob])
    assert other.voice_id == bob["id"]
    assert other.similarity > own
    assert library.closer_voice("Alice", _print(_unit(1, 0.2, 0)), []) is None
    assert library.closer_voice("Carol", mostly_bob, []) is None


def test_closer_voice_ignores_voices_remembered_from_the_same_recording(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "admin")
    colleague = _print(_unit(0.2, 1, 0))
    library.remember("Bob", colleague, "admin")
    speaker = _print(_unit(0.3, 1, 0))
    assert library.closer_voice("Alice", speaker, []) is not None
    assert library.closer_voice("Alice", speaker, [speaker, colleague]) is None


def test_without_drops_only_the_shared_vectors():
    kept = _print(ALICE, BOB).without([_print(BOB)])
    assert kept.similarity(_print(ALICE)) == pytest.approx(1.0)
    assert len(kept.weights) == 1
    assert _print(BOB).without([_print(BOB)]) is None


def test_a_voice_that_cannot_be_saved_is_not_remembered(tmp_path, monkeypatch):
    from app import voices as voices_module

    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "admin")

    def disk_full(target, text):
        raise OSError("No space left on device")

    monkeypatch.setattr(voices_module, "write_atomic", disk_full)
    with pytest.raises(OSError):
        library.remember("Alice", _print(BOB), "admin")
    with pytest.raises(OSError):
        library.remember("Bob", _print(BOB), "admin")
    assert [(v["name"], v["samples"]) for v in library.entries()] == [("Alice", 1)]


def test_names_saved_by_older_versions_are_cleaned_when_loaded(tmp_path):
    path = tmp_path / "voices.json"
    VoiceLibrary(path).remember("Alice\u3164\u2028", _print(ALICE), "admin")
    assert [v["name"] for v in VoiceLibrary(path).entries()] == ["Alice"]


def test_a_voice_can_be_put_back_to_what_it_was(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    alice = library.remember("Alice", _print(ALICE), "admin")
    before = library.snapshot()
    library.remember("Alice", _print(BOB), "admin")
    bob = library.remember("Bob", _print(BOB), "admin")
    library.restore(alice["id"], before)
    library.restore(bob["id"], before)
    assert [(v["name"], v["samples"]) for v in library.entries()] == [("Alice", 1)]
