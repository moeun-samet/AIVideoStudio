"""
Toasts (plan 4.3; designs editor-04 and editor-05): one short message at a time, anchored at
the bottom-right of the preview, 20 px from the inspector (or the window edge when the
inspector is hidden) and 18 px above the timeline.

bg.hover with a 1 px #3A3A44 border, radius 8, padding 10 12 10 14, gap 12, 13 px text; an
8 px dot in the kind's colour; an optional action link (accent.link 600, 26 px high). The
error kind uses #2A1717 / #5C2A2A. A toast hides itself after 6 s; its action is still
reachable afterwards through the undo stack or the control that started the work.
"""
from typing import Callable, Optional

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QPushButton, QWidget

from src.ui_qt.theme import fonts, tokens
from src.ui_qt import widgets as W

C = tokens.color
INFO, PROGRESS, ERROR = "info", "progress", "error"
DOT = {INFO: "accent", PROGRESS: "#3B82F6", ERROR: "#EF4444"}
FRAME = {INFO: ("bg.hover", "#3A3A44"), PROGRESS: ("bg.hover", "#3A3A44"), ERROR: ("#2A1717", "#5C2A2A")}
HIDE_AFTER_MS = 6000
MARGIN_RIGHT, MARGIN_BOTTOM = 20, 18
MAX_TEXT_W = 520
UNDO_TEXT = "មិនធ្វើវិញ (Undo)"


def _color(name: str) -> str:
    return name if name.startswith("#") else C(name)


class Dot(QWidget):
    def __init__(self, color: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(8, 8)
        self.color = color

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(_color(self.color)))
        p.drawEllipse(self.rect())
        p.end()


class Toast(QFrame):
    def __init__(self, text: str, kind: str = INFO, action: str = "",
                 on_action: Optional[Callable[[], None]] = None, parent: Optional[QWidget] = None,
                 on_dismiss: Optional[Callable[["Toast"], None]] = None):
        super().__init__(parent)
        self._on_dismiss = on_dismiss
        self.kind = kind if kind in DOT else INFO
        self.setObjectName("Toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bg, border = FRAME[self.kind]
        self.setStyleSheet(f"#Toast {{ background: {_color(bg)}; border: 1px solid {border}; border-radius: 8px; }}")
        self.setAccessibleName("Toast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 12, 10)
        lay.setSpacing(12)
        self.dot = Dot(DOT[self.kind])
        lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self.label = W.label(text, tokens.TYPE_SIZE["body"], 400, "text.primary")
        self.label.setWordWrap(True)
        self.label.setMaximumWidth(MAX_TEXT_W)
        lay.addWidget(self.label, 1)
        self.action: Optional[QPushButton] = None
        self._on_action = on_action
        if action:
            self.action = QPushButton(action)
            self.action.setFixedHeight(26)
            self.action.setCursor(Qt.CursorShape.PointingHandCursor)
            self.action.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
            self.action.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: 4px; padding: 0 6px;"
                f" color: {C('accent.link')}; }}"
                f"QPushButton:hover {{ background: {C('bg.active')}; }}")
            self.action.clicked.connect(self._act)
            lay.addWidget(self.action, 0, Qt.AlignmentFlag.AlignVCenter)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, round(0.4 * 255)))
        self.setGraphicsEffect(shadow)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(HIDE_AFTER_MS)
        self.timer.timeout.connect(self.dismiss)

    @property
    def text(self) -> str:
        return self.label.text()

    def _act(self) -> None:
        cb = self._on_action
        self.dismiss()
        if cb is not None:
            cb()

    def dismiss(self) -> None:
        self.timer.stop()
        self.hide()
        cb, self._on_dismiss = self._on_dismiss, None
        if cb is not None:
            cb(self)
        self.deleteLater()


class ToastHost:
    """Shows toasts on `window`, one at a time (a new one replaces the old). `anchor()` gives
    the rectangle (window coordinates) whose bottom-right corner the toast sits in."""

    def __init__(self, window: QWidget, anchor: Callable[[], QRect]):
        self.window = window
        self.anchor = anchor
        self.current: Optional[Toast] = None

    def show(self, text: str, kind: str = INFO, action: str = "",
             on_action: Optional[Callable[[], None]] = None) -> Toast:
        self.clear()
        t = Toast(text, kind, action, on_action, self.window, on_dismiss=self._gone)
        self.current = t
        t.adjustSize()
        self.place()
        t.show()
        t.raise_()
        t.timer.start()
        return t

    def _gone(self, t: Toast) -> None:
        if self.current is t:
            self.current = None

    def clear(self) -> None:
        if self.current is not None:
            old, self.current = self.current, None
            old.dismiss()

    def visible(self) -> Optional[Toast]:
        t = self.current
        return t if t is not None and t.isVisible() else None

    def place(self) -> None:
        t = self.current
        if t is None:
            return
        r = self.anchor()
        t.adjustSize()
        x = r.right() + 1 - MARGIN_RIGHT - t.width()
        y = r.bottom() + 1 - MARGIN_BOTTOM - t.height()
        t.move(max(r.left() + 8, x), max(r.top() + 8, y))
