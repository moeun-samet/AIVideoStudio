"""
Script panel (rail tab "script", plan 4.3 "Script row", design editor-03; P3-2).

One row per segment: `#n`, its start time (mono 12, secondary) and its status pill on the
meta line, then the Khmer text (14 px, line height 1.75, two lines at most). The selected
row has the `accent.row` background and a 3 px accent left border. Selecting a row selects
the segment on the timeline and moves the playhead to its start; the timeline's selection
comes back through `select_segment` without echo. Enter starts editing the text in the
Segment inspector.

Script search (D12): the search icon in the header opens a field (240 wide) with a "3/12"
counter. Typing filters the rows (case-insensitive, over the text and the segment's note)
and highlights the matches; Enter / Shift+Enter jump to the next / previous match, selecting
it and seeking. Esc clears and closes. Ctrl/Cmd+F opens it (the editor's shortcut). Search
never edits the project.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QTextCharFormat, QTextLayout, QTextOption
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from src.core import segment_status as ss
from src.core import timecode, timeline
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor

C = tokens.color

ROW_PAD_X, ROW_PAD_Y = 16, 8
META_H = 20
META_GAP = 2
TEXT_PX = tokens.TYPE_SIZE["list"]
LINE_H = TEXT_PX * tokens.LEADING_KM
MAX_LINES = 2
SEARCH_W = 240
SEARCH_PLACEHOLDER = "ស្វែងរក (Search)"
# row context menu (P3-6)
MENU_INSERT_ABOVE = "បន្ថែមឃ្លាខាងលើ (Insert above)"
MENU_INSERT_BELOW = "បន្ថែមឃ្លាខាងក្រោម (Insert below)"
MENU_SPLIT = "បំបែកឃ្លាត្រង់ Playhead (Split at playhead)"
MENU_MERGE = "ភ្ជាប់ជាមួយឃ្លាបន្ទាប់ (Merge with next)"
MENU_DELETE = "លុបឃ្លា (Delete)"
MENU_UNLINK_TIMING = "ផ្តាច់ពេលអក្សររត់ពីសំឡេង (Unlink subtitle timing)"
MENU_LINK_TIMING = "ភ្ជាប់ពេលអក្សររត់នឹងសំឡេងវិញ (Link subtitle timing)"
MENU_UNLINK_TEXT = "ផ្តាច់អក្សររត់ពីស្គ្រីប (Unlink subtitle text)"
MENU_LINK_TEXT = "ភ្ជាប់អក្សររត់នឹងស្គ្រីបវិញ (Link subtitle text)"
EMPTY_TEXT = "មិនទាន់មានស្គ្រីបទេ។ បង្កើតស្គ្រីបនៅផ្ទាំង AI ឬចុច «បន្ថែមឃ្លា»។"
ADD_TEXT = "+ បន្ថែមឃ្លា (Add)"
DELETE_TEXT = "លុប"
GENERATING = "generating"
OVERFLOW = "overflow"

PILL_TEXT = {
    ss.READY: "រួចរាល់",
    ss.STALE: "ត្រូវផលិតឡើងវិញ",
    ss.DRAFT: "ព្រាង",
    ss.ERROR: "បរាជ័យ",
    OVERFLOW: "លើសពេល",
    GENERATING: "កំពុងផលិត",
}

ROW_ROLE = Qt.ItemDataRole.UserRole + 1


@dataclass(frozen=True)
class Row:
    segment_id: str
    number: int
    start_us: int
    status: str
    text: str
    note: str = ""
    progress: Optional[float] = None
    sub_linked: bool = True             # the subtitle follows the voice's timing (P4-4)
    sub_own_text: bool = False          # the subtitle has its own text
    has_sub: bool = True


def pill_text(status: str, progress: Optional[float] = None) -> str:
    if status == GENERATING and progress is not None:
        return f"{PILL_TEXT[GENERATING]} {round(max(0.0, min(1.0, progress)) * 100)}%"
    return PILL_TEXT.get(status, PILL_TEXT[ss.DRAFT])


def pill_colors(status: str) -> Tuple[str, str, str]:
    """(fg, bg, border) of a status pill; overflow is a ready pill with the error border and
    text (as drawn in editor-03)."""
    if status == OVERFLOW:
        return C("status.error.fg"), C("status.ready.bg"), C("status.overflow.border")
    key = status if status in tokens.STATUS and "bg" in tokens.STATUS[status] else ss.DRAFT
    return C(f"status.{key}.fg"), C(f"status.{key}.bg"), C(f"status.{key}.border")


def rows_for(p: Project, voices: Optional[Sequence] = None) -> List[Row]:
    """The rows of a project. `voices` (the timeline model's voice views) adds the statuses
    only the layout and the job queue know: overflow and generating."""
    view_by_seg = {v.segment: v for v in (voices or ())}
    clip_by_seg = {c.segment: c for c in p.timeline.voice.clips}
    sub_by_seg = {c.segment: c for c in p.timeline.sub.clips}
    out = []
    for i, seg in enumerate(p.segments, 1):
        v = view_by_seg.get(seg.id)
        if v is not None:
            status, start, progress = v.status, v.start_us, v.progress
        else:
            status, progress = ss.base_status(p, seg.id), None
            c = clip_by_seg.get(seg.id) or sub_by_seg.get(seg.id)
            start = c.start_us if c is not None else 0
        sub = sub_by_seg.get(seg.id)
        out.append(Row(seg.id, i, int(start), status, seg.text or "", str(seg.extra.get("note") or ""),
                       progress, sub_linked=bool(sub.linked) if sub else True,
                       sub_own_text=bool(sub is not None and sub.text_override is not None), has_sub=sub is not None))
    return out


def find_all(text: str, query: str) -> List[Tuple[int, int]]:
    """(start, length) of each case-insensitive occurrence of query in text."""
    if not query:
        return []
    hay, needle = text.casefold(), query.casefold()
    if len(hay) != len(text):           # casefold changed lengths: match as typed
        hay, needle = text, query
    out, i = [], hay.find(needle)
    while i >= 0 and needle:
        out.append((i, len(needle)))
        i = hay.find(needle, i + len(needle))
    return out


def row_matches(row: Row, query: str) -> bool:
    q = query.strip()
    return not q or bool(find_all(row.text, q) or find_all(row.note, q))


def total_text(p: Project) -> str:
    length = timeline.timeline_length(p)
    count = f"{len(p.segments)} ឃ្លា"
    return f"{count} · {timecode.format_whole(length)}" if length > 0 else count


class SegmentDelegate(QStyledItemDelegate):
    """Paints a script row (plan 4.3): padding 8 16, bottom border `border.subtle`."""

    def __init__(self, panel: "ScriptPanel"):
        super().__init__(panel)
        self.panel = panel
        self.text_font = fonts.km_font(TEXT_PX)
        self.mono = fonts.mono_font(tokens.TYPE_SIZE["meta"])
        self.pill_font = fonts.ui_font(tokens.TYPE_SIZE["meta"])
        self._lines: Dict[Tuple[str, int], int] = {}

    # layout -------------------------------------------------------------------
    def _layout(self, text: str, width: float, highlights=()) -> QTextLayout:
        layout = QTextLayout(text or " ", self.text_font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(opt)
        if highlights:
            ranges = []
            for start, length in highlights:
                r = QTextLayout.FormatRange()
                r.start, r.length = start, length
                f = QTextCharFormat()
                f.setBackground(qcolor("accent.soft.bg"))
                f.setForeground(qcolor("accent.soft.fg"))
                r.format = f
                ranges.append(r)
            layout.setFormats(ranges)
        layout.beginLayout()
        y = 0.0
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            line.setPosition(QPointF(0, y + (LINE_H - line.height()) / 2))
            y += LINE_H
        layout.endLayout()
        return layout

    def line_count(self, text: str, width: int) -> int:
        key = (text, width)
        n = self._lines.get(key)
        if n is None:
            if len(self._lines) > 4000:
                self._lines.clear()
            n = max(1, min(MAX_LINES, self._layout(text, width).lineCount()))
            self._lines[key] = n
        return n

    def text_width(self, option_width: int) -> int:
        return max(40, option_width - 2 * ROW_PAD_X)

    def sizeHint(self, option, index) -> QSize:
        row: Row = index.data(ROW_ROLE)
        width = self.panel.list_widget.viewport().width() or option.rect.width()
        n = self.line_count(row.text if row else "", self.text_width(width))
        return QSize(width, int(ROW_PAD_Y * 2 + META_H + META_GAP + n * LINE_H + 1))

    # paint --------------------------------------------------------------------
    def paint(self, painter: QPainter, option, index) -> None:
        row: Row = index.data(ROW_ROLE)
        if row is None:
            return
        r = QRectF(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if selected:
            painter.fillRect(r, qcolor("accent.row"))
            painter.fillRect(QRectF(r.left(), r.top(), 3, r.height()), qcolor("accent"))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(r, qcolor("bg.hover"))
        painter.fillRect(QRectF(r.left(), r.bottom() - 0.0, r.width(), 1), qcolor("border.subtle"))

        x0 = r.left() + ROW_PAD_X
        y0 = r.top() + ROW_PAD_Y
        # meta line: #n, start, pill at the right
        painter.setFont(self.mono)
        painter.setPen(qcolor("text.secondary"))
        fm = QFontMetricsF(self.mono)
        num = f"#{row.number}"
        painter.drawText(QRectF(x0, y0, 60, META_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, num)
        start_x = x0 + fm.horizontalAdvance(num) + 8
        painter.drawText(QRectF(start_x, y0, 80, META_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         timecode.format_whole(row.start_us))
        self._paint_pill(painter, row, r.right() - ROW_PAD_X, y0)

        # text, up to two lines, matches highlighted
        width = self.text_width(int(r.width()))
        highlights = find_all(row.text, self.panel.query) if self.panel.query else ()
        layout = self._layout(row.text or "(ទទេ)", width, highlights)
        painter.setPen(qcolor("text.primary" if row.text else "text.tertiary"))
        top = QPointF(x0, y0 + META_H + META_GAP)
        painter.setClipRect(QRectF(x0, top.y(), width, MAX_LINES * LINE_H))
        for i in range(min(MAX_LINES, layout.lineCount())):
            layout.lineAt(i).draw(painter, top)
        painter.restore()

    def _paint_pill(self, painter: QPainter, row: Row, right: float, top: float) -> None:
        text = pill_text(row.status, row.progress)
        fg, bg, border = pill_colors(row.status)
        fm = QFontMetricsF(self.pill_font)
        w = fm.horizontalAdvance(text) + 16
        rect = QRectF(right - w, top + 0.5, w, META_H - 1)
        painter.setPen(QPen(QColor(border), 1))
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        if row.status == GENERATING and row.progress is not None:
            fill = QRectF(rect.left(), rect.top(), rect.width() * max(0.0, min(1.0, row.progress)), rect.height())
            painter.save()
            painter.setClipRect(fill)
            painter.setBrush(qcolor("status.generating.fill"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
            painter.restore()
        painter.setFont(self.pill_font)
        painter.setPen(QColor(fg))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class ScriptList(QListWidget):
    """Enter on a row starts editing it (the Segment inspector's text)."""
    editRequested = Signal()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentItem() is not None:
            self.editRequested.emit()
            e.accept()
            return
        super().keyPressEvent(e)


class ScriptPanel(Panel):
    segmentSelected = Signal(str, int)        # (segment_id, start_us), user choice only
    editRequested = Signal(str)               # Enter on a row: edit its text
    addSegmentRequested = Signal()
    deleteSegmentRequested = Signal(str)      # segment_id
    insertRequested = Signal(str, bool)       # segment_id, below (else above)
    splitRequested = Signal(str)              # segment_id: split at the playhead
    mergeRequested = Signal(str)              # segment_id: merge with the next one
    subtitleLinkRequested = Signal(str, str, bool)   # segment_id, "timing" | "text", linked (P4-4)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("ស្គ្រីប (Script)", "0 ឃ្លា", parent)
        self._syncing = False
        self._selected_id: Optional[str] = None
        self.rows: List[Row] = []
        self.query = ""
        self.match_ids: List[str] = []
        self.match_pos = -1

        # header: search icon, which opens the field and its counter
        hl = self.header.layout_
        self.search_btn = W.icon_button("search", "ស្វែងរក (Search) Ctrl/⌘+F", size=28, icon_px=15)
        self.search_btn.clicked.connect(self.open_search)
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("ScriptSearch")
        self.search_edit.setPlaceholderText(SEARCH_PLACEHOLDER)
        self.search_edit.setFixedHeight(30)
        self.search_edit.setMinimumWidth(160)
        self.search_edit.setMaximumWidth(SEARCH_W)
        self.search_edit.textChanged.connect(self._on_query)
        self.search_edit.installEventFilter(self)
        self.search_edit.hide()
        self.counter = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary", mono=True)
        self.counter.hide()
        self.close_btn = W.icon_button("close", "បិទការស្វែងរក (Esc)", size=24, icon_px=13)
        self.close_btn.clicked.connect(self.close_search)
        self.close_btn.hide()
        hl.insertWidget(0, self.search_edit, 1)
        hl.addWidget(self.counter)
        hl.addWidget(self.close_btn)
        hl.addWidget(self.search_btn)

        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.list_widget = ScriptList()
        self.list_widget.setObjectName("ScriptList")
        self.list_widget.setMouseTracking(True)
        self.list_widget.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.delegate = SegmentDelegate(self)
        self.list_widget.setItemDelegate(self.delegate)
        self.list_widget.currentItemChanged.connect(self._on_item_changed)
        self.list_widget.editRequested.connect(lambda: self._selected_id and self.editRequested.emit(self._selected_id))
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self._on_context_menu)
        lay.addWidget(self.list_widget, 1)

        self.empty = W.label(EMPTY_TEXT, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(16, 16, 16, 16)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.empty, 1)

        footer = QWidget()
        footer.setObjectName("ScriptFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(12, 8, 12, 8)
        fl.setSpacing(6)
        self.add_btn = W.ghost_button(ADD_TEXT, height=30)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self.addSegmentRequested)
        fl.addWidget(self.add_btn, 1)
        self.del_btn = W.secondary_button(DELETE_TEXT, height=30)
        self.del_btn.setProperty("variant", "danger")
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setEnabled(False)
        self.del_btn.clicked.connect(self._on_delete)
        fl.addWidget(self.del_btn)
        self.footer = footer
        lay.addWidget(footer)
        self.retheme()

    def retheme(self) -> None:
        self.list_widget.setStyleSheet(
            f"#ScriptList {{ background: transparent; border: none; outline: none; }}"
            f"#ScriptList::item {{ border: none; padding: 0; }}")
        self.footer.setStyleSheet(f"#ScriptFooter {{ border-top: 1px solid {C('border.default')}; }}")
        self.list_widget.viewport().update()

    # model -> rows ------------------------------------------------------------
    def update_project(self, p: Project, voices: Optional[Sequence] = None) -> None:
        self.header.set_meta(total_text(p))
        rows = rows_for(p, voices)
        self._syncing = True
        try:
            if [r.segment_id for r in rows] == [r.segment_id for r in self.rows]:
                for i, row in enumerate(rows):            # same segments: update in place
                    if row != self.rows[i]:
                        self.list_widget.item(i).setData(ROW_ROLE, row)
            else:
                self.list_widget.clear()
                for row in rows:
                    item = QListWidgetItem()
                    item.setData(Qt.ItemDataRole.UserRole, row.segment_id)
                    item.setData(ROW_ROLE, row)
                    self.list_widget.addItem(item)
            self.rows = rows
            ids = {r.segment_id for r in rows}
            if self._selected_id not in ids:
                self._selected_id = None
            self._select_row(self._selected_id)
        finally:
            self._syncing = False
        has = bool(rows)
        self.list_widget.setVisible(has)
        self.empty.setVisible(not has)
        self._apply_filter(keep_position=True)

    def update_statuses(self, p: Project, voices: Sequence) -> None:
        """Pills only (job progress); the rows themselves did not change."""
        if [s.id for s in p.segments] != [r.segment_id for r in self.rows]:
            self.update_project(p, voices)
            return
        rows = rows_for(p, voices)
        for i, row in enumerate(rows):
            if row != self.rows[i]:
                self.list_widget.item(i).setData(ROW_ROLE, row)
        self.rows = rows

    def select_segment(self, segment_id: Optional[str]) -> None:
        """The timeline chose a segment (or none): show it here without echoing it back."""
        self._syncing = True
        try:
            self._selected_id = segment_id if segment_id in {r.segment_id for r in self.rows} else None
            self._select_row(self._selected_id)
        finally:
            self._syncing = False

    @property
    def selected_id(self) -> Optional[str]:
        return self._selected_id

    def _select_row(self, segment_id: Optional[str]) -> None:
        lw = self.list_widget
        idx = next((i for i, r in enumerate(self.rows) if r.segment_id == segment_id), -1)
        if idx < 0:
            lw.setCurrentRow(-1)
            lw.clearSelection()
        else:
            if lw.currentRow() != idx:
                lw.setCurrentRow(idx)
            lw.scrollToItem(lw.item(idx), QAbstractItemView.ScrollHint.EnsureVisible)
        self.del_btn.setEnabled(idx >= 0)

    # row context menu ---------------------------------------------------
    def context_menu(self, segment_id: str) -> QMenu:
        """Insert above / below, split at the playhead, merge with the next row, delete."""
        menu = QMenu(self)
        ids = [r.segment_id for r in self.rows]
        menu.addAction(MENU_INSERT_ABOVE, lambda: self.insertRequested.emit(segment_id, False))
        menu.addAction(MENU_INSERT_BELOW, lambda: self.insertRequested.emit(segment_id, True))
        menu.addSeparator()
        menu.addAction(MENU_SPLIT, lambda: self.splitRequested.emit(segment_id))
        merge = menu.addAction(MENU_MERGE, lambda: self.mergeRequested.emit(segment_id))
        merge.setEnabled(segment_id in ids and ids.index(segment_id) + 1 < len(ids))
        row = next((r for r in self.rows if r.segment_id == segment_id), None)
        if row is not None and row.has_sub:
            menu.addSeparator()
            timing = row.sub_linked
            menu.addAction(MENU_UNLINK_TIMING if timing else MENU_LINK_TIMING,
                           lambda: self.subtitleLinkRequested.emit(segment_id, "timing", not timing))
            own = row.sub_own_text
            menu.addAction(MENU_LINK_TEXT if own else MENU_UNLINK_TEXT,
                           lambda: self.subtitleLinkRequested.emit(segment_id, "text", own))
        menu.addSeparator()
        menu.addAction(MENU_DELETE, lambda: self.deleteSegmentRequested.emit(segment_id))
        return menu

    def _on_context_menu(self, pos) -> None:
        item = self.list_widget.itemAt(pos)
        if item is None:
            return
        self.list_widget.setCurrentItem(item)
        seg_id = item.data(Qt.ItemDataRole.UserRole)
        if seg_id:
            self.context_menu(seg_id).exec(self.list_widget.viewport().mapToGlobal(pos))

    def _on_item_changed(self, cur: Optional[QListWidgetItem], _prev) -> None:
        seg_id = cur.data(Qt.ItemDataRole.UserRole) if cur is not None else None
        self.del_btn.setEnabled(seg_id is not None)
        if self._syncing:
            return
        self._selected_id = seg_id
        if seg_id:
            row = next((r for r in self.rows if r.segment_id == seg_id), None)
            self.segmentSelected.emit(seg_id, row.start_us if row else 0)

    def _on_delete(self) -> None:
        if self._selected_id:
            self.deleteSegmentRequested.emit(self._selected_id)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.list_widget.doItemsLayout()          # rows re-wrap at the new width

    # search (D12) ---------------------------------------------------------------
    def open_search(self) -> None:
        self.header.title.hide()
        self.header.meta.hide()
        self.search_btn.hide()
        self.search_edit.show()
        self.counter.show()
        self.close_btn.show()
        self.search_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_edit.selectAll()
        self._update_counter()

    def close_search(self) -> None:
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._on_query("")
        self.search_edit.hide()
        self.counter.hide()
        self.close_btn.hide()
        self.header.title.show()
        self.header.meta.show()
        self.search_btn.show()
        self.list_widget.setFocus(Qt.FocusReason.OtherFocusReason)

    @property
    def search_open(self) -> bool:
        return not self.search_edit.isHidden()

    def _on_query(self, text: str) -> None:
        self.query = text.strip()
        self._apply_filter(keep_position=False)
        self.list_widget.viewport().update()

    def _apply_filter(self, keep_position: bool) -> None:
        lw = self.list_widget
        matches = []
        for i, row in enumerate(self.rows):
            hit = row_matches(row, self.query)
            lw.setRowHidden(i, not hit)
            if hit and self.query:
                matches.append(row.segment_id)
        old = self.match_ids[self.match_pos] if 0 <= self.match_pos < len(self.match_ids) else None
        self.match_ids = matches
        if keep_position and old in matches:
            self.match_pos = matches.index(old)
        elif self._selected_id in matches:
            self.match_pos = matches.index(self._selected_id)
        else:
            self.match_pos = 0 if matches else -1
        self._update_counter()

    def _update_counter(self) -> None:
        if not self.query:
            self.counter.setText("")
        else:
            n = len(self.match_ids)
            self.counter.setText(f"{self.match_pos + 1 if n else 0}/{n}")

    def jump(self, step: int) -> Optional[str]:
        """Enter (+1) / Shift+Enter (-1): select the next / previous match and seek to it."""
        if not self.match_ids:
            return None
        n = len(self.match_ids)
        cur = self._selected_id
        if cur in self.match_ids and self.match_pos >= 0:
            self.match_pos = (self.match_ids.index(cur) + step) % n
        else:
            self.match_pos = 0 if step > 0 else n - 1
        sid = self.match_ids[self.match_pos]
        self._update_counter()
        self._select_row(sid)                      # emits segmentSelected (not syncing)
        if self._selected_id != sid:               # the row was current already
            self._selected_id = sid
            row = next(r for r in self.rows if r.segment_id == sid)
            self.segmentSelected.emit(sid, row.start_us)
        return sid

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search_edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close_search()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.jump(-1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
                return True
        return super().eventFilter(obj, event)
