"""Export panel (left rail 'export' tab): resolution/quality, aspect ratio, original video
audio ducking/mute controls, hardware encoder status, and primary MP4 Export trigger."""
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens

C = tokens.color

QUALITIES = (
    ("original", "Original (គុណភាពដើម)"),
    ("1080p", "1080p Full HD"),
    ("720p", "720p HD (លឿន)"),
    ("540p", "540p Quick preview (មើលសាកល្បង)"),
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


SUMMARY_ROWS = (("quality", "គុណភាព"), ("encoder", "Encoder"), ("subs", "អក្សររត់"))
QUALITY_SHORT = {"original": "Original", "1080p": "1080p · High", "720p": "720p · Fast", "540p": "540p · Preview"}


def subs_summary(burn: bool, srt: bool) -> str:
    if burn and srt:
        return "Burn-in + SRT"
    if burn:
        return "Burn-in"
    return "SRT" if srt else "គ្មាន (None)"


class ExportPanel(Panel):
    aspectChanged = Signal(str)
    origAudioChanged = Signal(bool, float)  # (muted, gain)
    voiceQuickChosen = Signal(str)          # "piseth" | "sreymom" | "clone"
    exportRequested = Signal(str)           # quality key
    cancelRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("នាំចេញ (Export)", "MP4", parent)
        self._syncing = False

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
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        # Summary of what Export will do (editor-07a): quality, encoder, subtitles
        self.summary_values = {}
        for key, name in SUMMARY_ROWS:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(W.label(name, tokens.TYPE_SIZE["body"], 400, "text.icon"))
            row.addStretch(1)
            value = W.label("", tokens.TYPE_SIZE["body"], 400, "text.primary")
            self.summary_values[key] = value
            row.addWidget(value)
            lay.addLayout(row)
        lay.addWidget(W.divider(False))

        # 0. Active Voice quick confirmation/switch right before Export
        lay.addWidget(W.label("សំឡេងនាំចេញ (Voice Engine)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.voice_seg = W.Segmented(
            [("piseth", "ពិសិដ្ឋ (លឿន)"), ("sreymom", "ស្រីមុំ (លឿន)"), ("clone", "Clone")],
            value="piseth",
            height=30,
        )
        self.voice_seg.changed.connect(self._on_voice_quick_changed)
        lay.addWidget(self.voice_seg)
        self.voice_engine_hint = W.label("ប្រើ Microsoft Edge Neural TTS លឿន (មិនផ្ទុក VoxCPM)", 11, 400, "status.ready.fg")
        self.voice_engine_hint.setWordWrap(True)
        lay.addWidget(self.voice_engine_hint)

        lay.addWidget(W.divider(False))

        # 1. Aspect Ratio
        lay.addWidget(W.label("ខ្នាតអេក្រង់ (Aspect Ratio)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.aspect_seg = W.Segmented(
            [("original", "Original"), ("16:9", "16:9"), ("9:16", "9:16")],
            value="original",
            height=30,
        )
        self.aspect_seg.changed.connect(self._on_aspect_changed)
        lay.addWidget(self.aspect_seg)

        # 2. Video Quality
        lay.addWidget(W.label("គុណភាពវីដេអូ (Resolution)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.quality_combo = QComboBox()
        self.quality_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.quality_combo.setStyleSheet(_COMBO_QSS)
        for key, text in QUALITIES:
            self.quality_combo.addItem(text, key)
        lay.addWidget(self.quality_combo)

        lay.addWidget(W.divider(False))

        # 3. Original Audio mixing
        self.keep_orig_chk = QCheckBox("រក្សាសំឡេងដើមវីដេអូ (Keep Original Audio)")
        self.keep_orig_chk.setChecked(True)
        self.keep_orig_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 500))
        self.keep_orig_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.keep_orig_chk.toggled.connect(self._on_audio_changed)
        lay.addWidget(self.keep_orig_chk)

        vol_row = QHBoxLayout()
        vol_row.setContentsMargins(0, 0, 0, 0)
        vol_row.addWidget(W.label("កម្រិតសំឡេងផ្ទៃក្រោយ (BG Audio)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        vol_row.addStretch(1)
        self.vol_label = W.label("15%", tokens.TYPE_SIZE["body"], 600, "text.primary", mono=True)
        vol_row.addWidget(self.vol_label)
        lay.addLayout(vol_row)

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(15)
        self.vol_slider.valueChanged.connect(self._on_vol_changed)
        lay.addWidget(self.vol_slider)

        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Pinned Export footer
        outer.addWidget(W.divider(False))
        foot = QWidget()
        foot.setObjectName("PanelFooter")
        foot.setStyleSheet("#PanelFooter { background: transparent; }")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(16, 10, 16, 12)
        fl.setSpacing(6)
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self.export_btn = W.primary_button("នាំចេញវីដេអូ MP4 (Export)", height=36)
        self.export_btn.clicked.connect(lambda: self.exportRequested.emit(self.current_quality()))
        btn_row.addWidget(self.export_btn, 1)

        self.cancel_btn = QPushButton("បោះបង់ (Cancel)")
        self.cancel_btn.setFixedHeight(36)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setStyleSheet(
            f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
            f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')}; }}"
        )
        self.cancel_btn.clicked.connect(self.cancelRequested)
        self.cancel_btn.hide()
        btn_row.addWidget(self.cancel_btn)
        fl.addLayout(btn_row)

        # Live export progress bar + % indicator (visible while exporting)
        self.prog_wrap = QWidget()
        self.prog_wrap.setObjectName("ExportProgWrap")
        self.prog_wrap.setStyleSheet("#ExportProgWrap { background: transparent; }")
        pw_lay = QHBoxLayout(self.prog_wrap)
        pw_lay.setContentsMargins(0, 2, 0, 0)
        pw_lay.setSpacing(8)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setTextVisible(False)
        pw_lay.addWidget(self.progress_bar, 1)
        self.progress_pct = W.label("0%", tokens.TYPE_SIZE["meta"], 700, "accent.link", mono=True)
        self.progress_pct.setFixedWidth(38)
        self.progress_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pw_lay.addWidget(self.progress_pct)
        self.prog_wrap.hide()
        fl.addWidget(self.prog_wrap)

        self.status_label = W.label(
            "ប្រើ NVIDIA NVENC GPU / FFmpeg + អក្សរខ្មែរ Kantumruy Pro",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        self.status_label.setWordWrap(True)
        fl.addWidget(self.status_label)
        outer.addWidget(foot)

    def set_summary(self, quality: str, encoder: str, burn: bool, srt: bool) -> None:
        self.summary_values["quality"].setText(QUALITY_SHORT.get(quality, quality))
        self.summary_values["encoder"].setText(encoder)
        self.summary_values["subs"].setText(subs_summary(burn, srt))
        self.set_quality(quality)

    def current_quality(self) -> str:
        return str(self.quality_combo.currentData() or "original")

    def set_quality(self, quality: str) -> None:
        idx = self.quality_combo.findData(str(quality or "original"))
        if idx >= 0:
            self.quality_combo.setCurrentIndex(idx)

    def set_exporting(self, active: bool) -> None:
        self.export_btn.setEnabled(not active)
        self.cancel_btn.setVisible(active)
        self.prog_wrap.setVisible(active)
        if active:
            self.set_progress(2)
        else:
            self.progress_bar.setValue(0)
            self.progress_pct.setText("0%")

    def set_progress(self, pct: int, message: str = "") -> None:
        if pct >= 0:
            v = max(0, min(100, int(pct)))
            self.progress_bar.setValue(v)
            self.progress_pct.setText(f"{v}%")
        if message:
            self.status_label.setText(message)

    def update_project(self, p: Project) -> None:
        self._syncing = True
        try:
            v_info = p.settings.get("default_voice") or {}
            v_eng = str(v_info.get("engine") or "edge")
            v_id = str(v_info.get("voice_id") or "piseth")
            if v_eng in ("clone", "voxcpm"):
                self.voice_seg.set_value("clone")
                v_lbl = str(v_info.get("label") or v_id)
                self.voice_engine_hint.setText(f"ប្រើសំឡេង Clone «{v_lbl}» (VoxCPM GPU)")
                self.voice_engine_hint.setProperty("_theme_fg", "status.stale.fg")
                self.voice_engine_hint.setStyleSheet(f"color: {C('status.stale.fg')}; background: transparent;")
            else:
                key = "sreymom" if v_id == "sreymom" else "piseth"
                self.voice_seg.set_value(key)
                self.voice_engine_hint.setText("ប្រើ Microsoft Edge Neural TTS លឿន (មិនផ្ទុក VoxCPM)")
                self.voice_engine_hint.setProperty("_theme_fg", "status.ready.fg")
                self.voice_engine_hint.setStyleSheet(f"color: {C('status.ready.fg')}; background: transparent;")

            aspect = (p.settings.get("canvas") or {}).get("aspect", "original")
            self.aspect_seg.set_value(aspect)
            orig = p.timeline.track("orig_audio")
            self.keep_orig_chk.setChecked(not orig.muted)
            pct = max(0, min(100, int(round(orig.gain * 100))))
            self.vol_slider.setValue(pct)
            self.vol_slider.setEnabled(not orig.muted)
            self.vol_label.setText(f"{pct}%")
            self.export_btn.setEnabled(bool(p.media))
        finally:
            self._syncing = False

    def _on_aspect_changed(self, aspect: str) -> None:
        if not self._syncing:
            self.aspectChanged.emit(aspect)

    def _on_voice_quick_changed(self, key: str) -> None:
        if not self._syncing:
            self.voiceQuickChosen.emit(key)

    def _on_audio_changed(self, checked: bool) -> None:
        self.vol_slider.setEnabled(checked)
        if not self._syncing:
            self.origAudioChanged.emit(not checked, self.vol_slider.value() / 100.0)

    def _on_vol_changed(self, val: int) -> None:
        self.vol_label.setText(f"{val}%")
        if not self._syncing:
            self.origAudioChanged.emit(not self.keep_orig_chk.isChecked(), val / 100.0)

    def retheme(self) -> None:
        self.quality_combo.setStyleSheet(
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
        self.keep_orig_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.cancel_btn.setStyleSheet(
            f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
            f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')}; }}"
        )
