"""T-Q5: the read-only timeline (P1-7). The model and zoom maths, clip placement against
design editor-03 (subtitle spans parsed from the HTML, 2 px tolerance), lane rows and
colours, click/drag seek on the lanes and the ruler, zoom from the slider, keys and
Ctrl/⌘+wheel around a fixed point, Fit, frame steps, and the empty state."""
import os
import re
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.core import segment_status as ss  # noqa: E402
from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt import prefs as prefs_mod  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.document import EditorDocument  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from src.ui_qt.timeline import items as I  # noqa: E402
from src.ui_qt.timeline import model, scale  # noqa: E402
from src.ui_qt.timeline.view import EMPTY_TEXT, ROWS, TRACKS_H  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.conftest import ROOT  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401

DESIGN = ROOT / "docs" / "editor-redesign" / "design" / "editor-03-main.html"
S = timecode.US_PER_S
TOL = 2


@pytest.fixture(autouse=True)
def tmp_prefs(tmp_path, monkeypatch):
    monkeypatch.setattr(prefs_mod, "prefs_path", lambda: tmp_path / "editor_prefs.json")


def make_window(qapp, qtbot, store, project=None, keep_paths=False, voice_jobs=None):
    """keep_paths=False: media files that do not exist (the fixtures' /videos/...) get a
    placeholder file with the same name, so the editor does not mark them missing (P2-8)."""
    qss.apply_theme(qapp)
    session = EditorSession(store)
    if project is not None:
        if not keep_paths:
            media_dir = Path(store.root).parent / "media"
            for m in project.media:
                if m.path and not os.path.isfile(m.path):
                    media_dir.mkdir(parents=True, exist_ok=True)
                    stand_in = media_dir / os.path.basename(m.path)
                    stand_in.write_bytes(b"x")
                    m.path = str(stand_in)
        session.project = project
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    w = EditorWindow(session, config=CONFIG, document=doc, voice_jobs=voice_jobs)
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    w.activateWindow()
    qapp.processEvents()
    return w


@pytest.fixture
def win(qapp, qtbot, store):
    """The design project, zoomed so 0-90 s fills the lanes like editor-03."""
    w = make_window(qapp, qtbot, store, F.design_project(draft=8))
    lanes = w.timeline.lanes
    lanes.set_zoom(scale.fit_pps(90 * S, lanes.lanes_width()), 0)
    lanes.view.horizontalScrollBar().setValue(0)
    qapp.processEvents()
    return w


def pixel(widget, x, y):
    return QColor(widget.grab().toImage().pixel(int(x), int(y))).name().upper()


def near(a, b, tol=TOL):
    return abs(a - b) <= tol


# ------------------------------------------------------------------ model (no display)


def test_model_statuses_labels_and_overflow_tail():
    m = model.build(F.design_project(draft=8))
    v = {c.number: c for c in m.voice}
    assert [c.number for c in m.voice] == list(range(1, 9))
    assert (v[1].status, v[1].label, v[1].start_us, v[1].end_us) == (ss.READY, "6.4s", 1 * S, 7_400_000)
    assert (v[5].status, v[5].label) == (ss.STALE, "ត្រូវផលិតឡើងវិញ")
    assert (v[6].status, v[6].label) == (model.OVERFLOW, "លើសពេល")
    # the body ends at the slot (next clip - 40 ms gap); the tail holds the rest of the audio
    assert v[6].end_us == 72 * S - 40_000 and v[6].tail_end_us > v[6].end_us
    assert (v[8].status, v[8].label) == (ss.DRAFT, "ព្រាង")
    assert (v[8].start_us, v[8].end_us) == (86 * S, 90 * S)          # borrows its subtitle span
    assert m.overflow_count == 1 and all(c.tail_end_us is None for c in m.voice if c.number != 6)
    assert [s.text for s in m.sub] == list(F.TEXTS)
    assert [c.label for c in m.video] == ["Clip A · 00:00–00:48", "Clip B · 00:48–04:21"]
    assert m.orig == ((0, F.VIDEO_S * S),) and m.orig_label == "សំឡេងដើម · Duck 15%"
    assert m.fps == (60, 1) and m.length_us == F.VIDEO_S * S


