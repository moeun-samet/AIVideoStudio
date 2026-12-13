"""T-K2 (P1-9): KhmerTextEdit keeps composed Khmer input.

Typing is simulated the way the platforms deliver it: Windows NiDA and the macOS Khmer
layouts send one code point per key (coeng U+17D2 is its own key), and input methods send
pre-edit text before committing. The text that arrives is kept exactly (coeng stacks,
ZERO WIDTH SPACE word breaks, ZWNJ); every line gets the 1.75 leading; shortcuts never fire
while the field has focus. A real keyboard pass is in the manual QA list (docs/editor-redesign/QA.md).
"""
import json
import unicodedata

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QMimeData, Qt  # noqa: E402
from PySide6.QtGui import QColor, QInputMethodEvent, QKeyEvent, QTextBlockFormat  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from src.ui_qt import shortcuts  # noqa: E402
from src.ui_qt.khmer_text import LINE_HEIGHT_PERCENT, KhmerTextEdit  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from tests.conftest import ROOT  # noqa: E402
from tests.test_qt_shell import store, tmp_prefs, window  # noqa: E402,F401

CORPUS = {e["id"]: e["text"] for e in json.loads(
    (ROOT / "tests" / "fixtures" / "khmer_corpus.json").read_text("utf-8"))["entries"]}
TYPED = ("greeting", "coeng_double", "coeng_ro", "vowels_split", "vowels_above_below", "robat",
         "independent_vowels", "digits_punct", "mixed_latin", "zwsp", "repeat_sign", "single_cluster")
COENG = "្"
ZWSP, ZWNJ = "​", "‌"


@pytest.fixture
def edit(qapp, qtbot):
    qss.apply_theme(qapp)
    host = QWidget()
    qtbot.addWidget(host)
    lay = QVBoxLayout(host)
    e = KhmerTextEdit()
    other = KhmerTextEdit()
    lay.addWidget(e)
    lay.addWidget(other)
    host.resize(420, 300)
    host.show()
    qtbot.waitExposed(host)
    host.activateWindow()
    e.setFocus()
    qapp.processEvents()
    e.other = other
    e.host = host                # keep the window (and its children) alive
    return e


def type_code_points(qtbot, widget, text):
    """One key event per code point, as NiDA (Windows) and the macOS Khmer layouts send them."""
    for ch in text:
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(widget, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, ch))


def tops(edit):
    lay = edit.document().documentLayout()
    out, b = [], edit.document().firstBlock()
    while b.isValid():
        out.append(lay.blockBoundingRect(b).top())
        b = b.next()
    return out


@pytest.mark.parametrize("key", TYPED)
def test_typed_code_points_are_kept_exactly(edit, qtbot, key):
    text = CORPUS[key]
    type_code_points(qtbot, edit, text)
    assert edit.toPlainText() == text
    assert edit.text() == unicodedata.normalize("NFC", text)


def test_coeng_stacks_and_invisible_marks_survive(edit, qtbot):
    text = "ស" + COENG + "ត" + COENG + "រី" + ZWSP + "កាត" + ZWNJ + "់"
    type_code_points(qtbot, edit, text)
    got = edit.toPlainText()
    assert got == text and got.count(COENG) == 2 and ZWSP in got and ZWNJ in got


def test_text_is_nfc_like_the_project_stores_it(edit, qtbot):
    type_code_points(qtbot, edit, "ចុច Cafe\u0301 ")
    assert edit.toPlainText().endswith("Cafe\u0301 ") and edit.text() == "ចុច Café "


def test_input_method_preedit_then_commit(edit, qapp):
    seen = []
    edit.edited.connect(seen.append)
    pre = QInputMethodEvent("ស" + COENG, [])
    QApplication.sendEvent(edit, pre)
    assert edit.toPlainText() == ""                     # pre-edit is shown, not stored
    commit = QInputMethodEvent("", [])
    commit.setCommitString("ស" + COENG + "ត")
    QApplication.sendEvent(edit, commit)
    assert edit.toPlainText() == "ស" + COENG + "ត"
    pre = QInputMethodEvent("ី", [])
    QApplication.sendEvent(edit, pre)
    commit = QInputMethodEvent("", [])
    commit.setCommitString("ី")
    QApplication.sendEvent(edit, commit)
    assert edit.toPlainText() == "ស្តី" and seen[-1] == "ស្តី"
    # cancelling a pre-edit leaves nothing behind
    QApplication.sendEvent(edit, QInputMethodEvent("ក", []))
    QApplication.sendEvent(edit, QInputMethodEvent("", []))
    assert edit.toPlainText() == "ស្តី"


