"""P2-5b (T-Q9, rest): multi-select (Shift / Ctrl+click, marquee), the multi-select inspector,
Delete on a selection, and Copy / Paste of timeline clips."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt.inspector import multi as MI  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import scale  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401
from src.ui_qt.toasts import ERROR  # noqa: E402

S = timecode.US_PER_S
SHIFT = Qt.KeyboardModifier.ShiftModifier


# ------------------------------------------------------------------ core (no display)


def test_delete_selection_removes_clips_and_segments_as_one_edit():
    p = F.design_project()
    sel = [("voice", "v_2"), ("sub", "s_3"), ("video", "c_1")]
    assert T.selection_segments(p, sel) == ["s_2", "s_3"]
    assert T.selection_video(p, sel) == ["c_1"]
    q = T.delete_selection(p, sel)
    assert [s.id for s in q.segments] == ["s_1", "s_4", "s_5", "s_6", "s_7", "s_8"]
    assert [c.id for c in q.timeline.video.clips] == ["c_2"]
    assert q.timeline.video.clips[0].start_us == F.CUT_S * S          # no ripple: gap stays
    r = T.delete_selection(p, [("video", "c_1")], ripple=True)
    assert r.timeline.video.clips[0].start_us == 0                     # ripple closes it
    with pytest.raises(T.TimelineError):
        T.delete_selection(p, [])


def test_set_segments_changes_only_the_fields_given():
    p = F.design_project()
    q = T.set_segments(p, ["s_1", "s_2"], speed=1.2)
    assert [q.segment_by_id(s).speed for s in ("s_1", "s_2", "s_3")] == [1.2, 1.2, None]
    assert q.segment_by_id("s_1").voice == p.segment_by_id("s_1").voice
    q = T.set_segments(q, ["s_1", "s_2"], timing_policy="push", voice=None)
    assert q.segment_by_id("s_2").timing_policy == "push" and q.segment_by_id("s_2").speed == 1.2
    with pytest.raises(T.TimelineError):
        T.set_segments(p, ["s_1"], timing_policy="sideways")


def test_copy_and_paste_keep_spacing_and_reuse_takes():
    p = F.design_project()
    payload = T.copy_payload(p, [("voice", "v_2"), ("voice", "v_3")])
    assert [it["offset_us"] for it in payload["items"]] == [0, 11 * S]
    q, pasted = T.paste(p, payload, 100 * S)
    assert [k for k, _ in pasted] == ["voice", "voice"]
    new = [q.clip_by_id(cid)[1] for _, cid in pasted]
    assert [c.start_us for c in new] == [100 * S, 111 * S]
    assert [c.take for c in new] == [p.timeline.voice.clips[1].take, p.timeline.voice.clips[2].take]
    texts = [q.segment_by_id(c.segment).text for c in new]
    assert texts == [F.TEXTS[1], F.TEXTS[2]]
    assert len(q.segments) == 10
    # a video clip pasted over another one is refused
    with pytest.raises(T.TimelineError):
        T.paste(p, T.copy_payload(p, [("video", "c_1")]), 10 * S)


# ------------------------------------------------------------------ in the editor


@pytest.fixture
def win(qapp, qtbot, store):
    w = make_window(qapp, qtbot, store, F.design_project())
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


def click(lanes, pos, mods=Qt.KeyboardModifier.NoModifier):
    send(lanes, QEvent.Type.MouseButtonPress, pos, mods)
    send(lanes, QEvent.Type.MouseButtonRelease, pos, mods)


def voice(lanes, n):
    return next(i for i in lanes.items_on("voice") if isinstance(i, I.VoiceClipItem) and i.data_.number == n)


def centre(lanes, it):
    r = it.rect()
    return vp_pos(lanes, it.x0 + min(30, r.width() / 2), r.center().y())


def test_shift_click_adds_and_removes_and_plain_click_collapses(win, qapp):
    lanes = win.timeline.lanes
    click(lanes, centre(lanes, voice(lanes, 2)))
    click(lanes, centre(lanes, voice(lanes, 3)), SHIFT)
    assert lanes.selection == [("voice", "v_2"), ("voice", "v_3")]
    assert voice(lanes, 2).selected_flag and voice(lanes, 3).selected_flag
    assert win.inspector_stack.currentWidget() is win.multi_inspector
    assert win.multi_inspector.isVisibleTo(win)
    click(lanes, centre(lanes, voice(lanes, 2)), SHIFT)                # Shift again: removed
    assert lanes.selection == [("voice", "v_3")]
    click(lanes, centre(lanes, voice(lanes, 2)), SHIFT)
    click(lanes, centre(lanes, voice(lanes, 3)))                       # plain click: just that one
    assert lanes.selection == [("voice", "v_3")]
    assert not voice(lanes, 2).selected_flag


def test_marquee_selects_the_clips_it_touches_and_a_click_on_empty_lanes_still_seeks(win, qapp):
    lanes = win.timeline.lanes
    v2, v4 = voice(lanes, 2), voice(lanes, 4)
    y0 = v2.rect().top() - 2
    y1 = v2.rect().bottom() + 2
    start = vp_pos(lanes, v2.x0 + 10, y0)
    end = vp_pos(lanes, v4.x0 + 10, y1)
    send(lanes, QEvent.Type.MouseButtonPress, start)
    send(lanes, QEvent.Type.MouseMove, vp_pos(lanes, (v2.x0 + v4.x0) / 2, (y0 + y1) / 2))
    assert lanes.marquee.isVisible()
    send(lanes, QEvent.Type.MouseMove, end)
    send(lanes, QEvent.Type.MouseButtonRelease, end)
    assert not lanes.marquee.isVisible()
    assert sorted(lanes.selection) == [("voice", "v_2"), ("voice", "v_3"), ("voice", "v_4")]
    assert len(win.doc.stack) == 0                                     # selecting is not an edit
    # a click in empty lane space seeks and clears the selection
    gap_x = scale.x_for(8.5 * S, lanes.pps)
    click(lanes, vp_pos(lanes, gap_x, v2.rect().center().y()))
    assert lanes.selection == []
    assert abs(lanes.playhead_us - 8.5 * S) < 0.2 * S


def test_inspector_shows_mixed_values_and_sets_them_for_all(win, qapp):
    p = T.set_segments(win.doc.project, ["s_2"], speed=1.2)
    win.doc.do(lambda q: p, label="setup")
    lanes = win.timeline.lanes
    lanes.set_selection([("voice", "v_2"), ("voice", "v_3"), ("video", "c_1")])
    mi = win.multi_inspector
    assert mi.segment_ids == ["s_2", "s_3"]
    assert mi.count.text() == "1 ឃ្លីបវីដេអូ · 2 ឃ្លា"
    assert mi.speed_value.text() == MI.MIXED                         # 1.20 vs project default
    assert mi.voice.currentText() == "លំនាំដើមគម្រោង (Project default)"
    assert mi.policy.value() == "fit"
    before = len(win.doc.stack)
    mi.speed.setValue(110)
    mi.speed.setValue(115)                                             # drag: one undo step
    assert len(win.doc.stack) == before + 1
    assert [win.doc.project.segment_by_id(s).speed for s in ("s_2", "s_3")] == [1.15, 1.15]
    mi.policy.button("push").click()
    assert {win.doc.project.segment_by_id(s).timing_policy for s in ("s_2", "s_3")} == {"push"}
    mi.voice.setCurrentIndex(mi.voice.findData("sreymom"))
    assert {win.doc.project.segment_by_id(s).voice["voice_id"] for s in ("s_2", "s_3")} == {"sreymom"}
    assert win.doc.project.segment_by_id("s_1").voice is None          # untouched
    assert lanes.selection[-1] == ("video", "c_1")                     # selection survives edits
    mi.delete.click()
    pr = win.doc.project
    assert "s_2" not in [s.id for s in pr.segments] and "c_1" not in [c.id for c in pr.timeline.video.clips]
    assert lanes.selection == [] and not win.multi_inspector.isVisibleTo(win)
    assert win.toasts.current is not None and win.toasts.current.action is not None
    win.toasts.current.action.click()                                  # Undo from the toast
    assert "s_2" in [s.id for s in win.doc.project.segments]


def test_delete_key_on_a_selection_and_shift_delete_ripples(win, qapp):
    lanes = win.timeline.lanes
    lanes.set_selection([("video", "c_1"), ("voice", "v_1")])
    win._on_timeline_tool("ripple")
    pr = win.doc.project
    assert [c.id for c in pr.timeline.video.clips] == ["c_2"]
    assert pr.timeline.video.clips[0].start_us == 0
    assert "s_1" not in [s.id for s in pr.segments]


def test_copy_paste_at_the_playhead_selects_what_was_pasted(win, qapp):
    lanes = win.timeline.lanes
    lanes.set_selection([("voice", "v_2"), ("voice", "v_3")])
    assert win.shortcuts.trigger("copy", "Ctrl+C")
    assert win.timeline.toolbar.status.text() == "បានចម្លង 2 (Copy)"
    win.seek(100 * S)
    assert win.shortcuts.trigger("paste", "Ctrl+V")
    pr = win.doc.project
    assert len(pr.segments) == 10
    assert len(lanes.selection) == 2
    starts = sorted(pr.clip_by_id(cid)[1].start_us for _, cid in lanes.selection)
    assert starts == [100 * S, 111 * S]
    assert win.toasts.current is not None and "Paste" in win.toasts.current.text
    win.doc.undo()
    assert len(win.doc.project.segments) == 8


def test_refused_paste_shows_an_error_toast(win, qapp):
    lanes = win.timeline.lanes
    lanes.set_selection([("video", "c_1"), ("voice", "v_1")])
    win._copy_selection()
    win.seek(10 * S)                                                   # on top of c_1
    before = len(win.doc.stack)
    win._paste()
    assert len(win.doc.stack) == before
    assert win.toasts.current is not None and win.toasts.current.kind == ERROR


def test_ctrl_c_in_a_text_field_copies_text_not_clips(win, qapp, qtbot):
    lanes = win.timeline.lanes
    lanes.set_selection([("voice", "v_2")])
    field = QLineEdit(win)
    field.setText("abc")
    field.show()
    field.setFocus()
    field.selectAll()
    qapp.processEvents()
    win._clipboard = None
    ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier, "c")
    QApplication.sendEvent(field, ev)
    assert ev.isAccepted()                                             # the field keeps the key
    qtbot.keyClick(field, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert win._clipboard is None