def test_model_error_override_gap_and_empty():
    p = F.design_project()
    p.segment_by_id("s_2").last_error = "edge-tts: timeout"
    p.timeline.sub.clips[0].text_override = "ផ្ទាល់"
    p.timeline.video.clips[1].start_us += 2 * S                     # a gap after Clip A
    m = model.build(T.check(p))
    assert next(c for c in m.voice if c.number == 2).label == "បរាជ័យ · សាកម្តងទៀត"
    assert m.sub[0].text == "ផ្ទាល់"
    assert m.orig == ((0, 48 * S), (50 * S, (F.VIDEO_S + 2) * S))
    assert model.build(None).empty and model.build(T.new_project("x")).empty
    assert model.build(T.new_project("x")).fps == (30, 1)


def test_clip_letters():
    assert [model.clip_letter(i) for i in (0, 1, 25, 26, 27, 51, 52)] == ["A", "B", "Z", "AA", "AB", "AZ", "BA"]


def test_zoom_scale_maths():
    assert scale.pps_for_slider(0) == pytest.approx(scale.MIN_PPS)
    assert scale.pps_for_slider(100) == pytest.approx(scale.MAX_PPS)
    assert scale.pps_for_slider(-5) == scale.pps_for_slider(0) and scale.pps_for_slider(500) == scale.pps_for_slider(100)
    values = [scale.pps_for_slider(v) for v in range(101)]
    assert values == sorted(values) and len(set(values)) == 101
    assert all(scale.slider_for_pps(scale.pps_for_slider(v)) == v for v in range(101))
    assert scale.fit_pps(90 * S, 1301) == pytest.approx(1300 / 90)
    assert scale.fit_pps(10, 100) == pytest.approx(99)               # at least 1 s across
    assert scale.fit_pps(10, 1300) == scale.MAX_PPS
    assert scale.zoom_ratio(10) * scale.zoom_ratio(-10) == pytest.approx(1)
    assert scale.pps_for_slider(40) * scale.zoom_ratio(10) == pytest.approx(scale.pps_for_slider(50))
    assert scale.fit_pps(10 * 3600 * S, 1300) == scale.MIN_PPS        # clamped
    assert scale.us_for(scale.x_for(12_345_678, 14.4), 14.4) == 12_345_678
    # 10 s / 5 s on the design's 90 s ruler; finer when zoomed in, coarser when out
    assert scale.tick_steps(1300 / 90) == (10 * S, 5 * S)
    assert scale.tick_steps(400) == (1 * S, S // 2)
    assert scale.tick_steps(0.5) == (300 * S, 150 * S)
    assert scale.tick_steps(0.01) == (3600 * S, 1800 * S)
    assert scale.ruler_label(90 * S) == "01:30"


# ------------------------------------------------------------------ placement (T-D1 for editor-03)


def design_sub_spans():
    html = DESIGN.read_text("utf-8")
    return [(float(a), float(b)) for a, b in re.findall(
        r'top:5px;bottom:5px;left:([\d.]+)%;width:([\d.]+)%;box-sizing:border-box;background:#2A2552', html)]


def test_rows_follow_the_design(win):
    lanes = win.timeline.lanes
    assert [ROWS[t] for t in ("sub", "voice", "video", "orig_audio")] == [(0, 44), (44, 64), (108, 68), (176, 44)]
    assert TRACKS_H == 220
    insets = {"sub": 5, "voice": 5, "video": 4, "orig_audio": 4}         # top/bottom in the design
    for tid, inset in insets.items():
        for it in lanes.items_on(tid):
            r = it.rect()
            assert r.top() == ROWS[tid][0] + inset and r.height() == ROWS[tid][1] - 2 * inset
    assert lanes.ruler.height() == tokens.LAYOUT["ruler.h"]
    assert lanes.ruler.mapTo(win, QPoint(0, 0)).x() == win.timeline.headers.width()


def test_subtitles_sit_where_the_design_puts_them(win):
    spans = design_sub_spans()
    assert len(spans) == 8
    lanes = win.timeline.lanes
    width = lanes.lanes_width() - 1
    items = lanes.items_on("sub")
    assert [I.text_of(i) for i in items] == list(F.TEXTS)
    for it, (left, w) in zip(items, spans):
        assert near(it.x0, width * left / 100) and near(it.x1 - it.x0, width * w / 100)


def test_video_clips_keep_a_two_pixel_gap(win):
    a, b = win.timeline.lanes.items_on("video")
    cut = scale.x_for(48 * S, win.timeline.lanes.pps)
    assert a.x0 == 0 and a.x1 == round(cut) - 1 and b.x0 == round(cut) + 1
    assert [I.text_of(i) for i in (a, b)] == ["Clip A · 00:00–00:48", "Clip B · 00:48–04:21"]
    (orig,) = win.timeline.lanes.items_on("orig_audio")
    assert I.text_of(orig) == "សំឡេងដើម · Duck 15%" and orig.x0 == 0


def test_clip_colours_match_the_tokens(win, qapp):
    lanes = win.timeline.lanes
    win.seek(30 * S)                    # keep the playhead off the edges sampled below
    qapp.processEvents()
    view = lanes.view.viewport()
    img = view.grab().toImage()

    def inside(item, dx=None, dy=None):
        r = item.rect()
        x = r.left() + (dx if dx is not None else r.width() / 2)
        y = r.top() + (dy if dy is not None else r.height() - 8)
        p = lanes.view.mapFromScene(QPointF(x, y))
        return QColor(img.pixel(p.x(), p.y())).name().upper()

    voice = {i.data_.number: i for i in lanes.items_on("voice") if isinstance(i, I.VoiceClipItem)}
    st = tokens.STATUS
    assert inside(voice[1]) == st["ready"]["bg"]
    assert inside(voice[5]) == st["stale"]["bg"]
    assert inside(voice[8]) == st["draft"]["bg"]
    assert inside(voice[6]) == st["ready"]["bg"] and inside(voice[6], dx=0) == st["overflow"]["border"]
    assert inside(voice[1], dx=0) == st["ready"]["border"]
    tail = next(i for i in lanes.items_on("voice") if isinstance(i, I.OverflowTailItem))
    assert tail.zValue() > voice[6].zValue()
    tail_px = {inside(tail, dx=dx) for dx in range(2, 12)}
    assert {st["overflow"]["stripe"], st["overflow"]["stripe.alt"]} <= tail_px
    sub = lanes.items_on("sub")[0]
    assert inside(sub, dy=sub.rect().height() - 3) == tokens.COLORS["sub.clip.bg"]
    assert inside(sub, dx=0) == tokens.COLORS["sub.clip.border"]
    video = lanes.items_on("video")[0]
    assert inside(video, dx=0) == tokens.COLORS["border.strong"]
    orig = lanes.items_on("orig_audio")[0]
    assert inside(orig, dx=600) == tokens.COLORS["orig.lane.bg"]         # visible, clear of label and playhead
    # separators between the rows, the ruler background
    sep = lanes.view.mapFromScene(QPointF(5, 43))
    assert QColor(img.pixel(1, sep.y())).name().upper() == tokens.COLORS["border.subtle"]
    assert pixel(lanes.ruler, 2, 3) == tokens.COLORS["bg.panel"]


def test_segment_tiles_count_overflow_as_a_problem(win):
    """#6 is ready but overflows its slot: it counts under បញ្ហា (Error/Overflow), not Ready."""
    tiles = win.project_inspector.tiles
    assert {k: t.value_label.text() for k, t in tiles.items()} == {ss.READY: "5", ss.STALE: "1", ss.DRAFT: "1",
                                                            ss.ERROR: "1"}


# ------------------------------------------------------------------ playhead and seek


def test_click_on_the_lanes_seeks(win, qtbot):
    lanes = win.timeline.lanes
    seen = []
    lanes.seekRequested.connect(seen.append)
    vp = lanes.view.viewport()
    x = int(scale.x_for(30 * S, lanes.pps))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(x, 120))
    assert near(lanes.playhead_us, 30 * S, scale.us_for(1, lanes.pps)) and seen == [lanes.playhead_us]
    assert lanes.playhead.isVisible() and lanes.playhead.x() == int(scale.x_for(lanes.playhead_us, lanes.pps))
    assert timecode.format_cc(lanes.playhead_us, always_cc=True) in win.preview.transport.timecode.text()
    assert pixel(vp, lanes.playhead.x(), 200) == tokens.COLORS["playhead"]


