"""Edit Video panel (left rail 'edit' tab): CapCut-style video editing studio with
click-or-drag cards onto the Video Preview (Text/Badges, Color Filters, Transform/Zoom,
Split/Delete/Ripple/Speed, and Khmer Subtitles)."""
import json
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.core.timeline import Project, default_avatar, default_video_edits
from src.ui_qt import widgets as W
from src.ui_qt.avatar_renderer import AVATAR_PRESETS
from src.ui_qt.panels.base import Panel
from src.ui_qt.panels.subtitle import SubtitlePanel
from src.ui_qt.theme import fonts, tokens

C = tokens.color

MIME_VIDEO_ITEM = "application/x-aivs-video-item"

TEXT_PRESETS = (
    {
        "kind": "overlay",
        "title": "ចំណងជើងធំ",
        "sub": "Headline",
        "accent": "#FFD60A",
        "text": "ចំណងជើងវីដេអូសំខាន់",
        "style": "headline",
        "color": "#FFD60A",
        "bg": "rgba(15,15,22,0.75)",
        "font_size": 34,
        "x": 0.5,
        "y": 0.18,
    },
    {
        "kind": "overlay",
        "title": "ស្លាកព័ត៌មាន",
        "sub": "Lower Third",
        "accent": "#6D5DFC",
        "text": "គន្លឹះល្អៗសម្រាប់ថ្ងៃនេះ",
        "style": "lower_third",
        "color": "#FFFFFF",
        "bg": "rgba(109,93,252,0.88)",
        "font_size": 24,
        "x": 0.30,
        "y": 0.80,
    },
    {
        "kind": "overlay",
        "title": "ស្លាកគន្លឹះ (TIP)",
        "sub": "Badge Pill",
        "accent": "#22D3EE",
        "text": "គន្លឹះសំខាន់!",
        "style": "badge",
        "color": "#0F0F14",
        "bg": "rgba(34,211,238,0.94)",
        "font_size": 22,
        "x": 0.80,
        "y": 0.16,
    },
    {
        "kind": "overlay",
        "title": "Like & Subscribe",
        "sub": "CTA Pill",
        "accent": "#EF4444",
        "text": "ចុច Like & Subscribe!",
        "style": "cta",
        "color": "#FFFFFF",
        "bg": "rgba(239,68,68,0.92)",
        "font_size": 22,
        "x": 0.5,
        "y": 0.86,
    },
)

FILTER_PRESETS = (
    {"id": "none", "title": "ធម្មជាតិ", "sub": "Original", "swatch": "#6B7280"},
    {"id": "vivid", "title": "ភ្លឺច្បាស់", "sub": "Vivid HD", "swatch": "#38BDF8"},
    {"id": "cinematic", "title": "កុនភាពយន្ត", "sub": "Cinematic", "swatch": "#8B5CF6"},
    {"id": "warm", "title": "កក់ក្តៅ", "sub": "Warm Gold", "swatch": "#F59E0B"},
    {"id": "cool", "title": "ត្រជាក់ទំនើប", "sub": "Cool Tech", "swatch": "#06B6D4"},
    {"id": "bw", "title": "ស-ខ្មៅ", "sub": "B&W Noir", "swatch": "#E5E7EB"},
)

OVERLAY_COLORS = ("#FFFFFF", "#FFD60A", "#5EEAD4", "#F9A8D4", "#EF4444")
SPEED_STEPS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)


