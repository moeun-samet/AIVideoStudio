"""P6a-1: the Home window and the shell. The Library page's cards, filters, search and
actions; card pictures; and Home <-> editor in one process with the lock taken and released."""
import json
import os
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent, QImage  # noqa: E402

from src.core import library as L  # noqa: E402
from src.core import project_store as ps  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt import app as qt_app  # noqa: E402
from src.ui_qt import bridge, toasts  # noqa: E402
from src.ui_qt.document import EditorDocument  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.home import library_page as LP  # noqa: E402
from src.ui_qt.home import thumbs as TH  # noqa: E402
from src.ui_qt.home.window import HomeWindow  # noqa: E402
from src.ui_qt.shell import AppShell  # noqa: E402
from src.ui_qt.theme import qss  # noqa: E402
from tests.test_library import lock_elsewhere, record, write_index  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async, tmp_prefs  # noqa: E402,F401
from tests.test_timeline import make_project  # noqa: E402


def fake_extract(path, out, offset, width):
    img = QImage(width, 270, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.red)
    img.save(out, "JPEG")
    return out


class Rig:
    """A HomeWindow whose confirm box, file opener and thumbnails are fakes."""

    def __init__(self, store, tmp_path):
        self.store, self.answer, self.asked, self.opened = store, True, [], []
        self.thumbs = TH.ThumbLoader(tmp_path / "thumbs", run_async=sync_async, extract=fake_extract)

    def make(self, library):
        page = LP.LibraryPage(library, thumbs=self.thumbs, confirm=self._ask, opener=self.opened.append,
                              revealer=lambda p: self.opened.append(("folder", p)))
        return HomeWindow(library, library_page=page)

    def _ask(self, _parent, title, text):
        self.asked.append(text)
        return self.answer


@pytest.fixture
def rig(store, tmp_path):                                    # noqa: F811
    return Rig(store, tmp_path)


@pytest.fixture
def home(qapp, qtbot, rig):
    def open_():
        qss.apply_theme(qapp)
        w = rig.make(L.Library(rig.store))
        qtbot.addWidget(w)
        w.show()
        qtbot.waitExposed(w)
        qapp.processEvents()
        return w
    return open_


# ------------------------------------------------------------------ Library page
def test_empty_library_says_how_to_start(home):
    page = home().library_page
    assert page.empty_title == LP.EMPTY_TITLE and page.shown() == []
    assert not page.clear_btn.isVisible() and page.import_btn.isVisible()


def test_cards_show_the_projects_in_columns(home, store):    # noqa: F811
    write_index(store, *[record(f"p{i}", updated_at=f"2026-12-0{i} 10:00", duration=65, segments=[{}] * i)
                         for i in range(1, 7)])
    page = home().library_page
    assert page.shown() == ["p6", "p5", "p4", "p3", "p2", "p1"]
    assert page.count.text() == "6 គម្រោង"
    cards = list(page.cards.values())
    row0 = [c for c in cards if c.y() == cards[0].y()]
    assert len(row0) == page._cols == 4 and len({c.width() for c in cards}) == 1
    assert cards[-1].x() == cards[1].x()                      # a short row keeps the columns
    right = row0[-1].geometry().right()
    assert page.scroll.viewport().width() - LP.MARGIN - 12 <= right <= page.scroll.viewport().width() - LP.MARGIN
    assert cards[0].meta.full_text == "2026-12-06 10:00 · 6 ឈុត"
    assert LP.clock(65) == "01:05" and LP.clock(3725) == "1:02:05"


def test_columns_follow_the_width(home, store, qapp):        # noqa: F811
    write_index(store, *[record(f"p{i}") for i in range(6)])
    w = home()
    w.resize(1100, 700)
    qapp.processEvents()
    assert w.library_page._cols == 3


def test_a_refresh_keeps_the_scroll_position(home, store, qapp):    # noqa: F811
    write_index(store, *[record(f"p{i}") for i in range(60)])
    page = home().library_page
    bar = page.scroll.verticalScrollBar()
    bar.setValue(900)
    page.cards["p20"].star.click()
    qapp.processEvents()
    assert bar.value() == 900 and page.item("p20").favorite


def test_filter_pills_and_search(home, store, qtbot):        # noqa: F811
    write_index(store, record("a", is_favorite=True), record("b", category="Khmer"), record("c", category="Khmer"))
    page = home().library_page
    page.pills["Khmer"].click()
    assert set(page.shown()) == {"b", "c"} and page.pills["Khmer"].isChecked()
    page.search.setText("c")
    qtbot.waitUntil(lambda: page.shown() == ["c"], timeout=2000)
    page.pills[L.FAVORITES].click()
    assert page.shown() == [] and page.empty_title == LP.NO_MATCH_TITLE
    page.search.clear()
    page._search_now()
    assert page.shown() == ["a"]


