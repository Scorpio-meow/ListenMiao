from __future__ import annotations

import argparse
import contextlib
import logging
import os
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import uvicorn

from .audio import stop_ffmpeg
from .config import ConfigError, load_settings
from .logsetup import log_crashes_to, log_to_file, one_line, set_level, setup_logging, versions
from .main import create_app

if TYPE_CHECKING:
    from starlette.types import ASGIApp

    from .tray import Tray

log = logging.getLogger(__name__)

_CRASH_LOG = "listenmiao-crash.log"
_PACKAGES = ("uvicorn", "fastapi", "sherpa-onnx", "imageio-ffmpeg", "huggingface-hub")
_CTRL_CLOSE_EVENT = 2
_SHUTDOWN_SECONDS = 10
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


class _AccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, http_version, status = record.args
            record.args = (one_line(client), method, path, http_version, status)
            polling = path in ("/api/config", "/api/jobs") or (
                path.startswith(("/api/jobs/", "/api/renders/"))
                and not path.endswith("/file")
                and "/export/" not in path
            )
            counting = method == "POST" and path == "/api/hotwords/count"
            if ((method == "GET" and polling) or counting) and isinstance(status, int) and status < 400:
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


def server_config(app: ASGIApp, host: str, port: int, log_level: str) -> uvicorn.Config:
    return uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level=log_level.lower(),
        server_header=False,
        log_config=None,
        timeout_graceful_shutdown=_SHUTDOWN_SECONDS,
        proxy_headers=bool(os.environ.get("FORWARDED_ALLOW_IPS")),
    )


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
    log_crashes_to(settings.logs_dir / _CRASH_LOG, "主服務行程", settings.log_file_bytes)
    log.info(
        "日誌同時寫入 %s（推論子行程寫入同一資料夾的 inference.log，原生程式碼當掉時的呼叫堆疊寫入 %s 與 inference-crash.log）",
        path,
        _CRASH_LOG,
    )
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
    config = server_config(app, settings.host, settings.port, settings.log_level)
    logging.getLogger("uvicorn.access").addFilter(_AccessLog())
    sockets = _bind(settings.host, settings.port)
    server = uvicorn.Server(config)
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


def _url(sock: socket.socket) -> str:
    host, port = sock.getsockname()[:2]
    return f"http://[{host}]:{port}" if sock.family == socket.AF_INET6 else f"http://{host}:{port}"


def _bind(host: str, port: int) -> list[socket.socket]:
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    except socket.gaierror as exc:
        log.error("無法解析 %s（%s），服務沒有啟動", host, exc)
        sys.exit(f"無法解析 {host}：{exc}")
    addresses = list(dict.fromkeys((family, address[:2]) for family, _, _, _, address in found))
    sockets = []
    for family, address in addresses:
        sock = socket.socket(family, socket.SOCK_STREAM)
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try:
            sock.bind(address)
        except OSError as exc:
            for opened in [*sockets, sock]:
                opened.close()
            log.error("無法使用 %s:%d（%s），服務沒有啟動", address[0], address[1], exc)
            sys.exit(f"無法使用 {address[0]}:{address[1]}：{exc}")
        sockets.append(sock)
    log.info("已綁定 %s", "、".join(_url(sock) for sock in sockets))
    return sockets


if __name__ == "__main__":
    main()