def test_drag_on_the_ruler_scrubs_and_shows_the_time(win, qtbot):
    lanes = win.timeline.lanes
    ruler = lanes.ruler
    seen = []
    lanes.seekRequested.connect(seen.append)
    qtbot.mousePress(ruler, Qt.MouseButton.LeftButton, pos=QPoint(100, 10))
    assert ruler.dragging
    for x in (200, 300, 400):
        qtbot.mouseMove(ruler, QPoint(x, 10))
    assert near(lanes.playhead_us, lanes.us_at(400), 1)
    head = int(lanes.view_x(lanes.playhead_us))
    assert pixel(ruler, head, 2) == tokens.COLORS["playhead"]
    img = ruler.grab().toImage()
    label = {QColor(img.pixel(x, 14)).name().upper() for x in range(head + 12, head + 80)}
    assert tokens.COLORS["playhead.label"] in label or any(
        QColor(c).red() > 200 and QColor(c).green() > 120 for c in label)
    qtbot.mouseRelease(ruler, Qt.MouseButton.LeftButton, pos=QPoint(400, 10))
    assert not ruler.dragging and len(seen) >= 3 and seen == sorted(seen)


def test_seek_is_clamped_to_the_timeline(win, qtbot):
    lanes = win.timeline.lanes
    lanes.set_zoom(scale.fit_pps(lanes.model.length_us, lanes.lanes_width()) / 2, 0)
    vp = lanes.view.viewport()
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(vp.width() - 2, 50))
    assert lanes.playhead_us == lanes.model.length_us
    win.seek(-5 * S)
    assert lanes.playhead_us == 0


