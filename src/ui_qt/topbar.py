"""Top bar (plan 4.2): Projects link, title, save state, undo/redo, aspect preset, ?, Export."""
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from src.ui_qt.theme import fonts, icons, tokens
from src.ui_qt import widgets as W

C = tokens.color

ASPECT_OPTIONS = (("original", "Original"), ("16:9", "16:9"), ("9:16", "9:16"))
SAVE_TEXT = {
    "saved": "បានរក្សាទុក (Saved)",
    "saving": "កំពុងរក្សាទុក…",
    "unsaved": "កំពុងរក្សាទុក…",
    "failed": "រក្សាទុកមិនបាន",
}


class TitleEdit(QLineEdit):
    """240x32, 14/600, transparent border until hover or focus."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(240, 32)
        self.setFont(fonts.ui_font(tokens.TYPE_SIZE["list"], 600))
        self.setAccessibleName("Project title")
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: 1px solid transparent;"
            f" border-radius: {tokens.RADIUS['control']}px; padding: 0 8px; color: {C('text.primary')};"
            f" min-height: 30px; max-height: 30px; font-size: {tokens.TYPE_SIZE['list']}px; }}"
            f"QLineEdit:hover {{ border-color: {C('border.default')}; }}"
            f"QLineEdit:focus {{ border-color: {C('accent')}; background: {C('bg.input')}; }}")


class TopBar(QFrame):
    projectsRequested = Signal()
    titleEdited = Signal(str)
    undoRequested = Signal()
    redoRequested = Signal()
    aspectChosen = Signal(str)
    shortcutsRequested = Signal()
    exportRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(tokens.LAYOUT["topbar.h"])
        self.setStyleSheet(f"#TopBar {{ background: {C('bg.surface')}; border: none;"
                           f" border-bottom: 1px solid {C('border.default')}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(8)

        self.projects = QPushButton("គម្រោង (Projects)")
        self.projects.setProperty("variant", "ghost")
        self.projects.setIcon(icons.icon("back", C("text.icon"), 16))
        self.projects.setIconSize(QSize(16, 16))
        self.projects.setFixedHeight(32)
        self.projects.setStyleSheet(f"QPushButton {{ color: {C('text.icon')}; padding: 0 10px 0 6px; }}")
        self.projects.setCursor(Qt.CursorShape.PointingHandCursor)
        self.projects.clicked.connect(self.projectsRequested)
        lay.addWidget(self.projects)
        lay.addWidget(W.divider(True, 20))

        self.title = TitleEdit()
        self.title.editingFinished.connect(self._title_done)
        lay.addWidget(self.title)

        self.save_icon = QLabel()
        self.save_icon.setFixedSize(14, 14)
        self.save_label = W.label(SAVE_TEXT["saved"], tokens.TYPE_SIZE["body"], 400, "text.secondary")
        save_box = QHBoxLayout()
        save_box.setSpacing(6)
        save_box.addWidget(self.save_icon)
        save_box.addWidget(self.save_label)
        lay.addLayout(save_box)

        lay.addSpacing(12)
        self.undo = W.icon_button("undo", "Undo (Ctrl/Cmd+Z)")
        self.redo = W.icon_button("redo", "Redo (Ctrl/Cmd+Shift+Z)")
        self.undo.clicked.connect(self.undoRequested)
        self.redo.clicked.connect(self.redoRequested)
        undo_box = QHBoxLayout()
        undo_box.setSpacing(2)
        undo_box.addWidget(self.undo)
        undo_box.addWidget(self.redo)
        lay.addLayout(undo_box)

        lay.addStretch(1)
        self.aspect = W.Segmented(ASPECT_OPTIONS, "original", height=32)
        self.aspect.setAccessibleName("Aspect preset")
        self.aspect.changed.connect(self.aspectChosen)
        lay.addWidget(self.aspect)

        self.help = QPushButton("?")
        self.help.setFixedSize(32, 32)
        self.help.setToolTip("ផ្លូវកាត់ក្តារចុច (Shortcuts) · ?")
        self.help.setAccessibleName("Keyboard shortcuts")
        self.help.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
        self.help.setStyleSheet(f"QPushButton {{ border: 1px solid {C('border.default')};"
                                f" border-radius: {tokens.RADIUS['control']}px; background: transparent;"
                                f" color: {C('text.icon')}; padding: 0; min-height: 32px; }}"
                                f"QPushButton:hover {{ background: {C('bg.hover')}; }}")
        self.help.clicked.connect(self.shortcutsRequested)
        lay.addWidget(self.help)

        self.export = W.primary_button("នាំចេញ (Export)")
        self.export.setIcon(icons.icon("export", "#FFFFFF", 15, disabled_color=C("text.tertiary")))
        self.export.setIconSize(QSize(15, 15))
        self.export.setStyleSheet("QPushButton { padding: 0 14px; }")
        self.export.setToolTip("នាំចេញ (Export) · Ctrl/⌘+E")
        self.export.clicked.connect(self.exportRequested)
        lay.addWidget(self.export)

        self._save_state = "saved"
        self.set_save_state("saved")
        self.set_undo_state(False, False)

    def retheme(self) -> None:
        self.setStyleSheet(f"#TopBar {{ background: {C('bg.surface')}; border: none;"
                           f" border-bottom: 1px solid {C('border.default')}; }}")
        self.projects.setIcon(icons.icon("back", C("text.icon"), 16))
        self.projects.setStyleSheet(f"QPushButton {{ color: {C('text.icon')}; padding: 0 10px 0 6px; }}")
        self.help.setStyleSheet(f"QPushButton {{ border: 1px solid {C('border.default')};"
                                f" border-radius: {tokens.RADIUS['control']}px; background: transparent;"
                                f" color: {C('text.icon')}; padding: 0; min-height: 32px; }}"
                                f"QPushButton:hover {{ background: {C('bg.hover')}; }}")
        self.export.setIcon(icons.icon("export", tokens.accent_on_color(), 15, disabled_color=C("text.tertiary")))
        self.set_save_state(self._save_state)

    # updates from the document ------------------------------------------
    def set_title(self, text: str) -> None:
        if not self.title.hasFocus() and self.title.text() != text:
            self.title.setText(text)
            self.title.setCursorPosition(0)

    def set_save_state(self, state: str) -> None:
        self._save_state = state
        self.save_label.setText(SAVE_TEXT.get(state, SAVE_TEXT["saved"]))
        if state == "saved":
            self.save_icon.setPixmap(icons.pixmap("check", C("status.ready.dot"), 14))
            self.save_label.setStyleSheet(f"color: {C('text.secondary')}; background: transparent;")
        elif state == "failed":
            self.save_icon.clear()
            self.save_label.setStyleSheet(f"color: {C('status.error.fg')}; background: transparent;")
        else:
            self.save_icon.clear()
            self.save_label.setStyleSheet(f"color: {C('text.secondary')}; background: transparent;")

    def set_undo_state(self, can_undo: bool, can_redo: bool, undo_label: str = "",
                       redo_label: str = "") -> None:
        self.undo.setEnabled(can_undo)
        self.redo.setEnabled(can_redo)
        self.undo.setToolTip(f"Undo {undo_label} (Ctrl/Cmd+Z)".replace("  ", " "))
        self.redo.setToolTip(f"Redo {redo_label} (Ctrl/Cmd+Shift+Z)".replace("  ", " "))

    def _title_done(self) -> None:
        self.titleEdited.emit(self.title.text())
        self.title.clearFocus()
