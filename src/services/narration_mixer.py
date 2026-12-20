"""Narration layout by timing policy, and the narration master mix (plan 3.3, 3.4, 5.4).

`layout()` places every voice clip that has a take, in timeline time:

- **push** (migrated v1 projects): the post-0a v1 rules from `narration_layout`, sample for
  sample: a take starts at its clip start or 40 ms after the previous take ends, whichever is
  later; it is sped up (at most `max_tempo`) to fit from there to 40 ms before the next clip's
  start, or the timeline end.
- **fit** (new projects): a take stays at its clip start and is sped up to fit its slot, the
  clip start to 40 ms before the next clip's start (or the timeline end). What still does not
  fit at `max_tempo` is flagged as overflow and plays over the next slot.
- **overlap**: a take plays at its clip start at the clip's own tempo; overlaps are summed.

Every policy cuts audio past the timeline end and reports it (`cut_us`). A segment's own
`timing_policy` overrides the project default.

`render()` mixes the takes into a 48 kHz mono master: atempo through FFmpeg, today's per-line
levelling after tempo, clip gain and fades, then summing with a peak limiter so overlaps never
clip. Takes that do not overlap pass the limiter unchanged.

No Tk or Qt here.
"""
from __future__ import annotations

import math
import os
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from src.core import timecode
from src.core.timeline import Project, timeline_length
from src.services.narration_layout import (FIT_MARGIN_S, GAP_S, MIN_SUBTITLE_S, atempo_arg,
                                           estimated_length)

SAMPLE_RATE = 48000
LEVEL_TARGET = 28000.0
LEVEL_FLOOR = 200.0
LIMIT_CEILING = 32000.0           # limiter ceiling (int16 scale), about -0.2 dBFS
LIMIT_RELEASE_S = 0.08
MIN_FADE_SAMPLES = 8              # v1: no fade on very short takes


def _us_to_samples(us: int, rate: int) -> int:
    # v1's formula (seconds as a float, times the rate, truncated) so push matches it exactly
    return int(timecode.us_to_s(us) * rate)


def _samples_to_us(n: int, rate: int) -> int:
    return int(round(n * timecode.US_PER_S / rate))


def fit_tempo(take_len: int, room: int, margin: int, max_tempo: float) -> float:
    """`narration_layout.fit_tempo` with the project's tempo cap."""
    if take_len <= room:
        return 1.0
    target = room - margin
    if target <= 0:
        return max_tempo
    return min(max_tempo, math.ceil(take_len / float(target) * 1000) / 1000)


@dataclass(frozen=True)
class ClipLayout:
    clip_id: str
    segment: str
    policy: str
    rate: int
    take_len: int     # samples in the take (after trims), before tempo
    start: int        # first sample on the timeline
    tempo: float
    length: int       # samples after tempo
    end: int          # sample after the last one heard (clipped to the timeline end)
    cut: int          # samples lost past the timeline end
    overflow: int     # samples past the slot (fit) beyond what max_tempo could absorb
    placed: bool      # False when the take starts at or past the timeline end

    @property
    def start_us(self) -> int:
        return _samples_to_us(self.start, self.rate)

    @property
    def end_us(self) -> int:
        return _samples_to_us(self.end, self.rate)

    @property
    def cut_us(self) -> int:
        return _samples_to_us(self.cut, self.rate)

    @property
    def overflow_us(self) -> int:
        return _samples_to_us(self.overflow, self.rate)

    def subtitle_span_us(self) -> Tuple[int, int]:
        """The span a linked subtitle gets: the audio as placed, at least 0.8 s."""
        s = self.start_us
        return s, max(s + timecode.s_to_us(MIN_SUBTITLE_S), self.end_us)


def _policy(p: Project, segment_id: str) -> str:
    try:
        own = p.segment_by_id(segment_id).timing_policy
    except Exception:
        own = None
    return own or p.settings.get("timing_policy", "fit")


def layout(p: Project, rate: int = SAMPLE_RATE, length_us: Optional[int] = None) -> List[ClipLayout]:
    """Placement of every voice clip with a take, in timeline order. Takes are measured from
    the project's take records (`duration_us`); `render()` commits the real atempo lengths."""
    return _Planner(p, rate, length_us).run(lambda clip, take_len, tempo: estimated_length(take_len, tempo))


