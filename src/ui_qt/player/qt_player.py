"""Native QtMultimedia fallback preview player when libmpv is not bundled.

Uses QMediaPlayer + QVideoSink painted on a pure QWidget so translucent overlays (like the
AI scanning beam) composite cleanly over live video on Windows without native HWND z-order issues.
"""
import os
from typing import Any, Dict, Optional

from PySide6.QtCore import QObject, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWidgets import QWidget


def _first_local_path_from_edl(url: Optional[str]) -> Optional[str]:
    """Extract the first existing local media file path from an mpv `edl://` URL or plain path."""
    if not url:
        return None
    if os.path.isfile(url):
        return url
    if not url.startswith("edl://"):
        return None
    raw = url[len("edl://"):].encode("utf-8")
    i = 0
    while i < len(raw):
        if raw[i:i + 1] != b"%":
            break
        j = raw.find(b"%", i + 1)
        if j < 0:
            break
        try:
            n = int(raw[i + 1:j])
        except ValueError:
            break
        path_bytes = raw[j + 1:j + 1 + n]
        path = path_bytes.decode("utf-8", errors="ignore")
        if path and not path.startswith("av://") and os.path.isfile(path):
            return path
        nxt = raw.find(b";%", j + 1 + n)
        if nxt < 0:
            break
        i = nxt + 1
    return None


class QtVideoView(QWidget):
    """Pure QWidget video surface backed by QVideoSink so overlays & live filters paint cleanly."""
    failed = Signal(str)

    FILTER_TINTS = {
        "vivid": QColor(56, 189, 248, 22),
        "cinematic": QColor(88, 28, 135, 42),
        "warm": QColor(245, 158, 11, 44),
        "cool": QColor(6, 182, 212, 42),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._image: Optional[QImage] = None
        self._edits: Dict[str, Any] = {}
        self._aspect_mode: str = "original"
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._on_frame)

    def set_video_edits(self, edits: Dict[str, Any]) -> None:
        self._edits = dict(edits or {})
        self.update()

    def set_aspect_mode(self, aspect: str) -> None:
        mode = str(aspect or "original")
        if mode != self._aspect_mode:
            self._aspect_mode = mode
            self.update()

    def _on_frame(self, frame: QVideoFrame) -> None:
        if frame.isValid():
            img = frame.toImage()
            if not img.isNull():
                self._image = img
                self.update()

    def clear(self) -> None:
        self._image = None
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))
        if self._image is not None and not self._image.isNull():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            img = self._image
            fid = str(self._edits.get("filter") or "none")
            if fid == "bw":
                img = img.convertToFormat(QImage.Format.Format_Grayscale8)

            rot = int(self._edits.get("rotate", 0) or 0) % 360
            flip_h = bool(self._edits.get("flip_h", False))
            zoom = max(100, min(160, int(self._edits.get("zoom", 100) or 100))) / 100.0

            p.save()
            cx, cy = self.width() / 2.0, self.height() / 2.0
            p.translate(cx, cy)
            if rot:
                p.rotate(rot)
            sx = -zoom if flip_h else zoom
            p.scale(sx, zoom)

            img_sz = img.size()
            fit_mode = (
                Qt.AspectRatioMode.KeepAspectRatioByExpanding
                if self._aspect_mode in ("16:9", "9:16")
                else Qt.AspectRatioMode.KeepAspectRatio
            )
            scaled = img_sz.scaled(self.size(), fit_mode)
            p.drawImage(
                QRectF(-scaled.width() / 2.0, -scaled.height() / 2.0, scaled.width(), scaled.height()),
                img,
            )
            p.restore()

            # Color filter tint + brightness/contrast visual preview
            tint = self.FILTER_TINTS.get(fid)
            if tint is not None:
                p.fillRect(self.rect(), tint)

            bright = int(self._edits.get("brightness", 0) or 0)
            if bright > 0:
                p.fillRect(self.rect(), QColor(255, 255, 255, min(130, bright * 3)))
            elif bright < 0:
                p.fillRect(self.rect(), QColor(0, 0, 0, min(150, -bright * 3)))

            contrast = int(self._edits.get("contrast", 0) or 0)
            if contrast > 0:
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
                p.fillRect(self.rect(), QColor(128, 128, 128, min(110, contrast * 2)))
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.end()

    def release(self) -> None:
        self._image = None


class QtPlayerController(QObject):
    """QMediaPlayer wrapper matching PlayerController's public signals & methods."""
    positionChanged = Signal(int)   # µs
    playingChanged = Signal(bool)

    def __init__(self, view: QtVideoView, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.view = view
        self.url: Optional[str] = None
        self._source_path: Optional[str] = None
        self._playing = False
        self._target_us = 0

        self._audio = QAudioOutput(self)
        self._audio.setVolume(1.0)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoSink(view.sink)

        self._player.positionChanged.connect(self._on_pos)
        self._player.playbackStateChanged.connect(self._on_state)

    @property
    def loaded(self) -> bool:
        return self._source_path is not None

    @property
    def playing(self) -> bool:
        return self._playing

    def set_source(self, url: Optional[str]) -> None:
        self.url = url
        path = _first_local_path_from_edl(url)
        if path == self._source_path:
            return
        self._source_path = path
        if not path:
            self._player.stop()
            self._player.setSource(QUrl())
            self.view.clear()
            return
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.pause()
        self._player.setPosition(0)

    def play_pause(self) -> None:
        if not self.loaded:
            return
        if self._playing:
            self._player.pause()
        else:
            if self._player.duration() > 0 and self._player.position() >= self._player.duration() - 50:
                self._player.setPosition(0)
            self._player.play()

    def seek(self, us: int, exact: bool = True) -> None:
        if not self.loaded:
            return
        self._target_us = max(0, int(us))
        self._player.setPosition(self._target_us // 1000)

    def set_playback_rate(self, rate: float) -> None:
        try:
            self._player.setPlaybackRate(max(0.25, min(3.0, float(rate or 1.0))))
        except Exception:
            pass

    def shutdown(self, before_terminate=None) -> None:
        try:
            self._player.stop()
            if before_terminate is not None:
                before_terminate()
            self._player.setVideoSink(None)
            self._player.setSource(QUrl())
        except Exception:
            pass

    def _on_pos(self, ms: int) -> None:
        if self._playing:
            self.positionChanged.emit(int(ms) * 1000)

    def _on_state(self, state) -> None:
        now_playing = state == QMediaPlayer.PlaybackState.PlayingState
        if now_playing != self._playing:
            self._playing = now_playing
            self.playingChanged.emit(now_playing)
