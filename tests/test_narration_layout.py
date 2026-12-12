"""Golden and property tests for the narration layout maths.

`_legacy_layout` is a line-for-line transcription of the placement arithmetic in the mixer loop of
`StudioTab` (studio_tab.py at 8d157a3, lines 3995-4082), with the audio I/O replaced by sample
counts. In 0a-1 the golden JSON was generated from it, and the extracted module matched it exactly.

Golden file history (each change is intended and made in the PR named):
- 0a-1: legacy behaviour.
- 0a-3: a take's room runs to the next line's desired start (capped at the video end) instead of
  its own slot, so pushes no longer build up. The last line keeps the legacy rule.
- 0a-4 will change the last line (past-end overflow).
"""
import json
import random

import pytest

from conftest import check_golden
from src.services.narration_layout import (
    MAX_TEMPO, LayoutPlanner, Placement, atempo_arg, estimated_length, master_length,
    parse_timecode_s, plan_layout,
)

RATE = 24000


def _legacy_parse(tc_val) -> float:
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


def _fitted_len(n: int, fit_ratio: float) -> int:
    """Model of the ffmpeg atempo output length for `atempo={fit_ratio:.3f}`."""
    return int(round(n / float(f"{fit_ratio:.3f}")))


def _legacy_layout(segments, take_lens, rate, v_duration):
    """Transcription of the legacy mixer loop. Returns one dict per placed or skipped take."""
    total_samples = max(int(v_duration * rate), rate)
    master_len = total_samples
    valid_segs = [(idx, seg) for idx, seg in enumerate(segments) if seg.get("text", "").strip()]
    out = []
    prev_end_sample = 0
    gap_samples = int(0.04 * rate)
    for idx, s in valid_segs:
        n = take_lens[idx]
        if n is None:
            continue
        desired_start = int(_legacy_parse(s.get("start", "00:00")) * rate)
        if prev_end_sample == 0:
            actual_start = desired_start
        else:
            actual_start = max(desired_start, prev_end_sample + gap_samples)
        seg_end_sec = _legacy_parse(s.get("end", "00:00"))
        seg_start_sec = _legacy_parse(s.get("start", "00:00"))
        slot_budget = max(int((seg_end_sec - seg_start_sec) * rate), int(1.4 * rate))
        if seg_end_sec <= seg_start_sec:
            slot_budget = n
        avail_room = max(slot_budget, min(master_len - actual_start, int(slot_budget * 1.06)))
        tempo = 1.0
        if n > avail_room and avail_room > rate:
            fit_ratio = min(1.35, n / float(avail_room))
            if fit_ratio >= 1.03:
                tempo = fit_ratio
                n = _fitted_len(n, fit_ratio)
        if actual_start < master_len:
            end_samples = min(master_len, actual_start + n)
            prev_end_sample = end_samples
            sub_start = actual_start / float(rate)
            sub_end = max((actual_start / float(rate)) + 0.8, end_samples / float(rate))
            out.append(dict(index=idx, start=actual_start, tempo=tempo, length=n, end=end_samples,
                            cut=actual_start + n - end_samples, placed=True,
                            sub_start=sub_start, sub_end=sub_end))
        else:
            out.append(dict(index=idx, start=actual_start, tempo=tempo, length=n, end=actual_start,
                            cut=n, placed=False, sub_start=None, sub_end=None))
    return out


def _drift_segments(count=5, slot_s=4.0):
    return [{"start": f"00:{int(i * slot_s):02d}", "end": f"00:{int((i + 1) * slot_s):02d}", "text": f"ឃ្លា {i + 1}"}
            for i in range(count)]


def _layout_cases(khmer_segments):
    """(segments, take durations in seconds or None, video duration in seconds)."""
    return {
        # fit, empty line, zero-length slot, overflow, last line past the video end
        "khmer_fixture": (khmer_segments, [3.1, 9.0, None, 7.5, 1.2, 4.0, 6.2, 9.5, 2.0], 40.0),
        # every take 10% over its 4 s slot: the drift case 0a-3 fixes
        "drift_10pct": (_drift_segments(), [4.4] * 5, 30.0),
        # video shorter than the script: later takes start past the end
        "short_video": (khmer_segments, [3.1, 9.0, None, 7.5, 1.2, 4.0, 6.2, 9.5, 2.0], 12.0),
        # takes much shorter than their slots: no push, no fit
        "short_takes": (khmer_segments, [1.0, 2.0, None, 1.5, 0.5, 1.0, 1.0, 2.0, 0.9], 45.0),
    }


def _to_samples(durations):
    return [None if d is None else int(round(d * RATE)) for d in durations]


def _serialise(rows):
    def fmt(v):
        return round(v, 6) if isinstance(v, float) else v
    return json.dumps([{k: fmt(v) for k, v in r.items()} for r in rows], ensure_ascii=False, indent=1) + "\n"


# --- the module against the golden files and the legacy rule ---------------------------------

