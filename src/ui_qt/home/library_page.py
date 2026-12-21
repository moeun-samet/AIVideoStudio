"""
Library page (plan 7.9, P6a-1; the CTk "Video Library & History" tab): every project as a card
with its picture, length, state and category; search, category filters, favourites, open,
open the exported video, delete.
"""
import os
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFontMetricsF, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from src.core import library as L
from src.core.logger import app_logger
from src.core.project_store import ProjectLocked, ProjectStoreError
from src.core.timeline import CATEGORIES
from src.ui_qt import widgets as W
from src.ui_qt.dialogs.confirm import ask_yes_no
from src.ui_qt.home.thumbs import ThumbLoader
from src.ui_qt.theme import fonts, icons, tokens
from src.ui_qt.theme.qss import qcolor
from src.utils import platform_utils

C = tokens.color

TITLE = "គម្រោង (Projects)"
SEARCH_HINT = "ស្វែងរកគម្រោង (Search)"
IMPORT_TEXT = "នាំចូលវីដេអូ (Import)"
CLEAR_TEXT = "លុបទាំងអស់"
OPEN_TEXT = "កែសម្រួល (Edit)"
EXPORTED_TEXT, DRAFT_TEXT = "នាំចេញរួច", "ព្រាង"
FILTER_LABELS = ((L.ALL, "ទាំងអស់ (All)"), (L.FAVORITES, "ពេញចិត្ត (Favorites)")) + tuple((c, c) for c in CATEGORIES)
EMPTY_TITLE = "មិនទាន់មានគម្រោងនៅឡើយទេ"
EMPTY_TEXT = "ចុច «គម្រោងថ្មី» ឬ «នាំចូលវីដេអូ» ដើម្បីចាប់ផ្តើម។ គម្រោងរបស់អ្នករក្សាទុកនៅទីនេះដោយស្វ័យប្រវត្តិ។"
NO_MATCH_TITLE = "រកមិនឃើញគម្រោង"
NO_MATCH_TEXT = "សាកពាក្យផ្សេង ឬជ្រើសប្រភេទ «ទាំងអស់»។"
DELETE_TITLE = "លុបគម្រោង"
DELETE_TEXT = ("លុប «{title}» មែនទេ?\n\nស្គ្រីប សំឡេង និងការកាត់តក្នុងគម្រោងនេះនឹងបាត់ជាអចិន្ត្រៃយ៍។ "
               "វីដេអូដើម និងវីដេអូដែលបាននាំចេញ មិនត្រូវបានលុបទេ។")
CLEAR_ASK = ("លុបគម្រោងទាំង {n} មែនទេ?\n\nស្គ្រីប សំឡេង និងការកាត់តទាំងអស់នឹងបាត់ជាអចិន្ត្រៃយ៍។ "
             "វីដេអូដើម និងវីដេអូដែលបាននាំចេញ មិនត្រូវបានលុបទេ។")
LOCKED_NOTE = "គម្រោងនេះកំពុងបើកនៅក្នុង Editor ផ្សេង។ សូមបិទវាសិន។"
GONE_NOTE = "រកមិនឃើញវីដេអូដែលបាននាំចេញ។"

CARD_MIN_W, GAP, MARGIN = 252, 16, 24
THUMB_RATIO = 9 / 16


def clock(seconds: float) -> str:
    s = int(round(max(0.0, seconds)))
    h, m = divmod(s // 60, 60)
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m:02d}:{s % 60:02d}"


def meta_line(item: L.LibraryItem) -> str:
    parts = [p for p in (item.updated_at, f"{item.segments} ឈុត" if item.segments else "") if p]
    return " · ".join(parts)


class Thumb(QWidget):
    """The card's 16:9 picture with a state chip (top left) and the length (bottom right)."""

    def __init__(self, item: L.LibraryItem, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.item = item
        self.pixmap: Optional[QPixmap] = None

    def set_pixmap(self, pm: QPixmap) -> None:
        self.pixmap = pm
        self.update()

    def _chip(self, p: QPainter, text: str, right: bool, bottom: bool, bg: QColor, fg: QColor, mono: bool) -> None:
        font = (fonts.mono_font if mono else fonts.ui_font)(tokens.TYPE_SIZE["clip_chip"], 600)
        w = QFontMetricsF(font).horizontalAdvance(text) + 12
        r = QRectF(self.width() - 8 - w if right else 8, self.height() - 28 if bottom else 8, w, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, tokens.RADIUS["clip"], tokens.RADIUS["clip"])
        p.setPen(fg)
        p.setFont(font)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r, radius = QRectF(self.rect()), tokens.RADIUS["card"] - 1
        path = QPainterPath()                      # round only the top corners, like the card
        path.addRoundedRect(r.adjusted(0, 0, 0, radius), radius, radius)
        p.setClipPath(path)
        p.fillRect(r, qcolor("bg.app"))
        if self.pixmap is not None and not self.pixmap.isNull():
            size = self.pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            p.drawPixmap(QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                                size.width(), size.height()), self.pixmap, QRectF(self.pixmap.rect()))
        else:
            pm = icons.pixmap("film", C("text.disabled"), 28)
            p.drawPixmap(int(self.width() / 2 - 14), int(self.height() / 2 - 14), pm)
        kind = "ready" if self.item.exported else "draft"
        self._chip(p, EXPORTED_TEXT if self.item.exported else DRAFT_TEXT, False, False,
                   qcolor(f"status.{kind}.bg"), qcolor(f"status.{kind}.fg"), False)
        if self.item.duration_s > 0:
            self._chip(p, clock(self.item.duration_s), True, True, qcolor("video.label.bg"), QColor("#FFFFFF"), True)
        p.end()


