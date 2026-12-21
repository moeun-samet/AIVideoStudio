"""
The Qt app. Without arguments it starts on the Home window (Library); `main.py --editor
[--project <id>]` starts in the editor, on that project or a new one (ui_qt/shell.py switches
between the two).

Opening a project migrates it to v2 if needed, takes its `.lock` (a second editor on the
same project is refused), then loads it. The lock is released when the app quits.
"""
import locale
import sys
from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from src.__version__ import APP_NAME
from src.core.logger import app_logger
from src.core.project_store import ProjectCorrupt, ProjectLocked, ProjectStore, index_entry
from src.core.timeline import Project

# Classic Studio was removed in Phase 6b; old shortcuts that still pass its flags open the app.
RETIRED_FLAGS = ("--studio", "--legacy")
EXIT_OK, EXIT_USAGE, EXIT_LOCKED, EXIT_MISSING = 0, 2, 3, 4

USAGE = "usage: AIVideoStudio --editor [--project <id>]   (no arguments: the Home window)"
LOCKED_TITLE = "បើកគម្រោងមិនបាន"
LOCKED_TEXT = "គម្រោងនេះកំពុងបើកនៅក្នុង Editor ផ្សេង (pid {pid} · {host})។ សូមបិទវាសិនបើក ហើយព្យាយាមម្តងទៀត។"
MISSING_TEXT = "រកមិនឃើញគម្រោង ឬឯកសារគម្រោងខូច៖\n{error}"


class UsageError(ValueError):
    pass


@dataclass(frozen=True)
class EditorArgs:
    project_id: Optional[str] = None
    home: bool = False


def parse_editor_args(argv: List[str]) -> EditorArgs:
    """Arguments after the program name. None at all: the Home window."""
    argv = [a for a in argv if a not in RETIRED_FLAGS]
    args = [a for a in argv if a != "--editor"]
    project_id = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--project":
            if i + 1 >= len(args) or args[i + 1].startswith("--") or not args[i + 1].strip():
                raise UsageError("--project needs a project id")
            project_id = args[i + 1].strip()
            i += 2
        elif a.startswith("--project="):
            project_id = a.split("=", 1)[1].strip() or None
            if project_id is None:
                raise UsageError("--project needs a project id")
            i += 1
        else:
            raise UsageError(f"unknown argument: {a}")
    return EditorArgs(project_id, home=not argv)


def _default_migrate(project_id: str, store: ProjectStore) -> None:
    from src.core.migrate_v1 import MigrationContext, ensure_v2
    result = ensure_v2(project_id, store, MigrationContext.from_app())
    if result.status == "failed":
        raise ProjectCorrupt(f"project {project_id}: {result.error}")


class EditorSession:
    """The project the editor has open, and its lock."""

    def __init__(self, store: ProjectStore,
                 migrate: Callable[[str, ProjectStore], None] = _default_migrate):
        self.store = store
        self._migrate = migrate
        self.project: Optional[Project] = None
        self.load_source = ""

    def open(self, project_id: str) -> Project:
        """Raises ProjectLocked when another editor has it, ProjectCorrupt when it is missing
        or unreadable (backup included)."""
        self._migrate(project_id, self.store)
        if not self.store.exists(project_id):
            raise ProjectCorrupt(f"project {project_id}: not found")
        self.store.acquire_lock(project_id)
        try:
            result = self.store.load(project_id)
        except Exception:
            self.store.release_lock(project_id)
            raise
        self.project, self.load_source = result.project, result.source
        rec = index_entry(self.store.index_file, project_id)
        if rec and rec.get("category"):          # the Library may have moved it (P6a-1)
            self.project.category = str(rec["category"])
        return result.project

    def close(self) -> None:
        self.store.release_all_locks()


def create_app(argv: Optional[List[str]] = None) -> QApplication:
    app = QApplication.instance() or QApplication(list(argv or [sys.argv[0]]))
    QCoreApplication.setApplicationName(APP_NAME)
    # libmpv requires the C numeric locale; Qt may have set the user's locale.
    locale.setlocale(locale.LC_NUMERIC, "C")
    from src.ui_qt.theme.qss import apply_theme
    from src.ui_qt.wheel_guard import install_wheel_guard
    report = apply_theme(app)
    install_wheel_guard(app)
    for problem in report.errors:
        app_logger.warning(f"Editor font: {problem}")
    return app


def _show_error(title: str, text: str) -> None:
    QMessageBox.critical(None, title, text)


def run_editor(argv: List[str], store: Optional[ProjectStore] = None,
               show_error: Callable[[str, str], None] = _show_error,
               migrate: Callable[[str, ProjectStore], None] = _default_migrate,
               exec_app: bool = True):
    """Start the app on Home or in the editor. Returns the exit code, or (when exec_app is
    False, for tests) the tuple (code, window or None, session)."""
    try:
        args = parse_editor_args(argv)
    except UsageError as exc:
        print(f"{exc}\n{USAGE}", file=sys.stderr)
        return EXIT_USAGE if exec_app else (EXIT_USAGE, None, None)

    app = create_app([sys.argv[0]])
    from src.ui_qt.shell import AppShell
    shell = AppShell(store or ProjectStore(), migrate, parent=app)
    if args.home:
        window = shell.show_home()
    elif args.project_id:
        try:
            window = shell.open_project(args.project_id)
        except ProjectLocked as exc:
            app_logger.warning(str(exc))
            show_error(LOCKED_TITLE, LOCKED_TEXT.format(pid=exc.info.get("pid", "?"),
                                                        host=exc.info.get("host", "?")))
            return EXIT_LOCKED if exec_app else (EXIT_LOCKED, None, None)
        except ProjectCorrupt as exc:
            app_logger.error(str(exc))
            show_error(LOCKED_TITLE, MISSING_TEXT.format(error=exc))
            return EXIT_MISSING if exec_app else (EXIT_MISSING, None, None)
    else:
        window = shell.new_project()
    session = shell.session
    app_logger.info(f"Started on {'Home' if args.home else 'the editor'}; project: {args.project_id or 'none'}")
    if not exec_app:
        return EXIT_OK, window, session
    return app.exec()
