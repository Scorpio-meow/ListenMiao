import io
import json
import re
import urllib.error
from pathlib import Path

import httpx
import pytest
from fastapi.params import File
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import proof
from app.cli import load
from app.config import Settings
from app.inference import InferenceClient
from app.main import (
    _UPLOAD_PATHS,
    STATIC_DIR,
    _session_ids,
    _SourceLimit,
    agent_may,
    create_app,
    public_paths,
    request_source,
)
from app.users import token_hash

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "k3Jq9V_x2mL8tR4wZ0pN6sYb"
AGENT = "pA7wQ2zR9tY4uX8cV1bN6mK3"
AsrClient = load().AsrClient
ServiceError = load().ServiceError
access_token = load().access_token


def _app(tmp_path: Path, token: str | None, agent: str | None = None):
    settings = Settings(
        host="0.0.0.0" if token else "127.0.0.1",
        port=7860,
        allowed_hosts=frozenset({"testserver"}),
        access_token=token,
        agent_token=agent,
        models_file=ROOT / "models.json",
        data_dir=tmp_path,
        hardware_profile=tmp_path / "hardware-profile.json",
        max_upload_mb=1,
        max_audio_seconds=60,
        max_queue=1,
        job_ttl_seconds=60,
        max_render_pixels=600_000_000,
        render_timeout_ratio=10.0,
        subtitle_font="Font",
        subtitle_fonts_dir=tmp_path,
        log_level="INFO",
        log_file_mb=1,
        log_file_count=1,
        model_idle_seconds=None,
        watch=None,
    )
    return create_app(settings)


@pytest.fixture
def guarded(tmp_path) -> TestClient:
    return TestClient(_app(tmp_path, TOKEN))


@pytest.fixture
def open_service(tmp_path) -> TestClient:
    return TestClient(_app(tmp_path, None))


def _login(http: TestClient, token: str, **headers: str) -> httpx.Response:
    return http.post("/api/session", json={"token": token}, headers=headers)


def test_page_and_health_check_stay_public(guarded):
    pages = (
        "/",
        "/index.html",
        "/app.js",
        "/styles.css",
        "/icon.svg",
        "/favicon.ico",
        "/apple-touch-icon.png",
        "/manifest.webmanifest",
    )
    for path in (*pages, "/api/health"):
        assert guarded.get(path).status_code == 200, path
    for icon in guarded.get("/manifest.webmanifest").json()["icons"]:
        assert guarded.get(f"/{icon['src']}").status_code == 200, icon["src"]


def test_api_and_unknown_paths_need_the_token(guarded):
    for path in ("/api/jobs", "/api/config", "/api/openapi.json", "/api/jobs/abc/export/srt", "/missing"):
        response = guarded.get(path)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.headers["x-content-type-options"] == "nosniff"
    assert guarded.delete("/api/jobs/abc").status_code == 401


def test_bearer_token_is_accepted(guarded):
    assert guarded.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert guarded.get("/api/jobs", headers={"Authorization": f"bearer {TOKEN}"}).status_code == 200
    assert guarded.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}x"}).status_code == 401
    assert guarded.get("/api/jobs", headers={"Authorization": f"Basic {TOKEN}"}).status_code == 401


def test_login_sets_a_session_cookie_without_the_token(guarded):
    assert _login(guarded, "wrong-token").status_code == 401
    assert guarded.get("/api/jobs").status_code == 401
    response = _login(guarded, f" {TOKEN}\n")
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("breeze_asr_session=")
    assert TOKEN not in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Max-Age=2592000" in cookie
    assert "Secure" not in cookie
    assert guarded.get("/api/jobs").status_code == 200


def test_every_login_gets_its_own_session(tmp_path):
    app = _app(tmp_path, TOKEN)
    first, second = TestClient(app), TestClient(app)
    _login(first, TOKEN)
    _login(second, TOKEN)
    assert first.cookies["breeze_asr_session"] != second.cookies["breeze_asr_session"]
    assert TOKEN not in (tmp_path / "sessions.json").read_text(encoding="utf-8")
    assert first.cookies["breeze_asr_session"] not in (tmp_path / "sessions.json").read_text(encoding="utf-8")


