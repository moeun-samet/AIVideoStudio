"""Phase 0a-2: timecodes keep hundredths of a second (bug F3: they were rounded to whole seconds)."""
import re

import pytest

from src.services.narration_layout import plan_layout, subtitle_timecodes
from src.services.subtitle_cues import build_cues
from src.services.video_processor import generate_ass_file
from src.utils.script_utils import (
    format_sec_timecode, format_timecode_precise, parse_timecode_input, parse_timecode_sec, polish_script_data,
)

RATE = 24000


def _script():
    """Three lines whose audio starts at 0, 3.40 s and 7.75 s. (In 0a-2 these starts came from takes
    pushing the next line; since 0a-3 such takes are fitted instead, so the starts are set directly.)"""
    segments = [
        {"start": "00:00", "end": "00:03.40", "text": "សួស្តី បងប្អូន"},
        {"start": "00:03.40", "end": "00:07.75", "text": "ថ្ងៃនេះ យើង នឹង បង្ហាញ"},
        {"start": "00:07.75", "end": "00:10", "text": "អរគុណ"},
    ]
    takes_s = [3.0, 4.0, 2.0]
    return segments, takes_s


def _synced_segments():
    segments, takes_s = _script()
    placements = plan_layout(segments, takes_s, RATE, 12.0)
    synced = [dict(s) for s in segments]
    for p in placements:
        synced[p.index]["start"], synced[p.index]["end"] = subtitle_timecodes(p)
    return placements, synced


def test_placements_start_at_fractional_times():
    placements, _ = _synced_segments()
    assert [round(p.start_s, 3) for p in placements] == [0.0, 3.4, 7.75]
    assert all(p.tempo == 1.0 for p in placements)


def test_subtitle_cue_starts_with_its_audio_within_10ms():
    placements, synced = _synced_segments()
    first_cue = {}
    for cue in build_cues(synced):
        first_cue.setdefault(cue.segment_index, cue)
    for p in placements:
        assert abs(first_cue[p.index].start_s - p.start_s) <= 0.010, (p.index, first_cue[p.index].start_s, p.start_s)


def test_ass_events_start_with_their_audio(tmp_path):
    _, synced = _synced_segments()
    out = tmp_path / "subs.ass"
    generate_ass_file(synced, str(out), karaoke_highlight=False)
    starts = re.findall(r"^Dialogue: 0,(\d+:\d\d:\d\d\.\d\d),", out.read_text(encoding="utf-8"), re.M)
    assert "0:00:03.40" in starts and "0:00:07.75" in starts, starts


# --- formatter, input parser and script polishing ---------------------------------------------

@pytest.mark.parametrize("sec, text", [
    (0, "00:00"), (3.4, "00:03.40"), (7.75, "00:07.75"), (59.996, "01:00"), (61.006, "01:01.01"),
    (3599.99, "59:59.99"), (6000.5, "100:00.50"), (-2, "00:00"), (12.004, "00:12"),
])
def test_format_timecode_precise(sec, text):
    assert format_timecode_precise(sec) == text


def test_precise_round_trips_through_every_parser():
    for cs in range(0, 360000, 7):
        sec = cs / 100
        text = format_timecode_precise(sec)
        assert abs(parse_timecode_sec(text) - sec) < 1e-6
        assert abs(parse_timecode_input(text) - sec) < 1e-6


def test_prompt_formatter_still_whole_seconds():
    assert format_sec_timecode(3.4) == "00:03"


@pytest.mark.parametrize("text, sec", [
    ("3", 3.0), ("3.4", 3.4), ("3,4", 3.4), ("00:03.40", 3.4), ("1:05", 65.0), ("1:05.5", 65.5),
    ("1:00:00.25", 3600.25), (" 02:07.75 ", 127.75), ("90", 90.0),
])
def test_parse_timecode_input_accepts(text, sec):
    assert parse_timecode_input(text) == pytest.approx(sec)


@pytest.mark.parametrize("text", ["", "abc", "1:60", "1:75:00", "-3", "1::2", "00:03.4.5", "3s"])
def test_parse_timecode_input_rejects(text):
    assert parse_timecode_input(text) is None


def test_polish_keeps_hundredths():
    data = {"segments": [
        {"start": "00:00", "end": "00:03.5", "text": "សួស្តី"},
        {"start": "00:03.5", "end": "00:07.25", "text": "ថ្ងៃនេះ"},
        {"start": "00:07.25", "end": "00:37.23", "text": "អរគុណ"},
    ]}
    segs = polish_script_data(data, 37.23)["segments"]
    assert [(s["start"], s["end"]) for s in segs] == [
        ("00:00", "00:03.50"), ("00:03.50", "00:07.25"), ("00:07.25", "00:37.23")]



class _FakeEntry:
    def __init__(self, text):
        self.text = text

    def get(self):
        return self.text

    def delete(self, *_):
        self.text = ""

    def insert(self, _, value):
        self.text = value


def _edit_timecodes(start_text, end_text, seg=None):
    """Run StudioTab._on_segment_timecode_changed on a stand-in object (no Tk window needed)."""
    from types import SimpleNamespace
    from src.ui.components.studio_tab import StudioTab

    seg = seg or {"start": "00:01", "end": "00:04", "text": "x"}
    fake = SimpleNamespace(active_segment_index=0, segments_data=[seg], segment_row_tc_labels=[],
                           entry_seg_start=_FakeEntry(start_text), entry_seg_end=_FakeEntry(end_text))
    StudioTab._on_segment_timecode_changed(fake)
    return seg, fake


def test_timecode_fields_accept_hundredths_and_normalise():
    seg, fake = _edit_timecodes("3.4", "0:07,75")
    assert (seg["start"], seg["end"]) == ("00:03.40", "00:07.75")
    assert (fake.entry_seg_start.text, fake.entry_seg_end.text) == ("00:03.40", "00:07.75")


def test_timecode_fields_put_back_the_old_value_on_bad_input():
    seg, fake = _edit_timecodes("abc", "1:75")
    assert (seg["start"], seg["end"]) == ("00:01", "00:04")
    assert (fake.entry_seg_start.text, fake.entry_seg_end.text) == ("00:01", "00:04")
