import json
from pathlib import Path

import pytest

from app import sessions as sessions_module
from app.identity import ADMIN_ID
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
    session = store.create(ADMIN_ID)
    clock.now += LIFETIME_SECONDS - 1
    assert store.user(session)
    clock.now += 1
    assert not store.user(session)


def test_expired_sessions_are_dropped_on_load(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    old = store.create(ADMIN_ID)
    clock.now += LIFETIME_SECONDS / 2
    fresh = store.create(ADMIN_ID)
    clock.now += LIFETIME_SECONDS / 2
    reloaded = SessionStore(path, TOKEN, clock)
    assert not reloaded.user(old)
    assert reloaded.user(fresh)
    assert len(json.loads(path.read_text(encoding="utf-8"))["sessions"]) == 2
    reloaded.create(ADMIN_ID)
    assert len(json.loads(path.read_text(encoding="utf-8"))["sessions"]) == 2


def test_oldest_sessions_make_room_when_the_store_is_full(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_module, "MAX_SESSIONS", 2)
    clock = _Clock()
    store = SessionStore(tmp_path / "sessions.json", TOKEN, clock)
    first = store.create(ADMIN_ID)
    clock.now += 1
    second = store.create(ADMIN_ID)
    clock.now += 1
    third = store.create(ADMIN_ID)
    assert not store.user(first)
    assert store.user(second)
    assert store.user(third)


def test_removed_session_is_gone_after_a_restart(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    session = store.create(ADMIN_ID)
    assert store.remove(session)
    assert not store.remove(session)
    assert not SessionStore(path, TOKEN, clock).user(session)


def _full_disk(target, text):
    raise OSError("No space left on device")


def test_a_logout_that_cannot_be_saved_still_ends_the_session(tmp_path, monkeypatch):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    ended, other = store.create(ADMIN_ID), store.create(ADMIN_ID)
    with monkeypatch.context() as patched:
        patched.setattr(sessions_module, "write_atomic", _full_disk)
        assert store.remove(ended)
        assert store.user(ended) is None
        assert store.user(other) == ADMIN_ID
        assert SessionStore(path, TOKEN, clock).user(ended) is None
    latest = store.create(ADMIN_ID)
    reopened = SessionStore(path, TOKEN, clock)
    assert [reopened.user(session) for session in (ended, other, latest)] == [None, ADMIN_ID, ADMIN_ID]


def test_a_logout_whose_old_record_cannot_be_deleted_is_reported_and_repeated(tmp_path, monkeypatch):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    session = store.create(ADMIN_ID)

    def in_use(self, missing_ok=False):
        raise PermissionError("檔案使用中")

    with monkeypatch.context() as patched:
        patched.setattr(sessions_module, "write_atomic", _full_disk)
        patched.setattr(Path, "unlink", in_use)
        with pytest.raises(PermissionError):
            store.remove(session)
        assert store.user(session) is None
        with pytest.raises(PermissionError):
            store.remove(session)
    assert SessionStore(path, TOKEN, clock).user(session) == ADMIN_ID
    assert not store.remove(session)
    assert SessionStore(path, TOKEN, clock).user(session) is None


def test_a_login_that_cannot_be_saved_leaves_the_saved_ones(tmp_path, monkeypatch):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    saved = store.create(ADMIN_ID)
    monkeypatch.setattr(sessions_module, "write_atomic", _full_disk)
    assert store.user(store.create(ADMIN_ID)) == ADMIN_ID
    assert SessionStore(path, TOKEN, clock).user(saved) == ADMIN_ID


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
    assert not store.user("anything")
    assert any("無法讀取登入紀錄" in r.getMessage() for r in caplog.records)
    assert store.user(store.create(ADMIN_ID))


def test_store_keeps_its_salt_and_never_writes_the_token(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    session = SessionStore(path, TOKEN, clock).create(ADMIN_ID)
    saved = path.read_text(encoding="utf-8")
    assert TOKEN not in saved
    assert SessionStore(path, TOKEN, clock).user(session)
    assert not SessionStore(path, TOKEN + "x", clock).user(session)


def test_oldest_sessions_dropped_for_room_are_logged(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(sessions_module, "MAX_SESSIONS", 1)
    store = SessionStore(tmp_path / "sessions.json", TOKEN, _Clock())
    store.create(ADMIN_ID)
    with caplog.at_level("INFO", logger="app.sessions"):
        store.create(ADMIN_ID)
    assert any("要重新登入" in r.getMessage() for r in caplog.records)


def test_empty_session_id_is_never_valid(tmp_path):
    store = SessionStore(tmp_path / "sessions.json", TOKEN, _Clock())
    assert not store.user("")
    assert not store.remove("")


def test_other_browsers_can_be_counted_and_logged_out(tmp_path):
    clock = _Clock()
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, clock)
    mine, phone, tablet = store.create(ADMIN_ID), store.create(ADMIN_ID), store.create(ADMIN_ID)
    assert store.count(ADMIN_ID) == 3
    assert store.keep_only(ADMIN_ID, ["", mine]) == 2
    assert store.user(mine)
    assert not store.user(phone)
    assert not SessionStore(path, TOKEN, clock).user(tablet)
    clock.now += LIFETIME_SECONDS
    assert store.count(ADMIN_ID) == 0


def test_logins_made_with_an_older_token_are_not_counted(tmp_path):
    path = tmp_path / "sessions.json"
    old = SessionStore(path, TOKEN, _Clock())
    for _ in range(3):
        old.create(ADMIN_ID)
    changed = SessionStore(path, TOKEN[::-1], _Clock())
    assert changed.count(ADMIN_ID) == 0
    changed.create(ADMIN_ID)
    assert changed.count(ADMIN_ID) == 1


def test_logins_saved_before_the_key_check_existed_stay_valid(tmp_path):
    path = tmp_path / "sessions.json"
    session = SessionStore(path, TOKEN, _Clock()).create(ADMIN_ID)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["key_check"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert SessionStore(path, TOKEN, _Clock()).user(session)


def test_logins_are_counted_and_ended_per_user(tmp_path):
    path = tmp_path / "sessions.json"
    store = SessionStore(path, TOKEN, _Clock())
    laptop, phone = store.create("alice"), store.create("alice")
    other, administrator = store.create("bob"), store.create(ADMIN_ID)
    assert [store.count(user) for user in ("alice", "bob", ADMIN_ID, "nobody")] == [2, 1, 1, 0]
    assert store.keep_only("alice", [laptop, other]) == 1
    reloaded = SessionStore(path, TOKEN, _Clock())
    for current in (store, reloaded):
        assert [current.user(session) for session in (laptop, phone, other, administrator)] == [
            "alice",
            None,
            "bob",
            ADMIN_ID,
        ]
    assert store.keep_only("bob", [laptop]) == 1
    assert store.user(other) is None
    assert store.keep_only("alice", []) == 1
    assert store.keep_only("alice", []) == 0
    assert store.user(administrator) == ADMIN_ID


def test_a_full_store_ends_the_oldest_login_of_whoever_has_the_most(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_module, "MAX_SESSIONS", 4)
    clock = _Clock()
    store = SessionStore(tmp_path / "sessions.json", TOKEN, clock)
    logins = {}
    for name, user in (("admin", ADMIN_ID), ("first", "alice"), ("second", "alice"), ("third", "alice")):
        logins[name] = store.create(user)
        clock.now += 1
    logins["bob"] = store.create("bob")
    assert [name for name, session in logins.items() if store.user(session)] == ["admin", "second", "third", "bob"]
    clock.now += 1
    logins["carol"] = store.create("carol")
    assert [name for name, session in logins.items() if store.user(session)] == ["admin", "third", "bob", "carol"]


def test_logins_saved_before_there_were_users_belong_to_the_administrator(tmp_path):
    path = tmp_path / "sessions.json"
    clock = _Clock()
    session = SessionStore(path, TOKEN, clock).create("alice")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["sessions"] = {key: saved["expires"] for key, saved in data["sessions"].items()}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert SessionStore(path, TOKEN, clock).user(session) == ADMIN_ID
    clock.now += LIFETIME_SECONDS
    assert SessionStore(path, TOKEN, clock).user(session) is None


@pytest.mark.parametrize("saved", [{"user": "alice"}, {"expires": 9e9}, {"user": 7, "expires": 9e9}, True, None])
def test_a_damaged_login_signs_everyone_out(tmp_path, saved):
    path = tmp_path / "sessions.json"
    session = SessionStore(path, TOKEN, _Clock()).create("alice")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["sessions"]["damaged"] = saved
    path.write_text(json.dumps(data), encoding="utf-8")
    assert SessionStore(path, TOKEN, _Clock()).user(session) is None