def test_session_cookie_uses_the_host_prefix_behind_https(guarded):
    response = _login(guarded, TOKEN, origin="https://breeze.example.ts.net", **{"sec-fetch-site": "same-origin"})
    cookies = response.headers.get_list("set-cookie")
    assert cookies[0].startswith("__Host-breeze_asr_session=")
    assert "Secure" in cookies[0]
    assert "Path=/" in cookies[0]
    assert "Domain" not in cookies[0]
    assert any(c.startswith('breeze_asr_session="";') for c in cookies[1:])


def test_https_ignores_a_cookie_another_service_on_the_same_name_can_set(guarded):
    _login(guarded, TOKEN)
    planted = {"cookie": f"breeze_asr_session={guarded.cookies['breeze_asr_session']}"}
    guarded.cookies.clear()
    https = planted | {"origin": "https://testserver", "sec-fetch-site": "same-origin"}
    assert guarded.get("/api/jobs", headers=https).status_code == 401
    assert guarded.put("/api/glossary", headers=https, json={"hotwords": "", "replacements": []}).status_code == 401
    behind_proxy = TestClient(guarded.app, base_url="https://testserver")
    assert behind_proxy.get("/api/jobs", headers=planted).status_code == 401
    assert guarded.get("/api/jobs", headers=planted | {"sec-fetch-site": "same-origin"}).status_code == 200


@pytest.mark.parametrize(
    ("cookies", "expected"),
    [
        ([b"breeze_asr_session=a"], ["a"]),
        ([b"other=1; \tbreeze_asr_session=a ;more=2"], ["a"]),
        ([b"breeze_asr_session=a; breeze_asr_session=a"], ["a"]),
        ([b"breeze_asr_session=planted; breeze_asr_session=a"], []),
        ([b"breeze_asr_session=a", b"breeze_asr_session=planted"], []),
        ([b"\xa0breeze_asr_session=a"], []),
        ([b"\x85breeze_asr_session=a"], []),
        ([b"x=1;\xa0__Host-breeze_asr_session=planted; breeze_asr_session=a"], ["a"]),
        ([b"Breeze_asr_session=a"], []),
        ([b"breeze_asr_session=a; __Host-breeze_asr_session=b"], ["b", "a"]),
    ],
)
def test_only_one_exactly_named_session_cookie_counts(cookies, expected):
    headers = [(b"cookie", cookie) for cookie in cookies]
    assert _session_ids({"scheme": "http", "headers": headers}) == expected


def test_forged_session_cookie_is_rejected(guarded):
    guarded.cookies.set("breeze_asr_session", "made-up-session-id")
    assert guarded.get("/api/jobs").status_code == 401
    guarded.cookies.set("breeze_asr_session", TOKEN)
    assert guarded.get("/api/jobs").status_code == 401


def test_login_survives_a_restart_until_the_token_changes(tmp_path):
    browser = TestClient(_app(tmp_path, TOKEN))
    _login(browser, TOKEN)
    session = browser.cookies["breeze_asr_session"]
    restarted = TestClient(_app(tmp_path, TOKEN), cookies={"breeze_asr_session": session})
    assert restarted.get("/api/jobs").status_code == 200
    rotated = TestClient(_app(tmp_path, "z9Y8x7W6v5U4t3S2r1Q0p9O8"), cookies={"breeze_asr_session": session})
    assert rotated.get("/api/jobs").status_code == 401


