"""P2-3: the Video clip inspector (design editor-04), shown only while a video clip is selected
(user decision 2026-12-20), and orphaned voice clips flagged after a cut. In / Out fields
trim the clip (Enter applies, Esc and bad input revert), the volume slider and Duck change
the original audio, Split needs the playhead inside the clip, Delete removes it."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402

from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt import editor_window  # noqa: E402
from src.ui_qt.inspector import video_clip as VC  # noqa: E402
from src.ui_qt.media_assets import Sprite  # noqa: E402
from src.ui_qt.theme import tokens  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import model, scale  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = timecode.US_PER_S


@pytest.fixture
def win(qapp, qtbot, store, monkeypatch):
    monkeypatch.setattr(editor_window.QMessageBox, "warning", lambda *a, **k: None)
    w = make_window(qapp, qtbot, store, F.design_project(draft=8))
    lanes = w.timeline.lanes
    lanes.set_zoom(scale.fit_pps(90 * S, lanes.lanes_width()), 0)
    lanes.view.horizontalScrollBar().setValue(0)
    qapp.processEvents()
    return w


def click_item(qtbot, lanes, item):
    pos = lanes.view.mapFromScene(QPointF(item.rect().center().x(), item.rect().center().y()))
    qtbot.mouseClick(lanes.view.viewport(), Qt.MouseButton.LeftButton, pos=pos)


def select_video(win, qtbot, i=0):
    lanes = win.timeline.lanes
    click_item(qtbot, lanes, lanes.items_on("video")[i])
    return win.video_inspector


def type_into(qtbot, field, text):
    field.setFocus()
    field.selectAll()
    qtbot.keyClicks(field, text)
    qtbot.keyClick(field, Qt.Key.Key_Return)


def clip(win, i=0):
    return sorted(win.doc.project.timeline.video.clips, key=lambda c: c.start_us)[i]


# ------------------------------------------------------------------ no display


def test_set_orig_duck_keeps_the_other_settings():
    p = F.design_project()
    q = T.set_orig_duck(p, False)
    d = q.timeline.track("orig_audio").duck
    assert d["enabled"] is False and d["ratio"] == p.timeline.track("orig_audio").duck["ratio"]
    assert p.timeline.track("orig_audio").duck["enabled"] is True          # the input is untouched
    assert T.set_orig_duck(q, True).timeline.track("orig_audio").duck["enabled"] is True


def test_deleting_footage_orphans_its_voice_clips_in_the_model():
    p = T.delete_video_clip(F.design_project(), "c_1")          # Clip A held lines #1-#5
    m = model.build(p)
    orphaned = sorted(v.number for v in m.voice if v.orphaned)
    assert orphaned == [1, 2, 3, 4, 5]
    assert not any(v.orphaned for v in m.voice if v.number > 5)


def test_clip_title_and_thumb_strip_tiles(qapp):
    p = F.design_project()
    assert VC.clip_title(p, "c_1") == "Video clip A" and VC.clip_title(p, "c_2") == "Video clip B"
    assert VC.clip_title(p, "nope") == "Video clip"
    strip = VC.ThumbStrip()
    strip.resize(288, VC.STRIP_H)
    assert strip.tiles() == []
    img = QImage(160 * 4, 90, QImage.Format.Format_RGB32)
    strip.set_range(Sprite(img, 5 * S, 160, 90, 4, 4), 10 * S, 20 * S)
    tiles = strip.tiles()
    tw = VC.STRIP_H * 160 / 90
    assert len(tiles) == int((288 + VC.STRIP_GAP) // (tw + VC.STRIP_GAP))
    assert tiles[0] == (0, tw, 10 * S) and all(t[2] < 20 * S for t in tiles)
    strip.grab()                                               # paints without errors


# ------------------------------------------------------------------ in the editor


def test_shown_only_while_a_video_clip_is_selected(win, qtbot, qapp):
    lanes = win.timeline.lanes
    assert not win.inspector_stack.isVisible()
    vi = select_video(win, qtbot)
    assert win.inspector_stack.isVisible() and win.inspector_stack.currentWidget() is vi
    assert abs(win.inspector_stack.width() - tokens.LAYOUT["inspector.w"]) <= 2
    assert vi.header.title.text() == "Video clip A"
    assert (vi.in_field.text(), vi.out_field.text(), vi.duration.text()) == ("00:00.00", "00:48.00", "00:48.00")
    assert vi.volume.value() == 15 and vi.volume_value.text() == "15%" and vi.duck.isChecked()
    assert vi.duck.accessibleName() == VC.DUCK_TEXT and vi.duck_label.text() == VC.DUCK_TEXT
    # a voice clip has no inspector yet (Phase 3): hidden
    click_item(qtbot, lanes, lanes.items_on("voice")[0])
    assert not win.inspector_stack.isVisible()
    select_video(win, qtbot, 1)
    assert win.inspector_stack.isVisible() and vi.header.title.text() == "Video clip B"
    # Esc clears the selection and hides it
    lanes.view.setFocus()
    qtbot.keyClick(lanes.view, Qt.Key.Key_Escape)
    assert lanes.selected_kind == "" and not win.inspector_stack.isVisible()


def test_in_and_out_fields_trim_the_clip(win, qtbot):
    vi = select_video(win, qtbot)
    before = len(win.doc.stack)
    type_into(qtbot, vi.in_field, "00:02.00")
    c = clip(win)
    assert (c.src_in_us, c.start_us, c.src_out_us) == (2 * S, 2 * S, 48 * S)
    assert len(win.doc.stack) == before + 1
    assert vi.in_field.text() == "00:02.00" and vi.duration.text() == "00:46.00"
    type_into(qtbot, vi.out_field, "40")                       # plain seconds work too
    assert clip(win).src_out_us == 40 * S and vi.out_field.text() == "00:40.00"
    # bad input and Esc put the value back without an edit
    n = len(win.doc.stack)
    type_into(qtbot, vi.in_field, "abc")
    assert vi.in_field.text() == "00:02.00" and len(win.doc.stack) == n
    vi.in_field.setFocus()
    vi.in_field.selectAll()
    qtbot.keyClicks(vi.in_field, "00:05.00")
    qtbot.keyClick(vi.in_field, Qt.Key.Key_Escape)
    assert vi.in_field.text() == "00:02.00" and len(win.doc.stack) == n


def test_a_refused_trim_shows_the_real_values_again(win, qtbot):
    vi = select_video(win, qtbot)
    n = len(win.doc.stack)
    type_into(qtbot, vi.out_field, "00:50.00")                 # would overlap Clip B
    assert len(win.doc.stack) == n and clip(win).src_out_us == 48 * S
    assert vi.out_field.text() == "00:48.00"


def test_volume_slider_and_duck(win, qtbot):
    vi = select_video(win, qtbot)
    n = len(win.doc.stack)
    for v in (20, 30, 40):                                     # one drag
        vi.volume.setValue(v)
    orig = win.doc.project.timeline.track("orig_audio")
    assert orig.gain == 0.4 and vi.volume_value.text() == "40%"
    assert len(win.doc.stack) == n + 1                         # coalesced into one step
    vi.duck.setChecked(False)
    assert win.doc.project.timeline.track("orig_audio").duck["enabled"] is False
    win.doc.undo()
    assert win.doc.project.timeline.track("orig_audio").duck["enabled"] is True and vi.duck.isChecked()


def test_split_needs_the_playhead_inside_the_clip(win, qtbot):
    vi = select_video(win, qtbot, 1)                           # Clip B 00:48-04:21
    win.seek(10 * S)
    assert not vi.split.isEnabled()
    win.seek(60 * S)
    assert vi.split.isEnabled()
    qtbot.mouseClick(vi.split, Qt.MouseButton.LeftButton)
    clips = sorted(win.doc.project.timeline.video.clips, key=lambda c: c.start_us)
    assert [(c.start_us, c.end_us) for c in clips] == [(0, 48 * S), (48 * S, 60 * S), (60 * S, F.VIDEO_S * S)]
    # the left half keeps the id, so the inspector still shows it, now ending at the cut
    assert win.inspector_stack.isVisible() and vi.out_field.text() == "01:00.00"


def test_delete_hides_the_inspector_and_flags_orphans(win, qtbot):
    vi = select_video(win, qtbot)
    qtbot.mouseClick(vi.delete, Qt.MouseButton.LeftButton)
    assert [c.id for c in win.doc.project.timeline.video.clips] == ["c_2"]
    assert not win.inspector_stack.isVisible() and win.timeline.lanes.selected_kind == ""
    voice = [i for i in win.timeline.lanes.items_on("voice") if isinstance(i, I.VoiceClipItem)]
    flagged = sorted(i.data_.number for i in voice if i.data_.orphaned)
    assert flagged == [1, 2, 3, 4, 5]
    assert all(i.toolTip() == I.ORPHAN_TIP for i in voice if i.data_.orphaned)


def test_a_locked_video_track_disables_the_edits(win, qtbot):
    win.doc.do(T.set_track_flags, "video", locked=True, label="lock")
    vi = select_video(win, qtbot)
    win.seek(10 * S)
    assert win.inspector_stack.isVisible()
    assert not vi.in_field.isEnabled() and not vi.out_field.isEnabled()
    assert not vi.delete.isEnabled() and not vi.split.isEnabled()
    assert vi.volume.isEnabled() and vi.duck.isEnabled()       # original audio is its own track
