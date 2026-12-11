import os
import sys
import subprocess
import shutil
import re
from pathlib import Path
from typing import Dict, Any, Optional
from src.core.logger import app_logger
from src.core.constants import ROOT_DIR
from src.core.exceptions import VideoProcessingError

_FFMPEG_BIN_CACHE: Optional[str] = None
_PROBE_CACHE: Dict[tuple, Dict[str, Any]] = {}
_HW_ENCODER_CACHE: Optional[Dict[str, Any]] = None


def get_ffmpeg_binary() -> str:
    """Finds ffmpeg executable on system PATH, frozen EXE dir, project-local venv/assets, or common Windows paths."""
    global _FFMPEG_BIN_CACHE
    if _FFMPEG_BIN_CACHE and os.path.isfile(_FFMPEG_BIN_CACHE):
        return _FFMPEG_BIN_CACHE

    bin_path = shutil.which("ffmpeg")
    if bin_path:
        _FFMPEG_BIN_CACHE = bin_path
        return bin_path

    # Check both ROOT_DIR (handles PyInstaller frozen EXE) and executable parent
    search_roots = [Path(ROOT_DIR)]
    if getattr(sys, "frozen", False):
        search_roots.append(Path(sys.executable).resolve().parent)
    search_roots.append(Path(__file__).resolve().parent.parent.parent)

    candidates = []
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

    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            _FFMPEG_BIN_CACHE = exe
            return exe
    except Exception:
        pass

    raise VideoProcessingError("រកមិនឃើញកម្មវិធី FFmpeg លើកុំព្យូទ័រឡើយ! សូមដំឡើង FFmpeg ជាមុនសិន។")


def detect_hardware_encoder(force_refresh: bool = False) -> Dict[str, Any]:
    """Probe and cache the fastest working H.264 encoder (NVENC / QSV / AMF -> CPU libx264)."""
    global _HW_ENCODER_CACHE
    if _HW_ENCODER_CACHE is not None and not force_refresh:
        return _HW_ENCODER_CACHE

    ffmpeg_bin = get_ffmpeg_binary()
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    hw_candidates = [
        ("h264_nvenc", "NVIDIA NVENC GPU", ["-preset", "p4", "-rc", "vbr", "-cq", "21", "-b:v", "0"]),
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
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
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
        dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", stderr_output)
        if dur_match:
            h, m, s = dur_match.groups()
            duration_sec = int(h) * 3600 + int(m) * 60 + float(s)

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
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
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
