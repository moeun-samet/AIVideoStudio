"""T-Q6: the shortcut registry and the overlay (editor-08-shortcuts.html). The overlay rows
are compared with the rows parsed from the design; single keys go to a focused text field
(Space types a space), Ctrl/⌘ shortcuts work outside it, and `?` / Esc / a scrim click
open and close the overlay."""
import html as htmllib
import re

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QPlainTextEdit, QPushButton  # noqa: E402

from src.ui_qt import shortcuts  # noqa: E402
from src.ui_qt.dialogs import shortcuts_overlay as so  # noqa: E402
from src.ui_qt.theme import tokens  # noqa: E402
from tests.conftest import ROOT  # noqa: E402
from tests.test_qt_shell import store, tmp_prefs, window  # noqa: E402,F401

DESIGN = ROOT / "docs" / "editor-redesign" / "design" / "editor-08-shortcuts.html"


def text(fragment):
    return htmllib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def design_groups():
    """[(group title, [(label, [keys])])] from the design's dialog."""
    page = DESIGN.read_text("utf-8")
    dialog = page[page.index('role="dialog" aria-label="Keyboard shortcuts"'):]
    groups = []
    for block in re.split(r'(?=<SPAN style="font-size: 12px; font-weight: 700; color: #A1A1AA; '
                          r'letter-spacing: 0\.04em">)', dialog)[1:]:
        title = text(re.match(r"<SPAN[^>]*>(.*?)</SPAN>", block).group(1))
        rows = []
        for label, keys in re.findall(r'height: 30px">\s*<SPAN>(.*?)</SPAN>\s*<SPAN style="display: flex; '
                                      r'gap: 4px">(.*?)</SPAN>\s*</DIV>', block, re.S):
            rows.append((text(label), [text(k) for k in re.findall(r"<KBD[^>]*>(.*?)</KBD>", keys)]))
        groups.append((title, rows))
    return page, groups


@pytest.fixture
def active(window, qtbot, qapp):
    window.activateWindow()
    window.setFocus()
    qapp.processEvents()
    return window


def focus(qapp, widget):
    widget.setFocus()
    qapp.processEvents()
    assert QApplication.focusWidget() is widget


# ------------------------------------------------------------------ registry


def test_overlay_rows_equal_the_design():
    _, groups = design_groups()
    assert len(groups) == 4 and sum(len(r) for _, r in groups) == 15
    mine = [(title, [(s.label, list(s.keys)) for s in rows]) for title, rows in shortcuts.overlay_groups()]
    assert mine == groups


def test_registry_ids_and_sequences_are_unique():
    ids = [s.id for s in shortcuts.REGISTRY]
    assert len(ids) == len(set(ids))
    seqs = [QKeySequence(q).toString() for s in shortcuts.REGISTRY for q in s.sequences]
    assert len(seqs) == len(set(seqs))
    assert all(QKeySequence(q).count() == 1 for s in shortcuts.REGISTRY for q in s.sequences)
    assert {s.group for s in shortcuts.REGISTRY} == {k for k, _ in shortcuts.GROUPS}
    with pytest.raises(KeyError):
        shortcuts.by_id("nope")


def test_overlay_card_matches_the_design(window, qapp):
    page, groups = design_groups()
    ov = window.overlay
    window.topbar.help.click()
    qapp.processEvents()
    assert ov.isVisible() and ov.geometry() == window.rect()
    card = ov.card
    assert f"width: {card.width()}px" in page and card.width() == so.CARD_W
    assert re.search(r'<DIV style="height: 52px[^"]*border-bottom: 1px solid #2C2C33"><SPAN[^>]*>'
                     + re.escape(so.TITLE) + r'</SPAN><SPAN[^>]*>' + re.escape(so.HINT), page)
    assert card.close_button.size().width() == 30 and card.close_button.height() == 30
    assert [g.text() for g in card.groups] == [t for t, _ in groups]
    assert [r.label.text() for r in card.rows] == [lbl for _, rows in groups for lbl, _ in rows]
    assert [[k.text() for k in r.keycaps] for r in card.rows] == [k for _, rows in groups for _, k in rows]
    assert all(r.height() == 30 for r in card.rows)
    assert all(k.height() == 24 and k.width() >= 24 for r in card.rows for k in r.keycaps)
    # the two-column grid: playback | editing, timeline | app
    xs = [g.mapTo(card, QPoint(0, 0)).x() for g in card.groups]
    assert xs[0] == xs[2] and xs[1] == xs[3] and xs[1] > xs[0]
    assert re.search(r"background: " + re.escape(tokens.COLORS["scrim"]) + r"; display: flex", page)
    # centred over the window
    c = card.geometry().center()
    assert abs(c.x() - window.width() // 2) <= 2 and abs(c.y() - window.height() // 2) <= 2


# ------------------------------------------------------------------ open / close


def test_question_mark_opens_and_escape_closes(active, qtbot, qapp):
    ov = active.overlay
    # The offscreen key mapper matches key+modifiers literally; the Cocoa and Windows mappers
    # also try the key without the Shift that produced it, so a real Shift+/ matches "?".
    qtbot.keyClick(active, Qt.Key.Key_Question)
    qapp.processEvents()
    assert ov.isVisible()
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Escape)
    assert not ov.isVisible()
    active.topbar.help.click()
    assert ov.isVisible()
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Question, Qt.KeyboardModifier.ShiftModifier)
    assert not ov.isVisible()


