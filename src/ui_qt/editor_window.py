"""The editor's main window. P1-2 opens it with the project; P1-4 builds the layout."""
from PySide6.QtWidgets import QLabel, QMainWindow

from src.__version__ import APP_NAME

EDITOR_LABEL = "Editor (Beta)"


def window_title(project_title: str) -> str:
    name = project_title.strip() if project_title else ""
    return f"{name} - {APP_NAME} {EDITOR_LABEL}" if name else f"{APP_NAME} {EDITOR_LABEL}"


class EditorWindow(QMainWindow):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        project = session.project
        self.setWindowTitle(window_title(project.title if project else ""))
        self.resize(1440, 900)
        self.setCentralWidget(QLabel(""))

    def closeEvent(self, event):
        self.session.close()
        super().closeEvent(event)
