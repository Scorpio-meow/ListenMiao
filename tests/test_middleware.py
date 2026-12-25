import asyncio
import re
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from app.identity import Principal
from app.main import SecurityHeadersMiddleware, _log_rejection, _warn_weak_settings


def _start(app_headers=(), method="GET", request_headers=(), path="/") -> dict:
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": list(app_headers)})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path, "headers": list(request_headers)}
    asyncio.run(SecurityHeadersMiddleware(app)(scope, receive, send))
    return sent[0]


def _headers(app_headers: list[tuple[bytes, bytes]]) -> dict[bytes, bytes]:
    return dict(_start(app_headers)["headers"])


def _status(method: str, site: bytes | None) -> int:
    return _start(method=method, request_headers=[(b"sec-fetch-site", site)] if site else [])["status"]


def test_responses_are_revalidated_by_default():
    headers = _headers([])
    assert headers[b"cache-control"] == b"no-cache"
    assert headers[b"x-content-type-options"] == b"nosniff"


def test_explicit_cache_control_is_kept():
    assert _headers([(b"cache-control", b"max-age=60")])[b"cache-control"] == b"max-age=60"


def test_api_responses_are_never_stored():
    headers = dict(_start(path="/api/jobs/abc/export/srt")["headers"])
    assert headers[b"cache-control"] == b"no-store"


def test_pages_are_isolated_from_other_sites():
    headers = _headers([])
    assert headers[b"cross-origin-opener-policy"] == b"same-origin"
    assert headers[b"cross-origin-resource-policy"] == b"same-origin"


def test_writes_from_other_sites_are_rejected():
    assert _status("POST", b"cross-site") == 403
    assert _status("DELETE", b"same-site") == 403
    assert _status("POST", b"same-origin") == 200
    assert _status("POST", None) == 200
    assert _status("GET", b"cross-site") == 200


def _request(method: str, path: str) -> Request:
    return Request({"type": "http", "method": method, "path": path, "headers": [], "query_string": b""})


def test_rejected_writes_are_logged_with_reason(caplog):
    with caplog.at_level("WARNING", logger="app.main"):
        _log_rejection(_request("POST", "/api/jobs"), 422, "檔案裡沒有可辨識的音訊")
        _log_rejection(_request("GET", "/api/jobs/abc"), 404, "找不到這個工作")
        _log_rejection(_request("POST", "/api/hotwords/count"), 422, "熱詞太長")
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["POST /api/jobs 被拒絕（422）：檔案裡沒有可辨識的音訊（未知來源）"]


def test_voice_rejections_are_logged_without_the_name(caplog):
    with caplog.at_level("WARNING", logger="app.main"):
        _log_rejection(_request("POST", "/api/voices"), 409, "語者庫已經有「王小明」")
        _log_rejection(_request("DELETE", "/api/voices/abc"), 404, "找不到「王小明」")
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 2
    assert not any("王小明" in m for m in messages)


def test_cross_site_write_is_logged(caplog):
    with caplog.at_level("WARNING", logger="app.main"):
        _status("POST", b"cross-site")
    assert any("被拒絕（403）" in r.getMessage() for r in caplog.records)


def test_paths_are_logged_on_one_line(caplog):
    with caplog.at_level("WARNING", logger="app.main"):
        _start(method="POST", request_headers=[(b"sec-fetch-site", b"cross-site")], path="/api/x\n偽造的一行")
    assert all("\n" not in r.getMessage() for r in caplog.records)


def test_weak_tokens_and_plain_http_remotes_are_warned_about(caplog):
    settings = SimpleNamespace(
        access_token="ab" * 12, agent_token="pA7wQ2zR9tY4uX8cV1bN6mK3", allowed_hosts=frozenset({"asr.example"})
    )
    remotes = [
        ("lan", "http://10.1.2.3:9001"),
        ("local", "http://127.0.0.1:9001"),
        ("tls", "https://asr.example"),
    ]
    with caplog.at_level("WARNING", logger="app.main"):
        _warn_weak_settings(settings, remotes)
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 3
    assert messages[0].startswith("ASR_ACCESS_TOKEN 只用了 2 種字元")
    assert "ab" * 12 not in messages[0]
    assert messages[1].startswith("模型 lan 用 http 連到 10.1.2.3")
    assert messages[2].startswith("模型 local 用 http 連到這台電腦的 127.0.0.1:9001")


