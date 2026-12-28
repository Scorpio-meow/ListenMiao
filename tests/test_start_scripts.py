import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_scripts import run_bash, run_script, write_stub
from tests.test_service_proof import IMPOSTORS, TOKEN, _Handler, _Server, genuine, refusing

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="需要 /bin/bash")
BOX = '[System.Windows.Forms.MessageBox]::Show($message, "ListenMiao", "OK", {}) | Out-Null'
UV = """import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / "plan.json").read_text(encoding="utf-8"))
CALLS = HERE / "calls.log"
command = " ".join(sys.argv[1:])
with CALLS.open("a", encoding="utf-8") as log:
    print(command, file=log)


def wait_for(ready, seconds=40):
    deadline = time.monotonic() + seconds
    while not ready() and time.monotonic() < deadline:
        time.sleep(0.1)


def has(name, text):
    try:
        return text in (HERE / name).read_text(encoding="utf-8-sig")
    except (FileNotFoundError, PermissionError):
        return False


if "service_state" in command:
    done = subprocess.run([sys.executable, *sys.argv[6:]], cwd=PLAN["root"], env=os.environ | PLAN["env"])
    sys.exit(done.returncode)
elif "ASR_DATA_DIR" in command:
    print(json.dumps(PLAN["data"]) if "json" in command else PLAN["data"])
elif "ASR_TRAY" in command:
    print(PLAN["tray"])
elif "service_url" in command:
    print(PLAN["url"])
elif command.endswith(" apply --yes"):
    Path(".update/request.json").unlink()
    print(PLAN["update"])
    sys.exit(PLAN["update_code"])
elif "--updatable" in command:
    if PLAN["ends"] == "opened":
        wait_for(lambda: has("opened.txt", PLAN["url"]))
    elif PLAN["ends"] == "refused":
        wait_for(lambda: has("calls.log", "service_state"))
        time.sleep(5)
    elif PLAN["ends"] == "updates" and CALLS.read_text(encoding="utf-8").count("--updatable") == 1:
        Path(".update").mkdir(exist_ok=True)
        Path(".update/request.json").write_text("{}", encoding="utf-8")
    elif PLAN["ends"] == "updates":
        wait_for(lambda: has("boxes.txt", PLAN["update"].splitlines()[-1]))
    else:
        (Path(PLAN["data"]) / "logs" / "listenmiao.log").write_text(PLAN["log"], encoding="utf-8")
        sys.stdout.buffer.write(PLAN["console"].encode())
        sys.exit(3)
"""


@pytest.fixture
def machine(tmp_path):
    servers = []
    stub = tmp_path / "bin"
    stub.mkdir()
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    (project / ".env").write_text("", encoding="utf-8")

    def prepare(behaviour, **options) -> SimpleNamespace:
        url = "http://127.0.0.1:9"
        if behaviour is not None:
            servers.append(_Server(behaviour))
            url = servers[-1].url
        plan = {
            "root": str(ROOT),
            "url": url,
            "data": str(tmp_path / "data"),
            "tray": "off",
            "env": {
                "ASR_HOST": "127.0.0.1",
                "ASR_PORT": url.rpartition(":")[2],
                "ASR_ACCESS_TOKEN": TOKEN,
                "PYTHONIOENCODING": "utf-8",
            },
        }
        plan["env"] |= options.pop("env", {})
        (stub / "plan.json").write_text(json.dumps(plan | options), encoding="utf-8")
        (stub / "uv.py").write_text(UV, encoding="utf-8")
        return SimpleNamespace(project=project, stub=stub, url=url, server=servers[-1] if servers else None)

    yield prepare
    for server in servers:
        server.stop()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig") if path.exists() else ""


