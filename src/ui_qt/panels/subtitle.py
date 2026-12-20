"""Subtitle panel (left rail 'subtitle' tab): Khmer subtitle burn-in toggle, color swatches,
font size, screen position, background box, karaoke highlight, and .SRT export."""
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from src.core import subtitle_style
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens

C = tokens.color

COLOR_SWATCHES = (
    ("yellow", "លឿង", "#FFD60A"),
    ("white", "ស", "#FFFFFF"),
    ("cyan", "ខៀវខ្ចី", "#5EEAD4"),
    ("pink", "ផ្កាឈូក", "#F9A8D4"),
)


class SubtitlePanel(Panel):
    styleChanged = Signal(dict)        # partial dict for project.subtitle_styles
    exportSrtRequested = Signal()
    splitSubtitleRequested = Signal()
    deleteSubtitleRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("អក្សររត់ (Subtitle)", "Khmer", parent)
        self._syncing = False
        self._color_key = "yellow"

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

        # 0. Quick Subtitle Cut/Trim actions (កាត់អក្សររត់)
        lay.addWidget(W.label("កាត់តអក្សររត់ (Subtitle Cut)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        cut_row = QHBoxLayout()
        cut_row.setContentsMargins(0, 0, 0, 0)
        cut_row.setSpacing(6)
        self.split_sub_btn = W.secondary_button("បំបែកអក្សររត់ (Split)", height=30)
        self.split_sub_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.split_sub_btn.clicked.connect(self.splitSubtitleRequested)
        cut_row.addWidget(self.split_sub_btn, 1)

        self.del_sub_btn = W.secondary_button("លុបឃ្លាត្រង់នេះ", height=30)
        self.del_sub_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_sub_btn.clicked.connect(self.deleteSubtitleRequested)
        cut_row.addWidget(self.del_sub_btn, 1)
        lay.addLayout(cut_row)

        lay.addWidget(W.divider(False))

        # 1. Burn subtitles toggle
        self.enable_chk = QCheckBox("បង្ហាញអក្សររត់លើវីដេអូ (Burn Subtitles)")
        self.enable_chk.setChecked(True)
        self.enable_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 500))
        self.enable_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.enable_chk.toggled.connect(lambda v: self._emit({"enabled": bool(v)}))
        lay.addWidget(self.enable_chk)

        lay.addWidget(W.divider(False))

        # 2. Color swatches
        lay.addWidget(W.label("ពណ៌អក្សរ (Text Color)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        sw_row = QHBoxLayout()
        sw_row.setContentsMargins(0, 0, 0, 0)
        sw_row.setSpacing(6)
        self.swatch_btns: Dict[str, QPushButton] = {}
        for key, label_km, hex_col in COLOR_SWATCHES:
            b = QPushButton(label_km)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(28)
            b.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
            b.setStyleSheet(
                f"QPushButton {{ background: {C('bg.input')}; color: {hex_col};"
                f" border: 1.5px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
                f" padding: 0 8px; }}"
                f"QPushButton:checked {{ border-color: {hex_col}; background: {C('bg.active')}; }}"
            )
            b.clicked.connect(lambda _=False, k=key: self._select_color(k))
            sw_row.addWidget(b, 1)
            self.swatch_btns[key] = b
        self.swatch_btns["yellow"].setChecked(True)
        lay.addLayout(sw_row)

        # 3. Font size slider
        sz_row = QHBoxLayout()
        sz_row.setContentsMargins(0, 0, 0, 0)
        sz_row.addWidget(W.label("ទំហំអក្សរ (Font Size)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        sz_row.addStretch(1)
        self.size_label = W.label("38 px", tokens.TYPE_SIZE["body"], 600, "text.primary", mono=True)
        sz_row.addWidget(self.size_label)
        lay.addLayout(sz_row)

        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(24, 56)
        self.size_slider.setValue(38)
        self.size_slider.valueChanged.connect(self._on_size_changed)
        lay.addWidget(self.size_slider)

        # 4. Position segmented
        lay.addWidget(W.label("ទីតាំងលើអេក្រង់ (Position)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.pos_seg = W.Segmented(
            [("bottom", "ខាងក្រោម"), ("center", "កណ្តាល"), ("top", "ខាងលើ")],
            value="bottom",
            height=30,
        )
        self.pos_seg.changed.connect(lambda v: self._emit({"position": v}))
        lay.addWidget(self.pos_seg)

        lay.addWidget(W.divider(False))

        # 5. Box & Karaoke options
        self.box_chk = QCheckBox("ប្រអប់ផ្ទៃក្រោយខ្មៅ (Background Box)")
        self.box_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.box_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.box_chk.toggled.connect(lambda v: self._emit({"box": bool(v)}))
        lay.addWidget(self.box_chk)

        self.karaoke_chk = QCheckBox("រត់ពណ៌តាមពាក្យនិយាយ (Karaoke)")
        self.karaoke_chk.setChecked(True)
        self.karaoke_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.karaoke_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.karaoke_chk.toggled.connect(lambda v: self._emit({"karaoke": bool(v)}))
        lay.addWidget(self.karaoke_chk)

        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # Pinned footer for .SRT export
        outer.addWidget(W.divider(False))
        foot = QWidget()
        foot.setObjectName("PanelFooter")
        foot.setStyleSheet("#PanelFooter { background: transparent; }")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(16, 10, 16, 12)
        self.srt_btn = W.secondary_button("នាំចេញឯកសារ .SRT (Export SRT)", height=34)
        self.srt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.srt_btn.clicked.connect(self.exportSrtRequested)
        fl.addWidget(self.srt_btn)
        outer.addWidget(foot)

    def retheme(self) -> None:
        for chk in (self.enable_chk, self.box_chk, self.karaoke_chk):
            chk.setStyleSheet(f"color: {C('text.primary')};")

    def update_project(self, p: Project) -> None:
        st = subtitle_style.default_style(p.subtitle_styles)
        self._syncing = True
        try:
            self.enable_chk.setChecked(bool(p.export.get("burn_subs", True)))
            hi = str(st.get("highlight", "")).upper()
            col = next((k for k, _km, hx in COLOR_SWATCHES if hx.upper() == hi), "yellow")
            self._color_key = col if col in self.swatch_btns else "yellow"
            for k, b in self.swatch_btns.items():
                b.setChecked(k == self._color_key)
            fs = max(24, min(56, int(st.get("size_px", 38))))
            self.size_slider.setValue(fs)
            self.size_label.setText(f"{fs} px")
            self.pos_seg.set_value(subtitle_style.band(float(st["pos"][1])))
            self.box_chk.setChecked(bool(st.get("box", False)))
            self.karaoke_chk.setChecked(bool(st.get("karaoke", True)))
            self.srt_btn.setEnabled(bool(p.segments))
        finally:
            self._syncing = False

    def _select_color(self, key: str) -> None:
        self._color_key = key
        for k, b in self.swatch_btns.items():
            b.setChecked(k == key)
        self._emit({"color": key})

    def _on_size_changed(self, val: int) -> None:
        self.size_label.setText(f"{val} px")
        self._emit({"font_size": int(val)})

    def _emit(self, payload: dict) -> None:
        if not self._syncing:
            self.styleChanged.emit(payload)
