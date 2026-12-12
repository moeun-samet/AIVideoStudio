"""T-Q3 and T-D1: the editor shell at 1440x900 matches editor-01-empty.html (region sizes
parsed from the design, 2 px tolerance; key colours sampled), splitter sizes and the rail
panel persist, the drop zone and import add media through the undo stack, and the title
and aspect edits are undoable and saved."""
import os
import re

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent  # noqa: E402

from src.core import project_store as ps  # noqa: E402
from src.core import segment_status, timeline  # noqa: E402
from src.ui_qt import prefs as prefs_mod  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.document import NEW_TITLE, EditorDocument  # noqa: E402
from src.ui_qt.editor_window import DEFAULT_H_SIZES, EditorWindow  # noqa: E402
from src.ui_qt.prefs import EditorPrefs  # noqa: E402
from src.ui_qt.preview_panel import local_video_paths  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from tests.conftest import ROOT  # noqa: E402

DESIGN = ROOT / "docs" / "editor-redesign" / "design" / "editor-01-empty.html"
CONFIG = {"default_voice": "piseth", "speech_speed": 1.06, "bg_audio_volume": 0.15}
TOL = 2


def design():
    html = DESIGN.read_text("utf-8")

    def one(pattern):
        m = re.search(pattern, html)
        assert m, pattern
        return [int(g) for g in m.groups()]

    return {
        "topbar.h": one(r'<HEADER style="height: (\d+)px')[0],
        "work.h": one(r'<DIV style="height: (\d+)px; flex: 0 0 \d+px; display: flex; min-height: 0">')[0],
        "rail.w": one(r'<NAV aria-label="Panels" style="width: (\d+)px')[0],
        "rail.tab": one(r'width:(\d+)px;height:(\d+)px;border:none;border-radius:6px;background:#2A2552'),
        "left.w": one(r'<ASIDE style="width: (\d+)px')[0],
        "inspector.w": one(r'<ASIDE aria-label="Inspector" style="width: (\d+)px')[0],
        "panel.header.h": one(r'<DIV style="height: (\d+)px; flex: 0 0 \d+px; display: flex; align-items: center; '
                              r'justify-content: space-between')[0],
        "title": one(r'<INPUT value="[^"]*" style="width: (\d+)px; height: (\d+)px'),
        "drop": one(r'<DIV style="width: (\d+)px; height: (\d+)px; border: 1.5px dashed'),
        "transport.h": one(r'<DIV style="height: (\d+)px; flex: 0 0 \d+px; display: flex; align-items: center; '
                           r'gap: 4px; padding: 0 12px; border-top')[0],
        "toolbar.h": one(r'<DIV style="height: (\d+)px; flex: 0 0 \d+px; display: flex; align-items: center; '
                         r'gap: 4px; padding: 0 12px; border-bottom')[0],
        "header.w": one(r'<DIV style="width: (\d+)px; flex: 0 0 \d+px; border-right')[0],
        "ruler.h": one(r'<DIV style="height: (\d+)px; border-bottom: 1px solid #2C2C33; position: relative; '
                       r'background: #17171B">')[0],
        "tracks": [int(h) for h in re.findall(r'<DIV style="height:(\d+)px;box-sizing:border-box;border-bottom', html)],
        "empty_text": "Timeline នឹងបង្ហាញនៅទីនេះ បន្ទាប់ពីនាំចូលវីដេអូ" in html,
    }


@pytest.fixture(autouse=True)
def tmp_prefs(tmp_path, monkeypatch):
    path = tmp_path / "editor_prefs.json"
    monkeypatch.setattr(prefs_mod, "prefs_path", lambda: path)
    return path


@pytest.fixture
def store(tmp_path):
    return ps.ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")


def sync_async(fn, on_done, on_error=None):
    try:
        result = fn()
    except Exception as exc:
        on_error(exc)
    else:
        on_done(result)


def fake_probe(path):
    return {"duration_us": 12_000_000, "has_video": True, "w": 1280, "h": 720, "fps": (30, 1),
            "codec": "h264", "has_audio": True, "sample_rate": 48000, "channels": 2}


@pytest.fixture
def window(qapp, qtbot, store):
    qss.apply_theme(qapp)
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    w = EditorWindow(session, config=CONFIG, document=doc)
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    qapp.processEvents()
    return w


