@echo off
title Building AI Video Studio EXE...
echo ========================================================
echo   AI Video Studio - PyInstaller Build Script
echo ========================================================
echo.

echo [1/3] Checking PyInstaller...
python -c "import PyInstaller" 2>nul
if %errorlevel% neq 0 (
    echo PyInstaller not found. Installing PyInstaller...
    pip install pyinstaller
)

echo.
echo [2/3] Building Standalone EXE...
python build_exe.py

echo.
echo ========================================================
echo [3/3] Build Process Completed.
echo ========================================================
pause
