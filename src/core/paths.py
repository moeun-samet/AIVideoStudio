"""
Single source of truth for every filesystem location the app uses.

Read-only resources (icons, fonts, bundled voices) live in BUNDLE_DIR, which is
sys._MEIPASS in a PyInstaller build and the project root when run from source.
Writable state (config, voice profiles, projects, logs, cache) lives in the
per-user OS locations from platformdirs, because Program Files and a signed
macOS .app bundle are read-only:

    Windows: %LOCALAPPDATA%\\AIVideoStudio  (logs in ...\\Logs, cache in ...\\Cache)
    macOS:   ~/Library/Application Support/AIVideoStudio,
             ~/Library/Logs/AIVideoStudio, ~/Library/Caches/AIVideoStudio

Portable mode (env AIVS_PORTABLE=1, or a file named `portable.flag` in the
legacy root) keeps the old layout next to the executable / project root.
"""
import json
import logging
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import platformdirs

from src.__version__ import APP_ID, APP_NAME as APP_DISPLAY_NAME  # noqa: E402
IS_FROZEN = bool(getattr(sys, "frozen", False))
PORTABLE_FLAG_NAME = "portable.flag"


def _resolve_install_dirs():
    """Return (EXE_DIR, BUNDLE_DIR, LEGACY_ROOT_DIR) for source and frozen runs."""
    if IS_FROZEN:
        exe_dir = Path(sys.executable).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", exe_dir)).resolve()
        # Old builds were run from a folder that also contained VoxCPM/ (e.g. dist/..)
        legacy_root = exe_dir.parent if (exe_dir.parent / "VoxCPM").exists() else exe_dir
    else:
        exe_dir = Path(__file__).resolve().parent.parent.parent
        bundle_dir = exe_dir
        legacy_root = exe_dir
    return exe_dir, bundle_dir, legacy_root


EXE_DIR, BUNDLE_DIR, LEGACY_ROOT_DIR = _resolve_install_dirs()
ASSETS_DIR = BUNDLE_DIR / "assets"
BUNDLED_VOICES_DIR = ASSETS_DIR / "voices"


