"""
The timeline lanes (plan 4.2, 4.3; T-Q5): a ruler over a QGraphicsView with one item per
clip and the playhead. Read-only in P1-7: a click or drag on the ruler or the lanes moves the
playhead (`seekRequested`), the toolbar slider and Ctrl/⌘+wheel zoom, a plain wheel scrolls,
and Fit shows the whole timeline.

The playhead is owned here until the player lands (P1-5); `set_playhead` is how the player
will drive it.
"""
from typing import List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPolygonF
from PySide6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView, QVBoxLayout, QWidget

from src.core import timecode
from src.core.timeline import Project
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor
from src.ui_qt.timeline import items as I
from src.ui_qt.timeline import model, scale
from src.ui_qt.timeline.headers import TRACK_ROWS

C = tokens.color
EMPTY_TEXT = "Timeline នឹងបង្ហាញនៅទីនេះ បន្ទាប់ពីនាំចូលវីដេអូ"
HEAD_W, HEAD_H = 13, 14


def track_rows():
    """{track id: (y, height)} in scene coordinates, top-down as in the design."""
    out, y = {}, 0
    for tid, _name, h_token in TRACK_ROWS:
        h = tokens.LAYOUT[h_token]
        out[tid] = (y, h)
        y += h
    return out


ROWS = track_rows()
TRACKS_H = sum(h for _y, h in ROWS.values())


class RulerWidget(QWidget):
    """28 px, bg.panel, bottom border.default; major ticks 12 px with mono 12 labels, minor
    6 px, both #4A4A55; the playhead head (13x14 pentagon) and, while dragging, its time."""

    def __init__(self, area: "TimelineArea"):
        super().__init__(area)
        self.area = area
        self.setFixedHeight(tokens.LAYOUT["ruler.h"])
        self.dragging = False

    def paintEvent(self, _e) -> None:
        a = self.area
        p = QPainter(self)
        h = self.height()
        p.fillRect(0, 0, self.width(), h, qcolor("bg.panel"))
        p.fillRect(0, h - 1, self.width(), 1, qcolor("border.default"))
        tick = qcolor("border.strong")
        p.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"]))
        major_us, minor_us = scale.tick_steps(a.pps)
        first = max(0, a.us_at(0) // minor_us * minor_us)
        last = a.us_at(self.width()) + minor_us
        t = first
        label_pen = qcolor("text.secondary")
        while t <= last:
            x = int(round(a.view_x(t)))
            major = t % major_us == 0
            th = 12 if major else 6
            p.fillRect(x, h - 1 - th, 1, th, tick)
            if major:
                p.setPen(label_pen)
                p.drawText(QRectF(x + 4, 0, 80, h - 2), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           scale.ruler_label(t))
            t += minor_us
        if not a.model.empty:
            x = a.view_x(a.playhead_us)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor("playhead"))
            left = x - HEAD_W // 2
            p.drawPolygon(QPolygonF([QPointF(left, 0), QPointF(left + HEAD_W, 0),
                                     QPointF(left + HEAD_W, HEAD_H * 0.6), QPointF(left + HEAD_W / 2, HEAD_H),
                                     QPointF(left, HEAD_H * 0.6)]))
            p.fillRect(QRectF(int(x), HEAD_H, 1, h - HEAD_H), qcolor("playhead"))
            if self.dragging:
                p.setFont(fonts.mono_font(11))
                p.setPen(qcolor("playhead.label"))
                p.drawText(QRectF(x + HEAD_W / 2 + 4, 0, 90, h - 2),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           timecode.format_cc(a.playhead_us, always_cc=True))
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and not self.area.model.empty:
            self.dragging = True
            self.area.seek_to_view_x(e.position().x())

    def mouseMoveEvent(self, e) -> None:
        if self.dragging:
            self.area.seek_to_view_x(e.position().x())

    def mouseReleaseEvent(self, _e) -> None:
        if self.dragging:
            self.dragging = False
            self.update()
            self.area.scrubEnded.emit(self.area.playhead_us)


