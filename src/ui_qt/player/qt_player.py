"""Native QtMultimedia fallback preview player when libmpv is not bundled.

Uses QMediaPlayer + QVideoSink painted on a pure QWidget so translucent overlays (like the
AI scanning beam) composite cleanly over live video on Windows without native HWND z-order issues.
"""
import os
from typing import Optional

from PySide6.QtCore import QObject, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPainter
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
    """Pure QWidget video surface backed by QVideoSink so overlays paint cleanly on top."""
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._image: Optional[QImage] = None
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._on_frame)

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
            img_sz = self._image.size()
            scaled = img_sz.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            p.drawImage(QRect(x, y, scaled.width(), scaled.height()), self._image)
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
