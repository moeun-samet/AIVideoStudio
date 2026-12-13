"""Voice panel (left rail 'voice' tab): Standard Khmer Neural voices (ពិសិដ្ឋ & ស្រីមុំ),
Clone profiles, narration tone/speed controls, and one-click live voice preview."""
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.core.constants import NARRATION_STYLES
from src.core.timeline import Project
from src.core.voice_manager import voice_manager
from src.ui_qt import widgets as W
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens
from src.utils.script_utils import get_tone_preset

C = tokens.color

STANDARD_VOICES = (
    ("piseth", "ពិសិដ្ឋ (Piseth - ប្រុស)"),
    ("sreymom", "ស្រីមុំ (Sreymom - ស្រី)"),
)

_COMBO_QSS = (
    f"QComboBox {{ background: {C('bg.input')}; color: {C('text.primary')};"
    f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
    f" padding: 6px 10px; min-height: 22px; }}"
    f"QComboBox:hover {{ border-color: {C('border.strong')}; }}"
    f"QComboBox:focus {{ border-color: {C('accent')}; }}"
    f"QComboBox::drop-down {{ border: none; width: 22px; }}"
    f"QComboBox QAbstractItemView {{ background: {C('bg.surface')}; color: {C('text.primary')};"
    f" border: 1px solid {C('border.default')}; selection-background-color: {C('accent.soft.bg')};"
    f" selection-color: {C('text.primary')}; outline: none; }}"
)


