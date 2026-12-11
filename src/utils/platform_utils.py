"""
All OS-specific behavior in one place, so UI and service code stay free of
sys.platform checks. Windows branches reproduce the app's original behavior.
"""
import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, Set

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
# Fonts
# ---------------------------------------------------------------------------

_registered_fonts: Set[str] = set()
_win_font_handles: list = []


def _register_font_windows(font_path: Path) -> bool:
    # Same calls the app always used: in-memory load + FR_PRIVATE (0x10) file registration.
    data = font_path.read_bytes()
    num_fonts = ctypes.c_uint(0)
    handle = ctypes.windll.gdi32.AddFontMemResourceEx(data, len(data), 0, ctypes.byref(num_fonts))
    _win_font_handles.append(handle)
    ctypes.windll.gdi32.AddFontResourceExW(str(font_path.resolve()), 0x10, 0)
    return bool(handle)


def _register_font_macos(font_path: Path) -> bool:
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ct = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreText.framework/CoreText")
    cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
    ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]

    raw = os.fsencode(str(font_path.resolve()))
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
    if not url:
        return False
    try:
        kCTFontManagerScopeProcess = 1
        return bool(ct.CTFontManagerRegisterFontsForURL(url, kCTFontManagerScopeProcess, None))
    finally:
        cf.CFRelease(url)


def _register_font_linux(font_path: Path) -> bool:
    dest_dir = Path.home() / ".local" / "share" / "fonts"
    dest = dest_dir / font_path.name
    if not dest.exists():
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(font_path, dest)
    return True


def register_private_fonts(font_paths: Iterable[Path]) -> List[Path]:
    """Make bundled fonts usable by Tk for this process only. Call before the Tk root exists.
    Returns the fonts that were registered. Never raises."""
    done: List[Path] = []
    for fp in font_paths:
        fp = Path(fp)
        key = str(fp.resolve()) if fp.exists() else str(fp)
        if not fp.is_file() or key in _registered_fonts:
            continue
        try:
            if IS_WINDOWS:
                ok = _register_font_windows(fp)
            elif IS_MAC:
                ok = _register_font_macos(fp)
            else:
                ok = _register_font_linux(fp)
        except Exception:
            ok = False
        if ok:
            _registered_fonts.add(key)
            done.append(fp)
    return done


def available_font_families() -> Set[str]:
    """Font families Tk can see. Uses a short-lived hidden Tk root; empty set if Tk is unavailable."""
    try:
        import tkinter as tk
        import tkinter.font as tkfont
        root = tk.Tk()
        root.withdraw()
        try:
            return set(tkfont.families(root))
        finally:
            root.destroy()
    except Exception:
        return set()


def pick_ui_font_family(candidates: Sequence[str]) -> str:
    """First candidate that Tk can render, checked on every OS. (Windows used to request
    "Khmer OS Battambang" unconditionally, but the bundled file's family is "Battambang",
    so PCs without the Khmer OS fonts silently fell back to a non-Khmer UI font.)"""
    if not candidates:
        return "TkDefaultFont"
    families = available_font_families()
    if not families:
        return candidates[0]
    for name in candidates:
        if name in families:
            return name
    return candidates[0]


def mono_font_family() -> str:
    if IS_WINDOWS:
        return "Consolas"
    if IS_MAC:
        return "Menlo"
    return "DejaVu Sans Mono"


# ---------------------------------------------------------------------------
# Window integration
# ---------------------------------------------------------------------------

def set_window_icon(window, icons_dir: Path) -> None:
    """Windows: .ico via iconbitmap (original behavior). Others: PNG via iconphoto."""
    try:
        if IS_WINDOWS:
            ico = Path(icons_dir) / "app.ico"
            if ico.exists():
                window.iconbitmap(str(ico))
            return
        png = Path(icons_dir) / "app_logo.png"
        if png.exists():
            import tkinter as tk
            img = tk.PhotoImage(file=str(png))
            window.iconphoto(True, img)
            window._app_icon_ref = img  # keep a reference so Tk doesn't drop the image
    except Exception:
        pass


def install_quit_handler(window, on_quit: Callable[[], None]) -> None:
    """macOS: route Cmd+Q / app-menu Quit through the same close handler as the window's X."""
    if not IS_MAC:
        return
    try:
        window.createcommand("tk::mac::Quit", on_quit)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Audio preview playback (non-Windows; Windows uses winsound in ui_utils)
# ---------------------------------------------------------------------------

def audio_player_command(wav_path: str) -> Optional[List[str]]:
    """Command that plays a WAV file and exits, or None if no player exists."""
    if IS_MAC:
        if os.path.exists("/usr/bin/afplay"):
            return ["/usr/bin/afplay", wav_path]
        return None
    for name, args in (("paplay", []), ("aplay", ["-q"]), ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"])):
        exe = shutil.which(name)
        if exe:
            return [exe, *args, wav_path]
    return None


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
