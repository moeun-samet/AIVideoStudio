"""
Multi-select inspector (plan 4.3, "items without a screen"; P2-5b): shown while two or more
clips are selected. The count, then, when segments are among them, the fields they share:
voice, speed and timing policy. A field whose value differs between the segments shows as
mixed ("—", no option chosen) until the user sets it for all of them. Delete removes the
whole selection.
"""
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QScrollArea, QSlider, QVBoxLayout, QWidget

from src.core import timeline
from src.core.timeline import Project
from src.ui_qt.inspector.project import VOICE_LABELS
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import tokens
from src.ui_qt import widgets as W

C = tokens.color
MIXED = "—"
DEFAULT_VOICE = "default"
VOICES = (("piseth", VOICE_LABELS["piseth"]), ("sreymom", VOICE_LABELS["sreymom"]))
POLICIES = (("fit", "Fit to slot"), ("push", "Push next"), ("overlap", "Allow overlap"))
SPEED_MIN, SPEED_MAX = 80, 150          # 0.80x .. 1.50x, as in the Voice panel


def count_text(n_video: int, n_segments: int) -> str:
    parts = []
    if n_video:
        parts.append(f"{n_video} ឃ្លីបវីដេអូ")
    if n_segments:
        parts.append(f"{n_segments} ឃ្លា")
    return " · ".join(parts)


def shared(values: List) -> Tuple[bool, object]:
    """(all equal, the value) for a field across segments."""
    first = values[0] if values else None
    same = all(v == first for v in values)
    return same, first


class MultiInspector(Panel):
    voiceChosen = Signal(object)          # dict for one voice, or None for the project default
    speedChanged = Signal(float)          # while dragging too (the editor coalesces)
    policyChosen = Signal(str)
    deleteRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("បានជ្រើសច្រើន (Selection)", "", parent)
        self.header.meta.show()
        self._syncing = False
        self.segment_ids: List[str] = []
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
        self.count = W.label("", tokens.TYPE_SIZE["body"], 400, "text.secondary")
        lay.addWidget(self.count)

        self.segment_box = QWidget()
        sl = QVBoxLayout(self.segment_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(12)
        sl.addWidget(W.label("សំឡេង (Voice)", tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        self.voice = QComboBox()
        self.voice.setFixedHeight(32)
        self.voice.addItem(MIXED, None)
        self.voice.addItem("លំនាំដើមគម្រោង (Project default)", DEFAULT_VOICE)
        for vid, label in VOICES:
            self.voice.addItem(label, vid)
        self.voice.currentIndexChanged.connect(self._on_voice)
        sl.addWidget(self.voice)

        sl.addWidget(W.label("ល្បឿន (Speed)", tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(SPEED_MIN, SPEED_MAX)
        self.speed.setSingleStep(1)
        self.speed.setAccessibleName("Speed")
        self.speed_value = W.label(MIXED, tokens.TYPE_SIZE["body"], 400, "text.primary", mono=True)
        self.speed_value.setMinimumWidth(48)
        self.speed_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        srow.addWidget(self.speed, 1)
        srow.addWidget(self.speed_value)
        sl.addLayout(srow)
        self.speed.valueChanged.connect(self._on_speed)

        sl.addWidget(W.label("ពេលវេលា (Timing)", tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        self.policy = W.Segmented(POLICIES, height=30)
        self.policy.changed.connect(lambda v: None if self._syncing else self.policyChosen.emit(v))
        sl.addWidget(self.policy)
        lay.addWidget(self.segment_box)

        self.delete = W.secondary_button("លុប (Delete)", height=34)
        self.delete.setProperty("variant", "danger")
        self.delete.clicked.connect(self.deleteRequested)
        lay.addWidget(self.delete)
        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------ user input
    def _on_voice(self, _i: int) -> None:
        if self._syncing:
            return
        vid = self.voice.currentData()
        if vid is None:                       # "—" is a display state, not a choice
            return
        self.voiceChosen.emit(None if vid == DEFAULT_VOICE else {"engine": "edge", "voice_id": vid, "label": ""})

    def _on_speed(self, value: int) -> None:
        self.speed_value.setText(f"{value / 100:.2f}×")
        if not self._syncing:
            self.speedChanged.emit(value / 100.0)

    def _clear_policy(self) -> None:
        g = self.policy.group
        g.setExclusive(False)
        for v, _t in POLICIES:
            self.policy.button(v).setChecked(False)
        g.setExclusive(True)
        self.policy.set_value("")

    # ------------------------------------------------------------------ model -> widgets
    def update_selection(self, p: Project, selection) -> bool:
        """Show a selection of two or more clips; False when there are fewer."""
        video = timeline.selection_video(p, selection)
        segs = timeline.selection_segments(p, selection)
        n = len(video) + len(segs)
        if len(selection) < 2 or n == 0:
            self.segment_ids = []
            return False
        self.segment_ids = segs
        self.header.set_meta(str(n))
        self.count.setText(count_text(len(video), len(segs)))
        self.segment_box.setVisible(bool(segs))
        locked = any(p.timeline.track(t).locked for t in (["video"] if video else []) + (["voice", "sub"] if segs else []))
        self.delete.setEnabled(not locked)
        if segs:
            seg_objs = [p.segment_by_id(s) for s in segs]
            default_speed = float(p.settings.get("default_speed", 1.0) or 1.0)
            self._syncing = True
            try:
                same, v = shared([(s.voice or {}).get("voice_id") if s.voice else DEFAULT_VOICE for s in seg_objs])
                idx = self.voice.findData(v) if same else 0
                self.voice.setCurrentIndex(idx if idx >= 0 else 0)
                same, sp = shared([s.speed if s.speed is not None else default_speed for s in seg_objs])
                if same:
                    self.speed.setValue(round(float(sp) * 100))
                    self.speed_value.setText(f"{float(sp):.2f}×")
                else:
                    self.speed_value.setText(MIXED)
                default_policy = p.settings.get("timing_policy", "fit")
                same, pol = shared([s.timing_policy or default_policy for s in seg_objs])
                if same:
                    self.policy.set_value(pol)
                else:
                    self._clear_policy()
            finally:
                self._syncing = False
            for w in (self.voice, self.speed, self.policy):
                w.setEnabled(not p.timeline.track("voice").locked)
        return True
