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
        "  *service_state*) echo ready ;;\n"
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


def link_folder(target: Path, link: Path) -> None:
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


PERMISSION_TOOLS = r"""
$ErrorActionPreference = "Stop"

function Get-Protect([string]$path) {
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$errors)
    if ($errors) { throw "cannot parse $path" }
    $names = "Get-RealPath", "Read-Access", "Get-OtherAccount", "Find-Loose", "Set-Access", "Repair-Inside", "Protect-Private", "Protect-Program"
    $nodes = $ast.FindAll({
        param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $names
    }, $true)
    if (@($nodes).Count -ne $names.Count) { throw "missing functions in $path" }
    ($nodes | ForEach-Object { $_.Extent.Text }) -join "`n"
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
"""

OWNER_ONLY = (
    "param([string]$Install, [string]$Start, [string]$Work)"
    + PERMISSION_TOOLS
    + r"""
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
    linkedFirst = Protect-Private "twice\" "(OI)(CI)"
    linkedAgain = Protect-Private "twice" "(OI)(CI)"
}
[ordered]@{
    same = $code -eq (Get-Protect $Install)
    calls = $calls
    owners = @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value, "S-1-5-18", "S-1-5-32-544")
    env = Read-Rules ".env"
    data = Read-Rules "data"
    child = Read-Rules "data\results\a.txt"
    elsewhere = Read-Rules $elsewhere
    real = Read-Rules "real"
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Work "result.json") -Encoding UTF8
"""
)


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_protect_private_leaves_the_env_and_the_data_folder_to_this_account_system_and_administrators(tmp_path):
    harness = tmp_path / "owner-only.ps1"
    harness.write_text(OWNER_ONLY, encoding="ascii")
    work = tmp_path / "聽喵 [v2]"
    (work / "real").mkdir(parents=True)
    link_folder(work / "real", work / "linked")
    link_folder(work / "linked", work / "twice")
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
        "linkedFirst": True,
        "linkedAgain": False,
    }
    assert result["env"]["protected"]
    assert sorted(result["env"]["rules"]) == [f"{sid} Allow FullControl None False" for sid in owners]
    for folder in ("data", "elsewhere", "real"):
        assert result[folder]["protected"]
        assert sorted(result[folder]["rules"]) == [
            f"{sid} Allow FullControl ContainerInherit, ObjectInherit False" for sid in owners
        ]
    assert not result["child"]["protected"]
    assert sorted(result["child"]["rules"]) == [f"{sid} Allow FullControl None True" for sid in owners]


READ_ONLY = (
    "param([string]$Start, [string]$Work)"
    + PERMISSION_TOOLS
    + r"""
. ([scriptblock]::Create((Get-Protect $Start)))
$acl = New-Object Security.AccessControl.DirectorySecurity
$acl.SetSecurityDescriptorSddlForm("D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)(A;;0x1301bf;;;AU)(A;OICIIO;SDGXGWGR;;;AU)(A;OICIIO;GA;;;CO)", "Access")
[IO.Directory]::SetAccessControl($Work, $acl)
Set-Location -LiteralPath $Work
$null = New-Item -ItemType Directory "program\app", "program\data", "tight", "new-files"
$null = New-Item -ItemType File "program\app\a.py", "program\.env", "program\data\a.txt"
icacls program /reset /T /Q | Out-Null
icacls tight /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-1-0:(OI)(CI)RX" "*S-1-3-0:(OI)(CI)(IO)F" /Q | Out-Null
icacls new-files /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-1-0:(OI)(CI)(IO)(GR,GW)" /Q | Out-Null
$null = Protect-Private "program\.env" ""
$null = Protect-Private "program\data" "(OI)(CI)"
$private = "program\.env", "program\data", "program\data\a.txt"
$before = $private | ForEach-Object { Read-Rules $_ }
$tight = Read-Rules "tight"
$calls = [ordered]@{
    first = Protect-Program "program" 3
    again = Protect-Program "program" 3
    tight = Protect-Program "tight" 3
    newFiles = Protect-Program "new-files" 3
}
[ordered]@{
    calls = $calls
    me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    program = Read-Rules "program"
    code = Read-Rules "program\app\a.py"
    privateBefore = @($before)
    privateAfter = @($private | ForEach-Object { Read-Rules $_ })
    tightBefore = $tight
    tightAfter = Read-Rules "tight"
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Work "result.json") -Encoding UTF8
"""
)


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_protect_program_leaves_other_accounts_read_only_and_does_not_touch_private_files(tmp_path):
    harness = tmp_path / "read-only.ps1"
    harness.write_text(READ_ONLY, encoding="ascii")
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
    assert result["calls"] == {"first": True, "again": False, "tight": False, "newFiles": True}
    assert result["program"]["protected"]
    full = {sid: "FullControl" for sid in (result["me"], "S-1-5-18", "S-1-5-32-544")}
    others = {sid: "ReadAndExecute, Synchronize" for sid in ("S-1-5-11", "S-1-5-32-545")}
    kept = [rule for rule in result["program"]["rules"] if not rule.startswith("S-1-3-0 ")]
    assert sorted(kept) == sorted(
        f"{sid} Allow {rights} ContainerInherit, ObjectInherit False" for sid, rights in (full | others).items()
    )
    assert sorted(set(result["code"]["rules"])) == sorted(
        f"{sid} Allow {rights} None True" for sid, rights in (full | others).items()
    )
    assert result["privateAfter"] == result["privateBefore"]
    assert result["tightAfter"] == result["tightBefore"]
    assert not result["tightAfter"]["rules"][0].startswith(result["me"])


