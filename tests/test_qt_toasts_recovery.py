"""P2-4 (T-U*, T-P3): toasts with Undo (design editor-04), error toasts instead of modal boxes,
the 5 s autosave and the recovery dialog after a simulated crash."""
import os
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from src.core import project_store as PS  # noqa: E402
from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt import toasts as TS  # noqa: E402
from src.ui_qt.dialogs import recovery as R  # noqa: E402
from src.ui_qt.timeline import scale  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = timecode.US_PER_S


# ------------------------------------------------------------------ toast widgets


def test_toast_kinds_action_and_auto_hide(qapp, qtbot, monkeypatch):
    host_w = QWidget()
    qtbot.addWidget(host_w)
    host_w.resize(800, 600)
    host_w.show()
    host = TS.ToastHost(host_w, lambda: QRect(0, 0, 600, 400))
    hits = []
    t = host.show("បានបំបែក", TS.INFO, TS.UNDO_TEXT, lambda: hits.append(1))
    assert t.isVisible() and t.text == "បានបំបែក" and t.action.text() == TS.UNDO_TEXT
    assert t.dot.color == "accent" and t.timer.interval() == TS.HIDE_AFTER_MS
    # bottom-right of the anchor, 20 px in from the right and 18 px up from the bottom
    g = t.geometry()
    assert g.right() == 600 - 1 - TS.MARGIN_RIGHT and g.bottom() == 400 - 1 - TS.MARGIN_BOTTOM
    qtbot.mouseClick(t.action, Qt.MouseButton.LeftButton)
    assert hits == [1] and host.visible() is None
    # a new toast replaces the old one; errors are red
    first = host.show("one")
    second = host.show("two", TS.ERROR)
    assert not first.isVisible() and host.current is second and second.dot.color == "#EF4444"
    assert "#2A1717" in second.styleSheet() and second.action is None
    monkeypatch.setattr(TS, "HIDE_AFTER_MS", 30)
    third = host.show("short")
    qtbot.waitUntil(lambda: host.visible() is None, timeout=2000)
    assert host.current is None or not third.isVisible()


def test_recovery_message_shows_the_time():
    now = time.mktime((2026, 12, 20, 15, 0, 0, 0, 0, -1))
    msg = R.message(now - 3600, now=now)
    assert msg.startswith("មានការកែប្រែមិនទាន់រក្សាទុក ពីម៉ោង 14:00")
    assert "19/12/2026 15:00" in R.message(now - 86400, now=now)


# ------------------------------------------------------------------ in the editor


@pytest.fixture
def win(qapp, qtbot, store):
    w = make_window(qapp, qtbot, store, F.design_project(draft=8))
    lanes = w.timeline.lanes
    lanes.set_zoom(scale.fit_pps(90 * S, lanes.lanes_width()), 0)
    qapp.processEvents()
    return w


def test_split_toast_offers_undo(win, qtbot):
    win.seek(10 * S)
    win._on_timeline_tool("split")
    t = win.toasts.visible()
    assert t is not None and t.text == "បានបំបែកឃ្លីបនៅ 00:10.00 (Split)"
    assert t.action.text() == "មិនធ្វើវិញ (Undo)"
    assert len(win.doc.project.timeline.video.clips) == 3
    qtbot.mouseClick(t.action, Qt.MouseButton.LeftButton)
    assert len(win.doc.project.timeline.video.clips) == 2 and win.toasts.visible() is None


def test_toast_undo_does_not_undo_a_later_edit(win, qtbot):
    win.seek(10 * S)
    win._on_timeline_tool("split")
    t = win.toasts.current
    action = t.action
    win.doc.do(T.set_title, "later", label="rename")          # a later edit; the toast is still up
    qtbot.mouseClick(action, Qt.MouseButton.LeftButton)
    assert win.doc.project.title == "later" and len(win.doc.project.timeline.video.clips) == 3


