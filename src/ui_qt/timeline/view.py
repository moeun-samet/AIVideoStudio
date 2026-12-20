"""
The timeline lanes (plan 4.2, 4.3; T-Q5): a ruler over a QGraphicsView with one item per
clip and the playhead. A click or drag on the ruler or empty lanes moves the playhead
(`seekRequested`), the toolbar slider and Ctrl/⌘+wheel zoom, a plain wheel scrolls, and Fit
shows the whole timeline.

Dragging a video or voice clip moves it; dragging a video clip's edge trims it (P2-2).
Shift or Ctrl/⌘ + click adds or removes a clip from the selection, and a drag that starts on
empty lanes draws a marquee that selects the clips it touches (P2-5b); a plain click there
still moves the playhead. While
dragging, the clip snaps to the targets in `snapping` (Snap on, Alt not held) and the snap
guide and chip show where; a trim also shows the edge line. Esc cancels the drag. The edit is
one signal, sent on release, so it becomes one undo step.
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
from src.ui_qt.timeline import model, scale, snapping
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
HIDDEN_OPACITY = 0.3            # clips on a hidden track
MUTED_OPACITY = 0.55            # clips on a muted voice track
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
            self.paint_in_out(p, h)
            self.paint_markers(p, h)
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

    def in_out_span(self):
        """(x0, x1) of the In/Out band in ruler coordinates, or None."""
        a = self.area
        if a.in_us is None and a.out_us is None:
            return None
        a0 = a.in_us if a.in_us is not None else 0
        b0 = a.out_us if a.out_us is not None else a.model.length_us
        return a.view_x(a0), a.view_x(b0)

    def paint_in_out(self, p: QPainter, h: int) -> None:
        """accent at 15% over the ruler between In and Out (plan 4.3)."""
        span = self.in_out_span()
        if span is None:
            return
        col = qcolor("accent")
        col.setAlphaF(0.15)
        p.fillRect(QRectF(span[0], 0, max(1.0, span[1] - span[0]), h - 1), col)
        edge = qcolor("accent")
        for x, present in ((span[0], self.area.in_us is not None), (span[1], self.area.out_us is not None)):
            if present:
                p.fillRect(QRectF(int(x), 0, 1, h - 1), edge)

    def paint_markers(self, p: QPainter, h: int) -> None:
        """An 8 px accent triangle at the bottom of the ruler, pointing at the tracks."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qcolor("accent"))
        for t in self.area.markers:
            x = int(round(self.area.view_x(t))) + 0.5
            if -8 <= x <= self.width() + 8:
                p.drawPolygon(QPolygonF([QPointF(x - 4, h - 9), QPointF(x + 4, h - 9), QPointF(x, h - 1)]))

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
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setBackgroundBrush(qcolor("bg.timeline"))
        self.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.setMouseTracking(True)
        self.setAccessibleName("Timeline")
        self.dragging = False
        self._drag_mode = ""          # "scrub" | "move" | "trim_l" | "trim_r"
        self._drag_item: Optional[I.ClipItem] = None
        self._drag_start_x = 0.0
        self._drag_orig_x0 = 0.0
        self._drag_orig_x1 = 0.0
        self._moved_far = False
        self._drag_span = (0, 0)            # the dragged clip's (start, end) in µs at the press
        self._drag_us = 0                   # the new start (move) or edge (trim) in µs
        self._drag_targets: list = []
        self._collapse_to = None            # (kind, key) to keep alone if the press ends as a click
        self._marquee_origin = QPointF()
        self._marquee_base: list = []

    def _hit_clip(self, scene_pt: QPointF) -> Optional[I.ClipItem]:
        for it in reversed(self.area.clip_items):
            if isinstance(it, I.OverflowTailItem):
                continue
            if it.rect().contains(scene_pt):
                return it
        return None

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
        if self.area.model.empty:
            return super().mousePressEvent(e)
        scene_pt = self.mapToScene(e.position().toPoint())
        hit = self._hit_clip(scene_pt)
        if e.button() == Qt.MouseButton.RightButton:
            if hit is not None:
                self.area.select_clip(hit.kind, hit.clip_key)
            self.area.seek_to_view_x(e.position().x())
            self.area.contextActionRequested.emit(
                hit.kind if hit else "",
                hit.clip_key if hit else "",
                self.mapToGlobal(e.position().toPoint()),
            )
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start_x = scene_pt.x()
            self._moved_far = False
            self._collapse_to = None
            mods = e.modifiers()
            extend = bool(mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
                                  | Qt.KeyboardModifier.MetaModifier))
            if hit is not None and extend and hit.kind != "orig_audio":
                self.area.toggle_selected(hit.kind, hit.clip_key)
                e.accept()
                return
            if hit is not None:
                key = (hit.kind, hit.clip_key)
                if key in self.area.selection and len(self.area.selection) > 1:
                    self._collapse_to = key          # a click (no drag) keeps only this one
                else:
                    self.area.select_clip(hit.kind, hit.clip_key)
                r = hit.rect()
                edge_pad = 7.0
                mode = ""
                if hit.kind == "video" and r.width() > 24 and abs(scene_pt.x() - r.left()) <= edge_pad:
                    mode = "trim_l"
                elif hit.kind == "video" and r.width() > 24 and abs(scene_pt.x() - r.right()) <= edge_pad:
                    mode = "trim_r"
                elif hit.kind in ("video", "voice"):
                    mode = "move"
                if mode and self.area.track_locked(hit.kind):
                    mode = ""                        # a locked track selects but does not drag
                if mode:
                    self._begin_drag(mode, hit)
                    if mode == "move":
                        self.area.seek_to_view_x(e.position().x())
                    else:
                        self.setCursor(Qt.CursorShape.SizeHorCursor)
                    e.accept()
                    return
                if self._collapse_to is not None:
                    self.area.select_clip(*self._collapse_to)
                    self._collapse_to = None
            else:
                # empty lanes: the click seeks; a drag from here draws a marquee
                self._marquee_origin = scene_pt
                self._marquee_base = list(self.area.selection) if extend else []
                if not extend:
                    self.area.select_clip("", "")
                self._drag_mode = "marquee"
                self.dragging = True                 # a quick seek now, the exact one on release
                self.area.seek_to_view_x(e.position().x())
                e.accept()
                return
            self._drag_mode = "scrub"
            self.dragging = True
            self.area.seek_to_view_x(e.position().x())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        scene_pt = self.mapToScene(e.position().toPoint())
        if self._drag_mode == "marquee":
            o = self._marquee_origin
            if not self._moved_far and (abs(scene_pt.x() - o.x()) > 4 or abs(scene_pt.y() - o.y()) > 4):
                self._moved_far = True
            if self._moved_far:
                r = QRectF(o, scene_pt).normalized()
                self.area.marquee.set_rect(r)
                self.area.marquee.setVisible(True)
                self.area.set_selection(self._marquee_base + self.area.keys_in(r))
            return
        if self._drag_mode == "scrub" and self.dragging:
            self.area.seek_to_view_x(e.position().x())
            return
        if self._drag_mode in ("move", "trim_l", "trim_r") and self._drag_item is not None:
            dx = scene_pt.x() - self._drag_start_x
            if abs(dx) > 4.0:
                self._moved_far = True
            if self._moved_far:
                use_snap = self.area.snap_enabled and not (e.modifiers() & Qt.KeyboardModifier.AltModifier)
                self._drag_to(dx, use_snap)
            return
        # Hover cursor feedback for trim handles on video clips
        if not self.area.model.empty:
            hit = self._hit_clip(scene_pt)
            if hit is not None and hit.kind == "video" and hit.rect().width() > 24:
                r = hit.rect()
                if abs(scene_pt.x() - r.left()) <= 7.0 or abs(scene_pt.x() - r.right()) <= 7.0:
                    self.setCursor(Qt.CursorShape.SizeHorCursor)
                    return
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._drag_mode == "marquee":
            self._drag_mode = ""
            self.dragging = False
            self._moved_far = False
            self.area.marquee.setVisible(False)
            self.area.scrubEnded.emit(self.area.playhead_us)     # exact frame where the press seeked
            return super().mouseReleaseEvent(e)
        if self._drag_mode == "scrub" and self.dragging:
            self.dragging = False
            self._drag_mode = ""
            self.area.scrubEnded.emit(self.area.playhead_us)
            return super().mouseReleaseEvent(e)
        if self._drag_mode in ("move", "trim_l", "trim_r") and self._drag_item is not None:
            mode, item, moved = self._drag_mode, self._drag_item, self._moved_far
            self._end_drag()
            a, b = self._drag_span
            if moved and mode == "move" and self._drag_us != a:
                self.area.clipMoved.emit(item.kind, item.clip_key, self._drag_us)
            elif moved and mode == "trim_l" and self._drag_us != a:
                self.area.videoTrimmed.emit(item.clip_key, "in", self._drag_us - a)
            elif moved and mode == "trim_r" and self._drag_us != b:
                self.area.videoTrimmed.emit(item.clip_key, "out", self._drag_us - b)
            elif not moved:
                if self._collapse_to is not None:
                    self.area.select_clip(*self._collapse_to)
                self.area.scrubEnded.emit(self.area.playhead_us)
            else:
                self.area.relayout_items()          # dropped where it started: no edit
            return
        super().mouseReleaseEvent(e)

    # ------------------------------------------------------------------ drags (P2-2)
    def _begin_drag(self, mode: str, item: I.ClipItem) -> None:
        self._drag_mode, self._drag_item = mode, item
        self._drag_orig_x0, self._drag_orig_x1 = item.x0, item.x1
        self._drag_span = tuple(int(v) for v in item.span)
        self._drag_us = self._drag_span[0] if mode != "trim_r" else self._drag_span[1]
        self._moved_far = False
        a = self.area
        self._drag_targets = snapping.targets(a.model, a.playhead_us, a.markers, exclude=(item.kind, item.clip_key))

    def _drag_to(self, dx_px: float, use_snap: bool) -> None:
        """Place the dragged clip for a mouse offset of dx_px, snapping when asked."""
        a = self.area
        item, mode = self._drag_item, self._drag_mode
        start, end = self._drag_span
        d_us = scale.us_for(dx_px, a.pps) if dx_px >= 0 else -scale.us_for(-dx_px, a.pps)
        within = snapping.threshold_us(a.pps) if use_snap else -1
        min_len = max(scale.us_for(12, a.pps), 1)
        if mode == "move":
            res = snapping.snap_move(start + d_us, end - start, self._drag_targets, within)
            self._drag_us = res.value_us
            item.place(scale.x_for(res.value_us, a.pps), scale.x_for(res.value_us + end - start, a.pps))
            delta = res.value_us - start
            edge_x = None
        elif mode == "trim_l":
            cand = max(0, min(end - min_len, start + d_us))
            res = snapping.snap_edge(cand, self._drag_targets, within)
            if not (0 <= res.value_us <= end - min_len):
                res = snapping.SnapResult(cand, None)
            self._drag_us = res.value_us
            item.place(scale.x_for(res.value_us, a.pps), self._drag_orig_x1)
            delta, edge_x = res.value_us - start, scale.x_for(res.value_us, a.pps)
        else:
            cand = max(start + min_len, end + d_us)
            res = snapping.snap_edge(cand, self._drag_targets, within)
            if res.value_us < start + min_len:
                res = snapping.SnapResult(cand, None)
            self._drag_us = res.value_us
            item.place(self._drag_orig_x0, scale.x_for(res.value_us, a.pps))
            delta, edge_x = res.value_us - end, scale.x_for(res.value_us, a.pps)
        item.update()
        a.show_snap(res.target.us if res.target else None, delta, edge_x)

    def _end_drag(self) -> None:
        self._drag_mode = ""
        self._drag_item = None
        self._moved_far = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.area.show_snap(None, 0, None)

    def cancel_drag(self) -> bool:
        """Esc: put the clip back and make no edit."""
        if self._drag_item is None:
            return False
        self._end_drag()
        self.area.relayout_items()
        return True

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            if not self.cancel_drag() and self.area.selected_kind:
                self.area.select_clip("", "")         # Esc again: nothing selected
            e.accept()
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not self.area.model.empty:
            self.area.deleteSelectedRequested.emit()
            e.accept()
            return
        super().keyPressEvent(e)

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
    seekRequested = Signal(int)                # µs, after the playhead moved here
    scrubEnded = Signal(int)                   # µs, the mouse released after a click or drag seek
    zoomChanged = Signal(float)                # pixels per second
    selectionChanged = Signal(str, str)        # (kind, clip_or_seg_id)
    clipMoved = Signal(str, str, int)          # (kind, clip_id, new_start_us)
    videoTrimmed = Signal(str, str, int)       # (clip_id, "in"|"out", delta_us)
    deleteSelectedRequested = Signal()
    contextActionRequested = Signal(str, str, object)  # (kind, clip_id, global_QPoint)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.model = model.build(None)
        self.assets = None              # media_assets.MediaAssets: thumbnails and waveforms
        self.media: dict = {}
        self.takes: dict = {}
        self.project: Optional[Project] = None
        self.voice_progress: dict = {}  # {segment id: 0..1} while its voice is being made
        self.markers: List[int] = []     # marker times (µs), snap targets
        self.marker_items: List[I.MarkerLineItem] = []
        self.in_us: Optional[int] = None
        self.out_us: Optional[int] = None
        self.snap_enabled = True
        self._orig_muted = False
        self.track_flags: dict = {}            # track id -> (locked, muted, hidden)
        self.selected_kind = ""
        self.selected_id = ""
        self.selection: list = []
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
        self.snap_guide = I.SnapGuideItem(TRACKS_H)
        self.snap_chip = I.SnapChipItem()
        self.trim_edge = I.TrimEdgeItem(TRACKS_H)
        self.marquee = I.MarqueeItem()
        self.narrow = I.NarrowClipsItem()          # level of detail for clips a few px wide
        for it in (self.snap_guide, self.snap_chip, self.trim_edge, self.marquee, self.narrow):
            self.view.scene().addItem(it)
        self.clip_items: List[I.ClipItem] = []
        self.view.horizontalScrollBar().valueChanged.connect(lambda _v: self.ruler.update())
        self.setMinimumWidth(200)

    # ------------------------------------------------------------------ selection
    # `selection` lists (kind, key) in the order chosen; the last one is the primary, also
    # kept as selected_kind / selected_id. selectionChanged carries the primary.
    def select_clip(self, kind: str, clip_key: str) -> None:
        self.set_selection([(kind, clip_key)] if kind else [])

    def set_selection(self, keys) -> None:
        out = []
        for k in keys:
            k = (str(k[0]), str(k[1]))
            if k[0] and k not in out:
                out.append(k)
        self.selection = out
        self.selected_kind, self.selected_id = out[-1] if out else ("", "")
        chosen = set(out)
        for it in self.clip_items:
            flag = (it.kind, it.clip_key) in chosen
            if flag != it.selected_flag:
                it.selected_flag = flag
                it.update()
        self._update_narrow()
        self.selectionChanged.emit(self.selected_kind, self.selected_id)

    def toggle_selected(self, kind: str, clip_key: str) -> None:
        key = (kind, clip_key)
        if key in self.selection:
            self.set_selection([k for k in self.selection if k != key])
        else:
            self.set_selection(self.selection + [key])

    def keys_in(self, scene_rect: QRectF):
        """(kind, key) of the clips a marquee touches (the original-audio lane is not a clip)."""
        out = []
        for it in self.clip_items:
            if isinstance(it, (I.OverflowTailItem, I.OrigAudioItem)) or not it.kind:
                continue
            if it.rect().intersects(scene_rect):
                out.append((it.kind, it.clip_key))
        return out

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
        self.project = p
        self.model = model.build(p, self.voice_progress)
        self.media = {m.id: m for m in p.media} if p is not None else {}
        self.takes = dict(p.takes) if p is not None else {}
        self.markers = sorted(m.t_us for m in p.timeline.markers) if p is not None else []
        self.in_us = p.timeline.in_us if p is not None else None
        self.out_us = p.timeline.out_us if p is not None else None
        self._orig_muted = bool(p.timeline.track("orig_audio").muted) if p is not None else False
        self.track_flags = ({t.id: (t.locked, t.muted, t.hidden) for t in p.timeline.tracks}
                            if p is not None else {})
        if self.model.empty:
            self._fitted_once = False
        elif was_empty or not self._fitted_once:
            self._fitted_once = True
            self.pps = scale.fit_pps(self.model.length_us, self.lanes_width())
            self.zoomChanged.emit(self.pps)
        self.playhead_us = min(self.playhead_us, max(0, self.model.length_us))
        self._rebuild()

    def set_voice_progress(self, progress: Optional[dict]) -> None:
        """Segments whose voice is being made, {segment id: 0..1} (the job queue, Phase 3)."""
        self.voice_progress = dict(progress or {})
        if self.project is not None:
            self.model = model.build(self.project, self.voice_progress)
            self._rebuild()

    def _rebuild(self) -> None:
        scene = self.view.scene()
        for it in self.clip_items + self.marker_items:
            scene.removeItem(it)
        self.clip_items = []
        self.marker_items = []
        if not self.model.empty:
            for t in self.markers:
                line = I.MarkerLineItem(TRACKS_H)
                line.t_us = t
                scene.addItem(line)
                self.marker_items.append(line)
        m = self.model
        # forget selected clips that no longer exist (deleted, undone); no signal: the editor
        # re-reads the selection after every change
        present = ({("sub", x.segment) for x in m.sub} | {("voice", x.clip_id) for x in m.voice}
                   | {("video", x.clip_id) for x in m.video} | ({("orig_audio", "orig_audio")} if m.orig else set()))
        self.selection = [k for k in self.selection if k in present]
        self.selected_kind, self.selected_id = self.selection[-1] if self.selection else ("", "")
        chosen = set(self.selection)
        sy, sh = ROWS["sub"]
        vy, vh = ROWS["voice"]
        dy, dh = ROWS["video"]
        oy, oh = ROWS["orig_audio"]
        for s in m.sub:
            it = self._add(I.SubClipItem(sy, sh, s), s.start_us, s.end_us)
            it.kind, it.clip_key = "sub", s.segment
            it.selected_flag = ("sub", s.segment) in chosen
        for v in m.voice:
            peaks = self.assets.take_peaks(v.take, self.takes.get(v.take)) if self.assets is not None else None
            it = self._add(I.VoiceClipItem(vy, vh, v, peaks=peaks), v.start_us, v.end_us)
            it.kind, it.clip_key = "voice", v.clip_id
            it.selected_flag = ("voice", v.clip_id) in chosen
            if v.tail_end_us is not None:
                self._add(I.OverflowTailItem(vy, vh, v), v.end_us, v.tail_end_us).setZValue(1)
        for i, c in enumerate(m.video):
            item = self._add(I.VideoClipItem(dy, dh, c, sprite=self._asset("sprite", c.media)), c.start_us, c.end_us)
            item.kind, item.clip_key = "video", c.clip_id
            item.selected_flag = ("video", c.clip_id) in chosen
            # touching video clips keep a 2 px gap between them, as in the design
            item.trim = (1 if i and m.video[i - 1].end_us == c.start_us else 0,
                         1 if i + 1 < len(m.video) and m.video[i + 1].start_us == c.end_us else 0)
        for i, (a, b) in enumerate(m.orig):
            pieces = [I.WavePiece(c.start_us, c.end_us, c.src_in_us, self._asset("peaks", c.media))
                      for c in m.video if a <= c.start_us and c.end_us <= b]
            oi = self._add(
                I.OrigAudioItem(oy, oh, m.orig_label, show_label=(i == 0), pieces=pieces, muted=self._orig_muted),
                a, b,
            )
            oi.selected_flag = ("orig_audio", "orig_audio") in chosen
        for it in self.clip_items:
            track = "voice" if isinstance(it, I.OverflowTailItem) else it.kind
            it.setOpacity(self.track_opacity(track))
        self._relayout()

    def track_opacity(self, track_id: str) -> float:
        """Clips on a hidden track draw faint, on a muted voice track dimmed (the
        original-audio lane has its own muted look)."""
        _locked, muted, hidden = self.track_flags.get(track_id, (False, False, False))
        if hidden:
            return HIDDEN_OPACITY
        if muted and track_id == "voice":
            return MUTED_OPACITY
        return 1.0

    def track_locked(self, track_id: str) -> bool:
        return bool(self.track_flags.get(track_id, (False, False, False))[0])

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
        for line in self.marker_items:
            line.setPos(int(round(scale.x_for(line.t_us, self.pps))), 0)
        self._update_narrow()
        content_w = scale.x_for(span, self.pps) + (0 if self.model.empty else scale.END_PAD_PX)
        self.view.scene().setSceneRect(QRectF(0, 0, max(content_w, self.lanes_width()), TRACKS_H))
        self.playhead.setVisible(not self.model.empty)
        self.playhead.setPos(int(scale.x_for(self.playhead_us, self.pps)), 0)
        self.ruler.update()
        self.view.viewport().update()

    def _update_narrow(self) -> None:
        """Hide clips too narrow for detail and draw them batched (B4); a selected clip
        always draws itself, with its border and handles."""
        narrow = []
        for it in self.clip_items:
            small = it.rect().width() < I.SOLID_W and not it.selected_flag
            if it.isVisible() == small:
                it.setVisible(not small)
            if small:
                narrow.append(it)
        self.narrow.set_clips(narrow)

    def relayout_items(self) -> None:
        """Put every clip back where the model says (after a cancelled or no-op drag)."""
        self._relayout()

    def show_snap(self, target_us: Optional[int], delta_us: int, trim_x: Optional[float]) -> None:
        """The snap guide and chip at target_us (hidden when None) and the trim edge line at
        scene x trim_x (hidden when None)."""
        if target_us is None:
            self.snap_guide.setVisible(False)
            self.snap_chip.setVisible(False)
        else:
            x = int(round(scale.x_for(target_us, self.pps)))
            self.snap_guide.setPos(x, 0)
            self.snap_chip.set_text(snapping.chip_text(target_us), snapping.delta_text(delta_us))
            self.snap_chip.setPos(x, 0)
            self.snap_guide.setVisible(True)
            self.snap_chip.setVisible(True)
        self.trim_edge.setVisible(trim_x is not None)
        if trim_x is not None:
            self.trim_edge.setPos(int(round(trim_x)), 0)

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

