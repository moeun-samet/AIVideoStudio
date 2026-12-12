"""
P0-2 / T-T1: one time converter, in integer microseconds (src/core/timecode.py), replacing the
app's three timecode parsers (F24). v1 `MM:SS`, `MM:SS.cc` and `HH:MM:SS` round-trip.
"""
import math
import re
from pathlib import Path

import pytest

from src.core import timecode as tc

ROOT = Path(__file__).resolve().parent.parent
S = 1_000_000


# ---------------------------------------------------------------- parse
@pytest.mark.parametrize("text, us", [
    ("00:03", 3 * S),
    ("00:03.4", 3_400_000),          # exact: no float on the way
    ("00:07.75", 7_750_000),
    ("01:02.12", 62_120_000),
    ("0:00:27", 27 * S),
    ("0:00:31.5", 31_500_000),
    ("1:02:03.5", 3723 * S + 500_000),
    ("33.25", 33_250_000),
    ("40", 40 * S),
    ("75:10", 4510 * S),             # v1 / Gemini minutes past 59
    (" 00:05,5 ", 5_500_000),        # comma decimal mark, spaces
    ("5.", 5 * S),
    ("00:00.0000005", 1),            # 7th digit rounds half up
    ("00:00.0000004", 0),
    ("00:00.123456789", 123_457),
    (3, 3 * S),
    (2.5, 2_500_000),
    (0, 0),
])
def test_parse(text, us):
    assert tc.parse(text) == us


@pytest.mark.parametrize("bad", [
    "", "   ", "abc", "1:2:3:4", "-1", "-00:05", "1.5:00", "1e3", "3:", ":30", ",5", "00:05 s",
    "nan", "inf", -1, -0.5, math.nan, math.inf, None, True, [], {},
])
def test_parse_refuses(bad):
    assert tc.parse(bad) is None
    assert tc.parse_or(bad, 123) == 123


# ---------------------------------------------------------------- strict input
@pytest.mark.parametrize("text, us", [
    ("75", 75 * S), ("75.5", 75_500_000), ("01:59", 119 * S), ("1:59:59.99", 7199_990_000),
    ("00:03,4", 3_400_000), (" 2 ", 2 * S), (4.25, 4_250_000),
])
def test_parse_input_accepts(text, us):
    assert tc.parse_input(text) == us


@pytest.mark.parametrize("text", ["00:75", "1:60:00", "00:60", "", "x", "-3", None, "1:2:3:4"])
def test_parse_input_refuses(text):
    assert tc.parse_input(text) is None


# ---------------------------------------------------------------- format
@pytest.mark.parametrize("us, text", [
    (0, "00:00"),
    (3 * S, "00:03"),
    (3_400_000, "00:03.40"),
    (62_120_000, "01:02.12"),
    (4510 * S, "75:10"),
    (3_404_999, "00:03.40"),
    (3_405_000, "00:03.41"),         # half up
    (59_995_000, "01:00"),           # carries into the minute
    (-5, "00:00"),
])
def test_format_cc(us, text):
    assert tc.format_cc(us) == text


def test_format_cc_always_shows_hundredths():
    assert tc.format_cc(3 * S, always_cc=True) == "00:03.00"
    assert tc.format_cc(261 * S, always_cc=True) == "04:21.00"


@pytest.mark.parametrize("us, text", [(0, "00:00"), (2_499_999, "00:02"), (2_500_000, "00:03"),
                                      (59_600_000, "01:00"), (-1, "00:00")])
def test_format_whole(us, text):
    assert tc.format_whole(us) == text


# ---------------------------------------------------------------- round trips
@pytest.mark.parametrize("v1", ["00:00", "00:03", "00:59", "01:00", "12:34", "75:10",
                                "00:03.40", "00:07.75", "01:02.12", "59:59.99"])
def test_v1_mmss_round_trips_exactly(v1):
    assert tc.format_cc(tc.parse(v1)) == v1


@pytest.mark.parametrize("v1, canonical", [("0:00:27", "00:27"), ("1:02:03", "62:03"),
                                           ("0:00:31.5", "00:31.50"), ("00:03.4", "00:03.40")])
def test_other_v1_forms_round_trip_through_the_canonical_form(v1, canonical):
    us = tc.parse(v1)
    assert tc.format_cc(us) == canonical
    assert tc.parse(canonical) == us


def test_every_hundredth_round_trips():
    for cs in range(0, 2 * 3600 * 100, 7):  # two hours, every 7th hundredth
        us = cs * 10_000
        assert tc.parse(tc.format_cc(us)) == us
        assert tc.parse_input(tc.format_cc(us, always_cc=True)) == us


def test_seconds_conversions():
    assert tc.s_to_us(3.4) == 3_400_000
    assert tc.s_to_us(0.0000005) in (0, 1)
    assert tc.us_to_s(7_750_000) == 7.75


# ---------------------------------------------------------------- frames (plan 3.1)
@pytest.mark.parametrize("num, den", [(30, 1), (25, 1), (60, 1), (30000, 1001), (24000, 1001)])
def test_frame_round_trip(num, den):
    for n in range(0, 20_000, 13):
        us = tc.frame_to_us(n, num, den)
        assert us == round(n * S * den / num)
        assert tc.us_to_frame(us, num, den) == n
        assert tc.snap_to_frame(us + 1, num, den) == us


def test_ntsc_frame_times():
    assert tc.frame_to_us(1, 30000, 1001) == 33_367
    assert tc.frame_to_us(30000, 30000, 1001) == 1001 * S
    assert tc.snap_to_frame(1_000_000, 30, 1) == 1_000_000
    assert tc.snap_to_frame(1_020_000, 30, 1) == 1_033_333


# ---------------------------------------------------------------- one converter (F24)
def test_old_helpers_delegate_to_timecode():
    from src.services.narration_layout import parse_timecode_s
    from src.utils.script_utils import (format_sec_timecode, format_timecode_precise,
                                        parse_timecode_input, parse_timecode_sec)
    for text in ("00:03.4", "0:00:27", "75:10", "33.25", "bad", "", "-1"):
        expect = tc.us_to_s(tc.parse_or(text, 0))
        assert parse_timecode_sec(text) == expect
        assert parse_timecode_s(text) == expect
    assert parse_timecode_input("00:75") is None and parse_timecode_input("00:03,4") == 3.4
    assert format_timecode_precise(3.4) == "00:03.40" and format_timecode_precise(3.0) == "00:03"
    assert format_sec_timecode(62.5) == "01:03"


def test_no_other_timecode_parser_in_src():
    """F24: splitting a timecode on ':' happens only in core/timecode.py."""
    offenders = []
    for path in (ROOT / "src").rglob("*.py"):
        if path.name == "timecode.py":
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"""\.split\(\s*["']:["']\s*\)""", text):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []
