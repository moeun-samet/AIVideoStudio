"""
Recovery dialog (plan 3.5, 4.3): the project has an autosave newer than its last save (the
editor quit or crashed with unsaved edits). "មានការកែប្រែមិនទាន់រក្សាទុក ពីម៉ោង HH:MM ..."
with Restore (primary) and Discard (danger). Opened window-modal without blocking, so the
editor decides what to do from the `restoreChosen` / `discardChosen` signals.
"""
import time
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.ui_qt.theme import tokens
from src.ui_qt import widgets as W

C = tokens.color
WIDTH = 440
TITLE = "ស្ដារការកែប្រែ (Recover)"
RESTORE_TEXT = "ស្ដារវិញ (Restore)"
DISCARD_TEXT = "បោះចោល (Discard)"


def message(autosave_time: float, now: Optional[float] = None) -> str:
    """"មានការកែប្រែមិនទាន់រក្សាទុក ពីម៉ោង 14:05" (with the date when it is not today)."""
    t = time.localtime(autosave_time)
    today = time.localtime(time.time() if now is None else now)
    when = time.strftime("%H:%M", t)
    if (t.tm_year, t.tm_yday) != (today.tm_year, today.tm_yday):
        when = time.strftime("%d/%m/%Y %H:%M", t)
    return (f"មានការកែប្រែមិនទាន់រក្សាទុក ពីម៉ោង {when}។ "
            "ស្ដារវិញ ដើម្បីបន្តពីកន្លែងដែលអ្នកបានឈប់ ឬបោះចោល ដើម្បីប្រើកំណែដែលបានរក្សាទុកចុងក្រោយ។")


class RecoveryDialog(QDialog):
    restoreChosen = Signal()
    discardChosen = Signal()

    def __init__(self, autosave_time: float, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setFixedWidth(WIDTH)
        self.setObjectName("RecoveryDialog")
        self.setStyleSheet(f"#RecoveryDialog {{ background: {C('bg.surface')}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        header = QFrame()
        header.setFixedHeight(52)
        header.setObjectName("RecoveryHeader")
        header.setStyleSheet(f"#RecoveryHeader {{ border-bottom: 1px solid {C('border.default')}; }}")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 0, 20, 0)
        hl.addWidget(W.label(TITLE, 16, 700))
        lay.addWidget(header)
        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 16)
        self.text = W.label(message(autosave_time), tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.text.setWordWrap(True)
        body.addWidget(self.text)
        lay.addLayout(body)
        footer = QFrame()
        footer.setObjectName("RecoveryFooter")
        footer.setStyleSheet(f"#RecoveryFooter {{ border-top: 1px solid {C('border.default')}; }}")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 12, 20, 12)
        fl.setSpacing(8)
        fl.addStretch(1)
        self.discard = W.secondary_button(DISCARD_TEXT)
        self.discard.setProperty("variant", "danger")
        self.restore = W.primary_button(RESTORE_TEXT)
        self.restore.setDefault(True)
        fl.addWidget(self.discard)
        fl.addWidget(self.restore)
        lay.addWidget(footer)
        self.restore.clicked.connect(self._restore)
        self.discard.clicked.connect(self._discard)

    def _restore(self) -> None:
        self.accept()
        self.restoreChosen.emit()

    def _discard(self) -> None:
        self.reject()
        self.discardChosen.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:           # closing without a choice keeps both files
            self.reject()
            e.accept()
            return
        super().keyPressEvent(e)
