"""Narration takes: TakeSpec in, `audio/<spec_hash>.wav` out (plan 3.4, 3.5).

The engine wraps `VoCPMTTSService.synthesize`, then applies today's per-line levelling (mono,
peak scaled to 28000 when it is above 200, as the v1 mixer does) and writes the take at
48 kHz mono s16 with an atomic replace. Takes are immutable: a file that already exists for a
hash is returned as is, without synthesis.

No Tk or Qt here. Threading, queues and cancellation of running work belong to `tts_jobs`.
"""
from __future__ import annotations

import math
import os
import subprocess
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from src.core import takes
from src.core.takes import TakeSpec
from src.core.timeline import Take

SAMPLE_RATE = 48000
LEVEL_TARGET = 28000.0     # v1 per-line peak level (int16 scale)
LEVEL_FLOOR = 200.0        # quieter than this is silence: left alone

Synthesize = Callable[..., str]


class TakeCancelled(Exception):
    """The take was cancelled before synthesis started."""


@dataclass
class TakeRequest:
    spec: TakeSpec
    ref_path: Optional[str] = None          # the clone reference file (VoxCPM)
    control_instruction: str = ""


@dataclass
class TakeResult:
    take_hash: str
    path: Path
    take: Take
    cached: bool                            # the file already existed: no synthesis


def voxcpm_voice(profile: Mapping[str, Any], prompt_text: str = "", steps: int = 8,
                 label: str = "") -> Dict[str, Any]:
    """A voice dict for a clone profile. The reference is hashed by content, so touching or
    copying the voice file keeps every take (v1 keyed on name, mtime and size: F16)."""
    ref = str(profile.get("file_path") or "")
    return {"engine": "voxcpm", "voice_id": str(profile.get("id") or ""), "label": label or str(profile.get("name") or ""),
            "ref_path": ref, "ref_sha256": takes.file_sha256(ref) if ref and os.path.isfile(ref) else "",
            "prompt_text": prompt_text or "", "steps": int(steps or 8)}


def request_for(project, segment) -> TakeRequest:
    """What to synthesize for a segment: its spec plus the reference file to read."""
    voice = segment.voice or project.settings.get("default_voice") or {}
    ref = voice.get("ref_path") if voice.get("engine") == "voxcpm" else None
    return TakeRequest(takes.segment_spec(project, segment), ref_path=ref or None)


# ------------------------------------------------------------------ levelling
def _ffmpeg() -> str:
    from src.utils.ffmpeg_utils import get_ffmpeg_binary
    return get_ffmpeg_binary()


