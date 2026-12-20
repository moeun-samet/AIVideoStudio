"""Clip items on the timeline scene (plan 4.3; designs editor-03 and editor-components).
Scene x is pixels at the current zoom (items are re-laid out on zoom so text and borders keep
their pixel sizes); scene y is the track row.

Every clip paints its body (`paint_body`) and, when selected, the 2 px white border with
6 px white trim handles at both ends. Level of detail: a clip narrower than `MIN_TEXT_W`
shows its box only; waveforms and thumbnails are drawn for the exposed part at the current
zoom, one peak per pixel column."""
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem

from src.core import segment_status as ss
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor
from src.ui_qt.timeline import model

C = tokens.color
S = tokens.STATUS
RADIUS = tokens.RADIUS["clip"]
HANDLE_W = 6                 # white trim handle inside the 2 px selection border
SELECT_W = 2
MIN_TEXT_W = 14              # narrower clips draw no text, waveform or thumbnails
WAVE_PITCH = 4               # voice waveform: one 1 px bar every 4 px (editor-components)
WAVE_OPACITY = 0.8
LINE_H = 17                  # first line of a voice clip: dot, #n, label
ORPHAN_TIP = "ទីតាំងវីដេអូរបស់ឃ្លានេះត្រូវបានកាត់ចេញ (Orphaned)"

# (background, border, dot, label colour) per voice status (design 02, 03, 05)
VOICE_COLORS: Dict[str, Tuple[str, str, str, str]] = {
    ss.READY: (S["ready"]["bg"], S["ready"]["border"], S["ready"]["dot"], S["ready"]["fg"]),
    ss.STALE: (S["stale"]["bg"], S["stale"]["border"], S["stale"]["border"], S["stale"]["fg"]),
    ss.DRAFT: (S["draft"]["bg"], S["draft"]["border"], S["draft"]["dot"], S["draft"]["fg"]),
    ss.ERROR: (S["error"]["bg"], S["error"]["border"], S["error"]["border"], S["error"]["fg"]),
    model.OVERFLOW: (S["ready"]["bg"], S["overflow"]["border"], S["overflow"]["border"], S["error"]["fg"]),
    model.GENERATING: (S["generating"]["bg"], S["generating"]["border"], S["generating"]["border"],
                       S["generating"]["fg"]),
}
# waveform colour per status; draft, generating and error clips have no audio to show
WAVE_COLORS: Dict[str, str] = {ss.READY: S["ready"]["wave"], model.OVERFLOW: S["ready"]["wave"],
                               ss.STALE: S["stale"]["wave"]}


