"""Media panel (plan 4.1 editor-01, 4.3 "Media panel with items").

Empty: a dashed Import button, the formats hint and the three numbered step cards.
With media: one row per item (thumbnail 64x36, name, duration and resolution, status pill).
Indexing progress (proxy, thumbnails, peaks) is added with the media indexer (P1-6).
"""
import os
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from src.core import timecode
from src.core.timeline import Media, Project
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, icons, tokens
from src.ui_qt import widgets as W

C = tokens.color

FORMATS_HINT = "មិនទាន់មានឯកសារនៅឡើយ។ MP4, MOV, MKV, WebM, AVI"
STEPS = ("នាំចូលវីដេអូថតអេក្រង់",
         "ប្រាប់ AI ពីប្រធានបទ ហើយចុច «បង្កើតស្គ្រីប»",
         "កែលើ Timeline រួចនាំចេញ")
MEDIA_STATUS = {"ok": ("រួចរាល់", "ready"), "missing": ("បាត់ឯកសារ", "error"),
                "error": ("អានមិនបាន", "error")}


def media_meta(m: Media) -> str:
    parts = [timecode.format_cc(m.duration_us)]
    if m.video is not None and m.video.w:
        parts.append(f"{m.video.w}×{m.video.h}")
    return " · ".join(parts)


class StepCard(QFrame):
    def __init__(self, number: int, text: str, active: bool, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("StepCard")
        self.setStyleSheet(f"#StepCard {{ background: {C('bg.surface')}; border: 1px solid"
                           f" {C('border.default')}; border-radius: {tokens.RADIUS['card']}px; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        badge = QLabel(str(number))
        badge.setFixedSize(22, 22)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 700))
        bg, fg = (C("accent"), "#FFFFFF") if active else (C("bg.active"), C("text.primary"))
        badge.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: {tokens.RADIUS['control']}px;")
        text_label = W.label(text, tokens.TYPE_SIZE["list"])
        text_label.setWordWrap(True)
        lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(text_label, 1)
        self.badge, self.text_label = badge, text_label


class ImportButton(QPushButton):
    """40 h, dashed 1 px border.strong, radius 8, bg.surface, 600."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("នាំចូលវីដេអូ (Import)", parent)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(icons.icon("plus", C("text.primary"), 16))
        self.setIconSize(QSize(16, 16))
        self.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
        self.setStyleSheet(
            f"QPushButton {{ border: 1px dashed {C('border.strong')}; border-radius: {tokens.RADIUS['card']}px;"
            f" background: {C('bg.surface')}; color: {C('text.primary')}; min-height: 40px;"
            f" max-height: 40px; }}"
            f"QPushButton:hover {{ border-color: {C('accent')}; }}")


class MediaRow(QFrame):
    def __init__(self, media: Media, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.media_id = media.id
        self.setObjectName("MediaRow")
        self.setStyleSheet(f"#MediaRow {{ border: none; border-bottom: 1px solid {C('border.subtle')}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(10)
        thumb = QLabel()
        thumb.setFixedSize(64, 36)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setPixmap(icons.pixmap("film", C("text.tertiary"), 16))
        thumb.setStyleSheet(f"background: {C('bg.timeline')}; border: 1px solid {C('border.default')};"
                            f" border-radius: {tokens.RADIUS['clip']}px;")
        text = QVBoxLayout()
        text.setSpacing(2)
        self.name = W.elided_label(os.path.basename(media.path) or media.id, tokens.TYPE_SIZE["body"], 600)
        self.name.setToolTip(media.path)
        self.meta = W.label(media_meta(media), tokens.TYPE_SIZE["meta"], 400, "text.secondary", mono=True)
        text.addWidget(self.name)
        text.addWidget(self.meta)
        status_text, kind = MEDIA_STATUS.get(media.status, MEDIA_STATUS["error"])
        self.pill = W.StatusPill(status_text, kind)
        lay.addWidget(thumb)
        lay.addLayout(text, 1)
        lay.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)


class MediaPanel(Panel):
    importRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("មេឌៀ (Media)", "0 ឯកសារ", parent)
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # empty state
        self.empty = QWidget()
        e = QVBoxLayout(self.empty)
        e.setContentsMargins(16, 16, 16, 16)
        e.setSpacing(12)
        self.import_button = ImportButton()
        self.import_button.clicked.connect(self.importRequested)
        e.addWidget(self.import_button)
        self.hint = W.label(FORMATS_HINT, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.hint.setWordWrap(True)
        e.addWidget(self.hint)
        e.addSpacing(8)
        steps_title = W.label("ជំហានចាប់ផ្តើម", tokens.TYPE_SIZE["meta"], 600, "text.secondary")
        e.addWidget(steps_title)
        steps = QVBoxLayout()
        steps.setSpacing(8)
        self.step_cards: List[StepCard] = []
        for i, text in enumerate(STEPS, 1):
            card = StepCard(i, text, active=(i == 1))
            steps.addWidget(card)
            self.step_cards.append(card)
        e.addLayout(steps)
        e.addStretch(1)
        outer.addWidget(self.empty)

        # list state
        self.list_area = QScrollArea()
        self.list_area.setWidgetResizable(True)
        self.list_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_area.setFrameShape(QFrame.Shape.NoFrame)
        self.list_area.setStyleSheet("QScrollArea { background: transparent; }")
        holder = QWidget()
        self.rows_layout = QVBoxLayout(holder)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(16, 12, 16, 12)
        self.add_button = W.secondary_button("នាំចូលវីដេអូ (Import)")
        self.add_button.setIcon(icons.icon("plus", C("text.primary"), 14))
        self.add_button.clicked.connect(self.importRequested)
        top.addWidget(self.add_button)
        top.addStretch(1)
        self.rows_layout.addLayout(top)
        self.rows: List[MediaRow] = []
        self.rows_layout.addStretch(1)
        self.list_area.setWidget(holder)
        outer.addWidget(self.list_area)
        self.list_area.hide()

    def update_project(self, p: Project) -> None:
        self.header.set_meta(f"{len(p.media)} ឯកសារ")
        empty = not p.media
        self.empty.setVisible(empty)
        self.list_area.setVisible(not empty)
        if [r.media_id for r in self.rows] == [m.id for m in p.media]:
            return
        for r in self.rows:
            self.rows_layout.removeWidget(r)
            r.deleteLater()
        self.rows = []
        for i, m in enumerate(p.media):
            row = MediaRow(m)
            self.rows_layout.insertWidget(1 + i, row)
            self.rows.append(row)
