@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AI Video Studio Launcher

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py
) else (
    python main.py
)

if %errorlevel% neq 0 (
    echo.
    echo Application exited with an error code: %errorlevel%
    echo Tip: Run setup_windows11.bat if dependencies are missing.
    pause
)
