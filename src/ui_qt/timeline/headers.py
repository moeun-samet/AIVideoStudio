"""Track header column (plan 4.2, 4.3): 140 wide on bg.surface, a 28 px cell above the ruler,
then one header per track in design order with its name (12/700 uppercase) and the lock,
mute and hide buttons (22x22, text.tertiary). P2-7 wires the buttons to the tracks."""
from typing import Dict, Optional

from PySide6.QtCore import QSize
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from src.ui_qt.theme import icons, tokens
from src.ui_qt import widgets as W

C = tokens.color

# track id, header name, height token (top to bottom, as in the design)
TRACK_ROWS = (("sub", "SUB", "track.sub.h"),
              ("voice", "VOICE", "track.voice.h"),
              ("video", "VIDEO", "track.video.h"),
              ("orig_audio", "ORIGINAL AUDIO", "track.orig.h"))
TRACK_BUTTONS = (("lock", "Lock track"), ("mute", "Mute track"), ("eye", "Hide track"))


class TrackHeaderWidget(QFrame):
    def __init__(self, track_id: str, name: str, height: int, last: bool = False,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.track_id = track_id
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
            b.setIcon(icons.icon(icon_name, C("text.tertiary"), 13))
            b.setIconSize(QSize(13, 13))
            b.setToolTip(text)
            b.setAccessibleName(text)
            b.setCheckable(True)
            b.setStyleSheet("QToolButton { padding: 0; min-height: 22px; border-radius: 4px; }")
            row.addWidget(b)
            self.buttons[icon_name] = b
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)


class TrackHeaderColumn(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TrackHeaderColumn")
        self.setFixedWidth(tokens.LAYOUT["timeline.header.w"])
        self.setStyleSheet(f"#TrackHeaderColumn {{ background: {C('bg.surface')}; border: none;"
                           f" border-right: 1px solid {C('border.default')}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        corner = QFrame()
        corner.setObjectName("RulerCorner")
        corner.setFixedHeight(tokens.LAYOUT["ruler.h"])
        corner.setStyleSheet(f"#RulerCorner {{ border: none; border-bottom: 1px solid {C('border.default')}; }}")
        lay.addWidget(corner)
        self.headers: Dict[str, TrackHeaderWidget] = {}
        for i, (track_id, name, h) in enumerate(TRACK_ROWS):
            w = TrackHeaderWidget(track_id, name, tokens.LAYOUT[h], last=(i == len(TRACK_ROWS) - 1))
            lay.addWidget(w)
            self.headers[track_id] = w
        lay.addStretch(1)
