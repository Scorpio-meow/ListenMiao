import hashlib
import json
import queue
import threading
from dataclasses import replace

import pytest

from app import users as users_module
from app.config import ConfigError
from app.identity import ADMIN, ADMIN_ID, Principal
from app.users import CredentialsChanged, PasswordChecksBusy, User, UserError, UserNotFound, UserStore

TOO_SHORT = "雨後的山路很滑請慢慢走"
PASSWORD = f"{TOO_SHORT}喔"
OTHER_PASSWORD = "tram-Lemon-73-orbit"


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        self.now += 1
        return self.now


def _store(tmp_path) -> UserStore:
    return UserStore(tmp_path / "users.json", _Clock())


def _record(**changes) -> dict:
    return {
        "id": "a1b2",
        "name": "小明",
        "created_at": 1.0,
        "token_hash": "11" * 32,
        "agent_token_hash": None,
        "password": None,
    } | changes


def _save(tmp_path, *records: dict) -> None:
    (tmp_path / "users.json").write_text(json.dumps({"users": list(records)}), encoding="utf-8")


def test_a_new_user_is_found_by_the_token_and_nothing_else(tmp_path):
    store = _store(tmp_path)
    user, token = store.add("小明")
    assert store.by_token(token.encode()) == Principal(user.id, "小明", agent=False)
    assert not store.by_token(token.encode()).admin
    for wrong in (token[:-1], f"{token}x", user.id, user.token_hash, "小明", ""):
        assert store.by_token(wrong.encode()) is None
    assert store.principal(user.id) == Principal(user.id, "小明", agent=False)


def test_every_user_gets_a_different_id_and_token(tmp_path):
    store = _store(tmp_path)
    added = [store.add(name) for name in ("小明", "美玲", "阿德")]
    assert len({user.id for user, _ in added}) == 3
    assert len({token for _, token in added}) == 3
    assert [user.name for user in store.all()] == ["小明", "美玲", "阿德"]


@pytest.mark.parametrize(
    ("typed", "kept"),
    [("  小  明 \n", "小 明"), ("Ａｌｉｃｅ", "Alice"), ("小\u200b明\u202e", "小明"), ("王" * 32, "王" * 32)],
)
def test_names_are_kept_on_one_visible_line(tmp_path, typed, kept):
    user, _ = _store(tmp_path).add(typed)
    assert user.name == kept


@pytest.mark.parametrize("name", ["", "   ", "\u200b\u3164", "王" * 33])
def test_blank_and_overlong_names_are_refused(tmp_path, name):
    store = _store(tmp_path)
    with pytest.raises(UserError, match="帳號"):
        store.add(name)
    assert store.all() == []


@pytest.mark.parametrize("name", ["admin", "ADMIN", "ａｄｍｉｎ", "ad\u200bmin", " 管理員 "])
def test_nobody_can_take_the_name_of_the_administrator(tmp_path, name):
    store = _store(tmp_path)
    with pytest.raises(UserError, match="已經有人用這個帳號"):
        store.add(name)
    assert store.all() == []


@pytest.mark.parametrize("name", ["Alice", "alice", "ＡＬＩＣＥ", " Ali\u200bce "])
def test_names_that_look_the_same_belong_to_one_user(tmp_path, name):
    store = _store(tmp_path)
    store.add("Alice")
    with pytest.raises(UserError, match="已經有人用這個帳號"):
        store.add(name)
    assert len(store.all()) == 1


def test_the_number_of_users_is_limited_until_someone_is_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(users_module, "MAX_USERS", 2)
    store = _store(tmp_path)
    first, _ = store.add("小明")
    store.add("美玲")
    with pytest.raises(UserError, match="最多 2 位"):
        store.add("阿德")
    store.delete(first.id)
    store.add("阿德")
    assert [user.name for user in store.all()] == ["美玲", "阿德"]


def test_a_deleted_user_loses_every_way_in_and_frees_the_name(tmp_path):
    store = _store(tmp_path)
    user, token = store.add("小明")
    agent = store.renew_agent_token(user)
    store.set_password(user, PASSWORD, keep_token=True)
    store.delete(user.id)
    assert store.by_token(token.encode()) is None
    assert store.by_token(agent.encode()) is None
    assert store.by_password("小明", PASSWORD) is None
    assert store.principal(user.id) is None
    with pytest.raises(UserNotFound):
        store.renew_token(user, keep_password=True)
    again, _ = store.add("小明")
    assert again.id != user.id


