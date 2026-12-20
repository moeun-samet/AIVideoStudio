"""
Generation progress card (design editor-02, P3-1): three stage rows in a bg.surface card,
then a hint and the Stop button.

- វិភាគវីដេអូ (Analyze): a spinner ring while the video is uploaded and analysed, then a
  green check and the time it took ("0:14").
- សរសេរស្គ្រីប (Script): segments written so far over the expected count ("9/14") and a
  4 px bar; the count becomes exact when the script is complete.
- ផលិតសំឡេង (Voices): voices finished over voices queued ("4/14") and a bar.
"""
from typing import Dict, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor
from src.ui_qt import widgets as W

C = tokens.color
PENDING, RUNNING, DONE = "pending", "running", "done"
ANALYZE_TEXT = "វិភាគវីដេអូ (Analyze)"
SCRIPT_TEXT = "សរសេរស្គ្រីប (Script)"
VOICES_TEXT = "ផលិតសំឡេង (Voices)"
HINT_TEXT = "អ្នកអាចមើល ឬកែឃ្លាដែលរួចរាល់បាន ពេល AI កំពុងធ្វើការ។"
STOP_TEXT = "បញ្ឈប់ (Stop)"


def elapsed_text(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


class StageIcon(QWidget):
    """18 px: a hollow ring (pending), a blue ring open on the right (running) or a green
    disc with a check (done)."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.state = PENDING
        self.setFixedSize(18, 18)

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1, 1, 16, 16)
        if self.state == DONE:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor("status.ready.dot"))
            p.drawEllipse(QRectF(0, 0, 18, 18))
            pen = QPen(qcolor("bg.app"), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPolyline([QPointF(5.2, 9.2), QPointF(7.8, 11.8), QPointF(12.8, 6.4)])
        elif self.state == RUNNING:
            p.setPen(QPen(qcolor("status.generating.border"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(r, 45 * 16, 270 * 16)            # open on the right, as in the design
        else:
            p.setPen(QPen(qcolor("border.strong"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r)
        p.end()


class StageBar(QWidget):
    """4 px track (border.default) with a blue fill."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.fraction = 0.0
        self.setFixedHeight(4)

    def set_fraction(self, f: float) -> None:
        f = max(0.0, min(1.0, float(f)))
        if abs(f - self.fraction) > 1e-4:
            self.fraction = f
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qcolor("border.default"))
        p.drawRoundedRect(QRectF(self.rect()), 2, 2)
        if self.fraction > 0:
            p.setBrush(qcolor("progress.segment.fill"))
            p.drawRoundedRect(QRectF(0, 0, self.width() * self.fraction, self.height()), 2, 2)
        p.end()


class StageRow(QWidget):
    def __init__(self, text: str, with_bar: bool, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.icon = StageIcon()
        row.addWidget(self.icon)
        self.title = W.label(text, 13, 400, "text.primary")
        row.addWidget(self.title, 1)
        self.value = W.label("", 12, 400, "text.secondary", mono=True)
        row.addWidget(self.value)
        lay.addLayout(row)
        self.bar = StageBar() if with_bar else None
        if self.bar is not None:
            lay.addWidget(self.bar)
        self.state = PENDING

    def set(self, state: str, value: str = "", fraction: Optional[float] = None) -> None:
        self.state = state
        self.icon.set_state(state)
        self.value.setText(value)
        colour = "status.generating.fg" if state == RUNNING else "text.secondary"
        self.value.setStyleSheet(f"color: {C(colour)}; background: transparent;")
        if self.bar is not None:
            self.bar.setVisible(state != PENDING)
            if fraction is not None:
                self.bar.set_fraction(fraction)


class GenerationProgressCard(QWidget):
    stopRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)
        self.card = QFrame()
        self.card.setObjectName("GenerationCard")
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        self.analyze = StageRow(ANALYZE_TEXT, with_bar=False)
        self.script = StageRow(SCRIPT_TEXT, with_bar=True)
        self.voices = StageRow(VOICES_TEXT, with_bar=True)
        for r in (self.analyze, self.script, self.voices):
            lay.addWidget(r)
        self.hint = W.label(HINT_TEXT, 13, 400, "text.secondary")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        outer.addWidget(self.card)
        self.stop = W.secondary_button(STOP_TEXT, height=36)
        self.stop.setFont(fonts.ui_font(13, 600))
        self.stop.clicked.connect(self.stopRequested)
        outer.addWidget(self.stop)
        self.retheme()
        self.reset()

    def retheme(self) -> None:
        self.card.setStyleSheet(f"#GenerationCard {{ background: {C('bg.surface')};"
                                f" border: 1px solid {C('border.default')}; border-radius: 8px; }}")

    def reset(self) -> None:
        self.analyze.set(RUNNING)
        self.script.set(PENDING)
        self.voices.set(PENDING)
        self.stop.setEnabled(True)

    def show_state(self, st: Dict) -> None:
        """st: analyzing (bool), analyze_s, written, expected, script_done (bool),
        voices_done, voices_total, finished (bool)."""
        if st.get("analyzing", True):
            self.analyze.set(RUNNING)
        else:
            self.analyze.set(DONE, elapsed_text(st.get("analyze_s", 0)))
        written, expected = int(st.get("written", 0)), int(st.get("expected", 0))
        if st.get("analyzing", True):
            self.script.set(PENDING)
        elif st.get("script_done"):
            self.script.set(DONE, f"{written}/{written}", 1.0)
        else:
            total = max(expected, written + 1)
            self.script.set(RUNNING, f"{written}/{total}", written / total if total else 0.0)
        done, total = int(st.get("voices_done", 0)), int(st.get("voices_total", 0))
        if total <= 0:
            self.voices.set(PENDING)
        elif done >= total and st.get("script_done"):
            self.voices.set(DONE, f"{done}/{total}", 1.0)
        else:
            shown = max(total, expected if not st.get("script_done") else total)
            self.voices.set(RUNNING, f"{done}/{shown}", done / shown if shown else 0.0)