def test_logout_ends_the_session_for_every_copy_of_the_cookie(tmp_path, caplog):
    app = _app(tmp_path, TOKEN)
    browser = TestClient(app)
    _login(browser, TOKEN)
    copied = TestClient(app, cookies={"breeze_asr_session": browser.cookies["breeze_asr_session"]})
    with caplog.at_level("INFO", logger="app.audit"):
        response = browser.delete("/api/session")
    assert response.status_code == 204
    assert 'breeze_asr_session="";' in response.headers["set-cookie"]
    assert copied.get("/api/jobs").status_code == 401
    assert browser.get("/api/jobs").status_code == 401
    assert any(r.getMessage().startswith("使用者 admin 登出") for r in caplog.records)
    assert TestClient(app).delete("/api/session").status_code == 204


def test_repeated_wrong_tokens_lock_login_for_a_minute(guarded):
    for _ in range(10):
        assert _login(guarded, "wrong-token").status_code == 401
    assert _login(guarded, "wrong-token").status_code == 429
    assert _login(guarded, TOKEN).status_code == 429


def test_wrong_bearer_tokens_lock_bearer_clients_and_login_for_a_minute(guarded, caplog):
    wrong = {"Authorization": "Bearer wrong-token"}
    with caplog.at_level("WARNING", logger="app.main"):
        for _ in range(10):
            assert guarded.get("/api/jobs", headers=wrong).status_code == 401
        assert guarded.get("/api/jobs", headers=wrong).status_code == 429
    assert guarded.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 429
    assert _login(guarded, TOKEN).status_code == 429
    messages = [r.getMessage() for r in caplog.records]
    assert sum(m.startswith("GET /api/jobs 被拒絕（401）") for m in messages) == 10
    assert not any("wrong-token" in m for m in messages)


def test_wrong_tokens_from_one_address_do_not_lock_out_others(tmp_path):
    app = _app(tmp_path, TOKEN)
    intruder = TestClient(app, client=("10.0.0.9", 50000))
    colleague = TestClient(app, client=("10.0.0.2", 50000))
    for _ in range(10):
        assert intruder.get("/api/jobs", headers={"Authorization": "Bearer wrong-token"}).status_code == 401
    assert intruder.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 429
    assert _login(intruder, TOKEN).status_code == 429
    assert colleague.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert _login(colleague, TOKEN).status_code == 204


