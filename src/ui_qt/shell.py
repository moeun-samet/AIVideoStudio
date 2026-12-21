"""
The running app: the Home window and one editor, shown in turns (plan 7.9, 6a).

Opening a project hides Home and shows an EditorWindow in its place; "Projects" in the
editor's top bar closes the editor (saving it and releasing its lock) and shows Home again.
Closing either window quits the app.
"""
from typing import Callable, List, Optional, Sequence

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow

from src.core.library import Library
from src.core.logger import app_logger
from src.core.project_store import ProjectLocked, ProjectStore, ProjectStoreError
from src.ui_qt import bridge
from src.ui_qt.app import LOCKED_TEXT, MISSING_TEXT, EditorSession

SWEEP_MS = 500


def open_error_text(exc: Exception) -> str:
    if isinstance(exc, ProjectLocked):
        return LOCKED_TEXT.format(pid=exc.info.get("pid", "?"), host=exc.info.get("host", "?"))
    return MISSING_TEXT.format(error=exc)


def apply_saved_theme() -> None:
    from src.ui_qt.prefs import EditorPrefs
    from src.ui_qt.theme import qss, tokens
    saved = EditorPrefs().get("ui_theme")
    if isinstance(saved, dict) and saved:
        tokens.apply_custom_theme(saved)
        qss.refresh_app_theme()


class AppShell(QObject):
    def __init__(self, store: ProjectStore, migrate: Callable, make_editor: Optional[Callable] = None,
                 make_home: Optional[Callable] = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.store, self._migrate = store, migrate
        self._make_editor, self._make_home = make_editor, make_home
        self.home: Optional[QMainWindow] = None
        self.editor: Optional[QMainWindow] = None
        self.session: Optional[EditorSession] = None
        self._retired: List[QMainWindow] = []
        self._sweep = QTimer(self)
        self._sweep.setInterval(SWEEP_MS)
        self._sweep.timeout.connect(self.sweep)
        QApplication.instance().aboutToQuit.connect(self.release_locks)

    # Home -------------------------------------------------------------
    def show_home(self) -> QMainWindow:
        """Home first, then close the editor: with no window left Qt would quit."""
        editor, self.editor = self.editor, None
        if self.home is None:
            if editor is None:
                apply_saved_theme()
            self.home = self._new_home()
        else:
            self.home.apply_theme()
        self._show_in_place_of(self.home, editor)
        if editor is not None:
            editor.close()                       # saves the project and releases its lock
            self._retire(editor)
        self.home.show_page("library")           # after the save, so the card is up to date
        return self.home

    def _new_home(self) -> QMainWindow:
        if self._make_home is not None:
            home = self._make_home(Library(self.store))
        else:
            from src.ui_qt.editor_window import _apply_window_branding
            from src.ui_qt.home.window import HomeWindow
            home = HomeWindow(Library(self.store))
            _apply_window_branding(home)
        home.openProjectRequested.connect(self.open_from_home)
        home.newProjectRequested.connect(lambda: self.new_project())
        home.videosChosen.connect(self.new_project)
        return home

    # editor -----------------------------------------------------------
    def open_project(self, project_id: str) -> QMainWindow:
        """Raises ProjectLocked / ProjectStoreError when the project cannot be opened."""
        session = EditorSession(self.store, migrate=self._migrate)
        session.open(project_id)
        return self._show_editor(session)

    def open_from_home(self, project_id: str) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.open_project(project_id)
        except (ProjectStoreError, OSError) as exc:
            app_logger.warning(f"Home: could not open {project_id}: {exc}")
            self.home.show_message("error", open_error_text(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def new_project(self, paths: Sequence[str] = ()) -> QMainWindow:
        """An editor on a new project (saved on its first edit), with these videos imported."""
        editor = self._show_editor(EditorSession(self.store, migrate=self._migrate))
        if paths:
            editor.doc.import_paths(list(paths))
        return editor

    def _show_editor(self, session: EditorSession) -> QMainWindow:
        try:
            if self._make_editor is not None:
                editor = self._make_editor(session)
            else:
                from src.ui_qt.editor_window import EditorWindow
                editor = EditorWindow(session)
        except Exception:
            session.close()                      # never leave the project locked
            raise
        editor.projectsRequested.connect(self.show_home)
        self.editor, self.session = editor, session
        self._show_in_place_of(editor, self.home)
        return editor

    # windows ----------------------------------------------------------
    @staticmethod
    def _show_in_place_of(window: QMainWindow, old: Optional[QMainWindow]) -> None:
        if old is not None and old.isVisible():
            if old.isMaximized() or old.isFullScreen():
                window.showMaximized()
            else:
                window.setGeometry(old.geometry())
                window.show()
            old.hide()
        else:
            window.show()
        window.raise_()
        window.activateWindow()

    def _retire(self, editor: QMainWindow) -> None:
        self._retired.append(editor)
        self._sweep.start()

    def sweep(self) -> None:
        """Delete closed editors here, on the GUI thread, once no background job can still
        call back into them."""
        if bridge.pending():
            return
        self._sweep.stop()
        retired, self._retired = self._retired, []
        for w in retired:
            w.deleteLater()

    def release_locks(self) -> None:
        if self.session is not None:
            self.session.close()
