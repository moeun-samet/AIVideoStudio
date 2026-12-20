"""
What the timeline draws, computed from the project alone (no Qt), so it can be tested
without a display. Voice clips are placed by the narration planner, the same one the mix
uses, so a clip on screen covers exactly the audio that will be heard.

Statuses follow plan 3.4 (`segment_status`) plus `overflow` from the layout and
`generating` from the job queue: `build(p, progress=...)` takes {segment id: 0..1} for the
segments whose voice is being made (the queue arrives in Phase 3).
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from src.core import segment_status as ss
from src.core import timecode
from src.core.timeline import Project, timeline_length
from src.services import narration_mixer

OVERFLOW = "overflow"
GENERATING = "generating"
DRAFT_SPAN_US = 2_000_000          # a draft clip with no subtitle span to borrow

STATUS_TEXT = {
    ss.DRAFT: "ព្រាង",
    ss.STALE: "ត្រូវផលិតឡើងវិញ",
    ss.ERROR: "បរាជ័យ · សាកម្តងទៀត",
    OVERFLOW: "លើសពេល",
}


def generating_label(progress: float) -> str:
    return f"កំពុងផលិត {round(max(0.0, min(1.0, progress)) * 100)}%"


@dataclass(frozen=True)
class VoiceView:
    clip_id: str
    segment: str
    number: int                 # 1-based position of the segment in the script
    start_us: int
    end_us: int                 # end of the body: the slot end when the audio overflows
    status: str                 # draft | ready | stale | error | overflow
    label: str                  # "6.4s" when ready, else the status text
    tail_end_us: Optional[int] = None   # overflow: striped tail [end_us, tail_end_us)
    take: Optional[str] = None          # take hash whose waveform the clip draws
    trim_in_us: int = 0                 # take time at audio_start_us
    tempo: float = 1.0                  # take seconds per timeline second
    audio_start_us: Optional[int] = None  # where the take is heard; None: not placed
    progress: Optional[float] = None    # generating: 0..1
    orphaned: bool = False              # its video moment was cut out (plan 3.3): flagged


@dataclass(frozen=True)
class SubView:
    clip_id: str
    segment: str
    start_us: int
    end_us: int
    text: str


@dataclass(frozen=True)
class VideoView:
    clip_id: str
    media: str
    start_us: int
    end_us: int
    label: str                  # "Clip A · 00:00–00:48"
    src_in_us: int = 0          # source time at start_us (thumbnails, waveform)
    missing: bool = False       # its media file is gone (plan 3.6): red "missing" pattern


@dataclass(frozen=True)
class TimelineModel:
    length_us: int
    sub: Tuple[SubView, ...]
    voice: Tuple[VoiceView, ...]
    video: Tuple[VideoView, ...]
    orig: Tuple[Tuple[int, int], ...]     # spans under the video clips
    orig_label: str
    fps: Tuple[int, int]

    @property
    def empty(self) -> bool:
        return self.length_us <= 0

    @property
    def overflow_count(self) -> int:
        return sum(1 for v in self.voice if v.status == OVERFLOW)


def clip_letter(i: int) -> str:
    """A, B, ... Z, AA, AB, ... for the i-th (0-based) video clip."""
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def seconds_label(us: int) -> str:
    return f"{us / timecode.US_PER_S:.1f}s"


def orig_label(p: Project) -> str:
    from src.ui_qt.inspector.project import orig_audio_text
    return f"សំឡេងដើម · {orig_audio_text(p)}"


def project_fps(p: Project) -> Tuple[int, int]:
    for m in p.media:
        if m.video and m.video.fps:
            num, den = m.video.fps
            if num > 0 and den > 0:
                return int(num), int(den)
    return 30, 1


def build(p: Optional[Project], progress: Optional[Dict[str, float]] = None) -> TimelineModel:
    progress = progress or {}
    if p is None:
        return TimelineModel(0, (), (), (), (), "", (30, 1))
    length = timeline_length(p)
    numbers = {s.id: i + 1 for i, s in enumerate(p.segments)}
    texts = {s.id: s.text for s in p.segments}

    subs = tuple(SubView(c.id, c.segment, c.start_us, c.end_us,
                         c.text_override if c.text_override is not None else texts.get(c.segment, ""))
                 for c in sorted(p.timeline.sub.clips, key=lambda c: c.start_us))
    sub_span: Dict[str, Tuple[int, int]] = {s.segment: (s.start_us, s.end_us) for s in subs}

    placed = {pl.clip_id: pl for pl in narration_mixer.layout(p, length_us=length or None)}
    voices: List[VoiceView] = []
    for c in sorted(p.timeline.voice.clips, key=lambda c: c.start_us):
        try:
            status = ss.base_status(p, c.segment)
        except Exception:
            status = ss.DRAFT
        pl = placed.get(c.id)
        tail = None
        audio_start, tempo = None, 1.0
        if pl is not None and pl.placed:
            start, end = pl.start_us, pl.end_us
            audio_start, tempo = start, pl.tempo
            if pl.overflow > 0 and status == ss.READY:
                status = OVERFLOW
                tail, end = end, max(start, end - pl.overflow_us)
            dur = end - start if tail is None else tail - start
        else:
            start = c.start_us
            s0, s1 = sub_span.get(c.segment, (c.start_us, c.start_us + DRAFT_SPAN_US))
            end = c.start_us + max(s1 - s0, 1)
            dur = 0
        frac = progress.get(c.segment)
        if frac is not None:
            status, tail = GENERATING, None       # the old audio and its overflow no longer apply
            end = max(end, start + 1)
            label = generating_label(frac)
        else:
            label = seconds_label(dur) if status == ss.READY else STATUS_TEXT.get(status, "")
        voices.append(VoiceView(c.id, c.segment, numbers.get(c.segment, 0), start, end, status, label, tail,
                                take=c.take if status in (ss.READY, ss.STALE, OVERFLOW) else None,
                                trim_in_us=c.trim_in_us, tempo=tempo, audio_start_us=audio_start,
                                progress=None if frac is None else max(0.0, min(1.0, float(frac))),
                                orphaned=bool(c.orphaned)))

    vids = []
    gone = {m.id for m in p.media if m.status == "missing"}
    for i, c in enumerate(sorted(p.timeline.video.clips, key=lambda c: c.start_us)):
        label = f"Clip {clip_letter(i)} · {timecode.format_whole(c.start_us)}–{timecode.format_whole(c.end_us)}"
        vids.append(VideoView(c.id, c.media, c.start_us, c.end_us, label, c.src_in_us, c.media in gone))
    spans: List[List[int]] = []
    for v in vids:                     # one lane over touching clips (design 03); gaps stay empty
        if spans and spans[-1][1] == v.start_us:
            spans[-1][1] = v.end_us
        else:
            spans.append([v.start_us, v.end_us])
    orig = tuple((a, b) for a, b in spans)
    return TimelineModel(length, subs, tuple(voices), tuple(vids), orig, orig_label(p), project_fps(p))
