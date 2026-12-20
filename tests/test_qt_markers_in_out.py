"""P2-5a (T-Q9, part): markers (M), In / Out (I, O) on the ruler and lanes, and the editing
keys from the registry (S, Delete, Shift+Delete) now bound in the editor."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402

from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt.theme import tokens  # noqa: E402
from src.ui_qt.timeline import scale, snapping as SN  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = timecode.US_PER_S


# ------------------------------------------------------------------ core (no display)


def test_toggle_marker_adds_sorts_and_removes_nearby():
    p = F.design_project()
    p = T.toggle_marker(p, 30 * S)
    p = T.toggle_marker(p, 10 * S)
    assert [m.t_us for m in p.timeline.markers] == [10 * S, 30 * S]
    assert len({m.id for m in p.timeline.markers}) == 2
    p = T.toggle_marker(p, 30 * S + 20_000, within_us=50_000)        # near the 30 s one: removed
    assert [m.t_us for m in p.timeline.markers] == [10 * S]
    p = T.toggle_marker(p, -5)
    assert p.timeline.markers[0].t_us == 0
    q = T.remove_marker(p, p.timeline.markers[0].id)
    assert [m.t_us for m in q.timeline.markers] == [10 * S]
    with pytest.raises(T.TimelineError):
        T.remove_marker(q, "mk_99")
    assert T.Project.from_dict(q.to_dict()).timeline.markers[0].t_us == 10 * S


def test_in_and_out_points_stay_ordered():
    p = F.design_project()
    p = T.set_in_point(p, 10 * S)
    p = T.set_out_point(p, 40 * S)
    assert (p.timeline.in_us, p.timeline.out_us) == (10 * S, 40 * S)
    q = T.set_in_point(p, 50 * S)                                     # past Out: Out cleared
    assert (q.timeline.in_us, q.timeline.out_us) == (50 * S, None)
    q = T.set_out_point(p, 5 * S)                                     # before In: In cleared
    assert (q.timeline.in_us, q.timeline.out_us) == (None, 5 * S)
    q = T.set_in_point(p, None)
    assert (q.timeline.in_us, q.timeline.out_us) == (None, 40 * S)
    assert T.Project.from_dict(p.to_dict()).timeline.out_us == 40 * S


# ------------------------------------------------------------------ in the editor


@pytest.fixture
def win(qapp, qtbot, store):
    w = make_window(qapp, qtbot, store, F.design_project(draft=8))
    lanes = w.timeline.lanes
    lanes.set_zoom(scale.fit_pps(90 * S, lanes.lanes_width()), 0)
    lanes.view.horizontalScrollBar().setValue(0)
    qapp.processEvents()
    return w


def px(widget, x, y):
    return QColor(widget.grab().toImage().pixel(int(x), int(y))).name().upper()


def test_m_adds_a_marker_drawn_on_ruler_and_lanes_and_m_again_removes_it(win, qapp):
    lanes = win.timeline.lanes
    win.seek(30 * S)
    assert win.shortcuts.trigger("marker", "M")
    assert [m.t_us for m in win.doc.project.timeline.markers] == [30 * S]
    assert lanes.markers == [30 * S] and len(lanes.marker_items) == 1
    line = lanes.marker_items[0]
    assert line.x() == round(scale.x_for(30 * S, lanes.pps))
    win.seek(60 * S)                                          # move the playhead off the marker
    qapp.processEvents()
    x = lanes.view_x(30 * S)
    h = lanes.ruler.height()
    assert px(lanes.ruler, int(round(x)), h - 4) == tokens.color("accent")            # the triangle
    vp_pt = lanes.view.mapFromScene(QPointF(line.x(), 30))
    assert px(lanes.view.viewport(), vp_pt.x(), 150) == tokens.color("accent")      # the line
    # a marker is a snap target (P2-2)
    assert SN.Target(30 * S, SN.MARKER) in SN.targets(lanes.model, None, lanes.markers)
    win.seek(30 * S + scale.us_for(2, lanes.pps))             # within 4 px: M removes it
    win.shortcuts.trigger("marker", "M")
    assert win.doc.project.timeline.markers == [] and lanes.marker_items == []
    win.doc.undo()
    assert len(win.doc.project.timeline.markers) == 1


def test_i_and_o_set_the_range_shown_on_the_ruler(win, qapp):
    lanes = win.timeline.lanes
    win.seek(10 * S)
    win.shortcuts.trigger("in_out", "I")
    win.seek(40 * S)
    win.shortcuts.trigger("in_out", "O")
    tl = win.doc.project.timeline
    assert (tl.in_us, tl.out_us) == (10 * S, 40 * S) and (lanes.in_us, lanes.out_us) == (10 * S, 40 * S)
    win.seek(70 * S)
    qapp.processEvents()
    ruler = lanes.ruler
    inside = QColor(px(ruler, lanes.view_x(25 * S), 4))
    outside = QColor(px(ruler, lanes.view_x(55 * S), 4))
    assert outside.name().upper() == tokens.COLORS["bg.panel"]
    assert inside != outside and inside.blue() > outside.blue()     # the accent tint
    assert len(win.doc.stack) >= 2
    win.doc.undo()                                            # each key is its own step
    assert win.doc.project.timeline.out_us is None and win.doc.project.timeline.in_us == 10 * S
    win.doc.redo()
    win.seek(10 * S)                                          # I again on the same spot clears In
    win.shortcuts.trigger("in_out", "I")
    assert win.doc.project.timeline.in_us is None and win.doc.project.timeline.out_us == 40 * S
    assert ruler.in_out_span() == (lanes.view_x(0), lanes.view_x(40 * S))


def test_editing_keys_are_bound(win):
    lanes = win.timeline.lanes
    win.seek(10 * S)
    assert win.shortcuts.trigger("split", "S")
    assert len(win.doc.project.timeline.video.clips) == 3
    # Delete needs a selection: nothing selected, nothing deleted
    assert lanes.selected_kind == ""
    win.shortcuts.trigger("delete", "Delete")
    assert len(win.doc.project.timeline.video.clips) == 3
    lanes.select_clip("video", "c_1")                         # 00:00-00:10 after the split
    win.shortcuts.trigger("delete", "Delete")
    assert [c.id for c in win.doc.project.timeline.video.clips] != [] and \
        all(c.id != "c_1" for c in win.doc.project.timeline.video.clips)
    win.doc.undo()
    lanes.select_clip("video", "c_1")
    win.shortcuts.trigger("ripple_delete", "Shift+Delete")
    clips = sorted(win.doc.project.timeline.video.clips, key=lambda c: c.start_us)
    assert clips[0].start_us == 0 and clips[0].id != "c_1"    # the rest moved left
    assert win.toasts.visible().text == "បានលុប និងបង្រួមចន្លោះ (Ripple Delete)"


def test_marker_keys_do_nothing_without_media(qapp, qtbot, store):
    w = make_window(qapp, qtbot, store)
    w.shortcuts.trigger("marker", "M")
    w.shortcuts.trigger("in_out", "I")
    assert w.doc.project.timeline.markers == [] and w.doc.project.timeline.in_us is None
    assert not w.doc.stack.can_undo
