"""
Subtitle Style inspector (design editor-06a, P4-2): shown while the Subtitle panel is open and
nothing else is selected (or a subtitle clip is).

Font size (slider + mono value) and characters per line side by side; text colour (5
swatches); highlight (3 swatches, the karaoke word); outline with its width; background box
with its opacity; position (លើ / កណ្តាល / ក្រោម); the X / Y readout of the position. Every
change is reported as `styleChanged(updates, coalesce_key)`; the editor makes it one undo
step (drags of the same control merge) and the live preview shows it.
"""
from typing import Any, Dict, Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QGridLayout, QHBoxLayout, QPushButton,
                               QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget)

from src.core import subtitle_style as sst
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens

C = tokens.color
TITLE = "រចនាបថអក្សររត់ (Style)"
SIZE_LABEL = "ទំហំអក្សរ"
CHARS_LABEL = "តួអក្សរ/បន្ទាត់"
COLOR_LABEL = "ពណ៌អក្សរ (Color)"
HIGHLIGHT_LABEL = "ពណ៌បន្លិច (Highlight)"
OUTLINE_TEXT = "គែម (Outline)"
BOX_TEXT = "ប្រអប់ផ្ទៃក្រោយ (Box)"
POSITION_LABEL = "ទីតាំង (Position)"
SIZE_MIN, SIZE_MAX = 24, 120
CHARS_MIN, CHARS_MAX = 8, 60
FIELD_H = 32
SWATCH = 28


def xy_text(pos) -> str:
    return f"{round(float(pos[0]) * 100)}% / {round(float(pos[1]) * 100)}%"


