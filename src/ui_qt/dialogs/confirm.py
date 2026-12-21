"""Yes / No question in the app's fonts (Khmer shapes wrongly in the native box font)."""
from typing import Optional

from PySide6.QtWidgets import QMessageBox, QWidget

from src.ui_qt.theme import fonts, tokens


def ask_yes_no(parent: Optional[QWidget], title: str, text: str) -> bool:
    box = QMessageBox(QMessageBox.Icon.Question, title, text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    font = fonts.ui_font(tokens.TYPE_SIZE["body"], 400)
    box.setFont(font)
    for child in box.findChildren(QWidget):
        child.setFont(font)
    return box.exec() == QMessageBox.StandardButton.Yes
