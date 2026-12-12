"""Narration layout maths: where each voice take goes on the master track, and how fast.

Pure functions with no audio, UI or ffmpeg dependencies, so they can be unit tested.

Phase 0a-1 moved this out of the `StudioTab` mixer loop. The rules:
- each take starts at its desired start, or 40 ms after the previous take ends, whichever is later;
- a take's room runs from where it actually starts to 40 ms before the next line's desired start,
  or to the end of the video if that is sooner (0a-3; before that the room came from the take's
  own slot, so pushes built up into drift);
- the last take's room runs to the end of the video (0a-4);
- a take longer than its room is sped up with atempo, at most 1.35x;
- whatever is still past the end of the video is cut, and reported: `cut_lines()` and
  `cut_warning_text()` feed the warning shown before export (0a-4; before that it was silent).
  A take that starts after the video ends is not sped up and is reported whole.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from src.utils.script_utils import format_timecode_precise

GAP_S = 0.04            # silence kept between consecutive takes
MAX_TEMPO = 1.35        # fastest atempo used to fit a take into its room
MIN_SUBTITLE_S = 0.8    # synced subtitle spans are at least this long
FIT_MARGIN_S = 0.01     # a fitted take aims this much short of its room: real atempo output
                        # measured up to 4.5 ms longer than the estimate


def parse_timecode_s(tc_val: Any) -> float:
    """Parse `MM:SS`, `HH:MM:SS` or plain seconds (fractions allowed). Bad input gives 0.0.

    This is the parser the mixer and the ASS writer have always used. Phase 0 (P0-2) replaces
    the app's three timecode parsers with one.
    """
    try:
        tc = str(tc_val).strip()
        parts = tc.split(":")
        if len(parts) == 2:
            return float(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        return float(tc)
    except Exception:
        return 0.0


def master_length(video_dur_s: float, rate: int) -> int:
    """Length in samples of the narration master track for a video: at least one second."""
    return max(int(video_dur_s * rate), rate)


def atempo_arg(tempo: float) -> str:
    """The value passed to ffmpeg's `atempo` filter for a tempo factor."""
    return f"{tempo:.3f}"


def estimated_length(take_len: int, tempo: float) -> int:
    """Expected sample count of a take after atempo, which may differ from ffmpeg by a few samples."""
    if tempo == 1.0:
        return take_len
    return int(round(take_len / float(atempo_arg(tempo))))


@dataclass(frozen=True)
class Placement:
    """Where one take was put on the master track. All positions are in samples at `rate`."""

    index: int      # index of the segment in the script
    rate: int
    start: int      # first sample of the take
    tempo: float    # atempo factor applied (1.0 = normal speed)
    length: int     # samples in the take as placed (after tempo)
    end: int        # sample after the last one written; clipped to the master length
    cut: int        # samples lost past the end of the master track
    placed: bool    # False when the take starts at or past the end of the video: nothing is written

    @property
    def start_s(self) -> float:
        return self.start / float(self.rate)

    @property
    def end_s(self) -> float:
        return self.end / float(self.rate)

    @property
    def cut_s(self) -> float:
        return self.cut / float(self.rate)

    def subtitle_span_s(self) -> Tuple[float, float]:
        """Start and end, in seconds, that the synced subtitle for this take gets."""
        start_s = self.start / float(self.rate)
        return start_s, max(start_s + MIN_SUBTITLE_S, self.end / float(self.rate))


def subtitle_timecodes(placement: Placement) -> Tuple[str, str]:
    """Start and end timecodes written to the synced subtitle segment for a placed take."""
    start_s, end_s = placement.subtitle_span_s()
    return format_timecode_precise(start_s), format_timecode_precise(end_s)


def fit_tempo(take_len: int, room: int, margin: int = 0) -> float:
    """atempo factor that fits `take_len` samples into `room` samples.

    1.0 when it already fits. Otherwise the take is fitted into `room - margin`: the ratio is
    rounded up to the 3 decimals ffmpeg is given, so the estimate is never longer than that, and
    capped at 1.35. Any overrun is fitted: a small one left alone would push the next line late.
    """
    if take_len <= room:
        return 1.0
    target = room - margin
    if target <= 0:
        return MAX_TEMPO
    return min(MAX_TEMPO, math.ceil(take_len / float(target) * 1000) / 1000)


