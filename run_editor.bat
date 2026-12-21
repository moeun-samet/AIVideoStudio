@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AI Video Studio - Editor

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py --editor %*
) else (
    python main.py --editor %*
)

if %errorlevel% neq 0 (
    echo.
    echo Editor exited with error code: %errorlevel%
    echo Tip: Run setup_windows11.bat if dependencies are missing.
    pause
)