class _Planner:
    def __init__(self, p: Project, rate: int, length_us: Optional[int]):
        self.p, self.rate = p, rate
        total = timeline_length(p) if length_us is None else length_us
        self.master_len = _us_to_samples(total, rate) if total else None
        self.gap = int(GAP_S * rate)
        self.margin = int(FIT_MARGIN_S * rate)
        self.max_tempo = float(p.settings.get("max_tempo", 1.35))

    def clips(self):
        return sorted(self.p.timeline.voice.clips, key=lambda c: c.start_us)

    def take_len(self, clip) -> Optional[int]:
        take = self.p.takes.get(clip.take) if clip.take else None
        if take is None:
            return None
        end = clip.trim_out_us if clip.trim_out_us is not None else take.duration_us
        dur = max(0, min(end, take.duration_us) - clip.trim_in_us)
        return int(round(dur * self.rate / timecode.US_PER_S)) or None

    def run(self, rendered_len: Callable[[object, int, float], int]) -> List[ClipLayout]:
        clips = self.clips()
        out: List[ClipLayout] = []
        prev_end = 0
        limit = self.master_len
        for pos, clip in enumerate(clips):
            take_len = self.take_len(clip)
            if take_len is None:
                continue
            policy = _policy(self.p, clip.segment)
            desired = _us_to_samples(clip.start_us, self.rate)
            nxt = clips[pos + 1] if pos + 1 < len(clips) else None
            next_start = _us_to_samples(nxt.start_us, self.rate) if nxt is not None else None

            if policy == "push":
                start = desired if prev_end == 0 else max(desired, prev_end + self.gap)
            else:
                start = desired
            if limit is not None and start >= limit:
                length = rendered_len(clip, take_len, 1.0)
                out.append(ClipLayout(clip.id, clip.segment, policy, self.rate, take_len, start, 1.0,
                                      length, start, length, 0, False))
                continue

            room_end = limit
            if next_start is not None:
                room_end = next_start - self.gap if limit is None else min(next_start - self.gap, limit)
            if policy == "overlap":
                tempo = float(clip.tempo or 1.0)
            elif room_end is None:
                tempo = max(1.0, float(clip.tempo or 1.0))
            else:
                tempo = max(fit_tempo(take_len, room_end - start, self.margin, self.max_tempo),
                            float(clip.tempo or 1.0))
            length = rendered_len(clip, take_len, tempo)
            end = start + length if limit is None else min(limit, start + length)
            overflow = 0
            if policy == "fit" and room_end is not None:
                overflow = max(0, min(end, start + length) - max(room_end, start))
            out.append(ClipLayout(clip.id, clip.segment, policy, self.rate, take_len, start, tempo,
                                  length, end, start + length - end, overflow, True))
            prev_end = end
        return out


def linked_subtitle_spans(p: Project, placements: Sequence[ClipLayout]) -> Dict[str, Tuple[int, int]]:
    """New spans for linked subtitle clips whose segment's take was placed."""
    by_segment = {pl.segment: pl for pl in placements if pl.placed}
    return {s.id: by_segment[s.segment].subtitle_span_us()
            for s in p.timeline.sub.clips if s.linked and s.segment in by_segment}


# ------------------------------------------------------------------ audio
def _np():
    import numpy as np
    return np


def read_take(path, rate: int = SAMPLE_RATE):
    """A take as float32 mono at `rate` (linear resampling when it differs, as v1 did)."""
    np = _np()
    with wave.open(str(path), "rb") as w:
        ch, src_rate, width = w.getnchannels(), w.getframerate(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"{Path(path).name}: only 16-bit PCM takes are supported")
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        pcm = pcm.reshape(-1, ch).mean(axis=1)
    if src_rate != rate and len(pcm) > 1:
        n = max(1, int(round(len(pcm) * rate / float(src_rate))))
        pcm = np.interp(np.linspace(0.0, 1.0, n), np.linspace(0.0, 1.0, len(pcm)), pcm).astype(np.float32)
    return pcm


def level(pcm):
    """Today's per-line peak levelling."""
    np = _np()
    peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
    return pcm * (LEVEL_TARGET / peak) if peak > LEVEL_FLOOR else pcm


def ffmpeg_atempo(ffmpeg: Optional[str] = None) -> Callable:
    """atempo through FFmpeg over pipes (s16le mono in and out)."""
    def run(pcm, rate: int, tempo: float):
        np = _np()
        from src.utils.platform_utils import no_window_flags
        if ffmpeg is None:
            from src.utils.ffmpeg_utils import get_ffmpeg_binary
            binary = get_ffmpeg_binary()
        else:
            binary = ffmpeg
        data = np.clip(np.round(pcm), -32768, 32767).astype(np.int16).tobytes()
        res = subprocess.run([binary, "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                              "-filter:a", f"atempo={atempo_arg(tempo)}", "-f", "s16le", "-ar", str(rate),
                              "-ac", "1", "pipe:1"],
                             input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                             creationflags=no_window_flags())
        return np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32)
    return run


