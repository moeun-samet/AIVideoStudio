"""
Khmer text input (plan 4.3, 4.5; T-K2): `KhmerTextEdit` is the inspector's text area.

It is a plain-text QTextEdit, not the QPlainTextEdit plan 4.3 names: QPlainTextEdit's layout
ignores the block line height, and Khmer stacks need the 1.75 leading.

- bg.input, 1 px border.default (accent when focused), radius 6, padding 8 10, 15 px Khmer
  font, line height 1.75 on every block (QSS has no line-height, so it is set through
  QTextBlockFormat, also for blocks typed later).
- Input goes through Qt's native input methods (Windows NiDA, the macOS Khmer layouts and
  IMEs with pre-edit text). Nothing is filtered or re-ordered: what the keyboard commits,
  including coeng (U+17D2) stacks, ZERO WIDTH SPACE word breaks and ZWNJ, is kept.
- `text()` returns the content in NFC, the form the project stores (Segment.text).
- Shortcuts without Ctrl/⌘/Alt never fire while it has focus (shortcuts.TextFocusGuard).
"""
import unicodedata
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtGui import QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit, QWidget

from src.ui_qt.theme import fonts, tokens

C = tokens.color
LINE_HEIGHT_PERCENT = round(tokens.LEADING_KM * 100)      # 175
PROPORTIONAL = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value


class KhmerTextEdit(QTextEdit):
    edited = Signal(str)          # NFC text after each change

    def __init__(self, text: str = "", parent: Optional[QWidget] = None,
                 px: int = tokens.TYPE_SIZE["inspector"]):
        super().__init__(parent)
        self._px = px
        self.setObjectName("KhmerTextEdit")
        self.setFont(fonts.km_font(px))
        self.setTabChangesFocus(True)
        self.setAcceptRichText(False)          # pasted HTML arrives as plain text
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        # the app stylesheet sets a 13 px font on text inputs; the size must come from QSS too
        self.retheme()
        self.document().contentsChanged.connect(self._on_change)
        self.set_text(text)

    def retheme(self) -> None:
        px = self._px
        self.setStyleSheet(
            f"#KhmerTextEdit {{ background: {C('bg.input')}; color: {C('text.primary')}; font-size: {px}px;"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 8px 10px; selection-background-color: {C('accent.soft.bg')}; }}"
            f"#KhmerTextEdit:focus {{ border-color: {C('accent')}; }}")

    def set_text(self, text: str) -> None:
        """Replace the content without emitting `edited`; the undo history starts again."""
        doc = self.document()
        self.blockSignals(True)
        doc.blockSignals(True)
        doc.setUndoRedoEnabled(False)
        try:
            self.setPlainText(text)
            self.apply_line_height()
        finally:
            doc.setUndoRedoEnabled(True)
            doc.blockSignals(False)
            self.blockSignals(False)
        self.document().documentLayout().documentSizeChanged.emit(self.document().size())

    def text(self) -> str:
        return unicodedata.normalize("NFC", self.toPlainText())

    def apply_line_height(self) -> None:
        """Line height 1.75 on every block. New blocks (Enter, paste) copy the format of the
        block they are typed in, so this only runs when the whole text is set."""
        fmt = QTextBlockFormat()
        fmt.setLineHeight(LINE_HEIGHT_PERCENT, PROPORTIONAL)
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(fmt)

    def insertFromMimeData(self, source) -> None:
        """Paste and drop as plain text through the cursor, so new lines copy the current
        block's format (QTextEdit's own plain paste gives them the default line height)."""
        if source is not None and source.hasText():
            self.textCursor().insertText(source.text())
            self.ensureCursorVisible()

    def _on_change(self) -> None:
        if not self.signalsBlocked():
            self.edited.emit(self.text())
