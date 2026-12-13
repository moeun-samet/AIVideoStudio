"""Settings panel (left rail 'settings' tab): Gemini & Groq API Keys management plus
1-click VoxCPM Voice Cloning Engine installer/uninstaller with live progress & Cancel."""
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.services import voxcpm_engine_installer as vox_inst
from src.ui_qt import widgets as W
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens

C = tokens.color

GEMINI_KEY_URL = "https://aistudio.google.com/app/apikey"
GROQ_KEY_URL = "https://console.groq.com/keys"

_LINK_BTN_QSS = (
    f"QPushButton {{ background: transparent; color: {C('accent.link')}; border: none;"
    f" padding: 0 4px; font-weight: 600; text-decoration: underline; }}"
    f"QPushButton:hover {{ color: {C('text.primary')}; }}"
)

_INPUT_QSS = (
    f"QLineEdit {{ background: {C('bg.input')}; color: {C('text.primary')};"
    f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
    f" padding: 6px 10px; min-height: 20px; }}"
    f"QLineEdit:focus {{ border-color: {C('accent')}; }}"
)

_DANGER_BTN_QSS = (
    f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
    f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
    f" padding: 0 12px; font-weight: 600; }}"
    f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')};"
    f" color: {C('danger.hover.fg')}; }}"
)


