import contextlib
import json
import re
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from app import voices as voices_module
from app.voices import VoiceLibrary, VoiceLibraryFull, Voiceprint, VoiceprintMismatch, VoiceUnlike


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
    assert library.remember("Carol", _print(ALICE), "bob", 0.7)["samples"] == 1
    assert library.entries()[0]["outdated"] is False


def test_nobody_can_move_a_name_towards_their_own_voice_step_by_step(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "alice")
    accepted = []
    for degrees in range(5, 95, 5):
        step = _print(_unit(np.cos(np.radians(degrees)), np.sin(np.radians(degrees)), 0))
        with contextlib.suppress(VoiceUnlike):
            library.remember("Alice", step, "bob", 0.7)
            accepted.append(degrees)
    assert max(accepted) == 45
    _assert_only_alice_is_recognised(library)


def _assert_only_alice_is_recognised(library: VoiceLibrary) -> None:
    [alice] = library.match(library.ranking({"S1": _print(ALICE)}), 0.7).values()
    assert alice.name == "Alice"
    assert library.match(library.ranking({"S1": _print(BOB)}), 0.7) == {}


def test_only_the_samples_that_are_new_count_when_a_voice_is_compared(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "alice")
    known = _print(ALICE, weight=100.0)
    library.remember("Alice", known, "bob", 0.7)
    for number in range(20):
        with pytest.raises(VoiceUnlike) as refused:
            library.remember("Alice", known + _print(_unit(0, 1, number / 100)), "bob", 0.7)
        assert refused.value.owner == "alice"
    _assert_only_alice_is_recognised(library)


def test_later_samples_cannot_push_out_the_ones_that_made_a_voice_alike(tmp_path, monkeypatch):
    monkeypatch.setattr(voices_module, "_MAX_RECORDER_MEMBERS", 6)
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "alice")
    alike = [_unit(1, 0, number / 100) for number in range(1, 20)]
    others = [_unit(0, 1, number / 100) for number in range(2)]
    library.remember("Alice", _print(*alike[:4], weight=60.0) + _print(*others, weight=40.0), "bob", 0.7)
    with pytest.raises(VoiceUnlike):
        library.remember("Alice", _print(*alike[4:8], weight=0.3), "bob", 0.7)
    assert library.remember("Alice", _print(*alike[4:8], weight=60.0), "bob", 0.7)["samples"] == 3
    _assert_only_alice_is_recognised(library)


def test_the_voice_of_the_first_recorder_is_still_recognised_whatever_others_add(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "alice")
    between = [_unit(1, 1, number / 1000) for number in range(100)]
    library.remember("Alice", _print(*between, weight=60.0), "bob", 0.7)
    later = _print(_unit(1, -0.15, 0))
    [match] = library.match(library.ranking({"S1": later}), 0.7).values()
    assert match.name == "Alice"
    assert match.similarity > 0.95


def test_samples_that_would_be_dropped_do_not_count_when_a_voice_is_compared(tmp_path, monkeypatch):
    monkeypatch.setattr(voices_module, "_MAX_RECORDER_MEMBERS", 2)
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("Alice", _print(ALICE), "alice")
    alike = _print(*[_unit(1, 0, number / 100) for number in range(1, 9)])
    with pytest.raises(VoiceUnlike):
        library.remember("Alice", alike + _print(_unit(0, 1, 0), _unit(0, 1, 0.1)), "bob", 0.7)
    _assert_only_alice_is_recognised(library)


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
    bob = set(voices_module._vector_keys(_print(BOB).vectors))
    kept = _print(ALICE, BOB).without(bob)
    assert kept.similarity(_print(ALICE)) == pytest.approx(1.0)
    assert len(kept.weights) == 1
    assert _print(BOB).without(bob) is None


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


def _numbered(first: int, count: int, length: int = 3) -> Voiceprint:
    vectors = np.zeros((count, length), dtype=np.float32)
    vectors[:, 0] = np.arange(first, first + count)
    return Voiceprint(vectors=vectors, weights=np.ones(count, dtype=np.float32))


def _stored(path) -> dict:
    [voice] = json.loads(path.read_text(encoding="utf-8"))["voices"]
    return voice


def _firsts(voice: dict) -> list[int]:
    return [round(vector[0]) for vector in voice["voiceprint"]["vectors"]]


