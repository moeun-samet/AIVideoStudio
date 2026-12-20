"""
Video ready dialog (editor-07b, plan P5-2): a green check, "វីដេអូរួចរាល់ហើយ (Video ready)", a
file card (96x54 thumbnail, name, "04:21 · 1920×1080 · 62.8 MB · + SRT", time taken) and
Open video / Open folder / Close.
"""
import os
from typing import Callable, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from src.ui_qt import widgets as W
from src.ui_qt.dialogs.export import clock
from src.ui_qt.dialogs.relink import size_text
from src.ui_qt.theme import tokens
from src.utils import platform_utils

C = tokens.color
WIDTH = 480
TITLE = "វីដេអូរួចរាល់ហើយ (Video ready)"
OPEN_TEXT = "បើកវីដេអូ (Open video)"
FOLDER_TEXT = "បើក Folder"
CLOSE_TEXT = "បិទ (Close)"
THUMB = (96, 54)


def info_line(duration_s: float, size: Optional[Tuple[int, int]], size_bytes: int, srt: bool) -> str:
    """"04:21 · 1920×1080 · 62.8 MB · + SRT"."""
    parts = [clock(duration_s)]
    if size and size[0] and size[1]:
        parts.append(f"{size[0]}×{size[1]}")
    if size_bytes > 0:
        parts.append(size_text(size_bytes))
    if srt:
        parts.append("+ SRT")
    return " · ".join(parts)


def took_text(seconds: float) -> str:
    """"ចំណាយពេល 1 នាទី 52 វិនាទី"."""
    s = max(0, int(round(seconds)))
    m, sec = divmod(s, 60)
    return f"ចំណាយពេល {m} នាទី {sec} វិនាទី" if m else f"ចំណាយពេល {sec} វិនាទី"


class CheckBadge(QWidget):
    """56 px green circle with a check."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(56, 56)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#14361F"))
        p.drawEllipse(QRectF(0, 0, 56, 56))
        pen = QPen(QColor("#4ADE80"), 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(17, 28), QPointF(25, 36), QPointF(39, 21)])
        p.end()


class VideoReadyDialog(QDialog):
    def __init__(self, output: str, duration_s: float, size: Optional[Tuple[int, int]] = None,
                 srt_path: Optional[str] = None, took_s: float = 0.0, thumbnail: Optional[str] = None,
                 opener: Callable[[str], bool] = platform_utils.open_path,
                 revealer: Callable[[str], bool] = platform_utils.reveal_in_file_manager,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.output = output
        self._open, self._reveal = opener, revealer
        self.setObjectName("VideoReadyDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setFixedWidth(WIDTH)
        self.setStyleSheet(f"#VideoReadyDialog {{ background: {C('bg.surface')}; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 28, 28, 28)
        lay.setSpacing(14)
        lay.addWidget(CheckBadge(), 0, Qt.AlignmentFlag.AlignHCenter)
        title = W.label(TITLE, tokens.TYPE_SIZE["success_title"], 700)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)

        card = QFrame()
        card.setObjectName("ReadyCard")
        card.setStyleSheet(f"#ReadyCard {{ background: {C('bg.app')}; border: 1px solid {C('border.default')};"
                           f" border-radius: {tokens.RADIUS['card']}px; }}")
        row = QHBoxLayout(card)
        row.setContentsMargins(10, 10, 10, 10)
        row.setSpacing(12)
        self.thumb = QLabel()
        self.thumb.setFixedSize(*THUMB)
        self.thumb.setStyleSheet("background: #D5D9DF; border-radius: 4px;")
        pix = QPixmap(thumbnail) if thumbnail and os.path.isfile(thumbnail) else QPixmap()
        if not pix.isNull():
            self.thumb.setPixmap(pix.scaled(*THUMB, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                            Qt.TransformationMode.SmoothTransformation))
        row.addWidget(self.thumb)
        text = QVBoxLayout()
        text.setSpacing(2)
        try:
            size_bytes = os.path.getsize(output)
        except OSError:
            size_bytes = 0
        self.name_label = W.elided_label(os.path.basename(output), tokens.TYPE_SIZE["list"], 600)
        self.info_label = W.label(info_line(duration_s, size, size_bytes, bool(srt_path)),
                                  tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.took_label = W.label(took_text(took_s), tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        for w in (self.name_label, self.info_label, self.took_label):
            text.addWidget(w)
        row.addLayout(text, 1)
        lay.addWidget(card)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.open_btn = W.primary_button(OPEN_TEXT, height=38)
        self.open_btn.clicked.connect(self._open_video)
        self.folder_btn = W.secondary_button(FOLDER_TEXT, height=38)
        self.folder_btn.clicked.connect(self._open_folder)
        buttons.addWidget(self.open_btn, 1)
        buttons.addWidget(self.folder_btn, 1)
        lay.addLayout(buttons)
        self.close_btn = QPushButton(CLOSE_TEXT)
        self.close_btn.setFixedHeight(30)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet(f"QPushButton {{ border: none; background: transparent; color: {C('text.secondary')}; }}"
                                     f"QPushButton:hover {{ color: {C('text.primary')}; }}")
        self.close_btn.clicked.connect(self.accept)
        lay.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignHCenter)

    def _open_video(self) -> None:
        self._open(self.output)
        self.accept()

    def _open_folder(self) -> None:
        self._reveal(self.output)