def _rows_from_placements(placements):
    rows = []
    for p in placements:
        sub = p.subtitle_span_s() if p.placed else (None, None)
        rows.append(dict(index=p.index, start=p.start, tempo=p.tempo, length=p.length, end=p.end,
                         cut=p.cut, placed=p.placed, sub_start=sub[0], sub_end=sub[1]))
    return rows


@pytest.mark.parametrize("case", ["khmer_fixture", "drift_10pct", "short_video", "short_takes"])
def test_plan_layout_matches_golden(case, khmer_segments):
    segments, durations, video_s = _layout_cases(khmer_segments)[case]
    placements = plan_layout(segments, durations, RATE, video_s)
    check_golden(f"layout_{case}.json", _serialise(_rows_from_placements(placements)))


def _random_script(rng):
    t = 0.0
    segs, lens = [], []
    for _ in range(rng.randint(1, 12)):
        t += rng.choice([0.0, 0.0, rng.uniform(0, 3)])
        slot = rng.choice([0.0, rng.uniform(0.3, 1.5), rng.uniform(1.5, 8)])
        text = rng.choice(["ឃ្លា", "  ", "សួស្តី បងប្អូន"])
        segs.append({"start": f"{t:.2f}", "end": f"{t + slot:.2f}", "text": text})
        lens.append(rng.choice([None, int(rng.uniform(0.2, 1.6) * max(slot, 1.0) * RATE)]))
        t += slot
    return segs, lens, rng.uniform(1, t + 5)


def _run_planner(segs, lens, video_s):
    """Drive LayoutPlanner the way the mixer does (next line = next line with text)."""
    planner = LayoutPlanner(RATE, master_length(video_s, RATE))
    spoken = [(i, s) for i, s in enumerate(segs) if s["text"].strip()]
    got = []
    for pos, (idx, seg) in enumerate(spoken):
        if lens[idx] is None:
            continue
        nxt = spoken[pos + 1][1] if pos + 1 < len(spoken) else None
        start, tempo = planner.propose(seg, lens[idx], nxt)
        got.append((planner.commit(idx, start, tempo, estimated_length(lens[idx], tempo)), seg, nxt))
    return got


def test_last_line_keeps_the_legacy_rule_on_random_scripts():
    rng = random.Random(20261212)
    for _ in range(2000):
        segs, lens, video_s = _random_script(rng)
        seg, n = segs[-1], lens[-1] or RATE
        seg = dict(seg, text="ឃ្លា")
        got = [p for p, _, _ in _run_planner([seg], [n], video_s)]
        assert _rows_from_placements(got) == _legacy_layout([seg], [n], RATE, video_s)


def test_layout_invariants_on_random_scripts():
    rng = random.Random(20261213)
    gap = int(0.04 * RATE)
    for _ in range(2000):
        segs, lens, video_s = _random_script(rng)
        prev_end = None
        for p, seg, nxt in _run_planner(segs, lens, video_s):
            assert 1.0 <= p.tempo <= MAX_TEMPO
            desired = int(parse_timecode_s(seg["start"]) * RATE)
            assert p.start >= desired
            if prev_end is not None:
                assert p.start >= prev_end + gap
            if p.placed:
                prev_end = p.end
            if nxt is None or not p.placed:
                continue
            room = min(int(parse_timecode_s(nxt["start"]) * RATE) - gap, master_length(video_s, RATE)) - p.start
            if p.tempo == MAX_TEMPO:
                continue  # fastest allowed: may still overrun
            assert p.length <= room + 1  # ends before the next line (atempo rounding: 1 sample)


def test_commit_uses_the_rendered_length_for_the_next_start():
    planner = LayoutPlanner(RATE, master_length(20.0, RATE))
    a = {"start": "00:00", "end": "00:02", "text": "a"}
    b = {"start": "00:01", "end": "00:05", "text": "b"}
    start, tempo = planner.propose(a, 2 * RATE)
    planner.commit(0, start, tempo, 2 * RATE + 7)  # ffmpeg returned 7 samples more
    start_b, _ = planner.propose(b, RATE)
    assert start_b == 2 * RATE + 7 + int(0.04 * RATE)


def test_take_starting_past_video_end_is_not_placed_and_does_not_move_the_next():
    planner = LayoutPlanner(RATE, master_length(5.0, RATE))
    p = planner.commit(3, 6 * RATE, 1.0, RATE)
    assert not p.placed and p.cut == RATE and p.end == p.start
    assert planner.prev_end == 0


def test_placement_seconds_helpers():
    p = Placement(index=0, rate=RATE, start=RATE, tempo=1.0, length=RATE // 4, end=RATE + RATE // 4,
                  cut=RATE // 2, placed=True)
    assert (p.start_s, p.end_s, p.cut_s) == (1.0, 1.25, 0.5)
    assert p.subtitle_span_s() == (1.0, 1.8)  # at least 0.8 s


def test_helpers():
    assert master_length(0.2, RATE) == RATE
    assert atempo_arg(1.2129383) == "1.213"
    assert estimated_length(1000, 1.0) == 1000
    assert parse_timecode_s("01:02.5") == 62.5
    assert parse_timecode_s("1:00:00") == 3600.0
    assert parse_timecode_s("bad") == 0.0
