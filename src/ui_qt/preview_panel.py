"""Preview area (plan 4.2): the frame (drop zone while the project has no media) and the
transport bar. The player's picture (libmpv, P1-5) sits inside the frame at the canvas
aspect; without a player the frame stays black and a banner says why."""
import math
import os
from typing import List, Optional

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QStackedLayout,
                               QToolButton, QVBoxLayout, QWidget)

from src.core import timecode
from src.ui_qt.document import is_video_path
from src.ui_qt.theme import fonts, icons, tokens
from src.ui_qt import widgets as W

C = tokens.color

DROP_TITLE = "អូសវីដេអូមកទីនេះ"
DROP_HINT = "ឬចុចដើម្បីជ្រើសរើស · Drop a screen recording to start"
DROP_BUTTON = "ជ្រើសរើសវីដេអូ"
FRAME_SIZE = {"16:9": (724, 407), "9:16": (248, 440)}


def local_video_paths(mime) -> List[str]:
    """Local video files in a drop, with native separators (Qt gives C:/... on Windows)."""
    if not mime.hasUrls():
        return []
    return [os.path.normpath(u.toLocalFile()) for u in mime.urls()
            if u.isLocalFile() and is_video_path(u.toLocalFile())]


class DropZone(W.DashedFrame):
    """640x360, 1.5 px dashed border.strong, radius 8, bg.timeline (editor-01)."""
    filesDropped = Signal(list)
    browseRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(radius=8, border="border.strong", fill="bg.timeline", width=1.5, parent=parent)
        self.setFixedSize(640, 360)
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.addStretch(1)
        badge = QLabel()
        badge.setFixedSize(56, 56)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setPixmap(icons.pixmap("upload", C("accent.link"), 26))
        badge.setStyleSheet(f"background: {C('accent.soft.bg')}; border-radius: {tokens.RADIUS['card']}px;")
        lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        self.title = W.label(DROP_TITLE, tokens.TYPE_SIZE["drop_title"], 700)
        lay.addWidget(self.title, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(W.label(DROP_HINT, tokens.TYPE_SIZE["body"], 400, "text.secondary"), 0,
                      Qt.AlignmentFlag.AlignHCenter)
        self.button = W.primary_button(DROP_BUTTON, height=36)
        self.button.setStyleSheet("QPushButton { padding: 0 16px; min-height: 36px; max-height: 36px; }")
        self.button.clicked.connect(self.browseRequested)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.browseRequested.emit()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event) -> None:
        if local_video_paths(event.mimeData()):
            event.acceptProposedAction()
            self.set_highlight(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.set_highlight(False)

    def dropEvent(self, event) -> None:
        self.set_highlight(False)
        paths = local_video_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)


