"""Media panel (plan 4.1 editor-01, 4.3 "Media panel with items").

Empty: a dashed Import button, the formats hint and the three numbered step cards.
With media: one row per item (thumbnail 64x36, name, duration and resolution, status pill).
While the indexer makes the proxy, thumbnails and peaks the pill shows its progress; the
thumbnail is the sprite's first frame once it exists.
"""
import os
from typing import List, Optional

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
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
INDEXING_TEXT = "កំពុងរៀបចំ"            # + " 42%"
INDEX_FAILED_TEXT = "រៀបចំមិនបាន"
THUMB_W, THUMB_H = 64, 36


def pill_for(media: Media, state=None):
    """(text, kind, tooltip) of a media row's status pill; state is IndexController.state."""
    if state is not None and media.status == "ok":
        kind, value = state
        if kind == "indexing":
            return f"{INDEXING_TEXT} {int(float(value) * 100)}%", "generating", ""
        return INDEX_FAILED_TEXT, "error", str(value)
    text, kind = MEDIA_STATUS.get(media.status, MEDIA_STATUS["error"])
    return text, kind, ""


def thumb_pixmap(sprite, src_us: int = 0) -> QPixmap:
    """The sprite frame at src_us, fitted inside the 64x36 thumbnail (inside its 1 px border)."""
    w, h = THUMB_W - 2, THUMB_H - 2
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.black)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    cell = sprite.cell(src_us)
    painter.drawImage(QRect(0, 0, w, h), sprite.image, cell)
    painter.end()
    return pm


def media_meta(m: Media) -> str:
    parts = [timecode.format_cc(m.duration_us)]
    if m.video is not None and m.video.w:
        parts.append(f"{m.video.w}×{m.video.h}")
    return " · ".join(parts)


class StepCard(QFrame):
    def __init__(self, number: int, text: str, active: bool, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._active = active
        self.setObjectName("StepCard")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        badge = QLabel(str(number))
        badge.setFixedSize(22, 22)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 700))
        text_label = W.label(text, tokens.TYPE_SIZE["list"])
        text_label.setWordWrap(True)
        lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(text_label, 1)
        self.badge, self.text_label = badge, text_label
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(f"#StepCard {{ background: {C('bg.surface')}; border: 1px solid"
                           f" {C('border.default')}; border-radius: {tokens.RADIUS['card']}px; }}")
        bg, fg = (C("accent"), tokens.accent_on_color()) if self._active else (C("bg.active"), C("text.primary"))
        self.badge.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: {tokens.RADIUS['control']}px;")


