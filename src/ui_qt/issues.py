"""
Issues (plan 4.3, "items without a screen"; P3-4): the segments whose voice failed (error) or
runs past its slot at the highest tempo (overflow, Fit to slot). The Segments tile
"បញ្ហា (Error/Overflow)" and the timeline toolbar's issues button open `IssuesPopover`, a list
of those segments; clicking a row selects its clip (`segmentChosen`).
"""
from dataclasses import dataclass
from typing import List, Optional, Sequence

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QFrame, QPushButton, QScrollArea, QVBoxLayout, QWidget

from src.core import segment_status as ss
from src.core import timecode
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.theme import fonts, tokens

C = tokens.color
OVERFLOW = "overflow"
TITLE = "បញ្ហា (Issues)"
EMPTY_TEXT = "គ្មានបញ្ហាទេ។"
OVERFLOW_TEXT = "លើសពេល"
ERROR_TEXT = "បរាជ័យ"
POPOVER_W = 320
ROW_H = 64
MAX_ROWS_SHOWN = 8


@dataclass(frozen=True)
class Issue:
    segment_id: str
    number: int
    start_us: int
    kind: str            # "error" | "overflow"
    detail: str          # "+3.2s" or the error message
    text: str


def overflow_us(view) -> int:
    if view.tail_end_us is None:
        return 0
    return max(0, view.tail_end_us - view.end_us)


def issues_for(p: Project, voices: Sequence) -> List[Issue]:
    """Error and overflow segments in script order (`voices`: the timeline model's views)."""
    views = {v.segment: v for v in voices}
    out = []
    for i, seg in enumerate(p.segments, 1):
        v = views.get(seg.id)
        status = v.status if v is not None else ss.base_status(p, seg.id)
        start = v.start_us if v is not None else 0
        if status == ss.ERROR:
            out.append(Issue(seg.id, i, start, ss.ERROR, str(seg.last_error or ""), seg.text))
        elif status == OVERFLOW:
            out.append(Issue(seg.id, i, start, OVERFLOW, f"+{overflow_us(v) / 1_000_000:.1f}s", seg.text))
    return out


def issues_button_text(n: int) -> str:
    return f"{n} បញ្ហា"


def row_meta(issue: Issue) -> str:
    kind = OVERFLOW_TEXT if issue.kind == OVERFLOW else ERROR_TEXT
    detail = issue.detail if issue.kind == OVERFLOW else ""
    parts = [f"#{issue.number}", timecode.format_whole(issue.start_us), kind]
    if detail:
        parts.append(detail)
    return " · ".join(parts)


class IssueRow(QFrame):
    """A clickable row (a frame: the app's button style caps button heights)."""
    clicked = Signal()

    def __init__(self, issue: Issue, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.issue = issue
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setObjectName("IssueRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(ROW_H)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 4)
        lay.setSpacing(0)
        self.meta = W.label(row_meta(issue), tokens.TYPE_SIZE["meta"], 600, "status.error.fg")
        self.meta.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.body = W.elided_label(issue.text or "(ទទេ)", tokens.TYPE_SIZE["body"], 400, "text.primary")
        self.body.setFont(fonts.km_font(tokens.TYPE_SIZE["body"]))
        self.body.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.body.setFixedHeight(round(tokens.TYPE_SIZE["body"] * tokens.LEADING_KM) + 6)
        self.body.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if issue.kind == ss.ERROR and issue.detail:
            self.setToolTip(issue.detail)
        lay.addWidget(self.meta)
        lay.addWidget(self.body)
        self.setStyleSheet(
            f"#IssueRow {{ background: transparent; border: none; border-bottom: 1px solid {C('border.subtle')};"
            f" border-radius: 0; }}"
            f"#IssueRow:hover {{ background: {C('bg.hover')}; }}")


    def click(self) -> None:
        self.clicked.emit()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)


class IssuesPopover(QFrame):
    """A popup list of the issues; a row click emits `segmentChosen` and closes it."""
    segmentChosen = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("IssuesPopover")
        self.setFixedWidth(POPOVER_W)
        self.issues: List[Issue] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        head.setObjectName("IssuesHead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(12, 10, 12, 10)
        self.title = W.label(TITLE, tokens.TYPE_SIZE["list"], 600)
        hl.addWidget(self.title)
        lay.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list = QWidget()
        self.list_lay = QVBoxLayout(self.list)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(0)
        self.scroll.setWidget(self.list)
        lay.addWidget(self.scroll)
        self.empty = W.label(EMPTY_TEXT, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.empty.setContentsMargins(12, 10, 12, 12)
        lay.addWidget(self.empty)
        self.rows: List[IssueRow] = []
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(
            f"#IssuesPopover {{ background: {C('bg.surface')}; border: 1px solid {C('border.strong')};"
            f" border-radius: {tokens.RADIUS['card']}px; }}"
            f"#IssuesHead {{ border-bottom: 1px solid {C('border.default')}; }}"
            f"QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}")

    def set_issues(self, issues: Sequence[Issue]) -> None:
        self.issues = list(issues)
        for r in self.rows:
            r.setParent(None)
            r.deleteLater()
        self.rows = []
        for issue in self.issues:
            row = IssueRow(issue)
            row.clicked.connect(lambda _=False, sid=issue.segment_id: self._choose(sid))
            self.list_lay.addWidget(row)
            self.rows.append(row)
        self.title.setText(f"{TITLE} · {len(self.issues)}" if self.issues else TITLE)
        self.scroll.setVisible(bool(self.issues))
        self.empty.setVisible(not self.issues)
        self.scroll.setFixedHeight(min(len(self.issues), MAX_ROWS_SHOWN) * ROW_H + 2)
        self.adjustSize()

    def _choose(self, segment_id: str) -> None:
        self.hide()
        self.segmentChosen.emit(segment_id)

    def open_at(self, anchor: QWidget, above: bool = True) -> None:
        """Right-aligned to `anchor`, above it (the toolbar sits low in the window) unless
        there is no room."""
        self.adjustSize()
        g = anchor.mapToGlobal(QPoint(anchor.width(), 0))
        x = g.x() - self.width()
        y = g.y() - self.height() - 6 if above else g.y() + anchor.height() + 6
        if y < 0:
            y = g.y() + anchor.height() + 6
        self.move(max(0, x), y)
        self.show()
        self.raise_()


class IssuesButton(QPushButton):
    """Timeline toolbar: "2 បញ្ហា" in the error colours; hidden when there are none."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("", parent)
        self.setObjectName("IssuesButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(28)
        self.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
        self.setToolTip(TITLE)
        self.retheme()
        self.hide()

    def retheme(self) -> None:
        self.setStyleSheet(
            f"#IssuesButton {{ min-height: 28px; max-height: 28px; padding: 0 10px; border-radius:"
            f" {tokens.RADIUS['control']}px; border: 1px solid {C('status.error.border')};"
            f" background: {C('status.error.bg')}; color: {C('status.error.fg')}; }}"
            f"#IssuesButton:hover {{ border-color: {C('danger.hover.border')}; }}")

    def set_count(self, n: int) -> None:
        self.setText(issues_button_text(n))
        self.setVisible(n > 0)

