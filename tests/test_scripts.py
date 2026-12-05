import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_shell_variables_right_before_non_ascii_text_are_braced():
    unbraced = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*(?=[^\x00-\x7f])")
    found = [
        f"{path.name}:{number}"
        for path in sorted((ROOT / "scripts").glob("*.sh"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if unbraced.search(line)
    ]
    assert found == []


def write_stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def run_bash(script: Path, home: Path, path: str) -> subprocess.CompletedProcess:
    env = {"HOME": str(home), "PATH": path, "LANG": "en_US.UTF-8"}
    return subprocess.run(
        ["/bin/bash", str(script)], env=env, capture_output=True, encoding="utf-8", timeout=60, check=False
    )


@pytest.mark.skipif(sys.platform == "win32", reason="需要 /bin/bash")
def test_mac_install_sets_the_built_in_font_and_a_desktop_shortcut_that_starts_the_service(tmp_path):
    root = tmp_path / "聽喵 ListenMiao"
    for name in ("install.sh", "start.sh"):
        (root / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "scripts" / name, root / "scripts" / name)
    shutil.copy(ROOT / ".env.example", root / ".env.example")
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    calls = tmp_path / "calls.log"
    tools = tmp_path / "tools"
    write_stub(tools / "uname", 'case "$1" in -s) echo Darwin ;; -m) echo arm64 ;; esac')
    write_stub(tools / "sw_vers", "echo 15.1")
    write_stub(tools / "curl", "exit 0")
    write_stub(tools / "open", f'echo "open $*" >> "{calls}"')
    uv = (
        f'echo "uv $*" >> "{calls}"\n'
        'case "$*" in\n'
        "  *service_url*) echo http://127.0.0.1:7999 ;;\n"
        '  *"-m app --updatable"*) sleep 2 ;;\n'
        "esac"
    )
    write_stub(tmp_path / "installed" / "uv", uv)

    installed = run_bash(root / "scripts" / "install.sh", home, f"{tmp_path / 'installed'}:{tools}:/usr/bin:/bin")
    assert installed.returncode == 0, installed.stderr
    example = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    font = 'ASR_SUBTITLE_FONT="PingFang TC"'
    expected = [font if line.startswith("ASR_SUBTITLE_FONT=") else line for line in example]
    assert (root / ".env").read_text(encoding="utf-8").splitlines() == expected
    shortcut = home / "Desktop" / "ListenMiao.command"
    assert os.access(shortcut, os.X_OK)

    write_stub(home / ".local" / "bin" / "uv", uv)
    started = run_bash(shortcut, home, f"{tools}:/usr/bin:/bin")
    assert started.returncode == 0, started.stderr
    log = calls.read_text(encoding="utf-8")
    assert "python -m app --updatable" in log
    assert "open http://127.0.0.1:7999" in log


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_asks_uv_for_the_data_folder_instead_of_parsing_env_itself(tmp_path):
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "start.ps1", project / "scripts" / "start.ps1")
    (project / ".env").write_text('ASR_DATA_DIR="X:/my data"\n', encoding="utf-8")
    data = tmp_path / "my data"
    stub = tmp_path / "bin" / "uv.py"
    stub.parent.mkdir()
    stub.write_text(
        "import json\n"
        "import sys\n"
        "command = ' '.join(sys.argv[1:])\n"
        "if 'ASR_DATA_DIR' in command:\n"
        f"    print(json.dumps({str(data)!r}))\n"
        "elif 'service_url' in command:\n"
        "    print('http://127.0.0.1:9')\n"
        "elif '--updatable' in command:\n"
        "    sys.exit(3)\n",
        encoding="utf-8",
    )
    (stub.parent / "uv.cmd").write_text(f'@"{sys.executable}" "{stub}" %*\n', encoding="oem")
    started = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(project / "scripts" / "start.ps1"),
            "-NoBrowser",
        ],
        env={**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="oem",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert started.returncode == 3, started.stdout + started.stderr
    assert str(data / "logs") in started.stdout.replace("\n", "")