NO_AUTO_INHERIT = (
    "D:(A;OICIID;FA;;;BA)(A;OICIID;FA;;;SY)(A;OICIID;0x1200a9;;;BU)(A;ID;0x1301bf;;;AU)(A;OICIIOID;SDGXGWGR;;;AU)"
)


def set_raw_access(folder: Path, sddl: str) -> None:
    import ctypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    descriptor = ctypes.c_void_p()
    assert advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None)
    assert advapi32.SetFileSecurityW(str(folder), 4, descriptor)


def run_harness(harness: Path, code: str, work: Path) -> dict:
    harness.write_text(code, encoding="ascii")
    ran = run_script(harness, dict(os.environ), "-Start", str(ROOT / "scripts" / "start.ps1"), "-Work", str(work))
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads((work / "result.json").read_text(encoding="utf-8-sig"))


INSIDE = (
    "param([string]$Start, [string]$Work)"
    + PERMISSION_TOOLS
    + r"""
. ([scriptblock]::Create((Get-Protect $Start)))
Set-Location -LiteralPath $Work
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls "program\handed" /inheritance:r /grant:r "*S-1-1-0:(OI)(CI)M" "*${me}:(OI)(CI)M" /Q | Out-Null
icacls "program\app\sub\b.py" /grant "*S-1-5-32-546:M" /Q | Out-Null
icacls "program\data\results\moved.json" /inheritance:r /grant:r "*S-1-5-32-545:R" "*${me}:F" /Q | Out-Null
icacls "outside" /grant "*S-1-5-32-546:(OI)(CI)M" /Q | Out-Null
$code = "program", "program\app", "program\app\sub", "program\app\sub\b.py", "program\handed", "program\handed\deep", "program\handed\deep\c.py"
$private = "program\data", "program\data\results", "program\data\results\moved.json"
$outside = "outside", "outside\o.txt"
$result = [ordered]@{
    owners = @($me, "S-1-5-18", "S-1-5-32-544")
    appBefore = Read-Rules "program\app"
    outsideBefore = @($outside | ForEach-Object { Read-Rules $_ })
}
$calls = [ordered]@{
    program = Protect-Program "program" 3
    programAgain = Protect-Program "program" ([int]::MaxValue)
    data = Protect-Private "program\data" "(OI)(CI)"
    dataAgain = Protect-Private "program\data" "(OI)(CI)"
}
$result.code = @($code | ForEach-Object { Read-Rules $_ })
$result.private = @($private | ForEach-Object { Read-Rules $_ })
$result.outsideAfter = @($outside | ForEach-Object { Read-Rules $_ })
icacls "program\handed\deep\deeper\d.py" /grant "*S-1-1-0:M" /Q | Out-Null
$calls.threeLevels = Protect-Program "program" 3
$calls.everyLevel = Protect-Program "program" ([int]::MaxValue)
$result.calls = $calls
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Work "result.json") -Encoding UTF8
"""
)


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_protecting_a_folder_reaches_everything_inside_even_when_windows_marks_nothing_as_inherited(tmp_path):
    work = tmp_path / "聽喵 [v2]"
    work.mkdir()
    set_raw_access(work, NO_AUTO_INHERIT)
    program = work / "program"
    for relative in ("app/sub/b.py", "handed/deep/c.py", "handed/deep/deeper/d.py", "data/results/moved.json"):
        (program / relative).parent.mkdir(parents=True, exist_ok=True)
        (program / relative).touch()
    (work / "outside").mkdir()
    (work / "outside" / "o.txt").touch()
    link_folder(work / "outside", program / "app" / "link")
    link_folder(work / "outside", program / "data" / "link")

    result = run_harness(tmp_path / "inside.ps1", INSIDE, work)

    assert [rule for rule in result["appBefore"]["rules"] if rule.startswith("S-1-5-11 ") and rule.endswith(" False")]
    assert result["calls"] == {
        "program": True,
        "programAgain": False,
        "data": True,
        "dataAgain": False,
        "threeLevels": False,
        "everyLevel": True,
    }
    for item in result["code"]:
        others = [rule for rule in item["rules"] if rule.split()[0] not in result["owners"]]
        assert others
        assert all(" Allow ReadAndExecute, Synchronize " in rule for rule in others)
    for item in result["private"]:
        assert {rule.split()[0] for rule in item["rules"]} == set(result["owners"])
    assert result["outsideAfter"] == result["outsideBefore"]


