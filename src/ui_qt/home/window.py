"""
Home window (plan 7.9, 6a): a 208 px sidebar (logo, New project, pages) and the pages. The app
starts here; opening a project swaps this window for the editor (see ui_qt/shell.py).

Pages are built the first time they are shown.
"""
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from src.__version__ import APP_NAME, __version__
from src.core.constants import ASSETS_DIR
from src.core.library import Library
from src.ui_qt import shortcuts, toasts
from src.ui_qt import widgets as W
from src.ui_qt.document import VIDEO_EXTENSIONS, is_video_path
from src.ui_qt.home import guide_page
from src.ui_qt.home.guide_page import GuidePage
from src.ui_qt.home.library_page import LibraryPage
from src.ui_qt.home.settings_page import SettingsPage
from src.ui_qt.home.voices_page import VoicesPage
from src.ui_qt.theme import icons, tokens

C = tokens.color
SIDEBAR_W = 208
NEW_TEXT = "គម្រោងថ្មី (New)"
LIBRARY, VOICES, SETTINGS, GUIDE = "library", "voices", "settings", "guide"
VIDEO_FILTER = "វីដេអូ (" + " ".join(f"*{e}" for e in VIDEO_EXTENSIONS) + ")"


class NavButton(QPushButton):
    def __init__(self, icon: str, text: str, parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._icon = icon
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(17, 17))
        self.retheme()

    def retheme(self) -> None:
        self.setIcon(icons.icon(self._icon, C("text.icon"), 17, active_color=C("text.primary")))
        self.setStyleSheet(
            f"QPushButton {{ min-height: 36px; max-height: 36px; padding: 0 10px; text-align: left; border: none;"
            f" border-radius: {tokens.RADIUS['control']}px; background: transparent; color: {C('text.secondary')}; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; color: {C('text.primary')}; }}"
            f"QPushButton:checked {{ background: {C('bg.active')}; color: {C('text.primary')}; font-weight: 600; }}"
            f"QPushButton:focus {{ border: 1px solid {C('accent.focus')}; }}")


