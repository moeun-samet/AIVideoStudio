"""Project inspector (plan 4.1 editor-01): length, canvas size, default voice and speed,
original audio, the 2x2 segment-status tiles and a hint."""
from typing import Dict, Optional

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout,
                               QWidget)

from src.core import segment_status, timecode, timeline
from src.core.timeline import Project
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import tokens
from src.ui_qt import widgets as W

C = tokens.color

VOICE_LABELS = {"piseth": "ពិសិដ្ឋ", "sreymom": "ស្រីមុំ"}
TILES = (
    (segment_status.READY, "រួចរាល់ (Ready)", "status.ready.wave"),
    (segment_status.STALE, "ត្រូវផលិតឡើងវិញ", "status.stale.fg"),
    (segment_status.DRAFT, "ព្រាង (Draft)", "status.draft.fg"),
    (segment_status.ERROR, "បញ្ហា (Error/Overflow)", "status.error.fg"),
)
HINT = "ជ្រើសរើសឃ្លា ឬឃ្លីបនៅលើ Timeline ដើម្បីកែលម្អិត។"


def voice_text(p: Project) -> str:
    v = p.settings.get("default_voice") or {}
    name = v.get("label") or VOICE_LABELS.get(v.get("voice_id", ""), v.get("voice_id") or "—")
    speed = float(p.settings.get("default_speed", 1.0) or 1.0)
    return f"{name} · {speed:.2f}×"


def orig_audio_text(p: Project) -> str:
    t = p.timeline.track("orig_audio")
    if t.muted:
        return "បិទ (Muted)"
    pct = f"{round(t.gain * 100)}%"
    return f"Duck {pct}" if (t.duck or {}).get("enabled") else pct


def size_text(p: Project) -> str:
    if not p.media:
        return "—"
    c = p.settings.get("canvas") or {}
    return f"{c.get('w')}×{c.get('h')}" if c.get("w") else "—"


