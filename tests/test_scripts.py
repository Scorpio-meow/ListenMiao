import json
import os
import re
import shutil
import subprocess
import sys
import time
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
def test_mac_install_creates_the_env_and_a_desktop_shortcut_that_starts_the_service(tmp_path):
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
        "  *ASR_DATA_DIR*) echo data ;;\n"
        "  *app.envfile*) touch .env ;;\n"
        '  *"-m app --updatable"*) sleep 2 ;;\n'
        "esac"
    )
    write_stub(tmp_path / "installed" / "uv", uv)

    installed = run_bash(root / "scripts" / "install.sh", home, f"{tmp_path / 'installed'}:{tools}:/usr/bin:/bin")
    assert installed.returncode == 0, installed.stderr
    assert "uv run --no-sync python -m app.envfile .env.example .env" in calls.read_text(encoding="utf-8")
    assert (root / ".env").exists()
    shortcut = home / "Desktop" / "ListenMiao.command"
    assert os.access(shortcut, os.X_OK)

    write_stub(home / ".local" / "bin" / "uv", uv)
    started = run_bash(shortcut, home, f"{tools}:/usr/bin:/bin")
    assert started.returncode == 0, started.stderr
    log = calls.read_text(encoding="utf-8")
    assert "python -m app --updatable" in log
    assert "open http://127.0.0.1:7999" in log


