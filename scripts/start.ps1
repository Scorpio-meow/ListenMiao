param(
    [switch]$NoBrowser,
    [switch]$Tray
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Show-Box([string]$message, [string]$icon) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($message, "ListenMiao", "OK", $icon) | Out-Null
}

function Read-LastLines([string]$path) {
    Get-Content -LiteralPath $path -Encoding UTF8 -Tail 50 | Where-Object { $_.Trim() } | Select-Object -Last 5
}

function Show-Warning([string]$message) {
    if ($Tray) {
        Show-Box $message "Warning"
        return
    }
    Write-Warning $message
}

function Show-Note([string]$message) {
    Start-Job -ArgumentList $message -ScriptBlock {
        param($message)
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show($message, "ListenMiao", "OK", "Information") | Out-Null
    } | Out-Null
}

function Wait-BeforeClose([string]$message) {
    if ($Tray) {
        Show-Box $message "Error"
        return
    }
    Write-Host ""
    Write-Host $message -ForegroundColor Red
    Read-Host "按 Enter 關閉視窗" | Out-Null
}

trap {
    Wait-BeforeClose "啟動失敗：$_"
    exit 1
}

if (-not (Test-Path .env)) {
    throw "找不到 .env，請先執行 scripts\install.ps1"
}

uv run --no-sync python -m app.envfile .env.example .env
if ($LASTEXITCODE -ne 0) {
    Show-Warning "無法檢查 .env 是否缺少設定，照原本的 .env 繼續啟動"
}

$mode = uv run --no-sync --env-file .env python -c "import os; print(os.environ['ASR_TRAY'])"
if ($LASTEXITCODE -ne 0 -or $mode -notin @("on", "off")) {
    throw ".env 缺少 ASR_TRAY，或值不是 on、off"
}
if ($mode -eq "on" -and -not $Tray) {
    $file = "-File `"$PSCommandPath`""
    try {
        $link = Join-Path ([Environment]::GetFolderPath("Desktop")) "ListenMiao.lnk"
        if (Test-Path -LiteralPath $link) {
            $shortcut = (New-Object -ComObject Shell.Application).Namespace([IO.Path]::GetDirectoryName($link)).ParseName([IO.Path]::GetFileName($link)).GetLink
            if ($shortcut.Arguments -eq "-NoProfile -ExecutionPolicy Bypass $file") {
                $shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden $file -Tray"
                $shortcut.ShowCommand = 7
                $shortcut.Save()
            }
        }
    } catch {
    }
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", "`"$PSCommandPath`"", "-Tray")
    if ($NoBrowser) {
        $arguments += "-NoBrowser"
    }
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList $arguments
    exit 0
}

$url = uv run --no-sync --env-file .env python -c "from app.cli import load; print(load().service_url(None))"
if ($LASTEXITCODE -ne 0) {
    throw "無法從 .env 的 ASR_HOST、ASR_PORT 組出服務網址"
}
$dataDir = uv run --no-sync --env-file .env python -c "import json, os; print(json.dumps(os.environ['ASR_DATA_DIR']))"
if ($LASTEXITCODE -ne 0) {
    throw "無法從 .env 讀出 ASR_DATA_DIR"
}
$data = $dataDir | ConvertFrom-Json
$logs = Join-Path $data "logs"

function Get-RealPath([string]$path) {
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine((Get-Location).ProviderPath, $path)) -replace "(?<=[^:])\\$"
    $item = Get-Item -LiteralPath $full -Force
    while ($item.LinkType -in "Junction", "SymbolicLink") {
        $item = Get-Item -LiteralPath ([IO.Path]::Combine((Split-Path -LiteralPath $item.FullName), @($item.Target)[0])) -Force
    }
    return $item.FullName
}

function Read-Access([string]$path) {
    if ($PSVersionTable.PSEdition -eq "Core") {
        return Get-Acl -LiteralPath $path
    }
    if ([IO.Directory]::Exists($path)) {
        return [IO.Directory]::GetAccessControl($path, "Access, Owner")
    }
    return [IO.File]::GetAccessControl($path, "Access, Owner")
}

function Get-OtherAccount($acl, [int]$rights) {
    $trusted = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value, "S-1-5-18", "S-1-5-32-544", "S-1-3-0"
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object {
        $_.AccessControlType -eq "Allow" -and ([int]$_.FileSystemRights -band $rights)
    }
    $accounts = @($rules | ForEach-Object { $_.IdentityReference.Value }) + $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
    return $accounts | Where-Object { $_ -notin $trusted } | Sort-Object -Unique
}