class InfoRow(QWidget):
    def __init__(self, caption: str, mono: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(W.label(caption, tokens.TYPE_SIZE["body"], 400, "text.secondary"))
        lay.addStretch(1)
        self.value: QLabel = W.label("", tokens.TYPE_SIZE["body"], 400, "text.primary", mono=mono)
        lay.addWidget(self.value)


CATEGORY_LABEL = "ប្រភេទ (Category)"
VOICE_BOOST_LABEL = "កម្រិតសំឡេងអត្ថាធិប្បាយ"
VOICE_BOOST_TEXT = {1.0: "ធម្មតា (100%)", 1.25: "ខ្លាំង (125%)", 1.5: "ខ្លាំងបំផុត (150%)"}
FIELD_H = 32


class ProjectInspector(Panel):
    goalChanged = Signal(str)
    categoryChanged = Signal(str)
    voiceBoostChanged = Signal(float)
    issuesRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("គម្រោង (Project)", "", parent)
        self._syncing = False
        self.header.meta.hide()
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        lay.addWidget(W.label("គម្រោង (Project)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.length = InfoRow("រយៈពេល", mono=True)
        self.size = InfoRow("ទំហំ")
        self.voice = InfoRow("សំឡេងលំនាំដើម")
        self.orig = InfoRow("សំឡេងដើម")
        for row in (self.length, self.size, self.voice, self.orig):
            lay.addWidget(row)
        # Category and narration level: the CTk Studio's category box and voice boost (P5-5)
        grid_opts = QGridLayout()
        grid_opts.setContentsMargins(0, 4, 0, 0)
        grid_opts.setHorizontalSpacing(8)
        grid_opts.setVerticalSpacing(4)
        grid_opts.addWidget(W.label(CATEGORY_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"), 0, 0)
        grid_opts.addWidget(W.label(VOICE_BOOST_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"), 0, 1)
        self.category = QComboBox()
        self.category.setFixedHeight(FIELD_H)
        for name in timeline.CATEGORIES:
            self.category.addItem(name, name)
        self.category.activated.connect(lambda _i: self._emit_category())
        grid_opts.addWidget(self.category, 1, 0)
        self.voice_boost = QComboBox()
        self.voice_boost.setFixedHeight(FIELD_H)
        for boost in timeline.VOICE_BOOSTS:
            self.voice_boost.addItem(VOICE_BOOST_TEXT[boost], boost)
        self.voice_boost.activated.connect(lambda _i: self._emit_voice_boost())
        grid_opts.addWidget(self.voice_boost, 1, 1)
        grid_opts.setColumnStretch(0, 1)
        grid_opts.setColumnStretch(1, 1)
        lay.addLayout(grid_opts)
        lay.addSpacing(2)
        lay.addWidget(W.divider(False))
        lay.addSpacing(2)
        lay.addWidget(W.label("គោលបំណងនៃវីដេអូ (Video Goal)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.goal_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.goal_edit.setPlaceholderText("បញ្ចូលគោលដៅវីដេអូ ដើម្បីឱ្យ AI សរសេរស្គ្រីបបានច្បាស់...")
        self.goal_edit.setFixedHeight(64)
        self.goal_edit.edited.connect(self._on_goal_edited)
        lay.addWidget(self.goal_edit)
        lay.addSpacing(2)
        lay.addWidget(W.divider(False))
        lay.addSpacing(2)
        lay.addWidget(W.label("ស្ថានភាពឃ្លា (Segments)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self.tiles: Dict[str, W.StatTile] = {}
        for i, (key, caption, color) in enumerate(TILES):
            tile = W.StatTile(caption, "0", color)
            grid.addWidget(tile, i // 2, i % 2)
            self.tiles[key] = tile
            if key == segment_status.ERROR:              # the Issues popover (P3-4)
                tile.setCursor(Qt.CursorShape.PointingHandCursor)
                tile.setToolTip("បញ្ហា (Issues)")
                tile.installEventFilter(self)
        lay.addLayout(grid)
        self.hint = W.label(HINT, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.tiles.get(segment_status.ERROR) and event.type() == QEvent.Type.MouseButtonRelease:
            self.issuesRequested.emit()
            return True
        return super().eventFilter(obj, event)

    def _emit_category(self) -> None:
        if not self._syncing:
            self.categoryChanged.emit(str(self.category.currentData()))

    def _emit_voice_boost(self) -> None:
        if not self._syncing:
            self.voiceBoostChanged.emit(float(self.voice_boost.currentData()))

    def _on_goal_edited(self, text: str) -> None:
        if not self._syncing:
            self.goalChanged.emit(text)

    def update_project(self, p: Project, overflow: int = 0) -> None:
        """`overflow`: ready segments whose audio runs past their slot (from the timeline
        layout); they count under បញ្ហា (Error/Overflow), not Ready."""
        self.length.value.setText(timecode.format_cc(timeline.timeline_length(p), always_cc=True))
        self.size.value.setText(size_text(p))
        self.voice.value.setText(voice_text(p))
        self.orig.value.setText(orig_audio_text(p))
        goal = str((p.generation or {}).get("goal") or "")
        self._syncing = True
        try:
            cat = p.category or "General"
            if self.category.findData(cat) < 0:             # a category from an older Library
                self.category.addItem(cat, cat)
            self.category.setCurrentIndex(self.category.findData(cat))
            boost = round(float((p.export or {}).get("voice_boost", 1.0)), 2)
            i = self.voice_boost.findData(boost)
            self.voice_boost.setCurrentIndex(i if i >= 0 else 0)
            if self.goal_edit.text() != goal:
                self.goal_edit.set_text(goal)
        finally:
            self._syncing = False
        counts = segment_status.status_counts(p)
        overflow = min(overflow, counts[segment_status.READY])
        counts[segment_status.READY] -= overflow
        counts[segment_status.ERROR] += overflow
        for key, n in counts.items():
            self.tiles[key].set_value(str(n))
