"""Preview area (plan 4.2): the frame (drop zone while the project has no media) and the
transport bar. The player's picture (libmpv, P1-5) sits inside the frame at the canvas
aspect; without a player the frame stays black and a banner says why."""
import json
import math
import os
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QStackedLayout,
                               QToolButton, QVBoxLayout, QWidget)

from src.core import timecode
from src.ui_qt.avatar_renderer import draw_cute_studio_avatar
from src.ui_qt.document import is_video_path
from src.ui_qt.panels.edit_video import MIME_VIDEO_ITEM
from src.ui_qt.player.subtitle_overlay import SubtitleDragBox, SubtitleOverlay
from src.ui_qt.theme import fonts, icons, tokens
from src.ui_qt import widgets as W

C = tokens.color
RELINK_BANNER_TEXT = "រកមិនឃើញវីដេអូដើម"          # plan 3.6: "រកមិនឃើញវីដេអូដើម · Relink"
RELINK_BUTTON_TEXT = "Relink"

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
        self.badge = QLabel()
        self.badge.setFixedSize(56, 56)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setPixmap(icons.pixmap("upload", C("accent.link"), 26))
        self.badge.setStyleSheet(f"background: {C('accent.soft.bg')}; border-radius: {tokens.RADIUS['card']}px;")
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignHCenter)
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

    def retheme(self) -> None:
        self.badge.setPixmap(icons.pixmap("upload", C("accent.link"), 26))
        self.badge.setStyleSheet(f"background: {C('accent.soft.bg')}; border-radius: {tokens.RADIUS['card']}px;")
        self.update()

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
    """Modern translucent AI scanner overlay drawn over the video preview while processing,
    with a live Cancel button so the user can abort any long-running task at any time."""
    cancelRequested = Signal()

    THEMES = {
        "ai": ("#6D5DFC", "#22D3EE"),      # Violet -> Cyan neon scan beam
        "voice": ("#22C55E", "#38BDF8"),   # Emerald -> Sky neon scan beam
        "export": ("#F59E0B", "#6D5DFC"),  # Amber -> Violet neon scan beam
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._phase = 0.0
        self._message = ""
        self._theme = "ai"
        self._percent = 0.0
        self._target_percent = 0.0
        self._creep_cap = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60fps smooth sweep
        self._timer.timeout.connect(self._tick)

        self.cancel_btn = QPushButton("បោះបង់ (Cancel)", self)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setFixedHeight(28)
        self.cancel_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.cancel_btn.setStyleSheet(
            "QPushButton { background: rgba(127, 29, 29, 225); color: #FEE2E2;"
            " border: 1.2px solid #EF4444; border-radius: 14px; padding: 0 12px; }"
            "QPushButton:hover { background: #DC2626; color: #FFFFFF; }"
        )
        self.cancel_btn.clicked.connect(self.cancelRequested)
        self.hide()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        bw = self.cancel_btn.sizeHint().width()
        self.cancel_btn.setGeometry(max(12, self.width() - bw - 18), 16, bw, 28)

    def start(self, message: str, theme: str = "ai", percent: int = 3, creep_cap: int = 88) -> None:
        self._message = message
        self._theme = theme if theme in self.THEMES else "ai"
        self._percent = float(max(0, min(100, percent)))
        self._target_percent = self._percent
        self._creep_cap = float(max(0, min(98, creep_cap)))
        if not self._timer.isActive():
            self._phase = 0.0
            self._timer.start()
        bw = self.cancel_btn.sizeHint().width()
        self.cancel_btn.setGeometry(max(12, self.width() - bw - 18), 16, bw, 28)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("បោះបង់ (Cancel)")
        self.raise_()
        self.show()
        self.update()

    def set_progress(self, percent: Optional[int] = None, message: Optional[str] = None,
                     creep_cap: Optional[int] = None) -> None:
        if message is not None:
            self._message = message
        if percent is not None and percent >= 0:
            val = float(max(0, min(100, percent)))
            if val >= self._target_percent or val == 0:
                self._target_percent = val
            if self._percent < val:
                self._percent = max(self._percent, val - 2.0)
        if creep_cap is not None:
            self._creep_cap = float(max(0, min(98, creep_cap)))
        if self.isVisible():
            self.update()

    def set_message(self, message: str) -> None:
        self.set_progress(None, message)

    def current_percent(self) -> int:
        return int(round(max(0.0, min(100.0, self._percent))))

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.022) % (2.0 * math.pi)
        # Smoothly ease displayed percent toward target, and gently creep up to creep_cap while busy
        if self._percent < self._target_percent:
            step = max(0.35, (self._target_percent - self._percent) * 0.16)
            self._percent = min(self._target_percent, self._percent + step)
        elif self._percent < self._creep_cap:
            # Slower creep as it gets closer to cap so progress always feels alive
            rem = self._creep_cap - self._percent
            self._percent = min(self._creep_cap, self._percent + max(0.02, rem * 0.0045))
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

        # 6. Floating frosted status + live % progress HUD card at bottom-center
        if self._message or self._percent > 0:
            pct = self.current_percent()
            pct_text = f"{pct}%"

            # Clean Khmer+Latin font (Inter + Hanuman Regular — avoids thin variable font / faux-bold)
            msg_font = fonts.ui_font(tokens.TYPE_SIZE["body"], 400)
            pct_font = fonts.mono_font(tokens.TYPE_SIZE["body"], 700)

            p.setFont(pct_font)
            pct_w = p.fontMetrics().horizontalAdvance("100%") + 14

            p.setFont(msg_font)
            fm = p.fontMetrics()
            max_pill_w = min(max(280, w - 36), 580)
            max_tw = max(120, max_pill_w - pct_w - 48)
            elided = fm.elidedText(self._message or "កំពុងដំណើរការ...", Qt.TextElideMode.ElideRight, max_tw)
            tw = fm.horizontalAdvance(elided)
            pill_w = max(240, min(max_pill_w, tw + pct_w + 50))
            pill_h = 52
            px = (w - pill_w) // 2
            py = h - pill_h - 16
            pill_rect = QRectF(px, py, pill_w, pill_h)
            p.setPen(QPen(QColor(c2.red(), c2.green(), c2.blue(), 185), 1.3))
            p.setBrush(QColor(14, 15, 22, 232))
            p.drawRoundedRect(pill_rect, 14, 14)

            # Pulsing status dot
            pulse = 0.55 + 0.45 * math.sin(self._phase * 2.5)
            dot_c = QColor(c2)
            dot_c.setAlpha(int(255 * pulse))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_c)
            p.drawEllipse(QRectF(px + 14, py + 12, 8, 8))

            # Clean status message
            p.setFont(msg_font)
            p.setPen(QColor("#F4F4F8"))
            p.drawText(QRectF(px + 28, py + 4, pill_w - pct_w - 40, 24),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

            # Crisp glowing percentage badge on the right
            badge_rect = QRectF(px + pill_w - pct_w - 10, py + 6, pct_w, 20)
            badge_bg = QColor(c1)
            badge_bg.setAlpha(60)
            p.setPen(QPen(QColor(c2.red(), c2.green(), c2.blue(), 190), 1.0))
            p.setBrush(badge_bg)
            p.drawRoundedRect(badge_rect, 10, 10)
            p.setFont(pct_font)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, pct_text)

            # Smooth glowing progress bar inside the bottom of the HUD card
            bar_x = px + 14
            bar_y = py + pill_h - 14
            bar_w = pill_w - 28
            bar_h = 6
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 36))
            p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 3, 3)

            fill_w = max(6.0, bar_w * (max(0.0, min(100.0, self._percent)) / 100.0))
            bar_grad = QLinearGradient(bar_x, bar_y, bar_x + bar_w, bar_y)
            bar_grad.setColorAt(0.0, c1)
            bar_grad.setColorAt(1.0, c2)
            p.setBrush(bar_grad)
            p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 3, 3)
        p.end()