class ScanOverlay(QWidget):
    """Modern translucent AI scanner overlay drawn over the video preview while processing."""

    THEMES = {
        "ai": ("#6D5DFC", "#22D3EE"),      # Violet -> Cyan neon scan beam
        "voice": ("#22C55E", "#38BDF8"),   # Emerald -> Sky neon scan beam
        "export": ("#F59E0B", "#6D5DFC"),  # Amber -> Violet neon scan beam
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._phase = 0.0
        self._message = ""
        self._theme = "ai"
        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60fps smooth sweep
        self._timer.timeout.connect(self._tick)
        self.hide()

    def start(self, message: str, theme: str = "ai") -> None:
        self._message = message
        self._theme = theme if theme in self.THEMES else "ai"
        if not self._timer.isActive():
            self._phase = 0.0
            self._timer.start()
        self.raise_()
        self.show()
        self.update()

    def set_message(self, message: str) -> None:
        self._message = message
        if self.isVisible():
            self.update()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.022) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, _e) -> None:
        w, h = self.width(), self.height()
        if w <= 10 or h <= 10:
            return
        c1_hex, c2_hex = self.THEMES.get(self._theme, self.THEMES["ai"])
        c1, c2 = QColor(c1_hex), QColor(c2_hex)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Subtle dark glass tint so the neon scan pops over bright videos
        p.fillRect(self.rect(), QColor(12, 12, 18, 68))

        # 2. Smooth sine-eased scanline position (top <-> bottom)
        pos_norm = 0.5 - 0.5 * math.cos(self._phase)
        going_down = math.sin(self._phase) >= 0
        scan_y = int(pos_norm * h)

        # 3. Trailing neon glow ribbon behind the scan line
        trail_h = max(36, int(h * 0.22))
        y0 = max(0, scan_y - trail_h) if going_down else scan_y
        y1 = scan_y if going_down else min(h, scan_y + trail_h)
        grad = QLinearGradient(0, y0, 0, y1)
        glow_edge = QColor(c2)
        glow_edge.setAlpha(115)
        glow_mid = QColor(c1)
        glow_mid.setAlpha(45)
        glow_zero = QColor(c1)
        glow_zero.setAlpha(0)
        if going_down:
            grad.setColorAt(0.0, glow_zero)
            grad.setColorAt(0.65, glow_mid)
            grad.setColorAt(1.0, glow_edge)
        else:
            grad.setColorAt(0.0, glow_edge)
            grad.setColorAt(0.35, glow_mid)
            grad.setColorAt(1.0, glow_zero)
        p.fillRect(QRectF(0, y0, w, max(1, y1 - y0)), grad)

        # 4. Crisp glowing horizontal laser line (horizontal gradient c1 -> c2 -> c1)
        line_grad = QLinearGradient(0, scan_y, w, scan_y)
        line_grad.setColorAt(0.0, QColor(c1.red(), c1.green(), c1.blue(), 60))
        line_grad.setColorAt(0.2, c1)
        line_grad.setColorAt(0.5, QColor("#FFFFFF"))
        line_grad.setColorAt(0.8, c2)
        line_grad.setColorAt(1.0, QColor(c2.red(), c2.green(), c2.blue(), 60))
        p.setPen(QPen(line_grad, 2.5))
        p.drawLine(0, scan_y, w, scan_y)

        # 5. Four sleek neon corner scanner brackets
        pad, arm = 12, 22
        bracket_col = QColor(c2)
        bracket_col.setAlpha(210)
        p.setPen(QPen(bracket_col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        # Top-left
        p.drawLine(pad, pad, pad + arm, pad)
        p.drawLine(pad, pad, pad, pad + arm)
        # Top-right
        p.drawLine(w - pad, pad, w - pad - arm, pad)
        p.drawLine(w - pad, pad, w - pad, pad + arm)
        # Bottom-left
        p.drawLine(pad, h - pad, pad + arm, h - pad)
        p.drawLine(pad, h - pad, pad, h - pad - arm)
        # Bottom-right
        p.drawLine(w - pad, h - pad, w - pad - arm, h - pad)
        p.drawLine(w - pad, h - pad, w - pad, h - pad - arm)

        # 6. Floating frosted status pill at bottom-center
        if self._message:
            f = fonts.ui_font(tokens.TYPE_SIZE["body"], 600)
            p.setFont(f)
            fm = p.fontMetrics()
            max_tw = max(120, w - 84)
            elided = fm.elidedText(self._message, Qt.TextElideMode.ElideRight, max_tw)
            tw = fm.horizontalAdvance(elided)
            pill_w = min(w - 32, tw + 44)
            pill_h = 34
            px = (w - pill_w) // 2
            py = h - pill_h - 18
            pill_rect = QRectF(px, py, pill_w, pill_h)
            p.setPen(QPen(QColor(c2.red(), c2.green(), c2.blue(), 170), 1.2))
            p.setBrush(QColor(15, 15, 22, 220))
            p.drawRoundedRect(pill_rect, 17, 17)

            # Pulsing status dot inside pill
            pulse = 0.55 + 0.45 * math.sin(self._phase * 2.5)
            dot_c = QColor(c2)
            dot_c.setAlpha(int(255 * pulse))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_c)
            p.drawEllipse(QRectF(px + 14, py + (pill_h - 8) / 2, 8, 8))

            p.setPen(QColor("#F4F4F8"))
            p.drawText(QRectF(px + 28, py, pill_w - 38, pill_h),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        p.end()


class FramePlaceholder(QWidget):
    """The canvas-shaped preview frame (black), holding the player's picture when there is one."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.aspect = (16, 9)
        self.view: Optional[QWidget] = None
        self.scan_overlay = ScanOverlay(self)

    def set_view(self, view: QWidget) -> None:
        self.view = view
        view.setParent(self)
        self._place()
        view.show()
        self.scan_overlay.raise_()

    def set_canvas(self, w: int, h: int) -> None:
        self.aspect = (w or 16, h or 9)
        self._place()
        self.update()

    def _place(self) -> None:
        rect = self.frame_rect()
        if self.view is not None:
            self.view.setGeometry(*rect)
        self.scan_overlay.setGeometry(*rect)
        self.scan_overlay.raise_()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place()

    def frame_rect(self):
        aw, ah = self.aspect
        W_, H_ = self.width() - 40, self.height() - 40
        scale = min(W_ / aw, H_ / ah) if aw and ah else 1
        w, h = int(aw * scale), int(ah * scale)
        return (self.width() - w) // 2, (self.height() - h) // 2, w, h

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y, w, h = self.frame_rect()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(x, y, w, h, tokens.RADIUS["clip"], tokens.RADIUS["clip"])
        p.end()


class TransportBar(QFrame):
    """48 h, bg.timeline, top border: timecode, previous frame, round Play, next frame,
    safe-area toggle, Fit. The player wires these up in P1-5."""
    playRequested = Signal()
    stepRequested = Signal(int)
    safeAreaToggled = Signal(bool)
    fitRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("TransportBar")
        self.setFixedHeight(tokens.LAYOUT["transport.h"])
        self.setStyleSheet(f"#TransportBar {{ background: {C('bg.timeline')}; border: none;"
                           f" border-top: 1px solid {C('border.default')}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(4)
        self.timecode = QLabel()
        self.timecode.setFont(fonts.mono_font(tokens.TYPE_SIZE["body"]))
        self.timecode.setMinimumWidth(190)
        self.timecode.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.timecode)
        lay.addStretch(1)
        self.prev = W.icon_button("prev_frame", "Previous frame")
        self.play = QToolButton()
        self.play.setFixedSize(36, 36)
        self.play.setIcon(icons.icon("play", C("bg.app"), 14))
        self.play.setIconSize(QSize(14, 14))
        self.play.setToolTip("Play · Space")
        self.play.setAccessibleName("Play")
        self.play.setStyleSheet(f"QToolButton {{ background: {C('text.primary')}; border: none;"
                                f" border-radius: 18px; }}"
                                f"QToolButton:disabled {{ background: {C('bg.disabled')}; }}")
        self.next = W.icon_button("next_frame", "Next frame")
        self.prev.clicked.connect(lambda: self.stepRequested.emit(-1))
        self.next.clicked.connect(lambda: self.stepRequested.emit(1))
        self.play.clicked.connect(self.playRequested)
        for b in (self.prev, self.play, self.next):
            lay.addWidget(b)
        lay.addStretch(1)
        self.safe = W.icon_button("safe_area", "Safe area guides")
        self.safe.setCheckable(True)
        self.safe.toggled.connect(self.safeAreaToggled)
        lay.addWidget(self.safe)
        self.fit = QPushButton("Fit")
        self.fit.setFixedHeight(30)
        self.fit.setStyleSheet(f"QPushButton {{ border: 1px solid {C('border.default')};"
                               f" border-radius: {tokens.RADIUS['control']}px; background: transparent;"
                               f" color: {C('text.icon')}; padding: 0 10px; min-height: 30px; max-height: 30px; }}"
                               f"QPushButton:hover {{ background: {C('bg.hover')}; }}")
        self.fit.clicked.connect(self.fitRequested)
        lay.addWidget(self.fit)
        self.set_time(0, 0)
        self.set_enabled(False)

    def set_time(self, pos_us: int, total_us: int) -> None:
        cur = timecode.format_cc(pos_us, always_cc=True)
        tot = timecode.format_cc(total_us, always_cc=True)
        self.timecode.setText(f'<span style="color:{C("text.primary")}">{cur} </span>'
                              f'<span style="color:{C("text.tertiary")}">/ {tot}</span>')

    def set_enabled(self, on: bool, can_play: bool = True) -> None:
        """Frame steps move the playhead with or without a player; Play needs one. Safe area
        and Fit stay off until their overlays exist."""
        for b in (self.prev, self.next):
            b.setEnabled(on)
        self.play.setEnabled(on and can_play)
        for b in (self.safe, self.fit):
            b.setEnabled(False)

    def set_playing(self, playing: bool) -> None:
        name, text = ("pause", "Pause") if playing else ("play", "Play")
        self.play.setIcon(icons.icon(name, C("bg.app"), 14))
        self.play.setToolTip(f"{text} · Space")
        self.play.setAccessibleName(text)


class PreviewPanel(QFrame):
    importRequested = Signal()
    filesDropped = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("PreviewPanel")
        self.setStyleSheet(f"#PreviewPanel {{ background: {C('bg.app')}; border: none; }}")
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.banner = QLabel()
        self.banner.setObjectName("PreviewBanner")
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(f"#PreviewBanner {{ background: {C('toast.error.bg')};"
                                  f" border: none; border-bottom: 1px solid {C('toast.error.border')};"
                                  f" color: {C('danger.fg')}; padding: 8px 12px;"
                                  f" font-size: {tokens.TYPE_SIZE['body']}px; }}")
        self.banner.hide()
        lay.addWidget(self.banner)
        self.stage = QWidget()
        self.stack = QStackedLayout(self.stage)
        empty = QWidget()
        e = QVBoxLayout(empty)
        e.addStretch(1)
        self.drop_zone = DropZone()
        self.drop_zone.browseRequested.connect(self.importRequested)
        self.drop_zone.filesDropped.connect(self.filesDropped)
        e.addWidget(self.drop_zone, 0, Qt.AlignmentFlag.AlignHCenter)
        e.addStretch(1)
        self.stack.addWidget(empty)
        self.frame = FramePlaceholder()
        self.stack.addWidget(self.frame)
        lay.addWidget(self.stage, 1)
        self.transport = TransportBar()
        lay.addWidget(self.transport)

    def set_player_view(self, view: QWidget) -> None:
        self.frame.set_view(view)

    def show_problem(self, text: str) -> None:
        """Full-width banner above the preview (plan 5.6); empty text hides it."""
        self.banner.setText(text)
        self.banner.setVisible(bool(text))

    def set_has_media(self, has_media: bool, canvas=(1920, 1080), total_us: int = 0) -> None:
        self.stack.setCurrentIndex(1 if has_media else 0)
        self.frame.set_canvas(*canvas)
        self.transport.set_time(0, total_us)

    def start_processing(self, message: str, theme: str = "ai") -> None:
        self.frame.scan_overlay.start(message, theme=theme)

    def update_processing(self, message: str) -> None:
        self.frame.scan_overlay.set_message(message)

    def stop_processing(self) -> None:
        self.frame.scan_overlay.stop()

    # dropping a file anywhere on the preview imports it
    def dragEnterEvent(self, event) -> None:
        if local_video_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = local_video_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)
