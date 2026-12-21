"""The Home window's Settings page (P6a-2): the editor's Settings panel and controller, with no
project open."""
from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from src.core.project_store import ProjectStore
from src.ui_qt.dialogs.confirm import ask_yes_no
from src.ui_qt.panels.settings import SettingsPanel
from src.ui_qt.settings_controller import SettingsController


def open_logs() -> None:
    from src.core.paths import LOGS_DIR
    from src.utils.platform_utils import open_path
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    open_path(str(LOGS_DIR))


class SettingsPage(QWidget):
    message = Signal(str, str)
    themeApplied = Signal()

    def __init__(self, store: ProjectStore, config: Optional[Dict[str, Any]] = None,
                 confirm: Optional[Callable[[str, str], bool]] = None, parent: Optional[QWidget] = None, **controller):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.panel = SettingsPanel()
        self.panel.set_home()
        lay.addWidget(self.panel)
        self.controller = SettingsController(
            self.panel, store, confirm=confirm or (lambda title, text: ask_yes_no(self, title, text)),
            config=config, parent=self, **controller)
        self.controller.message.connect(self.message)
        self.controller.themeApplied.connect(self.themeApplied)
        self.panel.logsRequested.connect(lambda: open_logs())

    def refresh(self) -> None:
        self.controller.reload()
        self.panel.page_shown()