OTHER_OWNER = (
    "param([string]$Start, [string]$Work)"
    + PERMISSION_TOOLS
    + r"""
$code = Get-Protect $Start
Set-Location -LiteralPath $Work
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$all = "program", "program\app", "program\app\a.py", "data", "data\a.json", ".env"
foreach ($path in $all) { icacls $path /setowner "*$me" /Q | Out-Null }
icacls "program" /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX" /Q | Out-Null
. ([scriptblock]::Create($code))
$null = Protect-Private "data" "(OI)(CI)"
$null = Protect-Private ".env" ""
$result = [ordered]@{
    me = $me
    mine = @((Protect-Program "program" 3), (Protect-Private "data" "(OI)(CI)"), (Protect-Private ".env" ""))
}
$current = "[Security.Principal.WindowsIdentity]::GetCurrent().User"
if (-not $code.Contains($current)) { throw "missing $current" }
. ([scriptblock]::Create($code.Replace($current, "([Security.Principal.SecurityIdentifier]'S-1-5-21-1-2-3-1001')")))
$result.loose = @(Find-Loose (Join-Path $Work "program") 2 3 | ForEach-Object { $_.Name } | Sort-Object)
$result.theirs = @(foreach ($call in { Repair-Inside (Join-Path $Work "program") 2 }, { Protect-Program "program" 3 }, { Protect-Private "data" "(OI)(CI)" }, { Protect-Private ".env" "" }) {
    try { "returned $(& $call)" } catch { "threw" }
})
$result.envOwner = [IO.File]::GetAccessControl((Join-Path $Work ".env"), "Owner").GetOwner([Security.Principal.SecurityIdentifier]).Value
foreach ($path in $all) { icacls $path /setowner "*$me" /Q | Out-Null; icacls $path /reset /Q | Out-Null }
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $Work "result.json") -Encoding UTF8
"""
)


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_protecting_never_reports_success_while_another_account_owns_something_inside(tmp_path):
    work = tmp_path / "work"
    (work / "program" / "app").mkdir(parents=True)
    (work / "data").mkdir()
    for relative in ("program/app/a.py", "data/a.json", ".env"):
        (work / relative).touch()

    result = run_harness(tmp_path / "owner.ps1", OTHER_OWNER, work)

    assert result["mine"] == [False, False, False]
    assert result["loose"] == ["a.py", "app"]
    assert result["theirs"][:3] == ["threw", "threw", "threw"]
    assert result["theirs"][3] == "threw" or result["envOwner"] != result["me"]


CHECKING_UV = """import json
import subprocess
import sys
from pathlib import Path

command = " ".join(sys.argv[1:])
if command.startswith("sync"):
    listed = subprocess.run(["icacls", "."], capture_output=True, encoding="oem", errors="replace", check=True)
    Path(ACCESS_LOG).write_text(listed.stdout, encoding="utf-8")
elif "app.envfile" in command:
    Path(".env").touch()
elif "ASR_DATA_DIR" in command:
    print(json.dumps(DATA_FOLDER))
elif "ASR_TRAY" in command:
    print("off")
elif "service_url" in command:
    print("http://127.0.0.1:9")
elif "--updatable" in command:
    sys.exit(3)
"""