def test_star_category_and_menu(home, store, rig, tmp_path):  # noqa: F811
    out = tmp_path / "out.mp4"
    write_index(store, record("a", final_video_path=str(out)), record("b", category="Old name"))
    page = home().library_page
    page.cards["a"].star.click()
    assert page.item("a").favorite
    actions = {a.text(): a for a in page.build_menu("a").actions()}
    actions["បើកវីដេអូនាំចេញ (Open video)"].trigger()             # the file is not there
    assert rig.opened == [] and page.window().toasts.current.kind == toasts.ERROR
    out.write_bytes(b"x")
    actions["បើកវីដេអូនាំចេញ (Open video)"].trigger()
    actions["បើក Folder"].trigger()
    assert rig.opened == [str(out), ("folder", str(out))]
    menu = page.build_menu("b")
    assert not any("Open video" in a.text() for a in menu.actions())      # never exported
    cats = next(a.menu() for a in menu.actions() if a.menu())
    by = {a.text(): a for a in cats.actions()}
    assert by["Old name"].isChecked()                         # an older Library's own category
    by["Work"].trigger()
    assert page.item("b").category == "Work"


def test_delete_asks_and_a_locked_project_stays(home, store, rig):    # noqa: F811
    write_index(store, record("a"), record("b"), record("c"))
    lock_elsewhere(store, "b")
    page = home().library_page
    rig.answer = False
    page._delete("a")
    assert "a" in page.shown() and "a" in rig.asked[0]
    rig.answer = True
    page._delete("a")
    assert set(page.shown()) == {"b", "c"}
    page._delete("b")
    assert "b" in page.shown() and page.window().toasts.current.text == LP.LOCKED_NOTE
    page.clear_btn.click()
    assert page.shown() == ["b"] and "1" in page.window().toasts.current.text


def test_an_unreadable_index_is_reported(home, store):       # noqa: F811
    store.index_file.write_text("{broken", "utf-8")
    w = home()
    assert w.library_page.shown() == [] and w.toasts.current.kind == toasts.ERROR
    assert store.index_file.read_text("utf-8") == "{broken"


def test_card_opens_by_click_and_key(home, store, qtbot):    # noqa: F811
    write_index(store, record("a"))
    w = home()
    got = []
    w.openProjectRequested.connect(got.append)
    card = w.library_page.cards["a"]
    qtbot.mouseClick(card.thumb, Qt.MouseButton.LeftButton)
    qtbot.keyClick(card, Qt.Key.Key_Return)
    qtbot.mouseClick(card.star, Qt.MouseButton.LeftButton)    # not an open
    assert got == ["a", "a"]


# ------------------------------------------------------------------ pictures
def test_pictures_load_for_cards_in_view_and_are_cached(home, store, rig, tmp_path, qapp, qtbot):  # noqa: F811
    recs = []
    for i in range(40):
        f = tmp_path / f"v{i}.mp4"
        f.write_bytes(b"x" * (i + 1))
        recs.append(record(f"p{i:02d}", video_path=str(f), updated_at=f"2026-12-01 10:{59 - i:02d}"))
    write_index(store, *recs)
    page = home().library_page
    qtbot.waitUntil(lambda: page.cards["p00"].thumb.pixmap is not None, timeout=2000)
    assert page.cards["p39"].thumb.pixmap is None             # far below the view
    page.scroll.verticalScrollBar().setValue(page.scroll.verticalScrollBar().maximum())
    assert page.cards["p39"].thumb.pixmap is not None
    page.refresh()
    assert page.cards["p00"].thumb.pixmap is not None         # from memory, at once


def test_thumb_is_made_once_and_again_when_the_video_changes(tmp_path):
    video, calls = tmp_path / "v.mp4", []

    def extract(path, out, offset, width):
        calls.append(offset)
        return fake_extract(path, out, offset, width) if offset == "00:00:00" else None

    assert TH.make_thumb(str(video), tmp_path / "t", extract) is None and calls == []
    video.write_bytes(b"x")
    assert TH.make_thumb(str(video), tmp_path / "t", extract).width() == TH.WIDTH
    assert calls == ["00:00:01", "00:00:00"]                  # shorter than a second
    TH.make_thumb(str(video), tmp_path / "t", extract)
    assert len(calls) == 2
    video.write_bytes(b"xy")
    TH.make_thumb(str(video), tmp_path / "t", extract)
    assert len(calls) == 4 and len(list((tmp_path / "t").iterdir())) == 2


def test_a_real_frame(media, tmp_path):
    img = TH.make_thumb(str(media["clip_16x9"]), tmp_path)
    assert img is not None and img.width() == TH.WIDTH


# ------------------------------------------------------------------ shell
@pytest.fixture
def shell(qapp, qtbot, rig):
    qss.apply_theme(qapp)

    def editor(session):
        doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
        return EditorWindow(session, config=CONFIG, document=doc)      # the shell deletes it

    s = AppShell(rig.store, migrate=lambda pid, st: None, make_editor=editor, make_home=rig.make)
    yield s
    s._sweep.stop()                                          # conftest deletes the windows
    s.release_locks()


def saved(store, tmp_path, **kw):                            # noqa: F811
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x")
    p = make_project()
    p.media[0].path = str(video)
    for k, v in kw.items():
        setattr(p, k, v)
    store.save(p)
    return p