# ------------------------------------------------------------------ zoom


def test_slider_zoom_keeps_the_playhead_in_place(win):
    lanes = win.timeline.lanes
    win.seek(40 * S)
    before = lanes.view_x(lanes.playhead_us)
    slider = win.timeline.toolbar.zoom
    slider.setValue(slider.value() + 20)
    assert lanes.pps == pytest.approx(scale.pps_for_slider(slider.value()))
    assert near(lanes.view_x(lanes.playhead_us), before)
    sub = lanes.items_on("sub")[1]
    assert sub.x0 == round(scale.x_for(9 * S, lanes.pps))


def test_ctrl_wheel_zooms_around_the_cursor_and_wheel_scrolls(win, qapp):
    lanes = win.timeline.lanes
    vp = lanes.view.viewport()

    def wheel(dy, mods=Qt.KeyboardModifier.NoModifier, x=500):
        ev = QWheelEvent(QPointF(x, 100), QPointF(vp.mapToGlobal(QPoint(x, 100))), QPoint(0, 0), QPoint(0, dy),
                         Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(vp, ev)

    under = lanes.us_at(500)
    pps = lanes.pps
    wheel(120, Qt.KeyboardModifier.ControlModifier)
    assert lanes.pps > pps and near(lanes.view_x(under), 500)
    assert win.timeline.toolbar.zoom.value() == scale.slider_for_pps(lanes.pps)
    wheel(-120, Qt.KeyboardModifier.ControlModifier)
    assert lanes.pps == pytest.approx(pps)
    bar = lanes.view.horizontalScrollBar()
    bar.setValue(200)
    wheel(-120)
    assert bar.value() == 320
    assert lanes.ruler.isVisible()


def test_fit_and_zoom_keys(win, qtbot, qapp):
    lanes = win.timeline.lanes
    view = lanes.view
    view.setFocus()
    qapp.processEvents()
    pps = lanes.pps
    qtbot.keyClick(view, Qt.Key.Key_Equal)
    assert lanes.pps > pps
    lanes.view.horizontalScrollBar().setValue(300)
    qtbot.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ShiftModifier)
    assert lanes.view.horizontalScrollBar().value() == 0
    assert scale.x_for(lanes.model.length_us, lanes.pps) <= lanes.lanes_width()
    assert near(scale.x_for(lanes.model.length_us, lanes.pps), lanes.lanes_width() - 1)


