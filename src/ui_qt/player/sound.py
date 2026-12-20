"""Audio-only playback for voice previews (Standard TTS samples, clone references).

Plays through the libmpv the editor already bundles, with video off, so the app needs no
extra Qt module. When libmpv cannot be loaded it falls back to PySide6.QtMultimedia, which
is only present when PySide6-Addons is installed (release builds ship PySide6-Essentials).
Windows previews use winsound in the editor window and do not come here.
"""
import locale
import os
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

POLL_MS = 100
START_TIMEOUT_MS = 3000    # a file mpv never starts (unreadable) ends the preview


class SoundUnavailable(RuntimeError):
    """Neither libmpv nor QtMultimedia can play audio."""


def _mpv_backend():
    from src.utils.libmpv import import_mpv
    mpv = import_mpv()
    locale.setlocale(locale.LC_NUMERIC, "C")     # libmpv refuses to start otherwise
    return mpv.MPV(vo="null", vid="no", idle="yes", keep_open="no", config=False,
                   input_default_bindings=False)


class SoundPlayer(QObject):
    """play(path) / stop(); `finished` when a file ends or is stopped."""
    finished = Signal()

    def __init__(self, parent: Optional[QObject] = None,
                 mpv_factory: Callable[[], object] = _mpv_backend, poll_ms: int = POLL_MS):
        super().__init__(parent)
        self._mpv_factory = mpv_factory
        self._mpv = None
        self._qt = None                     # (QMediaPlayer, QAudioOutput) fallback
        self._playing = False
        self._started = False               # mpv left idle for this file (loadfile is async)
        self._waited_ms = 0
        self._poll_ms = poll_ms
        self._poll = QTimer(self)
        self._poll.setInterval(poll_ms)
        self._poll.timeout.connect(self._check_ended)

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def backend(self) -> str:
        return "libmpv" if self._mpv is not None else "qtmultimedia" if self._qt is not None else ""

    def _open(self) -> None:
        if self._mpv is not None or self._qt is not None:
            return
        try:
            self._mpv = self._mpv_factory()
            return
        except Exception as mpv_exc:     # noqa: BLE001 - libmpv missing or unusable: try Qt
            try:
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            except ImportError:
                raise SoundUnavailable(f"libmpv: {mpv_exc}; QtMultimedia not installed") from mpv_exc
        out = QAudioOutput(self)
        out.setVolume(1.0)
        player = QMediaPlayer(self)
        player.setAudioOutput(out)
        player.playbackStateChanged.connect(self._qt_state)
        self._qt = (player, out)

    def play(self, path: str) -> None:
        self._open()
        path = os.path.abspath(path)
        if self._mpv is not None:
            self._mpv.command("loadfile", path, "replace")
            self._mpv.pause = False
            self._playing = True
            self._started = False
            self._waited_ms = 0
            self._poll.start()
        else:
            from PySide6.QtCore import QUrl
            player = self._qt[0]
            player.stop()
            player.setSource(QUrl.fromLocalFile(path))
            self._playing = True
            player.play()

    def stop(self) -> None:
        if self._mpv is not None:
            try:
                self._mpv.command("stop")
            except Exception:
                pass
        elif self._qt is not None:
            from PySide6.QtCore import QUrl
            self._qt[0].stop()
            self._qt[0].setSource(QUrl())
        self._end()

    def _check_ended(self) -> None:
        try:
            idle = bool(self._mpv.idle_active)
        except Exception:
            idle = True
        if not idle:
            self._started = True
            return
        self._waited_ms += self._poll_ms
        if self._started or self._waited_ms >= START_TIMEOUT_MS:
            self._end()

    def _qt_state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlaybackState.StoppedState:
            self._end()

    def _end(self) -> None:
        self._poll.stop()
        if self._playing:
            self._playing = False
            self.finished.emit()

    def shutdown(self) -> None:
        self._poll.stop()
        self._playing = False
        if self._mpv is not None:
            try:
                self._mpv.terminate()
            except Exception:
                pass
            self._mpv = None
