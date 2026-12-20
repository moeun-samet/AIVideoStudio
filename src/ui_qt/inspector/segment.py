"""
Segment inspector (design editor-03, plan 4.3; P3-2): shown while one segment is selected (its
voice or subtitle clip on the timeline, or its row in the Script panel).

Header "ឃ្លា #3 (Segment)" with the status pill. The Khmer text (15 px, line height 1.75);
voice and speed side by side; start, end and audio length tiles; the timing policy
(Fit to slot / Push next / Allow overlap); play and Regenerate. Esc in the text leaves it
(`leaveRequested`); the editor puts the focus back where editing started.

The widget only reports what the user asked for (signals); the editor turns each into one
undo step and calls `update_segment` again with the new project.
"""
from typing import Any, Dict, Optional

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QMenu, QScrollArea, QSizePolicy,
                               QSlider, QVBoxLayout, QWidget)

from src.core import segment_status as ss
from src.core import timecode
from src.core.timeline import Project, TimelineError
from src.ui_qt import widgets as W
from src.ui_qt.inspector.multi import DEFAULT_VOICE, POLICIES, SPEED_MAX, SPEED_MIN, VOICES
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, icons, tokens

C = tokens.color
FIELD_H = 32
BUTTON_H = 36
GENERATING = "generating"
OVERFLOW = "overflow"

STATUS_TITLE = {
    ss.READY: "រួចរាល់ (Ready)",
    ss.STALE: "ត្រូវផលិតឡើងវិញ (Stale)",
    ss.DRAFT: "ព្រាង (Draft)",
    ss.ERROR: "បរាជ័យ (Error)",
    OVERFLOW: "លើសពេល (Overflow)",
    GENERATING: "កំពុងផលិត (Generating)",
}
TEXT_LABEL = "អត្ថបទ (Text)"
VOICE_LABEL = "សំឡេង (Voice)"
SPEED_LABEL = "ល្បឿន (Speed)"
TIMING_LABEL = "ពេលសំឡេងវែងជាងចន្លោះ (Timing)"
START_LABEL, END_LABEL, AUDIO_LABEL = "ចាប់ផ្តើម", "បញ្ចប់", "សំឡេង"
REGENERATE_TEXT = "ផលិតសំឡេងឡើងវិញ (Regenerate)"
STALE_HINT = "អត្ថបទបានកែ · សំឡេងចាស់ត្រូវផលិតឡើងវិញ"
CANCEL_TIP = "ចុចដើម្បីបោះបង់ (Cancel)"
SPLIT_HERE_TEXT = "បំបែកឃ្លាត្រង់នេះ (Split here)"
SUB_TEXT_LABEL = "អក្សររត់ផ្ទាល់ខ្លួន (Subtitle text)"


def overflow_hint(over_us: int) -> str:
    return f"សំឡេងវែងជាងចន្លោះ +{over_us / 1_000_000:.1f}s · សាក Push next ឬ Allow overlap"
GENERATE_TEXT = "ផលិតសំឡេង (Generate)"
DEFAULT_VOICE_TEXT = "លំនាំដើមគម្រោង (Project default)"
NO_VALUE = "—"


def segment_title(number: int) -> str:
    return f"ឃ្លា #{number} (Segment)"


def generating_title(progress: Optional[float]) -> str:
    return f"កំពុងផលិត {round(max(0.0, min(1.0, progress or 0.0)) * 100)}%"


def regenerating_text(progress: Optional[float]) -> str:
    return f"កំពុងផលិតឡើងវិញ… {round(max(0.0, min(1.0, progress or 0.0)) * 100)}%"


def seconds_text(us: Optional[int]) -> str:
    return NO_VALUE if us is None else f"{us / 1_000_000:.2f}s"