class TimelineView(QGraphicsView):
    def __init__(self, area: "TimelineArea"):
        super().__init__(area)
        self.area = area
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setBackgroundBrush(qcolor("bg.timeline"))
        self.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.setMouseTracking(False)
        self.setAccessibleName("Timeline")
        self.dragging = False

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, qcolor("bg.timeline"))
        line = qcolor("border.subtle")
        for i, (tid, _n, _h) in enumerate(TRACK_ROWS[:-1]):
            y, h = ROWS[tid]
            painter.fillRect(QRectF(rect.left(), y + h - 1, rect.width(), 1), line)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if self.area.model.empty:
            painter.save()
            painter.resetTransform()
            painter.setPen(qcolor("text.secondary"))
            painter.setFont(fonts.ui_font(tokens.TYPE_SIZE["list"]))
            painter.drawText(QRectF(0, 0, self.viewport().width(), TRACKS_H), Qt.AlignmentFlag.AlignCenter,
                             EMPTY_TEXT)
            painter.restore()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and not self.area.model.empty:
            self.dragging = True
            self.area.seek_to_view_x(e.position().x())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self.dragging:
            self.area.seek_to_view_x(e.position().x())
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self.dragging:
            self.dragging = False
            self.area.scrubEnded.emit(self.area.playhead_us)
        super().mouseReleaseEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.area.lanes_resized()

    def wheelEvent(self, e) -> None:
        d = e.angleDelta()
        if e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            if d.y():
                self.area.zoom_by(1 if d.y() > 0 else -1, anchor_view_x=e.position().x())
            e.accept()
            return
        step = d.x() if abs(d.x()) > abs(d.y()) else d.y()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - step)
        e.accept()


