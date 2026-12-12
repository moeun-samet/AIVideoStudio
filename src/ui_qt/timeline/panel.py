"""Timeline area (plan 4.2): toolbar, header column, then the ruler and the four lanes
(`view.TimelineArea`). Before a video is imported it shows the empty state (editor-01)."""
from typing import Optional

from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.core.timeline import Project
from src.ui_qt.theme import tokens
from src.ui_qt.timeline import scale
from src.ui_qt.timeline.headers import TrackHeaderColumn
from src.ui_qt.timeline.toolbar import TimelineToolbar
from src.ui_qt.timeline.view import TimelineArea

C = tokens.color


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
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.headers = TrackHeaderColumn()
        row.addWidget(self.headers)
        self.lanes = TimelineArea()
        row.addWidget(self.lanes, 1)
        lay.addLayout(row, 1)
        self.toolbar.zoom.valueChanged.connect(self._slider_zoom)
        self.lanes.zoomChanged.connect(self._sync_slider)
        self._sync_slider(self.lanes.pps)

    def set_project(self, p: Optional[Project]) -> None:
        self.lanes.set_project(p)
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