def _start_windows(machine: SimpleNamespace, *options: str) -> SimpleNamespace:
    script = (ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8-sig")
    for real, fake, count in (
        ("Start-Process $url", "Add-Content -LiteralPath $env:TEST_OPENED -Value $url", 2),
        (BOX.format("$icon"), "Add-Content -LiteralPath $env:TEST_BOXES -Encoding UTF8 -Value $message", 1),
        (BOX.format('"Information"'), "Add-Content -LiteralPath $env:TEST_BOXES -Encoding UTF8 -Value $message", 2),
    ):
        assert script.count(real) == count
        script = script.replace(real, fake)
    copy = machine.project / "scripts" / "start.ps1"
    copy.write_text(script, encoding="utf-8-sig")
    (machine.stub / "uv.cmd").write_text(f'@"{sys.executable}" "{machine.stub / "uv.py"}" %*\n', encoding="oem")
    env = {
        **os.environ,
        "PATH": f"{machine.stub}{os.pathsep}{os.environ['PATH']}",
        "TEST_OPENED": str(machine.stub / "opened.txt"),
        "TEST_BOXES": str(machine.stub / "boxes.txt"),
    }
    done = run_script(copy, env, *options)
    return _result(machine, done)


def _start_mac(machine: SimpleNamespace) -> SimpleNamespace:
    script = machine.project / "scripts" / "start.sh"
    script.write_bytes((ROOT / "scripts" / "start.sh").read_bytes())
    write_stub(machine.stub / "uname", "echo Darwin")
    write_stub(machine.stub / "open", f'echo "$*" >> "{machine.stub / "opened.txt"}"')
    write_stub(machine.stub / "uv", f'exec "{sys.executable}" "{machine.stub / "uv.py"}" "$@"')
    done = run_bash(script, machine.stub / "home", f"{machine.stub}:/usr/bin:/bin")
    return _result(machine, done)


def _result(machine: SimpleNamespace, done: subprocess.CompletedProcess) -> SimpleNamespace:
    calls = _read(machine.stub / "calls.log")
    output = done.stdout + done.stderr
    assert TOKEN not in calls + output + _read(machine.stub / "boxes.txt")
    return SimpleNamespace(
        code=done.returncode,
        output=output,
        calls=calls,
        opened=_read(machine.stub / "opened.txt").split(),
        boxes=_read(machine.stub / "boxes.txt"),
    )


def _health(handler: _Handler) -> None:
    assert [request.token for request in handler.seen] == [None] * len(handler.seen)
    assert handler.seen[0].path == "/api/health"


@WINDOWS
@pytest.mark.parametrize("proves", [True, False])
def test_start_ps1_opens_the_page_only_after_the_service_proves_itself(machine, proves):
    behaviour = genuine if proves else IMPOSTORS["wrong proof"]
    started = _start_windows(prepared := machine(behaviour, ends="opened" if proves else "refused"))
    assert started.code == 0, started.output
    assert started.opened == ([prepared.url] if proves else [])
    _health(prepared.server)


@WINDOWS
@pytest.mark.parametrize("proves", [True, False])
def test_start_ps1_in_tray_mode_opens_only_a_running_service_that_proves_itself(machine, proves):
    prepared = machine(genuine if proves else IMPOSTORS["wrong proof"], tray="on", ends="refused")
    started = _start_windows(prepared, "-Tray")
    assert started.opened == ([prepared.url] if proves else [])
    assert started.code == (0 if proves else 1), started.output
    assert "--updatable" not in started.calls
    assert (f"{prepared.url} 已經被另一個程式佔用，所以沒有開啟網頁" in started.boxes) is not proves
    _health(prepared.server)


def _asked_once(machine: SimpleNamespace) -> None:
    assert [request.path for request in machine.server.seen].count("/api/service-proof") == 1


@WINDOWS
@pytest.mark.parametrize("tray", [True, False])
def test_start_ps1_says_to_wait_after_too_many_attempts_and_does_not_ask_again(machine, tray):
    prepared = machine(refusing(429), tray="on" if tray else "off", ends="refused")
    started = _start_windows(prepared, *(["-Tray"] if tray else []))
    assert started.opened == []
    assert "嘗試太多次" in started.boxes
    assert "一分鐘後再" in started.boxes
    assert "自己開啟 http" not in started.boxes
    assert "已經被另一個程式佔用" not in started.boxes + started.output
    _asked_once(prepared)


@WINDOWS
def test_start_ps1_does_not_repeat_a_refused_proof(machine):
    prepared = machine(refusing(404), ends="refused")
    started = _start_windows(prepared)
    assert started.opened == []
    _asked_once(prepared)


@WINDOWS
@pytest.mark.parametrize("tray", [True, False])
def test_start_ps1_opens_a_service_without_a_token_as_before(machine, tray):
    prepared = machine(refusing(404), tray="on" if tray else "off", ends="opened", env={"ASR_ACCESS_TOKEN": "off"})
    started = _start_windows(prepared, *(["-Tray"] if tray else []))
    assert started.code == 0, started.output
    assert started.opened == [prepared.url]


STARTED = "接下來的日誌只寫入 data\\logs\\listenmiao.log\n"


@WINDOWS
@pytest.mark.parametrize(
    ("console", "log", "reason", "file"),
    [
        ("Traceback\nModuleNotFoundError: No module named 'x'\n", "昨天的日誌\n", "ModuleNotFoundError", "console.log"),
        (STARTED + "無法使用 127.0.0.1:7860\n", "昨天的日誌\n", "無法使用 127.0.0.1:7860", "console.log"),
        (STARTED, "啟動\nRuntimeError: 沒有記憶體\n", "RuntimeError: 沒有記憶體", "listenmiao.log"),
    ],
)
def test_start_ps1_in_tray_mode_shows_why_the_service_ended(machine, console, log, reason, file):
    started = _start_windows(machine(None, tray="on", ends="fails", console=console, log=log), "-Tray", "-NoBrowser")
    assert started.code == 3, started.output
    assert reason in started.boxes
    assert f"logs\\{file}，其他日誌在" in started.boxes
    assert ("昨天的日誌" in started.boxes) is False


@WINDOWS
def test_start_ps1_in_tray_mode_shows_what_the_update_left_for_the_user(machine):
    update = "已從 1.0.0 更新到 1.1.0\n注意：models.json 改過，保留你的版本"
    prepared = machine(None, tray="on", ends="updates", update=update, update_code=0)
    started = _start_windows(prepared, "-Tray", "-NoBrowser")
    assert started.code == 0, started.output
    assert "注意：models.json 改過，保留你的版本" in started.boxes
    assert "已從 1.0.0 更新到 1.1.0" not in started.boxes


@WINDOWS
def test_start_ps1_in_tray_mode_shows_why_the_update_failed(machine):
    prepared = machine(None, tray="on", ends="updates", update="更新失敗：連不上 GitHub", update_code=1)
    started = _start_windows(prepared, "-Tray", "-NoBrowser")
    assert started.code == 0, started.output
    assert "更新沒有完成，繼續用原本的版本" in started.boxes
    assert "更新失敗：連不上 GitHub" in started.boxes


@POSIX
@pytest.mark.parametrize("proves", [True, False])
def test_start_sh_opens_the_page_only_after_the_service_proves_itself(machine, proves):
    behaviour = genuine if proves else IMPOSTORS["wrong proof"]
    started = _start_mac(prepared := machine(behaviour, ends="opened" if proves else "refused"))
    assert started.code == 0, started.output
    assert started.opened == ([prepared.url] if proves else [])
    assert started.output.count(f"{prepared.url} 已經被另一個程式佔用，所以沒有開啟網頁") == (0 if proves else 1)
    _health(prepared.server)


@POSIX
@pytest.mark.parametrize(("status", "told"), [(429, "嘗試太多次，無法確認"), (404, "已經被另一個程式佔用")])
def test_start_sh_does_not_repeat_a_refused_proof(machine, status, told):
    prepared = machine(refusing(status), ends="refused")
    started = _start_mac(prepared)
    assert started.opened == []
    assert told in started.output
    assert ("已經被另一個程式佔用" in started.output) is (status == 404)
    assert "所以沒有開啟網頁" in started.output
    _asked_once(prepared)


@POSIX
def test_start_sh_opens_a_service_without_a_token_as_before(machine):
    prepared = machine(refusing(404), ends="opened", env={"ASR_ACCESS_TOKEN": "off"})
    started = _start_mac(prepared)
    assert started.code == 0, started.output
    assert started.opened == [prepared.url]