def _write(origin: bytes | None, host: bytes | None, site: bytes | None = None) -> int:
    headers = [(name, value) for name, value in ((b"origin", origin), (b"host", host), (b"sec-fetch-site", site))]
    return _start(method="POST", request_headers=[(n, v) for n, v in headers if v is not None])["status"]


def test_writes_over_plain_http_fall_back_to_the_origin_header():
    assert _write(b"http://192.168.60.41:7860", b"192.168.60.41:7860") == 200
    assert _write(b"http://evil.example", b"192.168.60.41:7860") == 403
    assert _write(b"http://192.168.60.41:8000", b"192.168.60.41:7860") == 403
    assert _write(b"null", b"192.168.60.41:7860") == 403
    assert _write(b"https://asr.example.ts.net", b"asr.example.ts.net") == 200
    assert _write(b"https://evil.example", b"asr.example.ts.net", b"same-origin") == 200
    assert _write(None, b"192.168.60.41:7860") == 200


def test_weak_token_heuristics_and_open_hosts_without_a_token(caplog):
    from app.config import weak_token

    assert weak_token("ListenMiaoXk29dPq8Rt5Lmnw") is not None
    assert weak_token("Xk29dPq8Rt5aaaaLmnW3e7Yz") is not None
    assert weak_token("pA7wQ2zR9tY4uX8cV1bN6mK3") is None
    settings = SimpleNamespace(access_token=None, agent_token=None, allowed_hosts=frozenset({"127.0.0.1", "asr.lan"}))
    with caplog.at_level("WARNING", logger="app.main"):
        _warn_weak_settings(settings, [])
    assert [r.getMessage() for r in caplog.records if "asr.lan" in r.getMessage()]


def test_malformed_origin_or_host_is_refused_instead_of_failing():
    assert _write(b"http://[", b"192.168.60.41:7860") == 403
    assert _write(b"http://192.168.60.41:7860", b"[") == 403


def _stalled_upload(service, messages: list[dict]) -> int:
    sent = []
    waiting = iter(messages)

    async def receive():
        for message in waiting:
            return message
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    headers = [
        (b"host", b"testserver"),
        (b"content-length", b"1000"),
        (b"content-type", b"multipart/form-data; boundary=x"),
    ]
    scope = {
        "type": "http",
        "http_version": "1.1",
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("192.0.2.1", 1),
        "method": "POST",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "root_path": "",
        "query_string": b"",
        "headers": headers,
    }
    asyncio.run(service(scope, receive, send))
    return sent[0]


def test_an_upload_that_stops_sending_gives_its_place_back(tmp_path, monkeypatch):
    from app import main as main_module
    from tests.test_access_token import _app

    monkeypatch.setattr(main_module, "_BODY_IDLE_SECONDS", 0.1)
    service = _app(tmp_path, None)
    started = [{"type": "http.request", "body": b"--x\r\n", "more_body": True}]
    for _ in range(3):
        answer = _stalled_upload(service, started)
        assert answer["status"] == 408
        assert (b"connection", b"close") in answer["headers"]


def test_an_upload_that_trickles_is_stopped_but_a_slow_one_is_not(monkeypatch):
    from starlette.exceptions import HTTPException

    from app import main as main_module

    async def pieces(size: int) -> int:
        clock = iter(range(0, 10_000, 15))
        monkeypatch.setattr(main_module, "time", SimpleNamespace(monotonic=lambda: next(clock)))

        async def receive():
            return {"type": "http.request", "body": b"x" * size, "more_body": True}

        paced = main_module._until_stalled(receive, 1_000_000)
        for count in range(100):
            try:
                await paced()
            except HTTPException as exc:
                assert exc.status_code == 408
                return count
        return 100

    assert asyncio.run(pieces(1)) == 2
    assert asyncio.run(pieces(31 * 1024)) == 100