def test_a_reset_replaces_the_token_and_clears_the_password_and_agent_token(tmp_path):
    store = _store(tmp_path)
    user, old = store.add("小明")
    agent = store.renew_agent_token(user)
    store.set_password(user, PASSWORD, keep_token=True)
    changed, new = store.reset(user.id)
    assert (changed.id, changed.name, changed.created_at) == (user.id, user.name, user.created_at)
    assert (changed.password, changed.agent_token_hash) == (None, None)
    assert store.by_token(old.encode()) is None
    assert store.by_token(agent.encode()) is None
    assert store.by_password("小明", PASSWORD) is None
    assert store.by_token(new.encode()) == Principal(user.id, "小明", agent=False)


@pytest.mark.parametrize("keep_password", [True, False])
def test_a_renewed_token_ends_the_agent_token_and_an_unconfirmed_password(tmp_path, keep_password):
    store = _store(tmp_path)
    user, old = store.add("小明")
    agent = store.renew_agent_token(user)
    store.set_password(user, PASSWORD, keep_token=True)
    new = store.renew_token(store.get(user.id), keep_password=keep_password)
    assert store.by_token(old.encode()) is None
    assert store.by_token(agent.encode()) is None
    assert store.by_token(new.encode()).id == user.id
    assert (store.by_password("小明", PASSWORD) is not None) is keep_password


def test_a_changed_password_ends_the_tokens_that_did_not_confirm_it(tmp_path):
    store = _store(tmp_path)
    user, token = store.add("小明")
    agent = store.renew_agent_token(user)
    assert store.set_password(user, PASSWORD, keep_token=True) is None
    assert store.by_token(agent.encode()).agent
    assert store.set_password(store.get(user.id), OTHER_PASSWORD, keep_token=True) is None
    assert store.by_token(agent.encode()) is None
    assert store.by_token(token.encode()).id == user.id
    renewed = store.set_password(store.get(user.id), PASSWORD, keep_token=False)
    assert store.by_token(token.encode()) is None
    assert store.by_token(renewed.encode()).id == user.id


def test_overlong_secrets_are_refused_before_they_are_normalized(tmp_path, monkeypatch):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.set_password(user, PASSWORD, keep_token=True)
    user = store.get(user.id)
    normalized = []
    normalize = users_module.unicodedata.normalize

    def counted(form, text):
        normalized.append(len(text))
        return normalize(form, text)

    monkeypatch.setattr(users_module.unicodedata, "normalize", counted)
    endless = "a" + "\u0301\u0316" * 100_000
    assert not store.has_password(user, endless)
    assert store.by_password("Alice", endless) is None
    with pytest.raises(UserError, match="最多"):
        store.set_password(user, endless, keep_token=True)
    with pytest.raises(UserError, match="最多"):
        store.add(endless)
    assert max(normalized) < 100


def test_an_agent_token_can_be_replaced_and_revoked(tmp_path):
    store = _store(tmp_path)
    user, token = store.add("小明")
    first = store.renew_agent_token(user)
    assert store.by_token(first.encode()) == Principal(user.id, "小明", agent=True)
    second = store.renew_agent_token(user)
    assert store.by_token(first.encode()) is None
    assert store.by_token(second.encode()).agent
    store.revoke_agent_token(user.id)
    assert store.by_token(second.encode()) is None
    assert store.by_token(token.encode()).id == user.id


