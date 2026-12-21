"""Plays a short voice sample: winsound on Windows, SoundPlayer (libmpv) elsewhere. Used by the
editor and the Home window's voice page."""
import hashlib
import os
import subprocess
import sys
import tempfile
import wave
from typing import Optional, Tuple

from PySide6.QtCore import QObject, QTimer, Signal


def playable_wav(path: str) -> Tuple[str, float]:
    """Return a native Windows PCM WAV path + exact duration_s (converting non-WAV audio via FFmpeg)."""
    abs_p = os.path.abspath(str(path))
    if abs_p.lower().endswith(".wav"):
        try:
            with wave.open(abs_p, "rb") as w:
                rate = w.getframerate()
                if rate > 0 and w.getsampwidth() == 2:
                    return abs_p, max(0.3, w.getnframes() / float(rate))
        except Exception:
            pass
    # Convert non-WAV (MP3/M4A/OGG/MP4) to a cached PCM WAV for instant native winsound playback
    st = os.stat(abs_p)
    sig = hashlib.sha256(f"{abs_p}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()[:16]
    wav_out = os.path.join(tempfile.gettempdir(), f"aivs_play_{sig}.wav")
    if not (os.path.isfile(wav_out) and os.path.getsize(wav_out) > 1000):
        from src.utils.ffmpeg_utils import get_ffmpeg_binary
        from src.utils.platform_utils import no_window_flags
        subprocess.run(
            [get_ffmpeg_binary(), "-y", "-hide_banner", "-loglevel", "error",
             "-i", abs_p, "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", wav_out],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=no_window_flags(),
            check=True,
            timeout=30,
        )
    dur_s = 3.5
    try:
        with wave.open(wav_out, "rb") as w:
            if w.getframerate() > 0:
                dur_s = max(0.3, w.getnframes() / float(w.getframerate()))
    except Exception:
        pass
    return wav_out, dur_s


class SamplePlayer(QObject):
    """play(path) / stop(); `finished` when the sample ends."""
    finished = Signal()

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._player = None
        self._end = QTimer(self)                # winsound does not report the end
        self._end.setSingleShot(True)
        self._end.timeout.connect(self.finished)

    def play(self, path: str) -> Optional[float]:
        """The length in seconds on Windows, else None. Raises when it cannot be played."""
        if sys.platform != "win32":
            if self._player is None:
                from src.ui_qt.player.sound import SoundPlayer
                self._player = SoundPlayer(self)
                self._player.finished.connect(self.finished)
            self._player.play(str(path))
            return None
        import winsound
        self.stop()
        wav, dur_s = playable_wav(path)
        winsound.PlaySound(wav, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        self._end.start(int(round(dur_s * 1000)) + 180)
        return dur_s

    def stop(self) -> None:
        self._end.stop()
        if sys.platform == "win32":
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if self._player is not None:
            try:
                self._player.stop()
            except Exception:
                pass

    def shutdown(self) -> None:
        self.stop()
        if self._player is not None:
            self._player.shutdown()
            self._player = None
