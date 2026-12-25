import json
import logging
import queue
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import exports as exports_module
from app import main as main_module
from app import sessions as sessions_module
from app import users as users_module
from app.audio import MediaInfo
from app.config import ConfigError, WatchSettings
from app.exports import ExportBusy
from app.glossary import GlossaryStore
from app.identity import ADMIN_ID
from app.jobs import Job, JobQueue, JobStatus, QueueFull
from app.main import create_app
from app.renders import RenderQueue
from app.sessions import SessionStore
from app.transcript import Segment, Speaker, Transcript
from app.users import UserStore
from app.voices import VoiceLibrary, Voiceprint
from tests.test_access_token import AGENT, TOKEN, _app, _login
from tests.test_job_upload import MODEL, _settings
from tests.test_jobs import FakeInference, _wait

PASSWORD = "tram-Lemon-73-orbit"
OTHER_PASSWORD = "雨後的山路很滑請慢慢走喔"
MAX_WAITING = 50
VIDEO = {"file": ("影片.mp4", b"video", "video/mp4")}
RECORDING = {"file": ("會議.wav", b"audio", "audio/wav")}
JOB_FORM = {"model": MODEL, "speakers": "off", "punctuation": "off"}
ONLY_FOR_AGENTS = "代理專用權杖不能做這件事，請在網頁操作"
OWNER_ONLY = "只有送出這個工作的人能修改它"


class _Inference(FakeInference):
    def __init__(self) -> None:
        super().__init__(finish=True)

    def transcribe(self, *args) -> Transcript:
        spoken = super().transcribe(*args)
        speakers = [Speaker("S1", "說話者 1", 1.0, None, None)]
        return replace(spoken, segments=[Segment(0.0, 1.0, "你好", "S1")], speakers=speakers)

    def hardware(self) -> dict:
        return {"state": "ready"}

    def snapshot(self) -> list[dict]:
        return []

    def memory_bytes(self) -> None:
        return None

    def speed(self, _model_id: str) -> None:
        return None

    def retune(self) -> None:
        pass


@dataclass(frozen=True)
class _Person:
    id: str
    name: str
    token: str
    agent_token: str
    http: TestClient
    agent: TestClient


class _Service:
    def __init__(self, data: Path, monkeypatch) -> None:
        self.data = data
        self.inference = _Inference()
        monkeypatch.setattr(main_module, "InferenceClient", lambda *_: self.inference)
        monkeypatch.setattr(main_module, "JobQueue", self._job_queue)
        monkeypatch.setattr(main_module, "RenderQueue", self._render_queue)
        monkeypatch.setattr(main_module, "decode_to_file", self._decode)
        monkeypatch.setattr(main_module, "waveform", lambda *_: [0.0])
        monkeypatch.setattr(main_module, "probe_media", lambda *_: MediaInfo(seconds=1.0, video_size=(16, 16)))
        monkeypatch.setattr(main_module, "count_frames", lambda *_: (16, 16, 1))
        self.app = _app(data, TOKEN, AGENT)
        self.queue.start()
        self.admin = self.client(TOKEN)
        self.admin_agent = self.client(AGENT)

    def _job_queue(self, inference, _speakers, _punctuation, glossaries, jobs, results, _limit, ttl_seconds):
        self.queue = JobQueue(inference, None, None, glossaries, jobs, results, MAX_WAITING, ttl_seconds)
        return self.queue

    def _render_queue(self, directory, fonts, _limit, *rest):
        self.renders = RenderQueue(directory, fonts, MAX_WAITING, *rest)
        self.renders._command = lambda: [sys.executable, "-c", "open('output.mp4', 'wb').write(b'burned')"]
        return self.renders

    def _decode(self, _source, _seconds, _pixels, target):
        target.write_bytes(bytes(64))
        return 1.0, []

    def stop(self) -> None:
        self.inference.release.set()
        self.queue.stop()
        self.renders.stop()

    def client(self, token: str | None) -> TestClient:
        return TestClient(self.app, headers={"Authorization": f"Bearer {token}"} if token is not None else None)

    def browser(self, token: str) -> TestClient:
        http = self.client(None)
        assert _login(http, token).status_code == 204
        return http

    def add(self, name: str) -> _Person:
        added = self.admin.post("/api/users", json={"name": name})
        assert added.status_code == 201
        token = added.json()["token"]
        http = self.client(token)
        agent = http.post("/api/account/agent-token", json={"current": token}).json()["token"]
        return _Person(added.json()["user"]["id"], name, token, agent, http, self.client(agent))

    def submit(self, owner: str, hotwords: str = "") -> Job:
        decoded = self.data / "decoded.f32"
        decoded.write_bytes(bytes(64))
        return self.queue.submit("org/model", "會議.m4a", decoded, 1.0, None, "off", False, hotwords, owner)

    def result(self, job: Job) -> Path:
        return self.data / "results" / f"{job.id}.json"

    def finished(self, owner: str, hotwords: str = "") -> Job:
        job = self.submit(owner, hotwords)
        _wait(self.result(job).exists)
        return job

    def running(self, owner: str) -> Job:
        self.inference.release.clear()
        job = self.submit(owner)
        _wait(lambda: job.stage == "transcribing")
        return job


@pytest.fixture
def service(tmp_path, monkeypatch):
    made = _Service(tmp_path, monkeypatch)
    yield made
    made.stop()


def _password_login(http: TestClient, name: str, password: str) -> httpx.Response:
    return http.post("/api/session", json={"name": name, "password": password})


def _set_password(person: _Person, password: str) -> None:
    changed = person.http.put("/api/account/password", json={"current": person.token, "password": password})
    assert (changed.status_code, changed.json()) == (200, {"token": None, "shared_jobs": 0})


def _share(person: _Person, job: Job, *users: _Person, public: bool = False) -> None:
    body = {"public": public, "users": [user.id for user in users]}
    assert person.http.put(f"/api/jobs/{job.id}/sharing", json=body).status_code == 200


def _job_ids(http: TestClient) -> set[str]:
    return {job["id"] for job in http.get("/api/jobs").json()["jobs"]}


def _voiceprint(*values: float) -> Voiceprint:
    return Voiceprint(np.asarray([values], dtype=np.float32), np.ones(1, dtype=np.float32))


def _remember(http: TestClient, job: Job, name: str) -> str:
    job.speaker_voiceprints = {"S1": _voiceprint(1, 0)}
    assert http.patch(f"/api/jobs/{job.id}/speakers/S1", json={"name": name}).status_code == 200
    stored = http.post("/api/voices", json={"job_id": job.id, "speaker_id": "S1", "confirm": True})
    assert stored.status_code == 201
    return stored.json()["voice"]["id"]


def test_a_new_user_signs_in_with_the_token_that_is_shown_once(service):
    added = service.admin.post("/api/users", json={"name": " 小　明 "})
    assert added.status_code == 201
    user, token = added.json()["user"], added.json()["token"]
    assert user["name"] == "小 明"
    assert token not in service.admin.get("/api/users").text
    assert token not in (service.data / "users.json").read_text(encoding="utf-8")
    browser = service.client(None)
    login = _login(browser, f" {token}\n")
    assert login.status_code == 204
    assert token not in login.headers["set-cookie"]
    assert browser.get("/api/account").json() == {
        "id": user["id"],
        "name": "小 明",
        "admin": False,
        "has_password": False,
        "has_agent_token": False,
    }
    assert service.client(token).get("/api/account").json()["id"] == user["id"]


def test_the_account_of_the_administrator_comes_from_the_settings(service, tmp_path):
    assert service.browser(TOKEN).get("/api/account").json() == {
        "id": "admin",
        "name": "管理員",
        "admin": True,
        "has_password": False,
        "has_agent_token": True,
    }
    without_agent = TestClient(_app(tmp_path, TOKEN), headers={"Authorization": f"Bearer {TOKEN}"})
    assert without_agent.get("/api/account").json()["has_agent_token"] is False


def test_a_user_signs_in_with_a_password_after_setting_one(service):
    alice = service.add("Alice")
    browser = service.client(None)
    assert _password_login(browser, "Alice", PASSWORD).status_code == 401
    _set_password(alice, PASSWORD)
    login = _password_login(browser, " ａｌｉｃｅ ", PASSWORD)
    assert login.status_code == 204
    assert "HttpOnly" in login.headers["set-cookie"]
    account = browser.get("/api/account").json()
    assert (account["id"], account["has_password"]) == (alice.id, True)


def test_every_failed_password_login_gets_the_same_answer(service, caplog):
    alice = service.add("Alice")
    service.add("Bob")
    _set_password(alice, PASSWORD)
    attempts = (
        ("Alice", OTHER_PASSWORD),
        ("Alice", alice.token),
        ("Alice", ""),
        ("Bob", PASSWORD),
        ("Nobody", PASSWORD),
        ("", ""),
        ("管理員", TOKEN),
        ("admin", TOKEN),
    )
    with caplog.at_level("INFO"):
        answers = [_password_login(service.client(None), name, password) for name, password in attempts]
    assert {(answer.status_code, answer.text) for answer in answers} == {(401, '{"detail":"帳號或密碼不正確"}')}
    assert not any("set-cookie" in answer.headers for answer in answers)
    assert not any(secret in caplog.text for secret in (PASSWORD, OTHER_PASSWORD, alice.token, TOKEN, "Nobody"))


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"token": None},
        {"name": "Alice"},
        {"password": PASSWORD},
        {"token": TOKEN, "name": "Alice"},
        {"token": TOKEN, "password": PASSWORD},
        {"token": TOKEN, "name": "Alice", "password": PASSWORD},
    ],
)
def test_a_login_gives_either_a_token_or_a_name_with_a_password(service, body):
    _set_password(service.add("Alice"), PASSWORD)
    http = service.client(None)
    for _ in range(11):
        refused = http.post("/api/session", json=body)
        assert refused.status_code == 422
        assert "set-cookie" not in refused.headers
    assert _login(http, TOKEN).status_code == 204


