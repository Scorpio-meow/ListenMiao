import gc
import logging
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import __main__ as main_module
from app.__main__ import _AccessLog
from app.logsetup import (
    AUDIT_LOGGER,
    AUDIT_RECORDS_PER_HOUR,
    _log_thread_crash,
    _log_unraisable,
    audit_for,
    log_security_to,
    log_stderr,
    log_to_file,
)

ROOT = Path(__file__).resolve().parent.parent


def _access(method: str, path: str, status: int) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1", method, path, "1.1", status),
        None,
    )


def test_log_file_is_utf8_with_process_label(tmp_path):
    path = tmp_path / "logs" / "inference.log"
    handler = log_to_file(path, "推論", 1024 * 1024, 1)
    try:
        logger = logging.getLogger("app.test")
        logger.setLevel(logging.INFO)
        logger.info("推論設定：OpenVINO・GPU・int8")
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
    assert f"[推論 {os.getpid()}] app.test: 推論設定：OpenVINO・GPU・int8" in path.read_text(encoding="utf-8")


def test_polling_and_hotword_counting_are_not_logged():
    quiet = _AccessLog()
    assert not quiet.filter(_access("GET", "/api/jobs", 200))
    assert not quiet.filter(_access("GET", "/api/renders/abc", 200))
    assert not quiet.filter(_access("POST", "/api/hotwords/count", 200))
    assert quiet.filter(_access("POST", "/api/hotwords/count", 422))
    assert quiet.filter(_access("POST", "/api/jobs", 202))
    assert quiet.filter(_access("PUT", "/api/jobs/abc/transcript", 200))
    assert quiet.filter(_access("GET", "/api/jobs/abc/export/srt", 200))
    assert quiet.filter(_access("GET", "/api/renders/abc/file", 200))


def test_proving_the_service_is_not_logged_but_a_refused_proof_is():
    quiet = _AccessLog()
    assert not quiet.filter(_access("POST", "/api/service-proof", 200))
    assert quiet.filter(_access("POST", "/api/service-proof", 404))


def test_a_long_method_or_path_is_cut_in_the_access_log():
    record = _access("X" * 5000, "/" + "a" * 60000, 404)
    assert _AccessLog().filter(record)
    message = record.getMessage()
    assert len(message) < 500
    assert "（共 5000 字）" in message
    assert "（共 60001 字）" in message
    assert message.endswith(" 404")

    short = _access("GET", "/api/jobs/abc/export/srt?name=1", 200)
    assert _AccessLog().filter(short)
    assert '"GET /api/jobs/abc/export/srt?name=1 HTTP/1.1" 200' in short.getMessage()


@pytest.fixture
def service_logs(tmp_path):
    root = logging.getLogger()
    audit = logging.getLogger(AUDIT_LOGGER)
    levels = root.level, audit.level
    filters = {handler: list(handler.filters) for handler in root.handlers}
    root.setLevel(logging.INFO)
    service = log_to_file(tmp_path / "listenmiao.log", None, 4000, 2)
    security = log_security_to(tmp_path / "security.log", 4000, 2)
    yield SimpleNamespace(root=root, service=tmp_path / "listenmiao.log", security=tmp_path / "security.log")
    root.removeHandler(service)
    audit.removeHandler(security)
    service.close()
    security.close()
    for handler, before in filters.items():
        handler.filters = before
    root.setLevel(levels[0])
    audit.setLevel(levels[1])


def test_account_records_go_to_both_logs_and_refused_requests_only_to_the_service_log(service_logs):
    logging.getLogger(AUDIT_LOGGER).info("小明登入")
    logging.getLogger("app.main").warning("拒絕請求：來源不允許")
    logging.getLogger("uvicorn.access").info("GET /api/jobs 401")

    security = service_logs.security.read_text(encoding="utf-8")
    service = service_logs.service.read_text(encoding="utf-8")
    assert "INFO" in security
    assert security.count("小明登入") == 1
    assert len(security.splitlines()) == 1
    assert service.count("小明登入") == 1
    assert "拒絕請求" in service
    assert "GET /api/jobs 401" in service


def test_refused_requests_cannot_push_account_records_out(service_logs):
    logging.getLogger(AUDIT_LOGGER).info("小明登入")
    for number in range(300):
        logging.getLogger("app.main").warning("拒絕請求 %d", number)

    kept = "".join(path.read_text(encoding="utf-8") for path in service_logs.service.parent.glob("listenmiao.log*"))
    assert "小明登入" not in kept
    assert "小明登入" in service_logs.security.read_text(encoding="utf-8")


def test_one_user_cannot_push_the_records_of_others_out(service_logs):
    audit_for("a1", "使用者 %s 登入", "a1")
    for _ in range(AUDIT_RECORDS_PER_HOUR + 50):
        audit_for("b2", "使用者 %s 登入", "b2")
    audit_for("a1", "使用者 %s 登出", "a1")

    kept = "".join(path.read_text(encoding="utf-8") for path in service_logs.security.parent.glob("security.log*"))
    assert "使用者 a1 登出" in kept
    assert kept.count("使用者 b2 登入") <= AUDIT_RECORDS_PER_HOUR + 1
    assert kept.count("只記在 listenmiao.log") == 1


