"""Rail of icon tabs (plan 4.2): 56 wide, IconTab 48x52, icon 18 + 10 px label."""
from typing import Dict, Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QFrame, QVBoxLayout, QWidget

from src.ui_qt.theme import fonts, icons, tokens

C = tokens.color

# key, icon, label, accessible name, panel header title
TABS = (
    ("media", "media", "មេឌៀ", "Media", "មេឌៀ (Media)"),
    ("script", "script", "ស្គ្រីប", "Script", "ស្គ្រីប (Script)"),
    ("ai", "ai", "AI", "AI", "AI ស្គ្រីប"),
    ("voice", "voice", "សំឡេង", "Voice", "សំឡេង (Voice)"),
    ("subtitle", "subtitle", "អក្សររត់", "Subtitle", "អក្សររត់ (Subtitle)"),
    ("edit", "split", "កាត់ត", "Edit Video", "កាត់តវីដេអូ (Edit Video)"),
    ("export", "export", "នាំចេញ", "Export", "នាំចេញ (Export)"),
    ("settings", "settings", "កំណត់", "Settings", "ការកំណត់ (Settings)"),
)


class IconTab(QAbstractButton):
    def __init__(self, icon_name: str, text: str, name: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.setText(text)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setCheckable(True)
        self.setFixedSize(tokens.LAYOUT["rail.tab.w"], tokens.LAYOUT["rail.tab.h"])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._pix = {}

    def sizeHint(self) -> QSize:
        return QSize(tokens.LAYOUT["rail.tab.w"], tokens.LAYOUT["rail.tab.h"])

    def colors(self):
        if self.isChecked():
            return C("accent.soft.bg"), C("accent.soft.fg")
        if self.underMouse():
            return C("bg.hover"), C("text.primary")
        return None, C("text.secondary")

    def paintEvent(self, _event) -> None:
        bg, fg = self.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if bg:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(QRectF(self.rect()), tokens.RADIUS["control"], tokens.RADIUS["control"])
        if fg not in self._pix:
            self._pix[fg] = icons.pixmap(self.icon_name, fg, 18)
        # icon 18 + gap 3 + label (10 px, line height 1.2) centred as a group
        label_h = 13
        top = (self.height() - (18 + 3 + label_h)) // 2
        p.drawPixmap((self.width() - 18) // 2, top, self._pix[fg])
        p.setPen(QColor(fg))
        p.setFont(fonts.ui_font(tokens.TYPE_SIZE["rail"]))
        p.drawText(QRectF(0, top + 21, self.width(), label_h + 4),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self.text())
        p.end()


class RailBar(QFrame):
    selected = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("RailBar")
        self.setFixedWidth(tokens.LAYOUT["rail.w"])
        self.setStyleSheet(f"#RailBar {{ background: {C('bg.surface')}; border: none;"
                           f" border-right: 1px solid {C('border.default')}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(3, 8, 4, 8)
        lay.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.tabs: Dict[str, IconTab] = {}
        for key, icon_name, text, name, _title in TABS:
            tab = IconTab(icon_name, text, name)
            tab.clicked.connect(lambda _=False, k=key: self.select(k))
            self.group.addButton(tab)
            lay.addWidget(tab, 0, Qt.AlignmentFlag.AlignHCenter)
            self.tabs[key] = tab
        lay.addStretch(1)
        self.current = ""
        self.select("media", emit=False)

    def retheme(self) -> None:
        self.setStyleSheet(f"#RailBar {{ background: {C('bg.surface')}; border: none;"
                           f" border-right: 1px solid {C('border.default')}; }}")
        for t in self.tabs.values():
            t._pix.clear()
            t.update()

    def select(self, key: str, emit: bool = True) -> None:
        tab = self.tabs[key]
        tab.setChecked(True)
        for t in self.tabs.values():
            t.update()
        changed = key != self.current
        self.current = key
        if emit and changed:
            self.selected.emit(key)
