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
    if (Protect-Program $root ([int]::MaxValue)) {
        Write-Host "已把 ListenMiao 資料夾改成只有你的帳號、SYSTEM 與 Administrators 能修改，其他帳號只能讀取"
    }
} catch {
    Write-Warning "無法把 ListenMiao 資料夾改成其他帳號只能讀取：$_"
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "安裝 uv…"
    Invoke-RestMethod https://astral.sh/uv/0.14.0/install.ps1 | Invoke-Expression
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
try {
    if (Protect-Private ".env" "") {
        Write-Host "已把 .env 改成只有你的帳號、SYSTEM 與 Administrators 能存取"
    }
} catch {
    Write-Warning "無法把 .env 改成只有你的帳號能存取：$_"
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
