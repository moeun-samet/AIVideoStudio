"""
PlayerController (plan 5.1, 5.2): the editor's side of libmpv.

- mpv reports `time-pos`, `pause`, `duration`, `eof-reached` and `estimated-vf-fps` on its
  own thread. The callbacks only store the values; a 33 ms timer on the GUI thread turns them
  into signals, so position updates arrive at about 30 Hz and never from another thread.
- `positionChanged(us)` fires while playing (and once when playback stops). While paused the
  editor's playhead is the truth: a seek does not echo back.
- Seeks: `absolute+keyframes` while scrubbing with one seek in flight (later targets replace
  the waiting one), `absolute+exact` otherwise. A seek is done when mpv sends
  `playback-restart`; the waiting target goes out right then (queued to the GUI thread), not
  at the next tick, so scrubbing runs as fast as mpv seeks.
- `set_source(url)` loads the preview EDL. While playing, a changed EDL waits for 250 ms
  without edits, then reloads at the current position.
- `set_muted` / `set_volume` carry the original audio's mute and gain (P2-7). The gain is
  linear, as export applies it; mpv's `volume` is cubic, so the cube root is sent.

The mpv object is passed in, so tests drive the controller with a fake (T-Q4).
"""
import locale
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal

US = 1_000_000
TICK_MS = 33
RELOAD_IDLE_MS = 250
OBSERVED = ("time-pos", "pause", "duration", "eof-reached", "estimated-vf-fps")


def create_mpv(vo: str = "libmpv", ao: Optional[str] = None):
    """A libmpv player for the preview. Raises LibmpvMissing when libmpv cannot be loaded."""
    from src.utils.libmpv import import_mpv
    mpv = import_mpv()
    locale.setlocale(locale.LC_NUMERIC, "C")     # libmpv refuses to start otherwise
    opts = dict(vo=vo, hwdec="auto-safe", keep_open="yes", hr_seek="yes", idle="yes",
                config=False, input_default_bindings=False, load_unsafe_playlists="yes")
    if ao:
        opts["ao"] = ao
    return mpv.MPV(**opts)


def _us(seconds) -> Optional[int]:
    try:
        return None if seconds is None else int(round(float(seconds) * US))
    except (TypeError, ValueError):
        return None


