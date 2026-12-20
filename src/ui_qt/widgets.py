"""
Small components from the design's component sheet (plan 4.3) that several panels use.
Colours and sizes come from theme.tokens; buttons get their look from the QSS variants.
"""
from typing import Iterable, List, Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from src.ui_qt.theme import fonts, icons, tokens

C = tokens.color


def primary_button(text: str, parent: Optional[QWidget] = None, height: int = 32) -> QPushButton:
    b = QPushButton(text, parent)
    b.setProperty("variant", "primary")
    b.setFixedHeight(height)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
    return b


def secondary_button(text: str, parent: Optional[QWidget] = None, height: int = 32) -> QPushButton:
    b = QPushButton(text, parent)
    b.setProperty("variant", "secondary")
    b.setFixedHeight(height)
    return b


def ghost_button(text: str, parent: Optional[QWidget] = None, height: int = 32) -> QPushButton:
    b = QPushButton(text, parent)
    b.setProperty("variant", "ghost")
    b.setFixedHeight(height)
    return b


def icon_button(name: str, tooltip: str, size: int = 32, icon_px: int = 16,
                color: str = "text.icon", parent: Optional[QWidget] = None) -> QToolButton:
    b = QToolButton(parent)
    b.setIcon(icons.icon(name, C(color), icon_px, disabled_color=C("text.disabled")))
    b.setIconSize(QSize(icon_px, icon_px))
    b.setFixedSize(size, size)
    b.setToolTip(tooltip)
    b.setAccessibleName(tooltip)
    b.setProperty("_theme_icon", (name, color, icon_px, "text.disabled"))
    return b


def tool_button(name: str, text: str, tooltip: str = "", parent: Optional[QWidget] = None) -> QToolButton:
    """A timeline toolbar button: 28 h, icon 15 + label (plan 4.3 ghost / tool button)."""
    b = QToolButton(parent)
    b.setIcon(icons.icon(name, C("text.icon"), 15, disabled_color=C("tool.disabled")))
    b.setIconSize(QSize(15, 15))
    b.setText(text)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.setFixedHeight(28)
    b.setToolTip(tooltip or text)
    b.setAccessibleName(tooltip or text)
    b.setProperty("_theme_icon", (name, "text.icon", 15, "tool.disabled"))
    return b


def label(text: str, px: int = tokens.TYPE_SIZE["body"], weight: int = 400,
          color: str = "text.primary", mono: bool = False, parent: Optional[QWidget] = None) -> QLabel:
    lb = QLabel(text, parent)
    lb.setFont(fonts.mono_font(px, weight) if mono else fonts.ui_font(px, weight))
    lb.setProperty("_theme_fg", color)
    lb.setStyleSheet(f"color: {C(color)}; background: transparent;")
    return lb


