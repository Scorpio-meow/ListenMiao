import json

import pytest

from app import sessions as sessions_module
from app.sessions import LIFETIME_SECONDS, SessionStore

TOKEN = "k3Jq9V_x2mL8tR4wZ0pN6sYb"


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def test_session_expires_after_its_lifetime(tmp_path):
    clock = _Clock()
    store = SessionStore(tmp_path / "sessions.json", TOKEN, clock)
    session = store.create()
    clock.now += LIFETIME_SECONDS - 1
    assert store.valid(session)
    clock.now += 1
    assert not store.valid(session)


def test_expired_sessions_are_dropped_on_load(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    old = store.create()
    clock.now += LIFETIME_SECONDS / 2
    fresh = store.create()
    clock.now += LIFETIME_SECONDS / 2
    reloaded = SessionStore(path, TOKEN, clock)
    assert not reloaded.valid(old)
    assert reloaded.valid(fresh)
    assert len(json.loads(path.read_text(encoding="utf-8"))["sessions"]) == 2
    reloaded.create()
    assert len(json.loads(path.read_text(encoding="utf-8"))["sessions"]) == 2


def test_oldest_sessions_make_room_when_the_store_is_full(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_module, "MAX_SESSIONS", 2)
    clock = _Clock()
    store = SessionStore(tmp_path / "sessions.json", TOKEN, clock)
    first = store.create()
    clock.now += 1
    second = store.create()
    clock.now += 1
    third = store.create()
    assert not store.valid(first)
    assert store.valid(second)
    assert store.valid(third)


def test_removed_session_is_gone_after_a_restart(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    session = store.create()
    assert store.remove(session)
    assert not store.remove(session)
    assert not SessionStore(path, TOKEN, clock).valid(session)


def test_logout_that_cannot_be_saved_keeps_the_session(tmp_path, monkeypatch):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    session = store.create()

    def disk_full(target, text):
        raise OSError("No space left on device")

    monkeypatch.setattr(sessions_module, "write_atomic", disk_full)
    with pytest.raises(OSError):
        store.remove(session)
    assert store.valid(session)
    assert SessionStore(path, TOKEN, clock).valid(session)


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '{"abc": "tomorrow"}',
        '{"salt": "zz", "sessions": {}}',
        '{"salt": "00112233445566778899aabbccddeeff", "sessions": {"abc": "tomorrow"}}',
    ],
)
def test_unreadable_store_starts_empty(tmp_path, caplog, content):
    path = tmp_path / "sessions.json"
    path.write_text(content, encoding="utf-8")
    with caplog.at_level("ERROR", logger="app.sessions"):
        store = SessionStore(path, TOKEN, _Clock())
    assert not store.valid("anything")
    assert any("無法讀取登入紀錄" in r.getMessage() for r in caplog.records)
    assert store.valid(store.create())


def test_store_keeps_its_salt_and_never_writes_the_token(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    session = SessionStore(path, TOKEN, clock).create()
    saved = path.read_text(encoding="utf-8")
    assert TOKEN not in saved
    assert SessionStore(path, TOKEN, clock).valid(session)
    assert not SessionStore(path, TOKEN + "x", clock).valid(session)


def test_oldest_sessions_dropped_for_room_are_logged(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(sessions_module, "MAX_SESSIONS", 1)
    store = SessionStore(tmp_path / "sessions.json", TOKEN, _Clock())
    store.create()
    with caplog.at_level("INFO", logger="app.sessions"):
        store.create()
    assert any("要重新登入" in r.getMessage() for r in caplog.records)


def test_empty_session_id_is_never_valid(tmp_path):
    store = SessionStore(tmp_path / "sessions.json", TOKEN, _Clock())
    assert not store.valid("")
    assert not store.remove("")


def test_other_browsers_can_be_counted_and_logged_out(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    mine, phone, tablet = store.create(), store.create(), store.create()
    assert store.count() == 3
    assert store.keep_only(["", mine]) == 2
    assert store.valid(mine)
    assert not store.valid(phone)
    assert not SessionStore(path, TOKEN, clock).valid(tablet)
    clock.now += LIFETIME_SECONDS
    assert store.count() == 0


def test_logins_made_with_an_older_token_are_not_counted(tmp_path):
    path = tmp_path / "sessions.json"
    old = SessionStore(path, TOKEN, _Clock())
    for _ in range(3):
        old.create()
    changed = SessionStore(path, TOKEN[::-1], _Clock())
    assert changed.count() == 0
    changed.create()
    assert changed.count() == 1


def test_logins_saved_before_the_key_check_existed_stay_valid(tmp_path):
    path = tmp_path / "sessions.json"
    session = SessionStore(path, TOKEN, _Clock()).create()
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["key_check"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert SessionStore(path, TOKEN, _Clock()).valid(session)
