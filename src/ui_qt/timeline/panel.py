"""Timeline area (plan 4.2): toolbar, active FX/Edit track bar (when Avatar, Text Overlays,
or Color/Speed edits are active), header column, then the ruler and the four lanes
(`view.TimelineArea`). Before a video is imported it shows the empty state (editor-01)."""
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from src.core.timeline import Project, default_video_edits
from src.ui_qt import widgets as W
from src.ui_qt.avatar_renderer import get_avatar_preset
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.timeline import scale
from src.ui_qt.timeline.headers import TrackHeaderColumn
from src.ui_qt.timeline.toolbar import TimelineToolbar
from src.ui_qt.timeline.view import TimelineArea

C = tokens.color


class ActiveEditsTrackBar(QFrame):
    """CapCut-style FX / Overlay track row on the Timeline showing every active Video Edit
    (Cute Studio Avatar, Text Overlays, Color Filter, Zoom/Rotate/Speed) with click-to-edit & × delete.
    Hidden when no edits are active so default empty timeline layout stays pixel-identical."""
    editTabRequested = Signal(str)     # "avatar" | "text" | "filter" | "cut"
    avatarRemoved = Signal()
    overlayRemoved = Signal(str)       # overlay_id
    editsResetRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("ActiveEditsTrackBar")
        self.setFixedHeight(32)
        self.setStyleSheet(
            f"#ActiveEditsTrackBar {{ background: {C('bg.timeline')}; border: none;"
            f" border-bottom: 1px solid {C('border.subtle')}; }}"
        )
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 8, 0)
        root.setSpacing(0)

        # Left track header matching TrackHeaderColumn width (136px)
        self.hdr = QFrame()
        self.hdr.setFixedWidth(tokens.LAYOUT["timeline.header.w"])
        self.hdr.setStyleSheet(
            f"background: {C('bg.surface')}; border-right: 1px solid {C('border.default')};"
        )
        hl = QHBoxLayout(self.hdr)
        hl.setContentsMargins(10, 0, 8, 0)
        hl.addWidget(W.label("FX / កាត់ត", tokens.TYPE_SIZE["meta"], 700, "accent.link"))
        root.addWidget(self.hdr)

        # Right track lane containing colored edit clip pills (horizontally scrollable!)
        lane_scroll = QScrollArea()
        lane_scroll.setObjectName("FxLaneScroll")
        lane_scroll.setFrameShape(QFrame.Shape.NoFrame)
        lane_scroll.setWidgetResizable(True)
        lane_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lane_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lane_scroll.setStyleSheet("#FxLaneScroll { background: transparent; border: none; }")
        lane = QWidget()
        lane.setObjectName("FxLaneBody")
        lane.setStyleSheet("#FxLaneBody { background: transparent; }")
        self.lane_lay = QHBoxLayout(lane)
        self.lane_lay.setContentsMargins(8, 3, 4, 3)
        self.lane_lay.setSpacing(6)
        self.lane_lay.addStretch(1)
        lane_scroll.setWidget(lane)
        root.addWidget(lane_scroll, 1)
        self.hide()

    def _clear_pills(self) -> None:
        while self.lane_lay.count() > 1:
            it = self.lane_lay.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()

    def _add_pill(self, text: str, bg: str, border: str, fg: str, on_click, on_remove) -> None:
        pill = QFrame()
        pill.setFixedHeight(24)
        pill.setStyleSheet(
            f"QFrame {{ background: {bg}; border: 1px solid {border}; border-radius: 5px; }}"
        )
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(8, 0, 4, 0)
        pl.setSpacing(4)

        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        btn.setStyleSheet(f"QPushButton {{ background: transparent; color: {fg}; border: none; padding: 0; }}")
        btn.clicked.connect(on_click)
        pl.addWidget(btn)

        xbtn = QPushButton("×")
        xbtn.setFixedSize(16, 16)
        xbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        xbtn.setToolTip("លុបចេញ (Remove)")
        xbtn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {fg}; border: none; font-weight: 700; }}"
            f"QPushButton:hover {{ color: #FCA5A5; }}"
        )
        xbtn.clicked.connect(on_remove)
        pl.addWidget(xbtn)

        self.lane_lay.insertWidget(self.lane_lay.count() - 1, pill)

    def update_project(self, p: Optional[Project]) -> None:
        self._clear_pills()
        if p is None:
            self.hide()
            return
        ui = p.ui or {}
        count = 0

        # 1. Cute Studio Avatar clip pill
        av = ui.get("avatar") or {}
        if av.get("enabled"):
            preset = get_avatar_preset(str(av.get("character") or "piseth_cute"))
            sz = int(av.get("size", 150))
            self._add_pill(
                f"តុក្កតា៖ {preset['title']} ({sz}px)",
                "#3B1540", "#EC4899", "#FBCFE8",
                lambda: self.editTabRequested.emit("avatar"),
                self.avatarRemoved.emit,
            )
            count += 1

        # 2. Text / Badge Overlay clip pills
        for ov in (ui.get("video_overlays") or []):
            oid = str(ov.get("id") or "")
            txt = str(ov.get("text") or "អក្សរ")
            short = (txt[:18] + "…") if len(txt) > 18 else txt
            self._add_pill(
                f"អក្សរ៖ {short}",
                "#123244", "#22D3EE", "#CFFAFE",
                lambda: self.editTabRequested.emit("text"),
                lambda _=False, i=oid: self.overlayRemoved.emit(i),
            )
            count += 1

        # 3. Color Filter / Transform / Speed clip pill
        edits = default_video_edits()
        edits.update(ui.get("video_edits") or {})
        tags = []
        if edits.get("filter") not in (None, "", "none"):
            tags.append(f"ពណ៌:{edits['filter']}")
        if int(edits.get("brightness", 0)):
            tags.append(f"ពន្លឺ:{edits['brightness']:+d}")
        if int(edits.get("contrast", 0)):
            tags.append(f"ច្បាស់:{edits['contrast']:+d}")
        if int(edits.get("zoom", 100)) != 100:
            tags.append(f"Zoom:{edits['zoom']}%")
        if int(edits.get("rotate", 0)) % 360:
            tags.append(f"បង្វិល:{edits['rotate']}°")
        if edits.get("flip_h"):
            tags.append("Flip")
        if abs(float(edits.get("speed", 1.0)) - 1.0) > 0.01:
            tags.append(f"ល្បឿន:{edits['speed']}×")
        if edits.get("fade_in") or edits.get("fade_out"):
            tags.append("Fade")

        if tags:
            self._add_pill(
                " · ".join(tags),
                "#3A2C0C", "#F59E0B", "#FDE68A",
                lambda: self.editTabRequested.emit("filter"),
                self.editsResetRequested.emit,
            )
            count += 1

        self.setVisible(count > 0)

    def retheme(self) -> None:
        self.setStyleSheet(
            f"#ActiveEditsTrackBar {{ background: {C('bg.timeline')}; border: none;"
            f" border-bottom: 1px solid {C('border.subtle')}; }}"
        )
        self.hdr.setStyleSheet(
            f"background: {C('bg.surface')}; border-right: 1px solid {C('border.default')};"
        )