def test_scrim_click_closes_but_card_click_does_not(active, qtbot, qapp):
    ov = active.overlay
    ov.open()
    qapp.processEvents()
    qtbot.mouseClick(ov, Qt.MouseButton.LeftButton, pos=ov.card.geometry().center())
    assert ov.isVisible()
    qtbot.mouseClick(ov, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    assert not ov.isVisible()
    ov.open()
    ov.card.close_button.click()
    assert not ov.isVisible()


def test_overlay_follows_the_window_size(window, qapp):
    window.overlay.open()
    window.resize(1600, 1000)
    qapp.processEvents()
    assert window.overlay.geometry() == window.rect()


# ------------------------------------------------------------------ key routing


def test_space_types_in_a_text_field_and_plays_elsewhere(active, qtbot, qapp):
    played = []
    active.shortcuts.on("play_pause", played.append)
    title = active.topbar.title
    focus(qapp, title)
    title.setText("ab")
    qtbot.keyClicks(title, " c")
    assert title.text() == "ab c" and played == []
    qtbot.keyClicks(title, "s")       # the split key, typed as a letter
    assert title.text() == "ab cs"
    focus(qapp, active.timeline.lanes.view)
    qtbot.keyClick(active.timeline.lanes.view, Qt.Key.Key_Space)
    assert played == ["Space"]


def test_ctrl_z_undoes_outside_text_fields(active, qtbot, qapp):
    active.topbar.titleEdited.emit("Renamed")
    assert active.doc.project.title == "Renamed"
    view = active.timeline.lanes.view
    focus(qapp, view)
    qtbot.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert active.doc.project.title != "Renamed"
    qtbot.keyClick(view, Qt.Key.Key_Z,
                   Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert active.doc.project.title == "Renamed"


def with_media(window, tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    window.doc.import_paths([str(clip)])
    assert not window.timeline.lanes.empty


def test_snap_and_zoom_keys(active, qtbot, qapp, tmp_path):
    tb = active.timeline.toolbar
    view = active.timeline.lanes.view
    focus(qapp, view)
    assert tb.snap.isChecked()
    qtbot.keyClick(view, Qt.Key.Key_N)
    assert not tb.snap.isChecked()
    assert not tb.zoom.isEnabled()          # nothing to zoom before a video is imported
    with_media(active, tmp_path)
    focus(qapp, view)
    assert tb.zoom.isEnabled()
    start = tb.zoom.value()
    qtbot.keyClick(view, Qt.Key.Key_Equal)
    assert tb.zoom.value() == start + 10
    qtbot.keyClick(view, Qt.Key.Key_Minus)
    qtbot.keyClick(view, Qt.Key.Key_Minus)
    assert tb.zoom.value() == start - 10


def test_overlay_blocks_other_shortcuts(active, qtbot, qapp):
    tb = active.timeline.toolbar
    assert tb.snap.isChecked()
    active.overlay.open()
    qapp.processEvents()
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_N)
    assert tb.snap.isChecked()
    assert active.shortcuts.trigger("snap") is False
    assert active.shortcuts.trigger("shortcuts") is True and not active.overlay.isVisible()
    assert active.shortcuts.trigger("snap") is True and not tb.snap.isChecked()


def test_unbound_shortcuts_do_nothing(window):
    del window.shortcuts.handlers["regenerate"]                 # R is bound since P3-3
    assert window.shortcuts.trigger("regenerate") is False
    with pytest.raises(KeyError):
        window.shortcuts.on("bogus", lambda _k: None)


def test_text_input_detection(qapp):
    combo = QComboBox()
    assert not shortcuts.is_text_input(combo)
    combo.setEditable(True)
    assert shortcuts.is_text_input(combo)
    ro = QPlainTextEdit()
    ro.setReadOnly(True)
    assert not shortcuts.is_text_input(ro)
    assert shortcuts.is_text_input(QLineEdit()) and shortcuts.is_text_input(QPlainTextEdit())
    assert not shortcuts.is_text_input(QPushButton()) and not shortcuts.is_text_input(None)


def test_close_removes_the_focus_guard(window, monkeypatch, qapp):
    removed = []
    monkeypatch.setattr(qapp, "removeEventFilter", lambda f: removed.append(f))
    window.close()
    assert window.shortcuts.guard in removed


def test_focus_guard_claims_plain_keys_in_text_inputs(qapp, qtbot):
    """Backstop for text widgets that do not claim plain keys themselves (QLineEdit does)."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    from PySide6.QtWidgets import QVBoxLayout, QWidget

    guard = shortcuts.TextFocusGuard()
    host = QWidget()
    qtbot.addWidget(host)
    lay = QVBoxLayout(host)
    edit, button = QLineEdit(), QPushButton("x")
    lay.addWidget(edit)
    lay.addWidget(button)
    host.show()
    host.activateWindow()
    qtbot.waitExposed(host)

    def override(target, key, mods=Qt.KeyboardModifier.NoModifier):
        focus(qapp, target)
        ev = QKeyEvent(QEvent.Type.ShortcutOverride, key, mods)
        ev.ignore()
        assert guard.eventFilter(target, ev) is False
        seen.append((key, ev.modifiers(), QApplication.focusWidget()))
        return ev.isAccepted()

    seen = []

    assert override(edit, Qt.Key.Key_Space)
    assert override(edit, Qt.Key.Key_Z, Qt.KeyboardModifier.ShiftModifier)
    assert not override(edit, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier), seen[-1]
    assert not override(edit, Qt.Key.Key_S, Qt.KeyboardModifier.AltModifier), seen[-1]
    assert not override(button, Qt.Key.Key_Space)
