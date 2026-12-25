from __future__ import annotations

import argparse
import contextlib
import errno
import ipaddress
import logging
import os
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import uvicorn
from fastapi import FastAPI
from uvicorn.middleware.proxy_headers import _TrustedHosts

from .audio import stop_ffmpeg
from .config import ConfigError, load_settings
from .connections import LimitedProtocol
from .logsetup import (
    leave_console,
    log_crashes_to,
    log_security_to,
    log_to_file,
    one_line,
    set_level,
    setup_logging,
    versions,
)
from .main import create_app

if TYPE_CHECKING:
    from starlette.types import ASGIApp

    from .tray import Tray

log = logging.getLogger(__name__)

_CRASH_LOG = "listenmiao-crash.log"
_SECURITY_LOG = "security.log"
_MAX_LOGGED_METHOD = 20
_MAX_LOGGED_PATH = 300
_PACKAGES = ("uvicorn", "fastapi", "sherpa-onnx", "imageio-ffmpeg", "huggingface-hub")
_CTRL_CLOSE_EVENT = 2
_PORT_OPTION = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
_SHUTDOWN_SECONDS = 10
_LOOPBACK = ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1"))
_ADDRESS_MISSING = (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL)
_BIND_FAILED = {errno.EADDRINUSE: "，這個埠已經被另一個程式佔用，請先關掉那個程式"}
if os.name == "nt":
    _BIND_FAILED[errno.EACCES] = (
        "，這個埠被另一個程式獨占，或被 Windows 保留；請先關掉那個程式，或在 .env 把 ASR_PORT 改成別的埠"
    )
_console_handlers: list[object] = []


def _on_console_event(event: int, on_close: Callable[[], None]) -> bool:
    if event == _CTRL_CLOSE_EVENT:
        log.warning("終端機視窗被關閉，服務會被系統直接結束，不會跑完正常的關閉流程")
        on_close()
    return False


def _watch_console_close(on_close: Callable[[], None]) -> None:
    import ctypes
    from ctypes import wintypes

    handler = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)(lambda event: _on_console_event(event, on_close))
    if not ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True):
        log.warning("無法監聽終端機視窗關閉，關閉視窗時不會留下記錄")
        return
    _console_handlers.append(handler)


def _shortened(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}…（共 {len(text)} 字）"


class _AccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, http_version, status = record.args
            record.args = (
                one_line(client),
                _shortened(method, _MAX_LOGGED_METHOD),
                _shortened(path, _MAX_LOGGED_PATH),
                http_version,
                status,
            )
            polling = path in ("/api/config", "/api/jobs") or (
                path.startswith(("/api/jobs/", "/api/renders/"))
                and not path.endswith("/file")
                and "/export/" not in path
            )
            routine = method == "POST" and path in ("/api/hotwords/count", "/api/service-proof")
            if ((method == "GET" and polling) or routine) and isinstance(status, int) and status < 400:
                return False
        return True


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app", description="啟動 ListenMiao 服務")
    parser.add_argument(
        "--updatable",
        action="store_true",
        help="由啟動腳本啟動：網頁上按「立即更新」時服務會關閉，由啟動腳本套用新版後重新啟動",
    )
    parser.add_argument(
        "--tray",
        action="store_true",
        help="在 Windows 的系統匣顯示圖示，可以從圖示開啟網頁或結束服務；由啟動腳本以隱藏視窗啟動時使用",
    )
    return parser.parse_args()


def _proxies() -> str | None:
    named = os.environ.get("FORWARDED_ALLOW_IPS")
    if not named:
        return None
    trusted = _TrustedHosts(named)
    known = [ip in trusted for _, ip in _LOOPBACK]
    return ",".join([named, *(ip for _, ip in _LOOPBACK)]) if any(known) and not all(known) else named


def server_config(app: ASGIApp, host: str, port: int, log_level: str) -> uvicorn.Config:
    proxies = _proxies()
    return uvicorn.Config(
        app,
        host=host,
        port=port,
        http=LimitedProtocol,
        ws="none",
        log_level=log_level.lower(),
        server_header=False,
        log_config=None,
        timeout_graceful_shutdown=_SHUTDOWN_SECONDS,
        proxy_headers=bool(proxies),
        forwarded_allow_ips=proxies,
    )


def create_server(app: FastAPI, host: str, port: int, log_level: str) -> uvicorn.Server:
    server = uvicorn.Server(server_config(app, host, port, log_level))
    app.state.stopping = lambda: server.should_exit
    return server