def rect_of(w, widget):
    tl = widget.mapTo(w, QPoint(0, 0))
    return tl.x(), tl.y(), widget.width(), widget.height()


def near(a, b):
    return abs(a - b) <= TOL


# ------------------------------------------------------------------ T-D1


def test_regions_match_the_design(window):
    d = design()
    assert d["empty_text"]
    w = window
    assert rect_of(w, w.topbar) == (0, 0, 1440, d["topbar.h"])
    x, y, rw, rh = rect_of(w, w.rail)
    assert (x, y, rw) == (0, d["topbar.h"], d["rail.w"]) and near(rh, d["work.h"])
    x, y, lw, _ = rect_of(w, w.left)
    assert near(x, d["rail.w"]) and near(lw, d["left.w"])
    x, _, iw, _ = rect_of(w, w.inspector_stack)
    assert near(iw, d["inspector.w"]) and x + iw == 1440
    px, _, pw, _ = rect_of(w, w.preview)
    assert near(pw, 1440 - d["rail.w"] - d["left.w"] - d["inspector.w"])
    tx, ty, tw, th = rect_of(w, w.timeline)
    assert (tx, tw) == (0, 1440) and near(ty, d["topbar.h"] + d["work.h"]) and near(th, 900 - ty)
    assert w.preview.transport.height() == d["transport.h"]
    assert rect_of(w, w.preview.transport)[1] + d["transport.h"] == rect_of(w, w.preview)[1] + w.preview.height()
    assert w.timeline.toolbar.height() == d["toolbar.h"]
    assert w.timeline.headers.width() == d["header.w"]
    assert [w.timeline.headers.headers[t].height() for t in ("sub", "voice", "video", "orig_audio")] == d["tracks"]
    assert [w.rail.tabs["media"].width(), w.rail.tabs["media"].height()] == d["rail.tab"]
    assert w.media_panel.header.height() == d["panel.header.h"]
    assert w.project_inspector.header.height() == d["panel.header.h"]
    assert [w.topbar.title.width(), w.topbar.title.height()] == d["title"]
    assert [w.preview.drop_zone.width(), w.preview.drop_zone.height()] == d["drop"]


def test_key_colours_match_the_tokens(window):
    w = window
    img = w.grab().toImage()

    def at(widget, dx, dy):
        x, y, _, _ = rect_of(w, widget)
        return img.pixelColor(x + dx, y + dy).name().upper()

    C = tokens.color
    assert at(w.topbar, 700, 4) == C("bg.surface")
    assert at(w.rail, 28, 500) == C("bg.surface")
    assert at(w.rail.tabs["media"], 2, 26) == C("accent.soft.bg")          # selected tab
    assert at(w.left, 150, 520) == C("bg.panel")
    assert at(w.preview, 10, 10) == C("bg.app")
    assert at(w.inspector_stack, 150, 520) == C("bg.panel")
    assert at(w.preview.transport, 300, 24) == C("bg.timeline")
    assert at(w.timeline.toolbar, 900, 20) == C("bg.surface")
    assert at(w.timeline.headers, 70, 200) == C("bg.surface")
    assert at(w.timeline.lanes, 30, 2) == C("bg.panel")                    # ruler
    assert at(w.preview.drop_zone.button, 6, 18) == C("accent")
    assert at(w.timeline.headers, w.timeline.headers.width() - 1, 200) == C("border.default")


# ------------------------------------------------------------------ T-Q3


def test_empty_state(window):
    w = window
    assert w.topbar.title.text() == NEW_TITLE
    assert w.media_panel.empty.isVisible() and not w.media_panel.list_area.isVisible()
    assert [c.text_label.text() for c in w.media_panel.step_cards][0] == "នាំចូលវីដេអូថតអេក្រង់"
    assert w.preview.stack.currentIndex() == 0 and w.preview.drop_zone.isVisible()
    assert w.timeline.lanes.empty and not w.topbar.export.isEnabled()
    assert not w.topbar.undo.isEnabled() and not w.topbar.redo.isEnabled()
    assert w.project_inspector.length.value.text() == "00:00.00"
    assert w.project_inspector.voice.value.text() == "ពិសិដ្ឋ · 1.06×"
    assert w.project_inspector.orig.value.text() == "Duck 15%"
    assert {k: t.value_label.text() for k, t in w.project_inspector.tiles.items()} == \
        {segment_status.READY: "0", segment_status.STALE: "0", segment_status.DRAFT: "0", segment_status.ERROR: "0"}
    assert w.doc.save_state == "saved" and not w.doc.persisted


