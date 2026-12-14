"""Voice panel (left rail 'voice' tab) with 3-tab Navbar:
  1. ស្តង់ដារ (Standard Neural TTS: ពិសិដ្ឋ & ស្រីមុំ)
  2. សំឡេង Clone (Saved Clone library with Gender badge, Play Original, Delete)
  3. + Clone ថ្មី (Dedicated inline Clone Voice Studio: pick external audio/video,
     play original audio, set Name & Gender ប្រុស/ស្រី, optional Prompt, and Save!)
"""
import os
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from src.core.constants import NARRATION_STYLES
from src.core.timeline import Project
from src.core.voice_manager import voice_manager
from src.ui_qt import widgets as W
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.panels.ai import GOAL_CHIPS, _CHIP_QSS
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, icons, tokens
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

_INPUT_QSS = (
    f"QLineEdit {{ background: {C('bg.input')}; color: {C('text.primary')};"
    f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
    f" padding: 6px 10px; min-height: 20px; }}"
    f"QLineEdit:focus {{ border-color: {C('accent')}; }}"
)


class CloneAudioCard(QFrame):
    """Sleek audio-player card for a saved Clone voice (Play/Stop vector icon, Gender pill,
    Duration badge, and Delete icon — zero emojis)."""
    playToggled = Signal(str)    # voice_id
    deleteClicked = Signal(str)  # voice_id

    def __init__(self, voice_id: str, name: str, gender_short: str, duration: str,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.voice_id = voice_id
        self._playing = False
        self.setObjectName("CloneAudioCard")
        self.setFixedHeight(44)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 6, 5)
        lay.setSpacing(8)

        self.play_btn = QToolButton()
        self.play_btn.setFixedSize(28, 28)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setIconSize(QSize(13, 13))
        self.play_btn.setToolTip("ចាក់ / ឈប់ស្តាប់សំឡេងដើម")
        self.play_btn.clicked.connect(lambda: self.playToggled.emit(self.voice_id))
        lay.addWidget(self.play_btn)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(1)
        self.name_lbl = W.elided_label(name, tokens.TYPE_SIZE["body"], 600, "text.primary")
        meta_txt = f"{gender_short} · {duration}" if duration else gender_short
        self.meta_lbl = W.label(meta_txt, 11, 400, "text.secondary")
        info_col.addWidget(self.name_lbl)
        info_col.addWidget(self.meta_lbl)
        lay.addLayout(info_col, 1)

        self.del_btn = QToolButton()
        self.del_btn.setFixedSize(24, 24)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setIconSize(QSize(13, 13))
        self.del_btn.setToolTip("លុបសំឡេង Clone នេះ")
        self.del_btn.clicked.connect(lambda: self.deleteClicked.emit(self.voice_id))
        lay.addWidget(self.del_btn)

        self.retheme()

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self.retheme()

    def retheme(self) -> None:
        if self._playing:
            self.setStyleSheet(
                f"#CloneAudioCard {{ background: {C('accent.soft.bg')};"
                f" border: 1px solid {C('accent')}; border-radius: {tokens.RADIUS['control']}px; }}"
            )
            self.play_btn.setIcon(icons.icon("pause", tokens.accent_on_color(), 13))
            self.play_btn.setStyleSheet(
                f"QToolButton {{ background: {C('accent')}; border: none; border-radius: 14px; }}"
                f"QToolButton:hover {{ background: {C('accent.hover')}; }}"
            )
        else:
            self.setStyleSheet(
                f"#CloneAudioCard {{ background: {C('bg.surface')};"
                f" border: 1px solid {C('border.subtle')}; border-radius: {tokens.RADIUS['control']}px; }}"
                f"#CloneAudioCard:hover {{ background: {C('bg.hover')}; border-color: {C('border.strong')}; }}"
            )
            self.play_btn.setIcon(icons.icon("play", C("accent.soft.fg"), 13))
            self.play_btn.setStyleSheet(
                f"QToolButton {{ background: {C('accent.soft.bg')}; border: 1px solid {C('accent')}; border-radius: 14px; }}"
                f"QToolButton:hover {{ background: {C('accent')}; }}"
            )
        self.del_btn.setIcon(icons.icon("delete", C("text.tertiary"), 13))
        self.del_btn.setStyleSheet(
            f"QToolButton {{ background: transparent; border: none; border-radius: 5px; }}"
            f"QToolButton:hover {{ background: {C('danger.hover.bg')}; }}"
        )


