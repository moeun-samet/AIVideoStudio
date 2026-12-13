"""
The editor's main window (plan 4.2): top bar, then a vertical splitter (work area /
timeline). The work area is the fixed rail plus a horizontal splitter (left panel /
preview / inspector). Splitter sizes and the selected rail panel are kept in
editor_prefs.json.
"""
import os
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QMainWindow, QMessageBox, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from src.__version__ import APP_NAME
from src.core import timecode, timeline
from src.ui_qt import indexing
from src.ui_qt import player as player_pkg
from src.ui_qt.document import NEW_TITLE, VIDEO_EXTENSIONS, EditorDocument
from src.ui_qt.indexing import IndexController
from src.ui_qt.media_assets import MediaAssets
from src.ui_qt.inspector.project import ProjectInspector
from src.ui_qt.panels.base import PlaceholderPanel
from src.ui_qt.panels.media import MediaPanel
from src.ui_qt.panels.rail import TABS, RailBar
from src.ui_qt.player import edl as preview_edl
from src.ui_qt.prefs import EditorPrefs
from src.ui_qt.shortcuts import ShortcutManager
from src.ui_qt.dialogs.about import AboutDialog
from src.ui_qt.dialogs.shortcuts_overlay import ABOUT_LINK, ShortcutsOverlay
from src.ui_qt.preview_panel import PreviewPanel
from src.ui_qt.theme import tokens
from src.ui_qt.timeline.panel import TimelinePanel
from src.ui_qt.topbar import TopBar

C = tokens.color
L = tokens.LAYOUT

EDITOR_LABEL = "Editor (Beta)"
DEFAULT_H_SIZES = [L["left.w"], 1440 - L["rail.w"] - L["left.w"] - L["inspector.w"], L["inspector.w"]]
DEFAULT_V_SIZES = [900 - L["topbar.h"] - L["timeline.h"], L["timeline.h"]]
LATER_TEXT = "ផ្ទាំងនេះនឹងមានក្នុងកំណែ Editor បន្ទាប់។ សូមប្រើ Studio សម្រាប់ពេលនេះ។"
EXPORT_LATER = "ការនាំចេញពី Editor ថ្មីនឹងមកដល់ក្នុងកំណែបន្ទាប់។ សូមប្រើ Studio ដើម្បីនាំចេញ។"
VIDEO_FILTER = "វីដេអូ (" + " ".join(f"*{e}" for e in VIDEO_EXTENSIONS) + ")"


def window_title(project_title: str) -> str:
    name = project_title.strip() if project_title else ""
    return f"{name} - {APP_NAME} {EDITOR_LABEL}" if name else f"{APP_NAME} {EDITOR_LABEL}"


def _sizes(value, count: int, default):
    if isinstance(value, list) and len(value) == count and all(isinstance(v, int) and v >= 0 for v in value):
        return value
    return list(default)