def test_an_unknown_user_cannot_be_changed(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("小明")
    before = (tmp_path / "users.json").read_text(encoding="utf-8")
    missing = replace(user, id="missing")
    for change in (store.reset, store.revoke_agent_token, store.delete):
        with pytest.raises(UserNotFound):
            change(missing.id)
    for change in (
        lambda gone: store.renew_token(gone, keep_password=True),
        store.renew_agent_token,
        lambda gone: store.set_password(gone, PASSWORD, keep_token=True),
    ):
        with pytest.raises(UserNotFound):
            change(missing)
    assert (tmp_path / "users.json").read_text(encoding="utf-8") == before


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        (TOO_SHORT, "至少要 12 個字元"),
        ("k3Jq9V_x2mL8tR4wZ0pN" * 7, "最多 128 個字元"),
        ("my-ALICE-loves-73-tea", "不能包含自己的帳號"),
        ("my-ａｌｉｃｅ-loves-73-tea", "不能包含自己的帳號"),
        ("abababababab", "只用了 2 種字元"),
        ("Password-7-lake", "含有產品名稱"),
        ("river-qwerty-88", "含有產品名稱"),
        ("rivers-74-rivers-74-", "是同一小段文字重複組成的"),
        ("lake-9999-river", "連續出現 4 次以上"),
    ],
)
def test_passwords_that_are_easy_to_guess_are_refused(tmp_path, password, reason):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    with pytest.raises(UserError, match=reason):
        store.set_password(user, password, keep_token=True)
    assert store.get(user.id).password is None


@pytest.mark.parametrize("password", [PASSWORD, "".join(chr(0x4E00 + i) for i in range(128))])
def test_passwords_may_be_12_to_128_characters_long(tmp_path, password):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.set_password(user, password, keep_token=True)
    assert store.by_password("Alice", password).id == user.id


