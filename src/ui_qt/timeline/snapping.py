"""
Snapping for timeline drags (plan 7.5 P2-2; design editor-04). Pure maths over the timeline
model, so it is tested without a display.

Targets are the playhead, 00:00 and the timeline end, every clip edge on every track except
the clip being dragged, segment bounds (the subtitle spans) and markers. A drag snaps when an
edge comes within `SNAP_PX` screen pixels of a target; a moved clip tries both of its edges
and takes the nearer target. Holding Alt (Option) while dragging turns snapping off.
"""
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

from src.core import timecode
from src.ui_qt.timeline.model import TimelineModel

SNAP_PX = 8

PLAYHEAD, EDGE, SEGMENT, MARKER, BOUND = "playhead", "edge", "segment", "marker", "bound"
# when two targets are equally near, the earlier kind wins
_PRIORITY = {PLAYHEAD: 0, MARKER: 1, SEGMENT: 2, EDGE: 3, BOUND: 4}


@dataclass(frozen=True)
class Target:
    us: int
    kind: str


@dataclass(frozen=True)
class SnapResult:
    value_us: int                  # the snapped value (a move: the new start)
    target: Optional[Target]       # what it snapped to; None when nothing was near


def targets(m: TimelineModel, playhead_us: Optional[int] = None, markers: Iterable[int] = (),
            exclude: Tuple[str, str] = ("", "")) -> List[Target]:
    """Every snap target, sorted by time. `exclude` is the dragged clip as (kind, clip key);
    a voice clip's linked subtitle is excluded with it (they move together)."""
    kind_x, key_x = exclude
    seg_x = ""
    if kind_x == "voice":
        seg_x = next((v.segment for v in m.voice if v.clip_id == key_x), "")
    out: List[Target] = []
    if playhead_us is not None:
        out.append(Target(int(playhead_us), PLAYHEAD))
    out.append(Target(0, BOUND))
    if m.length_us > 0:
        out.append(Target(m.length_us, BOUND))
    for t in markers:
        out.append(Target(int(t), MARKER))
    for s in m.sub:
        if not (kind_x == "sub" and s.segment == key_x) and s.segment != seg_x:
            out += [Target(s.start_us, SEGMENT), Target(s.end_us, SEGMENT)]
    for v in m.voice:
        if not (kind_x == "voice" and v.clip_id == key_x):
            out += [Target(v.start_us, EDGE), Target(v.tail_end_us or v.end_us, EDGE)]
    for c in m.video:
        if not (kind_x == "video" and c.clip_id == key_x):
            out += [Target(c.start_us, EDGE), Target(c.end_us, EDGE)]
    return sorted(set(out), key=lambda t: (t.us, _PRIORITY[t.kind]))


def threshold_us(pps: float, px: float = SNAP_PX) -> int:
    """SNAP_PX screen pixels in microseconds at the current zoom."""
    return int(round(px * timecode.US_PER_S / max(1e-9, pps)))


def nearest(t_us: int, ts: Sequence[Target], within_us: int) -> Optional[Target]:
    best: Optional[Target] = None
    best_d = within_us + 1
    for t in ts:
        d = abs(t.us - t_us)
        if d < best_d or (d == best_d and best is not None and _PRIORITY[t.kind] < _PRIORITY[best.kind]):
            best, best_d = t, d
    return best if best_d <= within_us else None


def snap_edge(t_us: int, ts: Sequence[Target], within_us: int) -> SnapResult:
    """One edge (a trim): snapped to the nearest target within reach."""
    hit = nearest(t_us, ts, within_us)
    return SnapResult(hit.us if hit else int(t_us), hit)


def snap_move(start_us: int, length_us: int, ts: Sequence[Target], within_us: int) -> SnapResult:
    """A moved clip: its start or its end snaps, whichever is nearer a target. The result
    is the new start, never before 00:00."""
    a = nearest(start_us, ts, within_us)
    b = nearest(start_us + length_us, ts, within_us)
    da = abs(a.us - start_us) if a else None
    db = abs(b.us - (start_us + length_us)) if b else None
    if a is not None and (db is None or da <= db):
        return SnapResult(max(0, a.us), a)
    if b is not None and b.us - length_us >= 0:
        return SnapResult(b.us - length_us, b)
    return SnapResult(max(0, int(start_us)), None)


def chip_text(target_us: int) -> str:
    """The chip's main text: "Snap · 00:46.00"."""
    return f"Snap · {timecode.format_cc(target_us, always_cc=True)}"


def delta_text(delta_us: int) -> str:
    """How far the dragged edge moved from where it started: "(+1.00s)", "(-0.50s)"."""
    sign = "-" if delta_us < 0 else "+"
    return f"({sign}{abs(delta_us) / timecode.US_PER_S:.2f}s)"