def test_samples_from_one_person_never_push_out_those_of_another(tmp_path):
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    library.remember("小明", _numbered(1000, 100), "alice")
    for turn in range(10):
        library.remember("小明", _numbered(2000 + turn * 32, 32), "bob")
    kept = _firsts(_stored(path))
    assert [value for value in kept if value < 2000] == list(range(1000, 1100))
    bobs = [value for value in kept if value >= 2000]
    assert bobs == list(range(2000 + 320 - len(bobs), 2000 + 320))
    library.remember("小明", _numbered(5000, 100), "alice")
    kept = _firsts(_stored(path))
    assert set(bobs) <= set(kept)
    assert kept[-1] == 5099


def test_a_voice_filled_by_others_takes_no_more_samples(tmp_path, monkeypatch):
    monkeypatch.setattr(voices_module, "_MAX_VOICE_MEMBERS", 8)
    monkeypatch.setattr(voices_module, "_MAX_RECORDER_MEMBERS", 4)
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    library.remember("小明", _numbered(100, 4), "alice")
    library.remember("小明", _numbered(200, 4), "bob")
    with pytest.raises(VoiceLibraryFull, match="小明"):
        library.remember("小明", _numbered(300, 4), "carol")
    assert _firsts(_stored(path)) == [100, 101, 102, 103, 200, 201, 202, 203]
    assert library.remember("小明", _numbered(400, 2), "bob")["samples"] == 3
    assert _firsts(_stored(path)) == [100, 101, 102, 103, 202, 203, 400, 401]