def loose_project(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    for script in ("install.ps1", "start.ps1"):
        shutil.copy(ROOT / "scripts" / script, project / "scripts" / script)
    subprocess.run(["icacls", str(project), "/grant", "*S-1-5-11:(OI)(CI)M", "/Q"], capture_output=True, check=True)
    stub = tmp_path / "bin" / "uv.py"
    stub.parent.mkdir()
    body = CHECKING_UV.replace("ACCESS_LOG", repr(str(tmp_path / "access.txt")))
    stub.write_text(body.replace("DATA_FOLDER", repr(str(project / "data"))), encoding="utf-8")
    (stub.parent / "uv.cmd").write_text(f'@"{sys.executable}" "{stub}" %*\n', encoding="oem")
    return project, {**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}


def run_script(script: Path, env: dict[str, str], *options: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *options],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="oem",
        errors="replace",
        timeout=120,
        check=False,
    )


def access_list(path: Path) -> str:
    return subprocess.run(
        ["icacls", str(path)], capture_output=True, encoding="oem", errors="replace", check=True
    ).stdout


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_install_ps1_makes_the_program_folder_read_only_for_others_before_installing(tmp_path):
    project, env = loose_project(tmp_path)
    assert "(M)" in access_list(project)
    installed = run_script(project / "scripts" / "install.ps1", env, "-Device", "cpu", "-NoShortcut")
    assert installed.returncode == 0, installed.stdout + installed.stderr
    seen_while_installing = (tmp_path / "access.txt").read_text(encoding="utf-8")
    assert "(OI)(CI)(RX)" in seen_while_installing
    assert "(M)" not in seen_while_installing
    assert acl_protected(project / ".env")


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_makes_the_program_folder_read_only_for_others_and_says_so_once(tmp_path):
    project, env = loose_project(tmp_path)
    (project / ".env").touch()
    first = run_script(project / "scripts" / "start.ps1", env, "-NoBrowser")
    assert first.returncode == 3, first.stdout + first.stderr
    assert "(M)" not in access_list(project)
    assert "(RX)" not in access_list(project / ".env")
    assert "(RX)" not in access_list(project / "data")
    assert first.stdout.count("Administrators") == 2
    again = run_script(project / "scripts" / "start.ps1", env, "-NoBrowser")
    assert again.returncode == 3, again.stdout + again.stderr
    assert "Administrators" not in again.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_also_closes_the_folders_inside_and_files_moved_into_the_data_folder(tmp_path):
    set_raw_access(tmp_path, NO_AUTO_INHERIT)
    project, env = loose_project(tmp_path)
    (project / ".env").touch()
    assert "(M)" in access_list(project / "scripts")
    first = run_script(project / "scripts" / "start.ps1", env, "-NoBrowser")
    assert first.returncode == 3, first.stdout + first.stderr
    assert "(M)" not in access_list(project / "scripts")

    moved = project / "data" / "moved.json"
    moved.touch()
    subprocess.run(["icacls", str(moved), "/grant", "*S-1-1-0:R", "/Q"], capture_output=True, check=True)
    again = run_script(project / "scripts" / "start.ps1", env, "-NoBrowser")
    assert again.returncode == 3, again.stdout + again.stderr
    assert again.stdout.count("Administrators") == 1
    assert "(R)" not in access_list(moved)


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows PowerShell")
def test_start_ps1_warns_and_keeps_starting_when_permissions_cannot_be_changed(tmp_path):
    project, env = loose_project(tmp_path)
    (project / ".env").touch()
    (tmp_path / "bin" / "icacls.cmd").write_text("@exit /b 5\n", encoding="oem")
    started = run_script(project / "scripts" / "start.ps1", env, "-NoBrowser")
    assert started.returncode == 3, started.stdout + started.stderr
    assert "Administrators" not in started.stdout
    assert started.stdout.count("icacls") == 3
    assert "(M)" in access_list(project)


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
    assert "只有你的帳號能讀寫" not in again.stdout + again.stderr

    env.chmod(0o644)
    data.chmod(0o755)
    write_stub(tools / "chmod", "exit 0")
    ignored = run_bash(project / "scripts" / "start.sh", tmp_path / "home", f"{tools}:/usr/bin:/bin")
    assert ignored.returncode == 3, ignored.stdout + ignored.stderr
    assert "只有你的帳號能讀寫" not in ignored.stdout
    assert f"無法把 .env 與 {data} 改成只有你的帳號能讀寫" in ignored.stderr
