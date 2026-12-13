"""Native QtMultimedia fallback preview player when libmpv is not bundled.

Implements the same controller/view interface as PlayerController + MpvView so Play/Pause,
timeline scrubbing, frame stepping, and live video+audio preview work out of the box on Windows
using PySide6's built-in QMediaPlayer + QVideoWidget.
"""
import os
from typing import Optional

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget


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


class QtVideoView(QVideoWidget):
    """QVideoWidget matching MpvView's `failed` signal and `release()` hook."""
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: #000000;")

    def release(self) -> None:
        pass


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
        self._player.setVideoOutput(view)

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
            return
        self._player.setSource(QUrl.fromLocalFile(path))
        # Pause at frame 0 so the first video frame renders immediately on import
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
            self._player.setVideoOutput(None)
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