def test_samples_saved_by_older_versions_belong_to_the_owner_of_the_voice(tmp_path):
    path = tmp_path / "voices.json"
    VoiceLibrary(path).remember("小明", _numbered(100, 128), "alice")
    saved = json.loads(path.read_text(encoding="utf-8"))
    del saved["voices"][0]["recorders"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    library = VoiceLibrary(path)
    assert [v["outdated"] for v in library.entries()] == [False]
    for turn in range(6):
        library.remember("小明", _numbered(1000 + turn * 32, 32), "bob")
    assert _firsts(_stored(path))[:128] == list(range(100, 228))


def test_the_library_limits_how_many_voices_a_person_and_everybody_can_store(tmp_path, monkeypatch):
    monkeypatch.setattr(voices_module, "_MAX_OWNER_VOICES", 2)
    monkeypatch.setattr(voices_module, "_MAX_VOICES", 3)
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("甲", _print(ALICE), "alice")
    library.remember("乙", _print(ALICE), "alice")
    with pytest.raises(VoiceLibraryFull, match="你記住的人已達上限 2 位"):
        library.remember("丙", _print(ALICE), "alice")
    assert library.remember("甲", _print(ALICE), "alice")["samples"] == 2
    library.remember("丙", _print(BOB), "bob")
    with pytest.raises(VoiceLibraryFull, match="語者庫已達上限 3 人"):
        library.remember("丁", _print(BOB), "bob")
    assert [v["name"] for v in library.entries()] == ["甲", "乙", "丙"]


def test_the_limit_holds_when_many_requests_arrive_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(voices_module, "_MAX_OWNER_VOICES", 3)
    library = VoiceLibrary(tmp_path / "voices.json")
    refused = []

    def remember(name):
        try:
            library.remember(name, _print(ALICE), "alice")
        except VoiceLibraryFull:
            refused.append(name)

    threads = [threading.Thread(target=remember, args=(f"人{i}",)) for i in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert len(library.entries()) == 3
    assert len(refused) == 9


def test_a_voiceprint_from_another_model_is_refused(tmp_path):
    library = VoiceLibrary(tmp_path / "voices.json")
    library.remember("小明", _print(ALICE), "alice")
    other = _numbered(1, 2, length=5)
    for name in ("小明", "小華"):
        with pytest.raises(VoiceprintMismatch, match="別的聲紋模型"):
            library.remember(name, other, "alice")
    assert library.ranking({"S1": other}) == {"S1": []}
    assert library.closer_voice("小明", other, []) is None


def test_a_library_already_mixed_with_another_model_still_recognises_people(tmp_path, caplog):
    path = tmp_path / "voices.json"
    VoiceLibrary(path).remember("小明", _numbered(1, 2, length=5), "alice")
    library = VoiceLibrary(path)
    library.expect_length(3)
    assert "請重新記住" in caplog.text
    assert [(v["name"], v["outdated"], v["samples"]) for v in library.entries()] == [("小明", True, 0)]
    library.remember("小華", _print(BOB), "alice")
    assert [match.name for match in library.ranking({"S1": _print(BOB)})["S1"]] == ["小華"]
    assert library.remember("小明", _print(ALICE), "alice")["samples"] == 1
    assert {match.name for match in library.ranking({"S1": _print(BOB)})["S1"]} == {"小明", "小華"}


def test_the_same_sample_is_stored_only_once(tmp_path):
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    library.remember("小明", _print(ALICE, BOB, ALICE), "alice")
    assert len(_stored(path)["voiceprint"]["vectors"]) == 2
    library.remember("小明", _print(BOB), "bob")
    again = VoiceLibrary(path).remember("小明", _print(ALICE, _unit(0, 0, 1)), "alice")
    assert again["samples"] == 3
    assert len(_stored(path)["voiceprint"]["vectors"]) == 3
    assert _stored(path)["recorders"] == ["alice"] * 3


def test_stored_numbers_keep_only_the_digits_that_matter(tmp_path):
    path = tmp_path / "voices.json"
    vectors = np.random.default_rng(1).normal(size=(4, 64)).astype(np.float32)
    voiceprint = Voiceprint(vectors / np.linalg.norm(vectors, axis=1, keepdims=True), np.full(4, 12.34, np.float32))
    VoiceLibrary(path).remember("小明", voiceprint, "alice")
    for saved in (_stored(path)["voiceprint"], voiceprint.to_json()):
        text = json.dumps(saved)
        assert max(len(number) for number in re.findall(r"-?0\.\d+", text)) <= len("-0.1234")
        assert saved["weights"] == [12.34] * 4


def test_remembering_one_voice_does_not_encode_the_others_again(tmp_path, monkeypatch):
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    for number in range(20):
        library.remember(f"人{number}", _numbered(number * 100, 32), "alice")
    whole, encoded = path.stat().st_size, []

    def dumps(*args, **kwargs):
        text = json.dumps(*args, **kwargs)
        encoded.append(len(text))
        return text

    monkeypatch.setattr(voices_module, "json", SimpleNamespace(dumps=dumps, loads=json.loads))
    library.remember("人3", _numbered(9000, 1), "alice")
    assert sum(encoded) < whole / 10
    assert [entry["name"] for entry in VoiceLibrary(path).entries()] == [f"人{number}" for number in range(20)]


def test_the_library_limits_how_many_samples_a_person_and_everybody_can_store(tmp_path, monkeypatch):
    monkeypatch.setattr(voices_module, "_MAX_OWNER_MEMBERS", 8, raising=False)
    monkeypatch.setattr(voices_module, "_MAX_MEMBERS", 12, raising=False)
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    library.remember("甲", _numbered(100, 6), "alice")
    with pytest.raises(VoiceLibraryFull, match="你記住的聲音樣本已達上限 8 個"):
        library.remember("乙", _numbered(200, 4), "alice")
    library.remember("乙", _numbered(200, 2), "alice")
    library.remember("甲", _numbered(300, 4), "alice")
    assert _firsts(json.loads(path.read_text(encoding="utf-8"))["voices"][0]) == [104, 105, 300, 301, 302, 303]
    with pytest.raises(VoiceLibraryFull, match="語者庫的聲音樣本已達上限 12 個"):
        library.remember("丙", _numbered(400, 5), "bob")
    library.remember("丙", _numbered(400, 4), "bob")
    assert sum(len(v["recorders"]) for v in json.loads(path.read_text(encoding="utf-8"))["voices"]) == 12


def test_a_library_already_over_the_limits_keeps_everything_and_can_still_be_updated(tmp_path, monkeypatch):
    path = tmp_path / "voices.json"
    library = VoiceLibrary(path)
    for number in range(4):
        library.remember(f"人{number}", _numbered(number * 100, 8), "alice")
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["voices"][1]["note"] = "以後的版本加的欄位"
    saved["voices"][2]["voiceprint"]["vectors"] *= 2
    saved["voices"][2]["voiceprint"]["weights"] *= 2
    saved["voices"][2]["recorders"] *= 2
    path.write_text(json.dumps(saved), encoding="utf-8")
    monkeypatch.setattr(voices_module, "_MAX_OWNER_MEMBERS", 8, raising=False)
    monkeypatch.setattr(voices_module, "_MAX_MEMBERS", 8, raising=False)
    library = VoiceLibrary(path)
    assert len(library.ranking({"S1": _numbered(0, 1)})["S1"]) == 4
    with pytest.raises(VoiceLibraryFull, match="上限 8 個"):
        library.remember("新的人", _numbered(900, 1), "alice")
    library.remember("人0", _numbered(500, 2), "alice")
    kept = json.loads(path.read_text(encoding="utf-8"))["voices"]
    assert [int(vector[0]) for vector in kept[0]["voiceprint"]["vectors"]] == [2, 3, 4, 5, 6, 7, 500, 501]
    assert kept[1:] == saved["voices"][1:]