def test_delete_toasts_and_their_place_beside_the_inspector(win, qtbot):
    lanes = win.timeline.lanes
    lanes.select_clip("video", "c_2")
    assert win.inspector_stack.isVisible()
    win.seek(60 * S)
    win._on_timeline_tool("split")
    t = win.toasts.visible()
    g = t.geometry()
    insp_left = win.inspector_stack.mapTo(win, QPoint(0, 0)).x()
    timeline_top = win.timeline.mapTo(win, QPoint(0, 0)).y()
    assert abs((insp_left - 1 - g.right()) - TS.MARGIN_RIGHT) <= 2
    assert abs((timeline_top - 1 - g.bottom()) - TS.MARGIN_BOTTOM) <= 6        # the splitter handle sits between
    win._on_timeline_tool("ripple")
    assert win.toasts.visible().text == "បានលុប និងបង្រួមចន្លោះ (Ripple Delete)"
    win.doc.undo()
    lanes.select_clip("voice", "v_2")
    win._on_timeline_tool("delete")
    assert win.toasts.visible().text == "បានលុបឃ្លា (Delete)"
    qtbot.mouseClick(win.toasts.visible().action, Qt.MouseButton.LeftButton)
    assert any(s.id == "s_2" for s in win.doc.project.segments)


def test_errors_are_toasts(win):
    win.seek(5000 * S)                      # past the end: nothing to split
    win._on_timeline_tool("split")
    t = win.toasts.visible()
    assert t is not None and t.kind == TS.ERROR and t.action is None


def test_autosave_every_5_s_while_unsaved(win, monkeypatch, qtbot):
    store = win.session.store
    assert win.autosaver.interval_s == PS.AUTOSAVE_INTERVAL_S == 5.0
    assert win._autosave_timer.isActive() and win._autosave_timer.interval() == 1000
    win.doc.save()
    clock = [0.0]
    win.autosaver = PS.Autosaver(store, lambda: win.doc.project, lambda: win.doc.dirty, clock=lambda: clock[0])

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(store, "save", boom)                 # edits stay unsaved
    win.doc.do(T.set_title, "unsaved", label="rename")
    qtbot.waitUntil(lambda: win.doc.save_state == "failed")
    auto = store.project_dir(win.doc.project.id) / PS.AUTOSAVE_FILE
    clock[0] = 4.0
    win._autosave_timer.timeout.emit()
    assert not auto.exists()
    clock[0] = 5.5
    win._autosave_timer.timeout.emit()
    assert auto.exists() and store.load_autosave(win.doc.project.id).title == "unsaved"


def crashed_project(store):
    """A saved project, then an autosave with later edits (the editor crashed before saving)."""
    p = F.design_project()
    p.title = "Saved title"
    store.save(p)
    q = T.set_title(p, "Edited before the crash")
    path = store.autosave(q)
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    return p


def test_recovery_restore_after_a_crash(qapp, qtbot, store):
    p = crashed_project(store)
    w = make_window(qapp, qtbot, store, store.load(p.id).project)
    qtbot.waitUntil(lambda: w.recovery_dialog is not None and w.recovery_dialog.isVisible())
    dlg = w.recovery_dialog
    assert dlg.text.text().startswith("មានការកែប្រែមិនទាន់រក្សាទុក ពីម៉ោង")
    assert (dlg.restore.text(), dlg.discard.text()) == (R.RESTORE_TEXT, R.DISCARD_TEXT)
    qtbot.mouseClick(dlg.restore, Qt.MouseButton.LeftButton)
    assert w.doc.project.title == "Edited before the crash" and not dlg.isVisible()
    qtbot.waitUntil(lambda: w.doc.save_state == "saved")
    assert store.recovery_info(p.id) is None and store.load(p.id).project.title == "Edited before the crash"
    w.doc.undo()                                           # the restore is one undo step
    assert w.doc.project.title == "Saved title"


def test_recovery_discard_keeps_the_saved_project(qapp, qtbot, store):
    p = crashed_project(store)
    w = make_window(qapp, qtbot, store, store.load(p.id).project)
    qtbot.waitUntil(lambda: w.recovery_dialog is not None and w.recovery_dialog.isVisible())
    qtbot.mouseClick(w.recovery_dialog.discard, Qt.MouseButton.LeftButton)
    assert w.doc.project.title == "Saved title" and store.recovery_info(p.id) is None
    assert not (store.project_dir(p.id) / PS.AUTOSAVE_FILE).exists()


def test_no_dialog_without_a_newer_autosave(qapp, qtbot, store):
    p = F.design_project()
    store.save(p)
    w = make_window(qapp, qtbot, store, store.load(p.id).project)
    qapp.processEvents()
    assert w.recovery_dialog is None
