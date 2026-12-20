"""T-Q8 / T-U3 (P2-2): move and trim with snapping (design editor-04). Snap targets and the
maths without a display; then drags in the editor: snapping to the playhead, a marker and a
segment bound, the guide, chip and trim edge line while dragging, Alt and the Snap toggle
turning it off, Esc cancelling, a refused move putting the clip back, and one undo step per
drag."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import model, scale, snapping as SN  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = timecode.US_PER_S


# ------------------------------------------------------------------ maths (no display)


def test_targets_cover_every_kind_and_skip_the_dragged_clip():
    m = model.build(F.design_project(draft=8))
    ts = SN.targets(m, playhead_us=30 * S, markers=[40 * S])
    kinds = {t.kind for t in ts}
    assert kinds == {SN.PLAYHEAD, SN.BOUND, SN.MARKER, SN.SEGMENT, SN.EDGE}
    us = [t.us for t in ts]
    assert us == sorted(us) and 0 in us and m.length_us in us
    assert SN.Target(30 * S, SN.PLAYHEAD) in ts and SN.Target(40 * S, SN.MARKER) in ts
    assert SN.Target(46 * S, SN.SEGMENT) in ts and SN.Target(48 * S, SN.EDGE) in ts   # sub #5, clip A end
    # dragging voice #3 leaves out its own edges and its linked subtitle's
    v3 = next(v for v in m.voice if v.number == 3)
    ts = SN.targets(m, exclude=("voice", v3.clip_id))
    assert not any(t.kind == SN.SEGMENT and t.us in (20 * S, 32 * S) for t in ts)   # sub #3: 20-32 s
    assert SN.Target(v3.start_us, SN.EDGE) not in ts
    ts = SN.targets(m, exclude=("video", "c_1"))
    assert SN.Target(48 * S, SN.EDGE) in ts                              # clip B still starts there
    assert not any(t.us == 0 and t.kind == SN.EDGE for t in ts)


def test_threshold_nearest_and_priority():
    assert SN.threshold_us(100) == 80_000 and SN.threshold_us(10) == 800_000
    ts = [SN.Target(10 * S, SN.EDGE), SN.Target(10 * S, SN.PLAYHEAD), SN.Target(12 * S, SN.SEGMENT)]
    assert SN.nearest(10 * S + 50_000, ts, 80_000) == SN.Target(10 * S, SN.PLAYHEAD)
    assert SN.nearest(11 * S, ts, 80_000) is None
    assert SN.snap_edge(12 * S - 70_000, ts, 80_000) == SN.SnapResult(12 * S, SN.Target(12 * S, SN.SEGMENT))
    assert SN.snap_edge(11 * S, ts, 80_000) == SN.SnapResult(11 * S, None)
    assert SN.snap_edge(12 * S - 70_000, ts, -1).target is None           # snapping off


def test_snap_move_takes_the_nearer_edge_and_stays_after_zero():
    ts = [SN.Target(10 * S, SN.EDGE), SN.Target(20 * S, SN.EDGE)]
    # start 10.05 s (50 ms off), end 15.05 s: the start snaps
    assert SN.snap_move(10_050_000, 5 * S, ts, 80_000) == SN.SnapResult(10 * S, ts[0])
    # start 15.03 s, end 20.03 s: the end snaps to 20 s
    assert SN.snap_move(15_030_000, 5 * S, ts, 80_000) == SN.SnapResult(15 * S, ts[1])
    # both near: the nearer wins
    assert SN.snap_move(10_060_000, 9_960_000, ts, 80_000).target == ts[1]
    assert SN.snap_move(-300_000, 5 * S, [], 80_000) == SN.SnapResult(0, None)
    # the end would snap to a target that puts the start before 0: refused
    assert SN.snap_move(-20_000, 5 * S, [SN.Target(4_990_000, SN.EDGE)], 80_000) == SN.SnapResult(0, None)


def test_chip_texts():
    assert SN.chip_text(46 * S) == "Snap · 00:46.00"
    assert SN.delta_text(S) == "(+1.00s)" and SN.delta_text(-500_000) == "(-0.50s)"
    assert SN.delta_text(0) == "(+0.00s)"


# ------------------------------------------------------------------ in the editor


@pytest.fixture
def win(qapp, qtbot, store):
    w = make_window(qapp, qtbot, store, F.design_project(draft=8))
    lanes = w.timeline.lanes
    lanes.set_zoom(scale.fit_pps(90 * S, lanes.lanes_width()), 0)
    lanes.view.horizontalScrollBar().setValue(0)
    qapp.processEvents()
    return w


def vp_pos(lanes, scene_x, scene_y):
    return lanes.view.mapFromScene(QPointF(scene_x, scene_y))


def send(lanes, kind, pos: QPoint, mods=Qt.KeyboardModifier.NoModifier):
    vp = lanes.view.viewport()
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    ev = QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)), button, buttons, mods)
    QApplication.sendEvent(vp, ev)


def drag(lanes, start: QPoint, end: QPoint, mods=Qt.KeyboardModifier.NoModifier, release=True):
    send(lanes, QEvent.Type.MouseButtonPress, start)
    mid = QPoint((start.x() + end.x()) // 2, start.y())
    send(lanes, QEvent.Type.MouseMove, mid, mods)
    send(lanes, QEvent.Type.MouseMove, end, mods)
    if release:
        send(lanes, QEvent.Type.MouseButtonRelease, end, mods)


def voice(lanes, n):
    return next(i for i in lanes.items_on("voice") if isinstance(i, I.VoiceClipItem) and i.data_.number == n)


def voice_clip(w, n):
    return w.doc.project.timeline.voice.clips[n - 1]


def test_move_snaps_to_the_playhead_with_guide_and_chip(win, qapp):
    lanes = win.timeline.lanes
    win.seek(30 * S)
    qapp.processEvents()
    it = voice(lanes, 3)                                   # starts at 20 s
    y = it.rect().center().y()
    grab = it.x0 + 30
    start = vp_pos(lanes, grab, y)
    # move so the start lands 3 px short of the playhead
    target_x = scale.x_for(30 * S, lanes.pps) - 3
    end = vp_pos(lanes, grab + (target_x - it.x0), y)
    before = len(win.doc.stack)
    drag(lanes, start, end, release=False)
    assert lanes.snap_guide.isVisible() and lanes.snap_chip.isVisible()
    assert lanes.snap_guide.pos().x() == round(scale.x_for(30 * S, lanes.pps))
    assert lanes.snap_chip.text == "Snap · 00:30.00" and lanes.snap_chip.delta == "(+10.00s)"
    assert not lanes.trim_edge.isVisible()
    send(lanes, QEvent.Type.MouseButtonRelease, end)
    assert not lanes.snap_guide.isVisible() and not lanes.snap_chip.isVisible()
    assert voice_clip(win, 3).start_us == 30 * S
    assert len(win.doc.stack) == before + 1                # one undo step for the whole drag
    win.doc.undo()
    assert voice_clip(win, 3).start_us == 20 * S


def test_move_snaps_to_a_marker(win, qapp):
    p = win.doc.project.copy()
    p.timeline.markers.append(T.Marker(id=p.next_id("marker"), t_us=25 * S))
    win.doc.do(lambda _p: T.check(p), label="marker")
    lanes = win.timeline.lanes
    assert lanes.markers == [25 * S]
    it = voice(lanes, 3)
    y = it.rect().center().y()
    dx = scale.x_for(25 * S, lanes.pps) + 4 - it.x0
    drag(lanes, vp_pos(lanes, it.x0 + 30, y), vp_pos(lanes, it.x0 + 30 + dx, y))
    assert voice_clip(win, 3).start_us == 25 * S


def test_alt_and_the_snap_toggle_turn_snapping_off(win, qapp):
    lanes = win.timeline.lanes
    win.seek(30 * S)
    it = voice(lanes, 3)
    y = it.rect().center().y()
    dx = scale.x_for(30 * S, lanes.pps) - 3 - it.x0
    drag(lanes, vp_pos(lanes, it.x0 + 30, y), vp_pos(lanes, it.x0 + 30 + dx, y),
         mods=Qt.KeyboardModifier.AltModifier)
    got = voice_clip(win, 3).start_us
    assert got != 30 * S and abs(got - (30 * S - scale.us_for(3, lanes.pps))) <= scale.us_for(2, lanes.pps)
    win.doc.undo()
    win.timeline.toolbar.snap.setChecked(False)
    assert lanes.snap_enabled is False
    it = voice(lanes, 3)
    drag(lanes, vp_pos(lanes, it.x0 + 30, y), vp_pos(lanes, it.x0 + 30 + dx, y))
    assert voice_clip(win, 3).start_us != 30 * S
    win.timeline.toolbar.snap.setChecked(True)
    assert lanes.snap_enabled is True


def test_trim_snaps_to_a_segment_bound_and_shows_the_edge_line(win, qapp):
    lanes = win.timeline.lanes
    a = lanes.items_on("video")[0]                         # Clip A 00:00-00:48
    y = a.rect().center().y()
    right = a.rect().right() - 2
    # pull the out point to 2 px past sub #5's start (46 s)
    dx = scale.x_for(46 * S, lanes.pps) + 2 - scale.x_for(48 * S, lanes.pps)
    before = len(win.doc.stack)
    drag(lanes, vp_pos(lanes, right, y), vp_pos(lanes, right + dx, y), release=False)
    assert lanes.trim_edge.isVisible()
    assert lanes.trim_edge.pos().x() == round(scale.x_for(46 * S, lanes.pps))
    assert lanes.snap_chip.text == "Snap · 00:46.00" and lanes.snap_chip.delta == "(-2.00s)"
    send(lanes, QEvent.Type.MouseButtonRelease, vp_pos(lanes, right + dx, y))
    assert not lanes.trim_edge.isVisible()
    c = win.doc.project.timeline.video.clips[0]
    assert (c.start_us, c.src_out_us) == (0, 46 * S)
    assert len(win.doc.stack) == before + 1


def test_trim_in_snaps_to_the_playhead(win, qapp):
    lanes = win.timeline.lanes
    win.seek(5 * S)
    a = lanes.items_on("video")[0]
    y = a.rect().center().y()
    left = a.rect().left() + 2
    dx = scale.x_for(5 * S, lanes.pps) - 3 - a.x0
    drag(lanes, vp_pos(lanes, left, y), vp_pos(lanes, left + dx, y))
    c = win.doc.project.timeline.video.clips[0]
    assert (c.start_us, c.src_in_us) == (5 * S, 5 * S)


def test_escape_cancels_the_drag(win, qapp, qtbot):
    lanes = win.timeline.lanes
    it = voice(lanes, 3)
    x0 = it.x0
    y = it.rect().center().y()
    before = len(win.doc.stack)
    drag(lanes, vp_pos(lanes, x0 + 30, y), vp_pos(lanes, x0 + 130, y), release=False)
    assert voice(lanes, 3).x0 != x0
    qtbot.keyClick(lanes.view, Qt.Key.Key_Escape)
    assert voice(lanes, 3).x0 == x0 and not lanes.snap_guide.isVisible()
    send(lanes, QEvent.Type.MouseButtonRelease, vp_pos(lanes, x0 + 130, y))
    assert len(win.doc.stack) == before and voice_clip(win, 3).start_us == 20 * S


def test_refused_move_puts_the_clip_back(win, qapp, monkeypatch):
    from src.ui_qt import editor_window
    shown = []
    monkeypatch.setattr(editor_window.QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    lanes = win.timeline.lanes
    b = lanes.items_on("video")[1]                         # Clip B starts at 48 s
    x0 = b.x0
    y = b.rect().center().y()
    before = len(win.doc.stack)
    drag(lanes, vp_pos(lanes, x0 + 40, y), vp_pos(lanes, x0 - 200, y))   # onto Clip A
    assert len(win.doc.stack) == before
    assert lanes.items_on("video")[1].x0 == x0
    assert len(shown) == 1 and "overlap" in shown[0]


def test_a_click_without_moving_makes_no_edit(win, qapp):
    lanes = win.timeline.lanes
    it = voice(lanes, 3)
    y = it.rect().center().y()
    before = len(win.doc.stack)
    p = vp_pos(lanes, it.x0 + 30, y)
    send(lanes, QEvent.Type.MouseButtonPress, p)
    send(lanes, QEvent.Type.MouseButtonRelease, p)
    assert len(win.doc.stack) == before and lanes.selected_id == it.clip_key
