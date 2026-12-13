"""Panel frame shared by the left panels and the inspector: a 44 px header (title 14/600,
meta 12 secondary, bottom border) over the panel body (plan 4.2)."""
from typing import Optional

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.ui_qt.theme import tokens
from src.ui_qt import widgets as W

C = tokens.color


class PanelHeader(QFrame):
    def __init__(self, title: str, meta: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("PanelHeader")
        self.setFixedHeight(tokens.LAYOUT["panel.header.h"])
        self.setStyleSheet(f"#PanelHeader {{ background: transparent; border: none;"
                           f" border-bottom: 1px solid {C('border.default')}; }}")
        self.layout_ = QHBoxLayout(self)
        self.layout_.setContentsMargins(16, 0, 16, 0)
        self.layout_.setSpacing(8)
        self.title = W.label(title, tokens.TYPE_SIZE["list"], 600)
        self.meta = W.label(meta, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.layout_.addWidget(self.title)
        self.layout_.addStretch(1)
        self.layout_.addWidget(self.meta)

    def set_meta(self, text: str) -> None:
        self.meta.setText(text)

    def retheme(self) -> None:
        self.setStyleSheet(f"#PanelHeader {{ background: transparent; border: none;"
                           f" border-bottom: 1px solid {C('border.default')}; }}")


class Panel(QFrame):
    """A left panel or inspector body with its header."""

    def __init__(self, title: str, meta: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("PanelRoot")
        self.setStyleSheet("#PanelRoot { background: transparent; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.header = PanelHeader(title, meta)
        lay.addWidget(self.header)
        self.body = QWidget()
        lay.addWidget(self.body, 1)


class PlaceholderPanel(Panel):
    """A rail panel whose content comes in a later phase."""

    def __init__(self, title: str, text: str, parent: Optional[QWidget] = None):
        super().__init__(title, "", parent)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(16, 16, 16, 16)
        note = W.label(text, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        self.note: QLabel = note