class ElidedLabel(QLabel):
    """One line that shortens with "…" instead of widening its layout; `full_text` keeps the
    whole text (also shown as the tooltip)."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.full_text = ""
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self.full_text = text
        self.setToolTip(text)
        self._elide()

    def _elide(self) -> None:
        w = max(1, self.contentsRect().width())
        super().setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight, w))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._elide()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == e.Type.FontChange:
            self._elide()


def elided_label(text: str, px: int = tokens.TYPE_SIZE["body"], weight: int = 400,
                 color: str = "text.primary", mono: bool = False) -> ElidedLabel:
    lb = ElidedLabel()
    lb.setFont(fonts.mono_font(px, weight) if mono else fonts.ui_font(px, weight))
    lb.setProperty("_theme_fg", color)
    lb.setStyleSheet(f"color: {C(color)}; background: transparent;")
    lb.set_full_text(text)
    return lb


def divider(vertical: bool = True, length: int = 20, color: str = "border.default") -> QFrame:
    d = QFrame()
    d.setProperty("_theme_bg", color)
    d.setStyleSheet(f"background: {C(color)}; border: none;")
    if vertical:
        d.setFixedSize(1, length)
    else:
        d.setFixedHeight(1)
    return d


class Segmented(QWidget):
    """Segmented control: bg.input container, 1 px border, radius 8, padding 2; the selected
    segment is bg.active / 600 (plan 4.3). Emits the selected value."""
    changed = Signal(str)

    def __init__(self, options: Iterable[tuple], value: str = "", height: int = 30,
                 parent: Optional[QWidget] = None, pad: int = 10):
        super().__init__(parent)
        self._height = height
        self._pad = pad
        self.setObjectName("Segmented")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.retheme()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._buttons = {}
        for val, text in options:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
            b.clicked.connect(lambda _=False, v=val: self._clicked(v))
            self.group.addButton(b)
            lay.addWidget(b)
            self._buttons[val] = b
        self.setFixedHeight(height)
        if value:
            self.set_value(value)

    def value(self) -> str:
        for v, b in self._buttons.items():
            if b.isChecked():
                return v
        return ""

    def set_value(self, value: str) -> None:
        b = self._buttons.get(value)
        if b is not None and not b.isChecked():
            b.setChecked(True)
        for v, btn in self._buttons.items():
            f = btn.font()
            f.setWeight(QFont.Weight(600 if v == value else 400))
            btn.setFont(f)

    def button(self, value: str) -> QPushButton:
        return self._buttons[value]

    def _clicked(self, value: str) -> None:
        self.set_value(value)
        self.changed.emit(value)

    def retheme(self) -> None:
        height = self._height
        self.setStyleSheet(
            f"#Segmented {{ background: {C('bg.input')}; border: 1px solid {C('border.default')};"
            f" border-radius: {tokens.RADIUS['card']}px; }}"
            f"#Segmented QPushButton {{ height: {height - 4}px; min-height: {height - 4}px;"
            f" max-height: {height - 4}px; border: none; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0 {self._pad}px; background: transparent; color: {C('text.secondary')}; font-weight: 400; }}"
            f"#Segmented QPushButton:checked {{ background: {C('bg.active')}; color: {C('text.primary')};"
            f" font-weight: 600; }}"
            f"#Segmented QPushButton:hover:!checked {{ color: {C('text.primary')}; }}"
        )


class StatusPill(QLabel):
    """12 px pill with a status border/background (plan 4.3, colours in tokens.STATUS)."""

    def __init__(self, text: str = "", kind: str = "draft", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"]))
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        key = kind if kind in tokens.STATUS else "draft"
        self.kind = key
        fg = C(f"status.{key}.fg")
        bg = C(f"status.{key}.bg") if "bg" in tokens.STATUS[key] else "transparent"
        bd = C(f"status.{key}.border")
        self.setStyleSheet(f"color: {fg}; background: {bg};"
                           f" border: 1px solid {bd}; border-radius: 9px; padding: 0 8px;")
        self.setFixedHeight(20)

    def retheme(self) -> None:
        self.set_kind(self.kind)


class ProgressButton(QPushButton):
    """36 h action button that turns into its own progress bar (plan 4.3): `bg.active` with
    white 600 text; while `progress` is set, `status.generating.bg` filled left to right in
    `status.generating.border`, with the progress text."""

    def __init__(self, text: str, height: int = 36, parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.progress: Optional[float] = None
        self._idle_text = text
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        f = fonts.ui_font(tokens.TYPE_SIZE["body"], 600)
        self.setFont(f)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_idle(self, text: str) -> None:
        self._idle_text = text
        self.progress = None
        self.setText(text)
        self.update()

    def set_progress(self, progress: Optional[float], text: str = "") -> None:
        self.progress = None if progress is None else max(0.0, min(1.0, float(progress)))
        self.setText(text if progress is not None else self._idle_text)
        self.update()

    def paintEvent(self, _e) -> None:
        from src.ui_qt.theme.qss import qcolor
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        radius = tokens.RADIUS["control"]
        path = QPainterPath()
        path.addRoundedRect(r, radius, radius)
        p.setClipPath(path)
        if self.progress is not None:
            p.fillRect(r, qcolor("status.generating.bg"))
            p.fillRect(QRectF(r.left(), r.top(), r.width() * self.progress, r.height()),
                       qcolor("status.generating.border"))
        else:
            hover = self.isEnabled() and self.underMouse()
            p.fillRect(r, qcolor("bg.hover" if hover else "bg.active"))
        p.setPen(QColor("#FFFFFF") if self.isEnabled() else qcolor("text.disabled"))
        p.setFont(self.font())
        p.drawText(r.adjusted(8, 0, -8, 0), Qt.AlignmentFlag.AlignCenter, self.text())
        if self.hasFocus():
            p.setClipping(False)
            p.setPen(QPen(qcolor("accent.focus"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), radius, radius)
        p.end()


class StatTile(QFrame):
    """bg.surface tile, label 12 secondary, value in a status colour (plan 4.3)."""

    def __init__(self, label_text: str, value: str = "0", value_color: str = "text.primary",
                 value_px: int = 16, mono: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("StatTile")
        self.retheme()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(0)
        self.value_label = label(value, value_px, 700, value_color, mono=mono)
        self.caption = label(label_text, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        lay.addWidget(self.value_label)
        lay.addWidget(self.caption)

    def retheme(self) -> None:
        self.setStyleSheet(f"#StatTile {{ background: {C('bg.surface')}; border: 1px solid"
                           f" {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; }}")

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)


class Toggle(QAbstractButton):
    """34x20 pill switch (plan 4.3)."""

    def __init__(self, checked: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(34, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        return QSize(34, 20)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C("accent") if on else C("toggle.off")))
        p.drawRoundedRect(QRectF(0, 0, 34, 20), 10, 10)
        p.setBrush(QColor(C("toggle.knob.on") if on else C("text.secondary")))
        p.drawEllipse(QRectF(16 if on else 2, 2, 16, 16))
        p.end()


class DashedFrame(QFrame):
    """A frame with a dashed border (drop zone, import button)."""

    def __init__(self, radius: int = 8, border: str = "border.strong", fill: str = "bg.timeline",
                 width: float = 1.5, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._radius, self._border, self._fill, self._width = radius, border, fill, width
        self.highlight = False

    def set_highlight(self, on: bool) -> None:
        self.highlight = on
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(C("accent") if self.highlight else C(self._border)), self._width)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([4, 3])
        p.setPen(pen)
        p.setBrush(QColor(C("accent.soft.bg") if self.highlight else C(self._fill)))
        inset = self._width / 2
        p.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset),
                          self._radius, self._radius)
        p.end()
        super().paintEvent(event)


def hbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        else:
            lay.addWidget(w)
    return lay


def expanding() -> QSizePolicy:
    return QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)


def names(widgets: Iterable[QWidget]) -> List[str]:
    return [w.objectName() for w in widgets]


def retheme_tree(root: QWidget) -> None:
    """Recursively refresh live theme colours on every widget under `root`."""
    for w in root.findChildren(QWidget):
        if w.property("_theme_fixed"):
            continue
        fn = getattr(w, "retheme", None)
        if callable(fn):
            fn()
        fg = w.property("_theme_fg")
        if fg:
            w.setStyleSheet(f"color: {C(str(fg))}; background: transparent;")
        bg = w.property("_theme_bg")
        if bg:
            w.setStyleSheet(f"background: {C(str(bg))}; border: none;")
        ico = w.property("_theme_icon")
        if ico and hasattr(w, "setIcon"):
            name, col, px, dis_col = ico
            w.setIcon(icons.icon(name, C(col), int(px), disabled_color=C(dis_col)))
        w.update()