def test_home_to_editor_and_back(shell, store, tmp_path):    # noqa: F811
    p = saved(store, tmp_path, title="ចាស់")
    home = shell.show_home()
    home.library_page.cards[p.id].openRequested.emit(p.id)
    ed = shell.editor
    assert ed.isVisible() and not home.isVisible() and ed.geometry() == home.geometry()
    assert store.lock_owner(p.id)["pid"] == os.getpid()
    ed.topbar.titleEdited.emit("ថ្មី")
    ed.topbar.projects.click()
    assert home.isVisible() and not ed.isVisible() and shell.editor is None
    assert store.lock_owner(p.id) is None                     # free again
    assert home.library_page.cards[p.id].title.full_text == "ថ្មី"
    home.library_page.cards[p.id].openRequested.emit(p.id)     # and it opens a second time
    assert shell.editor is not ed and shell.editor.doc.project.title == "ថ្មី"


def test_closed_editors_are_deleted_when_no_job_is_left(shell, store, tmp_path, monkeypatch, qapp):  # noqa: F811
    from PySide6.QtCore import QCoreApplication, QEvent
    shell.show_home()
    ed, gone = shell.new_project(), []
    ed.destroyed.connect(lambda *_: gone.append(1))
    shell.show_home()
    monkeypatch.setattr(bridge, "_live", {object()})
    shell.sweep()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert gone == [] and shell._sweep.isActive()
    monkeypatch.setattr(bridge, "_live", set())
    shell.sweep()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert gone == [1] and not shell._sweep.isActive()


def test_a_project_open_elsewhere_keeps_home(shell, store, tmp_path):    # noqa: F811
    p = saved(store, tmp_path)
    lock_elsewhere(store, p.id)
    home = shell.show_home()
    shell.open_from_home(p.id)
    assert home.isVisible() and shell.editor is None and "another-machine" in home.toasts.current.text
    shell.open_from_home("proj_missing")
    assert home.isVisible() and "proj_missing" in home.toasts.current.text


def test_videos_chosen_on_home_start_a_project(shell, store, tmp_path):    # noqa: F811
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    home = shell.show_home()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(clip)), QUrl.fromLocalFile(str(tmp_path / "notes.txt"))])
    home.dropEvent(QDropEvent(QPointF(300, 300), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                              Qt.KeyboardModifier.NoModifier))
    assert [Path(m.path).name for m in shell.editor.doc.project.media] == ["clip.mp4"]
    shell.show_home()
    assert len(home.library_page.shown()) == 1


def test_an_untouched_new_project_leaves_nothing(shell, store):    # noqa: F811
    home = shell.show_home()
    home.new_btn.click()
    assert shell.editor.isVisible()
    shell.editor.topbar.projects.click()
    assert home.library_page.shown() == [] and store.list_ids() == []


def test_leaving_while_work_runs_asks(shell, monkeypatch):
    shell.show_home()
    ed = shell.new_project()
    answers = [False, True]
    monkeypatch.setattr(ed, "_ask_yes_no", lambda *_a: answers.pop(0))
    ed._cancel_event = __import__("threading").Event()
    ed.topbar.projects.click()
    assert shell.editor is ed and ed.isVisible()
    ed.topbar.projects.click()
    assert shell.editor is None and answers == [] and ed._cancel_event.is_set()


def test_the_library_category_reaches_the_editor(shell, store, tmp_path):    # noqa: F811
    p = saved(store, tmp_path)
    home = shell.show_home()
    home.library_page.library.set_category(p.id, "Work")
    shell.open_from_home(p.id)
    assert shell.editor.doc.project.category == "Work" and not shell.editor.doc.dirty


def test_a_finished_export_marks_the_project_exported(shell, store, tmp_path):    # noqa: F811
    p = saved(store, tmp_path)
    out = tmp_path / "final.mp4"
    out.write_bytes(b"x")
    home = shell.show_home()
    shell.open_from_home(p.id)
    doc = shell.editor.doc
    doc.apply_system(T.set_last_output, str(out))
    assert not doc.stack.can_undo                             # not an undo step
    shell.show_home()
    assert home.library_page.item(p.id).exported


def test_the_app_starts_on_home(store, qtbot, monkeypatch, tmp_path):    # noqa: F811
    monkeypatch.setattr("src.core.paths.CACHE_DIR", tmp_path / "cache")
    code, window, session = qt_app.run_editor([], store=store, migrate=lambda *_: None, exec_app=False)
    qtbot.addWidget(window)
    assert code == qt_app.EXIT_OK and isinstance(window, HomeWindow) and session is None
    assert window.isVisible() and window.current == "library"


def test_index_changes_by_another_process_show_on_activation(home, store, qapp):    # noqa: F811
    write_index(store, record("a"))
    w = home()
    data = json.loads(store.index_file.read_text("utf-8"))
    time.sleep(0.01)
    write_index(store, record("new"), *data)
    w.library_page.refresh(force=False)
    assert set(w.library_page.shown()) == {"a", "new"}
