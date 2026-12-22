<#
.SYNOPSIS
    Per-user Windows installer & uninstaller for Fire TV Cube Manager v1.7.5.
.DESCRIPTION
    Installs Fire TV Cube Manager into %LOCALAPPDATA%\Programs\Fire TV Cube Manager,
    creates Start Menu and Desktop shortcuts, registers a Windows Apps & Features
    uninstall entry, and optionally installs official Android SDK Platform Tools (adb.exe)
    if ADB is not already present on the computer.
#>
param(
    [switch]$Uninstall,
    [switch]$NoDesktopShortcut,
    [switch]$SkipAdb,
    [switch]$PurgeData
)

$ErrorActionPreference = "Stop"

$AppName = "Fire TV Cube Manager"
$AppVersion = "1.7.5"
$Publisher = "Kenneth S. (MeatHead427)"
$RepoUrl = "https://github.com/MeatHead427/Fire-TV-Cube-Manager"
$RegKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FireTVCubeManager"

$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\Fire TV Cube Manager"
$DataDir = Join-Path $env:LOCALAPPDATA "FireTVCubeManager"
$StartMenuShortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Fire TV Cube Manager.lnk"
$DesktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "Fire TV Cube Manager.lnk"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SourceRoot = Split-Path -Parent $ScriptDir

function Remove-ShortcutIfPresent([string]$Path) {
    if (Test-Path $Path) {
        Remove-Item -Path $Path -Force -ErrorAction SilentlyContinue
    }
}

function New-Shortcut([string]$ShortcutPath, [string]$TargetExe, [string]$WorkingDir, [string]$Description, [string]$IconLocation = "") {
    $Parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path $Parent)) {
        New-Item -ItemType Directory -Path $Parent -Force | Out-Null
    }
    $Shell = New-Object -ComObject WScript.Shell
    $Shortcut = $Shell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $TargetExe
    $Shortcut.WorkingDirectory = $WorkingDir
    $Shortcut.Description = $Description
    $Shortcut.IconLocation = if ($IconLocation) { $IconLocation } else { "$TargetExe,0" }
    $Shortcut.Save()
}

function Refresh-ShellIcons {
    try {
        Add-Type -Namespace FireTvShell -Name NativeMethods -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("shell32.dll")]
public static extern void SHChangeNotify(int eventId, int flags, System.IntPtr item1, System.IntPtr item2);
'@ -ErrorAction Stop
        [FireTvShell.NativeMethods]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
    } catch {
        # Best-effort icon cache refresh.
    }
}

function Find-ExistingAdb {
    $cmd = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $InstallDir "platform-tools\adb.exe"),
        (Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"),
        "C:\Tools\Android\platform-tools\adb.exe",
        "C:\platform-tools\adb.exe",
        "C:\Android\platform-tools\adb.exe"
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}