def _read_pcm(path: Path):
    import numpy as np
    with wave.open(str(path), "rb") as w:
        ch, rate, width = w.getnchannels(), w.getframerate(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        return None, rate
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    return pcm, rate


def level_to_take(src, dst, rate: int = SAMPLE_RATE, ffmpeg: Optional[str] = None) -> Tuple[int, Optional[float]]:
    """Write `src` (any audio FFmpeg reads) to `dst` as a levelled `rate` Hz mono s16 WAV.
    Returns (duration_us, peak_dbfs). `dst` appears atomically."""
    import numpy as np
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    tmp_in = dst.with_name(f"{dst.name}.{pid}.in.wav")
    tmp_out = dst.with_name(f"{dst.name}.{pid}.tmp")
    try:
        pcm, src_rate = (None, 0)
        try:
            pcm, src_rate = _read_pcm(src)
        except (OSError, EOFError, wave.Error):
            pass
        if pcm is None or src_rate != rate:          # resample (and decode) with FFmpeg
            from src.utils.platform_utils import no_window_flags
            subprocess.run([ffmpeg or _ffmpeg(), "-y", "-v", "error", "-i", str(src), "-ac", "1",
                            "-ar", str(rate), "-c:a", "pcm_s16le", "-f", "wav", str(tmp_in)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True,
                           creationflags=no_window_flags())
            pcm, src_rate = _read_pcm(tmp_in)
        peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
        if peak > LEVEL_FLOOR:
            pcm = pcm * (LEVEL_TARGET / peak)
        out = np.clip(np.round(pcm), -32768, 32767).astype(np.int16)
        with wave.open(str(tmp_out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(out.tobytes())
        os.replace(tmp_out, dst)
        out_peak = float(np.max(np.abs(out.astype(np.int32)))) if len(out) else 0.0
        peak_dbfs = round(20 * math.log10(out_peak / 32768.0), 2) if out_peak > 0 else None
        return round(len(out) * 1_000_000 / rate), peak_dbfs
    finally:
        for t in (tmp_in, tmp_out):
            try:
                t.unlink()
            except FileNotFoundError:
                pass


# ------------------------------------------------------------------ engine
def _default_synthesize() -> Synthesize:
    from src.services.vocpm_service import VoCPMTTSService
    return VoCPMTTSService().synthesize


class TtsEngine:
    def __init__(self, synthesize: Optional[Synthesize] = None, ffmpeg: Optional[str] = None,
                 sample_rate: int = SAMPLE_RATE, clock: Callable[[], datetime] = None):
        self._synthesize = synthesize
        self._ffmpeg = ffmpeg
        self.sample_rate = sample_rate
        self._clock = clock or (lambda: datetime.now().astimezone())

    @property
    def synthesize(self) -> Synthesize:
        if self._synthesize is None:
            self._synthesize = _default_synthesize()
        return self._synthesize

    @staticmethod
    def take_path(project_dir, take_hash: str) -> Path:
        return Path(project_dir) / takes.take_rel_path(take_hash)

    def existing(self, project_dir, spec: TakeSpec) -> Optional[TakeResult]:
        h = takes.spec_hash(spec)
        path = self.take_path(project_dir, h)
        duration = takes.wav_duration_us(path) if path.is_file() else None
        if not duration:
            return None
        take = Take(file=takes.take_rel_path(h), duration_us=duration, engine=spec.engine,
                    voice_id=spec.voice_id, created_at=self._stamp(path))
        return TakeResult(h, path, take, cached=True)

    def render(self, request: TakeRequest, project_dir, progress_cb: Optional[Callable[[str], None]] = None,
               cancelled: Callable[[], bool] = lambda: False) -> TakeResult:
        """The take for `request.spec`: the existing file, or a new synthesis."""
        spec = request.spec
        found = self.existing(project_dir, spec)
        if found:
            return found
        if cancelled():
            raise TakeCancelled(takes.spec_hash(spec))
        h = takes.spec_hash(spec)
        dst = self.take_path(project_dir, h)
        raw = Path(project_dir) / "cache" / f"tts_{h}.{os.getpid()}.raw.wav"
        raw.parent.mkdir(parents=True, exist_ok=True)
        info: Dict[str, Any] = {}
        kwargs: Dict[str, Any] = {"speed": spec.speed, "pitch": spec.pitch, "progress_cb": progress_cb,
                                  "result_info": info}
        if spec.engine == "voxcpm":
            kwargs.update(voice="custom", reference_audio=request.ref_path,
                          prompt_text=spec.prompt_text, steps=spec.steps or None,
                          control_instruction=request.control_instruction or None)
        else:
            kwargs.update(voice=spec.voice_id or "piseth", reference_audio=None)
        try:
            out = self.synthesize(spec.text, str(raw), **kwargs)
            duration, peak = level_to_take(out or raw, dst, self.sample_rate, self._ffmpeg)
        finally:
            for leftover in {raw, Path(str(raw)).with_suffix(".edge.mp3")}:
                try:
                    leftover.unlink()
                except FileNotFoundError:
                    pass
        take = Take(file=takes.take_rel_path(h), duration_us=duration, engine=spec.engine,
                    voice_id=spec.voice_id, created_at=self._clock().isoformat(timespec="seconds"),
                    peak_dbfs=peak, authentic=bool(info.get("authentic", True)))
        return TakeResult(h, dst, take, cached=False)

    def import_audio(self, src: Path, dst: Path) -> None:
        """Migration hook (`MigrationContext.import_audio`): a v1 cache file as a 48 kHz take."""
        level_to_take(src, dst, self.sample_rate, self._ffmpeg)

    def discard(self, project_dir, take_hash: str) -> bool:
        """Remove a take file, e.g. a fallback-voice take the user wants made again."""
        try:
            self.take_path(project_dir, take_hash).unlink()
            return True
        except FileNotFoundError:
            return False

    @staticmethod
    def _stamp(path: Path) -> str:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
