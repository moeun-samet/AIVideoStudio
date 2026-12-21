"""
All OS-specific behavior in one place, so UI and service code stay free of
sys.platform checks. Windows branches reproduce the app's original behavior.
"""
import os
import subprocess
import sys
from pathlib import Path
from typing import List

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def no_window_flags() -> int:
    """creationflags for subprocess: hide the console window on Windows, 0 elsewhere."""
    return subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0


# ---------------------------------------------------------------------------
# Opening files / folders
# ---------------------------------------------------------------------------

def open_path(path) -> bool:
    """Open a file or folder with the OS default application."""
    p = str(path)
    if not p or not os.path.exists(p):
        return False
    try:
        if IS_WINDOWS:
            os.startfile(p)  # type: ignore[attr-defined]
        elif IS_MAC:
            subprocess.Popen(["/usr/bin/open", p])
        else:
            subprocess.Popen(["xdg-open", p])
        return True
    except Exception:
        return False


def reveal_in_file_manager(path) -> bool:
    """Show a file selected in Explorer/Finder (Linux: open its folder)."""
    p = str(path)
    if not p or not os.path.exists(p):
        return False
    try:
        if IS_WINDOWS:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
        elif IS_MAC:
            subprocess.Popen(["/usr/bin/open", "-R", p])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(os.path.abspath(p))])
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# FFmpeg / TLS
# ---------------------------------------------------------------------------

def ensure_executable(path: str) -> str:
    """imageio-ffmpeg binaries can lose their +x bit when bundled; restore it on POSIX."""
    if not IS_WINDOWS and path and os.path.isfile(path) and not os.access(path, os.X_OK):
        try:
            os.chmod(path, os.stat(path).st_mode | 0o755)
        except Exception:
            pass
    return path


def extra_ffmpeg_locations() -> List[Path]:
    """Well-known install locations that are not on a Finder-launched app's minimal PATH."""
    if IS_MAC:
        return [Path("/opt/homebrew/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg")]
    if IS_LINUX:
        return [Path("/usr/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg")]
    return []


def configure_tls_for_frozen() -> None:
    """Frozen builds can't find the system CA store reliably; point HTTPS libs at certifi."""
    if not getattr(sys, "frozen", False):
        return
    try:
        import certifi
        ca = certifi.where()
        os.environ.setdefault("SSL_CERT_FILE", ca)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", ca)
    except Exception:
        pass