@pytest.mark.parametrize(
    ("host", "source"),
    [
        ("10.0.0.2", "10.0.0.2"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff::9", "2001:db8:1:2::/64"),
        ("::ffff:10.0.0.2", "10.0.0.2"),
        ("::1", "127.0.0.1"),
        ("127.8.9.10", "127.0.0.1"),
        ("::ffff:127.0.0.9", "127.0.0.1"),
        ("testclient", "未知來源"),
        ("x" * 50_000 + "\x1b[31m", "未知來源"),
    ],
)
def test_failures_are_counted_per_address_and_per_ipv6_network(host, source):
    assert request_source({"client": (host, 50000)}) == source


def test_a_full_address_table_forgets_the_oldest_and_blocks_nobody_else():
    failures = _SourceLimit(2, 60, 2)
    for source in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
        for _ in range(2):
            failures.acquire(source, 0)
    assert not failures.full("10.0.0.1", 0)
    assert failures.full("10.0.0.2", 0)
    assert failures.full("10.0.0.3", 0)
    assert not failures.full("10.0.0.4", 0)
    assert not failures.full("10.0.0.3", 61)


def test_more_than_one_authorization_header_is_rejected(guarded):
    response = guarded.get(
        "/api/jobs", headers=[("Authorization", "Bearer wrong-token"), ("Authorization", f"Bearer {TOKEN}")]
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "請求只能帶一個 Authorization 標頭"
    assert guarded.get("/api/jobs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_a_logged_in_browser_keeps_working_during_the_lockout(tmp_path):
    app = _app(tmp_path, TOKEN)
    browser, intruder = TestClient(app), TestClient(app)
    assert _login(browser, TOKEN).status_code == 204
    for _ in range(10):
        assert intruder.get("/api/jobs", headers={"Authorization": "Bearer wrong-token"}).status_code == 401
    assert browser.get("/api/jobs").status_code == 200


def test_requests_without_any_token_do_not_count_towards_the_lockout(guarded):
    for _ in range(20):
        assert guarded.get("/api/jobs").status_code == 401
    assert _login(guarded, TOKEN).status_code == 204


def test_oversized_login_is_rejected_before_the_body_is_read(guarded):
    response = guarded.post(
        "/api/session", content=b'{"token": "' + b"x" * 5000 + b'"}', headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert _login(guarded, TOKEN).status_code == 204


def test_oversized_upload_is_rejected_with_the_limit_in_megabytes(guarded):
    response = guarded.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {TOKEN}"},
        files={"file": ("a.wav", b"x" * (2 * 1024 * 1024))},
        data={"model": "m", "speakers": "off", "punctuation": "off"},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "檔案超過上限 1 MB"


def test_every_file_upload_route_gets_the_upload_limit(guarded):
    uploads = {
        route.path
        for route in guarded.app.routes
        if isinstance(route, APIRoute) and any(isinstance(p.field_info, File) for p in route.dependant.body_params)
    }
    assert uploads == {"/api/jobs", "/api/jobs/{job_id}/renders"}
    assert all(_UPLOAD_PATHS.fullmatch(re.sub(r"\{[^}]+\}", "abc", path)) for path in uploads)


def test_video_for_subtitles_gets_the_upload_limit_not_the_json_limit(guarded):
    response = guarded.post(
        "/api/jobs/abc/renders",
        headers={"Authorization": f"Bearer {TOKEN}"},
        files={"file": ("a.mp4", b"x" * (2 * 1024 * 1024))},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "檔案超過上限 1 MB"


def test_cross_site_login_is_still_rejected(guarded):
    assert _login(guarded, TOKEN, **{"sec-fetch-site": "cross-site"}).status_code == 403


def test_rejected_writes_are_logged_without_the_token(guarded, caplog):
    with caplog.at_level("INFO"):
        guarded.post("/api/jobs", headers={"Authorization": "Bearer guess"})
        guarded.post("/api/jobs")
        _login(guarded, "wrong-token")
        _login(guarded, TOKEN)
    messages = [r.getMessage() for r in caplog.records]
    assert "POST /api/jobs 被拒絕（401）：Authorization 標頭的存取權杖不正確（testclient）" in messages
    assert "POST /api/jobs 被拒絕（401）：沒有帶正確的存取權杖（testclient）" in messages
    assert "POST /api/session 被拒絕（401）：存取權杖不正確（testclient）" in messages
    assert any(m.startswith("以存取權杖登入") for m in messages)
    assert not any(TOKEN in m or "wrong-token" in m for m in messages)
    audited = [r.getMessage() for r in caplog.records if r.name == "app.audit"]
    assert [m.split("（")[0] for m in audited] == ["以存取權杖登入：使用者 admin"]


def test_service_without_token_needs_no_login(open_service):
    assert open_service.get("/api/jobs").status_code == 200
    response = _login(open_service, TOKEN)
    assert response.status_code == 404
    assert "set-cookie" not in response.headers


AGENT_ALLOWED = {
    ("POST", "/api/jobs"),
    ("POST", "/api/hotwords/count"),
    ("PATCH", "/api/jobs/{job_id}/speakers/{speaker_id}"),
    ("POST", "/api/jobs/{job_id}/renders"),
}
AGENT_DENIED = {
    ("DELETE", "/api/jobs/{job_id}"),
    ("DELETE", "/api/renders/{render_id}"),
    ("POST", "/api/session"),
    ("DELETE", "/api/session"),
    ("POST", "/api/service-proof"),
    ("POST", "/api/client-errors"),
    ("POST", "/api/update"),
    ("POST", "/api/hardware/retune"),
    ("POST", "/api/hardware/settings"),
    ("PUT", "/api/glossary"),
    ("PATCH", "/api/jobs/{job_id}/segments/{index}"),
    ("PUT", "/api/jobs/{job_id}/transcript"),
    ("POST", "/api/voices"),
    ("DELETE", "/api/voices/{voice_id}"),
    ("DELETE", "/api/sessions"),
    ("PUT", "/api/account/password"),
    ("POST", "/api/account/token"),
    ("POST", "/api/account/agent-token"),
    ("DELETE", "/api/account/agent-token"),
    ("POST", "/api/users"),
    ("POST", "/api/users/{user_id}/reset"),
    ("DELETE", "/api/users/{user_id}"),
    ("PUT", "/api/jobs/{job_id}/sharing"),
}


def test_every_write_endpoint_is_classified_for_the_agent_token(tmp_path):
    writes = {
        (method, route.path)
        for route in _app(tmp_path, TOKEN, AGENT).routes
        for method in getattr(route, "methods", None) or ()
        if method not in ("GET", "HEAD")
    }
    assert writes == AGENT_ALLOWED | AGENT_DENIED
    for method, path in writes:
        concrete = re.sub(r"\{[^}]+\}", "abc", path)
        assert agent_may(method, concrete) == ((method, path) in AGENT_ALLOWED), (method, path)
    assert agent_may("GET", "/api/glossary")
    assert not agent_may("GET", "/api/update")
    assert not agent_may("GET", "/api/users")
    assert not agent_may("GET", "/api/account")
    assert not agent_may("PUT", "/api/glossary/")


def test_agent_token_can_read_and_submit_but_not_change_settings(tmp_path, caplog):
    http = TestClient(_app(tmp_path, TOKEN, AGENT))
    agent = {"Authorization": f"Bearer {AGENT}"}
    assert http.get("/api/jobs", headers=agent).status_code == 200
    assert http.delete("/api/jobs/abc", headers=agent).status_code == 403
    assert http.get("/api/update", headers=agent).status_code == 403
    with caplog.at_level("WARNING", logger="app.main"):
        response = http.put("/api/glossary", headers=agent, json={"hotwords": "", "replacements": []})
    assert response.status_code == 403
    assert response.json()["detail"] == "代理專用權杖不能做這件事，請在網頁操作"
    assert any(r.getMessage().startswith("PUT /api/glossary 被拒絕（403）") for r in caplog.records)
    assert http.post("/api/voices", headers=agent, json={"job_id": "a", "speaker_id": "S1"}).status_code == 403
    login = _login(http, AGENT)
    assert login.status_code == 403
    assert "set-cookie" not in login.headers
    assert (
        http.put(
            "/api/glossary", headers={"Authorization": f"Bearer {TOKEN}"}, json={"hotwords": "", "replacements": []}
        ).status_code
        == 200
    )


def test_config_says_whether_login_is_needed(tmp_path):
    assert TestClient(_app(tmp_path, None)).get("/api/config").json()["login"] is False
    guarded = TestClient(_app(tmp_path, TOKEN))
    assert guarded.get("/api/config", headers={"Authorization": f"Bearer {TOKEN}"}).json()["login"] is True


def test_oversized_json_is_rejected_before_it_is_read(guarded):
    bearer = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    big = b'{"hotwords": "' + b"x" * (2 * 1024 * 1024) + b'", "replacements": []}'
    response = guarded.put("/api/glossary", content=big, headers=bearer)
    assert response.status_code == 413
    assert response.json()["detail"] == "請求內容太大"
    transcript = b'{"revision": 1, "segments": [], "speakers": null, "pad": "' + b"x" * (2 * 1024 * 1024) + b'"}'
    assert guarded.put("/api/jobs/abc/transcript", content=transcript, headers=bearer).status_code == 404


def test_chunked_json_without_length_is_rejected(guarded):
    response = guarded.put(
        "/api/glossary",
        content=iter([b'{"hotwords": "", ', b'"replacements": []}']),
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    assert response.status_code == 411
    assert guarded.delete("/api/jobs/abc", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 404


def test_transfer_encoding_is_rejected_even_with_a_content_length(guarded):
    body = b'{"token": "' + TOKEN.encode() + b'"}'
    response = guarded.post(
        "/api/session",
        content=body,
        headers={"Content-Type": "application/json", "Content-Length": str(len(body)), "Transfer-Encoding": "chunked"},
    )
    assert {"content-length", "transfer-encoding"} <= set(response.request.headers)
    assert response.status_code == 411
    assert response.json()["detail"] == "請求要帶 Content-Length，不能分段傳送"


def test_broken_hardware_profile_error_names_the_file_without_its_folder(open_service, tmp_path, monkeypatch):
    monkeypatch.setattr(InferenceClient, "hardware", lambda self: {"state": "ready"})
    (tmp_path / "hardware-profile.json").write_text("{broken", encoding="utf-8")
    response = open_service.post("/api/hardware/settings", json={"label": "CPU"})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "hardware-profile.json" in detail
    assert str(tmp_path) not in detail


def test_public_paths_are_the_static_files():
    paths = public_paths(STATIC_DIR)
    assert {"/", "/index.html", "/app.js", "/styles.css"} <= paths
    assert {path for path in paths if path.startswith("/api/")} == {
        "/api/health",
        "/api/service-proof",
        "/api/session",
    }


@pytest.mark.parametrize(("value", "expected"), [(None, None), ("", None), ("off", None), (f" {TOKEN} ", TOKEN)])
def test_cli_and_mcp_read_the_token_from_the_environment(monkeypatch, value, expected):
    monkeypatch.delenv("ASR_AGENT_TOKEN", raising=False)
    if value is None:
        monkeypatch.delenv("ASR_ACCESS_TOKEN", raising=False)
    else:
        monkeypatch.setenv("ASR_ACCESS_TOKEN", value)
    assert access_token() == expected


class _TokenCheck:
    def __init__(self) -> None:
        self.seen: list[str | None] = []

    def open(self, request, timeout=None):
        sent = request.get_header("Authorization")
        self.seen.append(sent)
        if sent != f"Bearer {TOKEN}":
            body = io.BytesIO(json.dumps({"detail": "需要存取權杖"}).encode())
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, body)
        return io.BytesIO(b'{"jobs": []}')


def _client(token: str | None) -> tuple[AsrClient, _TokenCheck]:
    client = AsrClient("http://asr.example:7860", token)
    client._opener = _TokenCheck()
    return client, client._opener


def test_client_sends_the_token():
    client, check = _client(TOKEN)
    assert client.jobs() == []
    assert check.seen == [f"Bearer {TOKEN}"]


def test_client_explains_a_missing_token():
    client, check = _client(None)
    with pytest.raises(ServiceError, match="需要存取權杖：請使用者把環境變數 ASR_AGENT_TOKEN"):
        client.jobs()
    assert check.seen == [None]


def test_client_explains_a_wrong_token():
    client, _ = _client("another-token-of-24-chars")
    with pytest.raises(ServiceError, match="拒絕這個存取權杖"):
        client.jobs()


def test_unexpected_errors_answer_without_details_and_keep_security_headers(tmp_path, monkeypatch):
    import app.main as main_module

    def broken():
        raise RuntimeError(r"C:\secret\data\performance.json 讀不到")

    monkeypatch.setattr(main_module, "memory_now", broken)
    response = TestClient(_app(tmp_path, None), raise_server_exceptions=False).get("/api/performance")
    assert response.status_code == 500
    assert "secret" not in response.text
    assert response.json()["detail"] == "服務發生未預期的錯誤，原因記在服務日誌"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_logout_asks_the_browser_to_drop_cached_pages(guarded):
    _login(guarded, TOKEN)
    response = guarded.delete("/api/session")
    assert response.status_code == 204
    assert response.headers["clear-site-data"] == '"cache"'


def test_static_files_have_fixed_types(open_service):
    assert open_service.get("/app.js").headers["content-type"].startswith("text/javascript")
    assert open_service.get("/styles.css").headers["content-type"].startswith("text/css")


def test_odd_digits_are_rejected_not_crashed(open_service):
    response = open_service.post(
        "/api/jobs",
        data={"model": "MediaTek-Research/Breeze-ASR-26", "speakers": "²", "punctuation": "off"},
        files={"file": ("a.wav", b"x", "audio/wav")},
    )
    assert response.status_code == 400


def test_update_checks_are_reused_for_a_while(open_service, monkeypatch):
    import app.main as main_module

    calls = []

    def check(_root):
        calls.append(1)
        return {"current": "0.7.28", "latest": "0.7.28", "newer": False, "published": "2026-12-21", "url": "u"}

    monkeypatch.setattr(main_module.update, "check", check)
    monkeypatch.setattr(main_module.update, "how_to_update", lambda _root, _restart: None)
    assert open_service.get("/api/update").status_code == 200
    assert open_service.get("/api/update").status_code == 200
    assert len(calls) == 1


def test_logging_in_again_replaces_the_old_login_of_the_same_browser(guarded):
    assert _login(guarded, TOKEN).status_code == 204
    first = guarded.cookies["breeze_asr_session"]
    assert _login(guarded, TOKEN).status_code == 204
    assert guarded.get("/api/sessions").json() == {"count": 1}
    guarded.cookies.clear()
    guarded.cookies.set("breeze_asr_session", first)
    assert guarded.get("/api/jobs").status_code == 401


def test_other_browsers_are_logged_out_but_not_this_one(guarded):
    _login(guarded, TOKEN)
    phone = TestClient(guarded.app)
    _login(phone, TOKEN)
    assert guarded.get("/api/sessions").json() == {"count": 2}
    assert guarded.delete("/api/sessions").json() == {"count": 1}
    assert guarded.get("/api/jobs").status_code == 200
    assert phone.get("/api/jobs").status_code == 401


def test_sessions_are_not_visible_without_a_login_or_a_configured_token(guarded, open_service):
    assert guarded.get("/api/sessions").status_code == 401
    assert guarded.delete("/api/sessions").status_code == 401
    assert open_service.get("/api/sessions").status_code == 404


def test_half_a_surrogate_pair_is_an_ordinary_wrong_value(guarded, open_service):
    json_type = {"content-type": "application/json"}
    login = guarded.post("/api/session", content=b'{"token": "\\ud800"}', headers=json_type)
    assert login.status_code == 401
    body = b'{"model": "\\ud800", "text": ""}'
    assert open_service.post("/api/hotwords/count", content=body, headers=json_type).status_code == 400


def test_upload_forms_take_only_the_fields_the_service_reads(open_service):
    fields = {f"extra{i}": "x" for i in range(5)}
    response = open_service.post("/api/jobs", data=fields, files={"file": ("a.wav", b"x", "audio/wav")})
    assert response.status_code == 400
    long = {"model": "m", "speakers": "off", "punctuation": "off", "hotwords": "字" * 30_000}
    response = open_service.post("/api/jobs", data=long, files={"file": ("a.wav", b"x", "audio/wav")})
    assert response.status_code == 400


@pytest.mark.parametrize(("trusted", "source"), [(None, "127.0.0.1"), ("", "127.0.0.1"), ("127.0.0.1", "10.0.0.9")])
def test_the_forwarded_address_counts_only_when_a_proxy_is_named(tmp_path, monkeypatch, trusted, source):
    from app import __main__ as entry

    if trusted is None:
        monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    else:
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", trusted)
    seen = []

    async def app(scope, _receive, send):
        seen.append(request_source(scope))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    config = entry.server_config(app, "127.0.0.1", 7860, "INFO")
    config.load()
    TestClient(config.loaded_app, client=("127.0.0.1", 50000)).get("/", headers={"X-Forwarded-For": "10.0.0.9"})
    assert seen == [source]


def _question(token: str, nonce: str = "a-fresh-question") -> dict:
    return {"key": proof.key_id(token_hash(token.encode())), "nonce": nonce}


def test_the_service_proves_it_knows_a_token_without_seeing_it(tmp_path):
    http = TestClient(_app(tmp_path, TOKEN, AGENT))
    admin = {"Authorization": f"Bearer {TOKEN}"}
    user = http.post("/api/users", json={"name": "Alice"}, headers=admin).json()["token"]
    agent = http.post(
        "/api/account/agent-token", json={"current": user}, headers={"Authorization": f"Bearer {user}"}
    ).json()["token"]
    for token in (TOKEN, AGENT, user, agent):
        answer = http.post("/api/service-proof", json=_question(token))
        assert answer.json() == {"proof": proof.answer(token_hash(token.encode()), "a-fresh-question")}
        assert answer.json() != http.post("/api/service-proof", json=_question(token, "another")).json()
    assert http.post("/api/service-proof", json=_question("someone-else")).status_code == 404
    assert http.post("/api/service-proof", json={"key": TOKEN, "nonce": "x"}).status_code == 404
    assert http.post("/api/service-proof", json=_question(TOKEN, "x" * 5000)).status_code == 413


def test_guessing_tokens_with_the_proof_counts_as_guessing_tokens(tmp_path):
    http = TestClient(_app(tmp_path, TOKEN))
    _login(http, TOKEN)
    page = http.get("/api/config").json()["service"]
    for guess in range(10):
        assert http.post("/api/service-proof", json=_question(f"guess-{guess}")).status_code == 404
    assert http.post("/api/service-proof", json=_question(TOKEN)).status_code == 429
    assert _login(TestClient(http.app), TOKEN).status_code == 429
    asked = {"key": page["key"], "nonce": page["nonce"]}
    for _ in range(12):
        assert http.post("/api/service-proof", json=asked).json()["proof"] == page["proof"]


def test_every_check_gives_the_page_a_new_question(tmp_path):
    http = TestClient(_app(tmp_path, TOKEN))
    page = http.get("/api/config").json()["service"]
    nonces = {page["nonce"]}
    for _ in range(3):
        answer = http.post("/api/service-proof", json={"key": page["key"], "nonce": page["nonce"]}).json()
        assert answer["proof"] == page["proof"]
        page |= answer["next"]
        nonces.add(page["nonce"])
    assert len(nonces) == 4


def test_the_login_page_can_check_the_service_before_logging_in(tmp_path):
    http = TestClient(_app(tmp_path, TOKEN))
    asked = http.get("/api/config")
    assert asked.status_code == 401
    assert set(asked.json()) == {"detail", "service"}
    assert set(http.get("/api/jobs").json()) == {"detail"}
    assert set(http.get("/api/config", headers={"Authorization": "Bearer wrong"}).json()) == {"detail"}


def test_a_service_that_is_stopping_proves_nothing(tmp_path):
    http = TestClient(_app(tmp_path, TOKEN))
    page = http.get("/api/config").json()["service"]
    http.app.state.stopping = lambda: True
    for question in (_question(TOKEN), {"key": page["key"], "nonce": page["nonce"]}):
        answer = http.post("/api/service-proof", json=question)
        assert (answer.status_code, set(answer.json())) == (503, {"detail"})


def test_the_page_can_check_the_service_after_a_restart(tmp_path, open_service):
    browser = TestClient(_app(tmp_path / "data", TOKEN, AGENT))
    _login(browser, TOKEN)
    first, second = (browser.get("/api/config").json()["service"] for _ in range(2))
    assert first["key"] == second["key"]
    assert first["nonce"] != second["nonce"]
    restarted = TestClient(_app(tmp_path / "data", TOKEN))
    asked = {"key": first["key"], "nonce": first["nonce"]}
    assert restarted.post("/api/service-proof", json=asked).json()["proof"] == first["proof"]
    other = TestClient(_app(tmp_path / "other", TOKEN))
    assert other.post("/api/service-proof", json=asked).status_code == 404
    assert browser.get("/api/config", headers={"Authorization": f"Bearer {AGENT}"}, cookies={}).status_code == 200
    assert open_service.get("/api/config").json()["service"] is None
    assert open_service.post("/api/service-proof", json=asked).status_code == 404