def test_fifty_wrong_passwords_an_hour_stop_password_login_but_not_the_token(service, monkeypatch):
    clock = SimpleNamespace(now=1_000.0)
    monkeypatch.setattr(main_module, "time", SimpleNamespace(monotonic=lambda: clock.now, time=time.time))
    alice, bob = service.add("Alice"), service.add("Bob")
    _set_password(alice, PASSWORD)
    _set_password(bob, OTHER_PASSWORD)
    http = service.client(None)
    for attempt in range(50):
        if attempt and attempt % 10 == 0:
            assert _password_login(http, "Alice", PASSWORD).json()["detail"] == "嘗試太多次，請一分鐘後再試"
            clock.now += 60
        assert _password_login(http, "ALICE" if attempt % 2 else "Alice", "wrong").status_code == 401
    clock.now += 60
    for name in ("Alice", "ａｌｉｃｅ"):
        locked = _password_login(service.client(None), name, PASSWORD)
        assert locked.status_code == 429
        assert "改用權杖" in locked.json()["detail"]
    assert _password_login(service.client(None), "Bob", OTHER_PASSWORD).status_code == 204
    assert _login(service.client(None), alice.token).status_code == 204
    assert alice.http.get("/api/jobs").status_code == 200
    clock.now = 1_000.0 + 3_599
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 429
    clock.now += 1
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 204


def test_wrong_current_secrets_count_as_failed_logins(service):
    alice = service.add("Alice")
    browser = service.browser(alice.token)
    renewal = {"current": alice.token}
    for _ in range(10):
        refused = browser.post("/api/account/token", json={"current": "wrong"})
        assert refused.status_code == 403
        assert refused.json()["detail"] == "目前的密碼或權杖不正確"
    for path in ("/api/account/token", "/api/account/agent-token"):
        assert browser.post(path, json=renewal).status_code == 429
    assert browser.put("/api/account/password", json=renewal | {"password": PASSWORD}).status_code == 429
    assert _login(service.client(None), alice.token).status_code == 429
    assert browser.get("/api/account").json()["has_password"] is False


def test_too_many_password_checks_at_once_are_asked_to_wait(service, monkeypatch):
    alice = service.add("Alice")
    _set_password(alice, PASSWORD)
    derive = users_module.derive_key
    started, release = threading.Semaphore(0), threading.Event()

    def slow(secret, salt):
        started.release()
        release.wait(5)
        return derive(secret, salt)

    monkeypatch.setattr(users_module, "derive_key", slow)
    monkeypatch.setattr(users_module, "_PASSWORD_WAIT_SECONDS", 0)
    accepted = []
    logins = [
        threading.Thread(
            target=lambda: accepted.append(_password_login(service.client(None), "Alice", PASSWORD).status_code),
            daemon=True,
        )
        for _ in range(2)
    ]
    for login in logins:
        login.start()
    try:
        assert started.acquire(timeout=5) and started.acquire(timeout=5)
        for _ in range(11):
            busy = _password_login(service.client(None), "Alice", PASSWORD)
            assert busy.status_code == 503
            assert busy.json()["detail"] == "同時登入的人太多，請稍後再試"
        assert _login(service.client(None), alice.token).status_code == 204
    finally:
        release.set()
    for login in logins:
        login.join(5)
    assert accepted == [204, 204]


@pytest.mark.parametrize("by_password", [False, True])
def test_a_login_that_crosses_a_reset_does_not_last(service, monkeypatch, by_password):
    alice = service.add("Alice")
    _set_password(alice, PASSWORD)
    create = SessionStore.create

    def reset_first(store, user_id):
        assert service.admin.post(f"/api/users/{alice.id}/reset").status_code == 200
        return create(store, user_id)

    monkeypatch.setattr(SessionStore, "create", reset_first)
    http = service.client(None)
    login = _password_login(http, "Alice", PASSWORD) if by_password else _login(http, alice.token)
    assert login.status_code == 401
    assert "set-cookie" not in login.headers
    assert json.loads((service.data / "sessions.json").read_text(encoding="utf-8"))["sessions"] == {}


def _account_changes(current: str) -> list[tuple[str, str, dict]]:
    return [
        ("PUT", "/api/account/password", {"current": current, "password": OTHER_PASSWORD}),
        ("POST", "/api/account/token", {"current": current}),
        ("POST", "/api/account/agent-token", {"current": current}),
    ]


@pytest.mark.parametrize("change", [0, 1, 2])
@pytest.mark.parametrize("by_password", [False, True])
def test_an_account_change_that_crosses_a_reset_has_no_effect(service, monkeypatch, change, by_password):
    alice = service.add("Alice")
    _set_password(alice, PASSWORD)
    browser = service.browser(alice.token)
    confirm = UserStore.has_password if by_password else UserStore.has_token
    handed_out = []

    def then_reset(store, user, secret):
        confirmed = confirm(store, user, secret)
        if confirmed:
            handed_out.append(service.admin.post(f"/api/users/{alice.id}/reset").json()["token"])
        return confirmed

    monkeypatch.setattr(UserStore, "has_password" if by_password else "has_token", then_reset)
    method, path, body = _account_changes(PASSWORD if by_password else alice.token)[change]
    refused = browser.request(method, path, json=body)
    assert refused.status_code == 409
    assert "剛才改掉了" in refused.json()["detail"]
    [token] = handed_out
    assert service.client(token).get("/api/account").json()["has_password"] is False
    assert service.client(token).get("/api/account").json()["has_agent_token"] is False
    assert _password_login(service.client(None), "Alice", OTHER_PASSWORD).status_code == 401


@pytest.mark.parametrize("change", [0, 1, 2])
def test_an_account_change_that_crosses_the_deletion_says_the_account_is_gone(service, monkeypatch, change):
    alice = service.add("Alice")
    confirm = UserStore.has_token

    def then_delete(store, user, secret):
        confirmed = confirm(store, user, secret)
        assert service.admin.delete(f"/api/users/{alice.id}").status_code == 200
        return confirmed

    monkeypatch.setattr(UserStore, "has_token", then_delete)
    method, path, body = _account_changes(alice.token)[change]
    refused = alice.http.request(method, path, json=body)
    assert (refused.status_code, refused.json()["detail"]) == (401, "這個帳號已經刪除")


def test_the_token_still_confirms_changes_while_the_password_is_locked(service, monkeypatch):
    alice = service.add("Alice")
    _set_password(alice, PASSWORD)
    monkeypatch.setattr(main_module, "time", clock := SimpleNamespace(now=1_000.0, time=time.time))
    clock.monotonic = lambda: clock.now
    for attempt in range(50):
        clock.now += 60 if attempt % 10 == 0 else 0
        if attempt % 2:
            assert alice.http.post("/api/account/token", json={"current": "wrong"}).status_code == 403
        else:
            assert _password_login(service.client(None), "Alice", "wrong").status_code == 401
    clock.now += 60
    locked = alice.http.post("/api/account/agent-token", json={"current": PASSWORD})
    assert locked.status_code == 429
    assert alice.http.post("/api/account/agent-token", json={"current": alice.token}).status_code == 200
    assert alice.http.post("/api/account/token", json={"current": alice.token}).status_code == 200


def test_a_flood_of_password_logins_leaves_the_service_responsive(service, monkeypatch):
    alice = service.add("Alice")
    release = threading.Event()
    entered = threading.Semaphore(0)

    def slow(_secret, _salt):
        entered.release()
        release.wait(20)
        return b"wrong"

    monkeypatch.setattr(users_module, "derive_key", slow)
    answers = queue.Queue()
    logins = [
        threading.Thread(
            target=lambda: answers.put(_password_login(service.client(None), "Alice", "wrong").status_code), daemon=True
        )
        for _ in range(45)
    ]
    for login in logins:
        login.start()
    try:
        assert entered.acquire(timeout=10) and entered.acquire(timeout=10)
        assert [answers.get(timeout=10) for _ in range(39)] == [503] * 39
        assert _login(service.client(None), alice.token).status_code == 204
    finally:
        release.set()
    assert sorted(answers.get(timeout=10) for _ in range(6)) == [401] * 6


def test_agent_tokens_cannot_sign_in_to_the_page(service):
    for token in (service.add("Alice").agent_token, AGENT):
        login = _login(service.client(None), token)
        assert login.status_code == 403
        assert "set-cookie" not in login.headers


ADMIN_ONLY = [
    ("GET", "/api/update", None, 200),
    ("POST", "/api/update", None, 409),
    ("POST", "/api/hardware/retune", None, 202),
    ("POST", "/api/hardware/settings", {"label": "CPU"}, 422),
    ("POST", "/api/users", {"name": "Carol"}, 201),
    ("POST", "/api/users/{user_id}/reset", None, 200),
    ("DELETE", "/api/users/{user_id}", None, 200),
]


def test_the_administrator_cannot_be_deleted(service):
    job = service.finished(ADMIN_ID)
    glossary = {"hotwords": "王小明", "replacements": []}
    assert service.admin.put("/api/glossary", json=glossary).status_code == 200
    for user_id in (ADMIN_ID, "missing"):
        assert service.admin.delete(f"/api/users/{user_id}").status_code == 404
    assert _job_ids(service.admin) == {job.id}
    assert service.admin.get("/api/glossary").json()["hotwords"] == "王小明"


def test_service_management_is_only_for_the_administrator(service, monkeypatch):
    monkeypatch.setattr(main_module.update, "check", lambda _root: {"newer": False})
    monkeypatch.setattr(main_module.update, "how_to_update", lambda *_: "請到服務的電腦更新")
    (service.data / "hardware-profile.json").write_text("{broken", encoding="utf-8")
    alice, bob = service.add("Alice"), service.add("Bob")
    guarded = {
        (method, route.path)
        for route in service.app.routes
        if isinstance(route, APIRoute) and any(d.call is main_module._admin for d in route.dependant.dependencies)
        for method in route.methods
    }
    assert guarded == {(method, path) for method, path, _, _ in ADMIN_ONLY}
    before = service.admin.get("/api/users").json()
    for http, reason in (
        (alice.http, "只有管理員能做這件事"),
        (alice.agent, ONLY_FOR_AGENTS),
        (service.admin_agent, ONLY_FOR_AGENTS),
    ):
        for method, path, body, _ in ADMIN_ONLY:
            refused = http.request(method, path.format(user_id=bob.id), json=body)
            assert (refused.status_code, refused.json()["detail"]) == (403, reason), (method, path)
    assert service.admin.get("/api/users").json() == before
    assert bob.http.get("/api/jobs").status_code == 200
    for method, path, body, status in ADMIN_ONLY:
        assert service.admin.request(method, path.format(user_id=bob.id), json=body).status_code == status, path