def main() -> None:
    args = _arguments()
    if args.tray and os.name != "nt":
        sys.exit("--tray 只能在 Windows 使用")
    setup_logging(None)
    try:
        settings = load_settings()
    except ConfigError as exc:
        sys.exit(f"設定錯誤：{exc}")
    set_level(settings.log_level)
    path = settings.logs_dir / "listenmiao.log"
    log_to_file(path, None, settings.log_file_bytes, settings.log_file_count)
    log_security_to(settings.logs_dir / _SECURITY_LOG, settings.log_file_bytes, settings.log_file_count)
    log_crashes_to(settings.logs_dir / _CRASH_LOG, "主服務行程", settings.log_file_bytes)
    log.info(
        "日誌%s寫入 %s（登入與帳號的紀錄另外寫入同一資料夾的 %s，推論子行程寫入 inference.log，"
        "原生程式碼當掉時的呼叫堆疊寫入 %s 與 inference-crash.log）",
        "接下來只" if args.tray else "同時",
        path,
        _SECURITY_LOG,
        _CRASH_LOG,
    )
    if args.tray:
        leave_console(path)
    log.info("%s", versions(_PACKAGES))
    log.info(
        "設定：%s:%d，接受的主機名稱 %s，存取權杖%s，模型清單 %s，資料目錄 %s，硬體設定檔 %s，上傳上限 %d MB，"
        "音訊上限 %d 秒，排隊上限 %d 筆，結果保留 %d 秒，字幕字型 %s（%s），日誌 %s、每個檔 %d MB、保留 %d 個",
        settings.host,
        settings.port,
        "、".join(sorted(settings.allowed_hosts)),
        "開啟" if settings.access_token is not None else "關閉",
        settings.models_file,
        settings.data_dir.resolve(),
        settings.hardware_profile,
        settings.max_upload_mb,
        settings.max_audio_seconds,
        settings.max_queue,
        settings.job_ttl_seconds,
        settings.subtitle_font,
        settings.subtitle_fonts_dir,
        settings.log_level,
        settings.log_file_mb,
        settings.log_file_count,
    )
    try:
        app = create_app(settings)
    except ConfigError as exc:
        log.error("設定錯誤：%s", exc)
        sys.exit(f"設定錯誤：{exc}")
    if os.name == "nt":
        _watch_console_close(app.state.log_unfinished)
    server = create_server(app, settings.host, settings.port, settings.log_level)
    logging.getLogger("uvicorn.access").addFilter(_AccessLog())
    sockets = _bind(settings.host, settings.port)
    if args.updatable:
        app.state.exit_for_update = lambda: setattr(server, "should_exit", True)
    tray = _start_tray(settings.logs_dir, server) if args.tray else None
    try:
        with contextlib.suppress(KeyboardInterrupt):
            server.run(sockets=sockets)
    finally:
        stop_ffmpeg()
        if tray is not None:
            tray.stop()


def _start_tray(logs_dir: Path, server: uvicorn.Server) -> Tray:
    from .cli import load
    from .tray import Tray

    tray = Tray(load().service_url(None), logs_dir, lambda: setattr(server, "should_exit", True))
    tray.start()
    return tray


def _place(family: int, ip: str, port: int) -> str:
    return f"[{ip}]:{port}" if family == socket.AF_INET6 else f"{ip}:{port}"


def _addresses(host: str, port: int) -> list[tuple[int, str]]:
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    except socket.gaierror as exc:
        log.error("無法解析 %s（%s），服務沒有啟動", host, exc)
        sys.exit(f"無法解析 {host}：{exc}")
    wanted = list(dict.fromkeys((family, address[0]) for family, _, _, _, address in found))
    ips = [ipaddress.ip_address(ip) for _, ip in wanted]
    if not all(ip.is_loopback or ip.is_unspecified for ip in ips):
        return wanted
    everywhere = {family for (family, _), ip in zip(wanted, ips, strict=True) if ip.is_unspecified}
    return wanted + [own for own in _LOOPBACK if own not in wanted and own[0] not in everywhere]


def _open(family: int, ip: str, port: int) -> socket.socket:
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, _PORT_OPTION, 1)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind((ip, port))
    except OSError:
        sock.close()
        raise
    return sock


def _bind(host: str, port: int) -> list[socket.socket]:
    sockets = []
    for family, ip in _addresses(host, port):
        try:
            sockets.append(_open(family, ip, port))
        except OSError as exc:
            if exc.errno in _ADDRESS_MISSING and (family, ip) in _LOOPBACK and ip != host:
                log.info("這台電腦沒有 %s，略過這個位址", ip)
                continue
            for opened in sockets:
                opened.close()
            place = _place(family, ip, port)
            log.error("無法使用 %s（%s），服務沒有啟動", place, exc)
            sys.exit(f"無法使用 {place}{_BIND_FAILED.get(exc.errno, '')}：{exc}")
        port = sockets[-1].getsockname()[1]
    if not sockets:
        sys.exit(f"無法使用 {host}：這台電腦沒有這個位址，服務沒有啟動")
    log.info("已綁定 %s", "、".join(f"http://{_place(s.family, *s.getsockname()[:2])}" for s in sockets))
    return sockets


if __name__ == "__main__":
    main()
