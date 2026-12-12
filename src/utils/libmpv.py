"""
Loading libmpv for the editor's player (plan 5, 5.5). No Qt here.

The app uses its own LGPL libmpv (packaging/thirdparty): in a release build it sits next to
the other bundled libraries; from source it is the output of the native build script. A
system libmpv is the last resort (Linux development). python-mpv looks libmpv up by name, so
`import_mpv()` points it at the file found here.

    mpv = import_mpv()          # raises LibmpvMissing
    info = self_check()         # versions, licence and a 1 s headless playback (smoke test)
"""
import ctypes
import ctypes.util
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

ENV_DIR = "AIVS_LIBMPV_DIR"
TEST_CLIP = "av://lavfi:testsrc=d=1:r=30"

_lock = threading.Lock()
_module = None


class LibmpvMissing(RuntimeError):
    pass


def library_name() -> str:
    if sys.platform == "win32":
        return "libmpv-2.dll"
    if sys.platform == "darwin":
        return "libmpv.2.dylib"
    return "libmpv.so.2"


def candidate_dirs() -> List[Path]:
    """Where the app's own libmpv may be, in order."""
    from src.core import paths
    out: List[Path] = []
    if os.environ.get(ENV_DIR):
        out.append(Path(os.environ[ENV_DIR]))
    if paths.IS_FROZEN:
        out.append(paths.BUNDLE_DIR)
        out.append(paths.BUNDLE_DIR.parent / "Frameworks")      # macOS .app
    else:
        root = Path(__file__).resolve().parents[2]
        if sys.platform == "darwin":
            out.append(root / "build" / "thirdparty-macos" / "out" / "lib")
        elif sys.platform == "win32":
            out.append(root / "build" / "thirdparty-windows" / "out" / "bin")
    return out


def find_libmpv() -> Optional[str]:
    """The app's libmpv, or a system one, or None."""
    for d in candidate_dirs():
        f = d / library_name()
        if f.is_file():
            return str(f)
    if sys.platform.startswith("linux"):
        return ctypes.util.find_library("mpv")
    return None


def import_mpv():
    """python-mpv bound to the libmpv from find_libmpv()."""
    global _module
    with _lock:
        if _module is not None:
            return _module
        path = find_libmpv()
        if path is None:
            raise LibmpvMissing(f"{library_name()} not found (looked in: "
                                f"{', '.join(str(d) for d in candidate_dirs()) or 'nowhere'})")
        lib_dir = os.path.dirname(path)
        if sys.platform == "win32":
            os.add_dll_directory(lib_dir)               # its FFmpeg DLLs
            os.environ["PATH"] = lib_dir + os.pathsep + os.environ.get("PATH", "")
        real = ctypes.util.find_library

        def find_library(name):
            if name in ("mpv", "mpv-2.dll", "libmpv-2.dll", "mpv-1.dll"):
                return path
            return real(name)

        ctypes.util.find_library = find_library
        try:
            import mpv
        except ImportError as exc:
            raise LibmpvMissing(f"python-mpv is not installed: {exc}") from exc
        except OSError as exc:
            raise LibmpvMissing(f"{path} could not be loaded: {exc}") from exc
        finally:
            ctypes.util.find_library = real
        _module = mpv
        return mpv


def ffmpeg_licence(lib_dir: str) -> str:
    """avcodec_license() of the libavcodec next to libmpv ('' if there is none)."""
    import glob
    for pattern in ("libavcodec.*.dylib", "avcodec-*.dll", "libavcodec.so.*"):
        hits = sorted(glob.glob(os.path.join(lib_dir, pattern)))
        if hits:
            lib = ctypes.CDLL(hits[0])
            lib.avcodec_license.restype = ctypes.c_char_p
            return lib.avcodec_license().decode()
    return ""


def self_check(timeout_s: float = 15.0) -> Dict[str, Any]:
    """Load libmpv, read its versions and configuration and play TEST_CLIP headless.
    'problems' lists what failed (empty: ok)."""
    import locale
    mpv = import_mpv()
    path = find_libmpv()
    report: Dict[str, Any] = {"path": path, "problems": []}
    locale.setlocale(locale.LC_NUMERIC, "C")       # libmpv refuses other locales (Qt sets one)
    problems = report["problems"]
    player = mpv.MPV(vo="null", ao="null", config=False, terminal=False, input_default_bindings=False)
    try:
        report["mpv_version"] = player.mpv_version
        report["ffmpeg_version"] = player.ffmpeg_version
        conf = str(player._get_property("mpv-configuration") or "")
        report["gpl"] = not re.search(r"(?:^|\s)(?:-D)?gpl=false(?:\s|$)", conf)
        if report["gpl"]:
            problems.append("libmpv was built with GPL parts (mpv-configuration lacks gpl=false)")
        done = threading.Event()
        reasons = []

        @player.event_callback("end-file")
        def _ended(event):
            reasons.append(getattr(event.data, "reason", None))
            done.set()

        player.play(TEST_CLIP)
        if not done.wait(timeout_s):
            problems.append(f"playing {TEST_CLIP} did not finish in {timeout_s:.0f} s")
        else:
            report["end_reason"] = str(reasons[0])
            if reasons[0] != mpv.MpvEventEndFile.EOF:
                problems.append(f"playing {TEST_CLIP} ended with {reasons[0]}")
    finally:
        player.terminate()
    lic = ffmpeg_licence(os.path.dirname(path)) if path else ""
    report["ffmpeg_licence"] = lic
    if lic and not lic.startswith("LGPL"):
        problems.append(f"bundled FFmpeg libraries are {lic}, not LGPL")
    return report
