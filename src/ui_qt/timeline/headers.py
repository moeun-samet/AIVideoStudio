"""Track header column (plan 4.2, 4.3): 140 wide on bg.surface, a 28 px cell above the ruler,
then one header per track in design order with its name (12/700 uppercase) and interactive
Lock, Mute, and Hide buttons wired directly to the project tracks."""
from typing import Dict, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QToolButton, QVBoxLayout, QWidget

from src.core.timeline import Project
from src.ui_qt.theme import icons, tokens
from src.ui_qt import widgets as W

C = tokens.color

# track id, header name, height token (top to bottom, as in the design)
TRACK_ROWS = (("sub", "SUB", "track.sub.h"),
              ("voice", "VOICE", "track.voice.h"),
              ("video", "VIDEO", "track.video.h"),
              ("orig_audio", "ORIGINAL AUDIO", "track.orig.h"))
TRACK_BUTTONS = (
    ("lock", "ចាក់សោជួរ (Lock track)"),
    ("mute", "បិទ/បើកសំឡេង (Mute track)"),
    ("eye", "លាក់/បង្ហាញ (Hide track)"),
)


def _active_colors(key: str):
    """(background, border) of a pressed header button: Muted is the amber chip of the
    spec (plan 4.2), Lock and Hide the accent."""
    if key == "mute":
        return C("track.chip.muted.bg"), C("status.stale.border")
    return C("accent.soft.bg"), C("accent")


class TrackHeaderWidget(QFrame):
    flagToggled = Signal(str, str, bool)   # (track_id, "lock"|"mute"|"eye", checked)

    def __init__(self, track_id: str, name: str, height: int, last: bool = False,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.track_id = track_id
        self._last = last
        self._syncing = False
        self.setObjectName("TrackHeader")
        self.setFixedHeight(height)
        border = "none" if last else f"1px solid {C('border.subtle')}"
        self.setStyleSheet(f"#TrackHeader {{ background: transparent; border: none; border-bottom: {border}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.name = W.label(name, tokens.TYPE_SIZE["meta"], 700, "text.icon")
        f = self.name.font()
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 101)
        self.name.setFont(f)
        lay.addWidget(self.name)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.buttons: Dict[str, QToolButton] = {}
        for icon_name, text in TRACK_BUTTONS:
            b = QToolButton()
            b.setFixedSize(22, 22)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setIcon(icons.icon(icon_name, C("text.tertiary"), 13))
            b.setIconSize(QSize(13, 13))
            b.setToolTip(text)
            b.setAccessibleName(text)
            b.setCheckable(True)
            active_bg, active_bd = _active_colors(icon_name)
            b.setStyleSheet(
                f"QToolButton {{ padding: 0; min-height: 22px; border-radius: 4px; border: 1px solid transparent; }}"
                f"QToolButton:hover {{ background: {C('bg.hover')}; }}"
                f"QToolButton:checked {{ background: {active_bg}; border: 1px solid {active_bd}; }}"
            )
            b.toggled.connect(lambda checked, k=icon_name: self._on_toggled(k, checked))
            row.addWidget(b)
            self.buttons[icon_name] = b
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)

    def _on_toggled(self, key: str, checked: bool) -> None:
        self._refresh_icon(key, checked)
        if not self._syncing:
            self.flagToggled.emit(self.track_id, key, bool(checked))

    def _refresh_icon(self, key: str, checked: bool) -> None:
        if checked:
            col = C("track.chip.muted.fg") if key == "mute" else C("accent.soft.fg")
        else:
            col = C("text.tertiary")
        self.buttons[key].setIcon(icons.icon(key, col, 13))

    def set_flags(self, locked: bool, muted: bool, hidden: bool) -> None:
        self._syncing = True
        try:
            for key, val in (("lock", locked), ("mute", muted), ("eye", hidden)):
                b = self.buttons[key]
                if b.isChecked() != bool(val):
                    b.setChecked(bool(val))
                self._refresh_icon(key, bool(val))
        finally:
            self._syncing = False

    def retheme(self) -> None:
        border = "none" if self._last else f"1px solid {C('border.subtle')}"
        self.setStyleSheet(f"#TrackHeader {{ background: transparent; border: none; border-bottom: {border}; }}")
        for key, b in self.buttons.items():
            active_bg, active_bd = _active_colors(key)
            b.setStyleSheet(
                f"QToolButton {{ padding: 0; min-height: 22px; border-radius: 4px; border: 1px solid transparent; }}"
                f"QToolButton:hover {{ background: {C('bg.hover')}; }}"
                f"QToolButton:checked {{ background: {active_bg}; border: 1px solid {active_bd}; }}"
            )
            self._refresh_icon(key, b.isChecked())