def test_every_line_has_the_khmer_leading(edit, qtbot, qapp):
    type_code_points(qtbot, edit, CORPUS["greeting"])
    qtbot.keyClick(edit, Qt.Key.Key_Return)
    type_code_points(qtbot, edit, CORPUS["coeng_double"])
    mime = QMimeData()
    mime.setText("\n" + CORPUS["robat"] + "\n" + CORPUS["zwsp"])
    edit.insertFromMimeData(mime)
    qapp.processEvents()
    doc = edit.document()
    assert doc.blockCount() == 4
    b = doc.firstBlock()
    while b.isValid():
        fmt = b.blockFormat()
        assert fmt.lineHeightType() == QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
        assert round(fmt.lineHeight()) == LINE_HEIGHT_PERCENT == 175
        b = b.next()
    t = tops(edit)
    line_h = doc.firstBlock().layout().lineAt(0).height()
    assert all(abs((t[i + 1] - t[i]) - line_h * 1.75) <= 1 for i in range(len(t) - 1))


def test_set_text_and_rich_paste(edit, qtbot, qapp):
    seen = []
    edit.edited.connect(seen.append)
    edit.set_text(CORPUS["vowels_split"] + "\n" + CORPUS["coeng_ro"])
    assert seen == [] and edit.toPlainText() == CORPUS["vowels_split"] + "\n" + CORPUS["coeng_ro"]
    assert not edit.document().isUndoAvailable()          # set_text starts a new history
    assert len(set(tops(edit))) == 2 and tops(edit)[1] - tops(edit)[0] > 30
    edit.set_text("")
    mime = QMimeData()
    mime.setHtml("<b style='color:red'>ដិត</b>")
    mime.setText("ដិត")
    edit.insertFromMimeData(mime)
    assert edit.toPlainText() == "ដិត"
    fmt = edit.document().firstBlock().begin().fragment().charFormat()
    assert fmt.fontWeight() <= 400 and fmt.foreground().color() != QColor("red")
    assert seen and seen[-1] == "ដិត"


def test_undo_takes_back_typing_without_extra_steps(edit, qtbot):
    type_code_points(qtbot, edit, "ក")
    assert edit.toPlainText() == "ក"
    edit.undo()
    assert edit.toPlainText() == ""
    edit.redo()
    assert edit.toPlainText() == "ក"


def test_cursor_moves_by_cluster_and_backspace_by_code_point(edit, qtbot):
    """Qt's default text editing: arrows step over a whole cluster (ស្ត្រី is one), Backspace
    removes the last code point so a wrong sign can be fixed without retyping the stack."""
    type_code_points(qtbot, edit, CORPUS["single_cluster"])
    end = edit.textCursor().position()
    qtbot.keyClick(edit, Qt.Key.Key_Left)
    assert edit.textCursor().position() == 0 and end == len(CORPUS["single_cluster"])
    qtbot.keyClick(edit, Qt.Key.Key_End)
    qtbot.keyClick(edit, Qt.Key.Key_Backspace)
    assert edit.toPlainText() == CORPUS["single_cluster"][:-1]


def test_style_and_focus_border(edit, qtbot, qapp):
    assert edit.font().pixelSize() == tokens.TYPE_SIZE["inspector"]
    assert edit.acceptRichText() is False and edit.tabChangesFocus()

    def border(w):
        return QColor(w.grab().toImage().pixel(w.width() // 2, 0)).name().upper()

    assert edit.hasFocus() and border(edit) == tokens.COLORS["accent"]
    assert border(edit.other) == tokens.COLORS["border.default"]
    inside = edit.grab().toImage().pixel(5, edit.height() // 2)
    assert QColor(inside).name().upper() == tokens.COLORS["bg.input"]
    assert shortcuts.is_text_input(edit)
    edit.setReadOnly(True)
    assert not shortcuts.is_text_input(edit)


def test_single_keys_type_instead_of_firing_shortcuts(window, qtbot, qapp):
    played, split = [], []
    window.shortcuts.on("play_pause", played.append)
    window.shortcuts.on("split", split.append)
    edit = KhmerTextEdit(parent=window.project_inspector)
    edit.setGeometry(10, 300, 280, 120)
    edit.show()
    window.activateWindow()
    edit.setFocus()
    qapp.processEvents()
    assert QApplication.focusWidget() is edit
    qtbot.keyClicks(edit, "s s")
    type_code_points(qtbot, edit, "ស")
    assert edit.toPlainText() == "s sស" and played == [] and split == []
    qtbot.keyClick(edit, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)    # the field's own undo
    assert edit.toPlainText() != "s sស"
    window.timeline.lanes.view.setFocus()
    qapp.processEvents()
    qtbot.keyClick(window.timeline.lanes.view, Qt.Key.Key_Space)
    assert played == ["Space"]