function Find-Loose([string]$path, [int]$rights, [int]$levels) {
    $known = @{}
    $loose = New-Object Collections.Generic.List[IO.FileSystemInfo]
    $folders = @(New-Object IO.DirectoryInfo $path)
    for ($level = 1; $folders -and $level -le $levels; $level++) {
        $folders = @(foreach ($folder in $folders) {
            try {
                $items = $folder.GetFileSystemInfos()
            } catch {
                $loose.Add($folder)
                continue
            }
            foreach ($item in $items) {
                try {
                    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                        if ((Get-Item -LiteralPath $item.FullName -Force).LinkType -in "Junction", "SymbolicLink") {
                            continue
                        }
                    }
                    $acl = Read-Access $item.FullName
                    $rules = $acl.GetSecurityDescriptorSddlForm("Access, Owner")
                    if (-not $known.ContainsKey($rules)) {
                        $known[$rules] = [bool](Get-OtherAccount $acl $rights)
                    }
                    if ($known[$rules]) {
                        $loose.Add($item)
                    }
                } catch {
                    $loose.Add($item)
                }
                if ($item -is [IO.DirectoryInfo]) {
                    $item
                }
            }
        })
    }
    return $loose
}

function Set-Access($item, [string]$rules) {
    $kind = if ($item -is [IO.DirectoryInfo]) { "DirectorySecurity" } else { "FileSecurity" }
    $acl = New-Object "Security.AccessControl.$kind"
    $acl.SetSecurityDescriptorSddlForm($rules, "Access")
    if (Get-OtherAccount (Read-Access $item.FullName) 0) {
        $acl.SetOwner([Security.Principal.WindowsIdentity]::GetCurrent().User)
    }
    if ($PSVersionTable.PSEdition -eq "Core") {
        [IO.FileSystemAclExtensions]::SetAccessControl($item, $acl)
    } else {
        $item.SetAccessControl($acl)
    }
}

function Repair-Inside([string]$path, [int]$rights) {
    $loose = @(Find-Loose $path $rights ([int]::MaxValue))
    if (-not $loose) {
        return $false
    }
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $folders = @($loose | Where-Object { $_ -is [IO.DirectoryInfo] })
    [array]::Reverse($folders)
    foreach ($folder in $folders) {
        try {
            Set-Access $folder "D:P(A;OICI;FA;;;$me)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
        } catch {
        }
    }
    foreach ($item in $loose) {
        try {
            Set-Access $item "D:"
        } catch {
        }
    }
    $left = @(Find-Loose $path $rights ([int]::MaxValue))
    if ($left) {
        throw "還有 $($left.Count) 個檔案或資料夾改不了，例如 $($left[0].FullName)"
    }
    return $true
}

function Protect-Private([string]$path, [string]$inherit) {
    $owners = @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value, "S-1-5-18", "S-1-5-32-544") | Sort-Object -Unique
    $flags = if ($inherit) { "ContainerInherit, ObjectInherit" } else { "None" }
    $path = Get-RealPath $path
    $acl = Read-Access $path
    $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
    $holders = ($rules | ForEach-Object { $_.IdentityReference.Value } | Sort-Object) -join ","
    $loose = @($rules | Where-Object {
        $_.AccessControlType -ne "Allow" -or $_.FileSystemRights -ne "FullControl" -or
        $_.InheritanceFlags -ne $flags -or $_.PropagationFlags -ne "None"
    })
    $changed = -not $acl.AreAccessRulesProtected -or $loose -or $holders -ne ($owners -join ",")
    if ($changed) {
        icacls $path /reset /Q | Out-Null
        if ($LASTEXITCODE -eq 0) {
            icacls $path /inheritance:r /grant:r ($owners | ForEach-Object { "*${_}:${inherit}F" }) /Q | Out-Null
        }
        if ($LASTEXITCODE -ne 0) {
            throw "icacls 結束代碼 $LASTEXITCODE"
        }
    }
    if (Get-OtherAccount $acl 0) {
        icacls $path /setowner "*$([Security.Principal.WindowsIdentity]::GetCurrent().User.Value)" /Q | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "icacls 結束代碼 $LASTEXITCODE"
        }
        $changed = $true
    }
    if ($inherit -and (Repair-Inside $path -1)) {
        $changed = $true
    }
    return $changed
}