class InfoTile(QFrame):
    """Label 12 secondary over a mono value (plan 4.3 Stat tile, inspector size)."""

    def __init__(self, caption: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("InfoTile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(0)
        self.caption = W.label(caption, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.value = W.label(NO_VALUE, tokens.TYPE_SIZE["meta"], 400, "text.primary", mono=True)
        lay.addWidget(self.caption)
        lay.addWidget(self.value)
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(f"#InfoTile {{ background: {C('bg.surface')}; border: 1px solid"
                           f" {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; }}")

    def set_value(self, text: str) -> None:
        self.value.setText(text)


class SegmentInspector(Panel):
    textChanged = Signal(str, str)        # segment id, text
    voiceChosen = Signal(str, object)     # segment id, voice dict or None (project default)
    speedChanged = Signal(str, float)     # while dragging too (the editor coalesces)
    policyChosen = Signal(str, str)
    playRequested = Signal(str)
    regenerateRequested = Signal(str)
    cancelRequested = Signal(str)         # the progress button clicked while generating
    leaveRequested = Signal()             # Esc in the text
    splitRequested = Signal(str, int)     # segment id, text position: "Split here" (P3-6)
    subtitleTextChanged = Signal(str, str)   # segment id, the subtitle's own text (P4-4)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(segment_title(1), "", parent)
        self.segment_id: Optional[str] = None
        self.status = ss.DRAFT
        self._syncing = False
        self.pill = W.StatusPill("", ss.DRAFT)
        self.header.layout_.insertWidget(1, self.pill)

        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        lay.addWidget(W.label(TEXT_LABEL, tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.text_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["inspector"])
        self.text_edit.setFixedHeight(128)
        self.text_edit.edited.connect(self._on_text)
        self.text_edit.installEventFilter(self)
        self.text_edit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.text_edit.customContextMenuRequested.connect(self._on_text_menu)
        lay.addWidget(self.text_edit)
        self.stale_hint = QWidget()
        hl = QHBoxLayout(self.stale_hint)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        self.stale_dot = QFrame()
        self.stale_dot.setFixedSize(6, 6)
        hl.addWidget(self.stale_dot)
        self.stale_text = W.label(STALE_HINT, tokens.TYPE_SIZE["meta"], 400, "status.stale.fg")
        hl.addWidget(self.stale_text, 1)
        self.stale_hint.hide()
        lay.addWidget(self.stale_hint)
        # the subtitle's own text, when it is unlinked from the narration (P4-4)
        self.sub_text_box = QWidget()
        sl = QVBoxLayout(self.sub_text_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(4)
        sl.addWidget(W.label(SUB_TEXT_LABEL, tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.sub_text_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["inspector"])
        self.sub_text_edit.setFixedHeight(84)
        self.sub_text_edit.edited.connect(
            lambda t: None if self._syncing or not self.segment_id else self.subtitleTextChanged.emit(self.segment_id, t))
        sl.addWidget(self.sub_text_edit)
        self.sub_text_box.hide()
        lay.addWidget(self.sub_text_box)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.addWidget(W.label(VOICE_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"), 0, 0)
        grid.addWidget(W.label(SPEED_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"), 0, 1)
        self.voice = QComboBox()
        self.voice.setFixedHeight(FIELD_H)
        self.voice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.voice.setMinimumContentsLength(6)
        self.voice.currentIndexChanged.connect(self._on_voice)
        grid.addWidget(self.voice, 1, 0)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(SPEED_MIN, SPEED_MAX)
        self.speed.setAccessibleName("Speed")
        self.speed.setFixedHeight(FIELD_H)
        self.speed_value = W.label("1.00×", tokens.TYPE_SIZE["meta"], 400, "text.primary", mono=True)
        self.speed.valueChanged.connect(self._on_speed)
        srow.addWidget(self.speed, 1)
        srow.addWidget(self.speed_value)
        grid.addLayout(srow, 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.start_tile, self.end_tile, self.audio_tile = (InfoTile(START_LABEL), InfoTile(END_LABEL),
                                                           InfoTile(AUDIO_LABEL))
        for t in (self.start_tile, self.end_tile, self.audio_tile):
            tiles.addWidget(t, 1)
        lay.addLayout(tiles)

        lay.addWidget(W.label(TIMING_LABEL, tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.policy = W.Segmented(POLICIES, height=32, pad=4)
        for v, _t in POLICIES:                 # 12 px, as drawn: three fit in 288 px
            b = self.policy.button(v)
            b.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"]))
            b.setMinimumWidth(0)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.policy.changed.connect(lambda v: None if self._syncing or not self.segment_id
                                    else self.policyChosen.emit(self.segment_id, v))
        lay.addWidget(self.policy)
        self.overflow_hint = W.label("", tokens.TYPE_SIZE["meta"], 400, "status.error.fg")
        self.overflow_hint.setWordWrap(True)
        self.overflow_hint.hide()
        lay.addWidget(self.overflow_hint)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.play = W.icon_button("play", "ស្តាប់ឃ្លានេះ (Play segment)", size=BUTTON_H, icon_px=12,
                                  color="text.primary")
        self.play.clicked.connect(lambda: self.segment_id and self.playRequested.emit(self.segment_id))
        self.regenerate = W.ProgressButton(REGENERATE_TEXT, height=BUTTON_H)
        self.regenerate.setObjectName("RegenerateButton")
        self.regenerate.clicked.connect(self._on_regenerate)
        actions.addWidget(self.play)
        actions.addWidget(self.regenerate, 1)
        lay.addLayout(actions)
        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.retheme()

    def retheme(self) -> None:
        self.play.setStyleSheet(f"QToolButton {{ background: {C('bg.surface')}; border: 1px solid"
                                f" {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; }}"
                                f"QToolButton:hover {{ background: {C('bg.hover')}; }}")
        self.play.setIcon(icons.icon("play", C("text.primary"), 12, disabled_color=C("text.disabled")))
        self.regenerate.setStyleSheet("#RegenerateButton { border: none; background: transparent; }")
        self.regenerate.update()
        if hasattr(self, "stale_dot"):
            self.stale_dot.setStyleSheet(f"background: {C('status.stale.border')}; border-radius: 3px;")
        for t in (getattr(self, "start_tile", None), getattr(self, "end_tile", None), getattr(self, "audio_tile", None)):
            if t is not None:
                t.retheme()
        self.pill.retheme()

    # ------------------------------------------------------------------ user input
    def _on_text(self, text: str) -> None:
        if not self._syncing and self.segment_id:
            self.textChanged.emit(self.segment_id, text)

    def _on_voice(self, _i: int) -> None:
        if self._syncing or not self.segment_id:
            return
        data = self.voice.currentData()
        if data is None:
            return
        self.voiceChosen.emit(self.segment_id, None if data == DEFAULT_VOICE else dict(data))

    def _on_speed(self, value: int) -> None:
        self.speed_value.setText(f"{value / 100:.2f}×")
        if not self._syncing and self.segment_id:
            self.speedChanged.emit(self.segment_id, value / 100.0)

    def _on_regenerate(self) -> None:
        if not self.segment_id:
            return
        if self.status == GENERATING:
            self.cancelRequested.emit(self.segment_id)
        else:
            self.regenerateRequested.emit(self.segment_id)

    def text_menu(self) -> QMenu:
        """The text's own menu with "Split here" first: splits the segment at the caret."""
        menu = self.text_edit.createStandardContextMenu()
        caret = self.text_edit.textCursor().position()
        text = self.text_edit.toPlainText()
        act = QAction(SPLIT_HERE_TEXT, menu)
        act.setEnabled(bool(self.segment_id) and bool(text[:caret].strip()) and bool(text[caret:].strip()))
        act.triggered.connect(lambda: self.segment_id and self.splitRequested.emit(self.segment_id, caret))
        first = menu.actions()[0] if menu.actions() else None
        menu.insertAction(first, act)
        if first is not None:
            menu.insertSeparator(first)
        return menu

    def _on_text_menu(self, pos) -> None:
        cur = self.text_edit.cursorForPosition(pos)
        if not self.text_edit.textCursor().hasSelection():
            self.text_edit.setTextCursor(cur)  # right-click places the caret, as in any editor
        self.text_menu().exec(self.text_edit.viewport().mapToGlobal(pos))

    def begin_edit(self) -> None:
        """Enter on the segment: the caret goes to the end of its text."""
        self.text_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        cur = self.text_edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.text_edit.setTextCursor(cur)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.text_edit and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.text_edit.clearFocus()
            self.leaveRequested.emit()
            return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ model -> widgets
    def _fill_voices(self, voice: Optional[Dict[str, Any]]) -> None:
        self.voice.clear()
        self.voice.addItem(DEFAULT_VOICE_TEXT, DEFAULT_VOICE)
        for vid, label in VOICES:
            self.voice.addItem(label, {"engine": "edge", "voice_id": vid, "label": ""})
        if voice is None:
            self.voice.setCurrentIndex(0)
            return
        vid = voice.get("voice_id")
        engine = voice.get("engine", "edge")
        for i in range(1, self.voice.count()):
            d = self.voice.itemData(i)
            if d.get("voice_id") == vid and d.get("engine") == engine:
                self.voice.setCurrentIndex(i)
                return
        self.voice.addItem(str(voice.get("label") or vid or engine), dict(voice))   # a clone voice
        self.voice.setCurrentIndex(self.voice.count() - 1)

    def update_segment(self, p: Project, segment_id: str, view=None) -> bool:
        """Show a segment; `view` is its timeline voice view (status incl. overflow and
        generating, number). False when the segment is gone."""
        try:
            seg = p.segment_by_id(segment_id)
        except TimelineError:
            self.segment_id = None
            return False
        number = next((i for i, s in enumerate(p.segments, 1) if s.id == segment_id), 1)
        status = view.status if view is not None else ss.base_status(p, segment_id)
        self.segment_id = segment_id
        self.status = status
        self.header.title.setText(segment_title(number))
        progress = view.progress if view is not None else None
        self.pill.setText(generating_title(progress) if status == GENERATING
                          else STATUS_TITLE.get(status, STATUS_TITLE[ss.DRAFT]))
        self.pill.set_kind("error" if status == OVERFLOW else status)

        voice_clip = next((c for c in p.timeline.voice.clips if c.segment == segment_id), None)
        sub_clip = next((c for c in p.timeline.sub.clips if c.segment == segment_id), None)
        start = voice_clip.start_us if voice_clip is not None else (sub_clip.start_us if sub_clip else None)
        end = sub_clip.end_us if sub_clip is not None else (view.end_us if view is not None else None)
        take = p.takes.get(voice_clip.take) if voice_clip is not None and voice_clip.take else None
        default_speed = float(p.settings.get("default_speed", 1.0) or 1.0)
        speed = seg.speed if seg.speed is not None else default_speed
        locked = p.timeline.track("voice").locked

        self._syncing = True
        try:
            if self.text_edit.text() != seg.text:
                self.text_edit.set_text(seg.text)
            self._fill_voices(seg.voice)
            self.speed.setValue(round(float(speed) * 100))
            self.speed_value.setText(f"{float(speed):.2f}×")
            self.policy.set_value(seg.timing_policy or p.settings.get("timing_policy", "fit"))
            own = sub_clip.text_override if sub_clip is not None else None
            self.sub_text_box.setVisible(own is not None)
            if own is not None and self.sub_text_edit.text() != own:
                self.sub_text_edit.set_text(own)
        finally:
            self._syncing = False
        self.start_tile.set_value(timecode.format_cc(start, always_cc=True) if start is not None else NO_VALUE)
        self.end_tile.set_value(timecode.format_cc(end, always_cc=True) if end is not None else NO_VALUE)
        over = (view.tail_end_us - view.end_us) if (view is not None and status == OVERFLOW
                                                    and view.tail_end_us is not None) else 0
        self.overflow_hint.setText(overflow_hint(over) if over > 0 else "")
        self.overflow_hint.setVisible(over > 0)
        heard = take is not None and status in (ss.READY, OVERFLOW)
        self.audio_tile.set_value(seconds_text(take.duration_us) if heard else NO_VALUE)
        # the stale hint: the text (or voice) changed since the take was made; also while the
        # new take is being made over an old one
        self.stale_hint.setVisible(status == ss.STALE or (status == GENERATING and voice_clip is not None
                                                          and voice_clip.take is not None))
        for w in (self.text_edit, self.voice, self.speed, self.policy):
            w.setEnabled(not locked)
        if status == GENERATING:
            self.regenerate.set_progress(progress or 0.0, regenerating_text(progress))
            self.regenerate.setToolTip(CANCEL_TIP)
        else:
            self.regenerate.set_idle(GENERATE_TEXT if status == ss.DRAFT else REGENERATE_TEXT)
            self.regenerate.setToolTip("R")
        self.regenerate.setEnabled(bool(seg.text.strip()) and not locked)
        self.play.setEnabled(bool(seg.text.strip()))
        return True
