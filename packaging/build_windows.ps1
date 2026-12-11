<#
Build dist\AIVideoStudio\AIVideoStudio.exe (PyInstaller onedir) in a clean venv and smoke-test it.

    powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1

Env:
  PYTHON       interpreter for the build venv (default: "py -3.12", else "python")
  BUILD_VENV   venv folder (default: .venv-build)
  SKIP_VENV=1  reuse BUILD_VENV as-is
#>
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root
$BuildVenv = if ($env:BUILD_VENV) { $env:BUILD_VENV } else { ".venv-build" }

function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Exe $($Arguments -join ' ')" }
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
    Invoke-Checked $VPy @("-m", "pip", "install", "--quiet", "-r", "requirements.txt", "-r", "requirements-build.txt")
}
$VPy = Join-Path $BuildVenv "Scripts\python.exe"

Write-Host "==> Unit tests"
Invoke-Checked $VPy @("-m", "pytest", "-q", "tests")

Write-Host "==> Icons"
Invoke-Checked $VPy @("packaging\make_icons.py", "--no-icns")

Write-Host "==> PyInstaller"
foreach ($d in @("build", "dist")) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
Invoke-Checked $VPy @("-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
    "--distpath", "dist", "--workpath", "build", "packaging\AIVideoStudio.spec")

$AppDir = Join-Path $Root "dist\AIVideoStudio"
$Exe = Join-Path $AppDir "AIVideoStudio.exe"
if (-not (Test-Path $Exe)) { throw "Build failed: $Exe not found" }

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
Write-Host "    ffmpeg=$($r.ffmpeg.path)"

$sizeMB = [math]::Round(((Get-ChildItem $AppDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "==> Done: $Exe (folder $sizeMB MB)"