class Swatch(QAbstractButton):
    """28 px, radius 6, 1 px #4A4A55 border; chosen: a 2 px ring 2 px outside it."""

    def __init__(self, key: str, color: str, ring: str = "accent", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.key, self.color, self.ring = key, color, ring
        self.setCheckable(True)
        self.setAutoExclusive(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(key.capitalize())
        self.setToolTip(key.capitalize())
        self.setFixedSize(SWATCH + 8, SWATCH + 8)

    def sizeHint(self) -> QSize:
        return QSize(SWATCH + 8, SWATCH + 8)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(4, 4, SWATCH, SWATCH)
        if self.isChecked():
            p.setPen(QPen(QColor(C(self.ring)), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), 8, 8)
        p.setPen(QPen(QColor("#4A4A55"), 1))
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.end()


class SwatchRow(QWidget):
    chosen = Signal(str)               # the hex colour

    def __init__(self, colors, ring: str = "accent", parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(-4, 0, 0, 0)
        lay.setSpacing(0)
        self.swatches = []
        for key, hex_color in colors:
            sw = Swatch(key, hex_color, ring)
            sw.clicked.connect(lambda _=False, c=hex_color: self._pick(c))
            lay.addWidget(sw)
            self.swatches.append(sw)
        lay.addStretch(1)

    def set_value(self, hex_color: str) -> None:
        h = (hex_color or "").upper()[:7]
        for sw in self.swatches:
            sw.setChecked(sw.color.upper() == h)

    def value(self) -> Optional[str]:
        return next((sw.color for sw in self.swatches if sw.isChecked()), None)

    def _pick(self, hex_color: str) -> None:
        self.set_value(hex_color)
        self.chosen.emit(hex_color)


def _spin(lo: int, hi: int, suffix: str = "") -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setSuffix(suffix)
    s.setFixedHeight(28)
    s.setFixedWidth(64)
    s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    s.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    s.setFont(fonts.mono_font(tokens.TYPE_SIZE["body"]))
    return s


class SubtitleStyleInspector(Panel):
    styleChanged = Signal(dict, str)    # updates, coalesce key

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(TITLE, "", parent)
        self._syncing = False
        self.pos = [0.5, 0.68]
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        meta, body = tokens.TYPE_SIZE["meta"], tokens.TYPE_SIZE["body"]

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.addWidget(W.label(SIZE_LABEL, meta, 400, "text.secondary"), 0, 0)
        grid.addWidget(W.label(CHARS_LABEL, meta, 400, "text.secondary"), 0, 1)
        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.size = QSlider(Qt.Orientation.Horizontal)
        self.size.setRange(SIZE_MIN, SIZE_MAX)
        self.size.setAccessibleName("Font size")
        self.size.setFixedHeight(FIELD_H)
        self.size.valueChanged.connect(self._on_size)
        self.size_value = W.label("48", body, 400, "text.primary", mono=True)
        self.size_value.setMinimumWidth(24)
        srow.addWidget(self.size, 1)
        srow.addWidget(self.size_value)
        grid.addLayout(srow, 1, 0)
        self.chars = QSpinBox()
        self.chars.setRange(CHARS_MIN, CHARS_MAX)
        self.chars.setAccessibleName("Characters per line")
        self.chars.setFixedHeight(FIELD_H)
        self.chars.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.chars.setFont(fonts.mono_font(body))
        self.chars.valueChanged.connect(
            lambda v: self._emit({"max_chars": int(v)}, "subtitle.style.max_chars"))
        grid.addWidget(self.chars, 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        lay.addWidget(W.label(COLOR_LABEL, meta, 400, "text.secondary"))
        self.colors = SwatchRow(sst.TEXT_COLORS)
        self.colors.chosen.connect(lambda c: self._emit({"color": c}, "subtitle.style.color"))
        lay.addWidget(self.colors)
        lay.addWidget(W.label(HIGHLIGHT_LABEL, meta, 400, "text.secondary"))
        self.highlights = SwatchRow(sst.HIGHLIGHT_COLORS, ring="text.primary")
        self.highlights.chosen.connect(lambda c: self._emit({"highlight": c}, "subtitle.style.highlight"))
        lay.addWidget(self.highlights)

        orow = QHBoxLayout()
        self.outline = QCheckBox(OUTLINE_TEXT)
        self.outline.setFont(fonts.ui_font(body))
        self.outline.toggled.connect(lambda v: self._emit({"outline": bool(v)}, "subtitle.style.outline"))
        self.outline_px = _spin(0, 12, "px")
        self.outline_px.valueChanged.connect(
            lambda v: self._emit({"outline_px": int(v)}, "subtitle.style.outline_px"))
        orow.addWidget(self.outline)
        orow.addStretch(1)
        orow.addWidget(self.outline_px)
        lay.addLayout(orow)
        brow = QHBoxLayout()
        self.box = QCheckBox(BOX_TEXT)
        self.box.setFont(fonts.ui_font(body))
        self.box.toggled.connect(self._on_box)
        self.box_pct = _spin(0, 100, "%")
        self.box_pct.valueChanged.connect(
            lambda v: self._emit({"box_opacity": round(v / 100.0, 2)}, "subtitle.style.box_opacity"))
        brow.addWidget(self.box)
        brow.addStretch(1)
        brow.addWidget(self.box_pct)
        lay.addLayout(brow)

        lay.addWidget(W.label(POSITION_LABEL, meta, 400, "text.secondary"))
        prow = QHBoxLayout()
        prow.setSpacing(6)
        self.position_buttons: Dict[str, QPushButton] = {}
        for key in ("top", "center", "bottom"):
            b = QPushButton(sst.POSITION_LABELS[key])
            b.setCheckable(True)
            b.setFixedHeight(30)
            b.setFont(fonts.ui_font(body))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._on_position(k))
            prow.addWidget(b, 1)
            self.position_buttons[key] = b
        lay.addLayout(prow)
        xrow = QHBoxLayout()
        xrow.addWidget(W.label("X / Y", meta, 400, "text.secondary"))
        xrow.addStretch(1)
        self.xy = W.label(xy_text(self.pos), meta, 400, "text.primary", mono=True)
        xrow.addWidget(self.xy)
        lay.addLayout(xrow)
        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.retheme()

    def retheme(self) -> None:
        for chk in (self.outline, self.box):
            chk.setStyleSheet(f"color: {C('text.primary')};")
        field = (f"background: {C('bg.input')}; border: 1px solid {C('border.default')};"
                 f" border-radius: {tokens.RADIUS['control']}px; color: {C('text.primary')}; padding: 0 8px;")
        self.chars.setStyleSheet(f"QSpinBox {{ {field} }}")
        for s in (self.outline_px, self.box_pct):
            s.setStyleSheet(f"QSpinBox {{ {field} padding: 0 6px; }} QSpinBox:disabled {{ color: {C('text.disabled')}; }}")
        for b in self.position_buttons.values():
            b.setStyleSheet(
                f"QPushButton {{ background: {C('bg.input')}; color: {C('text.secondary')}; border: 1px solid"
                f" {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; min-height: 30px; }}"
                f"QPushButton:checked {{ background: {C('accent.soft.bg')}; color: {C('accent.soft.fg')};"
                f" border-color: {C('accent')}; }}")

    # model -> widgets -----------------------------------------------------
    def update_style(self, p: Project) -> bool:
        st = sst.default_style(p.subtitle_styles)
        self._syncing = True
        try:
            size = int(st.get("size_px", 48))
            self.size.setValue(max(SIZE_MIN, min(SIZE_MAX, size)))
            self.size_value.setText(str(size))
            self.chars.setValue(int(st.get("max_chars") or 32))
            self.colors.set_value(str(st.get("color", "")))
            self.highlights.set_value(str(st.get("highlight", "")))
            self.outline.setChecked(bool(st.get("outline", True)))
            self.outline_px.setValue(int(round(float(st.get("outline_px", 3)))))
            self.outline_px.setEnabled(bool(st.get("outline", True)) or bool(st.get("box")))
            self.box.setChecked(bool(st.get("box")))
            self.box_pct.setValue(int(round(float(st.get("box_opacity", 0.7)) * 100)))
            self.box_pct.setEnabled(bool(st.get("box")))
            self.pos = [float(v) for v in st.get("pos") or (0.5, 0.68)]
            band = sst.band(self.pos[1])
            for k, b in self.position_buttons.items():
                b.setChecked(k == band)
            self.xy.setText(xy_text(self.pos))
        finally:
            self._syncing = False
        return True

    # widgets -> editor ----------------------------------------------------
    def _emit(self, updates: Dict[str, Any], key: str) -> None:
        if not self._syncing:
            self.styleChanged.emit(updates, key)

    def _on_size(self, v: int) -> None:
        self.size_value.setText(str(v))
        self._emit({"size_px": int(v)}, "subtitle.style.size_px")

    def _on_box(self, on: bool) -> None:
        self.box_pct.setEnabled(bool(on))
        self._emit({"box": bool(on)}, "subtitle.style.box")

    def _on_position(self, key: str) -> None:
        for k, b in self.position_buttons.items():
            b.setChecked(k == key)
        self._emit({"pos": [self.pos[0], sst.POSITION_Y[key]]}, "subtitle.style.pos")
