"""P4-3: drag the subtitle on the preview (T-Q14), the Y chip, safe-area guides, and the export
canvas in the preview (16:9 pad, 9:16 blur-fill through mpv's vf)."""
import re

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402

from src.core import subtitle_style as sst  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import subtitle_renderer as sr  # noqa: E402
from src.ui_qt.player import preview_graph as pg  # noqa: E402
from src.ui_qt.player import subtitle_overlay as so  # noqa: E402
from src.ui_qt.player.controller import PlayerController  # noqa: E402
from src.utils import libmpv  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_player import FakeMpv  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = 1_000_000
AT = 62_120_000                     # design 06a: 01:02.12, segment #6 on screen


# ------------------------------------------------------------------ pure geometry and graphs
def test_canvas_vf_mirrors_the_export_canvas():
    p = F.design_project()
    assert pg.canvas_vf(p) == ""
    v = pg.canvas_vf(T.set_aspect(p, "9:16"))
    assert v.startswith("lavfi=[split=2") and "540:960" in v and "gblur" in v and "boxblur" not in v
    assert "pad=960:540" in pg.canvas_vf(T.set_aspect(p, "16:9"))


def test_controller_sets_the_video_filter_once(qapp):
    fake = FakeMpv()
    c = PlayerController(fake, tick_ms=60_000)
    c.set_video_filter("lavfi=[x]")
    c.set_video_filter("lavfi=[x]")
    assert fake.vf == "lavfi=[x]" and c.vf == "lavfi=[x]"
    c.set_video_filter("")
    assert fake.vf == ""
    c.shutdown()


def test_preview_cues_wrap_like_the_ass(qapp):
    p = F.design_project()
    cues = sr.preview_cues(p)
    texts = []
    for ln in sr.ass_lines(p):
        if ln.startswith("Dialogue:"):
            body = re.sub(r"\{[^}]*\}", "", ln.split(",", 9)[9])
            texts.append(body.split("\\N"))
    assert all(c.lines in texts for c in cues)
    cue = sr.cue_at(cues, AT)
    assert cue is not None and cue.pos == (0.5, 0.68)


def test_cue_rect_sits_on_the_position_and_snaps(qapp):
    cue = sr.cue_at(sr.preview_cues(F.design_project()), AT)
    r = so.cue_rect(cue, (0.5, 0.68), 700, 394, (1920, 1080))
    assert abs(r.center().x() - 350) < 1 and abs(r.bottom() - 0.68 * 394) < 1
    big = so.cue_rect(cue, (0.5, 0.68), 1400, 788, (1920, 1080))
    assert big.width() > 1.8 * r.width()                         # scales with the frame
    assert so.snap(0.51, 0.7, 0.1) == (0.5, 0.7)
    assert so.snap(0.3, 0.02, 0.1) == (0.3, 0.1)                  # the text stays inside
    assert so.snap(-1, 2, 0.1) == (0.0, 1.0)


# ------------------------------------------------------------------ editor
@pytest.fixture
def win(qapp, qtbot, store):  # noqa: F811
    w = make_window(qapp, qtbot, store, F.design_project())
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    w.rail.select("subtitle")
    w.show_panel("subtitle")
    w.seek(AT)
    return w


def test_box_and_chip_show_while_styling(win):
    box = win.preview.frame.sub_box
    assert box.isVisible() and box.chip_text() == "Y 68% · ក្រោម"
    win.show_panel("media")
    assert not box.isVisible()
    win.timeline.lanes.select_clip("sub", "s_6")
    win._sync_inspector()
    assert box.isVisible()                                         # a selected subtitle shows it too
    win.timeline.lanes.set_selection([])
    win._sync_inspector()
    win.show_panel("subtitle")
    win.seek(0)                                                    # no cue at the playhead
    assert not box.isVisible()


def test_t_q14_drag_moves_the_style_position_into_the_ass(win, qtbot):
    box = win.preview.frame.sub_box
    overlay = win.preview.frame.sub_overlay
    depth = len(win.doc.stack._steps)
    start = box.mapToGlobal(box.box_rect().center().toPoint())
    dy = int(round(-0.18 * overlay.height()))
    qtbot.mousePress(box, Qt.MouseButton.LeftButton, pos=box.mapFromGlobal(start))
    for k in range(1, 5):                                          # the box follows the mouse
        qtbot.mouseMove(box, box.mapFromGlobal(start + QPoint(3, dy * k // 4)))
    qtbot.mouseRelease(box, Qt.MouseButton.LeftButton, pos=box.mapFromGlobal(start + QPoint(3, dy)))
    x, y = win.doc.project.subtitle_styles["default"]["pos"]
    assert x == 0.5                                                # snapped to the centre line
    assert abs(y - 0.50) < 0.02
    assert len(win.doc.stack._steps) == depth + 1                  # one drag, one undo step
    assert box.chip_text() == sst.position_chip([x, y]) and "កណ្តាល" in box.chip_text()
    w_, h_ = sr.canvas_of(win.doc.project)
    assert f"\\pos({round(x * w_)},{round(y * h_)})" in "\n".join(sr.ass_lines(win.doc.project))
    assert win.style_inspector.xy.text() == f"50% / {round(y * 100)}%"
    win.doc.undo()
    assert win.doc.project.subtitle_styles.get("default", {}).get("pos", [0.5, 0.68]) == [0.5, 0.68]


def test_safe_area_toggle_draws_the_guides(win):
    t = win.preview.transport
    assert t.safe.isEnabled()
    t.safe.setChecked(True)
    assert win.preview.frame.sub_overlay.show_safe
    img = win.preview.frame.grab().toImage()
    fx, fy, fw, fh = win.preview.frame.frame_rect()
    gx = fx + int(fw * so.ACTION_SAFE)
    hits = [img.pixelColor(gx + d, fy + int(fh * 0.4) + k) for d in (-1, 0, 1) for k in range(12)]
    assert any(c.blue() > 200 and c.red() < 160 for c in hits)      # the dashed accent line
    t.safe.setChecked(False)
    assert not win.preview.frame.sub_overlay.show_safe


def test_without_libass_the_overlay_draws_the_cue(win):
    assert win.player is None and win.preview.frame.sub_overlay.draw_text
    assert win.preview.frame.sub_overlay.cue is not None


def test_nine_sixteen_canvas_keeps_the_fraction(win):
    win.doc.do(T.set_aspect, "9:16", label="a")
    win.seek(AT)
    fx, fy, fw, fh = win.preview.frame.frame_rect()
    assert fh > fw
    r = win.preview.frame.sub_overlay.text_rect()
    assert abs(r.bottom() - 0.68 * fh) < 1.5
    assert sr.canvas_of(win.doc.project) == (1080, 1920)


# ------------------------------------------------------------------ real libmpv
needs_libmpv = pytest.mark.skipif(libmpv.find_libmpv() is None, reason="libmpv not built (packaging/thirdparty)")


@needs_libmpv
@pytest.mark.media
def test_real_mpv_shows_the_nine_sixteen_canvas(qapp, qtbot, media):
    from src.ui_qt.player.controller import create_mpv
    ctl = PlayerController(create_mpv(vo="null", ao="null"))
    try:
        ctl.set_source(str(media["clip_16x9"]))
        qtbot.waitUntil(lambda: ctl._file_ready, timeout=5000)
        ctl.set_video_filter(pg.canvas_vf(T.set_aspect(F.design_project(), "9:16")))
        ctl.play()
        qtbot.waitUntil(lambda: (ctl.mpv.dwidth, ctl.mpv.dheight) == (540, 960), timeout=5000)
    finally:
        ctl.shutdown()
