"""Shortcut overlay (editor-08): a scrim over the window and an 860 px card listing the
registry's overlay rows in four groups. `?` or Esc closes it, as does a click on the scrim."""
from typing import List, Optional

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

from src.ui_qt import shortcuts
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor
from src.ui_qt import widgets as W

C = tokens.color

TITLE = "ផ្លូវកាត់ក្តារចុច (Shortcuts)"
HINT = "ចុច ? ដើម្បីបើក / បិទ"
CARD_W = 860


class Keycap(QLabel):
    """min 24x24, 1 px #3A3A44 border (2 px bottom), radius 4, bg.hover, mono 12."""

    def __init__(self, text: str, parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"]))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(24)
        self.setFixedHeight(24)
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(f"QLabel {{ background: {C('bg.hover')}; color: {C('text.primary')};"
                           f" border: 1px solid {C('toast.border')}; border-bottom-width: 2px;"
                           f" border-radius: 4px; padding: 0 6px; }}")


class ShortcutRow(QWidget):
    def __init__(self, s: shortcuts.Shortcut, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.shortcut = s
        self.setFixedHeight(30)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.label = W.label(s.label, tokens.TYPE_SIZE["list"])
        lay.addWidget(self.label)
        lay.addStretch(1)
        keys = QHBoxLayout()
        keys.setSpacing(4)
        self.keycaps: List[Keycap] = [Keycap(k) for k in s.keys]
        for k in self.keycaps:
            keys.addWidget(k)
        lay.addLayout(keys)


ABOUT_LINK = "អំពីកម្មវិធី និងអាជ្ញាប័ណ្ណ (About & Licences)"


class ShortcutsCard(QFrame):
    closeRequested = Signal()
    aboutRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("ShortcutsCard")
        self.setFixedWidth(CARD_W)
        self.setStyleSheet(f"#ShortcutsCard {{ background: {C('bg.surface')}; border: 1px solid"
                           f" {C('border.default')}; border-radius: {tokens.RADIUS['card']}px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName("ShortcutsHeader")
        self.header.setFixedHeight(52)
        self.header.setStyleSheet(f"#ShortcutsHeader {{ border: none; border-bottom: 1px solid {C('border.default')}; }}")
        h = QHBoxLayout(self.header)
        h.setContentsMargins(20, 0, 20, 0)
        h.setSpacing(12)
        self.title = W.label(TITLE, tokens.TYPE_SIZE["dialog_title"], 700)
        h.addWidget(self.title)
        h.addWidget(W.label(HINT, tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        h.addStretch(1)
        self.close_button = QPushButton("×")
        self.close_button.setFixedSize(30, 30)
        self.close_button.setAccessibleName("Close")
        self.close_button.setStyleSheet(f"QPushButton {{ border: none; border-radius: {tokens.RADIUS['control']}px;"
                                        f" background: transparent; color: {C('text.secondary')};"
                                        f" font-size: 18px; padding: 0; min-height: 30px; max-height: 30px; }}"
                                        f"QPushButton:hover {{ background: {C('bg.hover')}; }}")
        self.close_button.clicked.connect(self.closeRequested)
        h.addWidget(self.close_button)
        lay.addWidget(self.header)

        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(20, 20, 20, 20)
        grid.setHorizontalSpacing(32)
        grid.setVerticalSpacing(20)
        self.groups: List[QLabel] = []
        self.rows: List[ShortcutRow] = []
        for i, (title, rows) in enumerate(shortcuts.overlay_groups()):
            col = QVBoxLayout()
            col.setSpacing(8)
            g = W.label(title, tokens.TYPE_SIZE["meta"], 700, "text.secondary")
            f = g.font()
            f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
            g.setFont(f)
            col.addWidget(g)
            self.groups.append(g)
            for s in rows:
                row = ShortcutRow(s)
                col.addWidget(row)
                self.rows.append(row)
            col.addStretch(1)
            grid.addLayout(col, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addWidget(body)

        # Not in editor-08: the one place About & Licences is reachable on every platform
        # (macOS also has it in the Help menu).
        self.footer = QFrame()
        self.footer.setObjectName("ShortcutsFooter")
        self.footer.setFixedHeight(44)
        self.footer.setStyleSheet(f"#ShortcutsFooter {{ border: none; border-top: 1px solid {C('border.default')}; }}")
        f = QHBoxLayout(self.footer)
        f.setContentsMargins(12, 0, 12, 0)
        self.about_link = W.ghost_button(ABOUT_LINK.replace("&", "&&"), height=30)   # not a mnemonic
        self.about_link.clicked.connect(self.aboutRequested)
        f.addWidget(self.about_link)
        f.addStretch(1)
        lay.addWidget(self.footer)

    def retheme(self) -> None:
        self.setStyleSheet(f"#ShortcutsCard {{ background: {C('bg.surface')}; border: 1px solid"
                           f" {C('border.default')}; border-radius: {tokens.RADIUS['card']}px; }}")
        self.header.setStyleSheet(f"#ShortcutsHeader {{ border: none; border-bottom: 1px solid {C('border.default')}; }}")
        self.close_button.setStyleSheet(f"QPushButton {{ border: none; border-radius: {tokens.RADIUS['control']}px;"
                                        f" background: transparent; color: {C('text.secondary')};"
                                        f" font-size: 18px; padding: 0; min-height: 30px; max-height: 30px; }}"
                                        f"QPushButton:hover {{ background: {C('bg.hover')}; }}")
        self.footer.setStyleSheet(f"#ShortcutsFooter {{ border: none; border-top: 1px solid {C('border.default')}; }}")


class ShortcutsOverlay(QWidget):
    """Covers its parent window; hidden until toggled."""
    aboutRequested = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.card = ShortcutsCard(self)
        self.card.closeRequested.connect(self.hide)
        self.card.aboutRequested.connect(self._about)
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        lay.addWidget(self.card, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        parent.installEventFilter(self)
        self.hide()

    def _about(self) -> None:
        self.hide()
        self.aboutRequested.emit()

    def toggle(self) -> None:
        self.hide() if self.isVisible() else self.open()

    def open(self) -> None:
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.setFocus()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), qcolor("scrim"))
        p.end()

    def mousePressEvent(self, event) -> None:
        if not self.card.geometry().contains(event.position().toPoint()):
            self.hide()
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Question):
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)
