"""
Test media built offline with FFmpeg's lavfi sources (no downloads, no files in git).

Each clip is described by a MediaSpec and built on first use by the session `media` fixture
(tests/conftest.py), in a per-session temp folder. Clips are small and short so the whole set
builds in a few seconds on CI. The picture is `testsrc2` (moving pattern with a frame counter),
the sound a sine tone, so a cut, a seek or a mix is visible and audible in the output.

The FFmpeg used is the imageio-ffmpeg binary (the one release builds ship), not whatever is
on PATH, so every machine builds the same media. Set AIVS_TEST_FFMPEG to use another binary.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional


@dataclass(frozen=True)
class MediaSpec:
    """One test clip. kind 'video' builds an .mp4 (optionally with audio), 'audio' a .wav."""
    kind: str
    duration_s: float
    width: int = 0
    height: int = 0
    fps: int = 30
    audio: bool = True
    audio_rate: int = 48000
    channels: int = 2
    tone_hz: int = 440
    gop: int = 30  # one keyframe per second at 30 fps, so seeks and cuts are predictable

    @property
    def suffix(self) -> str:
        return ".mp4" if self.kind == "video" else ".wav"


# The catalogue. Add clips here; give each a name that says what it is for.
SPECS: Dict[str, MediaSpec] = {
    # 3 s, 16:9, with audio: the default export / compiler fixture (T-C1)
    "clip_16x9": MediaSpec("video", 3.0, 640, 360),
    # 3 s, 9:16 source with audio (vertical recordings, 9:16 canvas)
    "clip_9x16": MediaSpec("video", 3.0, 360, 640),
    # 3 s, 16:9, no audio track (QA scenario 4)
    "clip_no_audio": MediaSpec("video", 3.0, 640, 360, audio=False),
    # 12 s, 16:9, with audio: long enough for several segments, splits and ripple deletes
    "clip_long": MediaSpec("video", 12.0, 640, 360, tone_hz=330),
    # 1 s at the size of the user's real screen recordings (proxy and probe tests)
    "clip_hires": MediaSpec("video", 1.0, 3456, 2164, fps=30, audio=False),
    # 1.5 s mono 24 kHz "voice" take, the rate Edge TTS returns
    "take_24k_mono": MediaSpec("audio", 1.5, audio_rate=24000, channels=1, tone_hz=220),
    # 2 s stereo 48 kHz take, the rate the new TTS engine writes (P0-7)
    "take_48k_stereo": MediaSpec("audio", 2.0, audio_rate=48000, channels=2, tone_hz=660),
}


def ffmpeg_binary() -> str:
    override = os.environ.get("AIVS_TEST_FFMPEG")
    if override:
        return override
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def mp3_tone(out: Path, hz: int = 440, duration_s: float = 0.6, bitrate: str = "96k") -> Path:
    """An MP3 sine tone, standing in for what Edge TTS downloads. The app only decodes MP3, so
    this is built with the imageio-ffmpeg binary (it has an MP3 encoder) even when
    AIVS_TEST_FFMPEG points at our own FFmpeg program, which has none on macOS."""
    import imageio_ffmpeg
    res = _run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={duration_s:g}", "-b:a", bitrate, str(out)])
    if res.returncode != 0:
        raise RuntimeError(f"could not build {out}: {res.stderr.strip()[-300:]}")
    return Path(out)


def _run(argv: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=120)


_ENCODERS: Dict[str, set] = {}


def available_encoders(ffmpeg: str) -> set:
    if ffmpeg not in _ENCODERS:
        out = _run([ffmpeg, "-hide_banner", "-encoders"]).stdout
        _ENCODERS[ffmpeg] = {m.group(1) for m in re.finditer(r"^\s*[VAS][\w.]{5}\s+(\S+)", out, re.M)}
    return _ENCODERS[ffmpeg]


def build_argv(spec: MediaSpec, out: Path, ffmpeg: str, encoders: Optional[set] = None) -> List[str]:
    """The ffmpeg command line for one clip (pure, so tests can check it without running it)."""
    encoders = available_encoders(ffmpeg) if encoders is None else encoders
    dur = f"{spec.duration_s:g}"
    tone = f"sine=frequency={spec.tone_hz}:sample_rate={spec.audio_rate}:duration={dur}"
    argv = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    if spec.kind == "audio":
        layout = "mono" if spec.channels == 1 else "stereo"
        return argv + [
            "-f", "lavfi", "-i", tone,
            "-af", f"aformat=channel_layouts={layout},volume=0.5",
            "-ac", str(spec.channels), "-ar", str(spec.audio_rate),
            "-c:a", "pcm_s16le", "-map_metadata", "-1", "-fflags", "+bitexact", str(out),
        ]

    argv += ["-f", "lavfi", "-i", f"testsrc2=size={spec.width}x{spec.height}:rate={spec.fps}:duration={dur}"]
    if spec.audio:
        argv += ["-f", "lavfi", "-i", tone]
    if "libx264" in encoders:
        vcodec = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                  "-x264-params", f"keyint={spec.gop}:min-keyint={spec.gop}:scenecut=0"]
    else:  # an FFmpeg build without x264: MPEG-4 Part 2 still gives a seekable .mp4
        vcodec = ["-c:v", "mpeg4", "-q:v", "5", "-pix_fmt", "yuv420p", "-g", str(spec.gop)]
    argv += ["-map", "0:v"] + vcodec
    if spec.audio:
        argv += ["-map", "1:a", "-c:a", "aac", "-b:a", "96k", "-ac", str(spec.channels),
                 "-ar", str(spec.audio_rate)]
    return argv + ["-t", dur, "-movflags", "+faststart", "-map_metadata", "-1", str(out)]


def build(spec: MediaSpec, out: Path, ffmpeg: Optional[str] = None) -> Path:
    ffmpeg = ffmpeg or ffmpeg_binary()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part" + out.suffix)
    res = _run(build_argv(spec, tmp, ffmpeg))
    if res.returncode != 0 or not tmp.is_file():
        raise RuntimeError(f"building test media {out.name} failed ({res.returncode}): {res.stderr[-800:]}")
    os.replace(tmp, out)
    return out


class MediaLibrary:
    """Builds clips on first request and keeps them for the rest of the session."""

    def __init__(self, folder: Path, ffmpeg: Optional[str] = None):
        self.folder = Path(folder)
        self.ffmpeg = ffmpeg or ffmpeg_binary()
        self._built: Dict[str, Path] = {}

    def path(self, name: str) -> Path:
        if name not in SPECS:
            raise KeyError(f"unknown test media {name!r}; add it to tests/media.py SPECS")
        if name not in self._built:
            spec = SPECS[name]
            self._built[name] = build(spec, self.folder / f"{name}{spec.suffix}", self.ffmpeg)
        return self._built[name]

    __getitem__ = path

    def spec(self, name: str) -> MediaSpec:
        return SPECS[name]


# ------------------------------------------------------------------ probing (for assertions)
@dataclass(frozen=True)
class Probe:
    duration_s: float
    width: int
    height: int
    fps: float
    video_codec: str
    has_video: bool
    has_audio: bool
    audio_rate: int
    channels: int


def probe(path: Path, ffmpeg: Optional[str] = None) -> Probe:
    """What `ffmpeg -i` reports about a file. Test-only: the app's own probe lives in ffmpeg_utils."""
    err = _run([ffmpeg or ffmpeg_binary(), "-hide_banner", "-i", str(path)]).stderr
    dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    duration = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else 0.0
    video = re.search(r"Stream #\S+.*?Video:\s*(\w+).*?,\s*(\d{2,5})x(\d{2,5})", err)
    fps = re.search(r"Video:.*?,\s*([\d.]+)\s*fps", err)
    audio = re.search(r"Stream #\S+.*?Audio:\s*\w+.*?,\s*(\d+)\s*Hz,\s*([^,]+)", err)
    channels = 0
    if audio:
        layout = audio.group(2).strip()
        channels = {"mono": 1, "stereo": 2}.get(layout, 0) or int((re.match(r"(\d+)", layout) or [0, 0])[1])
    return Probe(
        duration_s=duration,
        width=int(video.group(2)) if video else 0,
        height=int(video.group(3)) if video else 0,
        fps=float(fps.group(1)) if fps else 0.0,
        video_codec=video.group(1) if video else "",
        has_video=bool(video),
        has_audio=bool(audio),
        audio_rate=int(audio.group(1)) if audio else 0,
        channels=channels,
    )