class HomeWindow(QMainWindow):
    newProjectRequested = Signal()
    openProjectRequested = Signal(str)        # project id
    videosChosen = Signal(list)               # paths: a new project with these videos

    def __init__(self, library: Library, library_page: Optional[LibraryPage] = None,
                 make_settings: Optional[Callable[[], SettingsPage]] = None,
                 make_voices: Callable[[], VoicesPage] = VoicesPage, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)
        self.setAcceptDrops(True)
        root = QWidget()
        root.setObjectName("HomeRoot")
        self.root = root
        self.setCentralWidget(root)
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("HomeSidebar")
        self.sidebar.setFixedWidth(SIDEBAR_W)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(12, 18, 12, 12)
        side.setSpacing(4)
        logo = QLabel()
        pm = QPixmap(str(ASSETS_DIR / "icons" / "app_logo.png"))
        if not pm.isNull():
            pm = pm.scaled(52, 52, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(2.0)
            logo.setPixmap(pm)
        side.addLayout(W.hbox(logo, W.label(APP_NAME, tokens.TYPE_SIZE["list"], 700), None, margins=(4, 0, 0, 14)))
        self.new_btn = W.primary_button(NEW_TEXT, height=36)
        self.new_btn.clicked.connect(self.newProjectRequested)
        side.addWidget(self.new_btn)
        side.addSpacing(12)
        self._nav_box = QVBoxLayout()
        self._nav_box.setSpacing(2)
        side.addLayout(self._nav_box)
        side.addStretch(1)
        self.about_btn = W.ghost_button(f"v{__version__} · About", height=28)
        self.about_btn.clicked.connect(self.show_about)
        side.addWidget(self.about_btn)
        self.about_dialog = None
        row.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        self._nav = QButtonGroup(self)
        self.nav: Dict[str, NavButton] = {}
        self._factories: Dict[str, Callable[[], QWidget]] = {}
        self.pages: Dict[str, QWidget] = {}
        self.current = ""
        self.toasts = toasts.ToastHost(self, self._toast_anchor)

        self.library_page = library_page or LibraryPage(library)
        self.library_page.openRequested.connect(self.openProjectRequested)
        self.library_page.importRequested.connect(self.browse_import)
        self.library_page.message.connect(self.show_message)
        self.add_page(LIBRARY, "film", "គម្រោង (Projects)", lambda: self.library_page)
        self._make_voices = make_voices
        self.add_page(VOICES, "voice", "សំឡេង Clone (Voices)", self._voices_page)
        self._make_settings = make_settings or (lambda: SettingsPage(library.store))
        self.add_page(SETTINGS, "settings", "ការកំណត់ (Settings)", self._settings_page)
        self.add_page(GUIDE, "guide", guide_page.TITLE, self._guide_page)

        self._shortcut(QKeySequence(QKeySequence.StandardKey.New), self.newProjectRequested.emit)
        self._shortcut(QKeySequence(QKeySequence.StandardKey.Find), self._focus_search)
        self._shortcut(QKeySequence("Ctrl+,"), lambda: self.show_page(SETTINGS))
        self._build_menu()
        self.retheme()
        self.show_page(LIBRARY)
        self.library_page.setFocus()             # not the New button

    # pages ------------------------------------------------------------
    def add_page(self, key: str, icon: str, text: str, factory: Callable[[], QWidget]) -> None:
        b = NavButton(icon, text)
        b.clicked.connect(lambda _=False, k=key: self.show_page(k))
        self._nav.addButton(b)
        self._nav_box.addWidget(b)
        self.nav[key] = b
        self._factories[key] = factory
        self._shortcut(QKeySequence(f"Ctrl+{len(self.nav)}"), lambda k=key: self.show_page(k))

    def show_page(self, key: str) -> QWidget:
        page = self.pages.get(key)
        if page is None:
            page = self.pages[key] = self._factories[key]()
            self.stack.addWidget(page)
        old = self.pages.get(self.current)
        if old is not None and old is not page and hasattr(old, "leave"):
            old.leave()
        self.current = key
        self.nav[key].setChecked(True)
        self.stack.setCurrentWidget(page)
        if hasattr(page, "refresh"):
            page.refresh()
        return page

    def _voices_page(self) -> VoicesPage:
        page = self._make_voices()
        page.message.connect(self.show_message)
        page.engineRequested.connect(self._show_api_settings)
        return page

    def _settings_page(self) -> SettingsPage:
        page = self._make_settings()
        page.message.connect(self.show_message)
        page.themeApplied.connect(self.apply_theme)
        return page

    def _show_api_settings(self) -> None:
        self.show_page(SETTINGS).panel.show_page("api")

    def _guide_page(self) -> GuidePage:
        page = GuidePage(self.home_shortcuts())
        page.targetRequested.connect(self._guide_target)
        return page

    def _guide_target(self, target: str) -> None:
        if target == guide_page.NEW:
            self.newProjectRequested.emit()
        elif target == guide_page.API:
            self._show_api_settings()
        else:
            self.show_page(target)

    def home_shortcuts(self) -> List[shortcuts.Shortcut]:
        """This window's shortcuts, for the guide."""
        def item(key: str, text: str, char: str) -> shortcuts.Shortcut:
            return shortcuts.Shortcut(key, "home", text, ("Ctrl/⌘", char), (f"Ctrl+{char}",))
        pages = [item(key, b.text(), str(i)) for i, (key, b) in enumerate(self.nav.items(), start=1)]
        return [item("new", NEW_TEXT, "N"), item("search", "ស្វែងរកគម្រោង (Search)", "F"), *pages,
                item("preferences", self.nav[SETTINGS].text(), ",")]

    def _focus_search(self) -> None:
        self.show_page(LIBRARY)
        self.library_page.search.setFocus()
        self.library_page.search.selectAll()

    def _shortcut(self, seq: QKeySequence, fn: Callable[[], object]) -> None:
        a = QAction(self)
        a.setShortcut(seq)
        a.triggered.connect(lambda _=False: fn())
        self.addAction(a)

    # videos -----------------------------------------------------------
    def browse_import(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "ជ្រើសរើសវីដេអូ", "", VIDEO_FILTER)
        if paths:
            self.videosChosen.emit(paths)

    @staticmethod
    def _videos(mime) -> List[str]:
        return [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and is_video_path(u.toLocalFile())]

    def dragEnterEvent(self, e) -> None:
        if self._videos(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = self._videos(e.mimeData())
        if paths:
            e.acceptProposedAction()
            self.videosChosen.emit(paths)

    # messages, about --------------------------------------------------
    def _toast_anchor(self) -> QRect:
        page = self.pages.get(self.current)
        dock = getattr(page, "dock", None)       # a page's bottom bar stays free
        inset = dock.height() if dock is not None and dock.isVisible() else 0
        return QRect(self.sidebar.width(), 0, self.width() - self.sidebar.width(), self.height() - inset)

    def show_message(self, kind: str, text: str) -> None:
        self.toasts.show(text, toasts.ERROR if kind == "error" else toasts.INFO)

    def show_about(self) -> None:
        if self.about_dialog is None:
            from src.ui_qt.dialogs.about import AboutDialog
            self.about_dialog = AboutDialog(self)
        self.about_dialog.open()

    def _build_menu(self) -> None:
        if QGuiApplication.platformName() != "cocoa":
            return
        about = QAction("About", self)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        about.triggered.connect(self.show_about)
        self.menuBar().addMenu("Help").addAction(about)

    # window -----------------------------------------------------------
    def retheme(self) -> None:
        self.root.setStyleSheet(f"#HomeRoot {{ background: {C('bg.app')}; }}")
        self.sidebar.setStyleSheet(f"#HomeSidebar {{ background: {C('bg.panel')}; border: none;"
                                   f" border-right: 1px solid {C('border.default')}; }}")

    def apply_theme(self) -> None:
        """The theme changed: on the Settings page, or in the editor while this was hidden."""
        self.retheme()
        W.retheme_tree(self)

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        # another process may have saved a project meanwhile
        if e.type() == e.Type.ActivationChange and self.isActiveWindow() and self.current == LIBRARY:
            self.library_page.refresh(force=False)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.toasts.place()

    def closeEvent(self, e) -> None:
        for page in self.pages.values():
            if hasattr(page, "close_page"):
                page.close_page()
        super().closeEvent(e)