class LayoutPlanner:
    """Places takes one by one, in script order.

    For each take, call `propose()` to get its start and the tempo to apply, render the take at
    that tempo, then call `commit()` with the rendered length. The real atempo output can be a few
    samples off the estimate, and the next take's start depends on it, so the mixer commits the real
    length. `plan_layout()` runs the same steps with estimated lengths.
    """

    def __init__(self, rate: int, master_len: int):
        self.rate = rate
        self.master_len = master_len
        self.gap = int(GAP_S * rate)
        self.prev_end = 0

    def propose(
        self, segment: Mapping[str, Any], take_len: int, next_segment: Optional[Mapping[str, Any]] = None
    ) -> Tuple[int, float]:
        """Start sample and tempo for a take of `take_len` samples. Changes no state.

        `next_segment` is the next line in the script that has text, or None for the last line.
        The room runs to 40 ms before the next line, or to the end of the video, whichever is
        sooner. A take that starts at or after the end of the video is left at normal speed: it
        is not placed, and it is reported as cut.
        """
        rate = self.rate
        desired_start = int(parse_timecode_s(segment.get("start", "00:00")) * rate)
        if self.prev_end == 0:
            start = desired_start
        else:
            start = max(desired_start, self.prev_end + self.gap)

        if start >= self.master_len:
            return start, 1.0
        room_end = self.master_len
        if next_segment is not None:
            next_start = int(parse_timecode_s(next_segment.get("start", "00:00")) * rate)
            room_end = min(next_start - self.gap, self.master_len)
        return start, fit_tempo(take_len, room_end - start, int(FIT_MARGIN_S * rate))

    def commit(self, index: int, start: int, tempo: float, placed_len: int) -> Placement:
        """Record a rendered take of `placed_len` samples at `start` and return its placement.

        A take that starts at or past the end of the master is not placed, and the next take is
        laid out as if it were not there.
        """
        if start < self.master_len:
            end = min(self.master_len, start + placed_len)
            self.prev_end = end
            return Placement(index, self.rate, start, tempo, placed_len, end, start + placed_len - end, True)
        return Placement(index, self.rate, start, tempo, placed_len, start, placed_len, False)


def plan_layout(
    segments: Sequence[Mapping[str, Any]],
    take_durations_s: Sequence[Optional[float]],
    rate: int,
    video_dur_s: float,
) -> List[Placement]:
    """Lay out a whole script. `take_durations_s[i]` is the voice take length for `segments[i]`.

    Segments with empty text, or with no take (`None`), are skipped, as in the mixer.
    """
    planner = LayoutPlanner(rate, master_length(video_dur_s, rate))
    out: List[Placement] = []
    spoken = [(idx, seg) for idx, seg in enumerate(segments) if str(seg.get("text", "")).strip()]
    for pos, (idx, seg) in enumerate(spoken):
        dur = take_durations_s[idx] if idx < len(take_durations_s) else None
        if dur is None:
            continue
        next_seg = spoken[pos + 1][1] if pos + 1 < len(spoken) else None
        take_len = int(round(dur * rate))
        start, tempo = planner.propose(seg, take_len, next_seg)
        out.append(planner.commit(idx, start, tempo, estimated_length(take_len, tempo)))
    return out


@dataclass(frozen=True)
class CutLine:
    """A script line whose narration does not fit before the end of the video."""

    line_no: int    # 1-based, as numbered in the script panel
    cut_s: float    # seconds of narration that will not be heard
    whole: bool     # True when the line starts after the video ends


def cut_lines(placements: Sequence[Placement]) -> List[CutLine]:
    """Lines that lose narration at the end of the video, in script order."""
    return [CutLine(p.index + 1, p.cut_s, not p.placed) for p in placements if p.cut > 0]


def cut_warning_text(placements: Sequence[Placement]) -> Optional[str]:
    """Warning shown before export when narration would be cut, or None when nothing is cut."""
    lines = cut_lines(placements)
    if not lines:
        return None
    rows = []
    for c in lines:
        note = " (ទាំងមូល: ចាប់ផ្តើមក្រោយវីដេអូចប់)" if c.whole else ""
        rows.append(f"• ឃ្លា {c.line_no:02d}: កាត់ {c.cut_s:.2f}s{note}")
    total = sum(c.cut_s for c in lines)
    return (
        "សំឡេងខ្លះវែងជាងវីដេអូ ហើយនឹងត្រូវកាត់ចោលនៅចុងវីដេអូ (Narration past video end):\n\n"
        + "\n".join(rows)
        + f"\n\nសរុប {total:.2f}s ។ សូមកាត់អត្ថបទឲ្យខ្លី ឬប្តូរម៉ោងចាប់ផ្តើម មុននឹងនាំចេញ។"
    )


def cut_log_text(placements: Sequence[Placement]) -> Optional[str]:
    """One-line summary for the log, or None when nothing is cut."""
    lines = cut_lines(placements)
    if not lines:
        return None
    parts = [f"{c.line_no:02d} {c.cut_s:.2f}s" + (" (whole line)" if c.whole else "") for c in lines]
    return "Narration past video end will be cut: " + ", ".join(parts)