def acl_protected(path: Path) -> bool:
    checked = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"[IO.{'Directory' if path.is_dir() else 'File'}]::GetAccessControl('{path}', 'Access').AreAccessRulesProtected",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="oem",
        errors="replace",
        timeout=60,
        check=True,
    )
    return checked.stdout.strip() == "True"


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
        "elif 'ASR_TRAY' in command:\n"
        "    print('off')\n"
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
    assert acl_protected(project / ".env")
    assert acl_protected(data)


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_relaunches_itself_hidden_in_tray_mode_when_the_env_turns_tray_on(tmp_path):
    project = tmp_path / "聽喵 project"
    (project / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "start.ps1", project / "scripts" / "start.ps1")
    (project / ".env").write_text("", encoding="utf-8")
    calls = tmp_path / "calls.log"
    stub = tmp_path / "bin" / "uv.py"
    stub.parent.mkdir()
    stub.write_text(
        "import json\n"
        "import sys\n"
        "from pathlib import Path\n"
        "command = ' '.join(sys.argv[1:])\n"
        f"with Path({str(calls)!r}).open('a', encoding='utf-8') as log:\n"
        "    print(command, file=log)\n"
        "if 'ASR_DATA_DIR' in command:\n"
        f"    print(json.dumps({str(tmp_path / 'data')!r}))\n"
        "elif 'ASR_TRAY' in command:\n"
        "    print('on')\n"
        "elif 'service_url' in command:\n"
        "    print('http://127.0.0.1:9')\n"
        "elif '--updatable' in command and '--tray' not in command:\n"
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
    assert started.returncode == 0, started.stdout + started.stderr
    deadline = time.monotonic() + 90
    while "--tray" not in (calls.read_text(encoding="utf-8") if calls.exists() else ""):
        assert time.monotonic() < deadline, calls.read_text(encoding="utf-8") if calls.exists() else "沒有呼叫 uv"
        time.sleep(0.5)
    log = calls.read_text(encoding="utf-8")
    assert "run --no-sync --env-file .env python -m app --updatable --tray" in log
    assert log.count("--updatable") == 1


SHORTCUT_SWAP = r"""param([string]$Install, [string]$Start, [string]$Project, [string]$Other, [string]$Work)
$ErrorActionPreference = "Stop"

function Read-Ast([string]$path) {
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$errors)
    if ($errors) { throw "cannot parse $path" }
    $ast
}

function Find-Node($ast, [scriptblock]$match) {
    $node = $ast.Find($match, $true)
    if (-not $node) { throw "no match in $($ast.Extent.File)" }
    $node
}

$installAst = Read-Ast $Install
$startLine = Find-Node $installAst {
    param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$start'
}
$choice = Find-Node $installAst {
    param($n) $n -is [System.Management.Automation.Language.IfStatementAst] -and
        $n.Clauses[0].Item1.Extent.Text -eq '$useTray' -and $n.Extent.Text.Contains('$shortcut.Arguments')
}
$startAst = Read-Ast $Start
$fileLine = Find-Node $startAst {
    param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$file'
}
$swap = Find-Node $startAst {
    param($n) $n -is [System.Management.Automation.Language.IfStatementAst] -and
        $n.Clauses[0].Item1.Extent.Text -eq 'Test-Path -LiteralPath $link'
}
$desktopLine = Find-Node $installAst {
    param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$desktop'
}
$installLinkLine = Find-Node $installAst {
    param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$link'
}
$saveCall = Find-Node $installAst {
    param($n) $n -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -and $n.Extent.Text -eq '$shortcut.Save()'
}
$createCode = $installAst.Extent.Text.Substring(
    $installLinkLine.Extent.StartOffset, $saveCall.Extent.EndOffset - $installLinkLine.Extent.StartOffset)
$linkLine = Find-Node $startAst {
    param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$link'
}
$folder = '[Environment]::GetFolderPath("Desktop")'
$desktop = & ([scriptblock]::Create($desktopLine.Right.Extent.Text.Replace($folder, '$Work')))

function Get-InstallShortcut([string]$scriptsDir, [bool]$useTray) {
    . ([scriptblock]::Create($startLine.Extent.Text.Replace('$PSScriptRoot', '$scriptsDir')))
    $shortcut = [pscustomobject]@{ Arguments = $null; ShowCommand = $null }
    . ([scriptblock]::Create($choice.Extent.Text))
    $shortcut
}

function Invoke-Install([string]$desktop, [string]$root) {
    $scriptsDir = Join-Path $root "scripts"
    $useTray = $false
    $null = [IO.Directory]::CreateDirectory($desktop)
    $null = . ([scriptblock]::Create($createCode.Replace('$PSScriptRoot', '$scriptsDir')))
    $link
}

function Invoke-Swap([string]$link, [string]$startPath) {
    . ([scriptblock]::Create($fileLine.Extent.Text.Replace('$PSCommandPath', '$startPath')))
    . ([scriptblock]::Create($swap.Extent.Text))
}

function Read-Link([string]$path) {
    $folder = (New-Object -ComObject Shell.Application).Namespace([IO.Path]::GetDirectoryName($path))
    $link = $folder.ParseName([IO.Path]::GetFileName($path)).GetLink
    [pscustomobject]@{ Arguments = $link.Arguments; ShowCommand = $link.ShowCommand }
}

$here = Join-Path $Project "scripts"
$there = Join-Path $Other "scripts"
$thisLink = Invoke-Install (Join-Path $Project "Desktop") $Project
$otherLink = Invoke-Install (Join-Path $Other "Desktop") $Other
Invoke-Swap $thisLink (Join-Path $here "start.ps1")
Invoke-Swap $otherLink (Join-Path $here "start.ps1")
[ordered]@{
    tray = Get-InstallShortcut $here $true
    window = Get-InstallShortcut $here $false
    otherWindow = Get-InstallShortcut $there $false
    this = Read-Link $thisLink
    other = Read-Link $otherLink
    installLink = & ([scriptblock]::Create($installLinkLine.Right.Extent.Text))
    startLink = & ([scriptblock]::Create($linkLine.Right.Extent.Text.Replace($folder, '$Work')))
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Work "result.json") -Encoding UTF8
"""


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_swaps_the_window_shortcut_install_ps1_made_for_this_folder_to_the_tray_one(tmp_path):
    harness = tmp_path / "swap.ps1"
    harness.write_text(SHORTCUT_SWAP, encoding="ascii")
    swapped = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(harness),
            "-Install",
            str(ROOT / "scripts" / "install.ps1"),
            "-Start",
            str(ROOT / "scripts" / "start.ps1"),
            "-Project",
            str(tmp_path / "聽喵 한글 [v2]"),
            "-Other",
            str(tmp_path / "other"),
            "-Work",
            str(tmp_path),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="oem",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert swapped.returncode == 0, swapped.stdout + swapped.stderr
    result = json.loads((tmp_path / "result.json").read_text(encoding="utf-8-sig"))
    assert result["tray"] != result["window"]
    assert result["this"] == result["tray"]
    assert result["other"] == result["otherWindow"]
    assert result["installLink"] == result["startLink"]


OWNER_ONLY = r"""param([string]$Install, [string]$Start, [string]$Work)
$ErrorActionPreference = "Stop"

function Get-Protect([string]$path) {
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$errors)
    if ($errors) { throw "cannot parse $path" }
    $node = $ast.Find({
        param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq "Protect-Private"
    }, $true)
    if (-not $node) { throw "no Protect-Private in $path" }
    $node.Extent.Text
}

function Read-Rules([string]$path) {
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine((Get-Location).ProviderPath, $path))
    $acl = if ([IO.Directory]::Exists($full)) { [IO.Directory]::GetAccessControl($full, "Access") } else { [IO.File]::GetAccessControl($full, "Access") }
    [ordered]@{
        protected = $acl.AreAccessRulesProtected
        rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | ForEach-Object {
            "$($_.IdentityReference.Value) $($_.AccessControlType) $($_.FileSystemRights) $($_.InheritanceFlags) $($_.IsInherited)"
        } | Sort-Object)
    }
}

$code = Get-Protect $Start
. ([scriptblock]::Create($code))
Set-Location -LiteralPath $Work
$null = New-Item -ItemType File ".env"
$null = New-Item -ItemType Directory "data\results"
$null = New-Item -ItemType File "data\results\a.txt"
icacls .env /grant "*S-1-5-32-545:R" /Q | Out-Null
$elsewhere = (Join-Path $Work "my data").Replace("\", "/")
$null = New-Item -ItemType Directory $elsewhere
$calls = [ordered]@{
    envFirst = Protect-Private ".env" ""
    envAgain = Protect-Private ".env" ""
    dataFirst = Protect-Private "data" "(OI)(CI)"
    dataAgain = Protect-Private "data" "(OI)(CI)"
    elsewhereFirst = Protect-Private $elsewhere "(OI)(CI)"
    elsewhereAgain = Protect-Private $elsewhere "(OI)(CI)"
}
[ordered]@{
    same = $code -eq (Get-Protect $Install)
    calls = $calls
    owners = @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value, "S-1-5-18", "S-1-5-32-544")
    env = Read-Rules ".env"
    data = Read-Rules "data"
    child = Read-Rules "data\results\a.txt"
    elsewhere = Read-Rules $elsewhere
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Work "result.json") -Encoding UTF8
"""


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_protect_private_leaves_the_env_and_the_data_folder_to_this_account_system_and_administrators(tmp_path):
    harness = tmp_path / "owner-only.ps1"
    harness.write_text(OWNER_ONLY, encoding="ascii")
    work = tmp_path / "聽喵 [v2]"
    work.mkdir()
    protected = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(harness),
            "-Install",
            str(ROOT / "scripts" / "install.ps1"),
            "-Start",
            str(ROOT / "scripts" / "start.ps1"),
            "-Work",
            str(work),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="oem",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert protected.returncode == 0, protected.stdout + protected.stderr
    result = json.loads((work / "result.json").read_text(encoding="utf-8-sig"))
    owners = sorted(set(result["owners"]))
    assert result["same"]
    assert result["calls"] == {
        "envFirst": True,
        "envAgain": False,
        "dataFirst": True,
        "dataAgain": False,
        "elsewhereFirst": True,
        "elsewhereAgain": False,
    }
    assert result["env"]["protected"]
    assert sorted(result["env"]["rules"]) == [f"{sid} Allow FullControl None False" for sid in owners]
    for folder in ("data", "elsewhere"):
        assert result[folder]["protected"]
        assert sorted(result[folder]["rules"]) == [
            f"{sid} Allow FullControl ContainerInherit, ObjectInherit False" for sid in owners
        ]
    assert not result["child"]["protected"]
    assert sorted(result["child"]["rules"]) == [f"{sid} Allow FullControl None True" for sid in owners]


UPDATING_UV = """import json
import sys
from pathlib import Path

command = " ".join(sys.argv[1:])
with Path(CALLS_LOG).open("a", encoding="utf-8") as log:
    print(command, file=log)
request = Path(".update/request.json")
if command.startswith("sync"):
    pass
elif "ASR_DATA_DIR" in command:
    print(json.dumps(DATA_FOLDER) if "json" in command else DATA_FOLDER)
elif "ASR_TRAY" in command:
    print("off")
elif "service_url" in command:
    print("http://127.0.0.1:9")
elif command.endswith(" group"):
    print("cpu")
elif command.endswith(" rollback"):
    Path(".update/rollback-pending").unlink()
elif command.endswith(" apply --yes"):
    request.unlink()
elif "--updatable" in command:
    if Path(CALLS_LOG).read_text(encoding="utf-8").count("--updatable") > 1:
        sys.exit(3)
    request.write_text("{}", encoding="utf-8")
"""
UPDATE_STEPS = ("sync --frozen", "--updatable", " apply", " rollback")
INSTALL_THEN_RUN_THEN_NOTHING_NEW = [
    "sync --frozen --no-default-groups --group cpu",
    "run --no-sync --env-file .env python -m app --updatable",
    "run --no-sync python -m app.update --root . apply --yes",
    "run --no-sync --env-file .env python -m app --updatable",
]
FINISH_ROLLBACK = "run --no-sync python -m app.update --root . rollback"


def project_with_packages_pending(tmp_path: Path, script: str, undone: bool) -> tuple[Path, Path, Path]:
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / script, project / "scripts" / script)
    (project / ".env").write_text("", encoding="utf-8")
    (project / ".update").mkdir()
    (project / ".update" / "packages-pending").write_text("0.0.0", encoding="utf-8")
    if undone:
        (project / ".update" / "rollback-pending").write_text("0.0.0", encoding="utf-8")
    calls = tmp_path / "calls.log"
    stub = tmp_path / "bin" / "uv.py"
    stub.parent.mkdir()
    body = UPDATING_UV.replace("CALLS_LOG", repr(str(calls))).replace("DATA_FOLDER", repr(str(tmp_path / "data")))
    stub.write_text(body, encoding="utf-8")
    return project, stub, calls


