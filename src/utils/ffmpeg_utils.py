import os
import sys
import subprocess
import shutil
import re
from pathlib import Path
from typing import Dict, Any, Optional
from src.core import timecode
from src.core.logger import app_logger
from src.core.constants import ROOT_DIR
from src.core.exceptions import VideoProcessingError
from src.utils.platform_utils import IS_MAC, IS_WINDOWS, ensure_executable, extra_ffmpeg_locations, no_window_flags

_FFMPEG_BIN_CACHE: Optional[str] = None
_PROBE_CACHE: Dict[tuple, Dict[str, Any]] = {}
_PROBE_MEDIA_CACHE: Dict[tuple, Dict[str, Any]] = {}
_HW_ENCODER_CACHE: Optional[Dict[str, Any]] = None


def _bundled_imageio_ffmpeg() -> Optional[str]:
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return ensure_executable(exe)
    except Exception:
        pass
    return None


from src.utils.khmer_render_check import KHMER_CHECK_TEXT, khmer_subtitle_check  # noqa: E402,F401


FFMPEG_ENV = "AIVS_FFMPEG"
CLI_NAME = "ffmpeg.exe" if IS_WINDOWS else "ffmpeg"


def bundled_ffmpeg_cli() -> Optional[str]:
    """Our own FFmpeg program in a frozen build (tools/ffmpeg, P1-1c), if this build has one."""
    if not getattr(sys, "frozen", False):
        return None
    from src.core import paths
    for base in (paths.BUNDLE_DIR, paths.BUNDLE_DIR.parent / "Frameworks"):
        exe = Path(base) / "tools" / CLI_NAME
        if exe.is_file():
            return ensure_executable(str(exe))
    return None


def get_ffmpeg_binary() -> str:
    """Finds ffmpeg. Search order:
    - AIVS_FFMPEG, when set to an existing file (tests, our own CLI build during development);
    - frozen build: our own FFmpeg program (tools/ffmpeg) when bundled;
    - frozen macOS/Linux build: the bundled imageio-ffmpeg binary (a Finder-launched .app
      has a minimal PATH, and the bundled build is the one we tested);
    - PATH, then Homebrew / common install locations;
    - project-local and common Windows paths (original Windows order, unchanged);
    - the imageio-ffmpeg binary as last resort."""
    global _FFMPEG_BIN_CACHE
    if _FFMPEG_BIN_CACHE and os.path.isfile(_FFMPEG_BIN_CACHE):
        return _FFMPEG_BIN_CACHE

    override = os.environ.get(FFMPEG_ENV)
    if override and os.path.isfile(override):
        _FFMPEG_BIN_CACHE = override
        return override

    exe = bundled_ffmpeg_cli()
    if exe:
        _FFMPEG_BIN_CACHE = exe
        return exe

    if getattr(sys, "frozen", False) and not IS_WINDOWS:
        exe = _bundled_imageio_ffmpeg()
        if exe:
            _FFMPEG_BIN_CACHE = exe
            return exe

    bin_path = shutil.which("ffmpeg")
    if bin_path:
        _FFMPEG_BIN_CACHE = bin_path
        return bin_path

    # Check both ROOT_DIR (handles PyInstaller frozen EXE) and executable parent
    search_roots = [Path(ROOT_DIR)]
    if getattr(sys, "frozen", False):
        search_roots.append(Path(sys.executable).resolve().parent)
    search_roots.append(Path(__file__).resolve().parent.parent.parent)

    candidates = list(extra_ffmpeg_locations())
    for base in search_roots:
        candidates.extend([
            base / "VoxCPM" / ".venv" / "Scripts" / "ffmpeg.exe",
            base / "assets" / "ffmpeg" / "ffmpeg.exe",
            base / "ffmpeg.exe",
        ])
    candidates.extend([
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
    ])

    for candidate in candidates:
        if candidate.is_file():
            _FFMPEG_BIN_CACHE = str(candidate)
            return _FFMPEG_BIN_CACHE

    exe = _bundled_imageio_ffmpeg()
    if exe:
        _FFMPEG_BIN_CACHE = exe
        return exe

    raise VideoProcessingError("រកមិនឃើញកម្មវិធី FFmpeg លើកុំព្យូទ័រឡើយ! សូមដំឡើង FFmpeg ជាមុនសិន។")