def test_many_logins_cannot_hide_a_changed_token_or_a_paused_address(service_logs):
    for _ in range(AUDIT_RECORDS_PER_HOUR + 5):
        audit_for("b2", "使用者 %s 登入", "b2")
    audit_for("b2", "使用者 %s 換了新的權杖", "b2")
    assert "使用者 b2 換了新的權杖" in service_logs.security.read_text(encoding="utf-8")
    for number in range(AUDIT_RECORDS_PER_HOUR + 5):
        audit_for(f"10.0.0.{number}", "%s 被暫停", f"10.0.0.{number}", level=logging.WARNING)
    assert f"10.0.0.{AUDIT_RECORDS_PER_HOUR + 4} 被暫停" in service_logs.security.read_text(encoding="utf-8")


def test_records_over_the_quota_are_in_the_service_log_whatever_its_level(service_logs):
    service_logs.root.setLevel(logging.WARNING)
    for number in range(AUDIT_RECORDS_PER_HOUR + 2):
        audit_for("b2", "登入 %d", number)

    service = "".join(path.read_text(encoding="utf-8") for path in service_logs.service.parent.glob("listenmiao.log*"))
    security = "".join(path.read_text(encoding="utf-8") for path in service_logs.security.parent.glob("security.log*"))
    assert f"登入 {AUDIT_RECORDS_PER_HOUR + 1}\n" in service
    assert f"登入 {AUDIT_RECORDS_PER_HOUR - 1}\n" not in service
    assert f"登入 {AUDIT_RECORDS_PER_HOUR + 1}\n" not in security


def test_the_security_log_has_the_same_size_and_count_as_the_service_log(service_logs):
    for number in range(300):
        audit_for(str(number), "登入 %d", number)

    names = sorted(path.name for path in service_logs.security.parent.glob("security.log*"))
    assert names == ["security.log", "security.log.1", "security.log.2"]
    assert all(path.stat().st_size <= 4000 for path in service_logs.security.parent.glob("security.log*"))


def test_account_records_are_kept_when_the_service_log_only_wants_warnings(service_logs):
    service_logs.root.setLevel(logging.WARNING)
    logging.getLogger(AUDIT_LOGGER).info("小明登入")
    logging.getLogger(AUDIT_LOGGER).warning("登入失敗太多次")

    security = service_logs.security.read_text(encoding="utf-8")
    service = service_logs.service.read_text(encoding="utf-8")
    assert "小明登入" in security
    assert "登入失敗太多次" in security
    assert "小明登入" not in service
    assert "登入失敗太多次" in service


@pytest.mark.skipif(os.name != "nt", reason="只有 Windows 有系統匣模式")
def test_after_leaving_the_console_only_the_reason_for_exiting_is_still_written_there(tmp_path):
    console = tmp_path / "console.log"
    log_file = tmp_path / "listenmiao.log"
    child = "import subprocess, sys; print('child out'); print('child err', file=sys.stderr)"
    script = (
        "import logging, multiprocessing, pathlib, subprocess, sys\n"
        "from app.logsetup import leave_console, log_to_file, setup_logging\n"
        "setup_logging(None)\n"
        "logging.getLogger('app.test').info('startup line')\n"
        "log_to_file(pathlib.Path(sys.argv[1]), None, 1024 * 1024, 1)\n"
        "leave_console(pathlib.Path(sys.argv[1]))\n"
        "logging.getLogger('app.test').info('service line')\n"
        "subprocess.run([sys.executable, '-c', sys.argv[2]], check=True)\n"
        "sys.exit('reason line')\n"
    )
    with console.open("wb") as out:
        done = subprocess.run(
            [sys.executable, "-c", script, str(log_file), child],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            check=False,
        )
    written = console.read_text(encoding="utf-8", errors="replace")
    assert done.returncode == 1
    assert "startup line" in written
    assert "reason line" in written
    assert "service line" not in written
    assert "child" not in written
    assert "service line" in log_file.read_text(encoding="utf-8")


