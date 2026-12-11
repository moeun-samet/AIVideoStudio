<#
.SYNOPSIS
    AI Video Studio - Windows 11 Standard Application Installer
.DESCRIPTION
    Installs AI Video Studio to %LOCALAPPDATA%\Programs\AIVideoStudio just like standard
    Windows 11 desktop applications:
      1. Verifies Python 3.12+ (for VoxCPM Voice Clone)
      2. Installs application files (AIVideoStudio.exe, assets, config, VoxCPM)
      3. Installs Khmer Fonts (Kantumruy Pro & Khmer OS Battambang)
      4. Repairs/configures VoxCPM Voice Clone & FFmpeg
      5. Registers app in Windows 11 Installed Apps (with Uninstaller)
      6. Creates persistent Desktop & Start Menu shortcuts (AI Video Studio.lnk)
#>
param(
    [switch]$SkipModelDownload,
    [switch]$ShortcutsOnly
)

$ErrorActionPreference = "Stop"
$SourceRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\AIVideoStudio"

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "   AI Video Studio - Windows 11 Setup" -ForegroundColor White
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "Source : $SourceRoot" -ForegroundColor DarkGray
Write-Host "Install: $InstallDir" -ForegroundColor DarkGray
Write-Host ""

function Find-PythonExe {
    param([string]$PreferredVersion = "3.12")
    $py312 = "C:\Program Files\Python312\python.exe"
    if (Test-Path $py312) { return $py312 }
    $localPy312 = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    if (Test-Path $localPy312) { return $localPy312 }
    try {
        $p = (& py "-$PreferredVersion" -c "import sys; print(sys.executable)" 2>$null)
        if ($p -and (Test-Path $p)) { return $p.Trim() }
    } catch {}
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") { return $cmd.Source }
    return $null
}

# 1. Check / Install Python 3.12
$PyExe = Find-PythonExe
if (-not $PyExe) {
    Write-Host "[1/6] Python 3.12 not found. Installing via winget..." -ForegroundColor Yellow
    winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
    $PyExe = Find-PythonExe
    if (-not $PyExe) {
        throw "Python installation failed. Please install Python 3.12 from python.org and re-run setup."
    }
}
Write-Host "[1/6] Python OK: $PyExe" -ForegroundColor Green

if (-not $ShortcutsOnly) {
    # 2. Copy Application Files to %LOCALAPPDATA%\Programs\AIVideoStudio
    Write-Host "[2/6] Installing AI Video Studio to $InstallDir..." -ForegroundColor Cyan
    if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null }

    $ExeSrc = Join-Path $SourceRoot "AIVideoStudio.exe"
    if (Test-Path $ExeSrc) {
        Copy-Item -Path $ExeSrc -Destination (Join-Path $InstallDir "AIVideoStudio.exe") -Force
    }
    foreach ($f in @("config.json", "voice_profiles.json", "run.bat", "main.py", "requirements.txt")) {
        $srcF = Join-Path $SourceRoot $f
        $dstF = Join-Path $InstallDir $f
        if ((Test-Path $srcF) -and ((-not (Test-Path $dstF)) -or ($f -in @("run.bat", "main.py", "requirements.txt")))) {
            Copy-Item -Path $srcF -Destination $dstF -Force
        }
    }
    foreach ($dirName in @("assets", "src")) {
        $sDir = Join-Path $SourceRoot $dirName
        $dDir = Join-Path $InstallDir $dirName
        if (Test-Path $sDir) {
            $null = robocopy $sDir $dDir /E /MT:8 /NFL /NDL /NJH /NJS /NC /NS /NP
        }
    }
    foreach ($emptyDir in @("output", "logs", "data")) {
        $ed = Join-Path $InstallDir $emptyDir
        if (-not (Test-Path $ed)) { New-Item -ItemType Directory -Path $ed -Force | Out-Null }
    }
    Write-Host "      Core application files installed." -ForegroundColor Green

    # 3. Install Khmer Fonts (No Admin Needed)
    Write-Host "[3/6] Installing Khmer Fonts (Kantumruy Pro & Khmer OS Battambang)..." -ForegroundColor Cyan
    $WinFontsDir = Join-Path $env:LOCALAPPDATA "Microsoft\Windows\Fonts"
    if (-not (Test-Path $WinFontsDir)) { New-Item -ItemType Directory -Path $WinFontsDir -Force | Out-Null }
    $RegPath = "HKCU:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    $FontMap = @{
        "KantumruyPro-Regular.ttf" = "Kantumruy Pro (TrueType)"
        "KhmerOSBattambang.ttf"    = "Khmer OS Battambang (TrueType)"
    }
    foreach ($file in $FontMap.Keys) {
        $srcFont = Join-Path $InstallDir "assets\fonts\$file"
        if (Test-Path $srcFont) {
            $dstFont = Join-Path $WinFontsDir $file
            Copy-Item -Path $srcFont -Destination $dstFont -Force
            Set-ItemProperty -Path $RegPath -Name $FontMap[$file] -Value $dstFont -ErrorAction SilentlyContinue
        }
    }
    Write-Host "      Khmer Fonts installed." -ForegroundColor Green

    # 4. Install & Repair VoxCPM Voice Clone + FFmpeg
    Write-Host "[4/6] Setting up VoxCPM Voice Clone & FFmpeg..." -ForegroundColor Cyan
    $SrcVox = Join-Path $SourceRoot "VoxCPM"
    $DstVox = Join-Path $InstallDir "VoxCPM"
    if (Test-Path $SrcVox) {
        $null = robocopy $SrcVox $DstVox /E /MT:8 /NFL /NDL /NJH /NJS /NC /NS /NP
    }
    $VoxVenv = Join-Path $DstVox ".venv"
    $VoxCfg = Join-Path $VoxVenv "pyvenv.cfg"
    $VoxPy = Join-Path $VoxVenv "Scripts\python.exe"
    if (Test-Path $VoxVenv) {
        $PyHome = Split-Path -Parent $PyExe
        $PyVer = (& $PyExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')").Trim()
        @"
home = $PyHome
include-system-site-packages = false
version = $PyVer
executable = $PyExe
command = $PyExe -m venv $VoxVenv
"@ | Set-Content -Path $VoxCfg -Encoding UTF8
        Write-Host "      VoxCPM environment configured -> $PyExe" -ForegroundColor Green
    }

    if ((Test-Path $VoxPy) -and (-not $SkipModelDownload)) {
        Write-Host "      Verifying VoxCPM2 model cache (openbmb/VoxCPM2)..." -ForegroundColor Gray
        & $VoxPy -c "from huggingface_hub import snapshot_download; snapshot_download('openbmb/VoxCPM2')"
    }

    # 5. Register in Windows 11 Installed Apps + Create Uninstaller
    Write-Host "[5/6] Registering AI Video Studio in Windows 11 Installed Apps..." -ForegroundColor Cyan
    $UninstBat = Join-Path $InstallDir "Uninstall.bat"
    @"
@echo off
title Uninstall AI Video Studio
echo Uninstalling AI Video Studio...
del /q "%USERPROFILE%\Desktop\AI Video Studio.lnk" 2>nul
del /q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\AI Video Studio.lnk" 2>nul
reg delete "HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\AIVideoStudio" /f 2>nul
start "" cmd /c "timeout /t 2 >nul & rmdir /s /q `"%~dp0`""
echo AI Video Studio uninstalled.
"@ | Set-Content -Path $UninstBat -Encoding ASCII

    $UninstReg = "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\AIVideoStudio"
    New-Item -Path $UninstReg -Force | Out-Null
    $IconFile = Join-Path $InstallDir "assets\icons\app.ico"
    Set-ItemProperty -Path $UninstReg -Name "DisplayName" -Value "AI Video Studio"
    Set-ItemProperty -Path $UninstReg -Name "DisplayVersion" -Value "1.0.0"
    Set-ItemProperty -Path $UninstReg -Name "Publisher" -Value "AI Video Studio"
    Set-ItemProperty -Path $UninstReg -Name "InstallLocation" -Value $InstallDir
    Set-ItemProperty -Path $UninstReg -Name "DisplayIcon" -Value $IconFile
    Set-ItemProperty -Path $UninstReg -Name "UninstallString" -Value "`"$UninstBat`""
    Set-ItemProperty -Path $UninstReg -Name "NoModify" -Value 1 -Type DWord
    Set-ItemProperty -Path $UninstReg -Name "NoRepair" -Value 1 -Type DWord
}