def test_opening_and_closing_without_edits_leaves_no_project(window, store):
    window.close()
    assert store.list_ids() == []


def test_rail_switches_panels_and_is_remembered(window, qtbot, tmp_prefs):
    w = window
    qtbot.mouseClick(w.rail.tabs["script"], Qt.MouseButton.LeftButton)
    assert w.left.currentWidget() is w.panels["script"]
    assert w.panels["script"].header.title.text() == "ស្គ្រីប (Script)"
    w.close()
    assert EditorPrefs(tmp_prefs).get("rail") == "script"


def test_splitter_sizes_are_saved_and_restored(qapp, qtbot, store, tmp_prefs):
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async)
    w = EditorWindow(session, config=CONFIG, document=doc)
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    w.h_split.setSizes([360, 700, 320])
    w.close()
    saved = EditorPrefs(tmp_prefs).get("h_split")
    assert saved[0] == 360
    w2 = EditorWindow(EditorSession(store), config=CONFIG,
                      document=EditorDocument(EditorSession(store), CONFIG, run_async=sync_async))
    qtbot.addWidget(w2)
    w2.resize(1440, 900)
    w2.show()
    assert w2.h_split.sizes()[0] == 360
    tmp_prefs.write_text("{not json", "utf-8")                 # unreadable prefs: defaults
    w3 = EditorWindow(EditorSession(store), config=CONFIG,
                      document=EditorDocument(EditorSession(store), CONFIG, run_async=sync_async))
    qtbot.addWidget(w3)
    w3.resize(1440, 900)
    w3.show()
    assert w3.h_split.sizes()[0] == DEFAULT_H_SIZES[0]


def mime_for(*paths):
    m = QMimeData()
    m.setUrls([QUrl.fromLocalFile(p) for p in paths])
    return m


