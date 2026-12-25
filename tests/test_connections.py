import asyncio
import errno
import http.client
import logging
import math
import os
import socket
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn
from uvicorn.middleware.proxy_headers import _TrustedHosts

from app import __main__ as entry
from app import connections
from app.__main__ import _bind, server_config

SHORT = 0.4
PIECE = 65536
BIG = 128 * PIECE


async def _app(scope, receive, send):
    if scope["type"] != "http":
        return
    received = 0
    if scope["path"] != "/early":
        more = True
        while more:
            message = await receive()
            received += len(message.get("body", b""))
            more = message.get("more_body", False)
    await send({"type": "http.response.start", "status": 200, "headers": [(b"transfer-encoding", b"chunked")]})
    if scope["path"] == "/whole":
        await send({"type": "http.response.body", "body": bytes(BIG), "more_body": True})
    if scope["path"] == "/pieces":
        for _ in range(BIG // PIECE):
            await send({"type": "http.response.body", "body": bytes(PIECE), "more_body": True})
    if scope["path"] == "/slow":
        for _ in range(6):
            await send({"type": "http.response.body", "body": b"part ", "more_body": True})
            await asyncio.sleep(SHORT / 3)
    await send({"type": "http.response.body", "body": f"got {received}".encode()})


@pytest.fixture
def port(monkeypatch, request):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    for name, value in getattr(request, "param", {}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(connections, "HEADER_SECONDS", SHORT)
    monkeypatch.setattr(connections, "DRAIN_SECONDS", SHORT)
    monkeypatch.setattr(connections, "STALL_SECONDS", SHORT)
    monkeypatch.setattr(connections.LimitedProtocol, "warned_at", -math.inf)
    sockets = _bind("127.0.0.1", 0)
    server = uvicorn.Server(server_config(_app, "127.0.0.1", 0, "INFO"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": sockets}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    request.node.server = server
    yield sockets[0].getsockname()[1]
    server.should_exit = True
    thread.join(10)
    assert not thread.is_alive()


def _connect(port: int) -> socket.socket:
    return socket.create_connection(("127.0.0.1", port), timeout=10)


def _reply(connection: socket.socket) -> str:
    received = b""
    while not received.endswith(b"0\r\n\r\n"):
        piece = connection.recv(65536)
        if not piece:
            break
        received += piece
    return received.decode()


def _closed(connection: socket.socket) -> bool:
    try:
        return connection.recv(65536) == b""
    except ConnectionError:
        return True


def _drip(connection: socket.socket, piece: bytes, seconds: float) -> bool:
    until = time.monotonic() + seconds
    try:
        while time.monotonic() < until:
            connection.sendall(piece)
            time.sleep(SHORT / 10)
    except ConnectionError:
        return False
    return True


def _ask(port: int, path: str = "/") -> str:
    with _connect(port) as connection:
        connection.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        return _reply(connection)


def test_a_connection_that_never_sends_a_request_is_closed(port):
    with _connect(port) as connection:
        started = time.monotonic()
        assert _closed(connection)
        assert time.monotonic() - started < SHORT * 5


def test_dripping_a_header_does_not_extend_the_deadline(port):
    with _connect(port) as connection:
        connection.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nX-Slow: ")
        assert not _drip(connection, b"a", SHORT * 5)


def test_the_second_request_on_a_connection_has_the_same_deadline(port):
    with _connect(port) as connection:
        connection.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        assert "got 0" in _reply(connection)
        connection.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nX-Slow: ")
        assert not _drip(connection, b"a", SHORT * 5)


def test_a_slow_upload_and_a_slow_download_outlast_the_header_deadline_and_keep_the_connection(port):
    with _connect(port) as connection:
        connection.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 9\r\n\r\n")
        for _ in range(9):
            connection.sendall(b"x")
            time.sleep(SHORT / 4)
        assert "got 9" in _reply(connection)
        connection.sendall(b"GET /slow HTTP/1.1\r\nHost: x\r\n\r\n")
        assert _reply(connection).count("part") == 6
        time.sleep(SHORT * 2)
        connection.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        assert "got 0" in _reply(connection)


def test_an_answered_upload_may_finish(port):
    with _connect(port) as connection:
        connection.sendall(b"POST /early HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\nx")
        assert "got 0" in _reply(connection)
        connection.sendall(b"xxxx")
        connection.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        assert "got 0" in _reply(connection)


def test_dripping_an_answered_upload_does_not_hold_the_connection(port):
    with _connect(port) as connection:
        connection.sendall(b"POST /early HTTP/1.1\r\nHost: x\r\nContent-Length: 1000000\r\n\r\nx")
        assert "got 0" in _reply(connection)
        assert not _drip(connection, b"x", SHORT * 5)


def test_the_rest_of_a_refused_upload_may_take_longer_when_it_keeps_coming(port, monkeypatch):
    monkeypatch.setattr(connections, "_DRAIN_BYTES_PER_SECOND", 100)
    with _connect(port) as connection:
        connection.sendall(b"POST /early HTTP/1.1\r\nHost: x\r\nContent-Length: 1000000\r\n\r\nx")
        assert "got 0" in _reply(connection)
        assert _drip(connection, bytes(100), SHORT * 5)


def _ask_for(port: int, path: str) -> socket.socket:
    connection = socket.socket()
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
    connection.settimeout(10)
    connection.connect(("127.0.0.1", port))
    connection.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
    return connection


@pytest.mark.parametrize("path", ["/whole", "/pieces"])
def test_a_reader_that_stops_is_disconnected(port, path, request):
    open_now = request.node.server.server_state.connections
    with _ask_for(port, path) as connection:
        assert connection.recv(12) == b"HTTP/1.1 200"
        time.sleep(SHORT * 4)
        assert not open_now


@pytest.mark.parametrize(("left", "aborted"), [(138_560, False), (138_561, True), (200_000, True)])
def test_a_slow_reader_keeps_the_connection_and_a_stopped_one_does_not(left, aborted):
    seen = []
    unsent = [200_000, left, left]
    protocol = connections.LimitedProtocol.__new__(connections.LimitedProtocol)
    protocol.transport = SimpleNamespace(
        get_write_buffer_size=lambda: unsent.pop(0), abort=lambda: seen.append("aborted")
    )
    protocol.loop = SimpleNamespace(call_later=lambda seconds, _check: seen.append(seconds))
    protocol._wait_for_reader()
    protocol._check_reader()
    assert seen == [60, "aborted" if aborted else 60]


def _refused(port: int) -> bool:
    try:
        return "got 0" not in _ask(port)
    except ConnectionError:
        return True


def _from(monkeypatch, host: str) -> None:
    monkeypatch.setattr(connections, "get_remote_addr", lambda transport: (host, 50000))


@pytest.fixture
def held():
    opened = []

    def hold(port: int, count: int) -> list[socket.socket]:
        for _ in range(count):
            connection = _connect(port)
            connection.sendall(b"GET /slow HTTP/1.1\r\nHost: x\r\n\r\n")
            assert connection.recv(12) == b"HTTP/1.1 200"
            opened.append(connection)
        return opened

    yield hold
    for connection in opened:
        connection.close()


def test_one_source_cannot_take_every_connection(port, held, monkeypatch, caplog):
    monkeypatch.setattr(connections, "MAX_CONNECTIONS_PER_SOURCE", 2)
    _from(monkeypatch, "2001:db8::1")
    held(port, 2)
    _from(monkeypatch, "2001:db8::2")
    with caplog.at_level(logging.WARNING, logger="app.connections"):
        for _ in range(3):
            assert _refused(port)
    assert len([r for r in caplog.records if r.name == "app.connections"]) == 1
    _from(monkeypatch, "2001:db8:0:1::1")
    assert "got 0" in _ask(port)
    _from(monkeypatch, "2001:db8::1")
    deadline = time.monotonic() + 10
    while _refused(port):
        assert time.monotonic() < deadline
        time.sleep(0.1)


@pytest.mark.parametrize(
    ("port", "source"),
    [
        ({}, "127.0.0.1"),
        ({}, "::ffff:127.0.0.1"),
        ({"FORWARDED_ALLOW_IPS": "172.30.4.0/24"}, "172.30.4.7"),
    ],
    indirect=["port"],
)
def test_people_behind_this_computer_or_a_named_proxy_do_not_share_one_quota(port, held, monkeypatch, source):
    monkeypatch.setattr(connections, "MAX_CONNECTIONS_PER_SOURCE", 1)
    _from(monkeypatch, source)
    held(port, 3)
    assert "got 0" in _ask(port)


def test_this_computer_reaching_itself_by_its_network_address_is_not_limited(port, held, monkeypatch):
    monkeypatch.setattr(connections, "MAX_CONNECTIONS_PER_SOURCE", 1)
    monkeypatch.setattr(connections, "get_local_addr", lambda transport: ("192.168.1.5", 7860))
    _from(monkeypatch, "192.168.1.5")
    held(port, 3)
    assert "got 0" in _ask(port)


def test_the_total_is_limited_even_for_this_computer(port, held, monkeypatch):
    monkeypatch.setattr(connections, "MAX_CONNECTIONS", 3)
    held(port, 3)
    assert _refused(port)


def _six_works() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as probe:
            probe.bind(("::1", 0))
    except OSError:
        return False
    return True


SIX = pytest.mark.skipif(not _six_works(), reason="這台電腦沒有 IPv6")
FOUR, OTHER = "127.0.0.1", "::1"


@pytest.fixture
def bound():
    opened = []

    def bind(host: str, port: int = 0) -> list[socket.socket]:
        sockets = _bind(host, port)
        opened.extend(sockets)
        return sockets

    yield bind
    for sock in opened:
        sock.close()


@SIX
@pytest.mark.parametrize(
    ("host", "expected"),
    [
        (FOUR, {FOUR, OTHER}),
        (OTHER, {FOUR, OTHER}),
        ("localhost", {FOUR, OTHER}),
        ("0.0.0.0", {"0.0.0.0", OTHER}),
        ("::", {"::", FOUR}),
    ],
)
def test_the_service_holds_both_addresses_of_this_computer_on_one_port(bound, host, expected):
    sockets = bound(host)
    assert {sock.getsockname()[0] for sock in sockets} == expected
    assert len({sock.getsockname()[1] for sock in sockets}) == 1


def test_an_address_on_the_network_adds_no_other_address(monkeypatch):
    found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.5", 7000))]
    monkeypatch.setattr(entry.socket, "getaddrinfo", lambda *_, **__: found)
    assert entry._addresses("asr.lan", 7000) == [(socket.AF_INET, "192.168.1.5")]


@SIX
@pytest.mark.parametrize("address", [FOUR, OTHER])
def test_both_addresses_reach_the_service_and_nobody_else_can_take_them(port, address):
    connection = http.client.HTTPConnection(address, port, timeout=10)
    connection.request("GET", "/")
    assert connection.getresponse().read() == b"got 0"
    connection.close()
    with socket.socket(socket.AF_INET6 if address == OTHER else socket.AF_INET) as other:
        if os.name == "nt":
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind((address, port))


@SIX
@pytest.mark.parametrize("host", [FOUR, "0.0.0.0"])
def test_the_service_does_not_start_when_a_program_holds_the_other_loopback_address(host):
    with socket.socket(socket.AF_INET6) as other:
        other.bind((OTHER, 0))
        other.listen()
        taken = other.getsockname()[1]
        with pytest.raises(SystemExit, match=rf"無法使用 \[::1\]:{taken}，這個埠已經被另一個程式佔用"):
            _bind(host, taken)
    with socket.socket() as again:
        again.bind((FOUR, taken))


@pytest.mark.skipif(os.name != "nt", reason="只有 Windows 能獨占所有位址")
def test_a_port_held_exclusively_on_every_address_is_explained():
    with socket.socket(socket.AF_INET6) as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        other.bind(("::", 0))
        with pytest.raises(SystemExit, match="被另一個程式獨占，或被 Windows 保留"):
            _bind(FOUR, other.getsockname()[1])


class _NoSix(socket.socket):
    failure = errno.EADDRNOTAVAIL
    at_creation = False

    def __init__(self, family=socket.AF_INET, *rest, **options) -> None:
        if family == socket.AF_INET6 and self.at_creation:
            raise OSError(self.failure, "no IPv6")
        super().__init__(family, *rest, **options)

    def bind(self, address) -> None:
        if ":" in address[0]:
            raise OSError(self.failure, "no IPv6")
        super().bind(address)


@pytest.mark.parametrize("host", [FOUR, "localhost", "0.0.0.0"])
@pytest.mark.parametrize(("failure", "at_creation"), [(errno.EADDRNOTAVAIL, False), (errno.EAFNOSUPPORT, True)])
def test_a_computer_or_container_without_ipv6_still_starts(bound, monkeypatch, host, failure, at_creation):
    monkeypatch.setattr(_NoSix, "failure", failure)
    monkeypatch.setattr(_NoSix, "at_creation", at_creation)
    monkeypatch.setattr(entry.socket, "socket", _NoSix)
    assert [sock.getsockname()[0] for sock in bound(host)] == [FOUR if host == "localhost" else host]


def test_an_address_the_user_asked_for_is_never_skipped(monkeypatch):
    monkeypatch.setattr(entry.socket, "socket", _NoSix)
    with pytest.raises(SystemExit, match=r"無法使用 \[::1\]:"):
        _bind(OTHER, 0)


@pytest.mark.parametrize(
    ("named", "trusted", "strangers"),
    [
        (None, [], ["127.0.0.1", "::1"]),
        ("127.0.0.1", ["127.0.0.1", "::1"], ["192.168.1.5"]),
        ("::1", ["127.0.0.1", "::1"], ["192.168.1.5"]),
        ("127.0.0.0/8, 10.1.2.3", ["127.0.0.1", "::1", "10.1.2.3"], ["192.168.1.5"]),
        ("10.1.2.3", ["10.1.2.3"], ["127.0.0.1", "::1"]),
        ("*", ["127.0.0.1", "::1", "192.168.1.5"], []),
    ],
)
def test_a_proxy_on_this_computer_is_trusted_on_both_addresses(monkeypatch, named, trusted, strangers):
    if named is None:
        monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    else:
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", named)
    config = server_config(_app, FOUR, 0, "INFO")
    assert config.proxy_headers is (named is not None)
    if named is not None:
        hosts = _TrustedHosts(config.forwarded_allow_ips)
        assert all(host in hosts for host in trusted)
        assert not any(host in hosts for host in strangers)


@pytest.mark.skipif(os.name != "nt", reason="其他系統不讓別的帳號共用同一個埠")
def test_another_program_cannot_take_the_loopback_address_of_a_service_on_every_address(bound):
    ours = bound("0.0.0.0")
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", ours[0].getsockname()[1]))


@pytest.mark.skipif(os.name != "nt", reason="其他系統不讓別的帳號共用同一個埠")
def test_the_service_does_not_start_beside_a_program_on_its_loopback_address():
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        with pytest.raises(SystemExit, match="無法使用 0.0.0.0"):
            _bind("0.0.0.0", other.getsockname()[1])