function Protect-Program([string]$path, [int]$levels) {
    $path = Get-RealPath $path
    $writing = [int][Security.AccessControl.FileSystemRights]"Write, Delete, DeleteSubdirectoriesAndFiles, ChangePermissions, TakeOwnership" -bor 0x50000000
    $acl = Read-Access $path
    $others = @(Get-OtherAccount $acl $writing)
    if (-not $others -and -not (Find-Loose $path $writing $levels)) {
        return $false
    }
    Write-Host "正在把 ListenMiao 資料夾改成其他帳號只能讀取，檔案很多時可能要等一分鐘左右…"
    if ($others) {
        $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        icacls $path /inheritance:d /Q | Out-Null
        if ($LASTEXITCODE -eq 0) {
            icacls $path /remove:g ($others | ForEach-Object { "*$_" }) /grant:r "*${me}:(OI)(CI)F" ($others | ForEach-Object { "*${_}:(OI)(CI)RX" }) /Q | Out-Null
        }
        if ($LASTEXITCODE -eq 0 -and (Get-OtherAccount $acl 0)) {
            icacls $path /setowner "*$me" /Q | Out-Null
        }
        if ($LASTEXITCODE -ne 0) {
            throw "icacls 結束代碼 $LASTEXITCODE"
        }
        if (Get-OtherAccount (Read-Access $path) $writing) {
            throw "其他帳號仍能修改"
        }
    }
    $null = Repair-Inside $path $writing
    return $true
}

try {
    if (Protect-Program $root 3) {
        Write-Host "已把 ListenMiao 資料夾改成只有你的帳號、SYSTEM 與 Administrators 能修改，其他帳號只能讀取"
    }
} catch {
    Show-Warning "無法把 ListenMiao 資料夾改成其他帳號只能讀取：$_"
}

New-Item -ItemType Directory -Force $data | Out-Null
$tightened = @()
foreach ($item in (".env", ""), ($data, "(OI)(CI)")) {
    try {
        if (Protect-Private $item[0] $item[1]) {
            $tightened += $item[0]
        }
    } catch {
        Show-Warning "無法把 $($item[0]) 改成只有你的帳號能存取：$_"
    }
}
if ($tightened) {
    Write-Host "已把 $($tightened -join ' 與 ') 改成只有你的帳號、SYSTEM 與 Administrators 能存取"
}

function Test-Service {
    try {
        Invoke-WebRequest "$url/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
        return $true
    } catch {
        return $false
    }
}

function Get-ServiceState {
    $state = uv run --no-sync --env-file .env python -c "from app.cli import service_state; print(service_state())"
    if ($LASTEXITCODE -ne 0) {
        throw "無法確認 $url 是不是 ListenMiao"
    }
    return $state
}

if ($Tray) {
    $instance = New-Object System.Threading.Mutex($false, "ListenMiao-$($url -replace '[^A-Za-z0-9]', '-')")
    $owned = $false
    while (-not $owned) {
        if (Test-Service) {
            $state = Get-ServiceState
            if ($state -eq "ready") {
                Start-Process $url
                exit 0
            }
            if ($state -eq "limited") {
                throw "嘗試太多次，所以沒有開啟網頁；請一分鐘後再試（可能有程式一直帶著打錯或換新之前的權杖連到 $url）"
            }
            if ($state -eq "other") {
                throw "$url 已經被另一個程式佔用，所以沒有開啟網頁；請先關掉那個程式再啟動（也可能是還沒關掉的舊版 ListenMiao，或換 ASR_ACCESS_TOKEN 之前就在執行的 ListenMiao）"
            }
        }
        try {
            $owned = $instance.WaitOne(1000)
        } catch [System.Threading.AbandonedMutexException] {
            $owned = $true
        }
    }
}

if (-not $NoBrowser) {
    Start-Job -ArgumentList $root, $url -ScriptBlock {
        param($root, $url)
        Set-Location -LiteralPath $root
        while ($true) {
            try {
                Invoke-WebRequest "$url/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
                $state = uv run --no-sync --env-file .env python -c "from app.cli import service_state; print(service_state())"
                if ($state -eq "ready") {
                    Start-Process $url
                }
                if ($state -eq "limited") {
                    $message = "嘗試太多次，無法確認 $url 是不是 ListenMiao，所以沒有開啟網頁；請一分鐘後再重新啟動 ListenMiao，不要自己開啟這個網址（可能有程式一直帶著打錯或換新之前的權杖連線，也可能是別的程式佔用了這個埠）"
                    Add-Type -AssemblyName System.Windows.Forms
                    [System.Windows.Forms.MessageBox]::Show($message, "ListenMiao", "OK", "Information") | Out-Null
                }
                if ($state -and $state -ne "none") {
                    return
                }
            } catch {
            }
            Start-Sleep -Seconds 1
        }
    } | Out-Null
}