if ($Uninstall) {
    Write-Host "Uninstalling $AppName..." -ForegroundColor Cyan
    Get-Process -Name "Fire TV Cube Manager" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

    Remove-ShortcutIfPresent $StartMenuShortcut
    Remove-ShortcutIfPresent $DesktopShortcut

    if (Test-Path $RegKey) {
        Remove-Item -Path $RegKey -Recurse -Force -ErrorAction SilentlyContinue
    }

    if (Test-Path $InstallDir) {
        # If running from inside $InstallDir, schedule folder cleanup via cmd after exit.
        $currentDir = [System.IO.Path]::GetFullPath($SourceRoot).TrimEnd('\')
        $targetDir = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
        if ($currentDir -ieq $targetDir) {
            Start-Process -FilePath "cmd.exe" -ArgumentList "/c timeout /t 2 /nobreak >nul & rmdir /s /q `"$InstallDir`"" -WindowStyle Hidden
        } else {
            Remove-Item -Path $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    if ($PurgeData -and (Test-Path $DataDir)) {
        Remove-Item -Path $DataDir -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host "Removed local app data at $DataDir" -ForegroundColor Yellow
    } else {
        Write-Host "Kept your history/backups in $DataDir (pass -PurgeData to delete)." -ForegroundColor Gray
    }

    Write-Host "$AppName has been uninstalled." -ForegroundColor Green
    exit 0
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  $AppName v$AppVersion — Installer" -ForegroundColor Cyan
Write-Host "  Project Developer: $Publisher" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# Locate the executable next to Install.cmd or inside dist-1.6.0\
$ExeSource = $null
$BundledDir = $null
$Candidates = @(
    (Join-Path $SourceRoot "Fire TV Cube Manager.exe"),
    (Join-Path $SourceRoot "dist-$AppVersion\Fire TV Cube Manager\Fire TV Cube Manager.exe"),
    (Join-Path $SourceRoot "dist\Fire TV Cube Manager\Fire TV Cube Manager.exe")
)
foreach ($c in $Candidates) {
    if (Test-Path $c) {
        $ExeSource = $c
        $ParentDir = Split-Path -Parent $c
        if (Test-Path (Join-Path $ParentDir "_internal")) {
            $BundledDir = $ParentDir
        }
        break
    }
}

if (-not $ExeSource) {
    $BuildScript = Join-Path $SourceRoot "build_exe.cmd"
    if (Test-Path $BuildScript) {
        Write-Host "No prebuilt executable found. Building from source using build_exe.cmd..." -ForegroundColor Yellow
        & cmd.exe /c "`"$BuildScript`""
        $BuiltExe = Join-Path $SourceRoot "dist-$AppVersion\Fire TV Cube Manager\Fire TV Cube Manager.exe"
        if (Test-Path $BuiltExe) {
            $ExeSource = $BuiltExe
            $BundledDir = Split-Path -Parent $BuiltExe
        }
    }
}

if (-not $ExeSource) {
    Write-Error "Could not locate 'Fire TV Cube Manager.exe'. Download the Windows Installer or Portable release from $RepoUrl/releases."
    exit 1
}

Get-Process -Name "Fire TV Cube Manager" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Write-Host "Installing to: $InstallDir" -ForegroundColor White
if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}

if ($BundledDir) {
    Copy-Item -Path (Join-Path $BundledDir "*") -Destination $InstallDir -Recurse -Force
} else {
    Copy-Item -Path $ExeSource -Destination (Join-Path $InstallDir "Fire TV Cube Manager.exe") -Force
}

$InstalledExe = Join-Path $InstallDir "Fire TV Cube Manager.exe"
$InstalledIcon = Join-Path $InstallDir "app_icon.ico"
$IconCandidates = @(
    (Join-Path $SourceRoot "assets\app_icon.ico"),
    (Join-Path $SourceRoot "app_icon.ico")
)
foreach ($iconCandidate in $IconCandidates) {
    if (Test-Path $iconCandidate) {
        Copy-Item -Path $iconCandidate -Destination $InstalledIcon -Force
        break
    }
}
$ShortcutIcon = if (Test-Path $InstalledIcon) { "$InstalledIcon,0" } else { "$InstalledExe,0" }

# Copy uninstaller & docs so Apps & Features uninstall works anytime
$InstalledInstallerDir = Join-Path $InstallDir "installer"
if (-not (Test-Path $InstalledInstallerDir)) {
    New-Item -ItemType Directory -Path $InstalledInstallerDir -Force | Out-Null
}
Copy-Item -Path (Join-Path $ScriptDir "install.ps1") -Destination (Join-Path $InstalledInstallerDir "install.ps1") -Force
foreach ($docFile in @("Uninstall.cmd", "LICENSE", "README.md")) {
    $src = Join-Path $SourceRoot $docFile
    if (Test-Path $src) {
        Copy-Item -Path $src -Destination (Join-Path $InstallDir $docFile) -Force
    }
}

# Create shortcuts
New-Shortcut -ShortcutPath $StartMenuShortcut -TargetExe $InstalledExe -WorkingDir $InstallDir -Description "$AppName — Manage and safely clean your Amazon Fire TV Cube" -IconLocation $ShortcutIcon
Write-Host "Created Start Menu shortcut." -ForegroundColor Green

if (-not $NoDesktopShortcut) {
    New-Shortcut -ShortcutPath $DesktopShortcut -TargetExe $InstalledExe -WorkingDir $InstallDir -Description "$AppName — Manage and safely clean your Amazon Fire TV Cube" -IconLocation $ShortcutIcon
    Write-Host "Created Desktop shortcut." -ForegroundColor Green
}
Refresh-ShellIcons

# Register in Windows Apps & Features (per-user, no admin needed)
if (-not (Test-Path $RegKey)) {
    New-Item -Path $RegKey -Force | Out-Null
}
$UninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$InstalledInstallerDir\install.ps1`" -Uninstall"
Set-ItemProperty -Path $RegKey -Name "DisplayName" -Value $AppName
Set-ItemProperty -Path $RegKey -Name "DisplayVersion" -Value $AppVersion
Set-ItemProperty -Path $RegKey -Name "Publisher" -Value $Publisher
Set-ItemProperty -Path $RegKey -Name "URLInfoAbout" -Value $RepoUrl
Set-ItemProperty -Path $RegKey -Name "InstallLocation" -Value $InstallDir
Set-ItemProperty -Path $RegKey -Name "DisplayIcon" -Value $ShortcutIcon
Set-ItemProperty -Path $RegKey -Name "UninstallString" -Value $UninstallCmd
Set-ItemProperty -Path $RegKey -Name "NoModify" -Value 1 -Type DWord
Set-ItemProperty -Path $RegKey -Name "NoRepair" -Value 1 -Type DWord

# Check or optionally fetch official Android SDK Platform Tools (adb.exe)
$existingAdb = Find-ExistingAdb
if ($existingAdb) {
    Write-Host "Found ADB: $existingAdb" -ForegroundColor Green
} elseif (-not $SkipAdb) {
    Write-Host ""
    Write-Host "Android Debug Bridge (adb.exe) was not found on this PC." -ForegroundColor Yellow
    $reply = Read-Host "Download official Android Platform Tools from Google into '$InstallDir\platform-tools'? [Y/n]"
    if ([string]::IsNullOrWhiteSpace($reply) -or $reply.Trim().ToLower().StartsWith("y")) {
        $zipPath = Join-Path $env:TEMP "platform-tools-latest-windows.zip"
        $url = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
        Write-Host "Downloading $url..." -ForegroundColor Cyan
        try {
            Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
            Expand-Archive -Path $zipPath -DestinationPath $InstallDir -Force
            Remove-Item -Path $zipPath -Force -ErrorAction SilentlyContinue
            $newAdb = Join-Path $InstallDir "platform-tools\adb.exe"
            if (Test-Path $newAdb) {
                Write-Host "Installed ADB to $newAdb" -ForegroundColor Green
            }
        } catch {
            Write-Warning "Could not download Platform Tools automatically: $_"
            Write-Host "You can install ADB manually later and point Settings -> Android Debug Bridge to adb.exe." -ForegroundColor Yellow
        }
    }
}

Write-Host ""
Write-Host "Installation complete! Launch '$AppName' from your Start Menu or Desktop." -ForegroundColor Green
exit 0
