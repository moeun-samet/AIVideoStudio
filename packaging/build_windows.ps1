<#
Build dist\AIVideoStudio\AIVideoStudio.exe (PyInstaller onedir) in a clean venv and smoke-test it.

    powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1

Env:
  PYTHON       interpreter for the build venv (default: "py -3.12", else "python")
  BUILD_VENV   venv folder (default: .venv-build)
  SKIP_VENV=1  reuse BUILD_VENV as-is
  NO_QT=1      leave the Qt editor (PySide6 + libmpv) out
  AIVS_LIBMPV_DIR / AIVS_FFMPEG_CLI   use these native builds instead of build\thirdparty-windows

The Qt editor (beta) is bundled with our own LGPL libmpv, and export uses our own FFmpeg
program; both are built in an MSYS2 UCRT64 shell first (packaging/thirdparty/README.md):

    bash packaging/thirdparty/windows/build_libmpv.sh
    bash packaging/thirdparty/windows/build_ffmpeg_cli.sh

Without the FFmpeg program build the app falls back to the imageio-ffmpeg binary.
#>
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root
$BuildVenv = if ($env:BUILD_VENV) { $env:BUILD_VENV } else { ".venv-build" }
$Qt = $env:NO_QT -ne "1"

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Program $($Arguments -join ' ')" }
}

# ------------------------------------------------------------------ interpreter
if ($env:PYTHON) {
    $PyExe = $env:PYTHON
} else {
    $PyExe = $null
    try { $PyExe = (& py -3.12 -c "import sys; print(sys.executable)" 2>$null) } catch {}
    if (-not $PyExe) { $PyExe = (Get-Command python -ErrorAction Stop).Source }
}
Write-Host "==> Build interpreter: $PyExe ($(& $PyExe -V 2>&1))"

# ------------------------------------------------------------------ clean venv
if ($env:SKIP_VENV -ne "1") {
    Write-Host "==> Creating clean build venv: $BuildVenv"
    if (Test-Path $BuildVenv) { Remove-Item -Recurse -Force $BuildVenv }
    Invoke-Checked $PyExe @("-m", "venv", $BuildVenv)
    $VPy = Join-Path $BuildVenv "Scripts\python.exe"
    Invoke-Checked $VPy @("-m", "pip", "install", "--quiet", "--upgrade", "pip")
    $reqs = @("-r", "requirements.txt", "-r", "requirements-build.txt")
    if ($Qt) { $reqs += @("-r", "requirements-qt.txt", "pytest-qt==4.5.0") }
    Invoke-Checked $VPy (@("-m", "pip", "install", "--quiet") + $reqs)
}
$VPy = Join-Path $BuildVenv "Scripts\python.exe"

# ------------------------------------------------------------------ native (packaging/thirdparty)
if ($Qt) {
    if (-not $env:AIVS_LIBMPV_DIR) { $env:AIVS_LIBMPV_DIR = Join-Path $Root "build\thirdparty-windows\out\bin" }
    if (-not (Test-Path (Join-Path $env:AIVS_LIBMPV_DIR "libmpv-2.dll"))) {
        throw ("libmpv-2.dll not found in $env:AIVS_LIBMPV_DIR. Build it in MSYS2 UCRT64 with " +
               "'bash packaging/thirdparty/windows/build_libmpv.sh', or set NO_QT=1 to leave the Qt editor out.")
    }
    Write-Host "==> libmpv licence gate: $env:AIVS_LIBMPV_DIR"
    Invoke-Checked $VPy @("packaging\thirdparty\check_native.py", $env:AIVS_LIBMPV_DIR)
} else {
    Write-Host "==> Qt editor: left out (NO_QT=1)"
}
if (-not $env:AIVS_FFMPEG_CLI) { $env:AIVS_FFMPEG_CLI = Join-Path $Root "build\thirdparty-windows\out\tools\ffmpeg.exe" }
if (Test-Path $env:AIVS_FFMPEG_CLI) {
    Write-Host "==> FFmpeg program gate: $env:AIVS_FFMPEG_CLI"
    Invoke-Checked $VPy @("packaging\thirdparty\check_native.py", "--cli", $env:AIVS_FFMPEG_CLI)
    $env:AIVS_TEST_FFMPEG = $env:AIVS_FFMPEG_CLI
} else {
    Write-Host "==> FFmpeg program: not built, the imageio-ffmpeg binary is bundled"
    Remove-Item Env:AIVS_FFMPEG_CLI
}

Write-Host "==> Unit tests"
Invoke-Checked $VPy @("-m", "pytest", "-q", "tests")

Write-Host "==> Icons"
Invoke-Checked $VPy @("packaging\make_icons.py", "--no-icns")

Write-Host "==> uv (Voice Clone engine installer)"
Invoke-Checked $VPy @("packaging\fetch_uv.py")

# keeps build\thirdparty-windows (the native builds)
foreach ($d in @("build\pyinstaller", "build\licenses", "dist")) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
Write-Host "==> Third-party notices + licence check"
Invoke-Checked $VPy @("packaging\make_notices.py", "--check")

