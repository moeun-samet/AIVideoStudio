"""Clip items on the timeline scene (plan 4.3; design editor-03). Scene x is pixels at the
current zoom (items are re-laid out on zoom so text and borders keep their pixel sizes);
scene y is the track row. Read-only in P1-7: Phase 2 adds selection, trim handles and drags."""
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem

from src.core import segment_status as ss
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor
from src.ui_qt.timeline import model

C = tokens.color
S = tokens.STATUS
RADIUS = tokens.RADIUS["clip"]

# (background, border, dot, label colour) per voice status (design 02, 03, 05)
VOICE_COLORS: Dict[str, Tuple[str, str, str, str]] = {
    ss.READY: (S["ready"]["bg"], S["ready"]["border"], S["ready"]["dot"], S["ready"]["fg"]),
    ss.STALE: (S["stale"]["bg"], S["stale"]["border"], S["stale"]["border"], S["stale"]["fg"]),
    ss.DRAFT: (S["draft"]["bg"], S["draft"]["border"], S["draft"]["dot"], S["draft"]["fg"]),
    ss.ERROR: (S["error"]["bg"], S["error"]["border"], S["error"]["border"], S["error"]["fg"]),
    model.OVERFLOW: (S["ready"]["bg"], S["overflow"]["border"], S["overflow"]["border"], S["error"]["fg"]),
}


def _rounded(rect: QRectF, radii=(RADIUS, RADIUS, RADIUS, RADIUS)) -> QPainterPath:
    """Rounded rect with per-corner radii (top-left, top-right, bottom-right, bottom-left)."""
    tl, tr, br, bl = radii
    p = QPainterPath()
    p.moveTo(rect.left() + tl, rect.top())
    p.lineTo(rect.right() - tr, rect.top())
    p.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + tr)
    p.lineTo(rect.right(), rect.bottom() - br)
    p.quadTo(rect.right(), rect.bottom(), rect.right() - br, rect.bottom())
    p.lineTo(rect.left() + bl, rect.bottom())
    p.quadTo(rect.left(), rect.bottom(), rect.left(), rect.bottom() - bl)
    p.lineTo(rect.left(), rect.top() + tl)
    p.quadTo(rect.left(), rect.top(), rect.left() + tl, rect.top())
    p.closeSubpath()
    return p


class ClipItem(QGraphicsItem):
    """A box between two times on one track row. `place(x0, x1)` sets the horizontal span."""
    inset = 5

    def __init__(self, row_y: float, row_h: float, data=None):
        super().__init__()
        self.data_ = data
        self.row_y, self.row_h = row_y, row_h
        self.x0 = self.x1 = 0.0
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, False)

    def place(self, x0: float, x1: float) -> None:
        self.prepareGeometryChange()
        x0, x1 = round(x0), round(x1)            # whole pixels keep the 1 px borders crisp
        self.x0, self.x1 = x0, max(x1, x0 + 2)

    def rect(self) -> QRectF:
        return QRectF(self.x0, self.row_y + self.inset, self.x1 - self.x0, self.row_h - 2 * self.inset)

    def boundingRect(self) -> QRectF:
        return self.rect().adjusted(-1, -1, 1, 1)

    def box(self, painter: QPainter, bg: str, border: str, width: float = 1.0,
            radii=(RADIUS, RADIUS, RADIUS, RADIUS)) -> QRectF:
        r = self.rect().adjusted(width / 2, width / 2, -width / 2, -width / 2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(qcolor(border), width))
        painter.setBrush(qcolor(bg))
        painter.drawPath(_rounded(r, radii))
        return r


class SubClipItem(ClipItem):
    """#2A2552 / #5144C9, text #E4E0FF 12 px, padding 0 8, elided."""

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        r = self.box(painter, C("sub.clip.bg"), C("sub.clip.border"))
        font = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        painter.setFont(font)
        painter.setPen(qcolor("sub.clip.fg"))
        text_r = r.adjusted(8, 0, -8, 0)
        if text_r.width() > 4:
            text = QFontMetrics(font).elidedText(self.data_.text, Qt.TextElideMode.ElideRight, int(text_r.width()))
            painter.drawText(text_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class VoiceClipItem(ClipItem):
    """Status colours (plan 3.4): first line is a 7 px dot, `#n` (mono) and the label, padding
    4 8. The waveform from the take peaks arrives with the media indexer (P1-6)."""

    def colors(self) -> Tuple[str, str, str, str]:
        return VOICE_COLORS.get(self.data_.status, VOICE_COLORS[ss.DRAFT])

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        bg, border, dot, fg = self.colors()
        r = self.box(painter, bg, border)
        inner = r.adjusted(8, 4, -8, -4)
        if inner.width() <= 2:
            return
        painter.save()
        painter.setClipRect(inner)
        line_h = 17
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(dot))
        painter.drawEllipse(QRectF(inner.left(), inner.top() + (line_h - 7) / 2, 7, 7))
        x = inner.left() + 7 + 6
        mono = fonts.mono_font(tokens.TYPE_SIZE["meta"])
        painter.setFont(mono)
        painter.setPen(qcolor("text.primary"))
        num = f"#{self.data_.number}"
        painter.drawText(QRectF(x, inner.top(), inner.right() - x, line_h),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, num)
        x += QFontMetrics(mono).horizontalAdvance(num) + 6
        ui = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        painter.setFont(ui)
        painter.setPen(qcolor(fg))
        painter.drawText(QRectF(x, inner.top(), max(0, inner.right() - x), line_h),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.data_.label)
        painter.restore()


