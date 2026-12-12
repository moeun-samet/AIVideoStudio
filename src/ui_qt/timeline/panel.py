"""Timeline area (plan 4.2): toolbar, header column, ruler and the four lanes. Before a video
is imported it shows the empty state (editor-01). The interactive view (QGraphicsView with
clips and a playhead) replaces the lane area in P1-7."""
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.core import timecode
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.timeline.headers import TRACK_ROWS, TrackHeaderColumn
from src.ui_qt.timeline.toolbar import TimelineToolbar

C = tokens.color

EMPTY_TEXT = "Timeline នឹងបង្ហាញនៅទីនេះ បន្ទាប់ពីនាំចូលវីដេអូ"
EMPTY_SPAN_US = 90_000_000      # the empty ruler shows 0:00-1:30 like the design
MAJOR_STEPS_S = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)
MIN_MAJOR_PX = 80


def tick_steps(span_us: int, width_px: float):
    """(major, minor) tick spacing in µs: the smallest step from MAJOR_STEPS_S whose major
    ticks are at least MIN_MAJOR_PX apart; minor ticks halve it (10 s / 5 s on the
    design's 90 s ruler)."""
    px_per_s = width_px / max(span_us / 1_000_000, 1e-9)
    for step in MAJOR_STEPS_S:
        if step * px_per_s >= MIN_MAJOR_PX:
            return step * 1_000_000, step * 500_000
    return MAJOR_STEPS_S[-1] * 1_000_000, MAJOR_STEPS_S[-1] * 500_000


def ruler_label(us: int) -> str:
    return timecode.format_whole(us)


class LaneArea(QWidget):
    """Ruler (28 px, bg.panel, major ticks 12 px with mono 12 labels, minor 6 px) over the
    four lanes separated by border.subtle; the empty-state message when there is no video."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.span_us = EMPTY_SPAN_US
        self.empty = True
        self.setMinimumWidth(200)

    def set_span(self, span_us: int, empty: bool) -> None:
        self.span_us = max(span_us, 1_000_000) if span_us else EMPTY_SPAN_US
        self.empty = empty
        self.update()

    def x_of(self, us: int) -> float:
        return (self.width() - 1) * us / self.span_us

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        ruler_h = tokens.LAYOUT["ruler.h"]
        p.fillRect(0, 0, self.width(), ruler_h, QColor(C("bg.panel")))
        p.fillRect(0, ruler_h - 1, self.width(), 1, QColor(C("border.default")))
        tick = QColor(C("border.strong"))
        p.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"]))
        major_us, minor_us = tick_steps(self.span_us, self.width() - 1)
        t = 0
        while t <= self.span_us:
            x = int(round(self.x_of(t)))
            major = t % major_us == 0
            h = 12 if major else 6
            p.fillRect(x, ruler_h - 1 - h, 1, h, tick)
            if major:
                p.setPen(QColor(C("text.secondary")))
                p.drawText(QRectF(x + 4, 0, 80, ruler_h - 2),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, ruler_label(t))
            t += minor_us
        y = ruler_h
        for i, (_tid, _name, h_token) in enumerate(TRACK_ROWS):
            y += tokens.LAYOUT[h_token]
            if i < len(TRACK_ROWS) - 1:
                p.fillRect(0, y - 1, self.width(), 1, QColor(C("border.subtle")))
        if self.empty:
            p.setPen(QColor(C("text.secondary")))
            p.setFont(fonts.ui_font(tokens.TYPE_SIZE["list"]))
            p.drawText(QRectF(0, ruler_h, self.width(), self.height() - ruler_h),
                       Qt.AlignmentFlag.AlignCenter, EMPTY_TEXT)
        p.end()


class TimelinePanel(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TimelinePanel")
        self.setStyleSheet(f"#TimelinePanel {{ background: {C('bg.timeline')}; border: none; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.toolbar = TimelineToolbar()
        lay.addWidget(self.toolbar)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.headers = TrackHeaderColumn()
        row.addWidget(self.headers)
        self.lanes = LaneArea()
        row.addWidget(self.lanes, 1)
        lay.addLayout(row, 1)

    def set_project_length(self, length_us: int) -> None:
        self.lanes.set_span(length_us, empty=length_us <= 0)
        self.toolbar.set_editing_enabled(length_us > 0)