def test_frame_and_second_steps(win, qtbot, qapp):
    lanes = win.timeline.lanes
    lanes.view.setFocus()
    qapp.processEvents()
    qtbot.keyClick(lanes.view, Qt.Key.Key_Right)
    assert lanes.playhead_us == timecode.frame_to_us(1, 60)
    qtbot.keyClick(lanes.view, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert lanes.playhead_us == timecode.frame_to_us(1, 60) + S
    qtbot.keyClick(lanes.view, Qt.Key.Key_Left)
    assert lanes.playhead_us == timecode.frame_to_us(60, 60)
    win.seek(0)
    qtbot.keyClick(lanes.view, Qt.Key.Key_Left)
    assert lanes.playhead_us == 0
    # stepping past the right edge scrolls the playhead back into view
    lanes.set_zoom(200, 0)
    win.seek(0)
    win.step_us(30 * S)
    assert 0 <= lanes.view_x(lanes.playhead_us) < lanes.lanes_width()


# ------------------------------------------------------------------ states


def test_empty_timeline(qapp, qtbot, store):
    w = make_window(qapp, qtbot, store)
    lanes = w.timeline.lanes
    assert lanes.empty and not lanes.playhead.isVisible() and lanes.clip_items == []
    assert not w.timeline.toolbar.zoom.isEnabled()
    qtbot.mouseClick(lanes.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 50))
    qtbot.mouseClick(lanes.ruler, Qt.MouseButton.LeftButton, pos=QPoint(300, 10))
    assert lanes.playhead_us == 0 and not lanes.ruler.dragging
    qtbot.mousePress(lanes.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 50))
    assert not lanes.view.dragging                       # nothing to scrub before a video
    qtbot.mouseRelease(lanes.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(300, 50))
    assert EMPTY_TEXT == "Timeline នឹងបង្ហាញនៅទីនេះ បន្ទាប់ពីនាំចូលវីដេអូ"
    # the empty ruler spans 0:00-1:30 across the lanes, as in editor-01
    assert lanes.pps == pytest.approx(scale.fit_pps(scale.EMPTY_SPAN_US, lanes.lanes_width()))
    lanes.zoom_by(3)
    lanes.fit()
    assert lanes.pps == pytest.approx(scale.fit_pps(scale.EMPTY_SPAN_US, lanes.lanes_width()))


def test_import_fits_once_and_undo_empties(qapp, qtbot, store, tmp_path):
    w = make_window(qapp, qtbot, store)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    w.doc.import_paths([str(clip)])
    lanes = w.timeline.lanes
    assert not lanes.empty and lanes.model.length_us == 12 * S
    assert lanes.pps == pytest.approx(scale.fit_pps(12 * S, lanes.lanes_width()))
    assert w.timeline.toolbar.zoom.isEnabled()
    lanes.zoom_by(-2)
    zoomed = lanes.pps
    w.doc.do(T.set_title, "Renamed", label="rename")      # a later edit keeps the user's zoom
    assert lanes.pps == zoomed
    w.seek(10 * S)
    w.doc.undo()
    w.doc.undo()
    assert lanes.empty and lanes.playhead_us == 0 and not lanes.playhead.isVisible()


def test_many_clips_stay_fast(qapp, qtbot, store):
    """B4 (plan 8.5): 500 clips. Offscreen software rendering is slower than the GPU path,
    so this only guards against pathological slow-downs; the timings are printed."""
    p = T.new_project("many")
    p.media.append(T.Media(id="m_1", path="/v.mp4", duration_us=1000 * S, video=T.VideoInfo(w=1920, h=1080)))
    p.timeline.video.clips.append(T.VideoClip("c_1", "m_1", 0, 1000 * S, 0))
    for i in range(500):
        sid = f"s_{i}"
        p.segments.append(T.Segment(id=sid, text=f"ឃ្លា {i}"))
        p.timeline.voice.clips.append(T.VoiceClip(id=f"v_{i}", segment=sid, start_us=i * 2 * S,
                                                 anchor_mode="free"))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=sid, start_us=i * 2 * S,
                                                   end_us=i * 2 * S + 1_500_000))
    w = make_window(qapp, qtbot, store, T.check(p))
    lanes = w.timeline.lanes
    assert len(lanes.items_on("voice")) == 500 and len(lanes.items_on("sub")) == 500
    vp = lanes.view.viewport()
    t0 = time.perf_counter()
    vp.grab()
    paint_fit = time.perf_counter() - t0
    t0 = time.perf_counter()
    lanes.set_zoom(40)
    zoom = time.perf_counter() - t0
    t0 = time.perf_counter()
    vp.grab()
    paint_zoomed = time.perf_counter() - t0
    print(f"500 clips: paint (fit) {paint_fit * 1000:.1f} ms, relayout {zoom * 1000:.1f} ms, "
          f"paint (zoomed) {paint_zoomed * 1000:.1f} ms")
    assert paint_zoomed < 0.25 and zoom < 0.5
