# Building and releasing AI Video Studio

This guide covers running from source, building the Windows installer and the macOS DMG, cutting a release, code signing, where the app keeps user data, and the optional Voice Clone engine.

| Artifact | Built by | Output |
|---|---|---|
| Windows installer (x64) | `packaging/build_windows.ps1` | `dist/AIVideoStudio-Setup-<version>-x64.exe` |
| macOS app + DMG (Apple Silicon; Intel optional) | `packaging/build_macos.sh` | `dist/AI Video Studio.app`, `dist/AIVideoStudio-<version>-<arch>.dmg` |

The version, bundle ID and publisher are defined once in `src/__version__.py`. Every build script and the CI workflows read them from there.

---

## 1. Run from source

You need Python **3.12**.

**macOS**
```bash
python3.12 -m venv .venv            # or: uv venv --python 3.12 .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

**Windows**
```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py        # or double-click run.bat
```

**Checks**
```bash
python -m pytest -q                 # unit tests (tests/)
python main.py --smoke-test         # headless self-check, prints a JSON report, exit 0 = ok
```

`--smoke-test` imports every module, creates the user-data folders, runs `ffmpeg -version`, checks the bundled fonts, icons and Voice Clone files, and reports the UI font and video encoder it chose. It never opens a window. Add `--smoke-out FILE` to also write the report to `FILE`.

---

## 2. Build on macOS

Requirements:
- **Xcode Command Line Tools**, for `codesign`, `iconutil` and `hdiutil`.
- **Python 3.12.** Use python.org's universal2 build for release builds. A uv or Homebrew Python works for local builds, but the script prints a warning.

```bash
bash packaging/build_macos.sh
```

What the script does:
1. Creates a clean `.venv-build`.
2. Runs the tests.
3. Generates `app.icns`.
4. Downloads and checksum-verifies the pinned `uv` (§7).
5. Runs PyInstaller (`packaging/AIVideoStudio.spec`, onedir).
6. Fails if `config.json`, `voice_profiles.json`, `projects.json` or `.env*` ended up in `dist/`.
7. Smoke-tests the frozen app.
8. Signs it, smoke-tests again, then builds the DMG.

Environment variables:

| Variable | Effect |
|---|---|
| `PYTHON=/path/to/python3.12` | Interpreter for the build environment |
| `SKIP_VENV=1` | Reuse `.venv-build` (faster rebuilds) |
| `SKIP_DMG=1` | Stop after the signed `.app` |
| `MAC_CODESIGN_IDENTITY`, `APPLE_*` | Developer ID signing and notarization (§5) |

Without `MAC_CODESIGN_IDENTITY` the app is **ad-hoc signed**. It runs on the Mac that built it. On other Macs, testers must right-click the app → **Open** the first time, or run `xattr -cr "/Applications/AI Video Studio.app"`.

## 3. Build on Windows

Requirements:
- Python 3.12 x64.
- [Inno Setup 6](https://jrsoftware.org/isdl.php) (or `choco install innosetup`).

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

The steps match the macOS build. The smoke test runs the windowed `.exe`, waits for its exit code and reads its JSON report from the logs folder. The script then compiles `packaging/windows/AIVideoStudio.iss`. Without Inno Setup it stops after building `dist\AIVideoStudio\` and prints install instructions.

What the installer does:
- Installs per user by default (`%LOCALAPPDATA%\Programs\AI Video Studio`, no admin prompt). The wizard also offers "Install for all users".
- Adds a Start Menu shortcut, an optional Desktop shortcut, and an entry under Settings → Installed apps.
- Closes a running copy of the app before upgrading.
- On uninstall, asks whether to also delete settings, API keys, voices and projects. It never touches exported videos. A silent uninstall keeps user data.

> **Never change `AppId`** in `AIVideoStudio.iss`. Windows uses it to recognise upgrades.

## 4. Release

1. Bump `__version__` in `src/__version__.py` and commit.
2. Tag and push:
   ```bash
   git tag v1.0.1 && git push origin v1.0.1
   ```
3. `.github/workflows/release.yml` then:
   - checks that the tag matches `__version__`;
   - **Windows:** builds the installer, installs it silently, smoke-tests the installed app, uninstalls it silently, and checks that the folder and the Installed apps entry are gone and user data is kept;
   - **macOS:** builds the DMG, installs from it and smoke-tests the installed app;
   - creates a GitHub Release with both installers and `SHA256SUMS.txt`.

Other triggers:
- **Manual run:** Actions → **Release** → *Run workflow*. Builds and tests without publishing. Tick *build_intel* to add an Intel Mac DMG (`macos-15-intel` runner).
- **Pull requests** that touch `src/`, `assets/`, `packaging/`, `main.py` or `requirements*.txt` run the same build and install tests, also without publishing.
- `ci.yml` runs the unit tests and the source smoke test on Windows and macOS for every PR.

## 5. Code signing (optional)

Signing is off unless these GitHub secrets exist (Settings → Secrets and variables → Actions). Unsigned builds still succeed.

| Secret | Used for |
|---|---|
| `MAC_CERT_P12_BASE64` | Developer ID Application certificate + key exported as `.p12`, then `base64 -i cert.p12` |
| `MAC_CERT_PASSWORD` | Password of that `.p12` |
| `MAC_CODESIGN_IDENTITY` | e.g. `Developer ID Application: Your Name (TEAMID)` |
| `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD` | Notarization (`APPLE_APP_PASSWORD` is an [app-specific password](https://support.apple.com/102654)) |
| `WIN_CERT_PFX_BASE64`, `WIN_CERT_PASSWORD` | Authenticode certificate (`.pfx`, base64) for `signtool` |
| `WIN_SIGN_CMD` | Alternative to the PFX: any signing command; `{file}` is replaced with the file path (e.g. Azure Trusted Signing) |

**macOS signing process:**
- Signs every binary inside the app first, then the app itself, with the hardened runtime and a timestamp.
- Uses `packaging/macos/entitlements.plist`. Only `disable-library-validation` is needed, as tested.
- Notarizes and staples the app, then signs, notarizes and staples the DMG.
- The certificate goes into a temporary keychain that is deleted after the job.
- Locally, set the same variables and run `build_macos.sh`. An App Store Connect API key works instead of an Apple ID: set `APPLE_API_KEY_PATH`, `APPLE_API_KEY_ID` and `APPLE_API_ISSUER`.

## 6. Where user data lives

Program folders are read-only once installed. Everything the app writes goes to per-user folders (`src/core/paths.py`):

| | Windows | macOS |
|---|---|---|
| Settings, API keys (`config.json`), voice profiles, user voice samples, projects | `%LOCALAPPDATA%\AIVideoStudio\` | `~/Library/Application Support/AIVideoStudio/` |
| Logs (`app.log`, `smoke_test.json`) | `%LOCALAPPDATA%\AIVideoStudio\Logs\` | `~/Library/Logs/AIVideoStudio/` |
| Cache (thumbnails, TTS cache, temp segments) | `%LOCALAPPDATA%\AIVideoStudio\Cache\` | `~/Library/Caches/AIVideoStudio/` |
| Voice Clone engine (optional) | `%LOCALAPPDATA%\AIVideoStudio\engines\voxcpm\` | `~/Library/Application Support/AIVideoStudio/engines/voxcpm/` |
| Exported videos (default, changeable in Settings) | `Videos\AI Video Studio` | `~/Movies/AI Video Studio` |

**Migration from older versions.** On first launch the app **copies**, never moves, `config.json`, `voice_profiles.json` (with the user voice files it references) and `data/projects.json` into the folders above. It looks in two places:
- the folder next to the executable or the project root;
- on Windows, the old setup wizard's install folder, `%LOCALAPPDATA%\Programs\AIVideoStudio`.

The migration only fills files that are still missing, so running it again changes nothing.

**Portable mode.** Set `AIVS_PORTABLE=1`, or put an empty `portable.flag` file next to the executable or project root. The app then keeps everything next to itself, as it did before 1.0: `config.json`, `logs/`, `output/` and so on.

**Reset the app:**
1. Quit the app.
2. Delete the data folder: `%LOCALAPPDATA%\AIVideoStudio` on Windows; `~/Library/Application Support/AIVideoStudio`, plus `~/Library/Caches/AIVideoStudio` and `~/Library/Logs/AIVideoStudio`, on macOS.
3. Start the app again. It starts with default settings and empty libraries; exported videos are not affected.

## 7. Voice Clone engine (optional add-on)

The installers do **not** include PyTorch. Users install the engine from **Settings → សំឡេង & ល្បឿន (Voice & Audio) → Voice Clone Engine**, button **ដំឡើង Voice Clone Engine** (Install) (`src/services/voxcpm_engine_installer.py`).

**Install steps:**
1. The bundled, pinned `uv` creates a private Python 3.12 in `engines/voxcpm/`. Python, the libraries and the uv cache all stay inside the app's folders.
2. uv installs only the inference dependencies in `VoxCPM/engine-requirements.txt`. On Windows and Linux it adds `--torch-backend auto`, which picks the CUDA build matching the NVIDIA driver, or the CPU build. macOS uses the standard PyPI build, which supports Apple Silicon GPUs (MPS).
3. The app copies the bundled VoxCPM source and `voxcpm_worker.py` into the engine folder.
4. It checks that the engine imports and records the device it found (`cuda`, `mps` or `cpu`).
5. It writes `engine.json` last. If an install is cancelled or fails, the folder is removed.

**Sizes:**
- About 1.4 GB on disk on Apple Silicon (measured). Expect more on Windows with CUDA.
- The VoxCPM2 model (~2.5 GB) downloads to the Hugging Face cache (`~/.cache/huggingface`) the first time Voice Clone is used.
- **លុប Engine ចេញ** (Remove) deletes only the engine folder. It keeps voices, settings and the model cache.

**Which engine runs:**
- The app uses the installed add-on first. When running from source it falls back to a developer checkout at `VoxCPM/.venv`.
- The worker picks CUDA, then Apple's GPU (MPS), then CPU. To force one, set `AIVS_VOXCPM_DEVICE` to `cpu`, `mps` or `cuda`.

**Updating the pinned uv:**
- Change `UV_VERSION` and the three SHA-256 values in `packaging/fetch_uv.py`. Take them from `https://github.com/astral-sh/uv/releases/download/<ver>/<asset>.sha256`.
- Builds fail on a checksum mismatch.

## 8. Troubleshooting

- **"Smoke test FAILED" in a build:** the build saves the report as `build/smoke_test.json`. The installed app writes its report to the logs folder (§6). Check `errors` and `modules.failed`.
- **Frozen app can't find FFmpeg:** the installed macOS app uses the FFmpeg bundled with `imageio-ffmpeg` first. Otherwise the search order is `PATH`, Homebrew and common install folders, then the bundled `imageio-ffmpeg` copy. The smoke-test report shows the path it used.
- **macOS: "app is damaged" or "can't be opened":** the build is ad-hoc signed or not notarized. See §2 and §5.
- **Old build files:** `legacy/` and `scripts/legacy/` keep the pre-1.0 onefile build and the custom setup wizard, for reference only.
