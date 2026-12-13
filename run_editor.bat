@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AI Video Studio - Qt Editor (Beta)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py --editor %*
) else (
    python main.py --editor %*
)

if %errorlevel% neq 0 (
    echo.
    echo Qt Editor exited with error code: %errorlevel%
    echo Tip: Ensure PySide6-Essentials and python-mpv are installed: pip install -r requirements-qt.txt
    pause
)