$request = Join-Path $root ".update\request.json"
$pending = Join-Path $root ".update\packages-pending"
$undone = Join-Path $root ".update\rollback-pending"
$console = Join-Path $logs "console.log"
$service = Join-Path $logs "listenmiao.log"
$updating = Join-Path $logs "update.log"
while ($true) {
    if (Test-Path $undone) {
        Write-Host "上次的更新或還原沒有做完，先還原成更新前的檔案…"
        uv run --no-sync python -m app.update --root . rollback
        if ($LASTEXITCODE -ne 0) {
            throw "更新前的檔案沒有完全還原；請關閉正在使用 ListenMiao 資料夾裡檔案的程式後再啟動一次"
        }
    }
    if (Test-Path $pending) {
        Write-Host "安裝更新後的套件…"
        $group = uv run --no-sync python -m app.update --root . group
        if ($LASTEXITCODE -eq 0) {
            uv sync --frozen --no-default-groups --group $group
        }
        if ($LASTEXITCODE -ne 0) {
            Show-Warning "安裝新版的套件失敗，還原成更新前的檔案"
            uv run --no-sync python -m app.update --root . rollback
            if ($LASTEXITCODE -ne 0) {
                throw "安裝新版的套件失敗，也無法還原成更新前的檔案"
            }
            $group = uv run --no-sync python -m app.update --root . group
            if ($LASTEXITCODE -eq 0) {
                uv sync --frozen --no-default-groups --group $group
            }
            if ($LASTEXITCODE -ne 0) {
                throw "已還原成更新前的檔案，但裝回原本的套件失敗"
            }
        }
        Remove-Item $pending
        uv run --no-sync python -m app.envfile .env.example .env
        if ($LASTEXITCODE -ne 0) {
            Show-Warning "無法檢查 .env 是否缺少設定"
        }
        Write-Host ""
    }
    Write-Host "ListenMiao：$url（關閉這個視窗即停止服務）"
    if ($Tray) {
        New-Item -ItemType Directory -Force $logs | Out-Null
        $env:PYTHONIOENCODING = "utf-8"
        cmd /c "uv run --no-sync --env-file .env python -m app --updatable --tray > `"$console`" 2>&1"
    } else {
        uv run --no-sync --env-file .env python -m app --updatable
    }
    $code = $LASTEXITCODE
    if (-not (Test-Path $request)) {
        break
    }
    Write-Host ""
    Write-Host "下載並套用新版…"
    if ($Tray) {
        cmd /c "uv run --no-sync python -m app.update --root . apply --yes > `"$updating`" 2>&1"
        if ($LASTEXITCODE -ne 0) {
            Show-Warning "更新沒有完成，繼續用原本的版本。最後的輸出：`n`n$((Read-LastLines $updating) -join "`n")"
        }
        $notes = @(Get-Content -LiteralPath $updating -Encoding UTF8 | Where-Object { $_ -like "注意：*" })
        if ($notes) {
            Show-Note "$($notes -join "`n")`n`n完整內容在 $updating。"
        }
    } else {
        uv run --no-sync python -m app.update --root . apply --yes
        if ($LASTEXITCODE -ne 0) {
            Show-Warning "更新沒有完成，繼續用原本的版本"
        }
    }
    Write-Host ""
}
if ($code -ne 0 -and $Tray) {
    $output = $console
    $last = @(Read-LastLines $console)
    if ($last -and $last[-1] -like "*listenmiao.log*") {
        $output = $service
        $last = @(Read-LastLines $service)
    }
    Wait-BeforeClose "服務異常結束（結束代碼 $code）。最後的輸出：`n`n$($last -join "`n")`n`n完整內容在 $output，其他日誌在 $logs。"
    exit $code
}
if ($code -ne 0) {
    Wait-BeforeClose "服務異常結束（結束代碼 $code）。原因見上方訊息，或 $logs 裡的日誌。"
    exit $code
}