class EditorWindow(QMainWindow):
    def __init__(self, session, config=None, prefs: Optional[EditorPrefs] = None,
                 document: Optional[EditorDocument] = None, indexer: Optional[IndexController] = None,
                 player=None, player_view=None, parent=None):
        super().__init__(parent)
        self.session = session
        if config is None:
            from src.core.config import config_manager
            config = config_manager.config
        self.prefs = prefs if prefs is not None else EditorPrefs()
        self.doc = document or EditorDocument(session, config, parent=self)
        self.assets = MediaAssets(self.project_dir)
        self.indexer = indexer or IndexController(self.doc, enabled=indexing.AUTO_INDEX, parent=self)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        central.setObjectName("EditorRoot")
        central.setStyleSheet(f"#EditorRoot {{ background: {C('bg.app')}; }}")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.topbar = TopBar()
        root.addWidget(self.topbar)

        self.v_split = QSplitter(Qt.Orientation.Vertical)
        self.v_split.setObjectName("VSplit")
        self.v_split.setHandleWidth(1)
        self.v_split.setChildrenCollapsible(False)

        work = QWidget()
        work_lay = QHBoxLayout(work)
        work_lay.setContentsMargins(0, 0, 0, 0)
        work_lay.setSpacing(0)
        self.rail = RailBar()
        work_lay.addWidget(self.rail)
        self.h_split = QSplitter(Qt.Orientation.Horizontal)
        self.h_split.setObjectName("HSplit")
        self.h_split.setHandleWidth(1)
        self.h_split.setChildrenCollapsible(False)

        self.left = QStackedWidget()
        self.left.setObjectName("LeftPanel")
        self.left.setStyleSheet(f"#LeftPanel {{ background: {C('bg.panel')}; }}")
        self.left.setMinimumWidth(L["min.left.w"])
        self.media_panel = MediaPanel()
        self.panels = {"media": self.media_panel}
        for key, _icon, _text, _name, title in TABS:
            if key not in self.panels:
                self.panels[key] = PlaceholderPanel(title, LATER_TEXT)
        for key, *_ in TABS:
            self.left.addWidget(self.panels[key])
        self.h_split.addWidget(self.left)

        self.preview = PreviewPanel()
        self.preview.setMinimumWidth(L["min.preview.w"])
        self.h_split.addWidget(self.preview)

        self.inspector_stack = QStackedWidget()
        self.inspector_stack.setObjectName("Inspector")
        self.inspector_stack.setStyleSheet(f"#Inspector {{ background: {C('bg.panel')}; }}")
        self.inspector_stack.setMinimumWidth(L["min.inspector.w"])
        self.project_inspector = ProjectInspector()
        self.inspector_stack.addWidget(self.project_inspector)
        self.h_split.addWidget(self.inspector_stack)
        for i, stretch in enumerate((0, 1, 0)):
            self.h_split.setStretchFactor(i, stretch)
        work_lay.addWidget(self.h_split, 1)
        self.v_split.addWidget(work)

        self.timeline = TimelinePanel()
        self.timeline.lanes.assets = self.assets
        self.timeline.setMinimumHeight(L["min.timeline.h"])
        self.v_split.addWidget(self.timeline)
        self.v_split.setStretchFactor(0, 1)
        self.v_split.setStretchFactor(1, 0)
        root.addWidget(self.v_split, 1)
        self.setCentralWidget(central)
        self.setStyleSheet(f"QSplitter::handle {{ background: {C('border.default')}; }}"
                           f"QSplitter::handle:hover {{ background: {C('accent')}; }}")

        self.h_split.setSizes(_sizes(self.prefs.get("h_split"), 3, DEFAULT_H_SIZES))
        self.v_split.setSizes(_sizes(self.prefs.get("v_split"), 2, DEFAULT_V_SIZES))
        self._prefs_timer = QTimer(self)
        self._prefs_timer.setSingleShot(True)
        self._prefs_timer.setInterval(500)
        self._prefs_timer.timeout.connect(self.save_prefs)
        self.h_split.splitterMoved.connect(lambda *_: self._prefs_timer.start())
        self.v_split.splitterMoved.connect(lambda *_: self._prefs_timer.start())

        # wiring
        self.rail.selected.connect(self.show_panel)
        rail_key = self.prefs.get("rail", "media")
        if rail_key in self.panels:
            self.rail.select(rail_key, emit=False)
            self.show_panel(rail_key, save=False)
        self.topbar.titleEdited.connect(self._rename)
        self.topbar.undoRequested.connect(self.doc.undo)
        self.topbar.redoRequested.connect(self.doc.redo)
        self.topbar.aspectChosen.connect(self._set_aspect)
        self.topbar.projectsRequested.connect(self.close)
        self.topbar.exportRequested.connect(self._export)
        self.media_panel.importRequested.connect(self.browse_import)
        self.preview.importRequested.connect(self.browse_import)
        self.preview.filesDropped.connect(self.doc.import_paths)
        self.timeline.lanes.seekRequested.connect(self._seeked)
        self.timeline.lanes.scrubEnded.connect(self._scrub_ended)
        self._init_player(player, player_view)
        self.overlay = ShortcutsOverlay(self)
        self.topbar.shortcutsRequested.connect(self.overlay.toggle)
        self.overlay.aboutRequested.connect(self.show_about)
        self.about_dialog = None
        self._build_menu()
        self.shortcuts = ShortcutManager(self, blocked=self.overlay.isVisible)
        self._bind_shortcuts()
        self.doc.changed.connect(lambda _e: self.refresh())
        self.doc.saveStateChanged.connect(self.topbar.set_save_state)
        self.doc.message.connect(self._message)
        self.indexer.progressChanged.connect(self.media_panel.update_row)
        self.refresh()
        self.indexer.schedule()             # an opened project may still need its derived files

    # model -> widgets -----------------------------------------------------
    def refresh(self) -> None:
        p = self.doc.project
        self.setWindowTitle(window_title(p.title))
        self.topbar.set_title(p.title or NEW_TITLE)
        s = self.doc.stack
        self.topbar.set_undo_state(s.can_undo, s.can_redo, s.undo_label, s.redo_label)
        canvas = p.settings.get("canvas") or {}
        self.topbar.aspect.set_value(canvas.get("aspect", "original"))
        self.topbar.export.setEnabled(self.doc.has_media)
        self.media_panel.update_project(p, self.assets, self.indexer.state)
        length = timeline.timeline_length(p)
        self.preview.set_has_media(self.doc.has_media, (canvas.get("w", 1920), canvas.get("h", 1080)), length)
        self.timeline.set_project(p)
        self.project_inspector.update_project(p, overflow=self.timeline.lanes.model.overflow_count)
        self.preview.transport.set_time(self.timeline.lanes.playhead_us, length)
        self.preview.transport.set_enabled(self.doc.has_media, can_play=self.player is not None)
        self._update_player_source()

    def project_dir(self):
        return self.session.store.project_dir(self.doc.project.id)

    def _bind_shortcuts(self) -> None:
        sc = self.shortcuts
        sc.on("undo", lambda _k: self.doc.undo())
        sc.on("redo", lambda _k: self.doc.redo())
        sc.on("save", lambda _k: self.doc.save())
        sc.on("export", lambda _k: self.topbar.export.isEnabled() and self._export())
        sc.on("shortcuts", lambda _k: self.overlay.toggle())
        sc.on("snap", lambda _k: self.timeline.toolbar.snap.toggle())
        sc.on("zoom", lambda k: self.timeline.lanes.zoom_by(-2 if k == "-" else 2))
        sc.on("fit", lambda _k: self.timeline.lanes.fit())
        sc.on("play_pause", lambda _k: self.play_pause())
        sc.on("frame_step", lambda k: self.step_frames(-1 if k == "Left" else 1))
        sc.on("second_step", lambda k: self.step_us(-1_000_000 if k == "Shift+Left" else 1_000_000))

    def _build_menu(self) -> None:
        """macOS: a native Help menu (About also goes to the app menu). Elsewhere a menu bar
        would push the design's layout down, so About is reached from the shortcuts overlay."""
        self.help_menu = None
        if QGuiApplication.platformName() != "cocoa":
            return
        bar = self.menuBar()
        bar.setNativeMenuBar(True)
        self.help_menu = bar.addMenu("Help")
        about = QAction(ABOUT_LINK.replace("&", "&&"), self)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        about.triggered.connect(self.show_about)
        self.help_menu.addAction(about)
        keys = QAction("ផ្លូវកាត់ក្តារចុច (Shortcuts)", self)
        keys.triggered.connect(self.overlay.open)
        self.help_menu.addAction(keys)

    def show_about(self) -> AboutDialog:
        if self.about_dialog is None:
            self.about_dialog = AboutDialog(self)
        self.about_dialog.open()
        return self.about_dialog

    # player and playhead (P1-5) -----------------------------------------------
    def _init_player(self, player, view) -> None:
        """The preview player: given (tests), or libmpv when it loads and the platform has
        OpenGL. Without one the frame stays black and the banner says why."""
        problem = ""
        if player is None:
            player, view, problem = player_pkg.create(self)
        self.player, self.player_view = player, view
        if view is not None:
            self.preview.set_player_view(view)
            view.failed.connect(lambda _reason: self.preview.show_problem(player_pkg.GL_FAILED_TEXT))
        self.preview.show_problem(problem)
        if player is not None:
            player.positionChanged.connect(self._player_moved)
            player.playingChanged.connect(self.preview.transport.set_playing)
        self.preview.transport.playRequested.connect(self.play_pause)
        self.preview.transport.stepRequested.connect(self.step_frames)

    def _update_player_source(self) -> None:
        if self.player is None:
            return
        url = None
        if self.doc.has_media:
            try:
                project_dir = self.project_dir()
            except Exception:
                project_dir = None
            url = preview_edl.edl_url(self.doc.project, project_dir)
        self.player.set_source(url)

    def play_pause(self) -> None:
        if self.player is not None and self.doc.has_media:
            self.player.play_pause()

    def _player_moved(self, us: int) -> None:
        """Playback moves the playhead, except while the user drags it."""
        lanes = self.timeline.lanes
        if lanes.scrubbing:
            return
        lanes.set_playhead(us, ensure_visible=True)
        self.preview.transport.set_time(lanes.playhead_us, lanes.model.length_us)

    def seek(self, us: int) -> None:
        lanes = self.timeline.lanes
        lanes.set_playhead(us, ensure_visible=True)
        self.preview.transport.set_time(lanes.playhead_us, lanes.model.length_us)
        if self.player is not None:
            self.player.seek(lanes.playhead_us, exact=True)

    def _seeked(self, us: int) -> None:
        """A click or drag on the timeline: keyframe seeks while dragging, exact on release."""
        self.preview.transport.set_time(us, self.timeline.lanes.model.length_us)
        if self.player is not None:
            self.player.seek(us, exact=not self.timeline.lanes.scrubbing)

    def _scrub_ended(self, us: int) -> None:
        if self.player is not None:
            self.player.seek(us, exact=True)

    def step_us(self, delta_us: int) -> None:
        if not self.timeline.lanes.empty:
            self.seek(self.timeline.lanes.playhead_us + delta_us)

    def step_frames(self, n: int) -> None:
        lanes = self.timeline.lanes
        if lanes.empty:
            return
        num, den = lanes.model.fps
        frame = timecode.us_to_frame(lanes.playhead_us, num, den) + n
        self.seek(timecode.frame_to_us(max(0, frame), num, den))

    # actions ---------------------------------------------------------------
    def show_panel(self, key: str, save: bool = True) -> None:
        self.left.setCurrentWidget(self.panels[key])
        if save:
            self.prefs.set("rail", key)
            self._prefs_timer.start()

    def _rename(self, text: str) -> None:
        text = text.strip()
        if text and text != self.doc.project.title:
            self.doc.do(timeline.set_title, text, label="ប្តូរឈ្មោះ (Rename)")
        else:
            self.refresh()

    def _set_aspect(self, aspect: str) -> None:
        self.doc.do(timeline.set_aspect, aspect, label=f"Aspect {aspect}")

    def browse_import(self) -> None:
        start = os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(self, "ជ្រើសរើសវីដេអូ", start, VIDEO_FILTER)
        if paths:
            self.doc.import_paths(paths)

    def _export(self) -> None:
        QMessageBox.information(self, "នាំចេញ (Export)", EXPORT_LATER)

    def _message(self, kind: str, text: str) -> None:
        if kind == "error":
            QMessageBox.warning(self, APP_NAME, text)

    # prefs and closing -------------------------------------------------------
    def save_prefs(self) -> None:
        self.prefs.set("h_split", self.h_split.sizes())
        self.prefs.set("v_split", self.v_split.sizes())
        self.prefs.save()

    def closeEvent(self, event) -> None:
        self.shortcuts.remove()
        self.indexer.cancel_all()
        if self.player is not None:
            view = self.player_view
            self.player.shutdown(before_terminate=view.release if view is not None else lambda: None)
        self.doc.flush()
        self.save_prefs()
        self.session.close()
        super().closeEvent(event)
