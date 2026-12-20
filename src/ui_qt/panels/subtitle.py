"""
Subtitle panel (rail tab "អក្សររត់", design editor-06a, P4-2).

A two-column grid of preset cards (Clean, Bold Yellow, Box Pill, TikTok Center, Karaoke).
Each card draws the sample "សួស្តី" with the preset's real font, colours, outline, box and
karaoke highlight on a 52 px grey frame, so the card looks like the export. Choosing a card
applies that preset as one undo step; the Style inspector on the right tweaks it. Below the
grid: the drag hint, the burn-in switch, and the SRT export button in the footer.
"""
from typing import Dict, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QGridLayout, QHBoxLayout, QScrollArea,
                               QVBoxLayout, QWidget)

from src.core import subtitle_style as sst
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens

C = tokens.color

TITLE = "អក្សររត់ (Subtitle)"
PRESETS_LABEL = "រចនាបថគំរូ (Presets)"
HINT = "អូសអក្សររត់នៅលើ Preview ដើម្បីប្តូរទីតាំង។ កែលម្អិតនៅផ្ទាំងខាងស្តាំ។"
BURN_TEXT = "ដុតអក្សររត់ចូលវីដេអូ (Burn subtitles)"
EXPORT_SRT_TEXT = "នាំចេញ .SRT (Export)"
IMPORT_SRT_TEXT = "នាំចូល .SRT (Import)"
SAMPLE = "សួស្តី"
CARD_FRAME_H = 52
CARD_FRAME_BG = "#3A3F4A"
ASPECT_META = {"original": "Original", "16:9": "16:9", "9:16": "9:16"}


def _qcolor(hex_color: str) -> QColor:
    h = (hex_color or "#FFFFFF").lstrip("#")
    c = QColor("#" + h[:6])
    if len(h) == 8:
        c.setAlpha(int(h[6:8], 16))
    return c


class PresetCard(QAbstractButton):
    """6 px padding, radius 8, bg.surface; 1 px border.default, 2 px accent when chosen; a
    52 px frame with the sample, the preset name (13 px) under it."""

    def __init__(self, key: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.key = key
        self.style_ = sst.preset(key)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText(sst.PRESET_LABELS[key])
        self.setAccessibleName(sst.PRESET_LABELS[key])
        self.setMinimumWidth(100)

    def sizeHint(self) -> QSize:
        return QSize(130, 6 + CARD_FRAME_H + 6 + 20 + 6)

    def frame_rect(self) -> QRectF:
        return QRectF(6, 6, self.width() - 12, CARD_FRAME_H)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        chosen = self.isChecked()
        bw = 2 if chosen else 1
        r = QRectF(self.rect()).adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2)
        p.setPen(QPen(QColor(C("accent") if chosen else C("border.default")), bw))
        p.setBrush(QColor(C("bg.hover") if self.underMouse() and not chosen else C("bg.surface")))
        p.drawRoundedRect(r, tokens.RADIUS["card"], tokens.RADIUS["card"])
        frame = self.frame_rect()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(CARD_FRAME_BG))
        p.drawRoundedRect(frame, 4, 4)
        self._paint_sample(p, frame)
        p.setPen(QColor(C("text.primary")))
        p.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        p.drawText(QRectF(8, frame.bottom() + 6, self.width() - 16, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()

    def _paint_sample(self, p: QPainter, frame: QRectF) -> None:
        st = self.style_
        centered = sst.band(float(st["pos"][1])) != "bottom"
        font = fonts.subtitle_font(12 if centered else 11, bold=bool(st.get("bold_highlight") or st["karaoke"]))
        fm = QFontMetricsF(font)
        w = fm.horizontalAdvance(SAMPLE)
        x = frame.center().x() - w / 2
        base_y = frame.center().y() + fm.ascent() / 2 - 2 if centered else frame.bottom() - 6 - fm.descent()
        path = QPainterPath()
        path.addText(QPointF(x, base_y), font, SAMPLE)
        if st.get("box"):
            box = QRectF(x - 8, base_y - fm.ascent() - 1, w + 16, fm.height() + 2)
            bg = QColor(0, 0, 0, int(round(float(st.get("box_opacity", 0.7)) * 255)))
            p.setBrush(bg)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        elif st.get("outline", True):
            p.setPen(QPen(QColor(0, 0, 0), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        if st.get("karaoke"):               # the spoken part in the highlight, the rest in the text colour
            grad = QLinearGradient(x, 0, x + w, 0)
            hi, base = _qcolor(st["highlight"]), _qcolor(st["color"])
            grad.setColorAt(0.0, hi)
            grad.setColorAt(0.55, hi)
            grad.setColorAt(0.5501, base)
            grad.setColorAt(1.0, base)
            p.setBrush(grad)
        else:
            p.setBrush(_qcolor(st["color"]))
        p.drawPath(path)

    def enterEvent(self, e) -> None:
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.update()
        super().leaveEvent(e)


class SubtitlePanel(Panel):
    presetChosen = Signal(str)
    burnChanged = Signal(bool)
    exportSrtRequested = Signal()
    importSrtRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(TITLE, "16:9", parent)
        self._syncing = False
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)
        lay.addWidget(W.label(PRESETS_LABEL, tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        self.cards: Dict[str, PresetCard] = {}
        for i, key in enumerate(sst.PRESET_ORDER):
            card = PresetCard(key)
            card.clicked.connect(lambda _=False, k=key: self._choose(k))
            grid.addWidget(card, i // 2, i % 2)
            self.cards[key] = card
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        self.hint = W.label(HINT, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        lay.addWidget(W.divider(False))
        self.burn_chk = QCheckBox(BURN_TEXT)
        self.burn_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.burn_chk.setChecked(True)
        self.burn_chk.toggled.connect(lambda v: None if self._syncing else self.burnChanged.emit(bool(v)))
        lay.addWidget(self.burn_chk)
        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        outer.addWidget(W.divider(False))
        foot = QWidget()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 10, 16, 12)
        fl.setSpacing(8)
        self.import_btn = W.secondary_button(IMPORT_SRT_TEXT, height=34)
        self.import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_btn.clicked.connect(lambda: self.importSrtRequested.emit())
        fl.addWidget(self.import_btn, 1)
        self.srt_btn = W.secondary_button(EXPORT_SRT_TEXT, height=34)
        self.srt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.srt_btn.clicked.connect(self.exportSrtRequested)
        fl.addWidget(self.srt_btn, 1)
        outer.addWidget(foot)
        self.retheme()

    def retheme(self) -> None:
        self.burn_chk.setStyleSheet(f"color: {C('text.primary')};")
        for card in self.cards.values():
            card.update()

    @property
    def chosen(self) -> Optional[str]:
        return next((k for k, c in self.cards.items() if c.isChecked()), None)

    def update_project(self, p: Project) -> None:
        st = sst.default_style(p.subtitle_styles)
        aspect = str((p.settings.get("canvas") or {}).get("aspect", "original"))
        self._syncing = True
        try:
            self.header.set_meta(ASPECT_META.get(aspect, aspect))
            for k, card in self.cards.items():
                card.setChecked(k == st.get("preset"))
            self.burn_chk.setChecked(bool(p.export.get("burn_subs", True)))
            self.srt_btn.setEnabled(bool(p.segments))
        finally:
            self._syncing = False

    def _choose(self, key: str) -> None:
        for k, card in self.cards.items():
            card.setChecked(k == key)
        if not self._syncing:
            self.presetChosen.emit(key)
