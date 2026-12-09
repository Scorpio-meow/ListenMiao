param(
    [ValidateSet("cpu", "cuda")]
    [string]$Device,
    [switch]$NoShortcut,
    [switch]$Tray
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "安裝 uv…"
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    Update-SessionPath
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw "uv 已安裝但這個視窗還找不到它，請重新開啟 PowerShell 後再執行一次"
    }
}

if (-not $Device) {
    $Device = if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) { "cuda" } else { "cpu" }
    Write-Host "偵測到的裝置：$Device（可加 -Device cpu 或 -Device cuda 指定）"
}

$group = @{ cpu = "cpu"; cuda = "cu130" }[$Device]
Write-Host "安裝套件（PyTorch $group）…"
uv sync --frozen --no-default-groups --group $group
if ($LASTEXITCODE -ne 0) {
    throw "安裝套件失敗"
}

uv run --no-sync python -m app.envfile .env.example .env
if ($LASTEXITCODE -ne 0) {
    throw "無法建立 .env，或檢查它是否缺少設定"
}

if (-not $NoShortcut) {
    $mode = uv run --no-sync --env-file .env python -c "import os; print(os.environ['ASR_TRAY'])"
    if ($LASTEXITCODE -ne 0 -or $mode -notin @("on", "off")) {
        throw ".env 缺少 ASR_TRAY，或值不是 on、off"
    }
    $useTray = $Tray.IsPresent -or $mode -eq "on"
    $desktop = [Environment]::GetFolderPath("Desktop")
    $link = Join-Path $desktop "ListenMiao.lnk"
    [IO.File]::Create($link).Close()
    $shortcut = (New-Object -ComObject Shell.Application).Namespace($desktop).ParseName([IO.Path]::GetFileName($link)).GetLink
    $shortcut.Path = (Get-Command powershell.exe).Source
    $start = "-File `"$(Join-Path $PSScriptRoot 'start.ps1')`""
    if ($useTray) {
        $shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden $start -Tray"
        $shortcut.ShowCommand = 7
    } else {
        $shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass $start"
        $shortcut.ShowCommand = 1
    }
    $shortcut.WorkingDirectory = $root
    $shortcut.SetIconLocation((Join-Path $PSScriptRoot "listenmiao.ico"), 0)
    $shortcut.Save()
    if ($useTray) {
        Write-Host "已在桌面建立捷徑「ListenMiao」：不開視窗，服務的圖示在工作列右下角的系統匣"
    } else {
        Write-Host "已在桌面建立捷徑「ListenMiao」"
    }
}

uv run --no-sync python -m app.update --root . skills
if ($LASTEXITCODE -ne 0) {
    throw "安裝 Agent Skill 失敗"
}

Write-Host "安裝完成。點桌面捷徑或執行 scripts\start.ps1 啟動；第一次啟動會下載並轉換約 9 GB 的模型。"
