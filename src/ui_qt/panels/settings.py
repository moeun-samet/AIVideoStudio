"""Settings panel (left rail 'settings' tab) with 2-tab Navbar:
  1. ពណ៌កម្មវិធី (Theme): Full-app live Color Customizer (8 curated Theme Presets +
     5 custom QColorDialog pickers for Accent, Background, Left Panel, Topbar/Timeline
     Surface, and Text & Icons + 1-click Reset Default) with automatic persistence.
  2. API & VoxCPM: Gemini & Groq API Keys management plus 1-click VoxCPM Voice Cloning
     Engine installer/uninstaller with live progress & Cancel.
"""
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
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

COLOR_ROLES = (
    ("accent", "ពណ៌ចម្បង (Accent / ប៊ូតុង)", "ប៊ូតុងសំខាន់, Slider, ផ្ទាំងកំពុងជ្រើស"),
    ("bg", "ពណ៌ផ្ទៃក្រោយ (Background)", "ផ្ទៃក្រោយកម្មវិធី និងតំបន់ Preview"),
    ("panel", "ពណ៌ផ្ទាំងខាងឆ្វេង (Panel)", "ផ្ទាំងមុខងារខាងឆ្វេង និង Ruler"),
    ("surface", "ពណ៌របារលើ & Timeline", "TopBar, របារម៉ឺនុយ, Timeline និងក្បាលកម្មវិធី"),
    ("text", "ពណ៌អក្សរ & រូបតំណាង (Text)", "ពណ៌អក្សរ និង Icon ទូទាំងកម្មវិធី"),
)


def _link_btn_qss() -> str:
    return (
        f"QPushButton {{ background: transparent; color: {C('accent.link')}; border: none;"
        f" padding: 0 4px; font-weight: 600; text-decoration: underline; }}"
        f"QPushButton:hover {{ color: {C('text.primary')}; }}"
    )


def _input_qss() -> str:
    return (
        f"QLineEdit {{ background: {C('bg.input')}; color: {C('text.primary')};"
        f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
        f" padding: 6px 10px; min-height: 20px; }}"
        f"QLineEdit:focus {{ border-color: {C('accent')}; }}"
    )


def _danger_btn_qss() -> str:
    return (
        f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
        f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
        f" padding: 0 12px; font-weight: 600; }}"
        f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')};"
        f" color: {C('danger.hover.fg')}; }}"
    )


class ThemePresetCard(QPushButton):
    """Clickable theme preset tile showing a mini 3-dot colour preview + Khmer label."""

    def __init__(self, preset: Dict[str, str], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.preset = dict(preset)
        self.preset_id = preset["id"]
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(48)
        self.setToolTip(f"{preset['label']} ({preset['accent']})")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)

        # Mini colour preview strip (bg, surface, accent) — always displays preset's true colours
        dots = QFrame()
        dots.setProperty("_theme_fixed", True)
        dots.setFixedSize(36, 26)
        dots.setStyleSheet(
            f"QFrame {{ background: {preset['bg']}; border: 1px solid {preset['surface']};"
            f" border-radius: 5px; }}"
        )
        dl = QHBoxLayout(dots)
        dl.setContentsMargins(3, 3, 3, 3)
        dl.setSpacing(2)
        for col in (preset["panel"], preset["accent"]):
            sw = QFrame()
            sw.setProperty("_theme_fixed", True)
            sw.setStyleSheet(f"background: {col}; border: none; border-radius: 3px;")
            dl.addWidget(sw)
        dots.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(dots)

        self.name_lbl = QLabel(preset["label"])
        self.name_lbl.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.name_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.name_lbl, 1)

        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(
            f"QPushButton {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1.5px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0; text-align: left; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; border-color: {C('border.hover')}; }}"
            f"QPushButton:checked {{ background: {C('accent.soft.bg')}; border: 2px solid {C('accent')}; }}"
        )
        self.name_lbl.setStyleSheet(f"color: {C('text.primary')}; background: transparent;")