def _is_portable(legacy_root: Path) -> bool:
    if os.environ.get("AIVS_PORTABLE", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return (legacy_root / PORTABLE_FLAG_NAME).is_file() or (EXE_DIR / PORTABLE_FLAG_NAME).is_file()


def _default_output_dir(home: Path) -> Path:
    """User's Videos (Windows/Linux) or Movies (macOS), else Downloads/Desktop/home, + app folder."""
    first = home / ("Movies" if sys.platform == "darwin" else "Videos")
    for candidate in (first, home / "Downloads", home / "Desktop"):
        if candidate.is_dir():
            return candidate / APP_DISPLAY_NAME
    return home / APP_DISPLAY_NAME


@dataclass(frozen=True)
class Layout:
    portable: bool
    data_dir: Path
    logs_dir: Path
    cache_dir: Path
    config_file: Path
    voice_profiles_file: Path
    user_voices_dir: Path
    projects_file: Path
    default_output_dir: Path

    @property
    def projects_dir(self) -> Path:
        """v2 project folders (plan 3.5): next to the library index."""
        return self.projects_file.parent / "projects"


def build_layout(portable: bool, legacy_root: Path, home: Optional[Path] = None) -> Layout:
    """Compute all writable locations. Pure function, so tests can build layouts in temp dirs."""
    home = home or Path.home()
    cache_dir = Path(platformdirs.user_cache_dir(APP_ID, appauthor=False))
    if portable:
        return Layout(
            portable=True,
            data_dir=legacy_root,
            logs_dir=legacy_root / "logs",
            cache_dir=cache_dir,
            config_file=legacy_root / "config.json",
            voice_profiles_file=legacy_root / "voice_profiles.json",
            user_voices_dir=legacy_root / "assets" / "voices",
            projects_file=legacy_root / "data" / "projects.json",
            default_output_dir=legacy_root / "output",
        )
    data_dir = Path(platformdirs.user_data_dir(APP_ID, appauthor=False))
    return Layout(
        portable=False,
        data_dir=data_dir,
        logs_dir=Path(platformdirs.user_log_dir(APP_ID, appauthor=False)),
        cache_dir=cache_dir,
        config_file=data_dir / "config.json",
        voice_profiles_file=data_dir / "voice_profiles.json",
        user_voices_dir=data_dir / "voices",
        projects_file=data_dir / "projects.json",
        default_output_dir=_default_output_dir(home),
    )


LAYOUT = build_layout(_is_portable(LEGACY_ROOT_DIR), LEGACY_ROOT_DIR)
IS_PORTABLE = LAYOUT.portable
DATA_DIR = LAYOUT.data_dir
LOGS_DIR = LAYOUT.logs_dir
CACHE_DIR = LAYOUT.cache_dir
CONFIG_FILE = LAYOUT.config_file
VOICE_PROFILES_FILE = LAYOUT.voice_profiles_file
USER_VOICES_DIR = LAYOUT.user_voices_dir
PROJECTS_FILE = LAYOUT.projects_file
PROJECTS_DIR = LAYOUT.projects_dir
DEFAULT_OUTPUT_DIR = LAYOUT.default_output_dir
APP_LOG_FILE = LOGS_DIR / "app.log"


def resource_path(*parts: str) -> Path:
    """Path to a read-only bundled resource, e.g. resource_path("assets", "fonts", "x.ttf")."""
    return BUNDLE_DIR.joinpath(*parts)


def ensure_dirs() -> None:
    """Create the writable app directories (not the output dir; that is created on first export)."""
    for d in (DATA_DIR, LOGS_DIR, CACHE_DIR, USER_VOICES_DIR, PROJECTS_FILE.parent):
        d.mkdir(parents=True, exist_ok=True)


def _app_install_roots() -> List[Path]:
    """Folders that belong to the installed app and must never receive user output."""
    roots = [BUNDLE_DIR]
    if IS_FROZEN:
        roots.append(EXE_DIR)
        # macOS: .../AI Video Studio.app/Contents/MacOS -> the whole .app
        if EXE_DIR.name == "MacOS" and EXE_DIR.parent.name == "Contents":
            roots.append(EXE_DIR.parent.parent)
    return roots


def is_inside_app_dir(path) -> bool:
    """True if `path` is inside the program/bundle folder (read-only once installed)."""
    try:
        p = Path(path).resolve()
    except Exception:
        return False
    for root in _app_install_roots():
        try:
            if p == root.resolve() or p.is_relative_to(root.resolve()):
                return True
        except Exception:
            continue
    return False


def get_default_user_videos_dir() -> Path:
    """Initial folder for save dialogs: user's Videos/Movies, Downloads or Desktop (never the app dir)."""
    home = Path.home()
    first = home / ("Movies" if sys.platform == "darwin" else "Videos")
    for candidate in (first, home / "Downloads", home / "Desktop"):
        if candidate.is_dir():
            return candidate
    return home


# ---------------------------------------------------------------------------
# One-time migration from the old "everything next to the executable" layout
# ---------------------------------------------------------------------------

def _migrate(legacy_root: Path, layout: Layout, log: logging.Logger) -> List[str]:
    """Copy (never move) legacy files into `layout`. Idempotent: existing targets are left alone."""
    done: List[str] = []
    if layout.portable or legacy_root.resolve() == layout.data_dir.resolve():
        return done

    def _copy(src: Path, dst: Path, label: str) -> bool:
        if not src.is_file() or dst.exists():
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        done.append(f"{label}: {src} -> {dst}")
        return True

    _copy(legacy_root / "config.json", layout.config_file, "config")
    _copy(legacy_root / "data" / "projects.json", layout.projects_file, "projects")

    legacy_profiles = legacy_root / "voice_profiles.json"
    if legacy_profiles.is_file() and not layout.voice_profiles_file.exists():
        try:
            profiles = json.loads(legacy_profiles.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning(f"Migration: could not read {legacy_profiles}: {exc}")
            profiles = None
        if isinstance(profiles, list):
            legacy_voices = (legacy_root / "assets" / "voices").resolve()
            layout.user_voices_dir.mkdir(parents=True, exist_ok=True)
            for prof in profiles:
                if not isinstance(prof, dict) or not prof.get("file_path"):
                    continue
                src = Path(prof["file_path"])
                try:
                    in_legacy = src.resolve().is_relative_to(legacy_voices)
                except Exception:
                    in_legacy = False
                if not in_legacy or not src.is_file():
                    continue
                dst = layout.user_voices_dir / src.name
                if not dst.exists():
                    shutil.copy2(src, dst)
                    done.append(f"voice: {src} -> {dst}")
                prof["file_path"] = str(dst.resolve())
            layout.voice_profiles_file.parent.mkdir(parents=True, exist_ok=True)
            layout.voice_profiles_file.write_text(
                json.dumps(profiles, indent=4, ensure_ascii=False), encoding="utf-8"
            )
            done.append(f"voice profiles: {legacy_profiles} -> {layout.voice_profiles_file}")

    for line in done:
        log.info(f"Migrated legacy data - {line}")
    return done


def legacy_roots() -> List[Path]:
    """Folders that may hold pre-1.0 data, most specific first: the folder next to this
    executable / project root, then (Windows) where the old setup wizard installed the app."""
    roots = [LEGACY_ROOT_DIR]
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "AIVideoStudio")
    seen, out = set(), []
    for r in roots:
        key = os.path.normcase(str(r))
        if key not in seen and r.is_dir():
            seen.add(key)
            out.append(r)
    return out


def migrate_legacy_data(log: Optional[logging.Logger] = None) -> List[str]:
    """Run once at startup, before config/voice/project managers load. Each legacy root
    only fills in files that are still missing, so the first root with data wins."""
    log = log or logging.getLogger(APP_ID)
    done: List[str] = []
    for root in legacy_roots():
        try:
            done += _migrate(root, LAYOUT, log)
        except Exception as exc:
            log.error(f"Legacy data migration from {root} failed (app continues): {exc}")
    return done
