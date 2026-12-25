from __future__ import annotations

import copy
import faulthandler
import logging
import os
import platform
import re
import shutil
import sys
import threading
import time
import tomllib
from datetime import datetime
from importlib import metadata
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import TextIO

from huggingface_hub.utils import logging as hub_logging

_PROJECT_FILE = Path(__file__).resolve().parent.parent / "pyproject.toml"
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
MAX_LOGGED_TEXT_LENGTH = 1000
AUDIT_LOGGER = "app.audit"
AUDIT_RECORDS_PER_HOUR = 100
_AUDIT_WINDOW_SECONDS = 3600
_MAX_AUDIT_KINDS = 16384
_STDERR_LOG_LINES = 20
_STD_OUTPUT_HANDLE = -11
_STD_ERROR_HANDLE = -12

log = logging.getLogger(__name__)


def one_line(text: str | None) -> str:
    return " ".join(_CONTROL_CHARACTERS.sub(" ", text or "").split())[:MAX_LOGGED_TEXT_LENGTH]


def _now(timestamp: float, timespec: str) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(sep=" ", timespec=timespec)


class _Formatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        return _now(record.created, "milliseconds")


def _formatter(process_label: str | None) -> logging.Formatter:
    label = f"{process_label} " if process_label else ""
    return _Formatter(f"%(asctime)s %(levelname)s [{label}%(process)d] %(name)s: %(message)s")


def _log_thread_crash(args: threading.ExceptHookArgs) -> None:
    if issubclass(args.exc_type, SystemExit):
        return
    log.critical(
        "執行緒 %s 因未處理的例外而結束", args.thread, exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )


def _log_crash(exc_type: type[BaseException], exc: BaseException, traceback: TracebackType | None) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, traceback)
        return
    log.critical("行程因未處理的例外而結束", exc_info=(exc_type, exc, traceback))


def _log_unraisable(unraisable: sys.UnraisableHookArgs) -> None:
    log.error(
        "被忽略的例外（%s）：%r",
        unraisable.err_msg,
        unraisable.object,
        exc_info=(unraisable.exc_type, unraisable.exc_value, unraisable.exc_traceback),
    )


def setup_logging(process_label: str | None) -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="backslashreplace")
    console = logging.StreamHandler()
    console.setFormatter(_formatter(process_label))
    logging.basicConfig(level=logging.INFO, handlers=[console])
    logging.captureWarnings(True)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    hub = hub_logging.get_logger()
    for handler in list(hub.handlers):
        hub.removeHandler(handler)
    threading.excepthook = _log_thread_crash
    sys.excepthook = _log_crash
    sys.unraisablehook = _log_unraisable


def set_level(level: str) -> None:
    logging.getLogger().setLevel(level)


def _rotating(path: Path, process_label: str | None, max_bytes: int, backup_count: int) -> logging.Handler:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
    handler.setFormatter(_formatter(process_label))
    return handler


def log_to_file(path: Path, process_label: str | None, max_bytes: int, backup_count: int) -> logging.Handler:
    handler = _rotating(path, process_label, max_bytes, backup_count)
    logging.getLogger().addHandler(handler)
    return handler


def _wanted_in_service_log(record: logging.LogRecord) -> bool:
    return (
        record.name != AUDIT_LOGGER
        or record.levelno >= logging.getLogger().level
        or getattr(record, "over_quota", False)
    )


def audit_for(subject: str, message: str, *args: object, level: int = logging.INFO) -> None:
    logging.getLogger(AUDIT_LOGGER).log(level, message, *args, extra={"subject": subject})