def test_users_see_only_names_to_share_with(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    _set_password(bob, PASSWORD)
    assert alice.http.get("/api/users").json() == {
        "users": [{"id": alice.id, "name": "Alice"}, {"id": bob.id, "name": "Bob"}]
    }
    listed = service.admin.get("/api/users").json()["users"]
    assert [set(user) for user in listed] == [{"id", "name", "created_at", "has_password", "has_agent_token"}] * 2
    assert [user["has_password"] for user in listed] == [False, True]
    for agent in (alice.agent, service.admin_agent):
        assert agent.get("/api/users").status_code == 403
        assert agent.get("/api/account").status_code == 403


def test_a_name_that_is_taken_reserved_or_blank_is_explained(service):
    service.add("Alice")
    for name, reason in (("ALICE", "已經有人用"), ("管理員", "已經有人用"), (" ", "不可空白"), ("王" * 33, "最多 32")):
        refused = service.admin.post("/api/users", json={"name": name})
        assert refused.status_code == 422
        assert reason in refused.json()["detail"]
    assert service.admin.post("/api/users/missing/reset").status_code == 404
    assert service.admin.delete("/api/users/missing").status_code == 404
    assert service.admin.delete("/api/users/admin").status_code == 404


def test_performance_records_are_only_for_the_administrator_and_its_agent(service):
    alice = service.add("Alice")
    statuses = [
        http.get("/api/performance").status_code
        for http in (service.admin, service.admin_agent, alice.http, alice.agent, service.client(None))
    ]
    assert statuses == [200, 200, 403, 403, 401]


def test_who_can_find_open_export_and_burn_a_job(service):
    alice, bob, carol = service.add("Alice"), service.add("Bob"), service.add("Carol")
    private, shared, public = (service.finished(alice.id) for _ in range(3))
    _share(alice, shared, carol)
    _share(alice, public, public=True)
    everything = {private.id, shared.id, public.id}
    viewers = {
        "owner": (alice.http, everything),
        "agent of the owner": (alice.agent, everything),
        "administrator": (service.admin, everything),
        "agent of the administrator": (service.admin_agent, {public.id}),
        "other user": (bob.http, {public.id}),
        "agent of the other user": (bob.agent, {public.id}),
        "shared user": (carol.http, {shared.id, public.id}),
        "agent of the shared user": (carol.agent, {shared.id, public.id}),
    }
    for who, (http, visible) in viewers.items():
        listed = http.get("/api/jobs").json()["jobs"]
        assert {job["id"] for job in listed} == visible, who
        assert {job["mine"] for job in listed} == {http in (alice.http, alice.agent)}, who
        assert all(job["owner"] == {"id": alice.id, "name": "Alice"} for job in listed), who
        for job_id in everything:
            readable = job_id in visible
            opened = http.get(f"/api/jobs/{job_id}")
            exported = http.get(f"/api/jobs/{job_id}/export/txt")
            burned = http.post(f"/api/jobs/{job_id}/renders", files=VIDEO)
            statuses = [opened.status_code, exported.status_code, burned.status_code]
            assert statuses == ([200, 200, 202] if readable else [404, 404, 404]), who
            assert ("你好" in opened.text, "你好" in exported.text) == (readable, readable), who
    anonymous = service.client(None)
    for path in ("/api/jobs", f"/api/jobs/{public.id}", f"/api/jobs/{public.id}/export/txt"):
        assert anonymous.get(path).status_code == 401


def test_a_job_that_cannot_be_seen_looks_like_one_that_does_not_exist(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    job = service.finished(alice.id)
    hidden, missing = (bob.http.get(f"/api/jobs/{job_id}") for job_id in (job.id, "missing"))
    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


CHANGES = [
    ("PATCH", "segments/0", {"text": "改過"}),
    ("PATCH", "speakers/S1", {"name": "小明"}),
    ("PUT", "transcript", {"revision": 0, "segments": [], "speakers": None}),
    ("PUT", "sharing", {"public": True, "users": []}),
]


def test_only_the_sender_changes_a_job(service):
    alice, bob, carol = service.add("Alice"), service.add("Bob"), service.add("Carol")
    job = service.finished(alice.id)
    job.speaker_voiceprints = {"S1": _voiceprint(1, 0)}
    _share(alice, job, carol)
    saved = service.result(job).read_text(encoding="utf-8")
    for who, http, status in (
        ("administrator", service.admin, 403),
        ("shared user", carol.http, 403),
        ("agent of the shared user", carol.agent, 403),
        ("other user", bob.http, 404),
        ("agent of the other user", bob.agent, 404),
        ("agent of the administrator", service.admin_agent, 404),
    ):
        agent = "agent" in who
        for method, part, body in CHANGES:
            refused = http.request(method, f"/api/jobs/{job.id}/{part}", json=body)
            allowed_to_agents = part.startswith("speakers/")
            assert refused.status_code == (403 if agent and not allowed_to_agents else status), (who, part)
            if refused.status_code == 403:
                expected = ONLY_FOR_AGENTS if agent and not allowed_to_agents else OWNER_ONLY
                assert refused.json()["detail"] == expected, (who, part)
        remembered = http.post("/api/voices", json={"job_id": job.id, "speaker_id": "S1"})
        assert remembered.status_code == (403 if agent else status), who
    assert service.result(job).read_text(encoding="utf-8") == saved
    assert service.admin.get("/api/voices").json() == {"voices": []}


def test_the_sender_edits_and_the_senders_agent_only_renames_speakers(service):
    alice = service.add("Alice")
    job = service.finished(alice.id)
    path = f"/api/jobs/{job.id}"
    renamed = alice.agent.patch(f"{path}/speakers/S1", json={"name": "小明"})
    assert renamed.status_code == 200
    assert renamed.json()["result"]["speakers"][0]["name"] == "小明"
    for method, part, body in CHANGES:
        if not part.startswith("speakers/"):
            assert alice.agent.request(method, f"{path}/{part}", json=body).status_code == 403, part
    assert alice.agent.delete(path).status_code == 403
    assert alice.http.patch(f"{path}/segments/0", json={"text": "改過"}).json()["result"]["text"] == "改過"
    revision = alice.http.get(path).json()["result"]["revision"]
    emptied = alice.http.put(f"{path}/transcript", json={"revision": revision, "segments": [], "speakers": None})
    assert emptied.status_code == 200
    assert emptied.json()["result"]["segments"] == []


def test_a_running_job_is_cancelled_only_by_its_sender_or_the_administrator(service):
    alice, bob, carol = service.add("Alice"), service.add("Bob"), service.add("Carol")
    running = service.running(alice.id)
    waiting = service.submit(alice.id)
    for job in (running, waiting):
        _share(alice, job, carol)
        for http, status in (
            (bob.http, 404),
            (carol.http, 403),
            (alice.agent, 403),
            (carol.agent, 403),
            (service.admin_agent, 403),
        ):
            assert http.delete(f"/api/jobs/{job.id}").status_code == status
    assert (running.status, waiting.status) == (JobStatus.RUNNING, JobStatus.QUEUED)
    assert service.inference.cancelled == []
    assert alice.http.delete(f"/api/jobs/{waiting.id}").json()["status"] == "cancelled"
    assert service.admin.delete(f"/api/jobs/{running.id}").status_code == 200
    _wait(lambda: running.done)
    assert running.status is JobStatus.CANCELLED
    assert alice.http.delete(f"/api/jobs/{running.id}").status_code == 409


def test_sharing_is_limited_to_people_who_exist(service):
    alice, carol = service.add("Alice"), service.add("Carol")
    job = service.finished(alice.id)
    path = f"/api/jobs/{job.id}/sharing"
    _share(alice, job, carol)
    for body in (
        {"public": False, "users": ["missing"]},
        {"public": True, "users": [carol.id, "missing"]},
        {"public": False, "users": [ADMIN_ID]},
        {"public": False, "users": [carol.name]},
        {"public": False, "users": [carol.id] * 201},
        {"public": "maybe", "users": []},
        {"public": True},
        {"users": []},
    ):
        assert alice.http.put(path, json=body).status_code == 422, body
    assert alice.http.get(f"/api/jobs/{job.id}").json()["sharing"] == {
        "public": False,
        "users": [{"id": carol.id, "name": "Carol"}],
    }
    assert alice.http.put("/api/jobs/missing/sharing", json={"public": True, "users": []}).status_code == 404


def test_sharing_with_oneself_or_twice_changes_nothing(service):
    alice, carol = service.add("Alice"), service.add("Carol")
    job = service.finished(alice.id)
    body = {"public": False, "users": [alice.id, carol.id, carol.id]}
    answer = alice.http.put(f"/api/jobs/{job.id}/sharing", json=body)
    assert answer.json()["sharing"]["users"] == [{"id": carol.id, "name": "Carol"}]


def test_withdrawn_sharing_ends_the_access(service):
    alice, bob, carol = service.add("Alice"), service.add("Bob"), service.add("Carol")
    job = service.finished(alice.id)
    _share(alice, job, carol, public=True)
    assert _job_ids(bob.http) == _job_ids(carol.http) == {job.id}
    _share(alice, job, carol)
    assert (_job_ids(bob.http), _job_ids(carol.http)) == (set(), {job.id})
    _share(alice, job)
    assert _job_ids(carol.http) == set()
    assert carol.http.get(f"/api/jobs/{job.id}/export/txt").status_code == 404


def test_the_administrator_shares_jobs_like_everyone_else(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    job = service.finished(ADMIN_ID)
    shared = service.admin.put(f"/api/jobs/{job.id}/sharing", json={"public": False, "users": [alice.id]})
    assert shared.status_code == 200
    assert alice.http.get(f"/api/jobs/{job.id}").json()["owner"] == {"id": "admin", "name": "管理員"}
    assert alice.http.get("/api/jobs").json()["jobs"][0]["mine"] is False
    assert _job_ids(service.admin_agent) == {job.id}
    assert _job_ids(bob.http) == set()


def test_sharing_set_while_a_job_runs_is_kept_after_a_restart(tmp_path, monkeypatch):
    first = _Service(tmp_path, monkeypatch)
    alice, carol = first.add("Alice"), first.add("Carol")
    finished = first.finished(alice.id)
    _share(alice, finished, carol)
    job = first.running(alice.id)
    _share(alice, job, carol)
    first.inference.release.set()
    _wait(first.result(job).exists)
    first.stop()
    second = _Service(tmp_path, monkeypatch)
    try:
        opened = second.client(alice.token).get(f"/api/jobs/{job.id}").json()
        assert (opened["mine"], opened["owner"]["id"]) == (True, alice.id)
        assert opened["sharing"] == {"public": False, "users": [{"id": carol.id, "name": "Carol"}]}
        assert _job_ids(second.client(carol.token)) == {finished.id, job.id}
        assert _job_ids(second.admin_agent) == set()
    finally:
        second.stop()


def test_sharing_that_cannot_be_saved_has_no_effect(service, monkeypatch):
    alice, carol = service.add("Alice"), service.add("Carol")
    job = service.finished(alice.id)

    def refuse(_job):
        raise PermissionError("檔案使用中")

    monkeypatch.setattr(service.queue, "_persist", refuse)
    failing = TestClient(service.app, raise_server_exceptions=False, headers={"Authorization": f"Bearer {alice.token}"})
    shared = failing.put(f"/api/jobs/{job.id}/sharing", json={"public": True, "users": []})
    assert shared.status_code == 500
    assert alice.http.get(f"/api/jobs/{job.id}").json()["sharing"] == {"public": False, "users": []}
    assert carol.http.get(f"/api/jobs/{job.id}").status_code == 404


def test_a_saved_login_ends_when_its_user_is_no_longer_known(tmp_path, monkeypatch):
    first = _Service(tmp_path, monkeypatch)
    alice = first.add("Alice")
    cookies = first.browser(alice.token).cookies
    first.stop()
    (tmp_path / "users.json").unlink()
    second = _Service(tmp_path, monkeypatch)
    try:
        browser = second.client(None)
        browser.cookies = cookies
        assert browser.get("/api/config").status_code == 401
    finally:
        second.stop()


def test_hotwords_and_sharing_are_hidden_from_viewers(service):
    alice, bob, carol = service.add("Alice"), service.add("Bob"), service.add("Carol")
    job = service.finished(alice.id, hotwords="機密專案代號")
    _share(alice, job, carol, public=True)
    for http in (alice.http, alice.agent, service.admin):
        opened = http.get(f"/api/jobs/{job.id}").json()
        assert opened["hotwords"] == "機密專案代號"
        assert opened["sharing"] == {"public": True, "users": [{"id": carol.id, "name": "Carol"}]}
    for http in (bob.http, bob.agent, carol.http, carol.agent, service.admin_agent):
        opened = http.get(f"/api/jobs/{job.id}")
        assert (opened.json()["hotwords"], opened.json()["sharing"]) == (None, None)
        for text in (opened.text, http.get("/api/jobs").text):
            assert "機密專案代號" not in text
            assert carol.id not in text


def test_a_burned_video_belongs_to_whoever_burned_it(service):
    alice, bob, carol = service.add("Alice"), service.add("Bob"), service.add("Carol")
    job = service.finished(alice.id)
    _share(alice, job, carol, public=True)
    service.renders.start()
    render_id = carol.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO).json()["id"]
    _wait(lambda: service.renders.get(render_id).done)
    for http in (carol.http, carol.agent, service.admin):
        assert http.get(f"/api/renders/{render_id}").json()["status"] == "succeeded"
        assert http.get(f"/api/renders/{render_id}/file").content == b"burned"
    for http in (alice.http, alice.agent, bob.http, service.admin_agent):
        assert http.get(f"/api/renders/{render_id}").status_code == 404
        assert http.get(f"/api/renders/{render_id}/file").status_code == 404
    assert bob.http.delete(f"/api/renders/{render_id}").status_code == 404


def test_a_waiting_render_is_cancelled_only_by_whoever_started_it_or_the_administrator(service):
    alice, carol = service.add("Alice"), service.add("Carol")
    job = service.finished(alice.id)
    _share(alice, job, carol)
    first, second = (carol.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO).json()["id"] for _ in range(2))
    assert alice.http.delete(f"/api/renders/{first}").status_code == 404
    assert carol.agent.delete(f"/api/renders/{first}").status_code == 403
    assert service.renders.get(first).status == "queued"
    assert carol.http.delete(f"/api/renders/{first}").json()["status"] == "cancelled"
    assert service.admin.delete(f"/api/renders/{second}").json()["status"] == "cancelled"


def test_uploads_belong_to_whoever_sent_them(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    for http, owner in (
        (alice.http, alice.id),
        (bob.agent, bob.id),
        (service.admin, ADMIN_ID),
        (service.admin_agent, ADMIN_ID),
    ):
        sent = http.post("/api/jobs", data=JOB_FORM, files=RECORDING)
        assert sent.status_code == 202
        assert (sent.json()["mine"], sent.json()["owner"]["id"]) == (True, owner)
        assert service.queue.get(sent.json()["id"]).owner == owner
    assert [len(_job_ids(http)) for http in (alice.http, bob.http, service.admin)] == [1, 1, 4]


def test_everyone_has_their_own_glossary(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    empty = {"hotwords": "", "replacements": []}
    glossary = {"hotwords": "", "replacements": [{"find": "你好", "replace": "您好"}]}
    admin_glossary = {"hotwords": "王小明", "replacements": []}
    assert alice.http.put("/api/glossary", json=glossary).json() == glossary
    assert alice.agent.get("/api/glossary").json() == glossary
    assert alice.agent.put("/api/glossary", json=empty).status_code == 403
    for http in (bob.http, bob.agent, service.admin, service.admin_agent):
        assert http.get("/api/glossary").json() == empty
    assert service.admin.put("/api/glossary", json=admin_glossary).status_code == 200
    assert service.admin_agent.get("/api/glossary").json() == admin_glossary
    assert alice.http.get("/api/glossary").json() == glossary
    assert json.loads((service.data / "glossary.json").read_text(encoding="utf-8")) == admin_glossary
    saved = {path.name: path.read_text(encoding="utf-8") for path in (service.data / "glossaries").iterdir()}
    assert {name: json.loads(text) for name, text in saved.items()} == {f"{alice.id}.json": glossary}
    texts = [service.finished(owner).transcript.text for owner in (alice.id, bob.id, ADMIN_ID)]
    assert texts == ["您好", "你好", "你好"]


def test_a_damaged_glossary_only_stops_its_owner(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    alice.http.put("/api/glossary", json={"hotwords": "", "replacements": []})
    (service.data / "glossaries" / f"{alice.id}.json").write_text("{", encoding="utf-8")
    broken = service.submit(alice.id)
    _wait(lambda: broken.done)
    assert broken.status is JobStatus.FAILED
    assert alice.http.get("/api/glossary").status_code == 422
    assert bob.http.get("/api/glossary").status_code == 200
    assert service.finished(bob.id).status is JobStatus.SUCCEEDED


def test_voices_are_shared_but_only_their_owner_or_the_administrator_deletes_them(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    first, second = service.finished(alice.id), service.finished(bob.id)
    voice = _remember(alice.http, first, "小明")
    assert _remember(bob.http, second, "小明") == voice
    for http, removable in ((alice.http, True), (bob.http, False), (service.admin, True), (alice.agent, True)):
        [listed] = http.get("/api/voices").json()["voices"]
        assert (listed["name"], listed["samples"], listed["owner"]["name"]) == ("小明", 2, "Alice")
        assert listed["removable"] is removable
    refused = bob.http.delete(f"/api/voices/{voice}")
    assert refused.status_code == 403
    assert "小明" not in refused.text
    for agent in (alice.agent, service.admin_agent):
        assert agent.delete(f"/api/voices/{voice}").status_code == 403
    assert second.transcript.speakers[0].voice_id == voice
    assert alice.http.delete(f"/api/voices/{voice}").json() == {"voices": []}
    assert [job.transcript.speakers[0].voice_id for job in (first, second)] == [None, None]
    assert [voice in service.result(job).read_text(encoding="utf-8") for job in (first, second)] == [False, False]
    assert alice.http.delete(f"/api/voices/{voice}").status_code == 404
    again = _remember(bob.http, second, "小明")
    assert alice.http.delete(f"/api/voices/{again}").status_code == 403
    assert service.admin.delete(f"/api/voices/{again}").json() == {"voices": []}


def test_deleting_a_voice_does_not_interrupt_somebody_who_is_editing(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    voice = _remember(alice.http, service.finished(alice.id), "小明")
    edited = service.finished(bob.id)
    assert _remember(bob.http, edited, "小明") == voice
    revision = bob.http.get(f"/api/jobs/{edited.id}").json()["result"]["revision"]
    assert alice.http.delete(f"/api/voices/{voice}").status_code == 200
    segments = [{"start": 0.0, "end": 1.0, "text": "改過", "speaker": "S1"}]
    speakers = [{"id": "S1", "name": "小明", "voice_id": voice, "similarity": None}]
    body = {"revision": revision, "segments": segments, "speakers": speakers}
    saved = bob.http.put(f"/api/jobs/{edited.id}/transcript", json=body)
    assert saved.status_code == 200
    assert saved.json()["result"]["speakers"][0]["voice_id"] is None
    assert json.loads(service.result(edited).read_text(encoding="utf-8"))["revision"] == revision + 1


def _remember_unconfirmed(http: TestClient, job: Job, name: str, voiceprint: Voiceprint) -> httpx.Response:
    job.speaker_voiceprints = {"S1": voiceprint}
    assert http.patch(f"/api/jobs/{job.id}/speakers/S1", json={"name": name}).status_code == 200
    return http.post("/api/voices", json={"job_id": job.id, "speaker_id": "S1"})


def test_only_the_person_who_stored_a_name_or_the_administrator_can_add_a_voice_unlike_it(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    first, second = service.finished(alice.id), service.finished(bob.id)
    assert _remember_unconfirmed(alice.http, first, "小陳", _voiceprint(1, 0)).status_code == 201
    refused = _remember_unconfirmed(bob.http, second, "小陳", _voiceprint(0.6, 0.8))
    assert refused.status_code == 409
    assert "是「Alice」記住的" in refused.json()["detail"]
    assert "0.600" in refused.json()["detail"]
    assert "請替這位說話者換一個名字" in refused.json()["detail"]
    confirmed = {"job_id": second.id, "speaker_id": "S1", "confirm": True}
    insisted = bob.http.post("/api/voices", json=confirmed)
    assert (insisted.status_code, insisted.json()) == (409, refused.json())
    assert "confirmable" not in refused.json()
    [stored] = bob.http.get("/api/voices").json()["voices"]
    assert stored["samples"] == 1
    assert _remember_unconfirmed(alice.http, first, "小陳", _voiceprint(0, 1)).status_code == 201
    managed = service.finished(ADMIN_ID)
    asked = _remember_unconfirmed(service.admin, managed, "小陳", _voiceprint(-1, 0.1))
    assert (asked.status_code, asked.json()["confirmable"]) == (409, True)
    accepted = service.admin.post("/api/voices", json=confirmed | {"job_id": managed.id})
    assert (accepted.status_code, accepted.json()["voice"]["samples"]) == (201, 3)


def test_the_same_person_stored_by_somebody_else_is_added_without_a_question(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    assert _remember_unconfirmed(alice.http, service.finished(alice.id), "小陳", _voiceprint(1, 0)).status_code == 201
    added = _remember_unconfirmed(bob.http, service.finished(bob.id), "小陳", _voiceprint(0.8, 0.6))
    assert added.status_code == 201
    assert added.json()["voice"]["samples"] == 2


def test_a_voice_stays_when_the_user_who_stored_it_is_deleted(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    voice = _remember(alice.http, service.finished(alice.id), "小明")
    assert service.admin.delete(f"/api/users/{alice.id}").status_code == 200
    [listed] = bob.http.get("/api/voices").json()["voices"]
    assert (listed["id"], listed["owner"]["name"], listed["removable"]) == (voice, "已刪除的使用者", False)
    assert bob.http.delete(f"/api/voices/{voice}").status_code == 403
    assert service.admin.delete(f"/api/voices/{voice}").json() == {"voices": []}


def test_deleting_a_user_removes_what_belongs_to_them_and_nothing_else(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    _set_password(alice, PASSWORD)
    browser, other_browser = service.browser(alice.token), service.browser(bob.token)
    for person in (alice, bob):
        person.http.put("/api/glossary", json={"hotwords": person.name, "replacements": []})
    finished, kept = service.finished(alice.id), service.finished(bob.id)
    _share(bob, kept, alice)
    service.renders.start()
    burned = [
        person.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO).json()["id"]
        for person, job in ((alice, finished), (bob, kept))
    ]
    _wait(lambda: all(service.renders.get(render_id).done for render_id in burned))
    running, waiting, next_in_line = service.running(alice.id), service.submit(alice.id), service.submit(bob.id)

    answer = service.admin.delete(f"/api/users/{alice.id}")
    assert answer.status_code == 200
    assert [user["name"] for user in answer.json()["users"]] == ["Bob"]

    _wait(service.result(next_in_line).exists)
    assert service.inference.cancelled == [running.id]
    assert [service.queue.get(job.id) for job in (finished, running, waiting)] == [None, None, None]
    assert _job_ids(service.admin) == {kept.id, next_in_line.id}
    saved = {path.name for path in (service.data / "results").iterdir()}
    assert saved == {f"{kept.id}.json", f"{next_in_line.id}.json"}
    assert list((service.data / "jobs").iterdir()) == []
    assert [path.name for path in (service.data / "renders").iterdir()] == [burned[1]]
    assert service.admin.get(f"/api/renders/{burned[0]}").status_code == 404
    assert [path.name for path in (service.data / "glossaries").iterdir()] == [f"{bob.id}.json"]
    assert bob.http.get(f"/api/jobs/{kept.id}").json()["sharing"]["users"] == []

    for http in (alice.http, alice.agent, browser):
        assert http.get("/api/jobs").status_code == 401
    assert _login(service.client(None), alice.token).status_code == 401
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 401
    assert len(json.loads((service.data / "sessions.json").read_text(encoding="utf-8"))["sessions"]) == 1
    assert other_browser.get("/api/jobs").status_code == 200


def test_a_job_that_finishes_while_its_sender_is_deleted_is_not_saved(service, caplog):
    alice = service.add("Alice")
    caplog.set_level("INFO", logger="app.jobs")
    deleted = []

    def delete_on_completion(record) -> bool:
        if record.msg.startswith("工作 %s 完成"):
            deleted.append(service.admin.delete(f"/api/users/{alice.id}").status_code)
        return True

    jobs_log = logging.getLogger("app.jobs")
    jobs_log.addFilter(delete_on_completion)
    try:
        job = service.submit(alice.id)
        _wait(lambda: deleted)
    finally:
        jobs_log.removeFilter(delete_on_completion)
    after = service.finished(ADMIN_ID)
    assert deleted == [200]
    assert job.status is JobStatus.SUCCEEDED
    assert [path.name for path in (service.data / "results").iterdir()] == [f"{after.id}.json"]
    assert _job_ids(service.admin) == {after.id}


def test_uploads_that_end_after_the_sender_is_deleted_leave_nothing(service, monkeypatch):
    alice, bob = service.add("Alice"), service.add("Bob")
    job = service.finished(ADMIN_ID)
    assert service.admin.put(f"/api/jobs/{job.id}/sharing", json={"public": True, "users": []}).status_code == 200

    def deleting(person, answer):
        assert service.admin.delete(f"/api/users/{person.id}").status_code == 200
        return answer

    decode = service._decode
    monkeypatch.setattr(main_module, "decode_to_file", lambda *args: deleting(alice, decode(*args)))
    monkeypatch.setattr(main_module, "count_frames", lambda *_: deleting(bob, (16, 16, 1)))
    sent = alice.http.post("/api/jobs", data=JOB_FORM, files=RECORDING)
    burned = bob.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO)
    for refused in (sent, burned):
        assert (refused.status_code, refused.json()["detail"]) == (401, "這個帳號已經刪除")
    _wait(lambda: _job_ids(service.admin) == {job.id})
    assert [path.name for path in (service.data / "results").iterdir()] == [f"{job.id}.json"]
    assert list((service.data / "renders").iterdir()) == []


def test_a_slow_export_does_not_hold_up_the_exports_of_other_people(service, monkeypatch):
    alice, bob = service.add("Alice"), service.add("Bob")
    jobs = {person.id: service.finished(person.id) for person in (alice, bob)}
    started, release = threading.Semaphore(0), threading.Event()

    def slow(*_args):
        started.release()
        release.wait(10)
        return "slow"

    monkeypatch.setattr(exports_module, "_md", slow)
    with ThreadPoolExecutor(3) as pool:
        try:
            waiting = [
                pool.submit(alice.http.get, f"/api/jobs/{jobs[alice.id].id}/export/md"),
                pool.submit(alice.http.get, f"/api/jobs/{jobs[alice.id].id}/export/md"),
            ]
            assert started.acquire(timeout=5)
            assert not started.acquire(timeout=0.3)
            quick = pool.submit(bob.http.get, f"/api/jobs/{jobs[bob.id].id}/export/txt")
            assert quick.result(timeout=3).status_code == 200
            assert not any(request.done() for request in waiting)
        finally:
            release.set()
        assert [request.result(timeout=5).text for request in waiting] == ["slow", "slow"]


def test_a_burn_refused_for_lack_of_disk_space_says_so(service, monkeypatch):
    job = service.finished(ADMIN_ID)
    monkeypatch.setattr("shutil.disk_usage", lambda _path: SimpleNamespace(free=1000))
    refused = service.admin.post(f"/api/jobs/{job.id}/renders", files=VIDEO)
    assert refused.status_code == 503
    assert "磁碟剩餘空間不到 2 GB" in refused.json()["detail"]
    assert "已達上限" not in refused.json()["detail"]


def test_too_many_exports_are_refused_without_leaving_files_behind(service, monkeypatch):
    alice = service.add("Alice")
    job = service.submit(alice.id)
    _wait(lambda: job.done)

    def busy(*_):
        raise ExportBusy("同時匯出的工作太多，請稍後再試")

    monkeypatch.setattr(main_module, "render_in_turn", busy)
    refused = [
        alice.http.get(f"/api/jobs/{job.id}/export/ass"),
        alice.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO),
    ]
    for response in refused:
        assert (response.status_code, response.json()["detail"]) == (503, "同時匯出的工作太多，請稍後再試")
    assert list((service.data / "renders").iterdir()) == []


@pytest.mark.parametrize("stuck", ["sessions", "result", "glossary"])
def test_a_deletion_that_fails_can_be_repeated(service, monkeypatch, stuck):
    alice = service.add("Alice")
    service.browser(alice.token)
    job = service.finished(alice.id)
    assert alice.http.put("/api/glossary", json={"hotwords": "王小明", "replacements": []}).status_code == 200
    glossary = service.data / "glossaries" / f"{alice.id}.json"
    unlink, write = Path.unlink, sessions_module.write_atomic
    sessions = service.data / "sessions.json"
    blocked = {"result": service.result(job), "glossary": glossary, "sessions": sessions}[stuck]

    def refuse_unlink(path, missing_ok=False):
        if path == blocked:
            raise PermissionError("檔案使用中")
        unlink(path, missing_ok=missing_ok)

    def refuse_write(*_args):
        raise PermissionError("檔案使用中")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", refuse_unlink)
        if stuck == "sessions":
            patched.setattr(sessions_module, "write_atomic", refuse_write)
        failing = TestClient(service.app, raise_server_exceptions=False, headers={"Authorization": f"Bearer {TOKEN}"})
        assert failing.delete(f"/api/users/{alice.id}").status_code == 500
    assert sessions_module.write_atomic is write
    assert [user["id"] for user in service.admin.get("/api/users").json()["users"]] == [alice.id]
    assert service.admin.delete(f"/api/users/{alice.id}").json() == {"users": []}
    assert not service.result(job).exists()
    assert not glossary.exists()
    assert service.queue.get(job.id) is None


def test_a_deletion_that_cannot_remove_a_waiting_recording_can_be_repeated(service, monkeypatch):
    alice = service.add("Alice")
    service.running(alice.id)
    waiting = [service.submit(alice.id) for _ in range(2)]
    unlink = Path.unlink

    def refuse(path, missing_ok=False):
        if path == waiting[0].audio_path:
            raise PermissionError("檔案使用中")
        unlink(path, missing_ok=missing_ok)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", refuse)
        failing = TestClient(service.app, raise_server_exceptions=False, headers={"Authorization": f"Bearer {TOKEN}"})
        assert failing.delete(f"/api/users/{alice.id}").status_code == 500
    assert [job.status for job in waiting] == [JobStatus.CANCELLED] * 2
    assert waiting[0].audio_path.exists()
    assert service.admin.delete(f"/api/users/{alice.id}").json() == {"users": []}
    assert not waiting[0].audio_path.exists()


def test_the_recording_of_a_running_job_is_deleted_only_by_the_worker(service, monkeypatch):
    alice = service.add("Alice")
    job = service.running(alice.id)
    unlink, cancel = Path.unlink, service.queue.cancel
    deleting, finish = threading.Event(), threading.Event()
    deleted_by = []

    def watched(path, missing_ok=False):
        if path == job.audio_path:
            deleted_by.append(threading.current_thread())
            deleting.set()
            finish.wait(5)
        unlink(path, missing_ok=missing_ok)

    def cancel_and_wait(job_id):
        cancelled = cancel(job_id)
        service.inference.release.set()
        assert deleting.wait(5)
        return cancelled

    monkeypatch.setattr(Path, "unlink", watched)
    monkeypatch.setattr(service.queue, "cancel", cancel_and_wait)
    try:
        assert service.admin.delete(f"/api/users/{alice.id}").json() == {"users": []}
    finally:
        finish.set()
    _wait(lambda: service.queue.get(job.id) is None)
    assert len(deleted_by) == 1
    assert not job.audio_path.exists()


def test_a_job_that_finishes_right_before_its_user_is_gone_does_not_stay(service, monkeypatch):
    alice = service.add("Alice")
    delete = UserStore.delete
    late = []

    def finish_first(store, user_id):
        late.append(service.finished(user_id))
        return delete(store, user_id)

    monkeypatch.setattr(UserStore, "delete", finish_first)
    assert service.admin.delete(f"/api/users/{alice.id}").status_code == 200
    assert service.queue.get(late[0].id) is None
    assert not service.result(late[0]).exists()


def test_a_glossary_saved_while_its_user_is_deleted_does_not_stay(service, monkeypatch):
    alice = service.add("Alice")
    save = GlossaryStore.save

    def then_delete(store, glossary):
        assert service.admin.delete(f"/api/users/{alice.id}").status_code == 200
        return save(store, glossary)

    monkeypatch.setattr(GlossaryStore, "save", then_delete)
    refused = alice.http.put("/api/glossary", json={"hotwords": "王小明", "replacements": []})
    assert (refused.status_code, refused.json()["detail"]) == (401, "這個帳號已經刪除")
    assert not (service.data / "glossaries" / f"{alice.id}.json").exists()


def test_a_burn_that_runs_while_its_user_is_deleted_leaves_nothing(service):
    alice = service.add("Alice")
    job = service.finished(alice.id)
    service.renders._command = lambda: [sys.executable, "-c", "import time; time.sleep(30)"]
    service.renders.start()
    started = alice.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO).json()
    render = service.renders.get(started["id"])
    _wait(lambda: render.process is not None)
    assert service.admin.delete(f"/api/users/{alice.id}").status_code == 200
    assert service.admin.get(f"/api/renders/{render.id}").status_code == 404
    _wait(lambda: not render.directory.exists())
    assert render.status == "cancelled"


def test_a_reset_ends_every_way_in_but_keeps_the_work(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    _set_password(alice, PASSWORD)
    alice.http.put("/api/glossary", json={"hotwords": "王小明", "replacements": []})
    browser, other_browser = service.browser(alice.token), service.browser(bob.token)
    job = service.finished(alice.id)

    answer = service.admin.post(f"/api/users/{alice.id}/reset").json()
    assert (answer["user"]["id"], answer["user"]["has_password"], answer["user"]["has_agent_token"]) == (
        alice.id,
        False,
        False,
    )
    for http in (alice.http, alice.agent, browser):
        assert http.get("/api/jobs").status_code == 401
    assert _login(service.client(None), alice.token).status_code == 401
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 401
    renewed = service.browser(answer["token"])
    assert renewed.get("/api/account").json()["id"] == alice.id
    assert _job_ids(renewed) == {job.id}
    assert renewed.get("/api/glossary").json()["hotwords"] == "王小明"
    assert other_browser.get("/api/jobs").status_code == 200
    assert bob.agent.get("/api/jobs").status_code == 200


def test_renewing_the_own_token_signs_out_the_other_browsers(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    laptop, phone, other = service.browser(alice.token), service.browser(alice.token), service.browser(bob.token)
    assert laptop.get("/api/sessions").json() == {"count": 2}
    assert laptop.post("/api/account/token", json={"current": bob.token}).status_code == 403
    assert alice.http.get("/api/jobs").status_code == 200
    token = laptop.post("/api/account/token", json={"current": alice.token}).json()["token"]
    assert alice.http.get("/api/jobs").status_code == 401
    assert service.client(token).get("/api/account").json()["id"] == alice.id
    assert [http.get("/api/jobs").status_code for http in (laptop, phone, other)] == [200, 401, 200]
    assert alice.agent.get("/api/jobs").status_code == 401


def test_a_token_is_not_renewed_when_the_other_browsers_cannot_be_signed_out(service, monkeypatch):
    alice = service.add("Alice")
    service.browser(alice.token)

    def refuse(*_args, **_options):
        raise PermissionError("檔案使用中")

    with monkeypatch.context() as patched:
        patched.setattr(sessions_module, "write_atomic", refuse)
        patched.setattr(Path, "unlink", refuse)
        failing = TestClient(
            service.app, raise_server_exceptions=False, headers={"Authorization": f"Bearer {alice.token}"}
        )
        assert failing.post("/api/account/token", json={"current": alice.token}).status_code == 500
    token = alice.http.post("/api/account/token", json={"current": alice.token}).json()["token"]
    assert service.client(token).get("/api/account").json()["id"] == alice.id


def test_changing_the_password_needs_the_current_secret_and_signs_out_the_other_browsers(service):
    alice = service.add("Alice")
    laptop, phone = service.browser(alice.token), service.browser(alice.token)
    path = "/api/account/password"
    assert laptop.put(path, json={"current": alice.agent_token, "password": PASSWORD}).status_code == 403
    weak = laptop.put(path, json={"current": alice.token, "password": "alice-tram-73"})
    assert (weak.status_code, weak.json()["detail"]) == (422, "密碼不能包含自己的帳號")
    assert phone.get("/api/account").json()["has_password"] is False
    assert laptop.put(path, json={"current": alice.token, "password": PASSWORD}).json()["token"] is None
    assert [http.get("/api/jobs").status_code for http in (laptop, phone)] == [200, 401]
    assert alice.agent.get("/api/jobs").status_code == 200
    token = laptop.put(path, json={"current": PASSWORD, "password": OTHER_PASSWORD}).json()["token"]
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 401
    assert _password_login(service.client(None), "Alice", OTHER_PASSWORD).status_code == 204
    assert [http.get("/api/jobs").status_code for http in (alice.http, alice.agent, service.client(token))] == [
        401,
        401,
        200,
    ]


@pytest.mark.parametrize("action", ["password", "token", "others"])
def test_a_copied_login_does_not_survive_the_recovery(service, action):
    alice = service.add("Alice")
    browser = service.browser(alice.token)
    copied = browser.cookies["breeze_asr_session"]
    thief = service.client(None)
    thief.cookies.set("breeze_asr_session", copied)
    assert thief.get("/api/jobs").status_code == 200
    answer = {
        "password": lambda: browser.put("/api/account/password", json={"current": alice.token, "password": PASSWORD}),
        "token": lambda: browser.post("/api/account/token", json={"current": alice.token}),
        "others": lambda: browser.delete("/api/sessions"),
    }[action]()
    assert answer.status_code == 200
    assert browser.cookies["breeze_asr_session"] != copied
    assert [http.get("/api/jobs").status_code for http in (browser, thief)] == [200, 401]
    assert browser.get("/api/sessions").json() == {"count": 1}


def test_what_a_thief_added_ends_when_the_owner_recovers(service):
    alice = service.add("Alice")
    planted = alice.http.put("/api/account/password", json={"current": alice.token, "password": PASSWORD})
    assert planted.status_code == 200
    renewed = service.browser(alice.token).post("/api/account/token", json={"current": alice.token}).json()
    assert renewed["password_removed"] is True
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 401
    assert alice.agent.get("/api/jobs").status_code == 401

    owner = service.client(renewed["token"])
    owner.put("/api/account/password", json={"current": renewed["token"], "password": PASSWORD})
    kept = owner.post("/api/account/token", json={"current": PASSWORD}).json()
    assert kept["password_removed"] is False
    assert _password_login(service.client(None), "Alice", PASSWORD).status_code == 204


def test_recovery_says_how_many_jobs_are_still_shared(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    job, public = service.finished(alice.id), service.finished(alice.id)
    service.finished(alice.id)
    _share(alice, job, bob)
    _share(alice, public, public=True)
    assert {listed["id"] for listed in alice.http.get("/api/jobs").json()["jobs"] if listed["shared"]} == {
        job.id,
        public.id,
    }
    assert not any(listed["shared"] for listed in bob.http.get("/api/jobs").json()["jobs"])
    changed = alice.http.put("/api/account/password", json={"current": alice.token, "password": PASSWORD})
    assert changed.json()["shared_jobs"] == 2
    assert alice.http.post("/api/account/token", json={"current": PASSWORD}).json()["shared_jobs"] == 2
    assert service.admin.post(f"/api/users/{alice.id}/reset").json()["shared_jobs"] == 2


def test_a_password_change_on_a_full_disk_still_signs_the_other_browsers_out(service, monkeypatch):
    alice = service.add("Alice")
    stolen = service.browser(alice.token)

    def full(*_args):
        raise OSError("No space left on device")

    failing = TestClient(service.app, raise_server_exceptions=False, headers=alice.http.headers)
    failing.cookies = service.browser(alice.token).cookies
    copied = service.client(None)
    copied.cookies = failing.cookies
    with monkeypatch.context() as patched:
        patched.setattr(sessions_module, "write_atomic", full)
        patched.setattr(users_module, "write_atomic", full)
        change = {"current": alice.token, "password": PASSWORD}
        refused = failing.put("/api/account/password", json=change)
        assert (refused.status_code, "密碼與權杖都沒有變" in refused.json()["detail"]) == (500, True)
        renewed = failing.post("/api/account/token", json={"current": alice.token})
        assert renewed.status_code == 500
    assert stolen.get("/api/jobs").status_code == 401
    assert copied.get("/api/jobs").status_code == 401
    signed_in = service.client(None)
    signed_in.cookies = failing.cookies
    assert signed_in.get("/api/jobs").status_code == 200
    assert alice.http.get("/api/jobs").status_code == 200


def test_a_refused_password_change_keeps_every_browser_signed_in(service, monkeypatch):
    alice = service.add("Alice")
    browser, other = service.browser(alice.token), service.browser(alice.token)
    seen = []

    def busy(*_args):
        seen.append(other.get("/api/jobs").status_code)
        raise users_module.PasswordChecksBusy("同時登入的人太多，請稍後再試")

    with monkeypatch.context() as patched:
        patched.setattr(users_module.UserStore, "_derive", busy)
        change = {"current": alice.token, "password": PASSWORD}
        assert browser.put("/api/account/password", json=change).status_code == 503
    assert seen == [200]
    assert [client.get("/api/jobs").status_code for client in (browser, other)] == [200, 200]


def test_a_reset_on_a_full_disk_still_signs_the_user_out(service, monkeypatch):
    alice = service.add("Alice")
    browser = service.browser(alice.token)

    def full(*_args):
        raise OSError("No space left on device")

    failing = TestClient(service.app, raise_server_exceptions=False, headers={"Authorization": f"Bearer {TOKEN}"})
    with monkeypatch.context() as patched:
        patched.setattr(sessions_module, "write_atomic", full)
        patched.setattr(users_module, "write_atomic", full)
        assert failing.post(f"/api/users/{alice.id}/reset").status_code == 500
        assert browser.get("/api/jobs").status_code == 401
        assert service.admin.get("/api/jobs").status_code == 200


def test_a_request_that_was_still_arriving_when_the_login_ended_is_refused(service):
    alice = service.add("Alice")
    browser = service.browser(alice.token)
    other_administrator = service.browser(TOKEN)
    job = service.finished(alice.id)
    path = f"/api/jobs/{job.id}/speakers/S1"
    name = '{"name": "小偷"}'.encode()

    for http, end in (
        (browser, lambda: service.admin.post(f"/api/users/{alice.id}/reset")),
        (service.browser(TOKEN), lambda: other_administrator.delete("/api/sessions")),
    ):

        def slowly(end=end):
            yield name[:4]
            end()
            yield name[4:]

        headers = {"Content-Type": "application/json", "Content-Length": str(len(name))}
        answer = http.patch(path, content=slowly(), headers=headers)
        assert answer.status_code == 401
    assert job.transcript.speakers[0].name == "說話者 1"


def test_a_malformed_transcript_is_refused_at_its_first_error(service):
    alice = service.add("Alice")
    path = f"/api/jobs/{service.finished(alice.id).id}/transcript"
    many = {"revision": 0, "segments": [{}] * 1000, "speakers": [{}] * 1000}
    refused = alice.http.put(path, json=many)
    assert refused.status_code == 422
    assert len(refused.json()["detail"]) < 10
    endless = '{"revision": 0, "segments": [{"start": NaN, "end": 1, "text": "a", "speaker": null}], "speakers": null}'
    refused = alice.http.put(path, content=endless, headers={"content-type": "application/json"})
    assert refused.status_code == 422


def test_a_large_body_is_not_read_for_a_job_the_sender_cannot_use(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    done, shared, unfinished = service.finished(alice.id), service.finished(alice.id), service.running(alice.id)
    _share(alice, shared, bob)
    read = []

    def body():
        read.append(1)
        yield b"{}"

    for http, method, path, status in (
        (bob.http, "PUT", f"/api/jobs/{done.id}/transcript", 404),
        (bob.http, "PUT", f"/api/jobs/{shared.id}/transcript", 403),
        (bob.http, "POST", f"/api/jobs/{done.id}/renders", 404),
        (alice.http, "POST", f"/api/jobs/{unfinished.id}/renders", 409),
        (alice.http, "PUT", "/api/jobs/missing/transcript", 404),
    ):
        refused = http.request(method, path, content=body(), headers={"Content-Length": "2"})
        assert (refused.status_code, read) == (status, []), path
    assert alice.http.put(f"/api/jobs/{done.id}/transcript", content=body(), headers={"Content-Length": "2"})
    assert read == [1]


def test_wrong_logins_for_unknown_accounts_do_not_lock_real_ones(service, monkeypatch):
    alice = service.add("Alice")
    _set_password(alice, PASSWORD)
    monkeypatch.setattr(main_module, "_LOGIN_FAILURES_PER_MINUTE", 10_000)
    monkeypatch.setattr(main_module, "_PASSWORD_FAILURES_PER_HOUR", 2)
    monkeypatch.setattr(main_module, "_MAX_LOGIN_SOURCES", 3)
    crowded = TestClient(_app(service.data, TOKEN, AGENT))
    for name in range(20):
        assert _password_login(crowded, f"nobody{name}", OTHER_PASSWORD).status_code == 401
    assert _password_login(crowded, "Alice", PASSWORD).status_code == 204
    for _ in range(2):
        assert _password_login(crowded, "Alice", OTHER_PASSWORD).status_code == 401
    assert _password_login(crowded, "Alice", PASSWORD).status_code == 429


def test_a_burn_uses_the_transcript_only_while_the_job_is_shared(service, monkeypatch):
    alice, bob = service.add("Alice"), service.add("Bob")
    job = service.finished(alice.id)
    _share(alice, job, bob)
    count = main_module.count_frames

    def unshare(*args):
        assert alice.http.put(f"/api/jobs/{job.id}/sharing", json={"public": False, "users": []}).status_code == 200
        return count(*args)

    monkeypatch.setattr(main_module, "count_frames", unshare)
    assert bob.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO).status_code == 404
    assert list((service.data / "renders").iterdir()) == []


def _most_at_once(run, users: list[str]) -> tuple[int, int]:
    running, seen = [], []
    lock = threading.Lock()

    def work(user):
        with lock:
            running.append(user)
            seen.append((len(running), running.count(user)))
        time.sleep(0.05)
        with lock:
            running.remove(user)

    with ThreadPoolExecutor(len(users)) as pool:
        list(pool.map(lambda user: run(user, work), users))
    return max(total for total, _ in seen), max(own for _, own in seen)


def test_uploads_are_decoded_a_few_at_a_time(service, monkeypatch):
    people = {f"User{number}": service.add(f"User{number}") for number in range(8)}

    def upload(name, work):
        def decode(_source, _seconds, _pixels, target):
            work(name)
            target.write_bytes(bytes(64))
            return 1.0, []

        monkeypatch.setattr(main_module, "decode_to_file", decode)
        assert people[name].http.post("/api/jobs", data=JOB_FORM, files=RECORDING).status_code == 202

    assert _most_at_once(upload, list(people))[0] == main_module._DECODES


def test_one_user_does_not_take_every_place_for_decoding():
    decodes = main_module._Decodes(4, 2, 10)

    def decode(user, work):
        with decodes.turn(user):
            work(user)

    assert _most_at_once(decode, ["alice"] * 6) == (2, 2)
    assert _most_at_once(decode, ["alice"] * 6 + ["bob"] * 3 + ["carol"] * 3) == (4, 2)
    assert not decodes._running


def test_nobody_waits_forever_for_a_place_to_decode(service, monkeypatch):
    decodes = main_module._Decodes(2, 1, 0.05)
    with decodes.turn("alice"):
        with pytest.raises(QueueFull), decodes.turn("alice"):
            pass
        with decodes.turn("bob"), pytest.raises(QueueFull), decodes.turn("carol"):
            pass
    assert not decodes._running

    alice = service.add("Alice")
    job = service.finished(alice.id)

    def busy(*_args):
        raise QueueFull(main_module._DECODES_BUSY)

    monkeypatch.setattr(main_module._Decodes, "turn", busy)
    refused = [
        alice.http.post("/api/jobs", data=JOB_FORM, files=RECORDING),
        alice.http.post(f"/api/jobs/{job.id}/renders", files=VIDEO),
    ]
    assert [(answer.status_code, answer.json()["detail"]) for answer in refused] == [
        (503, main_module._DECODES_BUSY)
    ] * 2
    assert list((service.data / "renders").iterdir()) == []


def test_an_agent_token_is_replaced_and_revoked_by_its_user(service):
    alice = service.add("Alice")
    path = "/api/account/agent-token"
    assert alice.http.post(path, json={"current": "wrong"}).status_code == 403
    token = alice.http.post(path, json={"current": alice.token}).json()["token"]
    replaced = service.client(token)
    assert alice.agent.get("/api/jobs").status_code == 401
    assert replaced.get("/api/jobs").status_code == 200
    for method, target in (("POST", path), ("DELETE", path), ("POST", "/api/account/token"), ("PUT", "/api/glossary")):
        refused = replaced.request(method, target, json={"current": alice.token})
        assert (refused.status_code, refused.json()["detail"]) == (403, ONLY_FOR_AGENTS), target
    assert alice.http.delete(path).status_code == 204
    assert replaced.get("/api/jobs").status_code == 401
    assert alice.http.get("/api/account").json()["has_agent_token"] is False


def test_the_secrets_of_the_administrator_are_not_changed_on_the_page(service):
    current = {"current": TOKEN}
    for method, path, body in (
        ("PUT", "/api/account/password", current | {"password": PASSWORD}),
        ("POST", "/api/account/token", current),
        ("POST", "/api/account/agent-token", current),
        ("DELETE", "/api/account/agent-token", None),
    ):
        refused = service.admin.request(method, path, json=body)
        assert refused.status_code == 409, path
        assert ".env" in refused.json()["detail"]
    assert not (service.data / "users.json").exists()
    assert service.admin_agent.get("/api/jobs").status_code == 200


def test_signing_out_other_browsers_leaves_other_users_alone(service):
    alice, bob = service.add("Alice"), service.add("Bob")
    laptop, phone, other = service.browser(alice.token), service.browser(alice.token), service.browser(bob.token)
    administrator = service.browser(TOKEN)
    assert [http.get("/api/sessions").json()["count"] for http in (laptop, other, administrator)] == [2, 1, 1]
    assert laptop.delete("/api/sessions").json() == {"count": 1}
    assert [http.get("/api/jobs").status_code for http in (laptop, phone, other, administrator)] == [200, 401, 200, 200]


def test_an_old_tab_cannot_act_as_the_person_who_signed_in_later(service, caplog):
    alice, bob = service.add("Alice"), service.add("Bob")
    browser = service.browser(alice.token)
    old_tab, new_tab = {"X-ListenMiao-User": alice.id}, {"X-ListenMiao-User": bob.id}
    glossary = {"hotwords": "Alice 的熱詞", "replacements": []}
    assert browser.get("/api/config", headers=old_tab).json()["user"]["id"] == alice.id
    assert _login(browser, bob.token).status_code == 204
    for refused in (
        browser.get("/api/jobs", headers=old_tab),
        browser.put("/api/glossary", headers=old_tab, json=glossary),
        browser.get("/api/jobs", headers=[("X-ListenMiao-User", bob.id), ("X-ListenMiao-User", alice.id)]),
        browser.get("/api/jobs", headers={"X-ListenMiao-User": ""}),
    ):
        assert refused.status_code == 401
        assert refused.json()["detail"] == "這個瀏覽器已經改用別的帳號登入，請重新登入"
    [logged] = [line for line in caplog.messages if "改用別的帳號" in line]
    assert logged.startswith("PUT /api/glossary 被拒絕（401）")
    assert bob.http.get("/api/glossary").json()["hotwords"] == ""
    assert browser.get("/api/jobs", headers=new_tab).status_code == 200
    assert browser.get("/api/jobs").status_code == 200


def test_config_names_the_user_and_offers_sharing_when_there_is_someone_to_share_with(service):
    def shown(http):
        config = http.get("/api/config").json()
        return config["user"], config["sharing"]

    administrator = {"id": "admin", "name": "管理員", "admin": True}
    assert shown(service.admin) == (administrator, False)
    alice = service.add("Alice")
    assert shown(service.admin) == (administrator, True)
    assert shown(service.admin_agent) == (administrator | {"admin": False}, True)
    assert shown(alice.http) == ({"id": alice.id, "name": "Alice", "admin": False}, False)
    service.add("Bob")
    assert shown(alice.http)[1] is True


def _watching_service(tmp_path, monkeypatch) -> tuple[TestClient, dict]:
    watched = {}

    class RecordingWatcher(main_module.FolderWatcher):
        def __init__(self, settings, queue, enqueue, font) -> None:
            super().__init__(settings, queue, enqueue, font)
            watched.update(watcher=self, enqueue=enqueue)

    monkeypatch.setattr(main_module, "FolderWatcher", RecordingWatcher)
    folder = tmp_path / "收件匣"
    settings = replace(
        _settings(tmp_path),
        access_token=TOKEN,
        agent_token=AGENT,
        watch=WatchSettings(folder, MODEL, "off", False, ("srt",), 1),
    )
    return TestClient(create_app(settings)), watched


def test_the_watched_folder_is_shown_only_to_the_administrator(tmp_path, monkeypatch):
    http, _ = _watching_service(tmp_path, monkeypatch)
    administrator = {"Authorization": f"Bearer {TOKEN}"}
    token = http.post("/api/users", json={"name": "Alice"}, headers=administrator).json()["token"]
    watch = {
        name: http.get("/api/config", headers={"Authorization": f"Bearer {secret}"}).json()["watch"]
        for name, secret in (("administrator", TOKEN), ("agent", AGENT), ("user", token))
    }
    assert watch["administrator"]["directory"] == "收件匣"
    assert watch["agent"] == watch["administrator"]
    assert watch["user"] is None


def test_watched_recordings_belong_to_the_administrator_and_use_that_glossary(tmp_path, monkeypatch):
    http, watched = _watching_service(tmp_path, monkeypatch)
    administrator = {"Authorization": f"Bearer {TOKEN}"}
    token = http.post("/api/users", json={"name": "Alice"}, headers=administrator).json()["token"]
    alice = {"Authorization": f"Bearer {token}"}
    for headers, hotwords in ((administrator, "王小明"), (alice, "陳美玲")):
        body = {"hotwords": hotwords, "replacements": []}
        assert http.put("/api/glossary", headers=headers, json=body).status_code == 200
    monkeypatch.setattr(main_module.HotwordsCounter, "check", lambda *_: None)
    monkeypatch.setattr(main_module, "probe_media", lambda *_: MediaInfo(seconds=1.0, video_size=None))

    def decode(_source, _seconds, _pixels, target):
        target.write_bytes(bytes(64))
        return 1.0, []

    monkeypatch.setattr(main_module, "decode_to_file", decode)
    (tmp_path / "jobs").mkdir()
    job = watched["enqueue"](tmp_path / "收件匣" / "週會.m4a")
    assert (job.owner, job.hotwords) == (ADMIN_ID, "王小明")
    assert http.get(f"/api/jobs/{job.id}", headers=administrator).json()["mine"] is True
    assert http.get(f"/api/jobs/{job.id}", headers=alice).status_code == 404


def test_a_watched_file_that_became_a_link_while_it_waited_is_not_opened(tmp_path, monkeypatch):
    replaced, opened = [], []
    inside, turn = main_module.FolderWatcher._inside, main_module._Decodes.turn

    def waited(decodes, owner):
        replaced.append(owner)
        return turn(decodes, owner)

    monkeypatch.setattr(main_module._Decodes, "turn", waited)
    monkeypatch.setattr(main_module.FolderWatcher, "_inside", lambda self, path: inside(self, path) and not replaced)
    monkeypatch.setattr(main_module.HotwordsCounter, "check", lambda *_: None)
    monkeypatch.setattr(main_module, "decode_to_file", lambda source, *_: opened.append(source))
    watcher = _watching_service(tmp_path, monkeypatch)[1]["watcher"]
    folder = tmp_path / "收件匣"
    folder.mkdir(exist_ok=True)
    (tmp_path / "jobs").mkdir()
    (folder / "週會.m4a").write_bytes(b"abc")
    for _ in range(3):
        watcher.scan()
    assert replaced == [ADMIN_ID]
    assert opened == []
    assert [path.name for path in folder.iterdir()] == ["週會.m4a"]


def test_turning_the_token_off_with_existing_users_stops_the_service(tmp_path):
    http = TestClient(_app(tmp_path, TOKEN), headers={"Authorization": f"Bearer {TOKEN}"})
    assert http.post("/api/users", json={"name": "Alice"}).status_code == 201
    with pytest.raises(ConfigError, match=r"1 位使用者，ASR_ACCESS_TOKEN 不可以是 off.*先在網頁的「帳號」刪除他們"):
        _app(tmp_path, None)
    (tmp_path / "users.json").rename(tmp_path / "users.json.bak")
    assert TestClient(_app(tmp_path, None)).get("/api/jobs").status_code == 200


def test_damaged_accounts_stop_the_service_whether_or_not_a_token_is_set(tmp_path):
    (tmp_path / "users.json").write_text("{", encoding="utf-8")
    for token in (TOKEN, None):
        with pytest.raises(ConfigError, match="無法讀取使用者清單"):
            _app(tmp_path, token)


def test_without_a_token_everyone_is_the_administrator_and_there_are_no_accounts(tmp_path):
    http = TestClient(_app(tmp_path, None))
    config = http.get("/api/config").json()
    assert (config["login"], config["sharing"]) == (False, False)
    assert config["user"] == {"id": "admin", "name": "管理員", "admin": True}
    glossary = {"hotwords": "王小明", "replacements": []}
    assert http.put("/api/glossary", json=glossary).json() == glossary
    assert json.loads((tmp_path / "glossary.json").read_text(encoding="utf-8")) == glossary
    for path in ("/api/jobs", "/api/voices", "/api/performance"):
        assert http.get(path, headers={"Authorization": "Bearer anything"}).status_code == 200, path
    current = {"current": TOKEN}
    for method, path, body in (
        ("GET", "/api/account", None),
        ("PUT", "/api/account/password", current | {"password": PASSWORD}),
        ("POST", "/api/account/token", current),
        ("POST", "/api/account/agent-token", current),
        ("DELETE", "/api/account/agent-token", None),
        ("GET", "/api/users", None),
        ("POST", "/api/users", {"name": "Alice"}),
        ("POST", "/api/users/abc/reset", None),
        ("DELETE", "/api/users/abc", None),
        ("GET", "/api/sessions", None),
        ("DELETE", "/api/sessions", None),
        ("POST", "/api/session", {"token": TOKEN}),
        ("DELETE", "/api/session", None),
    ):
        assert http.request(method, path, json=body).status_code == 404, (method, path)
    assert not (tmp_path / "users.json").exists()


def test_what_was_saved_before_there_were_users_belongs_to_the_administrator(tmp_path, monkeypatch):
    glossary = {"hotwords": "王小明", "replacements": []}
    (tmp_path / "glossary.json").write_text(json.dumps(glossary), encoding="utf-8")
    first = _Service(tmp_path, monkeypatch)
    job = first.finished(ADMIN_ID)
    first.stop()
    record = json.loads(first.result(job).read_text(encoding="utf-8"))
    for added in ("owner", "public", "shared_with"):
        del record[added]
    first.result(job).write_text(json.dumps(record), encoding="utf-8")

    voices = (
        tmp_path
        / "voices"
        / f"{main_module.load_catalog(_settings(tmp_path).models_file).speakers.embedding.slug}.json"
    )
    VoiceLibrary(voices).remember("小明", _voiceprint(1, 0), ADMIN_ID)
    stored = json.loads(voices.read_text(encoding="utf-8"))
    del stored["voices"][0]["owner"]
    voices.write_text(json.dumps(stored), encoding="utf-8")

    sessions = tmp_path / "sessions.json"
    cookie = SessionStore(sessions, TOKEN, time.time).create(ADMIN_ID)
    logins = json.loads(sessions.read_text(encoding="utf-8"))
    logins["sessions"] = {key: login["expires"] for key, login in logins["sessions"].items()}
    sessions.write_text(json.dumps(logins), encoding="utf-8")

    second = _Service(tmp_path, monkeypatch)
    try:
        alice = second.add("Alice")
        browser = TestClient(second.app, cookies={"breeze_asr_session": cookie})
        assert browser.get("/api/account").json()["admin"] is True
        opened = browser.get(f"/api/jobs/{job.id}").json()
        assert (opened["mine"], opened["sharing"]) == (True, {"public": False, "users": []})
        assert browser.get("/api/glossary").json() == glossary
        for http, removable in ((browser, True), (alice.http, False)):
            [voice] = http.get("/api/voices").json()["voices"]
            assert (voice["owner"]["id"], voice["removable"]) == (ADMIN_ID, removable)
        assert _job_ids(alice.http) == set()
        assert alice.http.get(f"/api/jobs/{job.id}").status_code == 404
        assert alice.http.get("/api/glossary").json()["hotwords"] == ""
    finally:
        second.stop()