class SettingsPanel(Panel):
    keysSaved = Signal(str, str)       # (gemini_key, groq_key)
    installVoxcpmRequested = Signal()
    cancelVoxcpmRequested = Signal()
    uninstallVoxcpmRequested = Signal()

    def __init__(self, config: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None):
        super().__init__("ការកំណត់ (Settings)", "API & AI", parent)
        self._installing = False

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
        lay.setContentsMargins(14, 14, 14, 16)
        lay.setSpacing(10)

        # 1. AI API Keys (Gemini & Groq)
        lay.addWidget(W.label("កូនសោ AI (API Keys)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        # Gemini Key + direct "Get Key" link button
        g_hdr = QHBoxLayout()
        g_hdr.setContentsMargins(0, 0, 0, 0)
        g_hdr.addWidget(W.label("Gemini API Key (វិភាគវីដេអូ)", tokens.TYPE_SIZE["meta"], 500, "text.primary"))
        g_hdr.addStretch(1)
        self.gemini_link_btn = QPushButton("យក Key ឥតគិតថ្លៃ ↗")
        self.gemini_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gemini_link_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.gemini_link_btn.setStyleSheet(_LINK_BTN_QSS)
        self.gemini_link_btn.setToolTip(GEMINI_KEY_URL)
        self.gemini_link_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GEMINI_KEY_URL)))
        g_hdr.addWidget(self.gemini_link_btn)
        lay.addLayout(g_hdr)

        g_row = QHBoxLayout()
        g_row.setContentsMargins(0, 0, 0, 0)
        g_row.setSpacing(4)
        self.gemini_input = QLineEdit()
        self.gemini_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_input.setPlaceholderText("AIzaSy...")
        self.gemini_input.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"]))
        self.gemini_input.setStyleSheet(_INPUT_QSS)
        g_row.addWidget(self.gemini_input, 1)
        self.gemini_eye = W.ghost_button("បង្ហាញ", height=32)
        self.gemini_eye.setCheckable(True)
        self.gemini_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gemini_eye.toggled.connect(lambda on: self._toggle_echo(self.gemini_input, self.gemini_eye, on))
        g_row.addWidget(self.gemini_eye)
        lay.addLayout(g_row)

        # Groq Key + direct "Get Key" link button
        q_hdr = QHBoxLayout()
        q_hdr.setContentsMargins(0, 0, 0, 0)
        q_hdr.addWidget(W.label("Groq API Key (ស្គ្រីប AI លឿន)", tokens.TYPE_SIZE["meta"], 500, "text.primary"))
        q_hdr.addStretch(1)
        self.groq_link_btn = QPushButton("យក Key ឥតគិតថ្លៃ ↗")
        self.groq_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.groq_link_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.groq_link_btn.setStyleSheet(_LINK_BTN_QSS)
        self.groq_link_btn.setToolTip(GROQ_KEY_URL)
        self.groq_link_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GROQ_KEY_URL)))
        q_hdr.addWidget(self.groq_link_btn)
        lay.addLayout(q_hdr)

        q_row = QHBoxLayout()
        q_row.setContentsMargins(0, 0, 0, 0)
        q_row.setSpacing(4)
        self.groq_input = QLineEdit()
        self.groq_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.groq_input.setPlaceholderText("gsk_...")
        self.groq_input.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"]))
        self.groq_input.setStyleSheet(_INPUT_QSS)
        q_row.addWidget(self.groq_input, 1)
        self.groq_eye = W.ghost_button("បង្ហាញ", height=32)
        self.groq_eye.setCheckable(True)
        self.groq_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self.groq_eye.toggled.connect(lambda on: self._toggle_echo(self.groq_input, self.groq_eye, on))
        q_row.addWidget(self.groq_eye)
        lay.addLayout(q_row)

        self.save_keys_btn = W.primary_button("រក្សាទុក API Keys (Save)", height=34)
        self.save_keys_btn.clicked.connect(self._on_save_keys)
        lay.addWidget(self.save_keys_btn)

        self.keys_status = W.label("", tokens.TYPE_SIZE["meta"], 400, "status.ready.fg")
        self.keys_status.setWordWrap(True)
        lay.addWidget(self.keys_status)

        lay.addWidget(W.divider(False))

        # 2. VoxCPM Engine Installer
        lay.addWidget(W.label("ប្រព័ន្ធ Clone សំឡេង (VoxCPM Engine)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.vox_status = W.label("", tokens.TYPE_SIZE["body"], 600, "text.primary")
        self.vox_status.setWordWrap(True)
        lay.addWidget(self.vox_status)

        self.vox_hint = W.label(
            "ដំឡើង VoxCPM ដើម្បីប្រើមុខងារ Clone សំឡេងផ្ទាល់ខ្លួនបន្ទាប់ពី Setup កម្មវិធី។",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        self.vox_hint.setWordWrap(True)
        lay.addWidget(self.vox_hint)

        self.vox_progress = QProgressBar()
        self.vox_progress.setRange(0, 100)
        self.vox_progress.setValue(0)
        self.vox_progress.setFixedHeight(8)
        self.vox_progress.setTextVisible(False)
        self.vox_progress.setStyleSheet(
            f"QProgressBar {{ background: {C('bg.input')}; border: none; border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background: {C('accent')}; border-radius: 4px; }}"
        )
        self.vox_progress.hide()
        lay.addWidget(self.vox_progress)

        self.vox_log = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.vox_log.setWordWrap(True)
        lay.addWidget(self.vox_log)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self.install_btn = W.primary_button("ដំឡើង VoxCPM (Install)", height=34)
        self.install_btn.clicked.connect(self.installVoxcpmRequested)
        btn_row.addWidget(self.install_btn, 1)

        self.cancel_install_btn = QPushButton("បោះបង់ (Cancel)")
        self.cancel_install_btn.setFixedHeight(34)
        self.cancel_install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_install_btn.setStyleSheet(_DANGER_BTN_QSS)
        self.cancel_install_btn.clicked.connect(self.cancelVoxcpmRequested)
        self.cancel_install_btn.hide()
        btn_row.addWidget(self.cancel_install_btn)

        self.uninstall_btn = W.secondary_button("លុបចេញ", height=34)
        self.uninstall_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.uninstall_btn.clicked.connect(self.uninstallVoxcpmRequested)
        self.uninstall_btn.hide()
        btn_row.addWidget(self.uninstall_btn)
        lay.addLayout(btn_row)

        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        if config is not None:
            self.load_config(config)
        self.refresh_engine_status()

    def load_config(self, cfg: Dict[str, Any]) -> None:
        self.gemini_input.setText(str(cfg.get("gemini_api_key") or ""))
        self.groq_input.setText(str(cfg.get("groq_api_key") or ""))

    def refresh_engine_status(self) -> None:
        loc = vox_inst.resolve_engine()
        if loc is not None:
            kind_lbl = "Add-on" if loc.kind == "installed" else "Local Studio"
            self.vox_status.setText(f"រួចរាល់ (Installed · {kind_lbl})")
            self.vox_status.setStyleSheet(f"color: {C('status.ready.fg')}; background: transparent;")
            self.install_btn.setText("ដំឡើងឡើងវិញ (Reinstall)")
            self.uninstall_btn.setVisible(loc.kind == "installed" and not self._installing)
        else:
            gb = vox_inst.estimated_download_gb()
            gpu = "NVIDIA GPU" if vox_inst.has_nvidia_gpu() else "CPU"
            self.vox_status.setText(f"មិនទាន់បានដំឡើង ({gpu} · ~{gb:.1f} GB)")
            self.vox_status.setStyleSheet(f"color: {C('status.stale.fg')}; background: transparent;")
            self.install_btn.setText("ដំឡើង VoxCPM (Install)")
            self.uninstall_btn.hide()

    def set_installing(self, active: bool, fraction: float = 0.0, message: str = "") -> None:
        self._installing = active
        self.install_btn.setEnabled(not active)
        self.cancel_install_btn.setVisible(active)
        self.vox_progress.setVisible(active)
        if active:
            self.uninstall_btn.hide()
            self.vox_progress.setValue(max(0, min(100, int(round(fraction * 100)))))
        if message:
            self.vox_log.setText(message)
        if not active:
            self.refresh_engine_status()

    def _toggle_echo(self, edit: QLineEdit, btn: QPushButton, show: bool) -> None:
        edit.setEchoMode(QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password)
        btn.setText("លាក់" if show else "បង្ហាញ")

    def _on_save_keys(self) -> None:
        g = self.gemini_input.text().strip()
        q = self.groq_input.text().strip()
        self.keysSaved.emit(g, q)
        self.keys_status.setText("បានរក្សាទុក API Keys ជោគជ័យ!")