SOLID_W = 2 * RADIUS + 2       # narrower clips draw as plain rects (level of detail, B4)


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
        self._rect = QRectF()
        self._brect = QRectF()
        self._place_rect()
        self.selected_flag = False
        self.kind = ""
        self.clip_key = ""
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, False)

    def place(self, x0: float, x1: float) -> None:
        self.prepareGeometryChange()
        x0, x1 = round(x0), round(x1)            # whole pixels keep the 1 px borders crisp
        self.x0, self.x1 = x0, max(x1, x0 + 2)
        self._place_rect()

    def _place_rect(self) -> None:
        # kept from place(): Qt asks for boundingRect several times per item and frame (B4)
        self._rect = QRectF(self.x0, self.row_y + self.inset, self.x1 - self.x0, self.row_h - 2 * self.inset)
        self._brect = self._rect.adjusted(-1, -1, 1, 1)

    def rect(self) -> QRectF:
        return self._rect

    def boundingRect(self) -> QRectF:
        return self._brect

    def visible_rect(self, opt) -> QRectF:
        """The part of the item worth drawing detail in (waveforms, thumbnails): the exposed
        rect, cut to what the views show. A one-hour lane is half a million pixels wide at
        a close zoom, and Qt may report all of it as exposed (B4)."""
        r = opt.exposedRect if opt is not None and not opt.exposedRect.isEmpty() else self.boundingRect()
        scene = self.scene()
        if scene is None:
            return r
        shown = QRectF()
        for view in scene.views():
            shown = shown.united(view.mapToScene(view.viewport().rect()).boundingRect())
        return r.intersected(shown.adjusted(-2, 0, 2, 0)) if not shown.isEmpty() else r

    def box(self, painter: QPainter, bg: str, border: str, width: float = 1.0,
            radii=(RADIUS, RADIUS, RADIUS, RADIUS), open_right: bool = False) -> QRectF:
        """Fill and border; `open_right` leaves the right side unbordered (a body that an
        overflow tail continues). Selected: 2 px white border on all sides."""
        if self.selected_flag:
            border = C("selection")
            width = float(SELECT_W)
            open_right = False
        full = self._rect
        r = full.adjusted(width / 2, width / 2, -width / 2, -width / 2)
        if full.width() < SOLID_W and not self.selected_flag:
            # level of detail (B4): a clip a few pixels wide has no room for corners; a plain
            # rect keeps an hour fitted on screen (1 000+ clips) inside one 60 fps frame
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.fillRect(full, qcolor(bg))
            if full.width() >= 3:
                painter.setPen(QPen(qcolor(border), 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(full.adjusted(0, 0, -1, -1))
            return r
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not open_right:
            painter.setPen(QPen(qcolor(border), width))
            painter.setBrush(qcolor(bg))
            painter.drawPath(_rounded(r, radii))
            return r
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(bg))
        painter.drawPath(_rounded(self.rect(), radii))
        tl, _tr, _br, bl = radii
        edge = QPainterPath()
        edge.moveTo(self.rect().right() + 1, r.top())
        edge.lineTo(r.left() + tl, r.top())
        edge.quadTo(r.left(), r.top(), r.left(), r.top() + tl)
        edge.lineTo(r.left(), r.bottom() - bl)
        edge.quadTo(r.left(), r.bottom(), r.left() + bl, r.bottom())
        edge.lineTo(self.rect().right() + 1, r.bottom())
        painter.setPen(QPen(qcolor(border), width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(edge)
        return r

    def handle_rects(self) -> Tuple[QRectF, QRectF]:
        """The left and right trim handles of a selected clip (border included)."""
        r = self.rect()
        w = min(SELECT_W + HANDLE_W, r.width() / 2)
        return QRectF(r.left(), r.top(), w, r.height()), QRectF(r.right() - w, r.top(), w, r.height())

    def paint_handles(self, painter: QPainter) -> None:
        left, right = self.handle_rects()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(C("selection")))
        painter.drawPath(_rounded(left, (RADIUS, 0, 0, RADIUS)))
        painter.drawPath(_rounded(right, (0, RADIUS, RADIUS, 0)))

    def paint(self, painter: QPainter, opt, _w=None) -> None:
        r = self._rect
        if r.width() < SOLID_W and not self.selected_flag:
            # level of detail (B4): an hour fitted on screen shows 1 000+ clips a few pixels
            # wide; a plain rect in the clip's colours, without corners, text or waveform
            bg, border = self.solid_colors()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.fillRect(r, qcolor(bg))
            if r.width() >= 3:
                painter.setPen(qcolor(border))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(r.adjusted(0, 0, -1, -1))
            return
        self.paint_body(painter, opt)
        if self.selected_flag:
            self.paint_handles(painter)

    def solid_colors(self) -> Tuple[str, str]:
        """(fill, border) of the clip drawn as a plain rect when it is a few pixels wide."""
        return C("bg.hover"), C("border.strong")

    def paint_body(self, painter: QPainter, opt) -> None:
        self.box(painter, *self.solid_colors())


class SubClipItem(ClipItem):
    """#2A2552 / #5144C9, text #E4E0FF 12 px, padding 0 8, elided."""

    def solid_colors(self) -> Tuple[str, str]:
        return C("sub.clip.bg"), C("sub.clip.border")

    def paint_body(self, painter: QPainter, _opt) -> None:
        r = self.box(painter, *self.solid_colors())
        if r.width() < MIN_TEXT_W:
            return
        font = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        painter.setFont(font)
        painter.setPen(qcolor("sub.clip.fg"))
        text_r = r.adjusted(8, 0, -8, 0)
        if text_r.width() > 4:
            text = QFontMetrics(font).elidedText(self.data_.text, Qt.TextElideMode.ElideRight, int(text_r.width()))
            painter.drawText(text_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class VoiceClipItem(ClipItem):
    """Status colours (plan 3.4; editor-components): first line is a 7 px dot, `#n` (mono) and
    the label, padding 4 8. Below it, ready and stale clips draw the take's waveform (1 px
    bars every 4 px at 80% in the status wave colour, mapped through the clip's tempo);
    generating clips fill left to right with the progress. An overflowing body has no right
    border: the striped tail continues it."""

    def __init__(self, row_y: float, row_h: float, data=None, peaks=None):
        super().__init__(row_y, row_h, data)
        self.peaks = peaks            # media_assets.Peaks of the take, or None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)
        if data is not None and data.orphaned:
            self.setToolTip(ORPHAN_TIP)

    def paint_orphan(self, painter: QPainter) -> None:
        """An orphaned clip (its moment was cut out) gets a dashed amber outline inside its
        border, so it stands out until the user moves or re-anchors it."""
        pen = QPen(qcolor(S["stale"]["border"]), 1)
        pen.setDashPattern([3, 2])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(_rounded(self.rect().adjusted(2.5, 2.5, -2.5, -2.5), (RADIUS - 1,) * 4))

    def colors(self) -> Tuple[str, str, str, str]:
        return VOICE_COLORS.get(self.data_.status, VOICE_COLORS[ss.DRAFT])

    def wave_rect(self) -> QRectF:
        r = self.rect().adjusted(1, 4, -1, -4)
        return QRectF(r.left(), r.top() + LINE_H + 2, r.width(), max(0.0, r.bottom() - r.top() - LINE_H - 2))

    def wave_bars(self, exposed: QRectF):
        """(x, half height) of each waveform bar within `exposed`: one bar per WAVE_PITCH
        columns at scene x multiples of the pitch, each the loudest of its columns."""
        v = self.data_
        if self.peaks is None or v.audio_start_us is None or self.data_.status not in WAVE_COLORS:
            return []
        wr = self.wave_rect()
        if wr.height() < 4 or wr.width() < MIN_TEXT_W:
            return []
        a, b = self.span
        us_per_px = (b - a) / max(1.0, self.x1 - self.x0)
        c0 = int(max(wr.left(), exposed.left()) // WAVE_PITCH * WAVE_PITCH)
        c1 = int(min(wr.right(), exposed.right() + 1))
        if c1 <= c0:
            return []
        t0 = a + (c0 - self.x0) * us_per_px                  # timeline time at column c0
        src0 = v.trim_in_us + (t0 - v.audio_start_us) * v.tempo
        cols = column_peaks(self.peaks.values, self.peaks.per_sec, src0, us_per_px * v.tempo, c1 - c0)
        half = wr.height() / 2
        out = []
        for i in range(0, len(cols), WAVE_PITCH):
            x = c0 + i
            if x < wr.left() or src0 + i * us_per_px * v.tempo < 0:
                continue
            peak = float(cols[i:i + WAVE_PITCH].max())
            if peak > 0:
                out.append((x + 0.5, max(0.5, peak * half)))
        return out

    def solid_colors(self) -> Tuple[str, str]:
        bg, border, _dot, _fg = self.colors()
        return bg, border

    def paint_body(self, painter: QPainter, opt) -> None:
        bg, border, dot, fg = self.colors()
        status = self.data_.status
        r = self.box(painter, bg, border, radii=(RADIUS, 0, 0, RADIUS) if status == model.OVERFLOW else
                     (RADIUS,) * 4, open_right=status == model.OVERFLOW)
        if status == model.GENERATING and self.data_.progress:
            painter.save()
            painter.setClipPath(_rounded(r, (RADIUS,) * 4))
            fill = QRectF(r.left(), r.top(), r.width() * self.data_.progress, r.height())
            painter.fillRect(fill, qcolor(S["generating"]["fill"]))
            painter.restore()
        if self.data_.orphaned and r.width() > 6:
            self.paint_orphan(painter)
        if r.width() < MIN_TEXT_W:
            return
        exposed = self.visible_rect(opt)
        bars = self.wave_bars(exposed)
        if bars:
            wr = self.wave_rect()
            cy = wr.center().y()
            col = qcolor(WAVE_COLORS[status])
            col.setAlphaF(WAVE_OPACITY)
            painter.save()
            painter.setClipRect(wr)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.setPen(QPen(col, 1))
            painter.drawLines([QLineF(x, cy - h, x, cy + h) for x, h in bars])
            painter.restore()
        inner = r.adjusted(8, 4, -8, -4)
        if inner.width() <= 2:
            return
        painter.save()
        painter.setClipRect(inner)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(dot))
        painter.drawEllipse(QRectF(inner.left(), inner.top() + (LINE_H - 7) / 2, 7, 7))
        x = inner.left() + 7 + 6
        mono = fonts.mono_font(tokens.TYPE_SIZE["meta"])
        painter.setFont(mono)
        painter.setPen(qcolor("text.primary"))
        num = f"#{self.data_.number}"
        painter.drawText(QRectF(x, inner.top(), inner.right() - x, LINE_H),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, num)
        x += QFontMetrics(mono).horizontalAdvance(num) + 6
        ui = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        painter.setFont(ui)
        painter.setPen(qcolor(fg))
        painter.drawText(QRectF(x, inner.top(), max(0, inner.right() - x), LINE_H),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.data_.label)
        painter.restore()


class OverflowTailItem(ClipItem):
    """The audio past the slot: 1 px #EF4444 border without the left side, radius 0 4 4 0,
    135° stripes #EF4444 / #4A1515, 4 px each; a 1 px dashed white line where the slot ends."""

    def solid_colors(self) -> Tuple[str, str]:
        return "#4A1515", "#EF4444"

    def paint_body(self, painter: QPainter, _opt) -> None:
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
        boundary = QPen(qcolor(S["overflow"]["boundary"]), 1)
        boundary.setDashPattern([3, 3])
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(boundary)
        painter.drawLine(QLineF(r.left() + 0.5, r.top(), r.left() + 0.5, r.bottom()))


class VideoClipItem(ClipItem):
    """Inset 4, 1 px border.strong, radius 4; thumbnails from the sprite with 2 px gaps; label
    chip 11 px white on video.label.bg at 6,4."""
    inset = 4
    GAP = 2

    def __init__(self, row_y: float, row_h: float, data, sprite=None):
        super().__init__(row_y, row_h, data)
        self.sprite = sprite
        # only the exposed part is painted: a zoomed-in clip can be 100k px wide
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)

    def src_us_at(self, x: float) -> int:
        """Source time under scene x."""
        v = self.data_
        width = max(1.0, self.x1 - self.x0)
        return int(v.src_in_us + (x - self.x0) * (v.end_us - v.start_us) / width)

    def thumb_rects(self, exposed: QRectF):
        """(target rect, source time) of each thumbnail tile that meets `exposed`."""
        inner = self.rect().adjusted(1, 1, -1, -1)
        th = inner.height()
        tw = th * self.sprite.cell_w / max(1, self.sprite.cell_h)
        step = tw + self.GAP
        first = max(0, int((exposed.left() - inner.left()) // step))
        x = inner.left() + first * step
        out = []
        while x < min(inner.right(), exposed.right()):
            out.append((QRectF(x, inner.top(), min(tw, inner.right() - x), th), self.src_us_at(x)))
            x += step
        return out

    def solid_colors(self) -> Tuple[str, str]:
        if getattr(self.data_, "missing", False):
            return C("danger.border"), C("danger.border")
        return C("bg.hover"), C("border.strong")

    def paint_body(self, painter: QPainter, opt) -> None:
        missing = bool(getattr(self.data_, "missing", False))
        r = self.box(painter, C("bg.hover"), C("danger.border") if missing else C("border.strong"))
        if missing:                                  # media gone (plan 3.6): red hatch, no thumbnails
            painter.save()
            painter.setClipPath(_rounded(self.rect().adjusted(1, 1, -1, -1), (RADIUS - 1,) * 4))
            painter.fillRect(r, QBrush(qcolor("danger.fg"), Qt.BrushStyle.BDiagPattern))
            painter.restore()
        elif self.sprite is not None and r.width() >= MIN_TEXT_W:
            exposed = self.visible_rect(opt)
            painter.save()
            painter.setClipPath(_rounded(self.rect().adjusted(1, 1, -1, -1), (RADIUS - 1,) * 4))
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            for target, src_us in self.thumb_rects(exposed):
                cell = self.sprite.cell(src_us)
                # the last tile may be cut by the clip's end: show the same part of the cell
                source = QRectF(cell.x(), cell.y(), target.width() * cell.height() / max(1.0, target.height()),
                                cell.height())
                painter.drawImage(target, self.sprite.image, source)
            painter.restore()
        font = fonts.ui_font(tokens.TYPE_SIZE["clip_chip"])
        fm = QFontMetrics(font)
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


@dataclass(frozen=True)
class WavePiece:
    """One video clip's part of the original-audio lane."""
    start_us: int
    end_us: int
    src_in_us: int
    peaks: object            # media_assets.Peaks or None


def column_peaks(peaks, per_sec: int, src0_us: float, us_per_px: float, columns: int):
    """Peak (0..1) of each pixel column starting at source time src0_us."""
    import numpy as np
    values = np.asarray(peaks)
    if columns <= 0 or not len(values):
        return np.zeros(max(columns, 0), dtype=np.float32)
    edges = src0_us + np.arange(columns + 1) * us_per_px
    idx = np.clip((edges * per_sec / 1_000_000).astype(np.int64), 0, len(values))
    out = np.zeros(columns, dtype=np.float32)
    lo = idx[:-1]
    hi = np.minimum(np.maximum(idx[1:], lo + 1), len(values))
    n = int(np.count_nonzero(lo < len(values)))       # columns are in order: the rest are past the end
    if n:
        # only the peaks under these columns, converted once (a one-hour source has 720 000)
        start, stop = int(lo[0]), int(hi[n - 1])
        seg = values[start:stop].astype(np.float32)
        # reduceat runs each start to the next start (columns are contiguous; a column under
        # one peak repeats its start, which gives that peak); the last runs to its own end
        out[:n] = np.maximum.reduceat(seg, lo[:n] - start)
        out[n - 1] = seg[lo[n - 1] - start:].max()
    return out


class OrigAudioItem(ClipItem):
    """#16302A / #2E6B5A lane under the video clips, waveform #4FB39A from the media peaks,
    label chip "សំឡេងដើម · Duck 15%" (12 px on rgba(15,15,17,0.85), 8 px from the left)."""
    inset = 4

    def __init__(self, row_y: float, row_h: float, label: str, show_label: bool, pieces=(), muted: bool = False):
        super().__init__(row_y, row_h, None)
        self.label, self.show_label = label, show_label
        self.pieces = tuple(pieces)
        self.muted = bool(muted)
        self.kind = "orig_audio"
        self.clip_key = "orig_audio"
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)

    def wave_lines(self, exposed: QRectF):
        """Vertical lines (x, half height) of the waveform within `exposed`."""
        a, b = self.span
        width = max(1.0, self.x1 - self.x0)
        us_per_px = (b - a) / width
        r = self.rect()
        half = max(1.0, r.height() / 2 - 4)
        out = []
        for piece in self.pieces:
            if piece.peaks is None:
                continue
            px0 = self.x0 + (piece.start_us - a) / us_per_px
            px1 = self.x0 + (piece.end_us - a) / us_per_px
            c0 = int(max(px0, exposed.left(), r.left() + 1))
            c1 = int(min(px1, exposed.right() + 1, r.right() - 1))
            if c1 <= c0:
                continue
            src0 = piece.src_in_us + (c0 - px0) * us_per_px
            values = column_peaks(piece.peaks.values, piece.peaks.per_sec, src0, us_per_px, c1 - c0)
            out += [(c0 + i + 0.5, max(0.5, float(v) * half)) for i, v in enumerate(values)]
        return out

    def solid_colors(self) -> Tuple[str, str]:
        return (C("bg.active"), C("danger.border")) if self.muted else (C("orig.lane.bg"), C("orig.lane.border"))

    def paint_body(self, painter: QPainter, opt) -> None:
        bg_tok = C("bg.active") if self.muted else C("orig.lane.bg")
        bd_tok = C("danger.border") if self.muted else C("orig.lane.border")
        r = self.box(painter, bg_tok, bd_tok)
        exposed = self.visible_rect(opt)
        lines = self.wave_lines(exposed)
        if lines:
            cy = r.center().y()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            wave_col = QColor("#6B6B76") if self.muted else qcolor("orig.lane.wave")
            painter.setPen(QPen(wave_col, 1))
            painter.drawLines([QLineF(x, cy - h, x, cy + h) for x, h in lines])
        if not self.show_label or r.width() < 40:
            return
        font = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        fm = QFontMetrics(font)
        text = fm.elidedText(self.label, Qt.TextElideMode.ElideRight, int(r.width() - 28))
        chip = QRectF(r.left() + 8, r.center().y() - fm.height() / 2, fm.horizontalAdvance(text) + 12, fm.height())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(58, 21, 21, 225) if self.muted else QColor(15, 15, 17, round(0.85 * 255))))
        painter.drawRoundedRect(chip, tokens.RADIUS["chip"], tokens.RADIUS["chip"])
        painter.setFont(font)
        painter.setPen(qcolor("danger.fg") if self.muted else qcolor("text.primary"))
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


class MarkerLineItem(QGraphicsItem):
    """1 px accent line through the tracks at a marker (plan 4.3); its triangle is on the ruler."""

    def __init__(self, height: float):
        super().__init__()
        self.h = height
        self.setZValue(50)

    def boundingRect(self) -> QRectF:
        return QRectF(-1, 0, 3, self.h)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        painter.fillRect(QRectF(0, 0, 1, self.h), qcolor("accent"))


class NarrowClipsItem(QGraphicsItem):
    """Level of detail (B4): clips only a few pixels wide (an hour fitted on screen) are
    hidden and drawn here as plain rects, batched by colour, in one paint call instead of
    one per clip. The clip items stay for hit-testing, selection and drags."""

    def __init__(self):
        super().__init__()
        self.batches = {}            # (fill, border, opacity, outlined) -> [QRectF]
        self._bounds = QRectF()
        self.setZValue(-1)

    def set_clips(self, clips) -> None:
        self.prepareGeometryChange()
        batches = {}
        bounds = QRectF()
        for it in clips:
            fill, border = it.solid_colors()
            r = it.rect()
            outlined = r.width() >= 3
            key = (fill, border, round(it.opacity(), 3), outlined)
            batches.setdefault(key, []).append(r.adjusted(0, 0, -1, -1) if outlined else r)
            bounds = bounds.united(r)
        self.batches = batches
        self._bounds = bounds
        self.update()

    @property
    def count(self) -> int:
        return sum(len(v) for v in self.batches.values())

    def boundingRect(self) -> QRectF:
        return self._bounds.adjusted(-1, -1, 1, 1)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for (fill, border, opacity, outlined), rects in self.batches.items():
            painter.setOpacity(opacity)
            painter.setBrush(qcolor(fill))
            painter.setPen(qcolor(border) if outlined else Qt.PenStyle.NoPen)
            painter.drawRects(rects)
        painter.setOpacity(1.0)


class MarqueeItem(QGraphicsItem):
    """The rubber band of a marquee selection: 1 px accent border over accent at 12%."""

    def __init__(self):
        super().__init__()
        self.r = QRectF()
        self.setZValue(120)
        self.setVisible(False)

    def set_rect(self, r: QRectF) -> None:
        self.prepareGeometryChange()
        self.r = QRectF(r).normalized()

    def boundingRect(self) -> QRectF:
        return self.r.adjusted(-1, -1, 1, 1)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        fill = qcolor("accent")
        fill.setAlphaF(0.12)
        painter.fillRect(self.r, fill)
        painter.setPen(QPen(qcolor("accent"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.r.adjusted(0.5, 0.5, -0.5, -0.5))


class SnapGuideItem(QGraphicsItem):
    """Dashed 1 px accent.link line through the tracks where a drag snapped (editor-04)."""

    def __init__(self, height: float):
        super().__init__()
        self.h = height
        self.setZValue(110)
        self.setVisible(False)

    def boundingRect(self) -> QRectF:
        return QRectF(-1, 0, 3, self.h)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        pen = QPen(qcolor("accent.link"), 1)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.drawLine(QLineF(0.5, 0, 0.5, self.h))


class SnapChipItem(QGraphicsItem):
    """"Snap · 00:46.00 (+1.00s)": accent chip, radius 4, padding 2 8, white mono 12 with the
    delta in accent.link; 8 px right of the guide, 6 px below the top of the tracks."""
    DX, TOP = 8, 6

    def __init__(self):
        super().__init__()
        self.text, self.delta = "", ""
        self.setZValue(111)
        self.setVisible(False)

    def set_text(self, text: str, delta: str) -> None:
        self.prepareGeometryChange()
        self.text, self.delta = text, delta

    def _metrics(self):
        font = fonts.mono_font(tokens.TYPE_SIZE["meta"])
        fm = QFontMetrics(font)
        main_w = fm.horizontalAdvance(self.text + " ")
        return font, fm, main_w, main_w + fm.horizontalAdvance(self.delta)

    def boundingRect(self) -> QRectF:
        _f, fm, _m, w = self._metrics()
        return QRectF(self.DX, self.TOP, w + 16, fm.height() + 4)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        font, fm, main_w, _total = self._metrics()
        r = self.boundingRect()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor("accent"))
        painter.drawRoundedRect(r, RADIUS, RADIUS)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        text_r = r.adjusted(8, 2, -8, -2)
        painter.drawText(text_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)
        painter.setPen(qcolor("accent.link"))
        painter.drawText(text_r.adjusted(main_w, 0, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         self.delta)


class TrimEdgeItem(QGraphicsItem):
    """The edge being trimmed: a 2 px white line with a 3 px white glow at 15% (editor-04)."""

    def __init__(self, height: float):
        super().__init__()
        self.h = height
        self.setZValue(105)
        self.setVisible(False)

    def boundingRect(self) -> QRectF:
        return QRectF(-5, 0, 10, self.h)

    def paint(self, painter: QPainter, _opt, _w=None) -> None:
        painter.fillRect(QRectF(-4, 0, 8, self.h), QColor(255, 255, 255, round(0.15 * 255)))
        painter.fillRect(QRectF(-1, 0, 2, self.h), QColor("#FFFFFF"))


def text_of(item: Optional[QGraphicsItem]) -> str:
    """The visible label of a clip item (for tests and accessibility)."""
    if isinstance(item, SubClipItem):
        return item.data_.text
    if isinstance(item, (VoiceClipItem, VideoClipItem)):
        return item.data_.label
    if isinstance(item, OrigAudioItem):
        return item.label
    return ""