def limit(master, rate: int = SAMPLE_RATE, ceiling: float = LIMIT_CEILING):
    """Peak limiter: instant attack, smooth release. Samples within the ceiling, far from any
    peak above it, are left exactly as they are."""
    np = _np()
    peak = np.abs(master)
    if not len(master) or float(peak.max()) <= ceiling:
        return master
    need = np.minimum(1.0, ceiling / np.maximum(peak, 1e-9))
    # The gain may change by at most `step` per sample: g[n] = min over k of need[k] + step*|n-k|.
    # Forward g[n] = min(need[n], g[n-1] + step) is a running minimum of need[n] - step*n;
    # the backward pass ramps down ahead of each peak the same way.
    step = 1.0 / max(1, int(LIMIT_RELEASE_S * rate))
    ramp = step * np.arange(len(master), dtype=np.float64)
    fwd = np.minimum.accumulate(need - ramp) + ramp
    back = np.minimum.accumulate((fwd + ramp)[::-1])[::-1] - ramp
    return master * np.minimum(1.0, back)


@dataclass
class MixResult:
    path: Path
    placements: List[ClipLayout]
    length: int                       # samples
    peak: float                       # int16 scale, after the limiter


def render(p: Project, project_dir, out_path, rate: int = SAMPLE_RATE,
           atempo: Optional[Callable] = None, length_us: Optional[int] = None,
           cancelled: Callable[[], bool] = lambda: False,
           cache: Optional[Dict[tuple, object]] = None) -> MixResult:
    """Mix the narration master for `p` into `out_path` (48 kHz mono s16 WAV).

    `cache` (the preview, P3-5) keeps each take as tempo-adjusted and levelled, keyed by
    take, trim, length, tempo and rate, so a re-render after one edit only processes the
    clips that changed; the result equals a full render (T-X6)."""
    np = _np()
    atempo = atempo or ffmpeg_atempo()
    project_dir = Path(project_dir)
    voice_track = p.timeline.voice
    shared = cache
    cache: Dict[str, object] = {}

    def rendered(clip, take_len, tempo):
        key = (clip.take, int(clip.trim_in_us), int(take_len), round(float(tempo), 6), rate)
        pcm = shared.get(key) if shared is not None else None
        if pcm is None:
            take = p.takes[clip.take]
            pcm = read_take(project_dir / take.file, rate)
            a = _us_to_samples(clip.trim_in_us, rate)
            pcm = pcm[a:a + take_len]
            if tempo != 1.0:
                pcm = level(atempo(pcm, rate, tempo))
            else:
                pcm = level(pcm)
            if shared is not None:
                shared[key] = pcm
        cache[clip.id] = pcm
        return len(pcm)

    placements = _Planner(p, rate, length_us).run(rendered)
    master_len = _Planner(p, rate, length_us).master_len
    if master_len is None:
        master_len = max([pl.start + pl.length for pl in placements] + [rate])
    master_len = max(master_len, rate)                      # v1: at least one second
    master = np.zeros(master_len, dtype=np.float64)
    clips = {c.id: c for c in voice_track.clips}
    if not voice_track.muted:
        for pl in placements:
            if cancelled():
                raise InterruptedError("narration mix cancelled")
            if not pl.placed:
                continue
            clip = clips[pl.clip_id]
            seg = np.asarray(cache[pl.clip_id], dtype=np.float64)
            gain = 10 ** (float(clip.gain_db or 0.0) / 20.0) * float(voice_track.gain or 1.0)
            if gain != 1.0:
                seg = seg * gain
            seg = _fade(seg, _us_to_samples(clip.fade_in_us, rate), _us_to_samples(clip.fade_out_us, rate))
            n = pl.end - pl.start
            master[pl.start:pl.end] += seg[:n]
    master = limit(master, rate)
    out = np.clip(np.round(master), -32768, 32767).astype(np.int16)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f"{out_path.name}.{os.getpid()}.tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(out.tobytes())
    os.replace(tmp, out_path)
    return MixResult(out_path, placements, len(out), float(np.max(np.abs(out.astype(np.int32)))) if len(out) else 0.0)


def _fade(seg, fade_in: int, fade_out: int):
    """v1's click guard: linear fades, never longer than a sixth of the take."""
    np = _np()
    cap = len(seg) // 6
    fi, fo = min(fade_in, cap), min(fade_out, cap)
    seg = seg.copy()
    if fi > MIN_FADE_SAMPLES:
        seg[:fi] *= np.linspace(0.0, 1.0, fi)
    if fo > MIN_FADE_SAMPLES:
        seg[-fo:] *= np.linspace(1.0, 0.0, fo)
    return seg