class TimelinePanel(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TimelinePanel")
        self.setStyleSheet(f"#TimelinePanel {{ background: {C('bg.timeline')}; border: none; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.toolbar = TimelineToolbar()
        lay.addWidget(self.toolbar)
        self.fx_bar = ActiveEditsTrackBar()
        lay.addWidget(self.fx_bar)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.headers = TrackHeaderColumn()
        row.addWidget(self.headers)
        self.lanes = TimelineArea()
        row.addWidget(self.lanes, 1)
        lay.addLayout(row, 1)
        self.toolbar.zoom.valueChanged.connect(self._slider_zoom)
        self.lanes.snap_enabled = self.toolbar.snap.isChecked()
        self.toolbar.snapToggled.connect(lambda on: setattr(self.lanes, "snap_enabled", bool(on)))
        self.lanes.zoomChanged.connect(self._sync_slider)
        self.lanes.view.verticalScrollBar().valueChanged.connect(self.headers.set_scroll_y)
        self.headers.wheelScrolled.connect(self._on_header_wheel)
        self._sync_slider(self.lanes.pps)

    def _on_header_wheel(self, delta_y: int) -> None:
        sb = self.lanes.view.verticalScrollBar()
        sb.setValue(sb.value() - int(delta_y / 4))

    def set_project(self, p: Optional[Project]) -> None:
        self.lanes.set_project(p)
        self.headers.update_project(p)
        self.fx_bar.update_project(p)
        self.toolbar.set_editing_enabled(not self.lanes.empty)
        self.toolbar.zoom.setEnabled(not self.lanes.empty)

    def _slider_zoom(self, value: int) -> None:
        if scale.slider_for_pps(self.lanes.pps) != value:
            self.lanes.set_zoom(scale.pps_for_slider(value))

    def _sync_slider(self, pps: float) -> None:
        z = self.toolbar.zoom
        z.blockSignals(True)
        z.setValue(scale.slider_for_pps(pps))
        z.blockSignals(False)

    def retheme(self) -> None:
        from src.ui_qt.theme.qss import qcolor
        self.setStyleSheet(f"#TimelinePanel {{ background: {C('bg.timeline')}; border: none; }}")
        self.lanes.view.setBackgroundBrush(qcolor("bg.timeline"))
        self.lanes.ruler.update()
        self.lanes.view.viewport().update()
        if self.lanes.view.scene() is not None:
            self.lanes.view.scene().update()