class VoicePanel(Panel):
    voiceChanged = Signal(dict)                  # {"engine": ..., "voice_id": ..., "label": ..., "gender": ...}
    speedChanged = Signal(float)                 # 0.80 .. 1.50
    toneChanged = Signal(str)                    # NARRATION_STYLES entry
    goalChanged = Signal(str)                    # synced project.generation["goal"]
    previewRequested = Signal(dict, float, str)  # (voice_dict, speed, pitch)
    generateRequested = Signal()                 # trigger AI script generation using goal & tone
    cloneCreated = Signal(str, str, str, str)    # (name, src_path, gender, prompt_text)
    playAudioPathRequested = Signal(str)         # play any local audio file (original sample)
    playCloneRefRequested = Signal(str)          # play saved clone's original audio by voice_id
    stopAudioRequested = Signal()                # stop currently playing audio sample
    deleteCloneRequested = Signal(str)           # delete saved clone by voice_id

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("សំឡេង (Voice)", "Neural", parent)
        self._syncing = False
        self._preview_busy = False
        self._is_playing_audio = False
        self._clone_profiles: List[Dict[str, Any]] = []
        self._clone_cards: Dict[str, CloneAudioCard] = {}
        self._playing_voice_id: str = ""
        self._active_engine = "edge"
        self._staged_clone_path = ""

        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top 3-tab Voice Navbar: ស្តង់ដារ | សំឡេង Clone | + Clone ថ្មី
        nav_wrap = QWidget()
        nav_wrap.setObjectName("VoiceNavWrap")
        nav_wrap.setStyleSheet("#VoiceNavWrap { background: transparent; }")
        nw_lay = QVBoxLayout(nav_wrap)
        nw_lay.setContentsMargins(12, 10, 12, 8)
        nw_lay.setSpacing(0)
        self.mode_seg = W.Segmented(
            [("edge", "ស្តង់ដារ"), ("clone", "សំឡេង Clone"), ("add_clone", "+ Clone ថ្មី")],
            value="edge",
            height=30,
        )
        self.mode_seg.changed.connect(self._on_nav_changed)
        nw_lay.addWidget(self.mode_seg)
        outer.addWidget(nav_wrap)
        outer.addWidget(W.divider(False))

        # Stacked body: Page 0 = Standard/Clone voice controls, Page 1 = Add New Clone Studio
        self.nav_stack = QStackedWidget()
        self.nav_stack.setObjectName("VoiceStack")
        self.nav_stack.setStyleSheet("#VoiceStack { background: transparent; }")

        self.nav_stack.addWidget(self._build_voice_page())
        self.nav_stack.addWidget(self._build_add_clone_page())
        outer.addWidget(self.nav_stack, 1)

        # Shared Now-Playing audio bar visible on ALL tabs (Standard, Clone, + Add Clone)
        np_wrap = QWidget()
        np_wrap.setObjectName("VoiceNowPlayingWrap")
        np_wrap.setStyleSheet("#VoiceNowPlayingWrap { background: transparent; }")
        np_outer = QVBoxLayout(np_wrap)
        np_outer.setContentsMargins(14, 4, 14, 4)
        np_outer.setSpacing(0)
        self.now_playing_bar = QFrame()
        self.now_playing_bar.setObjectName("AudioNowPlayingBar")
        np_lay = QHBoxLayout(self.now_playing_bar)
        np_lay.setContentsMargins(10, 6, 8, 6)
        np_lay.setSpacing(8)
        self.np_dot = QLabel()
        self.np_dot.setFixedSize(8, 8)
        self.np_dot.setProperty("_theme_fixed", True)
        self.np_dot.setStyleSheet("background: #22C55E; border-radius: 4px;")
        np_lay.addWidget(self.np_dot)
        self.np_label = W.elided_label("កំពុងចាក់សំឡេង...", tokens.TYPE_SIZE["meta"], 600, "text.primary")
        np_lay.addWidget(self.np_label, 1)
        self.stop_clone_btn = QPushButton("ឈប់")
        self.stop_clone_btn.setIcon(icons.icon("pause", C("danger.fg"), 12))
        self.stop_clone_btn.setIconSize(QSize(12, 12))
        self.stop_clone_btn.setFixedHeight(24)
        self.stop_clone_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_clone_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.stop_clone_btn.clicked.connect(self.stopAudioRequested)
        np_lay.addWidget(self.stop_clone_btn)
        self.now_playing_bar.hide()
        np_outer.addWidget(self.now_playing_bar)
        outer.addWidget(np_wrap)

        # Pinned footer (shown on Standard & Clone tabs)
        self.footer_divider = W.divider(False)
        outer.addWidget(self.footer_divider)
        self.footer_widget = QWidget()
        self.footer_widget.setObjectName("PanelFooter")
        self.footer_widget.setStyleSheet("#PanelFooter { background: transparent; }")
        fl = QVBoxLayout(self.footer_widget)
        fl.setContentsMargins(14, 10, 14, 12)
        fl.setSpacing(6)

        # Unmistakable active voice & engine badge (prevents accidental VoxCPM when Standard TTS intended!)
        self.active_voice_bar = QFrame()
        self.active_voice_bar.setObjectName("ActiveVoiceBar")
        av_lay = QHBoxLayout(self.active_voice_bar)
        av_lay.setContentsMargins(8, 5, 6, 5)
        av_lay.setSpacing(6)
        self.active_voice_lbl = W.elided_label("កំពុងប្រើ៖ ពិសិដ្ឋ (TTS លឿន)", tokens.TYPE_SIZE["meta"], 600, "status.ready.fg")
        av_lay.addWidget(self.active_voice_lbl, 1)
        self.quick_std_btn = W.ghost_button("ប្តូរទៅ TTS លឿន", height=22)
        self.quick_std_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_std_btn.setFont(fonts.ui_font(11, 600))
        self.quick_std_btn.clicked.connect(lambda: self._switch_to_tab("edge"))
        self.quick_std_btn.hide()
        av_lay.addWidget(self.quick_std_btn)
        fl.addWidget(self.active_voice_bar)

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
        outer.addWidget(self.footer_widget)

        self.refresh_clones()
        self._style_clone_audio_ui()
        self._apply_mode_visibility("edge")
        self._refresh_active_voice_banner()

    # Page 0: Standard Neural & Saved Clone Voices ---------------------
    def _build_voice_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("ScrollBody")
        content.setStyleSheet("#ScrollBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(10)

        # Standard voice dropdown
        self.std_label = W.label("ជ្រើសរើសសំឡេងស្តង់ដារ (Neural TTS)", tokens.TYPE_SIZE["meta"], 600, "text.secondary")
        lay.addWidget(self.std_label)

        self.std_combo = QComboBox()
        self.std_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.std_combo.setStyleSheet(_COMBO_QSS)
        for vid, label_text in STANDARD_VOICES:
            self.std_combo.addItem(label_text, vid)
        self.std_combo.currentIndexChanged.connect(self._on_std_changed)
        lay.addWidget(self.std_combo)

        # Saved Clone selector + Gender badge + Play Original + Delete
        self.clone_label = W.label("បញ្ជីសំឡេង Clone ផ្ទាល់ខ្លួន", tokens.TYPE_SIZE["meta"], 600, "text.secondary")
        lay.addWidget(self.clone_label)

        self.clone_combo = QComboBox()
        self.clone_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.clone_combo.setStyleSheet(_COMBO_QSS)
        self.clone_combo.currentIndexChanged.connect(self._on_clone_changed)
        lay.addWidget(self.clone_combo)

        self.clone_actions = QWidget()
        self.clone_actions.setObjectName("CloneActions")
        self.clone_actions.setStyleSheet("#CloneActions { background: transparent; }")
        ca_lay = QHBoxLayout(self.clone_actions)
        ca_lay.setContentsMargins(0, 0, 0, 0)
        ca_lay.setSpacing(6)

        self.play_ref_btn = W.secondary_button("ស្តាប់សំឡេងដើម", height=30)
        self.play_ref_btn.setIcon(icons.icon("play", C("text.primary"), 13))
        self.play_ref_btn.setIconSize(QSize(13, 13))
        self.play_ref_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_ref_btn.clicked.connect(self._on_play_clone_ref)
        ca_lay.addWidget(self.play_ref_btn, 1)

        self.add_clone_btn = W.primary_button("+ បន្ថែមថ្មី", height=30)
        self.add_clone_btn.clicked.connect(lambda: self._switch_to_tab("add_clone"))
        ca_lay.addWidget(self.add_clone_btn)

        self.del_clone_btn = W.ghost_button("លុប", height=30)
        self.del_clone_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_clone_btn.clicked.connect(self._on_delete_clone)
        ca_lay.addWidget(self.del_clone_btn)
        lay.addWidget(self.clone_actions)

        lay.addWidget(W.divider(False))

        # Narration Tone
        lay.addWidget(W.label("ទម្រង់សំឡេង (Narration Tone)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.tone_combo = QComboBox()
        self.tone_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.tone_combo.setStyleSheet(_COMBO_QSS)
        for style in NARRATION_STYLES:
            self.tone_combo.addItem(style, style)
        self.tone_combo.currentTextChanged.connect(self._on_tone_changed)
        lay.addWidget(self.tone_combo)

        # Speed slider
        speed_row = QHBoxLayout()
        speed_row.setContentsMargins(0, 0, 0, 0)
        speed_row.addWidget(W.label("ល្បឿននិយាយ (Speed)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        speed_row.addStretch(1)
        self.speed_value = W.label("1.00×", tokens.TYPE_SIZE["body"], 600, "text.primary", mono=True)
        speed_row.addWidget(self.speed_value)
        lay.addLayout(speed_row)

        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(80, 150)
        self.speed_slider.setSingleStep(5)
        self.speed_slider.setValue(100)
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        lay.addWidget(self.speed_slider)

        # Video Goal + 6 clickable Video Type quick chips (synced with AI tab)
        lay.addWidget(W.divider(False))
        lay.addWidget(W.label("គោលបំណងនៃវីដេអូ (ចុចរើសប្រភេទវីដេអូ)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        chip_grid = QGridLayout()
        chip_grid.setContentsMargins(0, 0, 0, 0)
        chip_grid.setSpacing(5)
        self.goal_chip_buttons: List[QPushButton] = []
        for idx, (label_text, prompt_text, tone_name) in enumerate(GOAL_CHIPS):
            btn = QPushButton(label_text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 500))
            btn.setStyleSheet(_CHIP_QSS)
            btn.clicked.connect(
                lambda _checked=False, p=prompt_text, t=tone_name: self._apply_goal_chip(p, t)
            )
            chip_grid.addWidget(btn, idx // 2, idx % 2)
            self.goal_chip_buttons.append(btn)
        lay.addLayout(chip_grid)

        self.goal_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.goal_edit.setPlaceholderText(
            "សរសេរគោលដៅជាភាសាខ្មែរ ឬ English (ឧ. 00:00-00:15 ណែនាំ... ឬ Explain pros & cons)..."
        )
        self.goal_edit.setToolTip(
            "គាំទ្រទាំងភាសាខ្មែរ និង English រួមទាំងម៉ោងកំណត់ សម្រាប់គ្រប់ទម្រង់សំឡេង និងសំឡេង Clone"
        )
        self.goal_edit.setMinimumHeight(80)
        self.goal_edit.setMaximumHeight(145)
        self.goal_edit.edited.connect(self._on_goal_edited)
        lay.addWidget(self.goal_edit)

        lay.addStretch(1)
        scroll.setWidget(content)
        return scroll

    # Page 1: Inline Add New Clone Voice Studio ------------------------
    def _build_add_clone_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("CloneBuilderBody")
        content.setStyleSheet("#CloneBuilderBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(10)

        lay.addWidget(W.label("១. ជ្រើសរើសឯកសារសំឡេងដើម (5–20 វិនាទី)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        pick_row = QHBoxLayout()
        pick_row.setContentsMargins(0, 0, 0, 0)
        pick_row.setSpacing(6)
        self.pick_audio_btn = W.secondary_button("+ ជ្រើសឯកសារសំឡេង / វីដេអូ", height=32)
        self.pick_audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_audio_btn.clicked.connect(self._browse_clone_file)
        pick_row.addWidget(self.pick_audio_btn, 1)

        self.play_staged_btn = W.secondary_button("ស្តាប់ដើម", height=32)
        self.play_staged_btn.setIcon(icons.icon("play", C("text.primary"), 13))
        self.play_staged_btn.setIconSize(QSize(13, 13))
        self.play_staged_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_staged_btn.setEnabled(False)
        self.play_staged_btn.clicked.connect(self._play_staged_file)
        pick_row.addWidget(self.play_staged_btn)
        lay.addLayout(pick_row)

        self.staged_file_label = W.label(
            "មិនទាន់បានជ្រើសរើសឯកសារ (.wav, .mp3, .m4a, .mp4)",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        self.staged_file_label.setWordWrap(True)
        lay.addWidget(self.staged_file_label)

        lay.addWidget(W.divider(False))

        # Voice Name
        lay.addWidget(W.label("២. ឈ្មោះសំឡេង Clone (Voice Name)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.clone_name_input = QLineEdit()
        self.clone_name_input.setPlaceholderText("ឧ. សំឡេងខ្ញុំ, SAMET, ពិធីករ...")
        self.clone_name_input.setFont(fonts.km_font(tokens.TYPE_SIZE["body"]))
        self.clone_name_input.setStyleSheet(_INPUT_QSS)
        lay.addWidget(self.clone_name_input)

        # Gender Selector (ប្រុស / ស្រី)
        lay.addWidget(W.label("៣. ភេទសំឡេង (Voice Gender)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.clone_gender_seg = W.Segmented(
            [("ប្រុស (Male)", "ប្រុស (Male)"), ("ស្រី (Female)", "ស្រី (Female)")],
            value="ប្រុស (Male)",
            height=30,
        )
        lay.addWidget(self.clone_gender_seg)

        # Optional Prompt text
        lay.addWidget(W.label("៤. អត្ថបទគំរូក្នុងសំឡេង (ស្រេចចិត្ត)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.clone_prompt_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.clone_prompt_edit.setPlaceholderText("សរសេរពាក្យដែលនិយាយក្នុងសំឡេងគំរូ (ជួយឱ្យ Clone កាន់តែច្បាស់)...")
        self.clone_prompt_edit.setFixedHeight(68)
        lay.addWidget(self.clone_prompt_edit)

        self.save_clone_btn = W.primary_button("រក្សាទុកសំឡេង Clone (Save)", height=36)
        self.save_clone_btn.clicked.connect(self._on_save_clone_clicked)
        lay.addWidget(self.save_clone_btn)

        self.builder_status = W.label("", tokens.TYPE_SIZE["meta"], 400, "status.ready.fg")
        self.builder_status.setWordWrap(True)
        lay.addWidget(self.builder_status)

        lay.addWidget(W.divider(False))

        cl_hdr = QHBoxLayout()
        cl_hdr.setContentsMargins(0, 0, 0, 0)
        cl_hdr.addWidget(W.label("សំឡេង Clone ដែលមានស្រាប់", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        cl_hdr.addStretch(1)
        self.clone_count_lbl = W.label("0 សំឡេង", 11, 400, "text.tertiary")
        cl_hdr.addWidget(self.clone_count_lbl)
        lay.addLayout(cl_hdr)

        self.clone_list = QListWidget()
        self.clone_list.setObjectName("VoiceCloneList")
        self.clone_list.setMinimumHeight(110)
        self.clone_list.setMaximumHeight(180)
        self.clone_list.setSpacing(4)
        self.clone_list.setFrameShape(QFrame.Shape.NoFrame)
        self.clone_list.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"]))
        self.clone_list.itemClicked.connect(self._on_clone_list_clicked)
        lay.addWidget(self.clone_list)

        lay.addStretch(1)
        scroll.setWidget(content)
        return scroll

    # helpers ----------------------------------------------------------
    def _switch_to_tab(self, tab_key: str) -> None:
        self.mode_seg.set_value(tab_key)
        self._on_nav_changed(tab_key)

    def _browse_clone_file(self) -> None:
        audio_filter = "សំឡេង ឬវីដេអូ (*.wav *.mp3 *.m4a *.ogg *.flac *.aac *.mp4 *.mov *.mkv)"
        src_path, _ = QFileDialog.getOpenFileName(
            self, "ជ្រើសរើសឯកសារសំឡេងដើមដើម្បី Clone", os.path.expanduser("~"), audio_filter
        )
        if not src_path or not os.path.isfile(src_path):
            return
        self.set_staged_clone_file(src_path)

    def set_staged_clone_file(self, src_path: str) -> None:
        self._staged_clone_path = src_path
        base = os.path.basename(src_path)
        self.staged_file_label.setText(f"ឯកសារ៖ {base}")
        self.staged_file_label.setStyleSheet(f"color: {C('status.ready.fg')}; background: transparent;")
        self.play_staged_btn.setEnabled(True)
        if not self.clone_name_input.text().strip():
            self.clone_name_input.setText(os.path.splitext(base)[0])

    def _play_staged_file(self) -> None:
        if self._staged_clone_path and os.path.isfile(self._staged_clone_path):
            self.playAudioPathRequested.emit(self._staged_clone_path)

    def _on_save_clone_clicked(self) -> None:
        if not self._staged_clone_path or not os.path.isfile(self._staged_clone_path):
            self.builder_status.setStyleSheet(f"color: {C('status.stale.fg')}; background: transparent;")
            self.builder_status.setText("សូមជ្រើសរើសឯកសារសំឡេងដើមជាមុនសិន!")
            return
        name = self.clone_name_input.text().strip() or os.path.splitext(os.path.basename(self._staged_clone_path))[0]
        gender = self.clone_gender_seg.value() or "ប្រុស (Male)"
        prompt = self.clone_prompt_edit.text().strip()
        self.cloneCreated.emit(name, self._staged_clone_path, gender, prompt)

    def clear_clone_builder(self, success_msg: str = "") -> None:
        self._staged_clone_path = ""
        self.staged_file_label.setText("មិនទាន់បានជ្រើសរើសឯកសារ (.wav, .mp3, .m4a, .mp4)")
        self.staged_file_label.setStyleSheet(f"color: {C('text.secondary')}; background: transparent;")
        self.play_staged_btn.setEnabled(False)
        self.clone_name_input.clear()
        self.clone_prompt_edit.set_text("")
        if success_msg:
            self.builder_status.setStyleSheet(f"color: {C('status.ready.fg')}; background: transparent;")
            self.builder_status.setText(success_msg)

    def _style_clone_audio_ui(self) -> None:
        self.now_playing_bar.setStyleSheet(
            f"#AudioNowPlayingBar {{ background: {C('accent.soft.bg')};"
            f" border: 1px solid {C('accent')}; border-radius: {tokens.RADIUS['control']}px; }}"
        )
        self.stop_clone_btn.setIcon(icons.icon("pause", C("danger.fg"), 12))
        self.stop_clone_btn.setStyleSheet(
            f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
            f" border: 1px solid {C('danger.border')}; border-radius: 12px;"
            f" padding: 0 10px; min-height: 24px; max-height: 24px; }}"
            f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')}; }}"
        )
        self.clone_list.setStyleSheet(
            f"#VoiceCloneList {{ background: {C('bg.input')}; border: 1px solid {C('border.default')};"
            f" border-radius: {tokens.RADIUS['card']}px; padding: 4px; outline: none; }}"
            f"#VoiceCloneList::item {{ background: transparent; border: none; padding: 0; }}"
        )
        self.play_ref_btn.setIcon(icons.icon("play", C("text.primary"), 13))
        self.play_staged_btn.setIcon(icons.icon("play", C("text.primary"), 13))

    def set_playing_audio(self, playing: bool, display_name: str = "", voice_id: str = "") -> None:
        self._is_playing_audio = bool(playing)
        self._playing_voice_id = voice_id if playing else ""
        if playing:
            self.np_label.set_full_text(f"កំពុងចាក់៖ {display_name or 'សំឡេងគំរូ'}")
            self.now_playing_bar.show()
            if not self._preview_busy:
                self.preview_btn.setText("ឈប់ស្តាប់សំឡេង (Stop)")
        else:
            self.now_playing_bar.hide()
            if not self._preview_busy:
                self.preview_btn.setText("ស្តាប់គំរូសំឡេង (Preview Sample)")
        for pid, card in self._clone_cards.items():
            card.set_playing(playing and pid == voice_id)

    def _toggle_card_play(self, voice_id: str) -> None:
        if self._playing_voice_id == voice_id:
            self.stopAudioRequested.emit()
        else:
            self.playCloneRefRequested.emit(voice_id)

    def refresh_clones(self, select_id: Optional[str] = None) -> None:
        self._syncing = True
        try:
            self.clone_combo.clear()
            self.clone_list.clear()
            self._clone_cards.clear()
            self._clone_profiles = list(voice_manager.get_all() or [])
            has_clones = bool(self._clone_profiles)
            self.clone_count_lbl.setText(f"{len(self._clone_profiles)} សំឡេង")
            if not has_clones:
                self.clone_combo.addItem("មិនទាន់មានសំឡេង Clone (ចុច + Clone ថ្មី)", "")
            else:
                for prof in self._clone_profiles:
                    name = str(prof.get("name") or prof.get("id") or "Clone")
                    dur = str(prof.get("duration") or "")
                    g_raw = str(prof.get("gender") or "")
                    g_short = "ស្រី" if ("ស្រី" in g_raw or "female" in g_raw.lower()) else "ប្រុស"
                    meta = f"{g_short} · {dur}" if dur else g_short
                    disp = f"{name} ({meta})"
                    pid = str(prof.get("id") or name)
                    self.clone_combo.addItem(disp, pid)
                    item = QListWidgetItem()
                    item.setData(Qt.ItemDataRole.UserRole, pid)
                    item.setSizeHint(QSize(240, 48))
                    card = CloneAudioCard(pid, name, g_short, dur)
                    card.set_playing(pid == self._playing_voice_id)
                    card.playToggled.connect(self._toggle_card_play)
                    card.deleteClicked.connect(self.deleteCloneRequested)
                    self.clone_list.addItem(item)
                    self.clone_list.setItemWidget(item, card)
                    self._clone_cards[pid] = card
                if select_id:
                    idx = self.clone_combo.findData(select_id)
                    if idx >= 0:
                        self.clone_combo.setCurrentIndex(idx)
            self.play_ref_btn.setEnabled(has_clones)
            self.del_clone_btn.setEnabled(has_clones)
        finally:
            self._syncing = False

    def current_voice(self) -> Dict[str, Any]:
        if self._active_engine == "clone":
            pid = str(self.clone_combo.currentData() or "")
            prof = next((p for p in self._clone_profiles if str(p.get("id")) == pid), None)
            if pid and prof:
                g_raw = str(prof.get("gender") or "")
                gender = "female" if ("ស្រី" in g_raw or "female" in g_raw.lower()) else "male"
                return {"engine": "clone", "voice_id": pid, "label": str(prof.get("name") or pid), "gender": gender}
        vid = str(self.std_combo.currentData() or "piseth")
        label = "ពិសិដ្ឋ" if vid == "piseth" else "ស្រីមុំ"
        gender = "male" if vid == "piseth" else "female"
        return {"engine": "edge", "voice_id": vid, "label": label, "gender": gender}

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
            self._active_engine = mode
            if self.mode_seg.value() != "add_clone":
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
            self._refresh_active_voice_banner()
        finally:
            self._syncing = False

    def _refresh_active_voice_banner(self) -> None:
        v = self.current_voice()
        is_clone = v.get("engine") == "clone"
        lbl = str(v.get("label") or ("ពិសិដ្ឋ" if v.get("voice_id") == "piseth" else "ស្រីមុំ"))
        if is_clone:
            self.active_voice_lbl.set_full_text(f"កំពុងប្រើ៖ {lbl} (VoxCPM Clone)")
            self.active_voice_lbl.setProperty("_theme_fg", "status.stale.fg")
            self.active_voice_lbl.setStyleSheet(f"color: {C('status.stale.fg')}; background: transparent;")
            self.active_voice_bar.setStyleSheet(
                f"#ActiveVoiceBar {{ background: {C('status.stale.bg')};"
                f" border: 1px solid {C('status.stale.border')}; border-radius: {tokens.RADIUS['control']}px; }}"
            )
            self.quick_std_btn.show()
        else:
            self.active_voice_lbl.set_full_text(f"កំពុងប្រើ៖ {lbl} (Neural TTS លឿន)")
            self.active_voice_lbl.setProperty("_theme_fg", "status.ready.fg")
            self.active_voice_lbl.setStyleSheet(f"color: {C('status.ready.fg')}; background: transparent;")
            self.active_voice_bar.setStyleSheet(
                f"#ActiveVoiceBar {{ background: {C('status.ready.bg')};"
                f" border: 1px solid {C('status.ready.border')}; border-radius: {tokens.RADIUS['control']}px; }}"
            )
            self.quick_std_btn.hide()

    def set_preview_busy(self, busy: bool, message: str = "") -> None:
        self._preview_busy = busy
        self.preview_btn.setEnabled(not busy)
        if busy:
            self.preview_btn.setText("កំពុងបង្កើតសំឡេងគំរូ...")
        elif self._is_playing_audio:
            self.preview_btn.setText("ឈប់ស្តាប់សំឡេង (Stop)")
        else:
            self.preview_btn.setText("ស្តាប់គំរូសំឡេង (Preview Sample)")
        if message:
            self.status_label.setText(message)

    # handlers ---------------------------------------------------------
    def _apply_mode_visibility(self, tab: str) -> None:
        is_add = tab == "add_clone"
        self.nav_stack.setCurrentIndex(1 if is_add else 0)
        self.footer_divider.setVisible(not is_add)
        self.footer_widget.setVisible(not is_add)
        if not is_add:
            is_clone = tab == "clone"
            self.std_label.setVisible(not is_clone)
            self.std_combo.setVisible(not is_clone)
            self.clone_label.setVisible(is_clone)
            self.clone_combo.setVisible(is_clone)
            self.clone_actions.setVisible(is_clone)

    def _on_nav_changed(self, tab: str) -> None:
        self._apply_mode_visibility(tab)
        if tab == "add_clone":
            self.header.set_meta("+ Clone")
            return
        self._active_engine = tab
        self.header.set_meta("Clone" if tab == "clone" else "Neural")
        self._refresh_active_voice_banner()
        if not self._syncing:
            self.voiceChanged.emit(self.current_voice())

    def _on_std_changed(self, _idx: int) -> None:
        if not self._syncing and self._active_engine == "edge":
            self.voiceChanged.emit(self.current_voice())

    def _on_clone_changed(self, _idx: int) -> None:
        if not self._syncing and self._active_engine == "clone":
            self.voiceChanged.emit(self.current_voice())

    def _on_clone_list_clicked(self, item: QListWidgetItem) -> None:
        pid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if pid:
            self._toggle_card_play(pid)

    def _on_play_clone_ref(self) -> None:
        pid = str(self.clone_combo.currentData() or "")
        if pid:
            self.playCloneRefRequested.emit(pid)

    def _on_delete_clone(self) -> None:
        pid = str(self.clone_combo.currentData() or "")
        if pid:
            self.deleteCloneRequested.emit(pid)

    def _on_tone_changed(self, tone: str) -> None:
        if not self._syncing:
            self.toneChanged.emit(tone)

    def _on_goal_edited(self, text: str) -> None:
        if not self._syncing:
            self.goalChanged.emit(text)

    def _apply_goal_chip(self, prompt_text: str, tone_name: str) -> None:
        self.goal_edit.set_text(prompt_text)
        self.goalChanged.emit(prompt_text)
        idx = self.tone_combo.findText(tone_name)
        if idx >= 0:
            self.tone_combo.setCurrentIndex(idx)

    def _on_speed_changed(self, val: int) -> None:
        spd = round(val / 100.0, 2)
        self.speed_value.setText(f"{spd:.2f}×")
        if not self._syncing:
            self.speedChanged.emit(spd)

    def _on_preview_clicked(self) -> None:
        if self._preview_busy:
            return
        if self._is_playing_audio:
            self.stopAudioRequested.emit()
            return
        self.previewRequested.emit(self.current_voice(), self.current_speed(), self.current_pitch())

    def retheme(self) -> None:
        combo_qss = (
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
        chip_qss = (
            f"QPushButton {{ background: {C('bg.input')}; color: {C('text.secondary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 5px 8px; text-align: center; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; color: {C('text.primary')};"
            f" border-color: {C('accent')}; }}"
        )
        input_qss = (
            f"QLineEdit {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 6px 10px; min-height: 20px; }}"
            f"QLineEdit:focus {{ border-color: {C('accent')}; }}"
        )
        for cb in (self.std_combo, self.clone_combo, self.tone_combo):
            cb.setStyleSheet(combo_qss)
        for btn in self.goal_chip_buttons:
            btn.setStyleSheet(chip_qss)
        self.clone_name_input.setStyleSheet(input_qss)
        self._style_clone_audio_ui()
        self._refresh_active_voice_banner()