class DraggablePresetCard(QPushButton):
    """Click to apply immediately OR drag & drop directly onto the Video Preview canvas."""
    activated = Signal(dict)

    def __init__(self, payload: Dict[str, Any], title: str, subtitle: str, accent: str,
                 checkable: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.payload = dict(payload)
        self._accent = accent
        self._drag_start: Optional[QPoint] = None
        self._dragged = False
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFixedHeight(54)
        self.setText(f"{title}\n{subtitle}")
        self.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.setToolTip(f"{title} — ចុច ឬអូសទម្លាក់លើវីដេអូផ្ទាល់")
        self.retheme()

    def retheme(self) -> None:
        accent = self._accent
        self.setStyleSheet(
            f"QPushButton {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1.5px solid {C('border.default')}; border-left: 4px solid {accent};"
            f" border-radius: {tokens.RADIUS['control']}px; padding: 4px 8px; text-align: left; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; border-color: {accent}; }}"
            f"QPushButton:checked {{ background: {C('accent.soft.bg')}; border-color: {accent}; }}"
        )

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start = e.position().toPoint()
            self._dragged = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if (
            self._drag_start is not None
            and (e.buttons() & Qt.MouseButton.LeftButton)
            and (e.position().toPoint() - self._drag_start).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._dragged = True
            self._drag_start = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_VIDEO_ITEM, json.dumps(self.payload, ensure_ascii=False).encode("utf-8"))
            drag.setMimeData(mime)
            pix = self.grab()
            drag.setPixmap(pix)
            drag.setHotSpot(QPoint(pix.width() // 2, pix.height() // 2))
            drag.exec(Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        was_dragged = self._dragged
        self._drag_start = None
        self._dragged = False
        super().mouseReleaseEvent(e)
        if not was_dragged and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.activated.emit(dict(self.payload))


class EditVideoPanel(Panel):
    overlayAdded = Signal(dict)            # payload dict for add_video_overlay
    overlayEdited = Signal(str, dict)      # (overlay_id, {"text": ..., "color": ...})
    overlayDeleted = Signal(str)           # overlay_id
    videoEditsChanged = Signal(dict)       # partial dict for set_video_edits
    avatarChanged = Signal(dict)           # partial dict for set_avatar
    testAvatarTalkRequested = Signal()     # briefly animate avatar talking on preview
    timelineAction = Signal(str)           # "split" | "delete" | "ripple" | "gap"
    subtitleStyleChanged = Signal(dict)    # forwarded from embedded SubtitlePanel
    exportSrtRequested = Signal()          # forwarded from embedded SubtitlePanel
    splitSubtitleRequested = Signal()
    deleteSubtitleRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("កាត់តវីដេអូ (Edit Video)", "Drag / Click", parent)
        self._syncing = False
        self._custom_color = "#FFFFFF"
        self._editing_overlay_id: Optional[str] = None
        self._overlay_by_id: Dict[str, Dict[str, Any]] = {}
        self._filter_cards: Dict[str, DraggablePresetCard] = {}
        self._avatar_cards: Dict[str, DraggablePresetCard] = {}
        self._speed_btns: Dict[float, QPushButton] = {}
        self._cur_edits: Dict[str, Any] = default_video_edits()

        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Sub-tab bar
        tab_wrap = QWidget()
        tab_wrap.setObjectName("EditTabWrap")
        tab_wrap.setStyleSheet("#EditTabWrap { background: transparent; }")
        tw_lay = QVBoxLayout(tab_wrap)
        tw_lay.setContentsMargins(10, 10, 10, 8)
        tw_lay.setSpacing(0)
        self.subtabs = W.Segmented(
            [("text", "អក្សរ"), ("avatar", "តុក្កតា"), ("filter", "ពណ៌"), ("cut", "កាត់ត"), ("sub", "អក្សររត់")],
            value="text",
            height=30,
        )
        self.subtabs.changed.connect(self._switch_subtab)
        tw_lay.addWidget(self.subtabs)
        outer.addWidget(tab_wrap)
        outer.addWidget(W.divider(False))

        self.pages = QStackedWidget()
        self.pages.setObjectName("EditPages")
        self.pages.setStyleSheet("#EditPages { background: transparent; }")
        self._page_keys = ("text", "avatar", "filter", "cut", "sub")
        self.pages.addWidget(self._build_text_page())
        self.pages.addWidget(self._build_avatar_page())
        self.pages.addWidget(self._build_filter_page())
        self.pages.addWidget(self._build_cut_page())

        # Embed SubtitlePanel body inside the 5th sub-tab
        self.subtitle_panel = SubtitlePanel()
        self.subtitle_panel.header.hide()
        self.subtitle_panel.styleChanged.connect(self.subtitleStyleChanged)
        self.subtitle_panel.exportSrtRequested.connect(self.exportSrtRequested)
        self.subtitle_panel.splitSubtitleRequested.connect(self.splitSubtitleRequested)
        self.subtitle_panel.deleteSubtitleRequested.connect(self.deleteSubtitleRequested)
        self.pages.addWidget(self.subtitle_panel)

        outer.addWidget(self.pages, 1)

    # helpers ----------------------------------------------------------
    def _scroll_page(self):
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
        scroll.setWidget(content)
        return scroll, lay

    def _switch_subtab(self, key: str) -> None:
        if key in self._page_keys:
            self.pages.setCurrentIndex(self._page_keys.index(key))

    # Page 1: Text & Sticker Overlays (Drag onto video OR Click!) ------
    def _build_text_page(self) -> QWidget:
        scroll, lay = self._scroll_page()
        hint = W.label(
            "ចុច ឬអូសកាតខាងក្រោមទម្លាក់លើវីដេអូផ្ទាល់ ដើម្បីដាក់អក្សរ/ស្លាក៖",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.text_cards: List[DraggablePresetCard] = []
        for idx, preset in enumerate(TEXT_PRESETS):
            card = DraggablePresetCard(preset, preset["title"], preset["sub"], preset["accent"])
            card.activated.connect(self.overlayAdded)
            grid.addWidget(card, idx // 2, idx % 2)
            self.text_cards.append(card)
        lay.addLayout(grid)

        lay.addWidget(W.divider(False))
        lay.addWidget(W.label("បន្ថែមអក្សរផ្ទាល់ខ្លួន (Custom Text)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        self.custom_input = QLineEdit()
        self.custom_input.setPlaceholderText("សរសេរអក្សរ រួចចុច Enter ឬ + ដាក់លើវីដេអូ...")
        self.custom_input.setFont(fonts.km_font(tokens.TYPE_SIZE["body"]))
        self.custom_input.setStyleSheet(
            f"QLineEdit {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 6px 10px; }}"
            f"QLineEdit:focus {{ border-color: {C('accent')}; }}"
        )
        self.custom_input.returnPressed.connect(self._add_custom_text)
        self.custom_input.textEdited.connect(self._on_custom_text_edited)
        lay.addWidget(self.custom_input)

        # Color dots + font size
        col_row = QHBoxLayout()
        col_row.setContentsMargins(0, 0, 0, 0)
        col_row.setSpacing(6)
        self._color_btns: Dict[str, QPushButton] = {}
        for hx in OVERLAY_COLORS:
            b = QPushButton("")
            b.setProperty("_theme_fixed", True)
            b.setCheckable(True)
            b.setFixedSize(24, 24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                f"QPushButton {{ background: {hx}; border: 2px solid {C('border.default')}; border-radius: 12px; }}"
                f"QPushButton:checked {{ border: 2.5px solid {C('accent')}; }}"
            )
            b.clicked.connect(lambda _=False, c=hx: self._pick_color(c))
            col_row.addWidget(b)
            self._color_btns[hx] = b
        self._color_btns["#FFFFFF"].setChecked(True)
        col_row.addStretch(1)
        self.add_text_btn = W.primary_button("+ ដាក់លើវីដេអូ", height=30)
        self.add_text_btn.clicked.connect(self._add_custom_text)
        col_row.addWidget(self.add_text_btn)
        lay.addLayout(col_row)

        lay.addWidget(W.divider(False))
        ov_hdr = QHBoxLayout()
        ov_hdr.setContentsMargins(0, 0, 0, 0)
        ov_hdr.addWidget(W.label("អក្សរដែលបានដាក់លើវីដេអូ (ចុចដើម្បីកែ)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        ov_hdr.addStretch(1)
        self.del_ov_btn = W.ghost_button("លុប", height=24)
        self.del_ov_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_ov_btn.setEnabled(False)
        self.del_ov_btn.clicked.connect(self._delete_selected_overlay)
        ov_hdr.addWidget(self.del_ov_btn)
        lay.addLayout(ov_hdr)

        self.overlay_list = QListWidget()
        self.overlay_list.setObjectName("OverlayList")
        self.overlay_list.setMaximumHeight(110)
        self.overlay_list.setFont(fonts.km_font(tokens.TYPE_SIZE["meta"]))
        self.overlay_list.setStyleSheet(
            f"#OverlayList {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; padding: 3px; }}"
            f"#OverlayList::item {{ padding: 4px 6px; border-radius: 4px; }}"
            f"#OverlayList::item:selected {{ background: {C('accent.soft.bg')}; }}"
        )
        self.overlay_list.currentItemChanged.connect(self._on_overlay_selected)
        lay.addWidget(self.overlay_list)
        lay.addStretch(1)
        return scroll

    # Page 2: Cute Studio Talking Avatar with Mic (Drag or Click!) -----
    def _build_avatar_page(self) -> QWidget:
        scroll, lay = self._scroll_page()

        self.avatar_enable_chk = QCheckBox("បើកតុក្កតា Studio Cute មានមីក្រូនិយាយ")
        self.avatar_enable_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
        self.avatar_enable_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.avatar_enable_chk.toggled.connect(lambda v: self._emit_avatar({"enabled": bool(v)}))
        lay.addWidget(self.avatar_enable_chk)

        hint = W.label(
            "ចុច ឬអូសតុក្កតាទម្លាក់លើវីដេអូផ្ទាល់ — ពេលនិយាយ តុក្កតានឹងហើបមាត់តាមសំឡេង!",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for idx, ap in enumerate(AVATAR_PRESETS):
            payload = {"kind": "avatar", "character": ap["id"], "title": ap["title"]}
            card = DraggablePresetCard(payload, ap["title"], ap["sub"], ap["accent"], checkable=True)
            card.activated.connect(lambda d: self._emit_avatar({"enabled": True, "character": d["character"]}))
            grid.addWidget(card, idx // 2, idx % 2)
            self._avatar_cards[ap["id"]] = card
        self._avatar_cards["piseth_cute"].setChecked(True)
        lay.addLayout(grid)

        lay.addWidget(W.divider(False))

        lay.addWidget(W.label("ទម្រង់ស៊ុម Studio (Frame Shape)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.avatar_shape_seg = W.Segmented(
            [("card", "ស៊ុម Studio"), ("circle", "រង្វង់មូល")],
            value="card",
            height=30,
        )
        self.avatar_shape_seg.changed.connect(lambda v: self._emit_avatar({"shape": v}))
        lay.addWidget(self.avatar_shape_seg)

        self.avatar_size_val = W.label("150 px", tokens.TYPE_SIZE["meta"], 600, "text.primary", mono=True)
        self.avatar_size_slider = self._slider_row(
            lay,
            "ទំហំតុក្កតា (Size)",
            60,
            280,
            150,
            self.avatar_size_val,
            lambda v: self._emit_avatar({"size": v}),
            suffix=" px",
        )

        self.test_talk_btn = W.primary_button("សាកមើលតុក្កតាហើបមាត់និយាយ", height=34)
        self.test_talk_btn.clicked.connect(self.testAvatarTalkRequested)
        lay.addWidget(self.test_talk_btn)

        lay.addStretch(1)
        return scroll

    # Page 3: Color Filters, Brightness/Contrast, Zoom, Rotate, Flip ---
    def _build_filter_page(self) -> QWidget:
        scroll, lay = self._scroll_page()
        lay.addWidget(W.label("ពណ៌វីដេអូ (ចុច ឬអូសទម្លាក់លើវីដេអូ)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for idx, fp in enumerate(FILTER_PRESETS):
            payload = {"kind": "filter", "filter": fp["id"], "title": fp["title"]}
            card = DraggablePresetCard(payload, fp["title"], fp["sub"], fp["swatch"], checkable=True)
            card.activated.connect(lambda d: self._emit_edits({"filter": d["filter"]}))
            grid.addWidget(card, idx // 2, idx % 2)
            self._filter_cards[fp["id"]] = card
        self._filter_cards["none"].setChecked(True)
        lay.addLayout(grid)

        lay.addWidget(W.divider(False))

        # Brightness slider
        self.bright_val = W.label("0", tokens.TYPE_SIZE["meta"], 600, "text.primary", mono=True)
        self.bright_slider = self._slider_row(lay, "ពន្លឺ (Brightness)", -40, 40, 0, self.bright_val,
                                              lambda v: self._emit_edits({"brightness": v}))
        # Contrast slider
        self.contrast_val = W.label("0", tokens.TYPE_SIZE["meta"], 600, "text.primary", mono=True)
        self.contrast_slider = self._slider_row(lay, "កម្រិតច្បាស់ (Contrast)", -40, 40, 0, self.contrast_val,
                                                lambda v: self._emit_edits({"contrast": v}))
        # Zoom slider
        self.zoom_val = W.label("100%", tokens.TYPE_SIZE["meta"], 600, "text.primary", mono=True)
        self.zoom_slider = self._slider_row(lay, "ពង្រីកវីដេអូ (Zoom)", 100, 160, 100, self.zoom_val,
                                            lambda v: self._emit_edits({"zoom": v}), suffix="%")

        # Transform buttons: Rotate 90, Flip H, Reset
        t_row = QHBoxLayout()
        t_row.setContentsMargins(0, 4, 0, 0)
        t_row.setSpacing(6)
        self.rotate_btn = W.secondary_button("បង្វិល 90°", height=30)
        self.rotate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rotate_btn.clicked.connect(
            lambda: self._emit_edits({"rotate": (int(self._cur_edits.get("rotate", 0)) + 90) % 360})
        )
        self.flip_btn = W.secondary_button("ត្រឡប់ Flip", height=30)
        self.flip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.flip_btn.clicked.connect(
            lambda: self._emit_edits({"flip_h": not bool(self._cur_edits.get("flip_h", False))})
        )
        self.reset_btn = W.ghost_button("កំណត់ដើម", height=30)
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(lambda: self._emit_edits(default_video_edits()))
        for b in (self.rotate_btn, self.flip_btn, self.reset_btn):
            t_row.addWidget(b, 1)
        lay.addLayout(t_row)
        lay.addStretch(1)
        return scroll

    # Page 3: Cut, Ripple, Gap, Video Speed & Fade Transitions ---------
    def _build_cut_page(self) -> QWidget:
        scroll, lay = self._scroll_page()
        lay.addWidget(W.label("ឧបករណ៍កាត់តវីដេអូ (Clip Tools)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        g = QGridLayout()
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(6)
        actions = (
            ("បំបែកវីដេអូ (Split)", "split"),
            ("លុបឃ្លីប (Delete)", "delete"),
            ("លុបបង្រួមចន្លោះ (Ripple)", "ripple"),
            ("+ ចន្លោះខ្មៅ (1s Gap)", "gap"),
        )
        for idx, (lbl, act) in enumerate(actions):
            b = W.secondary_button(lbl, height=34)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, a=act: self.timelineAction.emit(a))
            g.addWidget(b, idx // 2, idx % 2)
        lay.addLayout(g)

        lay.addWidget(W.divider(False))
        lay.addWidget(W.label("ល្បឿនវីដេអូ (Playback Speed)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        sp_grid = QGridLayout()
        sp_grid.setContentsMargins(0, 0, 0, 0)
        sp_grid.setSpacing(6)
        for idx, sp in enumerate(SPEED_STEPS):
            b = QPushButton(f"{sp:.2g}×")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(30)
            b.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"], 600))
            b.setStyleSheet(
                f"QPushButton {{ background: {C('bg.input')}; color: {C('text.secondary')};"
                f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; }}"
                f"QPushButton:hover {{ color: {C('text.primary')}; border-color: {C('accent')}; }}"
                f"QPushButton:checked {{ background: {C('accent.soft.bg')}; color: {C('accent.soft.fg')};"
                f" border-color: {C('accent')}; }}"
            )
            b.clicked.connect(lambda _=False, s=sp: self._emit_edits({"speed": s}))
            sp_grid.addWidget(b, idx // 3, idx % 3)
            self._speed_btns[sp] = b
        self._speed_btns[1.0].setChecked(True)
        lay.addLayout(sp_grid)

        lay.addWidget(W.divider(False))
        lay.addWidget(W.label("ប្រសិទ្ធភាពចូល-ចេញ (Transitions)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        self.fade_in_chk = QCheckBox("Fade In ដើមវីដេអូ (0.5s)")
        self.fade_in_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.fade_in_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.fade_in_chk.toggled.connect(lambda v: self._emit_edits({"fade_in": bool(v)}))
        lay.addWidget(self.fade_in_chk)

        self.fade_out_chk = QCheckBox("Fade Out ចុងវីដេអូ (0.5s)")
        self.fade_out_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.fade_out_chk.setStyleSheet(f"color: {C('text.primary')};")
        self.fade_out_chk.toggled.connect(lambda v: self._emit_edits({"fade_out": bool(v)}))
        lay.addWidget(self.fade_out_chk)

        lay.addStretch(1)
        return scroll

    def _slider_row(self, parent_lay, caption: str, lo: int, hi: int, val: int, val_lbl, cb, suffix: str = ""):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(W.label(caption, tokens.TYPE_SIZE["meta"], 600, "text.secondary"))
        row.addStretch(1)
        row.addWidget(val_lbl)
        parent_lay.addLayout(row)
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)

        def on_val(v: int):
            val_lbl.setText(f"{v}{suffix}")
            cb(v)

        sl.valueChanged.connect(on_val)
        parent_lay.addWidget(sl)
        return sl

    # model -> UI ------------------------------------------------------
    def update_project(self, p: Project) -> None:
        self.subtitle_panel.update_project(p)
        edits = default_video_edits()
        edits.update(p.ui.get("video_edits") or {})
        self._cur_edits = edits
        av = default_avatar()
        av.update(p.ui.get("avatar") or {})
        overlays = list(p.ui.get("video_overlays") or [])

        self._syncing = True
        try:
            self.avatar_enable_chk.setChecked(bool(av.get("enabled", False)))
            cid = str(av.get("character") or "piseth_cute")
            for k, card in self._avatar_cards.items():
                card.setChecked(k == cid)
            sh = str(av.get("shape") or "card")
            if sh in ("card", "circle"):
                self.avatar_shape_seg.set_value(sh)
            asz = max(60, min(280, int(av.get("size", 150))))
            self.avatar_size_slider.setValue(asz)
            self.avatar_size_val.setText(f"{asz} px")

            fid = str(edits.get("filter") or "none")
            for k, card in self._filter_cards.items():
                card.setChecked(k == fid)
            b = int(edits.get("brightness", 0))
            c = int(edits.get("contrast", 0))
            z = int(edits.get("zoom", 100))
            self.bright_slider.setValue(b)
            self.bright_val.setText(str(b))
            self.contrast_slider.setValue(c)
            self.contrast_val.setText(str(c))
            self.zoom_slider.setValue(z)
            self.zoom_val.setText(f"{z}%")

            spd = float(edits.get("speed", 1.0))
            for k, btn in self._speed_btns.items():
                btn.setChecked(abs(k - spd) < 0.01)
            self.fade_in_chk.setChecked(bool(edits.get("fade_in", False)))
            self.fade_out_chk.setChecked(bool(edits.get("fade_out", False)))

            prev_sel = self._editing_overlay_id
            self._overlay_by_id = {str(ov.get("id") or ""): dict(ov) for ov in overlays}
            self.overlay_list.clear()
            restore_row = -1
            for i, ov in enumerate(overlays):
                oid = str(ov.get("id") or "")
                item = QListWidgetItem(str(ov.get("text") or "អក្សរ"))
                item.setData(Qt.ItemDataRole.UserRole, oid)
                self.overlay_list.addItem(item)
                if prev_sel and oid == prev_sel:
                    restore_row = i
            if restore_row >= 0:
                self.overlay_list.setCurrentRow(restore_row)
                self.del_ov_btn.setEnabled(True)
            else:
                self._editing_overlay_id = None
                self.del_ov_btn.setEnabled(False)
        finally:
            self._syncing = False

    def select_overlay_by_id(self, overlay_id: str) -> None:
        """Highlight an overlay in the list & load its text into custom_input for live editing."""
        for row in range(self.overlay_list.count()):
            it = self.overlay_list.item(row)
            if it and str(it.data(Qt.ItemDataRole.UserRole) or "") == str(overlay_id):
                self.overlay_list.setCurrentRow(row)
                return

    # handlers ---------------------------------------------------------
    def _on_overlay_selected(self, cur, _prev) -> None:
        self.del_ov_btn.setEnabled(cur is not None)
        if self._syncing:
            return
        if cur is None:
            self._editing_overlay_id = None
            return
        oid = str(cur.data(Qt.ItemDataRole.UserRole) or "")
        self._editing_overlay_id = oid or None
        ov = self._overlay_by_id.get(oid)
        if ov and not self.custom_input.hasFocus():
            self.custom_input.blockSignals(True)
            self.custom_input.setText(str(ov.get("text") or ""))
            self.custom_input.blockSignals(False)
        if ov:
            col = str(ov.get("color") or "#FFFFFF").upper()
            if col in self._color_btns:
                self._custom_color = col
                for k, b in self._color_btns.items():
                    b.setChecked(k == col)

    def _on_custom_text_edited(self, text: str) -> None:
        if self._syncing:
            return
        clean = text.strip()
        if not clean:
            return
        if self._editing_overlay_id and self._editing_overlay_id in self._overlay_by_id:
            self.overlayEdited.emit(self._editing_overlay_id, {"text": clean})
        else:
            # Typing directly in Custom Text immediately spawns a live overlay on the video!
            n_existing = len(self._overlay_by_id)
            y_pos = min(0.82, 0.24 + (n_existing % 4) * 0.16)
            self.overlayAdded.emit({
                "kind": "overlay",
                "text": clean,
                "style": "custom",
                "color": self._custom_color,
                "bg": "rgba(15,15,22,0.78)",
                "font_size": 28,
                "x": 0.5,
                "y": y_pos,
                "_live_typing": True,
            })

    def _pick_color(self, hx: str) -> None:
        self._custom_color = hx
        for k, b in self._color_btns.items():
            b.setChecked(k == hx)
        if not self._syncing and self._editing_overlay_id:
            self.overlayEdited.emit(self._editing_overlay_id, {"color": hx})

    def _add_custom_text(self) -> None:
        txt = self.custom_input.text().strip()
        # If the user is already live-editing a newly spawned overlay with this exact text,
        # clicking "+ ដាក់លើវីដេអូ" commits it and readies the input for another text overlay!
        if (
            self._editing_overlay_id
            and self._editing_overlay_id in self._overlay_by_id
            and txt
            and str(self._overlay_by_id[self._editing_overlay_id].get("text") or "").strip() == txt
        ):
            self._editing_overlay_id = None
            self.overlay_list.clearSelection()
            self.custom_input.clear()
            self.custom_input.setFocus()
            return
        txt = txt or "អក្សរថ្មីលើវីដេអូ"
        n_existing = len(self._overlay_by_id)
        y_pos = min(0.82, 0.24 + (n_existing % 4) * 0.16)
        self._editing_overlay_id = None
        self.overlay_list.clearSelection()
        self.overlayAdded.emit({
            "kind": "overlay",
            "text": txt,
            "style": "custom",
            "color": self._custom_color,
            "bg": "rgba(15,15,22,0.78)",
            "font_size": 28,
            "x": 0.5,
            "y": y_pos,
        })
        self.custom_input.clear()

    def _delete_selected_overlay(self) -> None:
        cur = self.overlay_list.currentItem()
        if cur is not None:
            oid = cur.data(Qt.ItemDataRole.UserRole)
            if oid:
                self.overlayDeleted.emit(str(oid))

    def _emit_edits(self, updates: Dict[str, Any]) -> None:
        if not self._syncing:
            self.videoEditsChanged.emit(updates)

    def _emit_avatar(self, updates: Dict[str, Any]) -> None:
        if not self._syncing:
            self.avatarChanged.emit(updates)

    def retheme(self) -> None:
        self.custom_input.setStyleSheet(
            f"QLineEdit {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 6px 10px; min-height: 22px; }}"
            f"QLineEdit:focus {{ border-color: {C('accent')}; }}"
        )
        self.overlay_list.setStyleSheet(
            f"#OverlayList {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 3px; outline: none; }}"
            f"#OverlayList::item {{ padding: 4px 6px; border-radius: 4px; }}"
            f"#OverlayList::item:selected {{ background: {C('accent.soft.bg')}; }}"
        )
        for chk in (self.avatar_enable_chk, self.fade_in_chk, self.fade_out_chk):
            chk.setStyleSheet(f"color: {C('text.primary')};")
        for b in self._speed_btns.values():
            b.setStyleSheet(
                f"QPushButton {{ background: {C('bg.input')}; color: {C('text.secondary')};"
                f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px; }}"
                f"QPushButton:checked {{ background: {C('accent')}; color: {tokens.accent_on_color()};"
                f" border-color: {C('accent')}; font-weight: 700; }}"
            )