class OverflowTailItem(ClipItem):
    """The audio past the slot: 1 px #EF4444 border without the left side, radius 0 4 4 0,
    135° stripes #EF4444 / #4A1515, 4 px each."""

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        r = self.rect()
        path = _rounded(r, (0, RADIUS, RADIUS, 0))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(r, qcolor(S["overflow"]["stripe.alt"]))
        pen = QPen(qcolor(S["overflow"]["stripe"]), 4 / 1.4142)
        painter.setPen(pen)
        step = 8 * 1.4142        # 8 px period measured across the stripes
        x = r.left() - r.height()
        while x < r.right() + r.height():
            painter.drawLine(int(x), int(r.bottom()), int(x + r.height()), int(r.top()))
            x += step
        painter.restore()
        painter.setPen(QPen(qcolor(S["overflow"]["border"]), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        h = r.adjusted(0, 0.5, -0.5, -0.5)
        edge = QPainterPath()
        edge.moveTo(h.left(), h.top())
        edge.lineTo(h.right() - RADIUS, h.top())
        edge.quadTo(h.right(), h.top(), h.right(), h.top() + RADIUS)
        edge.lineTo(h.right(), h.bottom() - RADIUS)
        edge.quadTo(h.right(), h.bottom(), h.right() - RADIUS, h.bottom())
        edge.lineTo(h.left(), h.bottom())
        painter.drawPath(edge)


class VideoClipItem(ClipItem):
    """Inset 4, 1 px border.strong, radius 4; label chip 11 px white on video.label.bg at
    6,4. Thumbnails from the sprite arrive with the media indexer (P1-6)."""
    inset = 4

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        self.box(painter, C("bg.hover"), C("border.strong"))
        font = fonts.ui_font(tokens.TYPE_SIZE["clip_chip"])
        fm = QFontMetrics(font)
        r = self.rect()
        avail = r.width() - 12
        if avail < 16:
            return
        text = fm.elidedText(self.data_.label, Qt.TextElideMode.ElideRight, int(avail - 10))
        chip = QRectF(r.left() + 6, r.top() + 4, fm.horizontalAdvance(text) + 10, fm.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor("video.label.bg"))
        painter.drawRoundedRect(chip, tokens.RADIUS["chip"], tokens.RADIUS["chip"])
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)


class OrigAudioItem(ClipItem):
    """#16302A / #2E6B5A lane under a video clip, label chip "សំឡេងដើម · Duck 15%"
    (12 px on rgba(15,15,17,0.85), 8 px from the left). Waveform from the media peaks: P1-6."""
    inset = 4

    def __init__(self, row_y: float, row_h: float, label: str, show_label: bool):
        super().__init__(row_y, row_h, None)
        self.label, self.show_label = label, show_label

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        r = self.box(painter, C("orig.lane.bg"), C("orig.lane.border"))
        if not self.show_label or r.width() < 40:
            return
        font = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        fm = QFontMetrics(font)
        text = fm.elidedText(self.label, Qt.TextElideMode.ElideRight, int(r.width() - 28))
        chip = QRectF(r.left() + 8, r.center().y() - fm.height() / 2, fm.horizontalAdvance(text) + 12, fm.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(15, 15, 17, round(0.85 * 255))))
        painter.drawRoundedRect(chip, tokens.RADIUS["chip"], tokens.RADIUS["chip"])
        painter.setFont(font)
        painter.setPen(qcolor("text.primary"))
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)


class PlayheadLine(QGraphicsItem):
    """1 px #EF4444 through the tracks; the head is drawn by the ruler."""

    def __init__(self, height: float):
        super().__init__()
        self.h = height
        self.setZValue(100)

    def boundingRect(self) -> QRectF:
        return QRectF(-1, 0, 3, self.h)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        painter.fillRect(QRectF(0, 0, 1, self.h), qcolor("playhead"))


def text_of(item: Optional[QGraphicsItem]) -> str:
    """The visible label of a clip item (for tests and accessibility)."""
    if isinstance(item, SubClipItem):
        return item.data_.text
    if isinstance(item, (VoiceClipItem, VideoClipItem)):
        return item.data_.label
    if isinstance(item, OrigAudioItem):
        return item.label
    return ""