def _parse_rgba(text: str) -> QColor:
    s = str(text or "").strip()
    if s.startswith("rgba(") and s.endswith(")"):
        parts = [p.strip() for p in s[5:-1].split(",")]
        if len(parts) == 4:
            try:
                r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
                a = float(parts[3])
                alpha = int(round(a * 255)) if a <= 1.0 else int(a)
                return QColor(r, g, b, max(0, min(255, alpha)))
            except ValueError:
                pass
    c = QColor(s)
    return c if c.isValid() else QColor(15, 15, 22, 185)


class VideoCanvasOverlay(QWidget):
    """Interactive layer over the video frame: accepts dragged text/filter/avatar cards from
    Edit Video, renders & animates the Cute Studio Talking Avatar with Mic, and lets the user
    click, drag-to-move, drag-corner-to-resize, scroll-to-resize, or delete items on the video."""
    itemDropped = Signal(dict, float, float)      # (payload, norm_x, norm_y)
    overlaySelected = Signal(str)                 # overlay_id clicked on canvas
    overlayMoved = Signal(str, float, float)      # (overlay_id, norm_x, norm_y)
    overlayResized = Signal(str, int)             # (overlay_id, new_font_size)
    overlayDeleted = Signal(str)                  # overlay_id
    avatarMoved = Signal(float, float)            # (norm_x, norm_y)
    avatarResized = Signal(int)                   # new_size_px
    avatarClosed = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._overlays: List[Dict[str, Any]] = []
        self._avatar: Dict[str, Any] = {}
        self._avatar_rect: Optional[QRectF] = None
        self._avatar_del_rect: Optional[QRectF] = None
        self._avatar_resize_rect: Optional[QRectF] = None
        self._avatar_selected = False
        self._dragging_avatar = False
        self._resizing_avatar = False
        self._resize_start_pt = QPointF(0, 0)
        self._resize_start_val = 150
        self._avatar_talking = False
        self._avatar_phase = 0.0
        self._avatar_tick = 0
        self._avatar_timer = QTimer(self)
        self._avatar_timer.setInterval(42)  # ~24fps smooth lip-sync & blink
        self._avatar_timer.timeout.connect(self._step_avatar)
        self._rects: Dict[str, QRectF] = {}
        self._del_rects: Dict[str, QRectF] = {}
        self._resize_rects: Dict[str, QRectF] = {}
        self._selected_id: Optional[str] = None
        self._dragging_id: Optional[str] = None
        self._resizing_id: Optional[str] = None
        self._drag_offset = QPointF(0, 0)
        self._drop_hover = False

    def set_overlays(self, overlays: List[Dict[str, Any]]) -> None:
        self._overlays = [dict(o) for o in (overlays or [])]
        ids = {o.get("id") for o in self._overlays}
        if self._selected_id not in ids:
            self._selected_id = None
        self.update()

    def set_avatar(self, avatar: Dict[str, Any]) -> None:
        self._avatar = dict(avatar or {})
        enabled = bool(self._avatar.get("enabled", False))
        if enabled and not self._avatar_timer.isActive():
            self._avatar_timer.start()
        elif not enabled:
            self._avatar_timer.stop()
            self._avatar_selected = False
            self._avatar_rect = None
        self.update()

    def set_avatar_talking(self, talking: bool) -> None:
        self._avatar_talking = bool(talking)
        if bool(self._avatar.get("enabled", False)):
            self.update()

    def _step_avatar(self) -> None:
        self._avatar_tick += 1
        self._avatar_phase = (self._avatar_phase + 0.34) % (2.0 * math.pi * 100.0)
        if self.isVisible():
            self.update()

    # Drag & drop from EditVideoPanel ----------------------------------
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_VIDEO_ITEM):
            event.acceptProposedAction()
            self._drop_hover = True
            self.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self._drop_hover = False
        self.update()

    def dropEvent(self, event) -> None:
        self._drop_hover = False
        self.update()
        if not event.mimeData().hasFormat(MIME_VIDEO_ITEM):
            event.ignore()
            return
        try:
            raw = bytes(event.mimeData().data(MIME_VIDEO_ITEM)).decode("utf-8")
            payload = json.loads(raw)
        except Exception:
            event.ignore()
            return
        pos = event.position()
        nx = max(0.08, min(0.92, pos.x() / max(1.0, float(self.width()))))
        ny = max(0.08, min(0.92, pos.y() / max(1.0, float(self.height()))))
        event.acceptProposedAction()
        self.itemDropped.emit(payload, nx, ny)

    # Direct manipulation on canvas ------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pt = event.position()
        # Check red delete badge on avatar first
        if self._avatar_selected and self._avatar_del_rect is not None and self._avatar_del_rect.contains(pt):
            self._avatar_selected = False
            self.avatarClosed.emit()
            self.update()
            return
        # Check bottom-right resize handle on avatar
        if self._avatar_selected and self._avatar_resize_rect is not None and self._avatar_resize_rect.contains(pt):
            self._resizing_avatar = True
            self._resize_start_pt = pt
            self._resize_start_val = int(self._avatar.get("size", 150))
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            return
        # Check red delete badge & resize handle on selected text overlay
        if self._selected_id and self._selected_id in self._del_rects:
            if self._del_rects[self._selected_id].contains(pt):
                oid = self._selected_id
                self._selected_id = None
                self.overlayDeleted.emit(oid)
                self.update()
                return
        if self._selected_id and self._selected_id in self._resize_rects:
            if self._resize_rects[self._selected_id].contains(pt):
                self._resizing_id = self._selected_id
                self._resize_start_pt = pt
                ov = next((o for o in self._overlays if o.get("id") == self._selected_id), None)
                self._resize_start_val = int((ov or {}).get("font_size", 28))
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                return
        # Hit test avatar
        if self._avatar.get("enabled") and self._avatar_rect is not None and self._avatar_rect.contains(pt):
            self._avatar_selected = True
            self._dragging_avatar = True
            self._selected_id = None
            self._drag_offset = pt - self._avatar_rect.center()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return
        # Hit test overlays top-to-bottom
        for ov in reversed(self._overlays):
            oid = ov.get("id")
            r = self._rects.get(oid)
            if r is not None and r.contains(pt):
                self._selected_id = oid
                self._avatar_selected = False
                self._dragging_id = oid
                self._drag_offset = pt - r.center()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.overlaySelected.emit(str(oid))
                self.update()
                return
        self._selected_id = None
        self._avatar_selected = False
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._resizing_avatar:
            delta = (event.position().x() - self._resize_start_pt.x()) + (event.position().y() - self._resize_start_pt.y())
            new_sz = max(60, min(280, int(round(self._resize_start_val + delta * 0.9))))
            self._avatar["size"] = new_sz
            self.update()
            return
        if self._resizing_id:
            delta = (event.position().x() - self._resize_start_pt.x()) + (event.position().y() - self._resize_start_pt.y())
            new_fs = max(14, min(72, int(round(self._resize_start_val + delta * 0.25))))
            for ov in self._overlays:
                if ov.get("id") == self._resizing_id:
                    ov["font_size"] = new_fs
                    break
            self.update()
            return
        if self._dragging_avatar:
            pt = event.position() - self._drag_offset
            nx = max(0.08, min(0.92, pt.x() / max(1.0, float(self.width()))))
            ny = max(0.08, min(0.92, pt.y() / max(1.0, float(self.height()))))
            self._avatar["x"] = nx
            self._avatar["y"] = ny
            self.update()
            return
        if self._dragging_id:
            pt = event.position() - self._drag_offset
            nx = max(0.06, min(0.94, pt.x() / max(1.0, float(self.width()))))
            ny = max(0.06, min(0.94, pt.y() / max(1.0, float(self.height()))))
            for ov in self._overlays:
                if ov.get("id") == self._dragging_id:
                    ov["x"] = nx
                    ov["y"] = ny
                    break
            self.update()
            return
        # Hover cursor over resize handles, overlays, or avatar
        pt = event.position()
        if (self._avatar_selected and self._avatar_resize_rect and self._avatar_resize_rect.contains(pt)) or (
            self._selected_id and self._selected_id in self._resize_rects and self._resize_rects[self._selected_id].contains(pt)
        ):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            return
        hit = any(r.contains(pt) for r in self._rects.values()) or (
            self._avatar.get("enabled") and self._avatar_rect is not None and self._avatar_rect.contains(pt)
        )
        self.setCursor(Qt.CursorShape.OpenHandCursor if hit else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self._resizing_avatar and event.button() == Qt.MouseButton.LeftButton:
            self._resizing_avatar = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.avatarResized.emit(int(self._avatar.get("size", 150)))
            return
        if self._resizing_id and event.button() == Qt.MouseButton.LeftButton:
            oid = self._resizing_id
            self._resizing_id = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            for ov in self._overlays:
                if ov.get("id") == oid:
                    self.overlayResized.emit(oid, int(ov.get("font_size", 28)))
                    break
            return
        if self._dragging_avatar and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_avatar = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.avatarMoved.emit(float(self._avatar.get("x", 0.84)), float(self._avatar.get("y", 0.74)))
            return
        if self._dragging_id and event.button() == Qt.MouseButton.LeftButton:
            oid = self._dragging_id
            self._dragging_id = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            for ov in self._overlays:
                if ov.get("id") == oid:
                    self.overlayMoved.emit(oid, float(ov["x"]), float(ov["y"]))
                    break
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        dy = event.angleDelta().y()
        if not dy:
            return super().wheelEvent(event)
        step = 1 if dy > 0 else -1
        pt = event.position()
        # Scroll over selected avatar -> resize live
        if self._avatar.get("enabled") and self._avatar_rect is not None and self._avatar_rect.contains(pt):
            new_sz = max(60, min(280, int(self._avatar.get("size", 150)) + step * 12))
            self._avatar["size"] = new_sz
            self._avatar_selected = True
            self.update()
            self.avatarResized.emit(new_sz)
            event.accept()
            return
        # Scroll over selected text overlay -> resize font live
        for ov in reversed(self._overlays):
            oid = ov.get("id")
            r = self._rects.get(oid)
            if r is not None and r.contains(pt):
                new_fs = max(14, min(72, int(ov.get("font_size", 28)) + step * 3))
                ov["font_size"] = new_fs
                self._selected_id = oid
                self.update()
                self.overlayResized.emit(str(oid), new_fs)
                event.accept()
                return
        super().wheelEvent(event)

    def paintEvent(self, _e) -> None:
        w, h = self.width(), self.height()
        if w <= 10 or h <= 10:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._rects.clear()
        self._del_rects.clear()
        self._resize_rects.clear()

        scale = max(0.55, min(1.3, w / 680.0))
        for ov in self._overlays:
            oid = str(ov.get("id") or "")
            txt = str(ov.get("text") or "")
            if not txt:
                continue
            px = max(12, int(round(int(ov.get("font_size", 26)) * scale)))
            f = fonts._font(("Kantumruy Pro", "Hanuman", "Inter"), px, 700)
            p.setFont(f)
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(txt)
            th = fm.height()
            pad_x, pad_y = int(14 * scale), int(7 * scale)
            bw, bh = min(w - 20, tw + pad_x * 2), th + pad_y * 2
            cx = float(ov.get("x", 0.5)) * w
            cy = float(ov.get("y", 0.25)) * h
            rx = max(6.0, min(w - bw - 6.0, cx - bw / 2.0))
            ry = max(6.0, min(h - bh - 6.0, cy - bh / 2.0))
            rect = QRectF(rx, ry, bw, bh)
            self._rects[oid] = rect

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_parse_rgba(ov.get("bg", "rgba(15,15,22,0.72)")))
            radius = bh / 2.0 if ov.get("style") in ("badge", "cta") else 8.0
            p.drawRoundedRect(rect, radius, radius)

            p.setPen(QColor(str(ov.get("color") or "#FFFFFF")))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)

            if oid == self._selected_id:
                p.setPen(QPen(QColor("#FFFFFF"), 1.6, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), radius + 2, radius + 2)
                # Red × delete handle at top-right
                dr = QRectF(rect.right() - 8, rect.top() - 10, 18, 18)
                self._del_rects[oid] = dr
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#EF4444"))
                p.drawEllipse(dr)
                p.setPen(QPen(QColor("#FFFFFF"), 1.8))
                p.drawLine(dr.left() + 5, dr.top() + 5, dr.right() - 5, dr.bottom() - 5)
                p.drawLine(dr.right() - 5, dr.top() + 5, dr.left() + 5, dr.bottom() - 5)
                # Cyan bottom-right resize handle (drag to scale text!)
                rr = QRectF(rect.right() - 7, rect.bottom() - 7, 16, 16)
                self._resize_rects[oid] = rr
                p.setPen(QPen(QColor("#0F172A"), 1.5))
                p.setBrush(QColor("#22D3EE"))
                p.drawRoundedRect(rr, 4, 4)

        # Cute Studio Talking Avatar with Mic (animated live!)
        self._avatar_rect = None
        self._avatar_del_rect = None
        self._avatar_resize_rect = None
        if self._avatar.get("enabled"):
            side = max(56.0, min(min(w, h) * 0.72, float(self._avatar.get("size", 150)) * scale))
            ax = max(6.0, min(w - side - 6.0, float(self._avatar.get("x", 0.84)) * w - side / 2.0))
            ay = max(6.0, min(h - side - 6.0, float(self._avatar.get("y", 0.74)) * h - side / 2.0))
            arect = QRectF(ax, ay, side, side)
            self._avatar_rect = arect
            if self._avatar_talking:
                # Natural multi-harmonic syllable mouth rhythm
                t = self._avatar_phase
                mouth = 0.45 + 0.35 * math.sin(t * 2.3) + 0.20 * math.sin(t * 5.1)
                mouth = max(0.10, min(1.0, mouth))
            else:
                mouth = 0.0
            blink = (self._avatar_tick % 96) in (0, 1, 2)
            draw_cute_studio_avatar(
                p,
                arect,
                character=str(self._avatar.get("character", "piseth_cute")),
                shape=str(self._avatar.get("shape", "card")),
                mouth_open=mouth,
                blink=blink,
                bob_phase=self._avatar_phase,
                mic_glow=bool(self._avatar.get("mic_glow", True)),
            )
            if self._avatar_selected:
                p.setPen(QPen(QColor("#FFFFFF"), 1.6, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(arect.adjusted(-3, -3, 3, 3), 12, 12)
                dr = QRectF(arect.right() - 8, arect.top() - 10, 18, 18)
                self._avatar_del_rect = dr
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#EF4444"))
                p.drawEllipse(dr)
                p.setPen(QPen(QColor("#FFFFFF"), 1.8))
                p.drawLine(dr.left() + 5, dr.top() + 5, dr.right() - 5, dr.bottom() - 5)
                p.drawLine(dr.right() - 5, dr.top() + 5, dr.left() + 5, dr.bottom() - 5)
                # Cyan bottom-right resize grip handle (drag to enlarge/shrink avatar!)
                rr = QRectF(arect.right() - 7, arect.bottom() - 7, 16, 16)
                self._avatar_resize_rect = rr
                p.setPen(QPen(QColor("#0F172A"), 1.5))
                p.setBrush(QColor("#22D3EE"))
                p.drawRoundedRect(rr, 4, 4)

        if self._drop_hover:
            p.fillRect(self.rect(), QColor(109, 93, 252, 36))
            p.setPen(QPen(QColor("#A99FFF"), 2.5, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(6, 6, -6, -6), 8, 8)
            p.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"], 600))
            p.setPen(QColor("#FFFFFF"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "ទម្លាក់ទីនេះដើម្បីដាក់លើវីដេអូ")

        p.end()


class FramePlaceholder(QWidget):
    """The canvas-shaped preview frame (black), holding the player's picture when there is one."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.aspect = (16, 9)
        self.zoom = 1.0
        self.view: Optional[QWidget] = None
        self.canvas_overlay = VideoCanvasOverlay(self)
        self.sub_overlay = SubtitleOverlay(self)          # P4-3: safe areas, fallback cue text
        self.sub_box = SubtitleDragBox(self.sub_overlay, self)
        self.scan_overlay = ScanOverlay(self)

    def set_zoom(self, zoom: float) -> None:
        self.zoom = max(0.5, min(2.0, float(zoom)))
        self._place()
        self.update()

    def set_view(self, view: QWidget) -> None:
        self.view = view
        view.setParent(self)
        self._place()
        view.show()
        self._raise_overlays()

    def set_canvas(self, w: int, h: int) -> None:
        self.aspect = (w or 16, h or 9)
        self._place()
        self.update()

    def _place(self) -> None:
        rect = self.frame_rect()
        if self.view is not None:
            self.view.setGeometry(*rect)
        self.canvas_overlay.setGeometry(*rect)
        self.sub_overlay.setGeometry(*rect)
        self.scan_overlay.setGeometry(*rect)
        self._raise_overlays()
        self.sub_box.relayout()

    def _raise_overlays(self) -> None:
        for w in (self.canvas_overlay, self.sub_overlay, self.sub_box, self.scan_overlay):
            w.raise_()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place()

    def frame_rect(self):
        aw, ah = self.aspect
        W_, H_ = max(40, self.width() - 40), max(40, self.height() - 40)
        base_scale = min(W_ / aw, H_ / ah) if aw and ah else 1
        scale = base_scale * self.zoom
        w = max(80, min(self.width() - 8, int(aw * scale)))
        h = max(60, min(self.height() - 8, int(ah * scale)))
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
    safe-area toggle, zoom -/Fit/+."""
    playRequested = Signal()
    stepRequested = Signal(int)
    safeAreaToggled = Signal(bool)
    fitRequested = Signal()
    zoomStepRequested = Signal(float)
    replaceVideoRequested = Signal()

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
        _zbtn_qss = (
            f"QPushButton {{ border: 1px solid {C('border.default')};"
            f" border-radius: {tokens.RADIUS['control']}px; background: transparent;"
            f" color: {C('text.icon')}; padding: 0 8px; min-height: 30px; max-height: 30px; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; }}"
        )
        self.zoom_out = QPushButton("-")
        self.zoom_out.setFixedSize(28, 30)
        self.zoom_out.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_out.setToolTip("បង្រួម Preview វីដេអូ (Zoom Out)")
        self.zoom_out.setStyleSheet(_zbtn_qss)
        self.zoom_out.clicked.connect(lambda: self.zoomStepRequested.emit(-0.15))
        lay.addWidget(self.zoom_out)

        self.fit = QPushButton("Fit")
        self.fit.setFixedHeight(30)
        self.fit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fit.setToolTip("ទំហំល្មម (Reset Zoom Fit)")
        self.fit.setStyleSheet(_zbtn_qss)
        self.fit.clicked.connect(self.fitRequested)
        lay.addWidget(self.fit)

        self.zoom_in = QPushButton("+")
        self.zoom_in.setFixedSize(28, 30)
        self.zoom_in.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_in.setToolTip("ពង្រីក Preview វីដេអូ (Zoom In)")
        self.zoom_in.setStyleSheet(_zbtn_qss)
        self.zoom_in.clicked.connect(lambda: self.zoomStepRequested.emit(0.15))
        lay.addWidget(self.zoom_in)

        self.replace_video_btn = QPushButton("ប្តូរវីដេអូ")
        self.replace_video_btn.setFixedHeight(30)
        self.replace_video_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.replace_video_btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.replace_video_btn.setToolTip("ជ្រើសវីដេអូថ្មីមកជំនួស (Replace Video)")
        self.replace_video_btn.setStyleSheet(_zbtn_qss)
        self.replace_video_btn.clicked.connect(self.replaceVideoRequested)
        lay.addWidget(self.replace_video_btn)
        self._pos_us = 0
        self._total_us = 0
        self._playing = False
        self.set_time(0, 0)
        self.set_enabled(False)

    def retheme(self) -> None:
        self.setStyleSheet(f"#TransportBar {{ background: {C('bg.timeline')}; border: none;"
                           f" border-top: 1px solid {C('border.default')}; }}")
        self.play.setStyleSheet(f"QToolButton {{ background: {C('text.primary')}; border: none;"
                                f" border-radius: 18px; }}"
                                f"QToolButton:disabled {{ background: {C('bg.disabled')}; }}")
        _zbtn_qss = (
            f"QPushButton {{ border: 1px solid {C('border.default')};"
            f" border-radius: {tokens.RADIUS['control']}px; background: transparent;"
            f" color: {C('text.icon')}; padding: 0 8px; min-height: 30px; max-height: 30px; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; }}"
        )
        for b in (self.zoom_out, self.fit, self.zoom_in, self.replace_video_btn):
            b.setStyleSheet(_zbtn_qss)
        self.set_playing(self._playing)
        self.set_time(self._pos_us, self._total_us)

    def set_time(self, pos_us: int, total_us: int) -> None:
        self._pos_us, self._total_us = pos_us, total_us
        cur = timecode.format_cc(pos_us, always_cc=True)
        tot = timecode.format_cc(total_us, always_cc=True)
        self.timecode.setText(f'<span style="color:{C("text.primary")}">{cur} </span>'
                              f'<span style="color:{C("text.tertiary")}">/ {tot}</span>')

    def set_enabled(self, on: bool, can_play: bool = True) -> None:
        """Frame steps move the playhead with or without a player; Play needs one."""
        for b in (self.prev, self.next):
            b.setEnabled(on)
        self.play.setEnabled(on and can_play)
        self.safe.setEnabled(on)
        for b in (self.zoom_out, self.fit, self.zoom_in, self.replace_video_btn):
            b.setEnabled(on)

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        name, text = ("pause", "Pause") if playing else ("play", "Play")
        self.play.setIcon(icons.icon(name, C("bg.app"), 14))
        self.play.setToolTip(f"{text} · Space")
        self.play.setAccessibleName(text)


class VideoSeekSlider(QSlider):
    """Click-anywhere-to-jump horizontal video scrubber bar (កន្លែងសារវីដេអូ)."""
    seekUs = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._total_us = 0
        self._dragging = False
        self.setRange(0, 1000)
        self.setValue(0)
        self.setFixedHeight(16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("អូស ឬចុចដើម្បីសារវីដេអូ (Seek Video)")
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(
            f"QSlider {{ background: {C('bg.timeline')}; padding: 0 12px; }}"
            f"QSlider::groove:horizontal {{ height: 4px; background: {C('bg.active')}; border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {C('accent')}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -4px 0; border-radius: 6px;"
            f" background: #FFFFFF; border: 2px solid {C('accent')}; }}"
            f"QSlider::handle:horizontal:hover {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}"
        )

    def set_time(self, pos_us: int, total_us: int) -> None:
        self._total_us = max(0, int(total_us))
        if self._dragging:
            return
        val = int(round(1000.0 * pos_us / self._total_us)) if self._total_us > 0 else 0
        self.blockSignals(True)
        self.setValue(max(0, min(1000, val)))
        self.blockSignals(False)

    def _us_for_x(self, x: float) -> int:
        if self._total_us <= 0:
            return 0
        pad = 12.0
        usable = max(1.0, float(self.width()) - pad * 2.0)
        frac = max(0.0, min(1.0, (x - pad) / usable))
        return int(round(frac * self._total_us))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._total_us > 0:
            self._dragging = True
            us = self._us_for_x(e.position().x())
            self.setValue(int(round(1000.0 * us / self._total_us)))
            self.seekUs.emit(us)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._dragging and self._total_us > 0:
            us = self._us_for_x(e.position().x())
            self.setValue(int(round(1000.0 * us / self._total_us)))
            self.seekUs.emit(us)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._dragging and e.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            if self._total_us > 0:
                self.seekUs.emit(self._us_for_x(e.position().x()))
            e.accept()
            return
        super().mouseReleaseEvent(e)


class PreviewPanel(QFrame):
    importRequested = Signal()
    replaceVideoRequested = Signal()
    filesDropped = Signal(list)
    seekRequested = Signal(int)                   # µs from video seek bar
    videoItemDropped = Signal(dict, float, float)
    overlaySelected = Signal(str)
    overlayMoved = Signal(str, float, float)
    overlayResized = Signal(str, int)
    overlayDeleted = Signal(str)
    avatarMoved = Signal(float, float)
    avatarResized = Signal(int)
    avatarClosed = Signal()
    cancelProcessingRequested = Signal()
    relinkRequested = Signal()
    subtitleMoved = Signal(float, float)          # P4-3: style position while dragging
    subtitleDragStarted = Signal()
    subtitleDragFinished = Signal()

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
        # media used by the project is gone (plan 3.6): preview is blocked until relink
        self.relink_banner = QFrame()
        self.relink_banner.setObjectName("RelinkBanner")
        rl = QHBoxLayout(self.relink_banner)
        rl.setContentsMargins(12, 6, 12, 6)
        rl.setSpacing(8)
        self.relink_text = QLabel(RELINK_BANNER_TEXT)
        self.relink_text.setObjectName("RelinkBannerText")
        rl.addWidget(self.relink_text, 1)
        self.relink_button = QPushButton(RELINK_BUTTON_TEXT)
        self.relink_button.setObjectName("RelinkBannerButton")
        self.relink_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.relink_button.setFixedHeight(26)
        self.relink_button.clicked.connect(self.relinkRequested)
        rl.addWidget(self.relink_button)
        self._style_relink_banner()
        self.relink_banner.hide()
        lay.addWidget(self.relink_banner)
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
        self.frame.canvas_overlay.itemDropped.connect(self.videoItemDropped)
        self.frame.canvas_overlay.overlaySelected.connect(self.overlaySelected)
        self.frame.canvas_overlay.overlayMoved.connect(self.overlayMoved)
        self.frame.canvas_overlay.overlayResized.connect(self.overlayResized)
        self.frame.canvas_overlay.overlayDeleted.connect(self.overlayDeleted)
        self.frame.canvas_overlay.avatarMoved.connect(self.avatarMoved)
        self.frame.canvas_overlay.avatarResized.connect(self.avatarResized)
        self.frame.canvas_overlay.avatarClosed.connect(self.avatarClosed)
        self.frame.scan_overlay.cancelRequested.connect(self.cancelProcessingRequested)
        self.frame.sub_box.moved.connect(self.subtitleMoved)
        self.frame.sub_box.dragStarted.connect(self.subtitleDragStarted)
        self.frame.sub_box.dragFinished.connect(self.subtitleDragFinished)
        self.stack.addWidget(self.frame)
        lay.addWidget(self.stage, 1)
        self.seek_bar = VideoSeekSlider()
        self.seek_bar.seekUs.connect(self.seekRequested)
        self.seek_bar.setEnabled(False)
        lay.addWidget(self.seek_bar)
        self.transport = TransportBar()
        self.transport.zoomStepRequested.connect(self._step_preview_zoom)
        self.transport.fitRequested.connect(self._reset_preview_zoom)
        self.transport.replaceVideoRequested.connect(self.replaceVideoRequested)
        self.transport.safeAreaToggled.connect(self.frame.sub_overlay.set_show_safe)
        lay.addWidget(self.transport)

    def _step_preview_zoom(self, delta: float) -> None:
        new_z = max(0.5, min(2.0, round(self.frame.zoom + delta, 2)))
        self.frame.set_zoom(new_z)
        self.transport.fit.setText(f"{int(round(new_z * 100))}%")

    def _reset_preview_zoom(self) -> None:
        self.frame.set_zoom(1.0)
        self.transport.fit.setText("Fit")

    def set_player_view(self, view: QWidget) -> None:
        self.frame.set_view(view)

    def set_subtitle(self, cue, pos, play_res, editing: bool, draw_text: bool) -> None:
        """The cue at the playhead (or None), the style position, the canvas PlayRes; the
        drag box shows while `editing`; `draw_text` when the player cannot show ASS (P4-3)."""
        frame = self.frame
        if frame.sub_box.dragging:           # the drag owns the position until it ends
            pos = frame.sub_overlay.pos
        frame.sub_overlay.set_cue(cue, pos, play_res)
        frame.sub_overlay.set_draw_text(draw_text)
        frame.sub_box.set_editing(editing)

    def show_missing(self, count: int) -> None:
        """The relink banner while `count` media files are missing (0 hides it)."""
        self.relink_text.setText(RELINK_BANNER_TEXT if count <= 1 else f"{RELINK_BANNER_TEXT} ({count})")
        self.relink_banner.setVisible(count > 0)

    def _style_relink_banner(self) -> None:
        self.relink_banner.setStyleSheet(
            f"#RelinkBanner {{ background: {C('toast.error.bg')}; border: none;"
            f" border-bottom: 1px solid {C('toast.error.border')}; }}"
            f"#RelinkBannerText {{ color: {C('danger.fg')}; background: transparent;"
            f" font-size: {tokens.TYPE_SIZE['body']}px; }}"
            f"#RelinkBannerButton {{ color: {C('text.primary')}; background: {C('bg.hover')};"
            f" border: 1px solid {C('border.strong')}; border-radius: 6px; padding: 0 12px; }}"
            f"#RelinkBannerButton:hover {{ border-color: {C('accent')}; }}")

    def show_problem(self, text: str) -> None:
        """Full-width banner above the preview (plan 5.6); empty text hides it."""
        self.banner.setText(text)
        self.banner.setVisible(bool(text))

    def set_has_media(self, has_media: bool, canvas=(1920, 1080), total_us: int = 0) -> None:
        self.stack.setCurrentIndex(1 if has_media else 0)
        self.frame.set_canvas(*canvas)
        self.seek_bar.setEnabled(has_media)
        self.seek_bar.set_time(0, total_us)
        self.transport.set_time(0, total_us)

    def set_time(self, pos_us: int, total_us: int) -> None:
        self.seek_bar.set_time(pos_us, total_us)
        self.transport.set_time(pos_us, total_us)

    def retheme(self) -> None:
        self.setStyleSheet(f"#PreviewPanel {{ background: {C('bg.app')}; border: none; }}")
        self.banner.setStyleSheet(
            f"#PreviewBanner {{ background: {C('toast.error.bg')};"
            f" border: none; border-bottom: 1px solid {C('toast.error.border')};"
            f" color: {C('danger.fg')}; padding: 8px 12px;"
            f" font-size: {tokens.TYPE_SIZE['body']}px; }}"
        )
        self._style_relink_banner()

    def set_overlays(self, overlays: List[Dict[str, Any]]) -> None:
        self.frame.canvas_overlay.set_overlays(overlays)

    def set_avatar(self, avatar: Dict[str, Any]) -> None:
        self.frame.canvas_overlay.set_avatar(avatar)

    def set_avatar_talking(self, talking: bool) -> None:
        self.frame.canvas_overlay.set_avatar_talking(talking)

    def start_processing(self, message: str, theme: str = "ai", percent: int = 3, creep_cap: int = 88) -> None:
        self.frame.scan_overlay.start(message, theme=theme, percent=percent, creep_cap=creep_cap)

    def update_processing(self, message: str, percent: Optional[int] = None, creep_cap: Optional[int] = None) -> None:
        self.frame.scan_overlay.set_progress(percent=percent, message=message, creep_cap=creep_cap)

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
