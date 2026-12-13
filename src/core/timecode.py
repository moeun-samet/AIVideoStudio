"""
The app's one time converter (plan 2.1, 3.1). Time is integer microseconds (`*_us`) in the
model; the UI and v1 projects use timecode strings.

    parse("01:02.5")        -> 62_500_000          v1 data and anything lenient; None if unreadable
    parse_or("bad", 0)      -> 0
    parse_input("75:00")    -> None                what a user typed: seconds/minutes below 60
    format_cc(62_500_000)   -> "01:02.50"          MM:SS.cc, or MM:SS when the hundredths are 0
    format_cc(62_500_000, always_cc=True)          "01:02.50" even for whole seconds
    format_whole(62_500_000)-> "01:03"             whole seconds, for prompts and short labels
    s_to_us / us_to_s, frame_to_us / us_to_frame / snap_to_frame

Strings are parsed digit by digit, never through float, so "3.4" is exactly 3_400_000 µs.
Accepted forms: SS, SS.f, MM:SS, MM:SS.f, HH:MM:SS, HH:MM:SS.f, with "," allowed as the
decimal mark and surrounding spaces ignored. Only the last field may have a fraction; digits
past the sixth are rounded. Minutes are not limited to two digits ("75:10" is 75 min 10 s):
v1 projects and Gemini output use that form for long videos.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

US_PER_S = 1_000_000
US_PER_CS = 10_000

_TC_RE = re.compile(r"^\s*(?:(\d+):)?(?:(\d+):)?(\d+)(?:[.,](\d*))?\s*$")


def _fraction_us(digits: str) -> int:
    """'5' -> 500_000, '1234567' -> 123_457 (round half up at the 7th digit)."""
    if not digits:
        return 0
    head = int((digits + "000000")[:6])
    if len(digits) > 6 and digits[6] >= "5":
        head += 1
    return head


def _split(text: str):
    m = _TC_RE.match(text)
    if not m:
        return None
    a, b, sec, frac = m.groups()
    if b is not None:  # HH:MM:SS
        return int(a), int(b), int(sec), frac or ""
    if a is not None:  # MM:SS
        return 0, int(a), int(sec), frac or ""
    return 0, 0, int(sec), frac or ""


def _compose(h: int, m: int, s: int, frac: str) -> int:
    return ((h * 60 + m) * 60 + s) * US_PER_S + _fraction_us(frac)


def s_to_us(seconds: float) -> int:
    """Seconds (float) to microseconds, rounded to the nearest µs."""
    return int(round(float(seconds) * US_PER_S))


def us_to_s(us: int) -> float:
    return us / US_PER_S


def parse(value: Any) -> Optional[int]:
    """Microseconds from a timecode string or a number of seconds; None if it cannot be read.

    Lenient: this reads v1 projects, Gemini output and old saved segments. Negative, NaN and
    infinite values are refused (None)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or value < 0:
            return None
        return s_to_us(value)
    parts = _split(str(value))
    if parts is None:
        return None
    return _compose(*parts)


def parse_or(value: Any, default_us: int = 0) -> int:
    got = parse(value)
    return default_us if got is None else got


def parse_input(text: Any) -> Optional[int]:
    """A timecode typed by the user; None when it is not valid.

    Stricter than parse(): seconds must be below 60 when minutes are given, and minutes below
    60 when hours are given. Plain seconds ("75", "75.5") are allowed."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return parse(text)
    parts = _split(str(text or ""))
    if parts is None:
        return None
    h, m, s, frac = parts
    has_minutes = ":" in str(text)
    has_hours = str(text).count(":") == 2
    if has_minutes and s >= 60:
        return None
    if has_hours and m >= 60:
        return None
    return _compose(h, m, s, frac)


def format_cc(us: int, always_cc: bool = False) -> str:
    """MM:SS.cc rounded to the nearest hundredth; MM:SS when the hundredths are zero unless
    always_cc. Negative values show as 00:00. Minutes grow past 59 (no hours field)."""
    total_cs = max(0, (int(us) + US_PER_CS // 2) // US_PER_CS)
    minutes, rest = divmod(total_cs, 6000)
    seconds, cs = divmod(rest, 100)
    if cs or always_cc:
        return f"{minutes:02d}:{seconds:02d}.{cs:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def format_whole(us: int) -> str:
    """MM:SS rounded to whole seconds (half up)."""
    total = max(0, (int(us) + US_PER_S // 2) // US_PER_S)
    return f"{total // 60:02d}:{total % 60:02d}"


# ------------------------------------------------------------------ frames (plan 3.1)
def frame_to_us(n: int, fps_num: int, fps_den: int = 1) -> int:
    """Start time of frame n: round(n * 1e6 * den / num), exactly, in integers."""
    num = n * US_PER_S * fps_den
    return (2 * num + fps_num) // (2 * fps_num)


def us_to_frame(us: int, fps_num: int, fps_den: int = 1) -> int:
    """Index of the frame nearest to `us` (half up)."""
    num = us * fps_num
    den = US_PER_S * fps_den
    return (2 * num + den) // (2 * den)


def snap_to_frame(us: int, fps_num: int, fps_den: int = 1) -> int:
    """`us` moved to the start of the nearest frame."""
    return frame_to_us(us_to_frame(us, fps_num, fps_den), fps_num, fps_den)
