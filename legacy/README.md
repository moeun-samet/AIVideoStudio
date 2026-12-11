# Legacy build files (superseded)

Kept for reference only. The supported pipeline is in `packaging/`:

| Old | Replaced by |
|---|---|
| `build_exe.py`, `build_exe.bat`, `AIVideoStudio.spec` (onefile, hard-coded `D:/` paths) | `packaging/AIVideoStudio.spec` (onedir, cross-platform) + `packaging/build_windows.ps1` / `packaging/build_macos.sh` |
| `scripts/legacy/setup_wizard.py`, `scripts/legacy/AIVideoStudio_Setup.spec`, `scripts/legacy/install_windows11.ps1` | `packaging/windows/AIVideoStudio.iss` (Inno Setup 6) |

User data from installs made with the old wizard (`%LOCALAPPDATA%\Programs\AIVideoStudio`) is copied into
`%LOCALAPPDATA%\AIVideoStudio` on first launch of the new version (see `src/core/paths.py`).
