"""
Video clip inspector (plan 4.1 editor-04, P2-3): shown while a video clip is selected on the
timeline. Header "Video clip B"; a 54 px thumbnail strip of the clip's footage; In / Out
source timecodes (mono, editable: Enter applies, Esc puts the value back); the duration; the
original-audio volume slider with its percentage; the Duck checkbox; Split and Delete.

The widget only reports what the user asked for (signals); the editor turns each into one
undo step, and calls `update_clip` again with the new project.
"""
from typing import Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QSlider,
                               QVBoxLayout, QWidget)

from src.core import timecode, timeline
from src.core.timeline import Project, VideoClip
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor
from src.ui_qt.timeline.model import clip_letter
from src.ui_qt import widgets as W

C = tokens.color
STRIP_H = 54
STRIP_GAP = 2
FIELD_H = 32
BUTTON_H = 34
DUCK_TEXT = "Duck ពេលមានសំឡេងអត្ថាធិប្បាយ"


def clip_title(p: Project, clip_id: str) -> str:
    clips = sorted(p.timeline.video.clips, key=lambda c: c.start_us)
    for i, c in enumerate(clips):
        if c.id == clip_id:
            return f"Video clip {clip_letter(i)}"
    return "Video clip"


class ThumbStrip(QWidget):
    """Thumbnails of the clip's source range from the indexer sprite, 2 px gaps, radius 6;
    bg.hover until the sprite exists."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(STRIP_H)
        self.sprite = None
        self.src_in_us = self.src_out_us = 0

    def set_range(self, sprite, src_in_us: int, src_out_us: int) -> None:
        self.sprite, self.src_in_us, self.src_out_us = sprite, int(src_in_us), int(src_out_us)
        self.update()

    def tiles(self):
        """(x, width, source µs) of each tile across the widget."""
        if self.sprite is None or self.width() <= 0:
            return []
        tw = self.height() * self.sprite.cell_w / max(1, self.sprite.cell_h)
        step = tw + STRIP_GAP
        n = max(1, int((self.width() + STRIP_GAP) // step))
        span = max(1, self.src_out_us - self.src_in_us)
        return [(i * step, min(tw, self.width() - i * step), self.src_in_us + span * i // n) for i in range(n)]

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(r, tokens.RADIUS["control"], tokens.RADIUS["control"])
        p.setClipPath(clip)
        p.fillRect(r, qcolor("bg.input"))
        tiles = self.tiles()
        if not tiles:
            p.fillRect(r, qcolor("bg.hover"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for x, w, src in tiles:
            cell = self.sprite.cell(src)
            source = QRectF(cell.x(), cell.y(), w * cell.height() / max(1.0, r.height()), cell.height())
            p.drawImage(QRectF(x, 0, w, r.height()), self.sprite.image, source)
        p.end()


class TimecodeField(QLineEdit):
    """MM:SS.cc, mono 13, 32 px. Enter emits `committed(µs)` for a valid value; an invalid
    value or Esc puts the shown value back."""
    committed = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(FIELD_H)
        self.setFont(fonts.mono_font(13))
        self.value_us = 0
        self.returnPressed.connect(self._commit)

    def set_value(self, us: int) -> None:
        """Show us, unless the user is typing a new value that is not applied yet."""
        self.value_us = int(us)
        if not self.isModified():
            self.setText(timecode.format_cc(us, always_cc=True))

    def revert(self) -> None:
        self.setText(timecode.format_cc(self.value_us, always_cc=True))

    def _commit(self) -> None:
        got = timecode.parse_input(self.text().strip())
        if got is None:
            self.revert()
            return
        self.setText(timecode.format_cc(got, always_cc=True))       # also clears isModified
        if got != self.value_us:
            self.committed.emit(got)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.revert()
            self.clearFocus()
            e.accept()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:
        self.revert()                     # only Enter applies
        super().focusOutEvent(e)


class VideoClipInspector(Panel):
    inChanged = Signal(str, int)          # clip id, new source in (µs)
    outChanged = Signal(str, int)         # clip id, new source out (µs)
    volumeChanged = Signal(float)         # original audio gain 0..1 (while dragging too)
    duckToggled = Signal(bool)
    splitRequested = Signal(str)
    deleteRequested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("Video clip", "", parent)
        self.header.meta.hide()
        self.clip_id = ""
        self._syncing = False
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        self.strip = ThumbStrip()
        lay.addWidget(self.strip)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.in_field, self.out_field = TimecodeField(), TimecodeField()
        self.in_field.setAccessibleName("In")
        self.out_field.setAccessibleName("Out")
        grid.addWidget(W.label("ចូល (In)", tokens.TYPE_SIZE["meta"], 400, "text.secondary"), 0, 0)
        grid.addWidget(W.label("ចេញ (Out)", tokens.TYPE_SIZE["meta"], 400, "text.secondary"), 0, 1)
        grid.addWidget(self.in_field, 1, 0)
        grid.addWidget(self.out_field, 1, 1)
        lay.addLayout(grid)
        self.in_field.committed.connect(lambda us: self.clip_id and self.inChanged.emit(self.clip_id, us))
        self.out_field.committed.connect(lambda us: self.clip_id and self.outChanged.emit(self.clip_id, us))

        row = QHBoxLayout()
        row.addWidget(W.label("រយៈពេល", tokens.TYPE_SIZE["body"], 400, "text.secondary"))
        row.addStretch(1)
        self.duration = W.label("", tokens.TYPE_SIZE["body"], 400, "text.primary", mono=True)
        row.addWidget(self.duration)
        lay.addLayout(row)

        vol = QVBoxLayout()
        vol.setSpacing(6)
        vol.addWidget(W.label("កម្រិតសំឡេងដើម (Volume)", tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        vrow = QHBoxLayout()
        vrow.setSpacing(8)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setAccessibleName("Original audio volume")
        self.volume_value = W.label("", tokens.TYPE_SIZE["body"], 400, "text.primary", mono=True)
        self.volume_value.setMinimumWidth(40)
        self.volume_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        vrow.addWidget(self.volume, 1)
        vrow.addWidget(self.volume_value)
        vol.addLayout(vrow)
        lay.addLayout(vol)
        self.volume.valueChanged.connect(self._on_volume)

        duck_row = QHBoxLayout()                                     # label left, box at the right edge
        self.duck_label = W.label(DUCK_TEXT, tokens.TYPE_SIZE["body"], 400, "text.icon")
        self.duck = QCheckBox()
        self.duck.setAccessibleName(DUCK_TEXT)
        self.duck_label.mousePressEvent = lambda _e: self.duck.isEnabled() and self.duck.toggle()
        duck_row.addWidget(self.duck_label)
        duck_row.addStretch(1)
        duck_row.addWidget(self.duck)
        lay.addLayout(duck_row)
        self.duck.toggled.connect(lambda on: None if self._syncing else self.duckToggled.emit(bool(on)))

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.split = W.secondary_button("បំបែក (Split)", height=BUTTON_H)
        self.delete = W.secondary_button("លុប (Delete)", height=BUTTON_H)
        self.delete.setProperty("variant", "danger")
        for b in (self.split, self.delete):
            b.setSizePolicy(W.expanding().horizontalPolicy(), b.sizePolicy().verticalPolicy())
            buttons.addWidget(b, 1)
        lay.addLayout(buttons)
        self.split.clicked.connect(lambda: self.clip_id and self.splitRequested.emit(self.clip_id))
        self.delete.clicked.connect(lambda: self.clip_id and self.deleteRequested.emit(self.clip_id))
        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _on_volume(self, value: int) -> None:
        self.volume_value.setText(f"{value}%")
        if not self._syncing:
            self.volumeChanged.emit(value / 100.0)

    def update_clip(self, p: Project, clip_id: str, playhead_us: int, sprite=None) -> bool:
        """Show clip_id; False (and nothing shown) when it is not a video clip of p."""
        try:
            _, c = p.clip_by_id(clip_id)
        except timeline.TimelineError:
            c = None
        if not isinstance(c, VideoClip):
            self.clip_id = ""
            return False
        self.clip_id = c.id
        self.header.title.setText(clip_title(p, c.id))
        self.strip.set_range(sprite, c.src_in_us, c.src_out_us)
        self.in_field.set_value(c.src_in_us)
        self.out_field.set_value(c.src_out_us)
        self.duration.setText(timecode.format_cc(c.src_out_us - c.src_in_us, always_cc=True))
        orig = p.timeline.track("orig_audio")
        locked = p.timeline.track("video").locked
        self._syncing = True
        try:
            self.volume.setValue(round(orig.gain * 100))
            self.volume_value.setText(f"{round(orig.gain * 100)}%")
            self.duck.setChecked(bool((orig.duck or {}).get("enabled")))
        finally:
            self._syncing = False
        for w in (self.in_field, self.out_field, self.delete):
            w.setEnabled(not locked)
        self.split.setEnabled(not locked and c.start_us < playhead_us < c.end_us)
        return True