Write-Host "==> PyInstaller"
Invoke-Checked $VPy @("-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
    "--distpath", "dist", "--workpath", "build\pyinstaller", "packaging\AIVideoStudio.spec")

$AppDir = Join-Path $Root "dist\AIVideoStudio"
$Exe = Join-Path $AppDir "AIVideoStudio.exe"
if (-not (Test-Path $Exe)) { throw "Build failed: $Exe not found" }

# ------------------------------------------------------------------ optional code signing
# SIGNTOOL_PFX + SIGNTOOL_PASSWORD -> signtool with SHA-256 + RFC3161 timestamp
# WIN_SIGN_CMD                     -> any command; "{file}" is replaced with the path
function Invoke-Sign([string]$File) {
    if ($env:SIGNTOOL_PFX -and $env:SIGNTOOL_PASSWORD) {
        $signtool = (Get-Command signtool.exe -ErrorAction SilentlyContinue).Source
        if (-not $signtool) {
            $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
                Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
        }
        if (-not $signtool) { throw "SIGNTOOL_PFX is set but signtool.exe was not found" }
        Write-Host "    signing $File"
        Invoke-Checked $signtool @("sign", "/f", $env:SIGNTOOL_PFX, "/p", $env:SIGNTOOL_PASSWORD,
            "/fd", "SHA256", "/tr", "http://timestamp.digicert.com", "/td", "SHA256", $File)
    } elseif ($env:WIN_SIGN_CMD) {
        Write-Host "    signing $File (WIN_SIGN_CMD)"
        $cmd = $env:WIN_SIGN_CMD.Replace("{file}", "`"$File`"")
        & cmd.exe /c $cmd
        if ($LASTEXITCODE -ne 0) { throw "WIN_SIGN_CMD failed for $File" }
    }
}
$Signing = [bool](($env:SIGNTOOL_PFX -and $env:SIGNTOOL_PASSWORD) -or $env:WIN_SIGN_CMD)
if ($Signing) { Write-Host "==> Signing app executable"; Invoke-Sign $Exe }
else { Write-Host "==> Signing skipped (no SIGNTOOL_PFX/SIGNTOOL_PASSWORD or WIN_SIGN_CMD)" }

Write-Host "==> Secrets check"
$leaks = Get-ChildItem -Path dist -Recurse -File -Force |
    Where-Object { $_.Name -in @("config.json", "voice_profiles.json", "projects.json") -or $_.Name -like ".env*" }
if ($leaks) { $leaks | ForEach-Object { Write-Host "  $($_.FullName)" }; throw "User data/secrets found in dist" }

Write-Host "==> Smoke test (frozen)"
# Windowed exe has no stdout: wait for its exit code and read the JSON it writes to the logs dir.
$LogsDir = & $VPy -c "import platformdirs; print(platformdirs.user_log_dir('AIVideoStudio', appauthor=False))"
$Report = Join-Path $LogsDir "smoke_test.json"
if (Test-Path $Report) { Remove-Item -Force $Report }
$proc = Start-Process -FilePath $Exe -ArgumentList "--smoke-test" -Wait -PassThru
if (Test-Path $Report) { Copy-Item $Report "build\smoke_test.json" -Force }
if ($proc.ExitCode -ne 0) {
    if (Test-Path $Report) { Get-Content $Report }
    throw "Smoke test FAILED (exit $($proc.ExitCode))"
}
$r = Get-Content $Report -Raw | ConvertFrom-Json
Write-Host "    ok=$($r.ok) version=$($r.version) frozen=$($r.frozen) modules=$($r.modules.checked) ui_font='$($r.ui_font)' encoder=$($r.encoder.codec)"
Write-Host "    ffmpeg=$($r.ffmpeg.path) own_build=$($r.ffmpeg.own_build) khmer_pixels=$($r.ffmpeg.khmer_pixels)"
Write-Host "    qt_editor=$($r.qt_editor) libmpv=$($r.libmpv | ConvertTo-Json -Compress -Depth 4)"

$sizeMB = [math]::Round(((Get-ChildItem $AppDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "==> App folder: $AppDir ($sizeMB MB)"

# ------------------------------------------------------------------ Inno Setup installer
$Version = & $VPy -c "exec(open('src/__version__.py', encoding='utf-8').read()); print(__version__)"
$Iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $Iscc) {
    foreach ($c in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
                     "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $c) { $Iscc = $c; break }
    }
}
if (-not $Iscc) {
    Write-Host "==> Inno Setup 6 not found: installer NOT built."
    Write-Host "    Install it (https://jrsoftware.org/isdl.php or 'choco install innosetup') and re-run."
    exit 0
}
Write-Host "==> Inno Setup: $Iscc (version $Version)"
Invoke-Checked $Iscc @("/Qp", "/DAppVersion=$Version", "packaging\windows\AIVideoStudio.iss")
$Setup = Join-Path $Root "dist\AIVideoStudio-Setup-$Version-x64.exe"
if (-not (Test-Path $Setup)) { throw "Installer not produced: $Setup" }
if ($Signing) { Write-Host "==> Signing installer"; Invoke-Sign $Setup }
$setupMB = [math]::Round((Get-Item $Setup).Length / 1MB, 1)
Write-Host "==> Done: $Setup ($setupMB MB)"