# 6. Create Persistent Desktop & Start Menu Shortcuts
Write-Host "[6/6] Creating Desktop & Start Menu shortcuts..." -ForegroundColor Cyan
$WshShell = New-Object -ComObject WScript.Shell
$TargetDir = if (Test-Path (Join-Path $InstallDir "AIVideoStudio.exe")) { $InstallDir } else { $SourceRoot }
$IconPath = Join-Path $TargetDir "assets\icons\app.ico"
$TargetExe = Join-Path $TargetDir "AIVideoStudio.exe"
$TargetBat = Join-Path $TargetDir "run.bat"
$LaunchTarget = if (Test-Path $TargetExe) { $TargetExe } else { $TargetBat }

$DesktopDir = [Environment]::GetFolderPath("Desktop")
if (-not $DesktopDir) { $DesktopDir = Join-Path $env:USERPROFILE "Desktop" }
$ProgramsDir = [Environment]::GetFolderPath("Programs")
if (-not $ProgramsDir) { $ProgramsDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs" }

$ShortcutLocations = @()
if (Test-Path $DesktopDir -ErrorAction SilentlyContinue) { $ShortcutLocations += (Join-Path $DesktopDir "AI Video Studio.lnk") }
if (Test-Path $ProgramsDir -ErrorAction SilentlyContinue) { $ShortcutLocations += (Join-Path $ProgramsDir "AI Video Studio.lnk") }

foreach ($lnkPath in $ShortcutLocations) {
    try {
        $sc = $WshShell.CreateShortcut($lnkPath)
        $sc.TargetPath = $LaunchTarget
        $sc.WorkingDirectory = $TargetDir
        $sc.Description = "AI Video Studio - Khmer Narration & Voice Cloning"
        if (Test-Path $IconPath) { $sc.IconLocation = "$IconPath,0" }
        $sc.Save()
        Write-Host "      Shortcut created: $lnkPath" -ForegroundColor Green
    } catch {
        Write-Host "      Skipped shortcut ($lnkPath): $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host "   AI VIDEO STUDIO INSTALLED ON WINDOWS 11!" -ForegroundColor Green
Write-Host "   Location: $TargetDir" -ForegroundColor White
Write-Host "   Desktop Shortcut: AI Video Studio.lnk" -ForegroundColor White
Write-Host "========================================================" -ForegroundColor Green