def test_drop_zone_accepts_video_files_only(window, tmp_path):
    video, text = tmp_path / "rec.MOV", tmp_path / "notes.txt"
    video.write_bytes(b"x")
    text.write_text("x")
    assert local_video_paths(mime_for(str(video), str(text))) == [str(video)]
    zone = window.preview.drop_zone
    text_mime, video_mime = mime_for(str(text)), mime_for(str(video))   # events don't own them
    enter = QDragEnterEvent(QPointF(10, 10), Qt.DropAction.CopyAction, text_mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    zone.dragEnterEvent(enter)
    assert not enter.isAccepted()
    enter = QDragEnterEvent(QPointF(10, 10), Qt.DropAction.CopyAction, video_mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    zone.dragEnterEvent(enter)
    assert enter.isAccepted() and zone.highlight


def test_dropping_a_video_imports_it_and_saves_the_new_project(window, store, tmp_path, qtbot):
    video = tmp_path / "screen.mp4"
    video.write_bytes(b"\0" * 4096)
    zone = window.preview.drop_zone
    mime = mime_for(str(video))
    drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                      Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    zone.dropEvent(drop)
    w = window
    p = w.doc.project
    assert [m.path for m in p.media] == [os.path.abspath(str(video))]
    assert [(c.media, c.src_out_us) for c in p.timeline.video.clips] == [(p.media[0].id, 12_000_000)]
    assert p.settings["canvas"] == {"aspect": "original", "w": 1280, "h": 720}
    # widgets follow the model
    assert not w.media_panel.empty.isVisible() and len(w.media_panel.rows) == 1
    assert w.media_panel.rows[0].meta.text() == "00:12 · 1280×720"
    assert w.media_panel.header.meta.text() == "1 ឯកសារ"
    assert w.preview.stack.currentIndex() == 1 and w.topbar.export.isEnabled()
    assert w.project_inspector.size.value.text() == "1280×720"
    assert w.project_inspector.length.value.text() == "00:12.00"
    assert not w.timeline.lanes.empty
    # one undo step, and the new project is saved and locked
    assert w.doc.stack.undo_label.startswith("នាំចូលវីដេអូ")
    qtbot.waitUntil(lambda: w.doc.save_state == "saved")
    assert store.exists(p.id) and store.lock_owner(p.id)["pid"] == os.getpid()
    assert store.load(p.id).project.media[0].path == p.media[0].path
    w.topbar.undo.click()
    assert w.doc.project.media == [] and w.media_panel.empty.isVisible()
    w.close()
    assert not store.lock_path(p.id).exists()
    assert store.load(p.id).project.media == []                 # the undo was saved on close


def test_non_video_and_unreadable_files_are_reported(window, monkeypatch, tmp_path):
    shown = []
    monkeypatch.setattr("src.ui_qt.editor_window.QMessageBox.warning", lambda *a: shown.append(a[2]))
    window.doc.import_paths([str(tmp_path / "a.txt")])
    assert shown and "a.txt" in shown[-1]
    missing = tmp_path / "gone.mp4"                              # not on disk: probe skipped
    window.doc.import_paths([str(missing)])
    assert "gone.mp4" in shown[-1] and window.doc.project.media == []
    assert not window.doc.stack.can_undo


def test_title_and_aspect_are_undoable_edits(window, qtbot):
    w = window
    w.topbar.title.setFocus()
    w.topbar.title.setText("  វីដេអូ   បង្រៀន  ")
    w.topbar.title.editingFinished.emit()
    assert w.doc.project.title == "វីដេអូ បង្រៀន"
    assert w.windowTitle().startswith("វីដេអូ បង្រៀន - ")
    w.topbar.aspect.button("9:16").click()
    assert w.doc.project.settings["canvas"] == {"aspect": "9:16", "w": 1080, "h": 1920}
    assert w.topbar.undo.isEnabled() and not w.topbar.redo.isEnabled()
    w.topbar.undo.click()
    assert w.doc.project.settings["canvas"]["aspect"] == "original"
    assert w.topbar.aspect.value() == "original" and w.topbar.redo.isEnabled()
    w.topbar.redo.click()
    assert w.topbar.aspect.value() == "9:16"
    qtbot.waitUntil(lambda: w.doc.save_state == "saved")
    assert w.doc.persisted


def test_save_failure_is_shown(window, monkeypatch, qtbot):
    shown = []
    monkeypatch.setattr("src.ui_qt.editor_window.QMessageBox.warning", lambda *a: shown.append(a[2]))

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(window.session.store, "save", boom)
    window.doc.do(timeline.set_title, "x", label="Rename")
    qtbot.waitUntil(lambda: window.doc.save_state == "failed")
    assert window.topbar.save_label.text() == "រក្សាទុកមិនបាន" and "disk full" in shown[-1]


def test_importing_several_files_is_one_undo_step(window, tmp_path):
    a, b = tmp_path / "a.mp4", tmp_path / "b.mov"
    a.write_bytes(b"x")
    b.write_bytes(b"x")
    window.doc.import_paths([str(a), str(b)])
    assert [m.id for m in window.doc.project.media] == ["m_1", "m_2"]
    assert len(window.doc.stack) == 1
    window.doc.undo()
    assert window.doc.project.media == []


def test_a_new_project_undone_to_empty_is_not_saved(qapp, qtbot, store, tmp_path):
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=60_000)
    w = EditorWindow(session, config=CONFIG, document=doc)
    qtbot.addWidget(w)
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x")
    doc.import_paths([str(video)])
    assert doc.save_state == "unsaved"
    doc.undo()                                   # back to the pristine state before any save
    w.close()
    assert store.list_ids() == [] and not doc.persisted


def test_long_media_names_are_elided(window, qapp, tmp_path):
    """A long file name shortens with "…" instead of widening the 300 px panel (which pushed
    the status pill out and added a horizontal scrollbar)."""
    name = "ការបង្រៀនបង្កើតគណនី Gmail ថ្មី ជំហានទាំងអស់ final version 2026-12-12.mp4"
    clip = tmp_path / name
    clip.write_bytes(b"x")
    window.doc.import_paths([str(clip)])
    qapp.processEvents()
    panel = window.media_panel
    (row,) = panel.rows
    assert row.name.full_text == name and row.name.text().endswith("…") and row.name.text() != name
    assert row.name.toolTip() == str(clip)
    assert not panel.list_area.horizontalScrollBar().isVisible()
    pill = row.pill.mapTo(panel, row.pill.rect().topRight())
    assert pill.x() < panel.width()
