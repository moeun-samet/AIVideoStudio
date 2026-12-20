"""P3-4: timing policies from the Segment inspector (Fit to slot, Push next, Allow overlap) as
the timeline shows them, the overflow hint, and the Issues popover (T-X3..T-X5 in the editor)."""
import pytest

pytest.importorskip("PySide6")

from src.core import segment_status as ss  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt import issues as I  # noqa: E402
from src.ui_qt.timeline import model  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = 1_000_000


@pytest.fixture
def win(qapp, qtbot, store):  # noqa: F811
    return make_window(qapp, qtbot, store, F.design_project())


def view(w, sid):
    return next(v for v in w.timeline.lanes.model.voice if v.segment == sid)


# ------------------------------------------------------------------ pure
def test_issues_list_overflow_and_errors_in_script_order():
    p = F.design_project()
    voices = model.build(p).voice
    issues = I.issues_for(p, voices)
    assert [(i.segment_id, i.kind) for i in issues] == [("s_6", "overflow")]
    assert issues[0].detail.startswith("+") and issues[0].detail.endswith("s")
    p = T.set_segment_error(p, ["s_2"], "edge offline")
    issues = I.issues_for(p, model.build(p).voice)
    assert [(i.segment_id, i.kind) for i in issues] == [("s_2", "error"), ("s_6", "overflow")]
    assert I.row_meta(issues[0]) == "#2 · 00:09 · បរាជ័យ"
    assert I.row_meta(issues[1]).startswith("#6 · 00:58 · លើសពេល · +")


# ------------------------------------------------------------------ policies (T-X3..X5)
def test_fit_flags_overflow_with_a_tail_and_the_inspector_hint(win):
    v6 = view(win, "s_6")
    assert v6.status == model.OVERFLOW and v6.tail_end_us is not None
    win.timeline.lanes.select_clip("voice", "v_6")
    insp = win.segment_inspector
    assert insp.policy.value() == "fit"
    assert not insp.overflow_hint.isHidden() and insp.overflow_hint.text().startswith("សំឡេងវែងជាងចន្លោះ +")
    assert insp.pill.text() == "លើសពេល (Overflow)"


def test_push_next_moves_the_following_take_and_clears_overflow(win):
    seven_before = view(win, "s_7").start_us
    win.timeline.lanes.select_clip("voice", "v_6")
    insp = win.segment_inspector
    insp.policy.button("push").click()
    assert win.doc.project.segment_by_id("s_6").timing_policy == "push"
    v6 = view(win, "s_6")
    assert v6.status == ss.READY and v6.tail_end_us is None
    assert insp.overflow_hint.isHidden()
    assert win.timeline.toolbar.issues.isHidden()
    # s_7 keeps "fit" but starts after s_6 only under its own push; its slot is unchanged
    assert view(win, "s_7").start_us == seven_before


def test_push_for_every_segment_shifts_the_next_take(win):
    win.doc.do(T.set_segments, [s.id for s in win.doc.project.segments], timing_policy="push", label="t")
    v6, v7 = view(win, "s_6"), view(win, "s_7")
    assert v7.audio_start_us > 72 * S                     # pushed past the end of #6
    assert v7.audio_start_us >= v6.end_us


def test_allow_overlap_plays_over_the_next_slot(win):
    win.timeline.lanes.select_clip("voice", "v_6")
    win.segment_inspector.policy.button("overlap").click()
    v6, v7 = view(win, "s_6"), view(win, "s_7")
    assert v6.status == ss.READY and v6.tail_end_us is None
    assert v6.end_us > v7.start_us                        # it runs into #7, summed in the mix
    assert v6.tempo == 1.0


def test_policy_change_is_undoable(win):
    win.timeline.lanes.select_clip("voice", "v_6")
    win.segment_inspector.policy.button("overlap").click()
    win.doc.undo()
    assert win.doc.project.segment_by_id("s_6").timing_policy is None
    assert view(win, "s_6").status == model.OVERFLOW
    assert win.segment_inspector.policy.value() == "fit"


# ------------------------------------------------------------------ Issues popover
def test_toolbar_issues_button_opens_the_popover_and_a_row_selects(win, qtbot):
    tb = win.timeline.toolbar
    assert not tb.issues.isHidden() and tb.issues.text() == "1 បញ្ហា"
    tb.issues.click()
    pop = win.issues_popover
    assert pop.isVisible()
    assert [r.issue.segment_id for r in pop.rows] == ["s_6"]
    assert pop.title.text() == "បញ្ហា (Issues) · 1"
    pop.rows[0].click()
    assert not pop.isVisible()
    assert win.timeline.lanes.selection == [("voice", "v_6")]
    assert win.timeline.lanes.playhead_us == view(win, "s_6").start_us
    assert win.segment_inspector.segment_id == "s_6"


def test_errors_join_the_issues(win):
    win.doc.apply_system(T.set_segment_error, ["s_2"], "edge offline")
    assert win.timeline.toolbar.issues.text() == "2 បញ្ហា"
    pop = win.open_issues(win.timeline.toolbar.issues)
    assert [r.issue.kind for r in pop.rows] == ["error", "overflow"]
    assert pop.rows[0].toolTip() == "edge offline"


def test_project_inspector_tile_opens_the_popover(win):
    win.project_inspector.issuesRequested.emit()
    assert win.issues_popover.isVisible()
    win.issues_popover.hide()


def test_no_issues_hides_the_button_and_the_popover_says_so(win):
    win.doc.do(T.set_segments, ["s_6"], timing_policy="overlap", label="t")
    assert win.timeline.toolbar.issues.isHidden()
    pop = win.open_issues(win.timeline.toolbar.status)
    assert pop.rows == [] and pop.empty.isVisibleTo(pop)
    pop.hide()
