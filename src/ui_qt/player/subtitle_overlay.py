"""
Subtitle overlay on the preview frame (design editor-06a / 06b, P4-3).

- `SubtitleOverlay` covers the canvas-shaped frame and never takes the mouse. It paints the
  safe-area guides (action safe at 5 %, dashed accent with an "Action safe" label; title safe
  at 10 %, dashed white) when the transport's toggle is on, and, for the QtMultimedia
  fallback player that has no libass, the current cue's text (plan 5.6).
- `SubtitleDragBox` is a small sibling over the current cue while subtitles are being
  styled: a 1.5 px accent box (radius 4) 6 px around the text, white 8x8 side handles and the
  chip "Y 68% · ក្រោម" 34 px above it. Dragging it moves the style's position (a canvas
  fraction, the bottom centre of the text: `\\an2\\pos`); x snaps to the centre line.

`cue_rect` gives the text's box from the style and the canvas `PlayRes`, measured with the
style's real font, so the box sits on what mpv (libass) draws.
"""
from typing import Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from src.core import subtitle_style as sst
from src.ui_qt.theme import fonts, tokens

C = tokens.color
ACTION_SAFE, TITLE_SAFE = 0.05, 0.10
ACTION_LABEL = "Action safe"
BOX_PAD = 6                     # the box around the text
HANDLE = 8
HANDLE_OUT = 10                 # handle centre-line offset outside the text
CHIP_RISE = 34                  # chip top above the text top
SNAP_X = 0.02                   # x within 2 % of the centre snaps to it
MARGIN = (HANDLE_OUT + HANDLE // 2 + 2, CHIP_RISE + 4, HANDLE_OUT + HANDLE // 2 + 2, BOX_PAD + 2)


def _qcolor(hex_color: str) -> QColor:
    h = (hex_color or "#FFFFFF").lstrip("#")
    c = QColor("#" + h[:6])
    if len(h) == 8:
        c.setAlpha(int(h[6:8], 16))
    return c


def scale_of(frame_h: float, play_res: Tuple[int, int]) -> float:
    return frame_h / max(1, play_res[1])


def cue_font(cue, scale: float):
    return fonts.subtitle_font(max(1, round(float(cue.style.get("size_px", 48)) * scale)),
                               bold=bool(cue.style.get("bold_highlight")))


def cue_rect(cue, pos, frame_w: float, frame_h: float, play_res: Tuple[int, int]) -> QRectF:
    """The text block of `cue` at `pos` (canvas fraction, bottom centre) in frame pixels."""
    scale = scale_of(frame_h, play_res)
    fm = QFontMetricsF(cue_font(cue, scale))
    w = max((fm.horizontalAdvance(line) for line in cue.lines), default=0.0)
    h = fm.height() * max(1, len(cue.lines))
    cx, bottom = float(pos[0]) * frame_w, float(pos[1]) * frame_h
    return QRectF(cx - w / 2, bottom - h, w, h)


def snap(x: float, y: float, text_h_frac: float) -> Tuple[float, float]:
    """Clamp to the canvas (the text stays inside it) and snap x to the centre line."""
    if abs(x - 0.5) <= SNAP_X:
        x = 0.5
    return round(min(max(x, 0.0), 1.0), 4), round(min(max(y, min(1.0, text_h_frac)), 1.0), 4)


class SubtitleOverlay(QWidget):
    """Guides and fallback text over the frame; transparent to the mouse."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.show_safe = False
        self.draw_text = False
        self.cue = None
        self.pos = (0.5, 0.68)
        self.play_res = (1920, 1080)

    def set_show_safe(self, on: bool) -> None:
        self.show_safe = bool(on)
        self.update()

    def set_draw_text(self, on: bool) -> None:
        self.draw_text = bool(on)
        self.update()

    def set_cue(self, cue, pos=None, play_res: Optional[Tuple[int, int]] = None) -> None:
        self.cue = cue
        if pos is not None:
            self.pos = (float(pos[0]), float(pos[1]))
        if play_res:
            self.play_res = (int(play_res[0]), int(play_res[1]))
        self.update()

    def text_rect(self) -> Optional[QRectF]:
        if self.cue is None:
            return None
        return cue_rect(self.cue, self.pos, self.width(), self.height(), self.play_res)

    def paintEvent(self, _e) -> None:
        if not (self.show_safe or (self.draw_text and self.cue is not None)):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.draw_text and self.cue is not None:
            self._paint_text(p)
        if self.show_safe:
            self._paint_guides(p)
        p.end()

    def _paint_guides(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        for inset, color in ((ACTION_SAFE, QColor(109, 93, 252, 230)), (TITLE_SAFE, QColor(255, 255, 255, 178))):
            pen = QPen(color, 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            x0, y0 = round(w * inset), round(h * inset)            # whole pixels: a crisp 1 px line
            x1, y1 = round(w * (1 - inset)), round(h * (1 - inset))
            p.drawRect(QRectF(x0 + 0.5, y0 + 0.5, x1 - x0 - 1, y1 - y0 - 1))
        font = fonts.ui_font(11)
        fm = QFontMetricsF(font)
        lw, lh = fm.horizontalAdvance(ACTION_LABEL) + 8, fm.height()
        x, y = w * ACTION_SAFE, h * ACTION_SAFE
        label = QRectF(x, max(0.0, y - lh), lw, lh)
        p.fillRect(label, QColor(C("accent")))
        p.setPen(QColor("#FFFFFF"))
        p.setFont(font)
        p.drawText(label, Qt.AlignmentFlag.AlignCenter, ACTION_LABEL)

    def _paint_text(self, p: QPainter) -> None:
        """The fallback player's subtitles: the cue in the style's font, colour, outline/box."""
        cue = self.cue
        scale = scale_of(self.height(), self.play_res)
        font = cue_font(cue, scale)
        fm = QFontMetricsF(font)
        rect = self.text_rect()
        st = cue.style
        y = rect.top()
        for line in cue.lines:
            lw = fm.horizontalAdvance(line)
            x = rect.center().x() - lw / 2
            path = QPainterPath()
            path.addText(QPointF(x, y + fm.ascent()), font, line)
            if st.get("box"):
                pad = float(st.get("outline_px", 3)) * scale
                p.fillRect(QRectF(x - pad, y - pad / 2, lw + 2 * pad, fm.height() + pad),
                           QColor(0, 0, 0, int(round(float(st.get("box_opacity", 0.7)) * 255))))
            elif st.get("outline", True):
                p.setPen(QPen(QColor(0, 0, 0), max(1.0, 2 * float(st.get("outline_px", 3)) * scale),
                              Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_qcolor(st.get("color", "#FFFFFF")))
            p.drawPath(path)
            y += fm.height()


class SubtitleDragBox(QWidget):
    """The draggable box around the current cue (a sibling above the overlay)."""
    moved = Signal(float, float)        # the new position, while dragging
    dragStarted = Signal()
    dragFinished = Signal()

    def __init__(self, overlay: SubtitleOverlay, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.overlay = overlay
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("អូសដើម្បីប្តូរទីតាំង (Drag to move)")
        self.editing = False
        self._press: Optional[QPointF] = None
        self._start = (0.5, 0.68)
        self.hide()

    def set_editing(self, on: bool) -> None:
        self.editing = bool(on)
        self.relayout()

    @property
    def dragging(self) -> bool:
        return self._press is not None

    def relayout(self) -> None:
        """Follow the overlay's cue: shown while styling and there is a cue at the playhead."""
        rect = self.overlay.text_rect() if self.editing else None
        if rect is None:
            self.hide()
            return
        l, t, r, b = MARGIN
        o = self.overlay.geometry()
        self.setGeometry(int(o.x() + rect.left() - l), int(o.y() + rect.top() - t),
                         int(rect.width() + l + r) + 1, int(rect.height() + t + b) + 1)
        self.show()
        self.raise_()
        self.update()

    def box_rect(self) -> QRectF:
        l, t, r, b = MARGIN
        return QRectF(l - BOX_PAD, t - BOX_PAD, self.width() - l - r - 1 + 2 * BOX_PAD,
                      self.height() - t - b - 1 + 2 * BOX_PAD)

    def chip_text(self) -> str:
        return sst.position_chip(self.overlay.pos)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = self.box_rect()
        accent = QColor(C("accent"))
        p.setPen(QPen(accent, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QPen(accent, 1.5))
        p.setBrush(QColor("#FFFFFF"))
        cy = box.center().y()
        for cx in (box.left() - (HANDLE_OUT - BOX_PAD), box.right() + (HANDLE_OUT - BOX_PAD)):
            p.drawRect(QRectF(cx - HANDLE / 2, cy - HANDLE / 2, HANDLE, HANDLE))
        font = fonts.mono_font(12)
        fm = QFontMetricsF(font)
        text = self.chip_text()
        cw, ch = fm.horizontalAdvance(text) + 12, fm.height() + 4
        chip = QRectF(box.center().x() - cw / 2, box.top() + BOX_PAD - CHIP_RISE, cw, ch)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(chip, 4, 4)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(font)
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    # dragging -------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton or not self.box_rect().adjusted(-HANDLE, 0, HANDLE, 0) \
                .contains(e.position()):
            e.ignore()
            return
        self._press = QPointF(e.globalPosition())     # global: the box moves under the mouse
        self._start = self.overlay.pos
        self.dragStarted.emit()
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        if self._press is None:
            return
        now = QPointF(e.globalPosition())
        ow, oh = max(1, self.overlay.width()), max(1, self.overlay.height())
        rect = self.overlay.text_rect()
        text_h = rect.height() / oh if rect is not None else 0.0
        x, y = snap(self._start[0] + (now.x() - self._press.x()) / ow,
                    self._start[1] + (now.y() - self._press.y()) / oh, text_h)
        if (x, y) != tuple(self.overlay.pos):
            self.overlay.pos = (x, y)
            self.overlay.update()
            self.relayout()
            self.moved.emit(x, y)
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self._press is not None:
            self._press = None
            self.dragFinished.emit()
        e.accept()
