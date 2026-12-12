"""Phase 0a-4: narration past the video end is fitted, then any remainder is reported
(bug F6: it was cut off without a word)."""
import threading

import pytest

from src.services.narration_layout import MAX_TEMPO, cut_lines, cut_log_text, cut_warning_text, plan_layout

RATE = 24000


def test_last_line_3s_too_long_is_fitted_then_the_cut_is_reported():
    # 5.5 s of video left for an 8.5 s take: 1.35x gives 6.30 s, so 0.80 s is cut
    segments = [{"start": "00:00", "end": "00:04", "text": "សួស្តី"},
                {"start": "00:04.50", "end": "00:10", "text": "អរគុណ សម្រាប់ ការ ទស្សនា"}]
    p1, p2 = plan_layout(segments, [3.0, 8.5], RATE, 10.0)
    assert p2.tempo == MAX_TEMPO
    assert p2.cut_s == pytest.approx(0.8, abs=0.01)
    assert p2.end_s == 10.0
    text = cut_warning_text([p1, p2])
    assert text is not None and "02" in text and "0.80" in text


def test_last_line_that_fits_the_remaining_video_is_not_cut():
    # 5.5 s left, 6.5 s take: fitted at about 1.18x instead of running 1 s past the end
    segments = [{"start": "00:04.50", "end": "00:08", "text": "អរគុណ"}]
    (p,) = plan_layout(segments, [6.5], RATE, 10.0)
    assert 1.0 < p.tempo < MAX_TEMPO
    assert p.cut == 0 and p.end_s <= 10.0


def test_line_starting_after_the_video_end_is_reported_whole_and_not_sped_up():
    segments = [{"start": "00:00", "end": "00:04", "text": "ក"}, {"start": "00:12", "end": "00:14", "text": "ខ"}]
    p1, p2 = plan_layout(segments, [3.0, 2.0], RATE, 10.0)
    assert not p2.placed and p2.tempo == 1.0 and p2.cut_s == pytest.approx(2.0)
    text = cut_warning_text([p1, p2])
    assert "02" in text and "2.00" in text


def test_no_warning_when_nothing_is_cut():
    segments = [{"start": "00:00", "end": "00:04", "text": "ក"}]
    assert cut_warning_text(plan_layout(segments, [3.0], RATE, 10.0)) is None


def test_warning_and_log_list_every_cut_line_in_order(khmer_segments):
    # the Khmer fixture on a 40 s video: line 08 loses 0.29 s, line 09 starts after the end
    takes = [3.1, 9.0, None, 7.5, 1.2, 4.0, 6.2, 9.5, 2.0]
    placements = plan_layout(khmer_segments, takes, RATE, 40.0)
    text = cut_warning_text(placements)
    assert text.splitlines()[2:4] == [
        "• ឃ្លា 08: កាត់ 0.29s",
        "• ឃ្លា 09: កាត់ 2.00s (ទាំងមូល: ចាប់ផ្តើមក្រោយវីដេអូចប់)",
    ]
    assert "សរុប 2.29s" in text and "(Narration past video end)" in text
    assert cut_log_text(placements) == "Narration past video end will be cut: 08 0.29s, 09 2.00s (whole line)"
    assert [(c.line_no, c.whole) for c in cut_lines(placements)] == [(8, False), (9, True)]


def _fake_tab(answer=None, error=None):
    from types import SimpleNamespace

    def show(message):
        if error:
            raise error
        return answer

    return SimpleNamespace(after=lambda ms, fn: threading.Thread(target=fn).start(),
                           _show_cut_warning_dialog=show)


@pytest.mark.parametrize("answer", [True, False])
def test_confirm_from_the_worker_thread_waits_for_the_dialog(answer):
    from src.ui.components.studio_tab import StudioTab

    result = {}
    worker = threading.Thread(target=lambda: result.setdefault(
        "export", StudioTab._confirm_export_despite_cut(_fake_tab(answer=answer), "msg")))
    worker.start()
    worker.join(5)
    assert result["export"] is answer


def test_a_failing_dialog_counts_as_cancel():
    from src.ui.components.studio_tab import StudioTab

    result = {}
    worker = threading.Thread(target=lambda: result.setdefault(
        "export", StudioTab._confirm_export_despite_cut(_fake_tab(error=RuntimeError("no display")), "msg")))
    worker.start()
    worker.join(5)
    assert result["export"] is False