class ColorPickerRow(QFrame):
    """One customisable colour row: title + hint on left, live swatch + hex + pick trigger on right."""
    pickRequested = Signal(str)  # role key

    def __init__(self, role: str, title: str, hint: str, initial_hex: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.role = role
        self._hex = initial_hex.upper()
        self.setObjectName("ColorPickerRow")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(8)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(1)
        self.title_lbl = W.label(title, tokens.TYPE_SIZE["meta"], 600, "text.primary")
        self.hint_lbl = W.label(hint, 11, 400, "text.tertiary")
        self.hint_lbl.setWordWrap(True)
        txt_col.addWidget(self.title_lbl)
        txt_col.addWidget(self.hint_lbl)
        lay.addLayout(txt_col, 1)

        self.hex_lbl = W.label(self._hex, 11, 600, "text.secondary", mono=True)
        lay.addWidget(self.hex_lbl)

        self.swatch_btn = QPushButton("")
        self.swatch_btn.setProperty("_theme_fixed", True)
        self.swatch_btn.setFixedSize(34, 26)
        self.swatch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swatch_btn.setToolTip(f"ចុចដើម្បីរើសពណ៌៖ {title}")
        self.swatch_btn.clicked.connect(lambda: self.pickRequested.emit(self.role))
        lay.addWidget(self.swatch_btn)

        self.set_color(self._hex)
        self.retheme()

    def set_color(self, hex_color: str) -> None:
        self._hex = str(hex_color or "#6D5DFC").upper()
        self.hex_lbl.setText(self._hex)
        self._apply_swatch_style()

    def color_hex(self) -> str:
        return self._hex

    def _apply_swatch_style(self) -> None:
        self.swatch_btn.setStyleSheet(
            f"QPushButton {{ background: {self._hex}; border: 2px solid {C('border.strong')};"
            f" border-radius: 6px; min-height: 24px; max-height: 26px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: {C('accent')}; }}"
        )

    def retheme(self) -> None:
        self.setStyleSheet(
            f"#ColorPickerRow {{ background: {C('bg.input')}; border: 1px solid {C('border.default')};"
            f" border-radius: {tokens.RADIUS['control']}px; }}"
        )
        self._apply_swatch_style()


class StorageBucketRow(QFrame):
    """One storage category row showing title, hint, live size badge, and 1-click Clear button."""
    clearClicked = Signal(str)

    def __init__(self, key: str, title: str, hint: str, danger: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.key = key
        self._danger = danger
        self.setObjectName("StorageBucketRow")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self.title_lbl = W.label(title, tokens.TYPE_SIZE["meta"], 600, "text.primary")
        self.title_lbl.setWordWrap(True)
        top.addWidget(self.title_lbl, 1)

        self.size_lbl = W.label("0 B", tokens.TYPE_SIZE["meta"], 700, "accent.link", mono=True)
        top.addWidget(self.size_lbl)
        outer.addLayout(top)

        bot = QHBoxLayout()
        bot.setContentsMargins(0, 0, 0, 0)
        bot.setSpacing(6)
        self.hint_lbl = W.label(hint, 11, 400, "text.tertiary")
        self.hint_lbl.setWordWrap(True)
        bot.addWidget(self.hint_lbl, 1)

        self.clear_btn = QPushButton("សម្អាត")
        self.clear_btn.setFixedHeight(24)
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setFont(fonts.ui_font(11, 600))
        self.clear_btn.clicked.connect(lambda: self.clearClicked.emit(self.key))
        bot.addWidget(self.clear_btn)
        outer.addLayout(bot)

        self.retheme()

    def set_bucket(self, label_km: str, formatted_size: str, file_count: int, bytes_size: int) -> None:
        self.title_lbl.setText(label_km)
        self.size_lbl.setText(formatted_size)
        self.size_lbl.setToolTip(f"{file_count} ឯកសារ")
        self.clear_btn.setEnabled(bytes_size > 0 or file_count > 0)

    def retheme(self) -> None:
        self.setStyleSheet(
            f"#StorageBucketRow {{ background: {C('bg.input')}; border: 1px solid {C('border.default')};"
            f" border-radius: {tokens.RADIUS['control']}px; }}"
        )
        if self._danger:
            self.clear_btn.setStyleSheet(
                f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
                f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
                f" padding: 0 10px; min-height: 24px; max-height: 24px; }}"
                f"QPushButton:hover {{ background: {C('danger.hover.bg')}; color: {C('danger.hover.fg')}; }}"
                f"QPushButton:disabled {{ background: transparent; color: {C('text.disabled')};"
                f" border-color: {C('border.subtle')}; }}"
            )
        else:
            self.clear_btn.setStyleSheet(
                f"QPushButton {{ background: {C('bg.surface')}; color: {C('text.primary')};"
                f" border: 1px solid {C('border.strong')}; border-radius: {tokens.RADIUS['control']}px;"
                f" padding: 0 10px; min-height: 24px; max-height: 24px; }}"
                f"QPushButton:hover {{ background: {C('bg.hover')}; border-color: {C('accent')}; }}"
                f"QPushButton:disabled {{ background: transparent; color: {C('text.disabled')};"
                f" border-color: {C('border.subtle')}; }}"
            )


class SettingsPanel(Panel):
    keysSaved = Signal(str, str)       # (gemini_key, groq_key)
    installVoxcpmRequested = Signal()
    cancelVoxcpmRequested = Signal()
    uninstallVoxcpmRequested = Signal()
    themeChanged = Signal(dict)        # {"preset": ..., "accent": ..., "bg": ..., "panel": ..., "surface": ..., "text": ...}
    themePreviewed = Signal(dict)      # live drag preview (no disk write until accepted)
    themeResetRequested = Signal()
    storageRefreshRequested = Signal()
    storageClearRequested = Signal(list)   # list of category keys
    autoCleanToggled = Signal(bool)

    def __init__(self, config: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None):
        super().__init__("ការកំណត់ (Settings)", "Theme · API · Data", parent)
        self._installing = False
        self._theme_cfg: Dict[str, str] = tokens.current_theme_config()

        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top 3-tab sub-navbar: ពណ៌ (Theme) | API & VoxCPM | សម្អាត (Storage)
        nav_wrap = QWidget()
        nav_wrap.setObjectName("SettingsNavWrap")
        nav_wrap.setStyleSheet("#SettingsNavWrap { background: transparent; }")
        nav_lay = QVBoxLayout(nav_wrap)
        nav_lay.setContentsMargins(10, 10, 10, 6)
        nav_lay.setSpacing(0)
        self.nav_seg = W.Segmented(
            [("theme", "ពណ៌"), ("api", "API & VoxCPM"), ("storage", "សម្អាត Data")],
            value="theme",
            height=30,
        )
        self.nav_seg.changed.connect(self._on_nav_changed)
        nav_lay.addWidget(self.nav_seg)
        outer.addWidget(nav_wrap)

        self.nav_stack = QStackedWidget()
        self.nav_stack.setObjectName("SettingsStack")
        self.nav_stack.setStyleSheet("#SettingsStack { background: transparent; }")
        self.nav_stack.addWidget(self._build_theme_page())
        self.nav_stack.addWidget(self._build_api_page())
        self.nav_stack.addWidget(self._build_storage_page())
        outer.addWidget(self.nav_stack, 1)

        if config is not None:
            self.load_config(config)
        self.sync_theme_ui(self._theme_cfg)
        self.refresh_engine_status()

    # ------------------------------------------------------------------ Page 1: Theme & Color Customizer
    def _build_theme_page(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("ScrollBody")
        content.setStyleSheet("#ScrollBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(12, 6, 12, 16)
        lay.setSpacing(10)

        lay.addWidget(W.label("ពណ៌គំរូស្រាប់ (Theme Presets)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.preset_cards: Dict[str, ThemePresetCard] = {}
        for i, preset in enumerate(tokens.THEME_PRESETS):
            card = ThemePresetCard(preset)
            card.clicked.connect(lambda _=False, pid=preset["id"]: self.select_preset(pid))
            grid.addWidget(card, i // 2, i % 2)
            self.preset_cards[preset["id"]] = card
        lay.addLayout(grid)

        lay.addWidget(W.divider(False))

        lay.addWidget(W.label("កែពណ៌ផ្ទាល់ខ្លួនទូទាំងកម្មវិធី (Custom Colors)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        custom_hint = W.label(
            "ចុចលើប្រអប់ពណ៌នីមួយៗ ដើម្បីកែពណ៌ផ្ទាល់ភ្លាមៗ — មើលឃើញលទ្ធផល Live!",
            11,
            400,
            "text.tertiary",
        )
        custom_hint.setWordWrap(True)
        lay.addWidget(custom_hint)

        self.color_rows: Dict[str, ColorPickerRow] = {}
        for role, title, hint in COLOR_ROLES:
            row = ColorPickerRow(role, title, hint, self._theme_cfg.get(role, "#6D5DFC"))
            row.pickRequested.connect(self._open_color_picker)
            lay.addWidget(row)
            self.color_rows[role] = row

        self.reset_theme_btn = W.secondary_button("កំណត់ពណ៌ដើមវិញ (Reset Default)", height=34)
        self.reset_theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_theme_btn.clicked.connect(self._on_reset_theme)
        lay.addWidget(self.reset_theme_btn)

        self.theme_status = W.label(
            "ពណ៌ដែលអ្នកកែនឹងរក្សាទុកស្វ័យប្រវត្តិ រាល់ពេលបើកកម្មវិធីលើកក្រោយ។",
            11,
            400,
            "text.secondary",
        )
        self.theme_status.setWordWrap(True)
        lay.addWidget(self.theme_status)

        lay.addStretch(1)
        scroll.setWidget(content)
        return scroll

    # ------------------------------------------------------------------ Page 2: API Keys & VoxCPM
    def _build_api_page(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("ScrollBody")
        content.setStyleSheet("#ScrollBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(14, 8, 14, 16)
        lay.setSpacing(10)

        # 1. AI API Keys (Gemini & Groq)
        lay.addWidget(W.label("កូនសោ AI (API Keys)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        g_hdr = QHBoxLayout()
        g_hdr.setContentsMargins(0, 0, 0, 0)
        g_hdr.addWidget(W.label("Gemini API Key (វិភាគវីដេអូ)", tokens.TYPE_SIZE["meta"], 500, "text.primary"))
        g_hdr.addStretch(1)
        self.gemini_link_btn = QPushButton("យក Key ឥតគិតថ្លៃ ↗")
        self.gemini_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gemini_link_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.gemini_link_btn.setStyleSheet(_link_btn_qss())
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
        self.gemini_input.setStyleSheet(_input_qss())
        g_row.addWidget(self.gemini_input, 1)
        self.gemini_eye = W.ghost_button("បង្ហាញ", height=32)
        self.gemini_eye.setCheckable(True)
        self.gemini_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gemini_eye.toggled.connect(lambda on: self._toggle_echo(self.gemini_input, self.gemini_eye, on))
        g_row.addWidget(self.gemini_eye)
        lay.addLayout(g_row)

        q_hdr = QHBoxLayout()
        q_hdr.setContentsMargins(0, 0, 0, 0)
        q_hdr.addWidget(W.label("Groq API Key (ស្គ្រីប AI លឿន)", tokens.TYPE_SIZE["meta"], 500, "text.primary"))
        q_hdr.addStretch(1)
        self.groq_link_btn = QPushButton("យក Key ឥតគិតថ្លៃ ↗")
        self.groq_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.groq_link_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.groq_link_btn.setStyleSheet(_link_btn_qss())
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
        self.groq_input.setStyleSheet(_input_qss())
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
        self._style_vox_progress()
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
        self.cancel_install_btn.setStyleSheet(_danger_btn_qss())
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
        return scroll

    # ------------------------------------------------------------------ Page 3: Storage & Clear Data
    def _build_storage_page(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("ScrollBody")
        content.setStyleSheet("#ScrollBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(12, 8, 12, 16)
        lay.setSpacing(10)

        # Summary card
        self.storage_summary_card = QFrame()
        self.storage_summary_card.setObjectName("StorageSummaryCard")
        sc_lay = QVBoxLayout(self.storage_summary_card)
        sc_lay.setContentsMargins(12, 10, 12, 10)
        sc_lay.setSpacing(4)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addWidget(W.label("ទំហំទិន្នន័យសរុប (PC Storage)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        top_row.addStretch(1)
        self.storage_refresh_btn = W.ghost_button("ពិនិត្យឡើងវិញ", height=24)
        self.storage_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.storage_refresh_btn.clicked.connect(self.storageRefreshRequested)
        top_row.addWidget(self.storage_refresh_btn)
        sc_lay.addLayout(top_row)

        self.storage_total_lbl = W.label("កំពុងគណនា...", 18, 700, "text.primary", mono=True)
        sc_lay.addWidget(self.storage_total_lbl)
        self.storage_files_lbl = W.label("0 ឯកសារ", 11, 400, "text.tertiary")
        sc_lay.addWidget(self.storage_files_lbl)
        lay.addWidget(self.storage_summary_card)

        # 1-click primary Clear All Cache & Temp button
        self.clear_all_cache_btn = W.primary_button("សម្អាត Cache & Temp ទាំងអស់ (Clear Data)", height=36)
        self.clear_all_cache_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_all_cache_btn.setToolTip("សម្អាត TTS Cache, Proxy វីដេអូ និង Temp ទាំងអស់ដោយសុវត្ថិភាព")
        self.clear_all_cache_btn.clicked.connect(
            lambda: self.storageClearRequested.emit(["tts_cache", "project_caches", "temp_files"])
        )
        lay.addWidget(self.clear_all_cache_btn)

        # Per-category breakdown rows
        lay.addWidget(W.label("លម្អិតតាមប្រភេទទិន្នន័យ", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.storage_rows: Dict[str, StorageBucketRow] = {}
        specs = (
            ("project_caches", "Cache វីដេអូ & សំឡេងគម្រោង", "Proxy វីដេអូ, Thumbnail និង Take សំឡេង", False),
            ("tts_cache", "សំឡេង TTS Cache", "សំឡេង ពិសិដ្ឋ / ស្រីមុំ / Clone ដែលរក្សាទុក", False),
            ("temp_files", "ឯកសារបណ្តោះអាសន្ន & Logs", "ឯកសារ Temp Export និងកំណត់ហេតុ", False),
            ("old_projects", "គម្រោងចាស់ៗ (Old Projects)", "លុបគម្រោងចាស់ៗ លើកលែងគម្រោងកំពុងបើក", True),
        )
        for key, title, hint, is_danger in specs:
            row = StorageBucketRow(key, title, hint, danger=is_danger)
            row.clearClicked.connect(lambda k: self.storageClearRequested.emit([k]))
            lay.addWidget(row)
            self.storage_rows[key] = row

        # Full Deep Clean button (Cache + Temp + Old Projects)
        self.clear_deep_btn = QPushButton("សម្អាតជ្រៅ (Cache + គម្រោងចាស់ៗទាំងអស់)")
        self.clear_deep_btn.setFixedHeight(34)
        self.clear_deep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_deep_btn.setStyleSheet(_danger_btn_qss())
        self.clear_deep_btn.clicked.connect(
            lambda: self.storageClearRequested.emit(["tts_cache", "project_caches", "temp_files", "old_projects"])
        )
        lay.addWidget(self.clear_deep_btn)

        # Auto-clean temp on startup checkbox
        self.auto_clean_chk = QCheckBox("សម្អាត Temp ចាស់ៗស្វ័យប្រវត្តិពេលបើកកម្មវិធី")
        self.auto_clean_chk.setChecked(True)
        self.auto_clean_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_clean_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 500))
        self.auto_clean_chk.toggled.connect(self.autoCleanToggled)
        lay.addWidget(self.auto_clean_chk)

        self.storage_status = W.label("", tokens.TYPE_SIZE["meta"], 500, "status.ready.fg")
        self.storage_status.setWordWrap(True)
        lay.addWidget(self.storage_status)

        safety_note = W.label(
            "សុវត្ថិភាព៖ ការសម្អាតមិនលុប API Keys, ពណ៌កម្មវិធី, សំឡេង Clone ឬវីដេអូដែលបាន Export រួចឡើយ។",
            11,
            400,
            "text.tertiary",
        )
        safety_note.setWordWrap(True)
        lay.addWidget(safety_note)

        lay.addStretch(1)
        scroll.setWidget(content)
        self._style_storage_card()
        return scroll

    def _style_storage_card(self) -> None:
        self.storage_summary_card.setStyleSheet(
            f"#StorageSummaryCard {{ background: {C('bg.input')}; border: 1px solid {C('border.strong')};"
            f" border-radius: {tokens.RADIUS['card']}px; }}"
        )

    def update_storage_report(self, report, status_msg: str = "") -> None:
        self.storage_total_lbl.setText(report.total_formatted)
        self.storage_files_lbl.setText(
            f"{report.total_files} ឯកសារ · Cache អាចសម្អាតបាន៖ {report.safe_cache_formatted}"
        )
        for key, row in self.storage_rows.items():
            b = report.buckets.get(key)
            if b is not None:
                row.set_bucket(b.label_km, b.formatted, b.file_count, b.bytes_size)
        self.clear_all_cache_btn.setEnabled(report.safe_cache_bytes > 0)
        self.clear_deep_btn.setEnabled(report.total_bytes > 0)
        if status_msg:
            self.storage_status.setText(status_msg)

    # ------------------------------------------------------------------ Theme actions & live sync
    def _on_nav_changed(self, key: str) -> None:
        idx = {"theme": 0, "api": 1, "storage": 2}.get(key, 0)
        self.nav_stack.setCurrentIndex(idx)
        if key == "storage":
            self.storageRefreshRequested.emit()

    def select_preset(self, preset_id: str) -> None:
        preset = tokens.get_theme_preset(preset_id)
        if not preset:
            return
        cfg = {
            "preset": preset["id"],
            "accent": preset["accent"],
            "bg": preset["bg"],
            "panel": preset["panel"],
            "surface": preset["surface"],
            "text": preset["text"],
        }
        self._theme_cfg = dict(cfg)
        self.sync_theme_ui(cfg)
        self.themeChanged.emit(dict(cfg))

    def set_color_role(self, role: str, hex_color: str) -> None:
        if role not in self.color_rows:
            return
        norm = str(hex_color or "").strip().upper()
        if not (norm.startswith("#") and len(norm) == 7):
            return
        cfg = dict(self._theme_cfg)
        cfg[role] = norm
        cfg["preset"] = "custom"
        self._theme_cfg = cfg
        self.sync_theme_ui(cfg)
        self.themeChanged.emit(dict(cfg))

    def _preview_color_role(self, role: str, col: QColor) -> None:
        if not col.isValid() or role not in self.color_rows:
            return
        cfg = dict(self._theme_cfg)
        cfg[role] = col.name().upper()
        cfg["preset"] = "custom"
        self._theme_cfg = cfg
        self.sync_theme_ui(cfg)
        self.themePreviewed.emit(dict(cfg))

    def _open_color_picker(self, role: str) -> None:
        cur_hex = self._theme_cfg.get(role, tokens.DEFAULT_THEME_BASE.get(role, "#6D5DFC"))
        title = next((t for r, t, _h in COLOR_ROLES if r == role), role)
        prev_cfg = dict(self._theme_cfg)
        dlg = QColorDialog(QColor(cur_hex), self)
        dlg.setWindowTitle(f"រើសពណ៌៖ {title}")
        dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        dlg.currentColorChanged.connect(lambda c: self._preview_color_role(role, c))
        if dlg.exec() == QColorDialog.DialogCode.Accepted and dlg.selectedColor().isValid():
            self.set_color_role(role, dlg.selectedColor().name().upper())
        else:
            self._theme_cfg = prev_cfg
            self.sync_theme_ui(prev_cfg)
            self.themeChanged.emit(dict(prev_cfg))

    def _on_reset_theme(self) -> None:
        self._theme_cfg = dict(tokens.DEFAULT_THEME_BASE)
        self.sync_theme_ui(self._theme_cfg)
        self.themeResetRequested.emit()

    def sync_theme_ui(self, cfg: Optional[Dict[str, str]] = None) -> None:
        data = dict(cfg or tokens.current_theme_config())
        self._theme_cfg = data
        active_preset = str(data.get("preset") or "custom")
        for pid, card in self.preset_cards.items():
            card.blockSignals(True)
            card.setChecked(pid == active_preset)
            card.blockSignals(False)
        for role, row in self.color_rows.items():
            if role in data:
                row.set_color(data[role])

    def _style_vox_progress(self) -> None:
        self.vox_progress.setStyleSheet(
            f"QProgressBar {{ background: {C('bg.input')}; border: none; border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background: {C('accent')}; border-radius: 4px; }}"
        )

    def retheme(self) -> None:
        self.gemini_link_btn.setStyleSheet(_link_btn_qss())
        self.groq_link_btn.setStyleSheet(_link_btn_qss())
        self.gemini_input.setStyleSheet(_input_qss())
        self.groq_input.setStyleSheet(_input_qss())
        self.cancel_install_btn.setStyleSheet(_danger_btn_qss())
        self.clear_deep_btn.setStyleSheet(_danger_btn_qss())
        self._style_storage_card()
        self._style_vox_progress()
        self.refresh_engine_status()

    # ------------------------------------------------------------------ Config & VoxCPM
    def load_config(self, cfg: Dict[str, Any]) -> None:
        self.gemini_input.setText(str(cfg.get("gemini_api_key") or ""))
        self.groq_input.setText(str(cfg.get("groq_api_key") or ""))
        self.auto_clean_chk.blockSignals(True)
        self.auto_clean_chk.setChecked(bool(cfg.get("auto_clean_temp", True)))
        self.auto_clean_chk.blockSignals(False)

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
