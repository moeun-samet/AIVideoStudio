@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AI Video Studio - Windows 11 Setup
echo ============================================================
echo   AI Video Studio - Windows 11 Environment Setup
echo ============================================================
echo.

set "PY_CMD=python"
if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
)

echo [1/4] Checking Python installation...
"%PY_CMD%" --version
if %errorlevel% neq 0 (
    echo [ERROR] Python not found! Please install Python 3.11+ from python.org and check "Add Python to PATH".
    pause
    exit /b 1
)

echo.
echo [2/4] Upgrading pip and installing dependencies from requirements.txt...
"%PY_CMD%" -m pip install --upgrade pip
REM PySide6-Addons has the Qt video player, used when libmpv is not built (packaging\thirdparty)
"%PY_CMD%" -m pip install --upgrade -r requirements.txt PySide6-Addons==6.12.1
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install some dependencies. Check your internet connection and retry.
    pause
    exit /b 1
)

echo.
echo [3/4] Verifying core modules (PySide6, Edge-TTS, Gemini, FFmpeg)...
"%PY_CMD%" -c "import PySide6, PySide6.QtWidgets, PySide6.QtMultimedia, requests, edge_tts, aiohttp, numpy, certifi, imageio_ffmpeg; from google import genai; print('ALL_CORE_MODULES_OK | PySide6:', PySide6.__version__, '| edge-tts:', edge_tts.__version__, '| aiohttp:', aiohttp.__version__)"
if %errorlevel% neq 0 (
    echo [ERROR] Core module verification failed.
    pause
    exit /b 1
)

echo.
echo [4/4] Checking bundled Khmer font and assets...
if exist "assets\fonts\KhmerOSBattambang.ttf" (
    echo [OK] Bundled Khmer font found: assets\fonts\KhmerOSBattambang.ttf
) else (
    echo [WARNING] assets\fonts\KhmerOSBattambang.ttf not found.
)

echo.
echo ============================================================
echo   SETUP COMPLETED SUCCESSFULLY!
echo   Run "run.bat" to launch AI Video Studio.
echo ============================================================
pause