def update_steps(calls: Path) -> list[str]:
    lines = calls.read_text(encoding="utf-8").splitlines()
    return [line for line in lines if any(step in line for step in UPDATE_STEPS)]


@pytest.mark.parametrize("undone", [False, True])
@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_finishes_a_pending_install_and_leaves_packages_alone_when_nothing_was_updated(tmp_path, undone):
    project, stub, calls = project_with_packages_pending(tmp_path, "start.ps1", undone)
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
    assert update_steps(calls) == [FINISH_ROLLBACK] * undone + INSTALL_THEN_RUN_THEN_NOTHING_NEW
    assert not list((project / ".update").iterdir())


@pytest.mark.parametrize("undone", [False, True])
@pytest.mark.skipif(sys.platform == "win32", reason="需要 /bin/bash")
def test_start_sh_finishes_a_pending_install_and_leaves_packages_alone_when_nothing_was_updated(tmp_path, undone):
    project, stub, calls = project_with_packages_pending(tmp_path, "start.sh", undone)
    tools = tmp_path / "tools"
    write_stub(tools / "uv", f'exec "{sys.executable}" "{stub}" "$@"')
    write_stub(tools / "uname", "echo Linux")
    started = run_bash(project / "scripts" / "start.sh", tmp_path / "home", f"{tools}:/usr/bin:/bin")
    assert started.returncode == 3, started.stdout + started.stderr
    assert update_steps(calls) == [FINISH_ROLLBACK] * undone + INSTALL_THEN_RUN_THEN_NOTHING_NEW
    assert not list((project / ".update").iterdir())


