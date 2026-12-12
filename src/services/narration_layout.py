"""Narration layout maths: where each voice take goes on the master track, and how fast.

Pure functions with no audio, UI or ffmpeg dependencies, so they can be unit tested.

Phase 0a-1 moved this out of the `StudioTab` mixer loop without changing behaviour:
- each take starts at its desired start, or 40 ms after the previous take ends, whichever is later;
- if a take is longer than the room it has, it is sped up with atempo (at least 1.03x, at most
  1.35x);
- whatever is left past the end of the video is cut.

Known issues kept on purpose here and fixed in later Phase 0a PRs (each with its own test):
- 0a-3: the room is measured from the original slot, not from the pushed start, so lateness builds
  up.
- 0a-4: overflow past the video end is cut without warning.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from src.utils.script_utils import format_timecode_precise

GAP_S = 0.04            # silence kept between consecutive takes
MAX_TEMPO = 1.35        # fastest atempo used to fit a take into its room
MIN_TEMPO = 1.03        # below this the take is left at normal speed
MIN_SLOT_S = 1.4        # a slot is never treated as shorter than this
ROOM_SLACK = 1.06       # a take may run up to 6% past its slot before it is fitted
MIN_SUBTITLE_S = 0.8    # synced subtitle spans are at least this long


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

    def propose(self, segment: Mapping[str, Any], take_len: int) -> Tuple[int, float]:
        """Start sample and tempo for a take of `take_len` samples. Changes no state."""
        rate = self.rate
        desired_start = int(parse_timecode_s(segment.get("start", "00:00")) * rate)
        if self.prev_end == 0:
            start = desired_start
        else:
            start = max(desired_start, self.prev_end + self.gap)

        seg_end_sec = parse_timecode_s(segment.get("end", "00:00"))
        seg_start_sec = parse_timecode_s(segment.get("start", "00:00"))
        slot_budget = max(int((seg_end_sec - seg_start_sec) * rate), int(MIN_SLOT_S * rate))
        if seg_end_sec <= seg_start_sec:
            slot_budget = take_len
        avail_room = max(slot_budget, min(self.master_len - start, int(slot_budget * ROOM_SLACK)))

        tempo = 1.0
        if take_len > avail_room and avail_room > rate:
            fit_ratio = min(MAX_TEMPO, take_len / float(avail_room))
            if fit_ratio >= MIN_TEMPO:
                tempo = fit_ratio
        return start, tempo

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
    for idx, seg in enumerate(segments):
        if not str(seg.get("text", "")).strip():
            continue
        dur = take_durations_s[idx] if idx < len(take_durations_s) else None
        if dur is None:
            continue
        take_len = int(round(dur * rate))
        start, tempo = planner.propose(seg, take_len)
        out.append(planner.commit(idx, start, tempo, estimated_length(take_len, tempo)))
    return out