class PlayerController(QObject):
    positionChanged = Signal(int)       # µs, timeline time
    playingChanged = Signal(bool)
    _seekDone = Signal()                # emitted on mpv's thread, delivered queued

    def __init__(self, mpv, parent: Optional[QObject] = None, tick_ms: int = TICK_MS,
                 reload_idle_ms: int = RELOAD_IDLE_MS):
        super().__init__(parent)
        self.mpv = mpv
        self.url: Optional[str] = None
        self.duration_us = 0
        self.fps = 0.0
        # written by mpv's thread, read by the tick
        self._pos_us: Optional[int] = None
        self._paused = True
        self._eof = False
        # GUI-thread state
        self._playing = False
        self._last_pos: Optional[int] = None
        self._target_us = 0             # last seek target, the position while a seek runs
        self._inflight = 0              # seeks sent and not yet restarted
        self._pending: Optional[int] = None   # scrub target waiting for the seek in flight
        self._queued_url: Optional[str] = None
        self._closed = False
        self._muted = False             # mpv starts unmuted at volume 100
        self._volume = 100.0

        for name in OBSERVED:
            mpv.observe_property(name, self._observed)
        self._seekDone.connect(self._send_pending, Qt.ConnectionType.QueuedConnection)
        mpv.event_callback("playback-restart")(self._restarted)

        self._tick = QTimer(self)
        self._tick.setInterval(tick_ms)
        self._tick.timeout.connect(self.tick)
        self._tick.start()
        self._reload = QTimer(self)
        self._reload.setSingleShot(True)
        self._reload.setInterval(reload_idle_ms)
        self._reload.timeout.connect(self._load_queued)

    # mpv thread ---------------------------------------------------------------------------
    def _observed(self, name: str, value) -> None:
        if name == "time-pos":
            self._pos_us = _us(value)
        elif name == "pause":
            self._paused = bool(value)
        elif name == "eof-reached":
            self._eof = bool(value)
        elif name == "duration":
            self.duration_us = _us(value) or 0
        elif name == "estimated-vf-fps":
            self.fps = float(value or 0.0)

    def _restarted(self, _event=None) -> None:
        self._inflight = max(0, self._inflight - 1)
        self._seekDone.emit()

    # state --------------------------------------------------------------------------------
    @property
    def loaded(self) -> bool:
        return self.url is not None

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def seeking(self) -> bool:
        return self._inflight > 0 or self._pending is not None

    @property
    def position_us(self) -> int:
        if self.seeking or self._pos_us is None:
            return self._target_us
        return self._pos_us

    # GUI thread ---------------------------------------------------------------------------
    def tick(self) -> None:
        """Turn what mpv reported into signals (called by the timer, about 30 Hz)."""
        if self._closed:
            return
        self._send_pending()
        playing = self.loaded and not self._paused and not self._eof
        if playing and not self.seeking and self._pos_us is not None and self._pos_us != self._last_pos:
            self._last_pos = self._pos_us
            self.positionChanged.emit(self._pos_us)
        if playing != self._playing:
            self._playing = playing
            if not playing and self._pos_us is not None and not self.seeking:
                self._last_pos = self._pos_us
                self.positionChanged.emit(self._pos_us)     # where playback stopped
            self.playingChanged.emit(playing)

    def _send_pending(self) -> None:
        if self._pending is not None and self._inflight == 0 and not self._closed:
            target, self._pending = self._pending, None
            self._send_seek(target, exact=False)

    # original audio (P2-7) ---------------------------------------------------------------
    def set_muted(self, muted: bool) -> None:
        muted = bool(muted)
        if muted != self._muted:
            self._muted = muted
            self._set_prop("mute", muted)

    def set_volume(self, gain: float) -> None:
        """Linear gain 0..1 (the track's `gain`); mpv's volume 0..100 is cubic."""
        vol = round(100.0 * max(0.0, min(1.0, float(gain))) ** (1.0 / 3.0), 2)
        if vol != self._volume:
            self._volume = vol
            self._set_prop("volume", vol)

    def _set_prop(self, name: str, value) -> None:
        if self._closed:
            return
        try:
            setattr(self.mpv, name, value)
        except Exception:
            pass

    def set_source(self, url: Optional[str]) -> None:
        """Load the preview EDL (None: nothing to play). Unchanged lists are not reloaded."""
        if url == self.url:
            if self._reload.isActive():       # edited back to what is playing: nothing to do
                self._reload.stop()
                self._queued_url = url
            return
        self._queued_url = url
        if self._playing and url is not None and self.url is not None:
            self._reload.start()            # restarts: waits for edits to settle
        else:
            self._reload.stop()
            self._load_queued()

    def _load_queued(self) -> None:
        url = self._queued_url
        if url is None:
            if self.url is not None:
                self.mpv.command("stop")
            self.url = None
            self._pos_us = None
            self._pending = None
            self._inflight = 0
            self._target_us = 0
            return
        at = self.position_us
        self.url = url
        self._pending = None
        self._inflight = 0
        self._target_us = at
        self._eof = False
        self.mpv.loadfile(url, "replace", start=f"{at / US:.6f}", pause="no" if self._playing else "yes")

    def seek(self, us: int, exact: bool = True) -> None:
        if not self.loaded:
            return
        us = max(0, int(us))
        self._target_us = us
        self._eof = False
        if exact:
            self._pending = None
            self._send_seek(us, exact=True)
        elif self._inflight:
            self._pending = us               # one keyframe seek in flight; keep the latest
        else:
            self._send_seek(us, exact=False)

    def _send_seek(self, us: int, exact: bool) -> None:
        self._inflight += 1
        try:
            self.mpv.command("seek", f"{us / US:.6f}", "absolute+exact" if exact else "absolute+keyframes")
        except Exception:
            self._inflight = max(0, self._inflight - 1)     # nothing loaded yet: mpv refuses

    def play(self) -> None:
        if not self.loaded:
            return
        if self._eof or (self.duration_us and self.position_us >= self.duration_us - US // 100):
            self.seek(0)                     # at the end: play from the start
        self._paused = False
        self.mpv.pause = False

    def pause(self) -> None:
        if self.loaded:
            self._paused = True
            self.mpv.pause = True

    def play_pause(self) -> None:
        if self._playing or (self.loaded and not self._paused and not self._eof):
            self.pause()
        else:
            self.play()

    def shutdown(self, before_terminate: Callable[[], None] = lambda: None) -> None:
        """Stop the timers and end mpv. The render context must be freed first
        (before_terminate), or mpv's VO waits for it."""
        if self._closed:
            return
        self._closed = True
        self._tick.stop()
        self._reload.stop()
        before_terminate()
        try:
            self.mpv.terminate()
        except Exception:
            pass
