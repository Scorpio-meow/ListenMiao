import contextlib
import socket
import ssl
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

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


def test_a_job_id_cannot_lead_to_another_address(monkeypatch):
    paths = []

    def reply(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.raw_path.decode())
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "../../admin?x="})
        return httpx.Response(200, json={"status": "done", "segments": []})

    _run(monkeypatch, reply)
    assert paths[1] == "/v1/transcribe/jobs/..%2F..%2Fadmin%3Fx%3D?include_segments=true"


@pytest.mark.parametrize("job_id", [None, "", ".", ".."])
def test_a_reply_without_a_usable_job_id_is_refused(monkeypatch, job_id):
    with pytest.raises(backend_remote.RemoteError, match="沒有可用的 job_id"):
        _run(monkeypatch, lambda _request: httpx.Response(200, json={"job_id": job_id}))


def test_an_endless_reply_is_cut_off(monkeypatch):
    monkeypatch.setattr(backend_remote, "_MAX_REPLY_BYTES", 1000)
    with pytest.raises(backend_remote.RemoteError, match="回應超過"):
        _run(monkeypatch, lambda _request: httpx.Response(200, text="x" * 1001))


@pytest.mark.parametrize(
    ("opening", "piece"),
    [
        (b"HTTP/1.1 200 OK\r\ncontent-length: 1000000\r\n\r\n", b" "),
        (b"HTTP/1.1 200 OK\r\n\r\n{}", b" "),
        (b"HTTP/1.1 200 OK\r\nx-slow: ", b"x"),
        (b"", b"HTTP/1.1 102 Processing\r\n\r\n"),
    ],
)
def test_a_reply_that_trickles_in_is_cut_off(monkeypatch, opening, piece):
    monkeypatch.setenv("TEST_ASR_KEY", "secret")
    finished = threading.Event()

    def serve(listener: socket.socket) -> None:
        connection, _ = listener.accept()
        with connection:
            connection.recv(65536)
            with contextlib.suppress(OSError):
                connection.sendall(opening)
                while not finished.wait(0.02):
                    connection.sendall(piece)

    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=serve, args=(listener,), daemon=True)
        thread.start()
        remote = replace(REMOTE, url=f"http://127.0.0.1:{listener.getsockname()[1]}", timeout_seconds=0.3)
        guard = threading.Timer(10, finished.set)
        guard.start()
        try:
            with pytest.raises(backend_remote.RemoteError, match="連不上遠端服務"):
                backend_remote.check_health(remote)
            assert not finished.is_set()
        finally:
            guard.cancel()
            finished.set()
            thread.join(10)


def test_a_compressed_reply_is_refused(monkeypatch):
    def reply(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=iter([b"x"]), headers={"content-encoding": "gzip"})

    with pytest.raises(backend_remote.RemoteError, match="壓縮"):
        _run(monkeypatch, reply)


def test_empty_text_is_not_turned_into_a_word(monkeypatch):
    items = [{"start_time": 0.0, "end_time": 1.0, "text": None}, {"start_time": 1.0, "end_time": 2.0, "text": "二"}]
    segments, _ = _transcribe(monkeypatch, items, 100.0)
    assert [s.text for s in segments] == ["二"]


def test_replies_in_the_wrong_shape_are_not_copied_to_the_log(monkeypatch, caplog):
    for answer in (["機密逐字稿"], {"job_id": None, "text": "機密逐字稿"}):
        with pytest.raises(backend_remote.RemoteError):
            _run(monkeypatch, lambda _request, answer=answer: httpx.Response(200, json=answer))
    with pytest.raises(backend_remote.RemoteError):
        _transcribe(monkeypatch, [{"start_time": "機密逐字稿"}], 100.0)
    assert caplog.records
    assert "機密" not in caplog.text


@pytest.mark.parametrize(
    "answer", ["[" * 100_000, '{"status": "done", "segments": [{"start_time": 1%s}]}' % ("0" * 400)]
)
def test_replies_with_absurd_nesting_or_numbers_are_remote_errors(monkeypatch, answer):
    def reply(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(200, json={"job_id": "j1"}) if request.method == "POST" else httpx.Response(200, text=answer)
        )

    with pytest.raises(backend_remote.RemoteError):
        _run(monkeypatch, reply)


