"""The export compiler (plan P5-1): the v2 video track as one FFmpeg graph.

`compile_timeline(p)` turns the video track into back-to-back pieces, as the preview's EDL
does (`ui_qt/player/edl.py`): a clip plays its source range, a gap plays black and silence.
`plan(s, ct)` builds the graph that `export_jobs.NarrationExportJob` runs:

* every clip piece is its own input, `-ss <src_in> -t <length> -i <file>` (frame-accurate
  when re-encoding, and only the needed range is decoded), timestamps reset with `setpts`;
* a gap is a `color` / `anullsrc` source of the same size, rate and audio format;
* the pieces are joined with `concat`, then the export's aspect, quality, edits, ASS and
  overlay chain runs on the result (`export_jobs.plan_video`), and the narration is mastered
  and ducks the original audio exactly as before (`export_jobs.audio_mix_filters`).

A timeline that is the untouched source (one clip, the whole file, from 0) compiles to the
single-source export, so it keeps stream copy when nothing else needs a re-encode.

`range_us` limits the output to a timeline range (In/Out, P5-3): the pieces are clipped to it
and the narration master, which covers the whole timeline, is read from the range start.

No Tk or Qt here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from src.core.timeline import Project, TimelineError
from src.services import export_jobs

US = 1_000_000
AUDIO_RATE = 48000
AUDIO_FORMAT = f"aresample={AUDIO_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"
IDENTITY_SLACK_US = 50_000   # a clip ending this close to the file's end is the whole file
DEFAULT_SIZE = (1920, 1080)
DEFAULT_FPS = (30, 1)


@dataclass(frozen=True)
class Piece:
    start_us: int                 # timeline
    end_us: int
    path: Optional[str] = None    # None: a gap (black, silent)
    src_in_us: int = 0
    has_audio: bool = False
    size: Optional[Tuple[int, int]] = None   # as decoded (rotation applied)
    fps: Optional[Tuple[int, int]] = None

    @property
    def length_us(self) -> int:
        return self.end_us - self.start_us


@dataclass
class CompiledTimeline:
    pieces: List[Piece]
    size: Tuple[int, int]         # the first clip's decoded size: gaps and other sizes match it
    fps: Tuple[int, int]
    length_us: int
    identity: bool = False        # one piece, the whole source from 0
    notes: List[str] = field(default_factory=list)
    offset_us: int = 0            # timeline time of the output's first frame (In/Out range)

    @property
    def length_s(self) -> float:
        return self.length_us / US

    @property
    def has_audio(self) -> bool:
        return any(pc.has_audio for pc in self.pieces)

    @property
    def paths(self) -> List[str]:
        return sorted({pc.path for pc in self.pieces if pc.path})


def _decoded_size(media) -> Optional[Tuple[int, int]]:
    v = media.video
    if not v or not v.w or not v.h:
        return None
    w, h = int(v.w), int(v.h)
    if int(v.rotation or 0) % 180 == 90:   # FFmpeg autorotates on decode
        w, h = h, w
    return w, h


def _fps(media) -> Optional[Tuple[int, int]]:
    v = media.video
    if v and v.fps and v.fps[0] > 0 and v.fps[1] > 0:
        return int(v.fps[0]), int(v.fps[1])
    return None


def compile_timeline(p: Project, range_us: Optional[Tuple[int, int]] = None) -> CompiledTimeline:
    """The video track as pieces from 0 (or `range_us[0]`) to its end (or `range_us[1]`)."""
    media = {m.id: m for m in p.media}
    clips = sorted(p.timeline.video.clips, key=lambda c: (c.start_us, c.end_us))
    if not clips:
        raise TimelineError("the video track is empty")
    length = max(c.end_us for c in clips)
    lo, hi = (0, length) if range_us is None else (max(0, int(range_us[0])), min(length, int(range_us[1])))
    if hi <= lo:
        raise TimelineError("the export range is empty")

    pieces: List[Piece] = []
    t = 0
    for c in clips:
        if c.end_us <= t:
            continue
        if c.start_us > t:
            pieces.append(Piece(t, c.start_us))
        start = max(t, c.start_us)
        m = media.get(c.media)
        if m is None:
            raise TimelineError(f"clip {c.id} has no media {c.media!r}")
        src_in = c.src_in_us + (start - c.start_us)
        prev = pieces[-1] if pieces else None
        if prev and prev.path == m.path and prev.end_us == start and prev.src_in_us + prev.length_us == src_in:
            # a split that changed nothing: one piece, so the untouched source stays a stream copy
            pieces[-1] = Piece(prev.start_us, c.end_us, prev.path, prev.src_in_us, prev.has_audio, prev.size, prev.fps)
        else:
            pieces.append(Piece(start, c.end_us, m.path, src_in, bool(m.audio and m.audio.present),
                                _decoded_size(m), _fps(m)))
        t = c.end_us

    clipped = []
    for pc in pieces:
        a, b = max(lo, pc.start_us), min(hi, pc.end_us)
        if b > a:
            clipped.append(Piece(a - lo, b - lo, pc.path, pc.src_in_us + (a - pc.start_us) if pc.path else 0,
                                 pc.has_audio, pc.size, pc.fps))

    first = next((pc for pc in clipped if pc.path), None) or next((pc for pc in pieces if pc.path), None)
    size = (first.size if first and first.size else None) or DEFAULT_SIZE
    fps = (first.fps if first and first.fps else None) or DEFAULT_FPS

    identity = False
    if len(clipped) == 1 and clipped[0].path and clipped[0].src_in_us == 0 and range_us is None:
        m = media[clips[0].media]
        identity = clipped[0].length_us >= (m.duration_us or 0) - IDENTITY_SLACK_US
    return CompiledTimeline(clipped, size, fps, hi - lo, identity, offset_us=lo)


def _seconds(us: int) -> str:
    return f"{us / US:.6f}"


def piece_inputs(ct: CompiledTimeline) -> List[str]:
    """`-ss -t -i` for each clip piece, in piece order (gaps are filter sources, not inputs)."""
    argv: List[str] = []
    for pc in ct.pieces:
        if pc.path:
            argv += ["-ss", _seconds(pc.src_in_us), "-t", _seconds(pc.length_us), "-i", pc.path]
    return argv


def concat_filters(ct: CompiledTimeline, with_audio: bool) -> List[str]:
    """Per-piece chains and the concat, ending in [vcat] (and [acat] with audio)."""
    w, h = ct.size
    rate = f"{ct.fps[0]}/{ct.fps[1]}"
    parts: List[str] = []
    labels: List[str] = []
    k = 0
    for i, pc in enumerate(ct.pieces):
        dur = _seconds(pc.length_us)
        if pc.path:
            norm = ""
            if pc.size and pc.size != ct.size:
                norm += f",scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
            if pc.fps and pc.fps != ct.fps:
                norm += f",fps={rate}"
            parts.append(f"[{k}:v]setpts=PTS-STARTPTS{norm}[v{i}]")
            if with_audio:
                if pc.has_audio:
                    parts.append(f"[{k}:a]asetpts=PTS-STARTPTS,{AUDIO_FORMAT},apad=whole_dur={dur},"
                                 f"atrim=duration={dur}[a{i}]")
                else:
                    parts.append(f"anullsrc=r={AUDIO_RATE}:cl=stereo,atrim=duration={dur},{AUDIO_FORMAT}[a{i}]")
            k += 1
        else:
            parts.append(f"color=c=black:s={w}x{h}:r={rate}:d={dur},format=yuv420p,setsar=1[v{i}]")
            if with_audio:
                parts.append(f"anullsrc=r={AUDIO_RATE}:cl=stereo,atrim=duration={dur},{AUDIO_FORMAT}[a{i}]")
        labels.append(f"[v{i}][a{i}]" if with_audio else f"[v{i}]")
    n = len(ct.pieces)
    outs = "[vcat][acat]" if with_audio else "[vcat]"
    parts.append(f"{''.join(labels)}concat=n={n}:v=1:a={1 if with_audio else 0}{outs}")
    return parts


def plan(s: "export_jobs.NarrationExportSettings", ct: CompiledTimeline) -> "export_jobs.ExportPlan":
    """The export plan for the compiled timeline. The identity timeline is the single-source
    export (stream copy when possible)."""
    if ct.identity:
        p = export_jobs.plan_video(s, ct.has_audio)
        p.source_inputs = ["-i", ct.pieces[0].path]
        p.duration_s = ct.length_s
        return p
    with_audio = ct.has_audio and s.keep_original_audio and s.bg_volume > 0.01
    n_inputs = sum(1 for pc in ct.pieces if pc.path)
    p = export_jobs.plan_video(s, with_audio, src="[vcat]", overlay_index=n_inputs + 1,
                               pre_parts=concat_filters(ct, with_audio))
    p.source_inputs = piece_inputs(ct)
    p.bg_label, p.narr_label = "[acat]", f"[{n_inputs}:a]"
    if ct.offset_us:                     # the narration master covers the whole timeline
        p.narr_input_args = ["-ss", _seconds(ct.offset_us)]
    p.duration_s = ct.length_s
    cuts = len(ct.pieces)
    p.notes.insert(0, f"កំពុងផ្គុំវីដេអូតាម Timeline ({cuts} ផ្នែក)...")
    return p