@pytest.mark.skipif(os.name != "nt", reason="只有 Windows 有系統匣模式")
def test_the_console_names_the_service_log_at_every_level_and_stays_small(tmp_path):
    log_file = tmp_path / "listenmiao.log"
    script = (
        "import logging, pathlib, sys\n"
        "from app.logsetup import leave_console, log_to_file, set_level, setup_logging\n"
        "setup_logging(None)\n"
        "set_level('ERROR')\n"
        "path = pathlib.Path(sys.argv[1])\n"
        "handler = log_to_file(path, None, 200, 1)\n"
        "leave_console(path)\n"
        "with path.open('rb'):\n"
        "    for _ in range(50):\n"
        "        logging.getLogger('app.test').error('x' * 100)\n"
        "raise RuntimeError('沒有記憶體')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script, str(log_file)],
        cwd=ROOT,
        env=os.environ | {"PYTHONIOENCODING": "utf-8"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert done.returncode == 1
    assert done.stdout.splitlines() == [f"接下來的日誌只寫入 {log_file}"]
    assert done.stderr == ""
    assert "RuntimeError: 沒有記憶體" in log_file.read_text(encoding="utf-8")


@pytest.mark.parametrize("tray", [True, False])
def test_only_the_tray_mode_leaves_the_console_and_only_after_the_log_files_are_open(tmp_path, monkeypatch, tray):
    if tray and os.name != "nt":
        pytest.skip("只有 Windows 有系統匣模式")
    steps = []

    class Stop(Exception):
        pass

    def stop(*_):
        steps.append("service")
        raise Stop

    settings = SimpleNamespace(log_level="INFO", logs_dir=tmp_path, log_file_bytes=1000, log_file_count=3)
    monkeypatch.setattr(sys, "argv", ["app", "--tray"] if tray else ["app"])
    monkeypatch.setattr(main_module, "load_settings", lambda: settings)
    monkeypatch.setattr(main_module, "setup_logging", lambda label: None)
    monkeypatch.setattr(main_module, "set_level", lambda level: None)
    monkeypatch.setattr(main_module, "log_to_file", lambda path, *rest: steps.append((path.name, *rest)))
    monkeypatch.setattr(main_module, "log_security_to", lambda path, *rest: steps.append((path.name, *rest)))
    monkeypatch.setattr(main_module, "log_crashes_to", lambda path, *rest: steps.append(path.name))
    monkeypatch.setattr(main_module, "leave_console", lambda path: steps.append(f"leave for {path.name}"))
    monkeypatch.setattr(main_module, "versions", stop)

    with pytest.raises(Stop):
        main_module.main()
    assert steps == [
        ("listenmiao.log", None, 1000, 3),
        ("security.log", 1000, 3),
        "listenmiao-crash.log",
        *(["leave for listenmiao.log"] if tray else []),
        "service",
    ]


def test_a_forged_client_address_cannot_start_a_new_log_line():
    record = _access("GET", "/", 200)
    record.args = ("1.2.3.4\n2026-01-01 INFO forged\x1b[31m", *record.args[1:])
    assert _AccessLog().filter(record)
    assert "\n" not in record.getMessage()
    assert "\x1b" not in record.getMessage()


def test_thread_crash_is_logged(caplog):
    def crash():
        raise RuntimeError("執行緒炸掉")

    previous = threading.excepthook
    threading.excepthook = _log_thread_crash
    try:
        with caplog.at_level(logging.CRITICAL, logger="app.logsetup"):
            thread = threading.Thread(target=crash, name="crash-test")
            thread.start()
            thread.join()
    finally:
        threading.excepthook = previous
    record = next(r for r in caplog.records if "crash-test" in r.getMessage())
    assert record.exc_info[1].args == ("執行緒炸掉",)


def test_log_time_has_timezone_offset(tmp_path):
    path = tmp_path / "service.log"
    handler = log_to_file(path, None, 1024 * 1024, 1)
    try:
        logger = logging.getLogger("app.test")
        logger.setLevel(logging.INFO)
        logger.info("時區")
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
    line = path.read_text(encoding="utf-8").splitlines()[0]
    assert re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}[+-]\d{2}:\d{2} INFO ", line)


def test_unraisable_exception_is_logged(caplog):
    class Broken:
        def __del__(self):
            raise RuntimeError("回收時炸掉")

    previous = sys.unraisablehook
    sys.unraisablehook = _log_unraisable
    try:
        with caplog.at_level(logging.ERROR, logger="app.logsetup"):
            Broken()
            gc.collect()
    finally:
        sys.unraisablehook = previous
    assert any(r.exc_info and r.exc_info[1].args == ("回收時炸掉",) for r in caplog.records)


def test_successful_subprocess_stderr_keeps_the_tail(caplog):
    logger = logging.getLogger("app.test")
    with caplog.at_level(logging.INFO, logger="app.test"):
        log_stderr(logger, "子行程", "\n".join(f"warning {i}" for i in range(30)) + "\n\n")
        log_stderr(logger, "安靜的子行程", "  \n")
    [record] = caplog.records
    message = record.getMessage()
    assert "30 行，以下是最後 20 行" in message
    assert "warning 29" in message
    assert "warning 9\n" not in message


def test_native_stderr_goes_to_file_and_python_stderr_stays_on_console(tmp_path):
    path = tmp_path / "native.log"
    script = (
        "import os, sys, pathlib\n"
        "from app.logsetup import capture_native_stderr\n"
        "capture_native_stderr(pathlib.Path(sys.argv[1]), '測試行程', 1024 * 1024)\n"
        "os.write(2, b'native line\\n')\n"
        "print('python line', file=sys.stderr)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script, str(path)],
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    written = path.read_text(encoding="utf-8")
    assert "測試行程啟動" in written
    assert "native line" in written
    assert "python line" not in written
    assert "python line" in proc.stderr