class ProjectCard(QFrame):
    openRequested = Signal(str)
    favoriteToggled = Signal(str, bool)
    menuRequested = Signal(str, QPoint)

    def __init__(self, item: L.LibraryItem, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.item = item
        self.setObjectName("ProjectCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(item.title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 10)
        lay.setSpacing(0)
        self.thumb = Thumb(item)
        lay.addWidget(self.thumb)
        text = QVBoxLayout()
        text.setContentsMargins(12, 10, 12, 8)
        text.setSpacing(2)
        self.title = W.elided_label(item.title, tokens.TYPE_SIZE["list"], 600)
        self.meta = W.elided_label(meta_line(item), tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        text.addWidget(self.title)
        text.addWidget(self.meta)
        lay.addLayout(text)
        row = QHBoxLayout()
        row.setContentsMargins(12, 0, 8, 0)
        row.setSpacing(2)
        self.category = W.elided_label(item.category, tokens.TYPE_SIZE["meta"], 400, "text.tertiary")
        row.addWidget(self.category, 1)
        self.star = W.icon_button("star_fill" if item.favorite else "star", "ពេញចិត្ត (Favorite)", 28, 15,
                                  "status.stale.border" if item.favorite else "text.icon")
        self.star.clicked.connect(lambda: self.favoriteToggled.emit(item.id, not item.favorite))
        self.more = W.icon_button("more", "ជម្រើសផ្សេងទៀត (More)", 28, 15)
        self.more.clicked.connect(lambda: self.menuRequested.emit(
            item.id, self.more.mapToGlobal(QPoint(0, self.more.height()))))
        row.addWidget(self.star)
        row.addWidget(self.more)
        lay.addLayout(row)
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(f"#ProjectCard {{ background: {C('bg.surface')}; border: 1px solid {C('border.default')};"
                           f" border-radius: {tokens.RADIUS['card']}px; }}"
                           f"#ProjectCard:hover {{ border-color: {C('border.hover')}; }}"
                           f"#ProjectCard:focus {{ border-color: {C('accent')}; }}")

    def set_width(self, w: int) -> None:
        self.setFixedWidth(w)
        self.thumb.setFixedHeight(round((w - 2) * THUMB_RATIO))

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.openRequested.emit(self.item.id)
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e) -> None:
        self.menuRequested.emit(self.item.id, e.globalPos())

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.openRequested.emit(self.item.id)
            return
        super().keyPressEvent(e)


class LibraryPage(QWidget):
    openRequested = Signal(str)          # project id
    importRequested = Signal()
    message = Signal(str, str)           # kind (info | error), text

    def __init__(self, library: L.Library, thumbs: Optional[ThumbLoader] = None,
                 confirm: Callable[[QWidget, str, str], bool] = ask_yes_no,
                 opener: Callable[[str], bool] = platform_utils.open_path,
                 revealer: Callable[[str], bool] = platform_utils.reveal_in_file_manager,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.library = library
        self.thumbs = thumbs or ThumbLoader(parent=self)
        self.thumbs.ready.connect(self._thumb_ready)
        self._confirm, self._open, self._reveal = confirm, opener, revealer
        self.items: List[L.LibraryItem] = []
        self.cards: Dict[str, ProjectCard] = {}
        self.filter, self.query = L.ALL, ""
        self._stamp = None
        self._cols = 0
        self.setObjectName("LibraryPage")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(MARGIN, 20, MARGIN, 12)
        head.setSpacing(8)
        title = W.label(TITLE, tokens.TYPE_SIZE["success_title"], 700)
        title.setObjectName("PageTitle")
        head.addWidget(title)
        self.count = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        head.addWidget(self.count)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setAccessibleName(SEARCH_HINT)
        self.search.setClearButtonEnabled(True)
        self.search.setFixedSize(260, 34)
        self._search_icon = self.search.addAction(icons.icon("search", C("text.tertiary"), 16),
                                                  QLineEdit.ActionPosition.LeadingPosition)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._search_now)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        head.addWidget(self.search)
        self.clear_btn = W.ghost_button(CLEAR_TEXT)
        self.clear_btn.clicked.connect(self._clear_all)
        head.addWidget(self.clear_btn)
        self.import_btn = W.secondary_button(IMPORT_TEXT)
        self.import_btn.clicked.connect(self.importRequested)
        head.addWidget(self.import_btn)
        lay.addLayout(head)

        self.filters = QWidget()
        self.filters.setObjectName("LibraryFilters")
        pills = QHBoxLayout(self.filters)
        pills.setContentsMargins(MARGIN, 0, MARGIN, 12)
        pills.setSpacing(6)
        self._group = QButtonGroup(self)
        self.pills: Dict[str, QPushButton] = {}
        for key, text in FILTER_LABELS:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setChecked(key == self.filter)
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self._group.addButton(b)
            self.pills[key] = b
            pills.addWidget(b)
        pills.addStretch(1)
        lay.addWidget(self.filters)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._ask_thumbs())
        self.scroll.viewport().installEventFilter(self)
        lay.addWidget(self.scroll, 1)
        self.body: Optional[QWidget] = None
        self.empty_title = ""
        self.retheme()

    # data -------------------------------------------------------------
    def refresh(self, force: bool = True) -> None:
        """Read the index again; without `force` only when the file changed."""
        stamp = self.library.stamp()
        if not force and stamp == self._stamp:
            return
        self._stamp = stamp
        try:
            self.items = self.library.items()
        except ProjectStoreError as exc:
            app_logger.error(f"Library: {exc}")
            self.items = []
            self.message.emit("error", f"អានបណ្ណាល័យមិនបាន៖ {exc}")
        self._show()

    def item(self, project_id: str) -> Optional[L.LibraryItem]:
        return next((i for i in self.items if i.id == project_id), None)

    def shown(self) -> List[str]:
        return list(self.cards)

    def set_filter(self, key: str) -> None:
        self.filter = key
        self.pills[key].setChecked(True)
        self._show()

    def _search_now(self) -> None:
        self._search_timer.stop()
        if self.search.text() != self.query:
            self.query = self.search.text()
            self._show()

    # cards ------------------------------------------------------------
    def _show(self) -> None:
        shown = L.filter_items(self.items, self.filter, self.query)
        self.count.setText(f"{len(self.items)} គម្រោង")
        self.clear_btn.setVisible(bool(self.items))
        pos = self.scroll.verticalScrollBar().value()
        self.cards = {}                          # the old ones go with the old body
        body = QWidget()
        body.setObjectName("LibraryBody")
        body.setStyleSheet("#LibraryBody { background: transparent; }")
        self.scroll.setUpdatesEnabled(False)
        self.scroll.setWidget(body)              # deletes the previous body; before the cards, so
        self.body = body                         # each card is styled once (as in P5-4)
        self.empty_title = ""
        if shown:
            self.grid = QGridLayout(body)
            self.grid.setContentsMargins(MARGIN, 4, MARGIN, MARGIN)
            self.grid.setSpacing(GAP)
            self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            for it in shown:
                card = ProjectCard(it, body)
                card.openRequested.connect(self.openRequested)
                card.favoriteToggled.connect(self._favorite)
                card.menuRequested.connect(self._show_menu)
                pm = self.thumbs.cached(it.picture_path)
                if pm is not None:
                    card.thumb.set_pixmap(pm)
                self.cards[it.id] = card
        else:
            self._empty(body, first=not self.items)
        self._cols = 0
        body.show()
        self._place()
        if shown:                                # lay out now: the scroll range must exist to keep `pos`
            self.grid.activate()
            QCoreApplication.sendEvent(self.scroll, QEvent(QEvent.Type.LayoutRequest))
        self.scroll.setUpdatesEnabled(True)
        self.scroll.verticalScrollBar().setValue(pos)
        QTimer.singleShot(0, self, self._ask_thumbs)

    def _empty(self, body: QWidget, first: bool) -> None:
        self.empty_title = EMPTY_TITLE if first else NO_MATCH_TITLE
        lay = QVBoxLayout(body)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(8)
        title = W.label(self.empty_title, tokens.TYPE_SIZE["drop_title"], 600)
        note = W.label(EMPTY_TEXT if first else NO_MATCH_TEXT, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        for lb in (title, note):
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(lb)

    def _place(self) -> None:
        """As many equal columns as fit; cards keep their size when a row is not full."""
        if not self.cards:
            return
        room = self.scroll.viewport().width() - 2 * MARGIN
        cols = max(1, (room + GAP) // (CARD_MIN_W + GAP))
        w = max(CARD_MIN_W, (room - GAP * (cols - 1)) // cols)
        for i, card in enumerate(self.cards.values()):
            card.set_width(w)
            if cols != self._cols:
                self.grid.addWidget(card, i // cols, i % cols)
                card.show()          # Qt would show it only later, and hidden cards have no height
        self._cols = cols

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize and obj is self.scroll.viewport():
            self._place()
            QTimer.singleShot(0, self, self._ask_thumbs)
        return False

    def _ask_thumbs(self) -> None:
        """Pictures for the cards in view and one screen below."""
        if not self.isVisible():
            return
        top = self.scroll.verticalScrollBar().value()
        h = self.scroll.viewport().height()
        for card in self.cards.values():
            if card.thumb.pixmap is None and card.y() < top + 2 * h and card.y() + card.height() > top:
                self.thumbs.request(card.item.picture_path)

    def _thumb_ready(self, path: str, pm: QPixmap) -> None:
        for card in self.cards.values():
            if card.item.picture_path == path:
                card.thumb.set_pixmap(pm)

    # actions ----------------------------------------------------------
    def _change(self, fn: Callable[[], None]) -> bool:
        try:
            fn()
        except ProjectLocked:
            self.message.emit("error", LOCKED_NOTE)
            return False
        except (OSError, ProjectStoreError) as exc:
            app_logger.error(f"Library: {exc}")
            self.message.emit("error", f"រក្សាទុកមិនបាន៖ {exc}")
            return False
        self.refresh()
        return True

    def _favorite(self, project_id: str, on: bool) -> None:
        self._change(lambda: self.library.set_favorite(project_id, on))

    def build_menu(self, project_id: str) -> QMenu:
        it = self.item(project_id)
        menu = QMenu(self)
        menu.addAction(OPEN_TEXT).triggered.connect(lambda: self.openRequested.emit(project_id))
        if it.output_path:
            menu.addAction("បើកវីដេអូនាំចេញ (Open video)").triggered.connect(lambda: self._open_output(it, self._open))
            menu.addAction("បើក Folder").triggered.connect(lambda: self._open_output(it, self._reveal))
        sub = menu.addMenu("ប្រភេទ (Category)")
        group = QActionGroup(sub)
        for cat in dict.fromkeys(CATEGORIES + (it.category,)):      # keeps an older Library's own name
            a = QAction(cat, group)
            a.setCheckable(True)
            a.setChecked(cat == it.category)
            a.triggered.connect(lambda _=False, c=cat: self._change(lambda: self.library.set_category(project_id, c)))
            sub.addAction(a)
        menu.addSeparator()
        menu.addAction("លុប (Delete)").triggered.connect(lambda: self._delete(project_id))
        return menu

    def _show_menu(self, project_id: str, pos: QPoint) -> None:
        menu = self.build_menu(project_id)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(pos)

    def _open_output(self, it: L.LibraryItem, how: Callable[[str], bool]) -> None:
        if not os.path.isfile(it.output_path):
            self.message.emit("error", GONE_NOTE)
            return
        how(it.output_path)

    def _delete(self, project_id: str) -> None:
        it = self.item(project_id)
        if it is not None and self._confirm(self, DELETE_TITLE, DELETE_TEXT.format(title=it.title)):
            self._change(lambda: self.library.delete(project_id))

    def _clear_all(self) -> None:
        ids = [i.id for i in self.items]
        if not ids or not self._confirm(self, DELETE_TITLE, CLEAR_ASK.format(n=len(ids))):
            return
        kept: List[str] = []
        if self._change(lambda: kept.extend(self.library.delete_many(ids)[1])) and kept:
            self.message.emit("error", f"រក្សាទុក {len(kept)} គម្រោង ព្រោះកំពុងបើកនៅក្នុង Editor។")

    # look -------------------------------------------------------------
    def retheme(self) -> None:
        # the app sheet's font-size (QWidget) beats setFont, so the title's size is set here
        self.setStyleSheet(f"#PageTitle {{ font-size: {tokens.TYPE_SIZE['success_title']}px; }}")
        self._search_icon.setIcon(icons.icon("search", C("text.tertiary"), 16))
        self.filters.setStyleSheet(
            f"#LibraryFilters QPushButton {{ min-height: 26px; max-height: 26px; padding: 0 12px;"
            f" border-radius: 14px; border: 1px solid {C('border.default')}; background: transparent;"
            f" color: {C('text.secondary')}; font-size: {tokens.TYPE_SIZE['meta']}px; }}"
            f"#LibraryFilters QPushButton:hover {{ color: {C('text.primary')}; border-color: {C('border.hover')}; }}"
            f"#LibraryFilters QPushButton:checked {{ background: {C('accent.soft.bg')}; border-color: {C('accent')};"
            f" color: {C('accent.soft.fg')}; }}")

    def close_page(self) -> None:
        self.thumbs.close()