def test_waiting_for_a_disconnect_after_the_body_is_not_timed(monkeypatch):
    from app import main as main_module

    monkeypatch.setattr(main_module, "_BODY_IDLE_SECONDS", 0.05)

    async def exchange() -> list[str]:
        async def receive():
            if not seen:
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.sleep(0.2)
            return {"type": "http.disconnect"}

        seen = []
        patient = main_module._until_stalled(receive, 1_000_000)
        seen.append((await patient())["type"])
        seen.append((await patient())["type"])
        return seen

    assert asyncio.run(exchange()) == ["http.request", "http.disconnect"]


def test_failed_update_checks_are_remembered_and_do_not_pile_up():
    import threading

    import pytest

    from app import update
    from app.main import _UpdateChecks

    calls = []

    def offline():
        calls.append(1)
        raise update.UpdateError("連不上 GitHub")

    checks = _UpdateChecks(600, 60)
    for _ in range(3):
        with pytest.raises(update.UpdateError, match="連不上 GitHub"):
            checks.get(offline)
    assert len(calls) == 1
    assert _UpdateChecks(600, 0).get(lambda: {"latest": "1"}) == {"latest": "1"}

    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return {"latest": "2"}

    busy = _UpdateChecks(600, 60)
    answers = []
    first = threading.Thread(target=lambda: answers.append(busy.get(slow)))
    first.start()
    assert started.wait(5)
    with pytest.raises(update.UpdateError, match="正在檢查更新"):
        busy.get(slow)
    release.set()
    first.join(5)
    assert answers == [{"latest": "2"}]
    assert busy.get(offline) == {"latest": "2"}


def test_a_host_name_that_resolves_to_this_computer_still_needs_a_token(monkeypatch, caplog):
    from app import main as main_module

    monkeypatch.setattr(main_module, "is_loopback", lambda _host: True)
    names = frozenset({"127.0.0.1", "::1", "localhost", "debian-pc"})
    with caplog.at_level("WARNING", logger="app.main"):
        _warn_weak_settings(SimpleNamespace(access_token=None, agent_token=None, allowed_hosts=names), [])
    [message] = [r.getMessage() for r in caplog.records]
    assert "本機以外的名稱 debian-pc；" in message


def test_repeated_and_common_phrases_count_as_weak_tokens():
    from app.config import weak_token

    assert weak_token("k3Jq9V_xk3Jq9V_xk3Jq9V_xk3J") is not None
    assert weak_token("CorrectHorseBatteryStaple") is not None


def _http(path: str, viewer: str, method: str = "GET") -> dict:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "client": ("192.0.2.1", 1),
        "viewer": Principal(viewer, viewer, agent=False),
    }


async def _nothing() -> dict:
    return {"type": "http.request", "body": b"", "more_body": False}


@pytest.mark.parametrize(
    ("method", "path", "limit"),
    [
        ("GET", "/api/jobs/a", 4),
        ("GET", "/api/jobs/a/export/ass", 4),
        ("PATCH", "/api/jobs/a/segments/0", 4),
        ("PUT", "/api/jobs/a/transcript", 1),
        ("GET", "/api/voices", 4),
        ("POST", "/api/jobs", 2),
        ("POST", "/api/jobs/a/renders", 2),
        ("GET", "/api/jobs", 9),
        ("GET", "/api/renders/a/file", 9),
    ],
)
def test_each_user_gets_a_few_large_requests_at_a_time(method, path, limit):
    from app.main import TurnsMiddleware

    async def run() -> tuple[int, int]:
        running = {"alice": 0, "bob": 0}
        release = asyncio.Event()

        async def app(scope, receive, send):
            running[scope["viewer"].id] += 1
            await release.wait()

        service = TurnsMiddleware(app, uploads_per_user=2)
        alice = [asyncio.create_task(service(_http(path, "alice", method), _nothing, None)) for _ in range(9)]
        bob = asyncio.create_task(service(_http(path, "bob", method), _nothing, None))
        await asyncio.sleep(0.02)
        seen = running["alice"], running["bob"]
        release.set()
        await asyncio.gather(*alice, bob)
        assert running["alice"] == 9
        assert not service.uploads._users and not service.whole_jobs._users
        return seen

    assert asyncio.run(run()) == (limit, 1)