def detect_hardware_encoder(force_refresh: bool = False) -> Dict[str, Any]:
    """Probe and cache the fastest working H.264 encoder (NVENC / QSV / AMF, or VideoToolbox on macOS -> CPU libx264)."""
    global _HW_ENCODER_CACHE
    if _HW_ENCODER_CACHE is not None and not force_refresh:
        return _HW_ENCODER_CACHE

    ffmpeg_bin = get_ffmpeg_binary()
    flags = no_window_flags()
    if IS_MAC:
        # Apple Silicon supports constant-quality (-q:v); Intel Macs fall through to bitrate mode.
        hw_candidates = [
            ("h264_videotoolbox", "Apple VideoToolbox GPU", ["-q:v", "65"]),
            ("h264_videotoolbox", "Apple VideoToolbox GPU", ["-b:v", "8M"]),
        ]
    else:
        hw_candidates = [
            ("h264_nvenc", "NVIDIA NVENC GPU", ["-preset", "p1", "-profile:v", "high", "-g", "60", "-rc", "vbr", "-cq", "21", "-b:v", "0"]),
            ("h264_qsv", "Intel QuickSync GPU", ["-preset", "veryfast", "-global_quality", "22"]),
            ("h264_amf", "AMD AMF GPU", ["-quality", "speed", "-rc", "cqp", "-qp_i", "22", "-qp_p", "22"]),
        ]
    for codec, label, extra_args in hw_candidates:
        try:
            cmd = [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:r=10:d=0.2",
                "-frames:v", "2", "-c:v", codec, *extra_args, "-f", "null", "-"
            ]
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, timeout=6)
            if res.returncode == 0:
                _HW_ENCODER_CACHE = {"codec": codec, "label": label, "extra_args": extra_args, "is_hw": True}
                return _HW_ENCODER_CACHE
        except Exception:
            continue

    _HW_ENCODER_CACHE = {
        "codec": "libx264",
        "label": "CPU (libx264)",
        "extra_args": ["-preset", "veryfast", "-crf", "21", "-threads", "0"],
        "is_hw": False,
    }
    return _HW_ENCODER_CACHE


def probe_video(video_path: str) -> Dict[str, Any]:
    """
    Extracts video duration, audio presence, resolution, and format
    using ffmpeg -i (cached by path + mtime + size for instant repeat reads).
    """
    try:
        st = os.stat(video_path)
        cache_key = (os.path.abspath(video_path), st.st_mtime_ns, st.st_size)
        if cache_key in _PROBE_CACHE:
            return dict(_PROBE_CACHE[cache_key])
    except Exception:
        cache_key = None

    ffmpeg_bin = get_ffmpeg_binary()
    cmd = [ffmpeg_bin, "-hide_banner", "-analyzeduration", "1500000", "-probesize", "1500000", "-i", video_path]
    
    try:
        flags = no_window_flags()
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=flags
        )
        stderr_output = res.stderr

        # Check Audio Stream
        has_audio = "Audio:" in stderr_output

        # Extract Duration
        duration_sec = 0.0
        dur_match = re.search(r"Duration:\s*(\d+:\d+:\d+\.\d+)", stderr_output)
        if dur_match:
            duration_sec = timecode.us_to_s(timecode.parse_or(dur_match.group(1), 0))

        # Extract Resolution
        res_match = re.search(r"Stream.*Video:.*,\s*(\d{3,4})x(\d{3,4})", stderr_output)
        resolution = f"{res_match.group(1)}x{res_match.group(2)}" if res_match else "Unknown"

        info = {
            "has_audio": has_audio,
            "duration": duration_sec,
            "resolution": resolution,
            "raw_info": stderr_output[:500]
        }
        if cache_key is not None and duration_sec > 0:
            if len(_PROBE_CACHE) > 64:
                _PROBE_CACHE.clear()
            _PROBE_CACHE[cache_key] = dict(info)
        return info
    except Exception as e:
        app_logger.error(f"Error probing video {video_path}: {e}")
        return {
            "has_audio": False,
            "duration": 0.0,
            "resolution": "Unknown",
            "raw_info": str(e)
        }

_COMMON_FPS = {23.976: (24000, 1001), 23.98: (24000, 1001), 29.97: (30000, 1001),
               59.94: (60000, 1001), 47.95: (48000, 1001), 119.88: (120000, 1001)}


def fps_fraction(value: float) -> tuple:
    """A frame rate as [num, den]: whole rates over 1, NTSC rates over 1001."""
    from fractions import Fraction
    if value <= 0:
        return (30, 1)
    for known, frac in _COMMON_FPS.items():
        if abs(value - known) < 0.006:
            return frac
    if abs(value - round(value)) < 0.001:
        return (int(round(value)), 1)
    f = Fraction(value).limit_denominator(1001)
    return (f.numerator, f.denominator)