@pytest.mark.skipif(sys.platform == "win32", reason="需要 /bin/bash")
def test_start_sh_leaves_the_env_and_the_data_folder_to_their_owner(tmp_path):
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "start.sh", project / "scripts" / "start.sh")
    env = project / ".env"
    env.write_text("", encoding="utf-8")
    env.chmod(0o644)
    data = tmp_path / "聽喵 data"
    tools = tmp_path / "tools"
    write_stub(tools / "uname", "echo Linux")
    write_stub(tools / "uv", f'case "$*" in\n  *ASR_DATA_DIR*) echo "{data}" ;;\n  *--updatable*) exit 3 ;;\nesac')

    first = run_bash(project / "scripts" / "start.sh", tmp_path / "home", f"{tools}:/usr/bin:/bin")
    assert first.returncode == 3, first.stdout + first.stderr
    assert env.stat().st_mode & 0o777 == 0o600
    assert data.stat().st_mode & 0o777 == 0o700
    assert first.stdout.count("只有你的帳號能讀寫") == 1

    again = run_bash(project / "scripts" / "start.sh", tmp_path / "home", f"{tools}:/usr/bin:/bin")
    assert again.returncode == 3, again.stdout + again.stderr
    assert "只有你的帳號能讀寫" not in again.stdout