def test_one_user_cannot_line_up_requests_without_end(caplog):
    from app.main import TurnsMiddleware

    async def run() -> tuple[list[int], list[int]]:
        release = asyncio.Event()

        async def app(scope, receive, send):
            await release.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        service = TurnsMiddleware(app, uploads_per_user=4)
        answers = {"alice": [], "bob": []}

        def ask(viewer):
            async def send(message):
                if message["type"] == "http.response.start":
                    answers[viewer].append(message["status"])

            return asyncio.create_task(service(_http("/api/jobs", viewer, "POST"), _nothing, send))

        tasks = [ask("alice") for _ in range(50)] + [ask("bob")]
        await asyncio.sleep(0.02)
        refused = list(answers["alice"])
        release.set()
        await asyncio.gather(*tasks)
        return refused, answers["bob"]

    refused, bob = asyncio.run(run())
    assert refused == [503] * 38
    assert bob == [200]
    assert "使用者 alice 同時送出的請求太多" in caplog.text


@pytest.mark.parametrize("path", ["/api/jobs/a/segments/0\n", "/api/jobs/a\x00", "/\x7f"])
def test_a_path_with_control_characters_is_refused(path):
    assert _start(path=path)["status"] == 400


def test_a_reader_that_stops_reading_gives_its_place_back(monkeypatch, caplog):
    from app import main as main_module

    monkeypatch.setattr(main_module, "_RESPONSE_STALLED_SECONDS", 0.05)
    whole = bytes(range(256)) * 4096

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": whole})

    async def read(stuck: bool) -> list[dict]:
        sent = []

        async def send(message):
            if stuck and sent:
                await asyncio.Event().wait()
            sent.append(message)

        service = main_module.TurnsMiddleware(app, uploads_per_user=1)
        await service(_http("/api/jobs/a", "alice"), _nothing, send)
        assert not service.whole_jobs._users
        return sent

    received = asyncio.run(read(stuck=False))
    assert b"".join(message.get("body", b"") for message in received) == whole
    assert [message.get("more_body") for message in received[1:]] == [True] * 3 + [False]
    assert len(asyncio.run(read(stuck=True))) == 1
    assert "沒有被收走" in caplog.text


def test_the_time_for_a_body_depends_on_its_declared_length(monkeypatch):
    from app import main as main_module

    allowed = []
    monkeypatch.setattr(main_module, "_until_stalled", lambda receive, seconds: allowed.append(seconds) or receive)

    async def app(scope, receive, send):
        return None

    limit = main_module.BodyLimit(frozenset({"POST"}), re.compile(".*"), 2**40, "太大", True, 6 * 60 * 60)
    service = main_module.BodyLimitMiddleware(app, (limit,))
    for length in (10, 100 * 1024 * 1024, 2**39):
        scope = _http("/api/jobs", "alice", "POST") | {"headers": [(b"content-length", str(length).encode())]}
        asyncio.run(service(scope, _nothing, None))
    assert allowed == [600, 3200, 21600]


def test_a_body_that_takes_too_long_in_total_is_stopped():
    from starlette.exceptions import HTTPException

    from app import main as main_module

    async def send_slowly() -> int:
        async def receive():
            await asyncio.sleep(0.02)
            return {"type": "http.request", "body": b"x" * 10_000, "more_body": True}

        paced = main_module._until_stalled(receive, 0.1)
        for count in range(100):
            try:
                await paced()
            except HTTPException as exc:
                assert (exc.status_code, exc.detail) == (408, main_module._BODY_TOO_LONG)
                return count
        return 100

    assert 1 <= asyncio.run(send_slowly()) <= 5