class ImportButton(QPushButton):
    """40 h, dashed 1 px border.strong, radius 8, bg.surface, 600."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("នាំចូលវីដេអូ (Import)", parent)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(16, 16))
        self.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
        self.retheme()

    def retheme(self) -> None:
        self.setIcon(icons.icon("plus", C("text.primary"), 16))
        self.setStyleSheet(
            f"QPushButton {{ border: 1px dashed {C('border.strong')}; border-radius: {tokens.RADIUS['card']}px;"
            f" background: {C('bg.surface')}; color: {C('text.primary')}; min-height: 40px;"
            f" max-height: 40px; }}"
            f"QPushButton:hover {{ border-color: {C('accent')}; }}")


RELINK_TEXT = "រកឯកសារវិញ (Relink)"


class MediaRow(QFrame):
    useRequested = Signal(str)
    removeRequested = Signal(str)
    relinkRequested = Signal(str)

    def __init__(self, media: Media, parent: Optional[QWidget] = None, sprite=None, state=None, active: bool = False):
        super().__init__(parent)
        self.media_id = media.id
        self._active = active
        self.setObjectName("MediaRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(6)

        lay = QHBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        thumb = QLabel()
        thumb.setFixedSize(64, 36)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.name = W.elided_label(os.path.basename(media.path) or media.id, tokens.TYPE_SIZE["body"], 600)
        self.name.setToolTip(media.path)
        self.meta = W.label(media_meta(media), tokens.TYPE_SIZE["meta"], 400, "text.secondary", mono=True)
        text.addWidget(self.name)
        text.addWidget(self.meta)
        self.thumb = thumb
        self.sprite = False                 # what the thumbnail shows (False: nothing yet)
        self.pill = W.StatusPill()
        lay.addWidget(thumb)
        lay.addLayout(text, 1)
        lay.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(lay)

        # Action row: Active badge when live on Timeline, or 1-click "ប្រើវីដេអូនេះ" + "លុប" when inactive
        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 0, 0, 0)
        act_row.setSpacing(6)
        self.active_badge = QLabel("កំពុងប្រើលើ Timeline")
        self.active_badge.setFont(fonts.ui_font(11, 600))
        act_row.addWidget(self.active_badge)

        self.use_btn = QPushButton("ប្រើវីដេអូនេះ (Switch)")
        self.use_btn.setFixedHeight(24)
        self.use_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.use_btn.setFont(fonts.ui_font(11, 600))
        self.use_btn.setToolTip("ប្តូរវីដេអូលើ Timeline និង Preview មកប្រើវីដេអូនេះ")
        self.use_btn.clicked.connect(lambda: self.useRequested.emit(self.media_id))
        act_row.addWidget(self.use_btn)

        act_row.addStretch(1)

        self.remove_btn = QPushButton("លុប")
        self.remove_btn.setFixedHeight(24)
        self.remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_btn.setFont(fonts.ui_font(11, 500))
        self.remove_btn.setToolTip("លុបវីដេអូនេះចេញពីបញ្ជីមេឌៀ")
        self.remove_btn.clicked.connect(lambda: self.removeRequested.emit(self.media_id))
        act_row.addWidget(self.remove_btn)
        self.relink_btn = QPushButton(RELINK_TEXT)
        self.relink_btn.setFixedHeight(24)
        self.relink_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.relink_btn.setFont(fonts.ui_font(11, 600))
        self.relink_btn.clicked.connect(lambda: self.relinkRequested.emit(self.media_id))
        self.relink_btn.hide()
        act_row.insertWidget(0, self.relink_btn)
        outer.addLayout(act_row)

        self.retheme()
        self.set_state(media, sprite, state, active=active)

    def mouseDoubleClickEvent(self, event) -> None:
        if not self._active and event.button() == Qt.MouseButton.LeftButton:
            self.useRequested.emit(self.media_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _apply_row_style(self) -> None:
        if self._active:
            self.setStyleSheet(
                f"#MediaRow {{ background: {C('accent.soft.bg')}; border: none;"
                f" border-left: 3px solid {C('accent')}; border-bottom: 1px solid {C('border.subtle')}; }}"
            )
            self.thumb.setStyleSheet(
                f"background: {C('bg.timeline')}; border: 1.5px solid {C('accent')};"
                f" border-radius: {tokens.RADIUS['clip']}px;"
            )
        else:
            self.setStyleSheet(
                f"#MediaRow {{ background: transparent; border: none;"
                f" border-left: 3px solid transparent; border-bottom: 1px solid {C('border.subtle')}; }}"
                f"#MediaRow:hover {{ background: {C('bg.hover')}; }}"
            )
            self.thumb.setStyleSheet(
                f"background: {C('bg.timeline')}; border: 1px solid {C('border.default')};"
                f" border-radius: {tokens.RADIUS['clip']}px;"
            )
        self.active_badge.setStyleSheet(
            f"color: {C('accent.link')}; background: transparent; padding: 0 2px;"
        )
        primary = (
            f"QPushButton {{ background: {C('accent')}; color: {tokens.accent_on_color()};"
            f" border: none; border-radius: {tokens.RADIUS['control']}px; padding: 0 10px;"
            f" min-height: 24px; max-height: 24px; }}"
            f"QPushButton:hover {{ background: {C('accent.hover')}; }}"
        )
        self.use_btn.setStyleSheet(primary)
        self.relink_btn.setStyleSheet(primary)
        self.remove_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C('text.secondary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0 8px; min-height: 24px; max-height: 24px; }}"
            f"QPushButton:hover {{ color: {C('danger.fg')}; border-color: {C('danger.border')};"
            f" background: {C('toast.error.bg')}; }}"
        )

    def retheme(self) -> None:
        self._apply_row_style()

    def set_state(self, media: Media, sprite=None, state=None, active: Optional[bool] = None) -> None:
        if active is not None and active != self._active:
            self._active = bool(active)
            self._apply_row_style()
        self.active_badge.setVisible(self._active)
        self.use_btn.setVisible(not self._active and media.status == "ok")
        self.relink_btn.setVisible(media.status == "missing")
        self.remove_btn.setVisible(not self._active)
        text, kind, tip = pill_for(media, state)
        self.pill.setText(text)
        self.pill.set_kind(kind)
        self.pill.setToolTip(tip)
        if sprite is not self.sprite:
            self.thumb.setPixmap(thumb_pixmap(sprite) if sprite is not None
                                 else icons.pixmap("film", C("text.tertiary"), 16))
            self.sprite = sprite


class MediaPanel(Panel):
    importRequested = Signal()
    replaceRequested = Signal()
    useMediaRequested = Signal(str)
    removeMediaRequested = Signal(str)
    relinkMediaRequested = Signal(str)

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
        top.setContentsMargins(12, 10, 12, 10)
        top.setSpacing(6)
        self.replace_button = W.primary_button("ប្តូរវីដេអូ (Replace)", height=32)
        self.replace_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.replace_button.setToolTip("ជ្រើសវីដេអូថ្មីមកជំនួសលើ Timeline និង Preview ភ្លាមៗ")
        self.replace_button.clicked.connect(self.replaceRequested)
        top.addWidget(self.replace_button, 1)

        self.add_button = W.secondary_button("+ នាំចូល", height=32)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.setToolTip("បន្ថែមវីដេអូចូលក្នុងបញ្ជីមេឌៀ")
        self.add_button.clicked.connect(self.importRequested)
        top.addWidget(self.add_button)
        self.rows_layout.addLayout(top)
        self.rows: List[MediaRow] = []
        self.rows_layout.addStretch(1)
        self.list_area.setWidget(holder)
        outer.addWidget(self.list_area)
        self.list_area.hide()
        self._assets, self._state, self._media = None, (lambda _media_id: None), {}
        self._active_media_id: Optional[str] = None

    def update_project(self, p: Project, assets=None, state=lambda media_id: None) -> None:
        """Rows for the project's media; `assets` gives thumbnails, `state` indexing progress."""
        from src.core import timeline as _tl

        self._assets, self._state = assets, state
        self._media = {m.id: m for m in p.media}
        primary = _tl.primary_media(p)
        self._active_media_id = primary.id if primary is not None else None
        self.header.set_meta(f"{len(p.media)} ឯកសារ")
        empty = not p.media
        self.empty.setVisible(empty)
        self.list_area.setVisible(not empty)
        if [r.media_id for r in self.rows] != [m.id for m in p.media]:
            for r in self.rows:
                self.rows_layout.removeWidget(r)
                r.deleteLater()
            self.rows = []
            for i, m in enumerate(p.media):
                row = MediaRow(m, active=(m.id == self._active_media_id))
                row.useRequested.connect(self.useMediaRequested)
                row.removeRequested.connect(self.removeMediaRequested)
                row.relinkRequested.connect(self.relinkMediaRequested)
                self.rows_layout.insertWidget(1 + i, row)
                self.rows.append(row)
        for row in self.rows:
            self.update_row(row.media_id)

    def update_row(self, media_id: str) -> None:
        media = self._media.get(media_id)
        row = next((r for r in self.rows if r.media_id == media_id), None)
        if media is None or row is None:
            return
        sprite = self._assets.sprite(media) if self._assets is not None else None
        row.set_state(media, sprite, self._state(media_id), active=(media_id == self._active_media_id))