def test_a_very_short_account_name_may_appear_in_the_password(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("Jo")
    store.set_password(user, "banjo-Lemon-73-orbit", keep_token=True)
    assert store.by_password("Jo", "banjo-Lemon-73-orbit").id == user.id


def test_a_password_only_opens_its_own_account(tmp_path):
    store = _store(tmp_path)
    alice, _ = store.add("Alice")
    bob, _ = store.add("Bob")
    store.add("Carol")
    store.set_password(alice, PASSWORD, keep_token=True)
    store.set_password(bob, OTHER_PASSWORD, keep_token=True)
    assert store.by_password("Alice", PASSWORD).id == alice.id
    assert store.by_password("Bob", OTHER_PASSWORD).id == bob.id
    for name, password in (
        ("Alice", OTHER_PASSWORD),
        ("Alice", ""),
        ("Carol", PASSWORD),
        ("Carol", ""),
        ("Nobody", PASSWORD),
        ("Nobody", ""),
        ("管理員", PASSWORD),
        (ADMIN_ID, PASSWORD),
    ):
        assert store.by_password(name, password) is None, (name, password)


def test_changing_the_password_ends_the_old_one(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.set_password(user, PASSWORD, keep_token=True)
    store.set_password(store.get(user.id), OTHER_PASSWORD, keep_token=True)
    assert store.by_password("Alice", PASSWORD) is None
    assert store.by_password("Alice", OTHER_PASSWORD).id == user.id


def test_name_and_password_match_however_the_keyboard_writes_them(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.set_password(user, "tram-Café-73-orbit", keep_token=True)
    assert store.by_password(" ＡＬＩＣＥ ", "tram-Cafe\u0301-７３-orbit").id == user.id
    assert store.by_password("Alice", "tram-café-73-orbit") is None


def test_an_unknown_account_costs_as_much_as_a_wrong_password(tmp_path, monkeypatch):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.add("Bob")
    store.set_password(user, PASSWORD, keep_token=True)
    salts = []
    derive = users_module.derive_key

    def counted(secret, salt):
        salts.append(len(salt))
        return derive(secret, salt)

    monkeypatch.setattr(users_module, "derive_key", counted)
    for name in ("Alice", "Bob", "Nobody"):
        assert store.by_password(name, OTHER_PASSWORD) is None
    assert salts == [16, 16, 16]


def test_only_the_token_or_password_of_that_user_confirms_a_change(tmp_path):
    store = _store(tmp_path)
    alice, token = store.add("Alice")
    bob, other_token = store.add("Bob")
    agent = store.renew_agent_token(alice)
    assert not store.has_password(alice, PASSWORD)
    store.set_password(alice, PASSWORD, keep_token=True)
    alice = store.get(alice.id)
    assert store.has_token(alice, f" {token}\n")
    assert store.has_password(alice, PASSWORD)
    for secret in (agent, other_token, OTHER_PASSWORD, alice.token_hash, "", "\ud800"):
        assert not store.has_token(alice, secret), secret
        assert not store.has_password(alice, secret), secret
    assert not store.has_password(bob, PASSWORD)


def test_a_change_confirmed_before_a_reset_or_another_change_is_refused(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.set_password(user, PASSWORD, keep_token=True)
    changed = store.get(user.id)
    store.set_password(changed, "river-Mango-58-cabin", keep_token=True)
    changed_again = store.get(user.id)
    _refuse_changes(store, user, changed)
    _, handed_out = store.reset(user.id)
    _refuse_changes(store, user, changed, changed_again)
    assert store.by_token(handed_out.encode()).id == user.id


def _refuse_changes(store: UserStore, *outdated: User) -> None:
    kept = store.get(outdated[0].id)
    for confirmed in outdated:
        for change in (
            lambda seen: store.renew_token(seen, keep_password=True),
            store.renew_agent_token,
            lambda seen: store.set_password(seen, OTHER_PASSWORD, keep_token=True),
        ):
            with pytest.raises(CredentialsChanged):
                change(confirmed)
    assert store.get(kept.id) == kept


def test_a_new_agent_token_does_not_stop_a_confirmed_change(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    agent = store.renew_agent_token(user)
    store.set_password(user, PASSWORD, keep_token=True)
    assert store.by_token(agent.encode()).agent
    assert store.by_password("Alice", PASSWORD).id == user.id


def test_no_more_than_two_passwords_are_checked_at_the_same_time(tmp_path, monkeypatch):
    store = _store(tmp_path)
    user, token = store.add("Alice")
    store.set_password(user, PASSWORD, keep_token=True)
    derive = users_module.derive_key
    started, release = threading.Semaphore(0), threading.Event()

    def slow(secret, salt):
        started.release()
        release.wait(5)
        return derive(secret, salt)

    monkeypatch.setattr(users_module, "derive_key", slow)
    monkeypatch.setattr(users_module, "_PASSWORD_WAIT_SECONDS", 0)
    found = []
    checks = [
        threading.Thread(target=lambda: found.append(store.by_password("Alice", PASSWORD)), daemon=True)
        for _ in range(3)
    ]
    for check in checks[:2]:
        check.start()
    try:
        assert started.acquire(timeout=5) and started.acquire(timeout=5)
        for _ in range(4):
            with pytest.raises(PasswordChecksBusy):
                store.by_password("Alice", PASSWORD)
        assert store.has_token(store.get(user.id), token)
        monkeypatch.setattr(users_module, "_PASSWORD_WAIT_SECONDS", 5)
        checks[2].start()
        checks[2].join(0.2)
        assert checks[2].is_alive()
    finally:
        release.set()
    for check in checks:
        check.join(5)
    assert [match.id for match in found] == [user.id] * 3
    assert store.by_password("Alice", PASSWORD).id == user.id


def test_only_a_few_password_checks_wait_and_the_rest_are_refused_at_once(tmp_path, monkeypatch):
    store = _store(tmp_path)
    user, _ = store.add("Alice")
    store.set_password(user, PASSWORD, keep_token=True)
    derive = users_module.derive_key
    release = threading.Event()

    def slow(secret, salt):
        release.wait(20)
        return derive(secret, salt)

    monkeypatch.setattr(users_module, "derive_key", slow)
    outcomes = queue.Queue()

    def check() -> None:
        try:
            outcomes.put(store.by_password("Alice", PASSWORD).id)
        except PasswordChecksBusy:
            outcomes.put("busy")

    checks = [threading.Thread(target=check, daemon=True) for _ in range(20)]
    for each in checks:
        each.start()
    try:
        assert [outcomes.get(timeout=5) for _ in range(14)] == ["busy"] * 14
        with pytest.raises(queue.Empty):
            outcomes.get(timeout=0.2)
    finally:
        release.set()
    assert [outcomes.get(timeout=5) for _ in range(6)] == [user.id] * 6
    assert store.by_password("Alice", PASSWORD).id == user.id


def test_users_tokens_and_passwords_survive_a_restart(tmp_path):
    store = _store(tmp_path)
    alice, token = store.add("Alice")
    bob, _ = store.add("Bob")
    agent = store.renew_agent_token(alice)
    store.set_password(alice, PASSWORD, keep_token=True)
    restarted = _store(tmp_path)
    assert restarted.all() == store.all()
    assert restarted.by_token(token.encode()) == Principal(alice.id, "Alice", agent=False)
    assert restarted.by_token(agent.encode()) == Principal(alice.id, "Alice", agent=True)
    assert restarted.by_password("Alice", PASSWORD).id == alice.id
    restarted.delete(bob.id)
    assert [user.name for user in _store(tmp_path).all()] == ["Alice"]


def test_the_file_holds_hashes_but_no_token_or_password(tmp_path):
    store = _store(tmp_path)
    user, first = store.add("Alice")
    second = store.renew_token(user, keep_password=True)
    renewed = store.get(user.id)
    agent = store.renew_agent_token(renewed)
    store.set_password(renewed, OTHER_PASSWORD, keep_token=True)
    saved = (tmp_path / "users.json").read_text(encoding="utf-8")
    for secret in (first, second, agent, OTHER_PASSWORD):
        assert secret not in saved
    [record] = json.loads(saved)["users"]
    assert record["token_hash"] == hashlib.sha256(second.encode()).hexdigest()
    assert record["agent_token_hash"] == hashlib.sha256(agent.encode()).hexdigest()
    assert set(record["password"]) == {"salt", "key"}


def test_the_same_password_is_stored_differently_for_everyone(tmp_path):
    store = _store(tmp_path)
    for name in ("Alice", "Bob"):
        store.set_password(store.add(name)[0], PASSWORD, keep_token=True)
    first, second = (user.password for user in store.all())
    assert first.salt != second.salt
    assert first.key != second.key


def test_a_change_that_cannot_be_saved_does_not_take_effect(tmp_path, monkeypatch):
    store = _store(tmp_path)
    user, token = store.add("Alice")

    def disk_full(_path, _content):
        raise OSError("No space left on device")

    monkeypatch.setattr(users_module, "write_atomic", disk_full)
    for change in (lambda: store.reset(user.id), lambda: store.delete(user.id), lambda: store.add("Bob")):
        with pytest.raises(OSError):
            change()
    assert store.by_token(token.encode()).id == user.id
    assert store.all() == [user]


def test_a_service_without_the_file_has_no_users(tmp_path):
    assert _store(tmp_path).all() == []
    assert not (tmp_path / "users.json").exists()


@pytest.mark.parametrize(
    "content",
    ["", "not json", "[]", "{}", '{"users": null}', '{"users": ["小明"]}', '{"users": [{}]}', '{"users": [null]}'],
)
def test_an_unreadable_file_stops_the_service_and_is_left_alone(tmp_path, content):
    path = tmp_path / "users.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match=r"無法讀取使用者清單 users\.json"):
        _store(tmp_path)
    assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "admin"},
        {"id": "../glossary"},
        {"id": ""},
        {"id": 7},
        {"name": None},
        {"name": ""},
        {"token_hash": None},
        {"token_hash": ""},
        {"agent_token_hash": ""},
        {"created_at": "昨天"},
        {"password": "plain-text"},
        {"password": {"salt": "00" * 16}},
        {"password": {"salt": "00" * 8, "key": "11" * 32}},
        {"password": {"salt": "zz" * 16, "key": "11" * 32}},
    ],
)
def test_a_damaged_user_stops_the_service(tmp_path, changes):
    _save(tmp_path, _record())
    assert [user.id for user in _store(tmp_path).all()] == ["a1b2"]
    _save(tmp_path, _record(**changes))
    with pytest.raises(ConfigError, match=r"users\.json"):
        _store(tmp_path)


@pytest.mark.parametrize(
    "second",
    [{"name": "美玲", "token_hash": "22" * 32}, {"id": "c3d4", "name": " ALICE ", "token_hash": "22" * 32}],
)
def test_a_user_listed_twice_stops_the_service(tmp_path, second):
    _save(tmp_path, _record(name="Alice"), _record(**second))
    with pytest.raises(ConfigError, match="重複的使用者"):
        _store(tmp_path)


def test_names_are_shown_for_the_administrator_users_and_deleted_users(tmp_path):
    store = _store(tmp_path)
    user, _ = store.add("小明")
    assert store.name_of(user.id) == "小明"
    assert store.name_of(ADMIN_ID) == "管理員"
    assert store.principal(ADMIN_ID) == ADMIN
    store.delete(user.id)
    assert store.name_of(user.id) == "已刪除的使用者"