class TrackHeaderColumn(QFrame):
    flagToggled = Signal(str, str, bool)   # (track_id, "lock"|"mute"|"eye", checked)
    wheelScrolled = Signal(int)            # vertical delta forwarded to TimelineView

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TrackHeaderColumn")
        self.setFixedWidth(tokens.LAYOUT["timeline.header.w"])
        self.setStyleSheet(f"#TrackHeaderColumn {{ background: {C('bg.surface')}; border: none;"
                           f" border-right: 1px solid {C('border.default')}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.corner = QFrame()
        self.corner.setObjectName("RulerCorner")
        self.corner.setFixedHeight(tokens.LAYOUT["ruler.h"])
        self.corner.setStyleSheet(f"#RulerCorner {{ border: none; border-bottom: 1px solid {C('border.default')}; }}")
        lay.addWidget(self.corner)

        # Scrollable header viewport synced 1:1 with TimelineView's verticalScrollBar so headers
        # NEVER squish/overlap and ALWAYS stay pixel-aligned with SUB/VOICE/VIDEO/ORIG tracks!
        self.tracks_scroll = QScrollArea()
        self.tracks_scroll.setObjectName("TrackHeaderScroll")
        self.tracks_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.tracks_scroll.setWidgetResizable(True)
        self.tracks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tracks_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tracks_scroll.setStyleSheet("#TrackHeaderScroll { background: transparent; border: none; }")

        container = QWidget()
        container.setObjectName("TrackHeaderContainer")
        container.setStyleSheet("#TrackHeaderContainer { background: transparent; }")
        c_lay = QVBoxLayout(container)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)

        self.headers: Dict[str, TrackHeaderWidget] = {}
        total_h = 0
        for i, (track_id, name, h) in enumerate(TRACK_ROWS):
            rh = tokens.LAYOUT[h]
            total_h += rh
            w = TrackHeaderWidget(track_id, name, rh, last=(i == len(TRACK_ROWS) - 1))
            w.flagToggled.connect(self.flagToggled)
            c_lay.addWidget(w)
            self.headers[track_id] = w
        c_lay.addSpacing(14)
        c_lay.addStretch(1)
        container.setMinimumHeight(total_h + 14)
        self.tracks_scroll.setWidget(container)
        lay.addWidget(self.tracks_scroll, 1)

    def set_scroll_y(self, y: int) -> None:
        sb = self.tracks_scroll.verticalScrollBar()
        if sb.value() != y:
            sb.setValue(y)

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        if dy:
            self.wheelScrolled.emit(dy)
            event.accept()
            return
        super().wheelEvent(event)

    def retheme(self) -> None:
        self.setStyleSheet(f"#TrackHeaderColumn {{ background: {C('bg.surface')}; border: none;"
                           f" border-right: 1px solid {C('border.default')}; }}")
        self.corner.setStyleSheet(f"#RulerCorner {{ border: none; border-bottom: 1px solid {C('border.default')}; }}")

    def update_project(self, p: Optional[Project]) -> None:
        if p is None:
            for w in self.headers.values():
                w.set_flags(False, False, False)
            return
        for tid, w in self.headers.items():
            try:
                tr = p.timeline.track(tid)
                # the video track has no sound of its own: its Mute is the original audio's
                muted = p.timeline.track("orig_audio").muted if tid == "video" else tr.muted
                w.set_flags(tr.locked, muted, tr.hidden)
            except Exception:
                pass