class _AuditQuota(logging.Filter):
    def __init__(self) -> None:
        super().__init__()
        self._kinds: dict[tuple[str, str], tuple[float, int]] = {}
        self._lock = threading.Lock()

    def filter(self, record: logging.LogRecord) -> bool | logging.LogRecord:
        kind, now = (getattr(record, "subject", ""), str(record.msg)), time.monotonic()
        with self._lock:
            started, count = self._kinds.pop(kind, (now, 0))
            if now - started >= _AUDIT_WINDOW_SECONDS:
                started, count = now, 0
            if len(self._kinds) >= _MAX_AUDIT_KINDS:
                del self._kinds[next(iter(self._kinds))]
            self._kinds[kind] = started, count + 1
        record.over_quota = count >= AUDIT_RECORDS_PER_HOUR
        if count != AUDIT_RECORDS_PER_HOUR:
            return count < AUDIT_RECORDS_PER_HOUR
        last = copy.copy(record)
        last.msg = "%s（同樣的紀錄一小時內超過 %d 筆，接下來的只記在 listenmiao.log）"
        last.args = (record.getMessage(), AUDIT_RECORDS_PER_HOUR)
        return last


def log_security_to(path: Path, max_bytes: int, backup_count: int) -> logging.Handler:
    handler = _rotating(path, None, max_bytes, backup_count)
    handler.addFilter(_AuditQuota())
    audit = logging.getLogger(AUDIT_LOGGER)
    audit.setLevel(logging.INFO)
    audit.addHandler(handler)
    for service_log in logging.getLogger().handlers:
        service_log.addFilter(_wanted_in_service_log)
    return handler


def leave_console(path: Path) -> None:
    import ctypes
    import msvcrt

    root = logging.getLogger()
    for handler in list(root.handlers):
        if type(handler) is logging.StreamHandler:
            handler.flush()
            root.removeHandler(handler)
    logging.raiseExceptions = False
    print(f"接下來的日誌只寫入 {path}", flush=True)
    nowhere = msvcrt.get_osfhandle(os.open(os.devnull, os.O_RDWR))
    for name in (_STD_OUTPUT_HANDLE, _STD_ERROR_HANDLE):
        ctypes.windll.kernel32.SetStdHandle(name, ctypes.c_void_p(nowhere))


def _open_capped(path: Path, max_bytes: int, header: str) -> TextIO:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > max_bytes:
        os.replace(path, path.with_name(path.name + ".1"))
    file = path.open("a", encoding="utf-8")
    file.write(f"{_now(datetime.now().timestamp(), 'seconds')} {header}（pid {os.getpid()}）\n")
    file.flush()
    return file


def log_crashes_to(path: Path, process_name: str, max_bytes: int) -> None:
    faulthandler.enable(file=_open_capped(path, max_bytes, f"{process_name}啟動"))


def capture_native_stderr(path: Path, process_name: str, max_bytes: int) -> None:
    native = _open_capped(path, max_bytes, f"{process_name}啟動")
    previous = sys.stderr
    previous.flush()
    console = os.dup(2)
    os.dup2(native.fileno(), 2)
    if os.name == "nt":
        import ctypes
        import msvcrt

        ctypes.windll.kernel32.SetStdHandle(_STD_ERROR_HANDLE, msvcrt.get_osfhandle(2))
    sys.stderr = open(console, "w", encoding=previous.encoding, errors=previous.errors, buffering=1)
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and handler.stream is previous:
            handler.setStream(sys.stderr)


def remove_tree(path: Path, logger: logging.Logger) -> None:
    if not path.exists():
        return

    def failed(_function: object, failed_path: str, exc: BaseException) -> None:
        logger.warning("無法刪除 %s：%s", failed_path, exc)

    shutil.rmtree(path, onexc=failed)


def log_stderr(logger: logging.Logger, what: str, stderr: str) -> None:
    lines = [line.rstrip() for line in stderr.splitlines() if line.strip()]
    if not lines:
        return
    shown = lines[-_STDERR_LOG_LINES:]
    scope = f"{len(lines)} 行" if len(shown) == len(lines) else f"{len(lines)} 行，以下是最後 {len(shown)} 行"
    logger.info("%s在 stderr 輸出 %s：\n%s", what, scope, "\n".join(shown))


def project() -> dict:
    return tomllib.loads(_PROJECT_FILE.read_text(encoding="utf-8"))["project"]


def versions(packages: tuple[str, ...]) -> str:
    info = project()
    found = []
    for name in packages:
        try:
            found.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            found.append(f"{name} 未安裝")
    return (
        f"ListenMiao {info['version']}（Python {platform.python_version()}，{platform.platform()}）；"
        f"套件：{'、'.join(found)}"
    )
