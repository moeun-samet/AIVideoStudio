"""Timeline zoom and ruler maths (no Qt). Zoom is pixels per second; the toolbar slider
(0-100) maps to it on a log scale so each step feels the same at any zoom."""
import math
from typing import Tuple

from src.core import timecode

MIN_PPS = 0.5                 # a 40-minute video fits in about 1200 px
MAX_PPS = 400.0               # 6-7 px per frame at 60 fps
SLIDER_MAX = 100
KEY_STEP = 10                 # slider steps per +/- key press
WHEEL_STEP = KEY_STEP / 2     # slider steps per wheel notch
EMPTY_SPAN_US = 90_000_000    # the empty ruler shows 0:00-1:30 like the design
MAJOR_STEPS_S = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)
MIN_MAJOR_PX = 80
END_PAD_PX = 120              # room after the last clip when zoomed in


def clamp_pps(pps: float) -> float:
    return min(MAX_PPS, max(MIN_PPS, float(pps)))


def pps_for_slider(value: int) -> float:
    v = min(SLIDER_MAX, max(0, int(value)))
    return MIN_PPS * (MAX_PPS / MIN_PPS) ** (v / SLIDER_MAX)


def slider_for_pps(pps: float) -> int:
    return int(round(math.log(clamp_pps(pps) / MIN_PPS) / math.log(MAX_PPS / MIN_PPS) * SLIDER_MAX))


def zoom_ratio(slider_steps: float) -> float:
    """The factor that moves the zoom by `slider_steps` slider units."""
    return (MAX_PPS / MIN_PPS) ** (slider_steps / SLIDER_MAX)


def fit_pps(span_us: int, width_px: float) -> float:
    """The zoom that shows [0, span] across width_px (used by Fit and the empty ruler)."""
    span_s = max(span_us, timecode.US_PER_S) / timecode.US_PER_S
    return clamp_pps(max(width_px - 1, 1) / span_s)


def x_for(us: int, pps: float) -> float:
    return us * pps / timecode.US_PER_S


def us_for(x: float, pps: float) -> int:
    return int(round(x * timecode.US_PER_S / pps))


def tick_steps(pps: float) -> Tuple[int, int]:
    """(major, minor) tick spacing in µs: the smallest step from MAJOR_STEPS_S whose major
    ticks are at least MIN_MAJOR_PX apart; minor ticks halve it (10 s / 5 s on the
    design's 90 s ruler)."""
    for step in MAJOR_STEPS_S:
        if step * pps >= MIN_MAJOR_PX:
            return step * timecode.US_PER_S, step * timecode.US_PER_S // 2
    step = MAJOR_STEPS_S[-1]
    return step * timecode.US_PER_S, step * timecode.US_PER_S // 2


def ruler_label(us: int) -> str:
    return timecode.format_whole(us)