@pytest.mark.parametrize(("progress", "shown"), [(int("9" * 400), [1.0]), (0.5, [0.5]), (-1, []), ("x", [])])
def test_progress_stays_between_zero_and_one(monkeypatch, progress, shown):
    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"job_id": "j1"})
        return httpx.Response(200, json={"status": "done", "segments": [], "progress": progress})

    seen = []
    monkeypatch.setattr(
        backend_remote,
        "_client",
        lambda remote: httpx.Client(transport=httpx.MockTransport(reply), base_url=remote.url),
    )
    backend_remote.transcribe(REMOTE, np.zeros(16000, dtype=np.float32), 1.0, seen.append)
    assert seen == shown


@pytest.mark.parametrize(("size", "pause"), [(4096, 0.02), (65536, 0.01)])
def test_an_upload_that_trickles_out_is_cut_off_at_the_job_timeout(monkeypatch, size, pause):
    monkeypatch.setenv("TEST_ASR_KEY", "secret")
    finished = threading.Event()

    def serve(listener: socket.socket) -> None:
        connection, _ = listener.accept()
        with connection, contextlib.suppress(OSError):
            while not finished.wait(pause):
                connection.recv(size)

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, size)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        thread = threading.Thread(target=serve, args=(listener,), daemon=True)
        thread.start()
        remote = replace(
            REMOTE, url=f"http://127.0.0.1:{listener.getsockname()[1]}", timeout_seconds=5.0, job_timeout_seconds=0.5
        )
        guard = threading.Timer(4, finished.set)
        guard.start()
        started = time.monotonic()
        try:
            with pytest.raises(backend_remote.RemoteError, match="上傳錄音到遠端服務超過 0.5 秒"):
                backend_remote.transcribe(remote, np.zeros(16_000_000, dtype=np.float32), 1000.0, lambda _: None)
            assert time.monotonic() - started < 3
            assert not finished.is_set()
        finally:
            guard.cancel()
            finished.set()
            thread.join(10)


def test_the_time_spent_uploading_counts_toward_the_job_timeout(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(
        backend_remote, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda _seconds: None)
    )
    polls = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            clock[0] += 4.0
            return httpx.Response(200, json={"job_id": "j1"})
        polls.append(request)
        clock[0] += 0.6
        return httpx.Response(200, json={"status": "running"})

    with pytest.raises(backend_remote.RemoteError, match="超過 5 秒仍未完成辨識"):
        _run(monkeypatch, reply)
    assert len(polls) == 2


def test_each_small_piece_of_the_recording_has_its_own_time_limit(monkeypatch):
    pieces = []

    class Recorder(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                pieces.extend(len(piece) for piece in request.stream)
                assert int(request.headers["content-length"]) == sum(pieces)
                return httpx.Response(200, json={"job_id": "j1"})
            return httpx.Response(200, json={"status": "done", "segments": []})

    monkeypatch.setenv("TEST_ASR_KEY", "secret")
    monkeypatch.setattr(
        backend_remote, "_client", lambda remote: httpx.Client(transport=Recorder(), base_url=remote.url)
    )
    backend_remote.transcribe(REMOTE, np.zeros(1_000_000, dtype=np.float32), 62.5, lambda _: None)
    assert sum(pieces) > 2_000_000
    assert max(pieces) <= 65536


@pytest.mark.parametrize("event", ["connection.start_tls.complete", "proxy.start_tls.complete"])
def test_the_time_limit_closes_the_encrypted_connection(event):
    plain, encrypted, other_end = socket.socket(), *socket.socketpair()
    plain.close()
    with encrypted, other_end:
        timer = backend_remote._RequestTimer(60.0, None)
        for name, connection in (("connection.connect_tcp.complete", plain), (event, encrypted)):
            timer.trace(name, {"return_value": SimpleNamespace(get_extra_info=lambda _, found=connection: found)})
        timer.stop()
        other_end.settimeout(2)
        timer._cut()
        assert timer.expired
        assert other_end.recv(1) == b""


def test_an_encrypted_upload_is_never_continued_without_encryption():
    ours, theirs = socket.socketpair()
    with ours, theirs:
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        encrypted = context.wrap_socket(ours, server_hostname="asr-service", do_handshake_on_connect=False)
        with encrypted:
            timer = backend_remote._RequestTimer(60.0, None)
            timer._socket = encrypted
            timer._cut()
            assert encrypted._sslobj is not None
            with pytest.raises(OSError):
                encrypted.send(b"recording")
