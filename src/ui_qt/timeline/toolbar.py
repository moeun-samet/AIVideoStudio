"""Timeline toolbar (plan 4.2): Select, Split, Delete, Ripple | Snap, zoom slider between
the zoom icons, then the status text and "ផលិតទាំងអស់ (Generate all)" on the right."""
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QWidget

from src.ui_qt.theme import fonts, icons, tokens
from src.ui_qt import widgets as W

C = tokens.color

TOOLS = (("select", "select", "ជ្រើស (Select)", "Select"),
         ("split", "split", "បំបែក (Split)", "Split"),
         ("delete", "delete", "លុប", "Delete"),
         ("ripple", "ripple", "Ripple", "Ripple delete"))


class TimelineToolbar(QFrame):
    zoomChanged = Signal(int)
    snapToggled = Signal(bool)
    toolTriggered = Signal(str)
    generateAllRequested = Signal()
    issuesRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TimelineToolbar")
        self.setFixedHeight(tokens.LAYOUT["timeline.toolbar.h"])
        self.setStyleSheet(f"#TimelineToolbar {{ background: {C('bg.surface')}; border: none;"
                           f" border-bottom: 1px solid {C('border.default')}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(4)
        self.tools = {}
        for key, icon_name, text, name in TOOLS:
            b = W.tool_button(icon_name, text, name)
            b.clicked.connect(lambda _=False, k=key: self.toolTriggered.emit(k))
            lay.addWidget(b)
            self.tools[key] = b
        lay.addSpacing(6)
        lay.addWidget(W.divider(True, 20))
        lay.addSpacing(6)
        self.snap = QPushButton("Snap")
        self.snap.setCheckable(True)
        self.snap.setChecked(True)
        self.snap.setFixedHeight(28)
        self.snap.setIcon(icons.icon("snap", C("accent.soft.fg"), 14))
        self.snap.setIconSize(QSize(14, 14))
        self.snap.setStyleSheet(
            f"QPushButton {{ min-height: 28px; max-height: 28px; padding: 0 10px; border-radius:"
            f" {tokens.RADIUS['control']}px; border: 1px solid {C('border.default')}; background: transparent;"
            f" color: {C('text.icon')}; }}"
            f"QPushButton:checked {{ border-color: {C('accent')}; background: {C('accent.soft.bg')};"
            f" color: {C('accent.soft.fg')}; }}")
        self.snap.toggled.connect(self.snapToggled)
        lay.addWidget(self.snap)
        lay.addSpacing(12)
        zoom = QHBoxLayout()
        zoom.setSpacing(8)
        self.out_icon, self.in_icon = QLabel(), QLabel()
        self.out_icon.setPixmap(icons.pixmap("zoom_out", C("text.secondary"), 14))
        self.in_icon.setPixmap(icons.pixmap("zoom_in", C("text.secondary"), 14))
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setFixedWidth(120)
        self.zoom.setRange(0, 100)
        self.zoom.setValue(40)
        self.zoom.setAccessibleName("Timeline zoom")
        self.zoom.valueChanged.connect(self.zoomChanged)
        zoom.addWidget(self.out_icon)
        zoom.addWidget(self.zoom)
        zoom.addWidget(self.in_icon)
        lay.addLayout(zoom)
        lay.addStretch(1)
        from src.ui_qt.issues import IssuesButton
        self.issues = IssuesButton()
        self.issues.clicked.connect(self.issuesRequested)
        lay.addWidget(self.issues)
        lay.addSpacing(8)
        self.status = W.elided_label("", tokens.TYPE_SIZE["body"], 400, "status.stale.fg")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.status, 1)
        lay.addSpacing(10)
        self.generate_all = W.primary_button("ផលិតទាំងអស់ (Generate all)", height=28)
        self.generate_all.setStyleSheet("QPushButton { min-height: 28px; max-height: 28px; padding: 0 10px; }")
        self.generate_all.clicked.connect(self.generateAllRequested)
        self.generate_all.hide()
        lay.addWidget(self.generate_all)
        self.set_editing_enabled(False)

    def set_editing_enabled(self, on: bool) -> None:
        for b in self.tools.values():
            b.setEnabled(on)

    def set_status(self, text: str) -> None:
        self.status.set_full_text(text)

    def retheme(self) -> None:
        self.issues.retheme()
        self.setStyleSheet(f"#TimelineToolbar {{ background: {C('bg.surface')}; border: none;"
                           f" border-bottom: 1px solid {C('border.default')}; }}")
        self.snap.setIcon(icons.icon("snap", C("accent.soft.fg"), 14))
        self.snap.setStyleSheet(
            f"QPushButton {{ min-height: 28px; max-height: 28px; padding: 0 10px; border-radius:"
            f" {tokens.RADIUS['control']}px; border: 1px solid {C('border.default')}; background: transparent;"
            f" color: {C('text.icon')}; }}"
            f"QPushButton:checked {{ border-color: {C('accent')}; background: {C('accent.soft.bg')};"
            f" color: {C('accent.soft.fg')}; }}"
        )
        self.out_icon.setPixmap(icons.pixmap("zoom_out", C("text.secondary"), 14))
        self.in_icon.setPixmap(icons.pixmap("zoom_in", C("text.secondary"), 14))
        self.status.setStyleSheet(f"color: {C('status.stale.fg')}; background: transparent;")