class TimelineArea(QWidget):
    """Ruler + lanes. `pps` is the zoom in pixels per second."""
    seekRequested = Signal(int)       # µs, after the playhead moved here
    scrubEnded = Signal(int)          # µs, the mouse released after a click or drag seek
    zoomChanged = Signal(float)       # pixels per second

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.model = model.build(None)
        self.assets = None              # media_assets.MediaAssets: thumbnails and waveforms
        self.media: dict = {}
        self.pps = scale.pps_for_slider(40)
        self.playhead_us = 0
        self._fitted_once = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.ruler = RulerWidget(self)
        self.view = TimelineView(self)
        lay.addWidget(self.ruler)
        lay.addWidget(self.view, 1)
        self.playhead = I.PlayheadLine(TRACKS_H)
        self.view.scene().addItem(self.playhead)
        self.clip_items: List[I.ClipItem] = []
        self.view.horizontalScrollBar().valueChanged.connect(lambda _v: self.ruler.update())
        self.setMinimumWidth(200)

    # ------------------------------------------------------------------ coordinates
    @property
    def empty(self) -> bool:
        return self.model.empty

    def scroll_x(self) -> int:
        return self.view.horizontalScrollBar().value()

    def view_x(self, us: int) -> float:
        return scale.x_for(us, self.pps) - self.scroll_x()

    def us_at(self, view_x: float) -> int:
        return scale.us_for(view_x + self.scroll_x(), self.pps)

    def lanes_width(self) -> int:
        return max(1, self.view.viewport().width())

    # ------------------------------------------------------------------ content
    def set_project(self, p: Optional[Project]) -> None:
        was_empty = self.model.empty
        self.model = model.build(p)
        self.media = {m.id: m for m in p.media} if p is not None else {}
        if self.model.empty:
            self._fitted_once = False
        elif was_empty or not self._fitted_once:
            self._fitted_once = True
            self.pps = scale.fit_pps(self.model.length_us, self.lanes_width())
            self.zoomChanged.emit(self.pps)
        self.playhead_us = min(self.playhead_us, max(0, self.model.length_us))
        self._rebuild()

    def _rebuild(self) -> None:
        scene = self.view.scene()
        for it in self.clip_items:
            scene.removeItem(it)
        self.clip_items = []
        m = self.model
        sy, sh = ROWS["sub"]
        vy, vh = ROWS["voice"]
        dy, dh = ROWS["video"]
        oy, oh = ROWS["orig_audio"]
        for s in m.sub:
            self._add(I.SubClipItem(sy, sh, s), s.start_us, s.end_us)
        for v in m.voice:
            self._add(I.VoiceClipItem(vy, vh, v), v.start_us, v.end_us)
            if v.tail_end_us is not None:
                self._add(I.OverflowTailItem(vy, vh, v), v.end_us, v.tail_end_us).setZValue(1)
        for i, c in enumerate(m.video):
            item = self._add(I.VideoClipItem(dy, dh, c, sprite=self._asset("sprite", c.media)), c.start_us, c.end_us)
            # touching video clips keep a 2 px gap between them, as in the design
            item.trim = (1 if i and m.video[i - 1].end_us == c.start_us else 0,
                         1 if i + 1 < len(m.video) and m.video[i + 1].start_us == c.end_us else 0)
        for i, (a, b) in enumerate(m.orig):
            pieces = [I.WavePiece(c.start_us, c.end_us, c.src_in_us, self._asset("peaks", c.media))
                      for c in m.video if a <= c.start_us and c.end_us <= b]
            self._add(I.OrigAudioItem(oy, oh, m.orig_label, show_label=(i == 0), pieces=pieces), a, b)
        self._relayout()

    def _asset(self, kind: str, media_id: str):
        if self.assets is None:
            return None
        return getattr(self.assets, kind)(self.media.get(media_id))

    def _add(self, item: I.ClipItem, a: int, b: int) -> I.ClipItem:
        item.span = (a, b)
        item.trim = (0, 0)
        self.view.scene().addItem(item)
        self.clip_items.append(item)
        return item

    def _relayout(self) -> None:
        span = self.model.length_us if not self.model.empty else scale.EMPTY_SPAN_US
        if self.model.empty:
            self.pps = scale.fit_pps(span, self.lanes_width())
        for it in self.clip_items:
            a, b = it.span
            left, right = it.trim
            it.place(scale.x_for(a, self.pps) + left, scale.x_for(b, self.pps) - right)
        content_w = scale.x_for(span, self.pps) + (0 if self.model.empty else scale.END_PAD_PX)
        self.view.scene().setSceneRect(QRectF(0, 0, max(content_w, self.lanes_width()), TRACKS_H))
        self.playhead.setVisible(not self.model.empty)
        self.playhead.setPos(int(scale.x_for(self.playhead_us, self.pps)), 0)
        self.ruler.update()
        self.view.viewport().update()

    # ------------------------------------------------------------------ zoom
    def set_zoom(self, pps: float, anchor_view_x: Optional[float] = None) -> None:
        """Zoom keeping the time under anchor_view_x (default: the playhead when visible,
        else the left edge) at the same place on screen."""
        pps = scale.clamp_pps(pps)
        if self.model.empty or abs(pps - self.pps) < 1e-9:
            return
        if anchor_view_x is None:
            px = self.view_x(self.playhead_us)
            anchor_view_x = px if 0 <= px <= self.lanes_width() else 0
        anchor_us = self.us_at(anchor_view_x)
        self.pps = pps
        self._relayout()
        self.view.horizontalScrollBar().setValue(int(round(scale.x_for(anchor_us, pps) - anchor_view_x)))
        self.ruler.update()
        self.zoomChanged.emit(self.pps)

    def zoom_by(self, notches: int, anchor_view_x: Optional[float] = None) -> None:
        """Zoom by wheel notches (a +/- key press is two); in then out returns exactly."""
        self.set_zoom(self.pps * scale.zoom_ratio(notches * scale.WHEEL_STEP), anchor_view_x)

    def fit(self) -> None:
        if self.model.empty:
            return
        self.set_zoom(scale.fit_pps(self.model.length_us, self.lanes_width()), 0)
        self.view.horizontalScrollBar().setValue(0)

    # ------------------------------------------------------------------ playhead
    def set_playhead(self, us: int, ensure_visible: bool = False) -> None:
        self.playhead_us = max(0, min(int(us), max(0, self.model.length_us)))
        self.playhead.setPos(int(scale.x_for(self.playhead_us, self.pps)), 0)
        if ensure_visible:
            x = self.view_x(self.playhead_us)
            w = self.lanes_width()
            if x < 0 or x > w - 1:
                bar = self.view.horizontalScrollBar()
                bar.setValue(int(scale.x_for(self.playhead_us, self.pps) - w * 0.25))
        self.ruler.update()

    @property
    def scrubbing(self) -> bool:
        """The mouse is down on the ruler or the lanes, moving the playhead."""
        return self.ruler.dragging or self.view.dragging

    def seek_to_view_x(self, view_x: float) -> None:
        if self.model.empty:
            return
        self.set_playhead(self.us_at(max(0.0, view_x)))
        self.seekRequested.emit(self.playhead_us)

    def lanes_resized(self) -> None:
        if self.model.empty:
            self._relayout()
        else:
            self.view.scene().setSceneRect(QRectF(0, 0, max(self.view.scene().sceneRect().width(),
                                                            self.lanes_width()), TRACKS_H))

    def items_on(self, track_id: str) -> List[I.ClipItem]:
        y, _h = ROWS[track_id]
        return sorted((it for it in self.clip_items if it.row_y == y), key=lambda it: it.x0)

