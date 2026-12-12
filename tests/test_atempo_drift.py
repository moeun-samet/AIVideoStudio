"""Phase 0a-3: atempo fit is measured from the pushed start (bug F5: it used the original slot,
so every push shortened the real room without raising the tempo, and lateness built up)."""
from src.services.narration_layout import GAP_S, MAX_TEMPO, fit_tempo, parse_timecode_s, plan_layout

RATE = 24000


def _script(count=5, slot_s=4.0):
    return [{"start": f"00:{int(i * slot_s):02d}", "end": f"00:{int((i + 1) * slot_s):02d}", "text": f"ឃ្លា {i + 1}"}
            for i in range(count)]


def test_takes_10pct_over_their_slot_do_not_drift():
    segments = _script()
    placements = plan_layout(segments, [4.4] * 5, RATE, 30.0)
    assert len(placements) == 5
    for p, nxt in zip(placements, segments[1:]):
        assert p.end_s <= parse_timecode_s(nxt["start"]) - GAP_S + 1e-3, (p.index, p.end_s)
    assert all(p.tempo <= MAX_TEMPO for p in placements)
    last = placements[-1]
    assert abs(last.start_s - parse_timecode_s(segments[-1]["start"])) < 1e-3, f"segment 5 starts {last.start_s:.3f}s"


def test_old_rule_drifted_more_than_one_second():
    """Records the bug: with the pre-0a-3 rule, segment 5 of the same script started over 1 s late."""
    from test_narration_layout import _legacy_layout

    segments = _script()
    old = _legacy_layout(segments, [int(4.4 * RATE)] * 5, RATE, 30.0)
    assert old[-1]["start"] / RATE - 16.0 > 1.0


def test_small_overruns_are_fitted_so_the_next_line_starts_on_time():
    # 4.0 s takes in 4 s slots overrun the room (slot minus the 40 ms gap) by 1%
    segments = [{"start": "00:00", "end": "00:04", "text": "ក"},
                {"start": "00:04", "end": "00:08", "text": "ខ"},
                {"start": "00:08", "end": "00:12", "text": "គ"}]
    p1, p2, p3 = plan_layout(segments, [4.0, 4.0, 2.0], RATE, 20.0)
    assert p1.tempo == p2.tempo == 1.013  # 4.00 / (3.96 - 0.01 margin), rounded up
    assert p1.end_s <= 4.0 - GAP_S and p2.end_s <= 8.0 - GAP_S
    assert (p2.start_s, p3.start_s) == (4.0, 8.0)


def test_a_late_start_shrinks_the_room():
    # line 1 cannot fit even at 1.35x, so line 2 starts late and gets less room
    segments = [{"start": "00:00", "end": "00:02", "text": "ក"},
                {"start": "00:02", "end": "00:06", "text": "ខ"},
                {"start": "00:06", "end": "00:09", "text": "គ"}]
    p1, p2, p3 = plan_layout(segments, [3.0, 3.8, 1.0], RATE, 20.0)
    assert p1.tempo == MAX_TEMPO and p2.start_s > 2.0
    assert p2.end_s <= 6.0 - GAP_S + 1 / RATE
    assert p3.start_s == 6.0


def test_fit_tempo():
    assert fit_tempo(100, 100) == 1.0
    assert fit_tempo(1002, 1000) == 1.002      # any overrun is fitted
    assert fit_tempo(1000, 900) == 1.112       # 1.1111 rounded up, never under-speeds
    assert fit_tempo(1000, 500) == MAX_TEMPO   # capped
    assert fit_tempo(1000, 0) == MAX_TEMPO
    assert fit_tempo(1000, -50) == MAX_TEMPO


def test_real_atempo_overrun_does_not_delay_the_next_line():
    """ffmpeg's atempo output was measured up to 4.5 ms longer than the estimate. The mixer commits
    the real length, so a fitted take aims 10 ms short and the next line still starts on time."""
    from src.services.narration_layout import LayoutPlanner, estimated_length, master_length

    segments = [{"start": "00:00", "end": "00:04", "text": "ក"}, {"start": "00:04", "end": "00:08", "text": "ខ"}]
    planner = LayoutPlanner(RATE, master_length(10.0, RATE))
    take = int(4.4 * RATE)
    start, tempo = planner.propose(segments[0], take, segments[1])
    real_len = estimated_length(take, tempo) + int(0.0045 * RATE)
    planner.commit(0, start, tempo, real_len)
    start2, _ = planner.propose(segments[1], RATE)
    assert start2 == 4 * RATE


def test_fit_tempo_margin():
    assert fit_tempo(1000, 1000, margin=50) == 1.0   # fits: no stretch, no margin
    assert fit_tempo(1010, 1000, margin=50) == 1.064  # 1010 / 950, rounded up
    assert fit_tempo(1000, 40, margin=50) == MAX_TEMPO