def _channel_count(layout: str) -> int:
    layout = layout.strip().lower()
    if layout == "mono":
        return 1
    if layout == "stereo":
        return 2
    m = re.match(r"(\d+)\s*channels", layout)
    if m:
        return int(m.group(1))
    m = re.match(r"(\d+)\.(\d+)", layout)          # 5.1, 7.1(side)
    if m:
        return int(m.group(1)) + int(m.group(2))
    return 0


VFR_TOLERANCE = 0.005    # average fps more than 0.5% off the base rate: variable frame rate


def parse_ffmpeg_info(stderr_output: str) -> Dict[str, Any]:
    """Media facts from `ffmpeg -i` output: duration_us, the first video stream (codec, w, h,
    fps as [num, den], vfr, rotation) and the first audio stream (sample_rate, channels)."""
    info: Dict[str, Any] = {"duration_us": 0, "has_video": False, "has_audio": False,
                            "codec": "", "w": 0, "h": 0, "fps": (30, 1), "vfr": False, "rotation": 0,
                            "sample_rate": 0, "channels": 0}
    m = re.search(r"Duration:\s*(\d+:\d+:\d+(?:\.\d+)?)", stderr_output)
    if m:
        info["duration_us"] = timecode.parse_or(m.group(1), 0)
    for line in stderr_output.splitlines():
        if not info["has_video"] and re.search(r"Stream #.*?: Video: ", line) and "attached pic" not in line:
            info["has_video"] = True
            info["codec"] = re.search(r"Video: (\w+)", line).group(1)
            size = re.search(r"[ ,](\d{2,5})x(\d{2,5})(?=[ ,\[]|$)", line)
            if size:
                info["w"], info["h"] = int(size.group(1)), int(size.group(2))
            avg = re.search(r"([\d.]+) fps", line)
            tbr = re.search(r"([\d.]+) tbr", line)
            # Variable frame rate (screen recordings): the average rate differs from the
            # stream's base rate. Use the base rate, which the proxy is re-timed to.
            if avg and tbr and float(tbr.group(1)) > 0 and \
                    abs(float(avg.group(1)) - float(tbr.group(1))) / float(tbr.group(1)) > VFR_TOLERANCE:
                info["vfr"] = True
                info["fps"] = fps_fraction(float(tbr.group(1)))
            elif avg or tbr:
                info["fps"] = fps_fraction(float((avg or tbr).group(1)))
        elif not info["has_audio"] and re.search(r"Stream #.*?: Audio: ", line):
            info["has_audio"] = True
            a = re.search(r"(\d+) Hz, ([^,]+)", line)
            if a:
                info["sample_rate"] = int(a.group(1))
                info["channels"] = _channel_count(a.group(2))
    rot = re.search(r"rotation of (-?[\d.]+) degrees", stderr_output)
    if rot:
        info["rotation"] = int(round(-float(rot.group(1)))) % 360
    return info


def probe_media(path: str) -> Optional[Dict[str, Any]]:
    """`parse_ffmpeg_info` for a file (cached by path + mtime + size), or None when unreadable."""
    cache_key = None
    try:
        st = os.stat(path)
        cache_key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
        if cache_key in _PROBE_MEDIA_CACHE:
            return dict(_PROBE_MEDIA_CACHE[cache_key])
    except Exception:
        cache_key = None
    try:
        res = subprocess.run(
            [get_ffmpeg_binary(), "-hide_banner", "-i", path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="ignore", creationflags=no_window_flags(), timeout=60)
    except Exception as e:
        app_logger.error(f"Error probing media {path}: {e}")
        return None
    info = parse_ffmpeg_info(res.stderr)
    if not info["has_video"] and not info["has_audio"]:
        return None
    if cache_key is not None:
        if len(_PROBE_MEDIA_CACHE) > 64:
            _PROBE_MEDIA_CACHE.clear()
        _PROBE_MEDIA_CACHE[cache_key] = dict(info)
    return info


def extract_video_thumbnail(video_path: str, output_thumb_path: str, time_offset: str = "00:00:01", max_width: int = 480) -> Optional[str]:
    """
    Extracts a frame from the video as JPEG image using ffmpeg.
    Returns the output path if successful, None otherwise.
    """
    try:
        ffmpeg_bin = get_ffmpeg_binary()
        cmd = [
            ffmpeg_bin, "-y",
            "-ss", time_offset,
            "-i", video_path,
            "-vframes", "1",
            "-vf", f"scale={max_width}:-1",
            "-q:v", "3",
            output_thumb_path
        ]
        flags = no_window_flags()
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=flags
        )
        if os.path.exists(output_thumb_path) and os.path.getsize(output_thumb_path) > 0:
            return output_thumb_path
    except Exception as e:
        app_logger.error(f"Error extracting video thumbnail: {e}")
    return None