class VoicePanel(Panel):
    voiceChanged = Signal(dict)            # {"engine": ..., "voice_id": ..., "label": ...}
    speedChanged = Signal(float)           # 0.80 .. 1.50
    toneChanged = Signal(str)              # NARRATION_STYLES entry
    goalChanged = Signal(str)              # synced project.generation["goal"]
    previewRequested = Signal(dict, float, str)  # (voice_dict, speed, pitch)
    generateRequested = Signal()           # trigger AI script generation using goal & tone
    addCloneRequested = Signal()           # upload external audio/video for Voice Clone
    playCloneRefRequested = Signal(str)    # voice_id
    deleteCloneRequested = Signal(str)     # voice_id

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("សំឡេង (Voice)", "Neural", parent)
        self._syncing = False
        self._preview_busy = False
        self._clone_profiles: List[Dict[str, Any]] = []

        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("ScrollBody")
        content.setStyleSheet("#ScrollBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(10)

        # 1. Engine mode selector
        lay.addWidget(W.label("ប្រភេទសំឡេង (Voice Mode)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.mode_seg = W.Segmented(
            [("edge", "ស្តង់ដារ (ពិសិដ្ឋ/ស្រីមុំ)"), ("clone", "សំឡេង Clone")],
            value="edge",
            height=32,
        )
        self.mode_seg.changed.connect(self._on_mode_changed)
        lay.addWidget(self.mode_seg)

        # 2. Standard voice dropdown
        self.std_label = W.label("ជ្រើសរើសសំឡេងស្តង់ដារ (Neural TTS)", tokens.TYPE_SIZE["meta"], 600, "text.secondary")
        lay.addWidget(self.std_label)

        self.std_combo = QComboBox()
        self.std_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.std_combo.setStyleSheet(_COMBO_QSS)
        for vid, label_text in STANDARD_VOICES:
            self.std_combo.addItem(label_text, vid)
        self.std_combo.currentIndexChanged.connect(self._on_std_changed)
        lay.addWidget(self.std_combo)

        # 3. Clone voice dropdown (shown when mode == 'clone')
        self.clone_label = W.label("សំឡេង Clone ផ្ទាល់ខ្លួន", tokens.TYPE_SIZE["meta"], 600, "text.secondary")
        lay.addWidget(self.clone_label)

        self.clone_combo = QComboBox()
        self.clone_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.clone_combo.setStyleSheet(_COMBO_QSS)
        self.clone_combo.currentIndexChanged.connect(self._on_clone_changed)
        lay.addWidget(self.clone_combo)

        # Clone management actions: + Upload external audio/video | Play Ref | Delete
        self.clone_actions = QWidget()
        self.clone_actions.setObjectName("CloneActions")
        self.clone_actions.setStyleSheet("#CloneActions { background: transparent; }")
        ca_lay = QHBoxLayout(self.clone_actions)
        ca_lay.setContentsMargins(0, 0, 0, 0)
        ca_lay.setSpacing(6)

        self.add_clone_btn = W.primary_button("+ បន្ថែមសំឡេង Clone", height=30)
        self.add_clone_btn.setToolTip("បញ្ចូលឯកសារសំឡេងខាងក្រៅ (.wav, .mp3, .m4a, .mp4) ដើម្បី Clone សំឡេង")
        self.add_clone_btn.clicked.connect(self.addCloneRequested)
        ca_lay.addWidget(self.add_clone_btn, 1)

        self.play_ref_btn = W.secondary_button("ស្តាប់ដើម", height=30)
        self.play_ref_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_ref_btn.clicked.connect(self._on_play_clone_ref)
        ca_lay.addWidget(self.play_ref_btn)

        self.del_clone_btn = W.ghost_button("លុប", height=30)
        self.del_clone_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_clone_btn.clicked.connect(self._on_delete_clone)
        ca_lay.addWidget(self.del_clone_btn)
        lay.addWidget(self.clone_actions)

        self.refresh_clones()
        self._apply_mode_visibility("edge")

        lay.addWidget(W.divider(False))

        # 4. Narration Tone
        lay.addWidget(W.label("ទម្រង់សំឡេង (Narration Tone)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.tone_combo = QComboBox()
        self.tone_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.tone_combo.setStyleSheet(_COMBO_QSS)
        for style in NARRATION_STYLES:
            self.tone_combo.addItem(style, style)
        self.tone_combo.currentTextChanged.connect(self._on_tone_changed)
        lay.addWidget(self.tone_combo)

        # 5. Speed slider
        speed_row = QHBoxLayout()
        speed_row.setContentsMargins(0, 0, 0, 0)
        speed_row.addWidget(W.label("ល្បឿននិយាយ (Speed)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        speed_row.addStretch(1)
        self.speed_value = W.label("1.00×", tokens.TYPE_SIZE["body"], 600, "text.primary", mono=True)
        speed_row.addWidget(self.speed_value)
        lay.addLayout(speed_row)

        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(80, 150)  # 0.80x .. 1.50x
        self.speed_slider.setSingleStep(5)
        self.speed_slider.setValue(100)
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        lay.addWidget(self.speed_slider)

        # 6. Video Goal (synced with AI tab & Project Inspector so AI stays accurate)
        lay.addWidget(W.divider(False))
        lay.addWidget(W.label("គោលបំណងនៃវីដេអូ (Video Goal)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.goal_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.goal_edit.setPlaceholderText("សរសេរគោលបំណងវីដេអូ ដើម្បីឱ្យ AI សរសេរស្គ្រីបបានច្បាស់ និងមិនងាយខុស...")
        self.goal_edit.setMinimumHeight(72)
        self.goal_edit.setMaximumHeight(110)
        self.goal_edit.edited.connect(self._on_goal_edited)
        lay.addWidget(self.goal_edit)

        lay.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Pinned footer with Preview Sample & Generate AI Script
        outer.addWidget(W.divider(False))
        foot = QWidget()
        foot.setObjectName("PanelFooter")
        foot.setStyleSheet("#PanelFooter { background: transparent; }")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(16, 10, 16, 12)
        fl.setSpacing(6)

        self.preview_btn = W.secondary_button("ស្តាប់គំរូសំឡេង (Preview Sample)", height=32)
        self.preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_btn.clicked.connect(self._on_preview_clicked)
        fl.addWidget(self.preview_btn)

        self.generate_btn = W.primary_button("បង្កើតស្គ្រីប AI (Generate Script)", height=34)
        self.generate_btn.clicked.connect(self.generateRequested)
        fl.addWidget(self.generate_btn)

        self.status_label = W.label(
            "សំឡេង ពិសិដ្ឋ និង ស្រីមុំ ប្រើ Microsoft Edge Neural TTS ខ្មែរ។",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        self.status_label.setWordWrap(True)
        fl.addWidget(self.status_label)
        outer.addWidget(foot)

    # helpers ----------------------------------------------------------
    def refresh_clones(self, select_id: Optional[str] = None) -> None:
        self._syncing = True
        try:
            self.clone_combo.clear()
            self._clone_profiles = list(voice_manager.get_all() or [])
            has_clones = bool(self._clone_profiles)
            if not has_clones:
                self.clone_combo.addItem("មិនទាន់មានសំឡេង Clone (ចុច + បន្ថែម)", "")
            else:
                for prof in self._clone_profiles:
                    name = str(prof.get("name") or prof.get("id") or "Clone")
                    dur = str(prof.get("duration") or "")
                    disp = f"{name} ({dur})" if dur else name
                    pid = str(prof.get("id") or name)
                    self.clone_combo.addItem(disp, pid)
                if select_id:
                    idx = self.clone_combo.findData(select_id)
                    if idx >= 0:
                        self.clone_combo.setCurrentIndex(idx)
            self.play_ref_btn.setEnabled(has_clones)
            self.del_clone_btn.setEnabled(has_clones)
        finally:
            self._syncing = False

    def current_voice(self) -> Dict[str, Any]:
        mode = self.mode_seg.value()
        if mode == "clone":
            pid = str(self.clone_combo.currentData() or "")
            label = self.clone_combo.currentText() if pid else ""
            if pid:
                return {"engine": "clone", "voice_id": pid, "label": label}
        vid = str(self.std_combo.currentData() or "piseth")
        label = "ពិសិដ្ឋ" if vid == "piseth" else "ស្រីមុំ"
        return {"engine": "edge", "voice_id": vid, "label": label}

    def current_speed(self) -> float:
        return round(self.speed_slider.value() / 100.0, 2)

    def current_pitch(self) -> str:
        preset = get_tone_preset(self.tone_combo.currentText())
        return str(preset.get("pitch") or "+0Hz")

    # model -> UI ------------------------------------------------------
    def update_project(self, p: Project) -> None:
        v = p.settings.get("default_voice") or {}
        engine = str(v.get("engine") or "edge")
        vid = str(v.get("voice_id") or "piseth")
        speed = float(p.settings.get("default_speed", 1.0) or 1.0)
        gen = p.generation or {}
        tone = str(gen.get("tone") or NARRATION_STYLES[0])
        goal = str(gen.get("goal") or "")

        self._syncing = True
        try:
            mode = "clone" if engine == "clone" else "edge"
            self.mode_seg.set_value(mode)
            self._apply_mode_visibility(mode)

            if mode == "edge":
                idx = self.std_combo.findData(vid)
                if idx >= 0:
                    self.std_combo.setCurrentIndex(idx)
            else:
                idx = self.clone_combo.findData(vid)
                if idx >= 0:
                    self.clone_combo.setCurrentIndex(idx)

            t_idx = self.tone_combo.findText(tone)
            if t_idx >= 0:
                self.tone_combo.setCurrentIndex(t_idx)

            if self.goal_edit.text() != goal:
                self.goal_edit.set_text(goal)

            slider_val = max(80, min(150, int(round(speed * 100))))
            self.speed_slider.setValue(slider_val)
            self.speed_value.setText(f"{slider_val / 100.0:.2f}×")
            self.header.set_meta("Clone" if mode == "clone" else "Neural")
        finally:
            self._syncing = False

    def set_preview_busy(self, busy: bool, message: str = "") -> None:
        self._preview_busy = busy
        self.preview_btn.setEnabled(not busy)
        self.preview_btn.setText(
            "កំពុងបង្កើតសំឡេងគំរូ..." if busy else "ស្តាប់គំរូសំឡេង (Preview Sample)"
        )
        if message:
            self.status_label.setText(message)

    # handlers ---------------------------------------------------------
    def _apply_mode_visibility(self, mode: str) -> None:
        is_clone = mode == "clone"
        self.std_label.setVisible(not is_clone)
        self.std_combo.setVisible(not is_clone)
        self.clone_label.setVisible(is_clone)
        self.clone_combo.setVisible(is_clone)
        self.clone_actions.setVisible(is_clone)

    def _on_play_clone_ref(self) -> None:
        pid = str(self.clone_combo.currentData() or "")
        if pid:
            self.playCloneRefRequested.emit(pid)

    def _on_delete_clone(self) -> None:
        pid = str(self.clone_combo.currentData() or "")
        if pid:
            self.deleteCloneRequested.emit(pid)

    def _on_mode_changed(self, mode: str) -> None:
        self._apply_mode_visibility(mode)
        self.header.set_meta("Clone" if mode == "clone" else "Neural")
        if not self._syncing:
            self.voiceChanged.emit(self.current_voice())

    def _on_std_changed(self, _idx: int) -> None:
        if not self._syncing and self.mode_seg.value() == "edge":
            self.voiceChanged.emit(self.current_voice())

    def _on_clone_changed(self, _idx: int) -> None:
        if not self._syncing and self.mode_seg.value() == "clone":
            self.voiceChanged.emit(self.current_voice())

    def _on_tone_changed(self, tone: str) -> None:
        if not self._syncing:
            self.toneChanged.emit(tone)

    def _on_goal_edited(self, text: str) -> None:
        if not self._syncing:
            self.goalChanged.emit(text)

    def _on_speed_changed(self, val: int) -> None:
        spd = round(val / 100.0, 2)
        self.speed_value.setText(f"{spd:.2f}×")
        if not self._syncing:
            self.speedChanged.emit(spd)

    def _on_preview_clicked(self) -> None:
        if self._preview_busy:
            return
        self.previewRequested.emit(self.current_voice(), self.current_speed(), self.current_pitch())
