from dataclasses import replace

import httpx
import numpy as np
import pytest

from app import backend_remote
from app.catalog import RemoteBackend

REMOTE = RemoteBackend(
    url="http://asr-service:9001",
    api_key_env="TEST_ASR_KEY",
    fields={},
    poll_seconds=0.01,
    timeout_seconds=5.0,
    job_timeout_seconds=5.0,
)


def _run(monkeypatch, reply, remote: RemoteBackend = REMOTE, audio_seconds: float = 100.0):
    def client(remote: RemoteBackend) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(reply), base_url=remote.url)

    monkeypatch.setattr(backend_remote, "_client", client)
    return backend_remote.transcribe(remote, np.zeros(16000, dtype=np.float32), audio_seconds, lambda _: None)


def _transcribe(monkeypatch, items: list[dict], audio_seconds: float):
    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        return httpx.Response(200, json={"status": "done", "segments": items})

    return _run(monkeypatch, reply, audio_seconds=audio_seconds)


def test_segment_without_end_time_ends_where_the_next_segment_starts(monkeypatch):
    items = [
        {"start_time": 0.0, "end_time": 26.96, "text": " 一 "},
        {"start_time": 26.96, "end_time": None, "text": "二"},
        {"start_time": 56.96, "end_time": 60.0, "text": " "},
        {"start_time": 60.0, "text": "三"},
    ]
    segments, text = _transcribe(monkeypatch, items, 100.0)
    assert [(s.text, s.start, s.end) for s in segments] == [
        ("一", 0.0, 26.96),
        ("二", 26.96, 56.96),
        ("三", 60.0, 100.0),
    ]
    assert text == "一\n二\n三"


def test_a_poll_that_cannot_connect_is_retried_until_the_job_finishes(monkeypatch):
    polls = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        polls.append(request)
        if len(polls) < 3:
            raise httpx.ConnectError("連線中斷", request=request)
        return httpx.Response(200, json={"status": "done", "segments": [{"start_time": 0.0, "text": "一"}]})

    segments, _ = _run(monkeypatch, reply)
    assert [s.text for s in segments] == ["一"]
    assert len(polls) == 3


def test_polls_that_keep_failing_give_up_when_the_job_timeout_passes(monkeypatch):
    polls = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        polls.append(request)
        raise httpx.ConnectError("連線中斷", request=request)

    with pytest.raises(backend_remote.RemoteError, match="連線失敗"):
        _run(monkeypatch, reply, replace(REMOTE, timeout_seconds=2.0, job_timeout_seconds=0.05))
    assert len(polls) < 50


def test_a_job_the_remote_no_longer_has_fails_without_retrying(monkeypatch):
    polls = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        polls.append(request)
        return httpx.Response(404, json={"detail": "not found"})

    with pytest.raises(backend_remote.RemoteError, match="HTTP 404"):
        _run(monkeypatch, reply)
    assert len(polls) == 1


def test_replies_missing_expected_fields_are_reported_as_remote_errors(monkeypatch):
    def no_job_id(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "j1"})

    def no_start_time(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        return httpx.Response(200, json={"status": "done", "segments": [{"text": "一"}]})

    def null_job_id(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"job_id": None})

    with pytest.raises(backend_remote.RemoteError, match="job_id"):
        _run(monkeypatch, no_job_id)
    with pytest.raises(backend_remote.RemoteError, match="job_id"):
        _run(monkeypatch, null_job_id, replace(REMOTE, job_timeout_seconds=0.2))
    with pytest.raises(backend_remote.RemoteError, match="段落格式不符"):
        _run(monkeypatch, no_start_time)


def test_polls_that_keep_failing_give_up_after_the_request_timeout(monkeypatch):
    polls = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        polls.append(request)
        raise httpx.ConnectError("連線中斷", request=request)

    with pytest.raises(backend_remote.RemoteError, match="連線失敗"):
        _run(monkeypatch, reply, replace(REMOTE, timeout_seconds=0.05, job_timeout_seconds=2.0))
    assert len(polls) < 50


def test_replies_that_are_not_json_objects_are_reported_as_remote_errors(monkeypatch):
    def list_for_the_new_job(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    def list_for_the_poll(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        return httpx.Response(200, json=[])

    with pytest.raises(backend_remote.RemoteError, match="建立工作"):
        _run(monkeypatch, list_for_the_new_job)
    with pytest.raises(backend_remote.RemoteError, match="查詢工作"):
        _run(monkeypatch, list_for_the_poll)


def test_health_check_accepts_a_reply_that_is_not_a_json_object(monkeypatch):
    def client(remote: RemoteBackend) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json="ok")), base_url=remote.url
        )

    monkeypatch.setattr(backend_remote, "_client", client)
    backend_remote.check_health(REMOTE)


def test_segments_out_of_order_are_sorted_by_start_time(monkeypatch):
    items = [
        {"start_time": 5.0, "end_time": 6.0, "text": "二"},
        {"start_time": 1.0, "end_time": 2.0, "text": "一"},
    ]
    segments, text = _transcribe(monkeypatch, items, 100.0)
    assert [(s.text, s.start, s.end) for s in segments] == [("一", 1.0, 2.0), ("二", 5.0, 6.0)]
    assert text == "一\n二"


def test_a_reply_without_segments_gives_an_empty_transcript(monkeypatch):
    assert _transcribe(monkeypatch, [], 100.0) == ([], "")


def test_remote_replies_stay_out_of_errors_and_non_finite_times_are_refused(monkeypatch, caplog):
    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Traceback: /srv/asr/secret.py line 3\n偽造的一行")

    with caplog.at_level("WARNING", logger="app.backend_remote"):
        with pytest.raises(backend_remote.RemoteError) as raised:
            _run(monkeypatch, failing)
    assert "secret" not in str(raised.value)
    assert all("\n" not in r.getMessage() for r in caplog.records)

    def not_a_number(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        return httpx.Response(200, text='{"status": "done", "segments": [{"start_time": NaN, "text": "一"}]}')

    with pytest.raises(backend_remote.RemoteError, match="段落格式不符"):
        _run(monkeypatch, not_a_number)
