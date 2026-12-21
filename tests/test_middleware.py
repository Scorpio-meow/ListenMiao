import asyncio
from types import SimpleNamespace

from starlette.requests import Request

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
    assert len(messages) == 2
    assert messages[0].startswith("ASR_ACCESS_TOKEN 只用了 2 種字元")
    assert "ab" * 12 not in messages[0]
    assert messages[1].startswith("模型 lan 用 http 連到 10.1.2.3")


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
