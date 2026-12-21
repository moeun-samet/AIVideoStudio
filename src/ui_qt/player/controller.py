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
- `wait_for_output()` holds the first load until `output_ready()`: mpv drops the video of a
  file loaded before the view's render context exists, and a saved project loads its source
  while the window is still being built.
- `set_muted` / `set_volume` carry the original audio's mute and gain (P2-7). The gain is
  linear, as export applies it; mpv's `volume` is cubic, so the cube root is sent.
- `set_subtitles(path)` shows the preview ASS (P4-1): `sub-add <file> select` once per
  loaded file, `sub-reload` after that. `configure_subtitles(fonts_dir)` gives libass the
  export's fonts and complex (HarfBuzz) shaping, so Khmer renders as the export burns it.

The mpv object is passed in, so tests drive the controller with a fake (T-Q4).
"""
import locale
import os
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
    _fileLoaded = Signal()              # likewise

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
        self._output_ready = True
        self._held = False              # `url` is waiting for the video output
        self._muted = False             # mpv starts unmuted at volume 100
        self._volume = 100.0
        # narration (P3-5): an external audio track mixed with the source by lavfi-complex
        self._file_ready = False
        self._narr_want: Optional[str] = None
        self._graph_for: Optional[Callable[[Optional[int], int], str]] = None
        self._narr_path: Optional[str] = None
        self._narr_id: Optional[int] = None
        self.graph = ""
        # subtitles (P4-1): the preview ASS as an external subtitle track
        self._sub_want: Optional[str] = None
        self._sub_path: Optional[str] = None
        self._sub_id: Optional[int] = None
        self.sub_reloads = 0
        self.vf = ""

        for name in OBSERVED:
            mpv.observe_property(name, self._observed)
        self._seekDone.connect(self._send_pending, Qt.ConnectionType.QueuedConnection)
        mpv.event_callback("playback-restart")(self._restarted)
        mpv.event_callback("file-loaded")(lambda _e=None: self._fileLoaded.emit())
        self._fileLoaded.connect(self._on_file_loaded, Qt.ConnectionType.QueuedConnection)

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

    # narration (P3-5) ---------------------------------------------------------------------
    def set_narration(self, path: Optional[str],
                      graph_for: Optional[Callable[[Optional[int], int], str]] = None) -> None:
        """Hear `path` (the narration master) with the source: it is added as an external
        audio track and `graph_for(source audio id or None, narration id)` gives the
        lavfi-complex that mixes them. A new path replaces the old track without touching
        playback, so the playhead does not move. None: the source alone again."""
        self._narr_want = path
        self._graph_for = graph_for
        self._apply_narration()

    @property
    def narration_track(self) -> Optional[int]:
        return self._narr_id

    def _on_file_loaded(self) -> None:
        self._file_ready = True
        self._narr_id = None                 # external tracks go with the old file
        self._narr_path = None
        self._sub_id = self._sub_path = None
        self.graph = ""
        self._apply_narration()
        self._apply_subtitles()

    # canvas (P4-3) ------------------------------------------------------------------------
    def set_video_filter(self, vf: str) -> None:
        """The export canvas transform (`preview_graph.canvas_vf`); "" for none."""
        vf = vf or ""
        if vf == self.vf or self._closed:
            return
        try:
            self.mpv.vf = vf
        except Exception:
            return
        self.vf = vf

    # subtitles (P4-1) ---------------------------------------------------------------------
    def configure_subtitles(self, fonts_dir: Optional[str] = None) -> None:
        """libass as the export runs it: complex shaping, the export's fonts, the file's
        own styles (no mpv overrides)."""
        opts = {"sub-ass-shaper": "complex", "embeddedfonts": "yes", "sub-ass-override": "no"}
        if fonts_dir:
            opts["sub-fonts-dir"] = fonts_dir
        for name, value in opts.items():
            try:
                self.mpv[name] = value
            except Exception:
                pass

    def set_subtitles(self, path: Optional[str]) -> None:
        """Show `path` (the preview ASS, rewritten in place): added once, reloaded after.
        None: no subtitles."""
        self._sub_want = path
        self._apply_subtitles(reload=True)

    @property
    def subtitle_track(self) -> Optional[int]:
        return self._sub_id

    def _sub_external_id(self, path: str) -> Optional[int]:
        name = os.path.basename(path)
        ids = [int(t["id"]) for t in self._tracks()
               if t.get("type") == "sub" and t.get("external")
               and os.path.basename(str(t.get("external-filename") or "")) == name]
        return max(ids) if ids else None

    def _apply_subtitles(self, reload: bool = False) -> None:
        if self._closed or not self.loaded or not self._file_ready:
            return
        want = self._sub_want
        if want is None:
            if self._sub_id is not None:
                self._command("sub-remove", str(self._sub_id))
            self._sub_id = self._sub_path = None
            return
        if want != self._sub_path or self._sub_id is None:
            old = self._sub_id
            if not self._command("sub-add", want, "select", "subtitles"):
                return
            self._sub_id, self._sub_path = self._sub_external_id(want), want
            if old is not None and old != self._sub_id:
                self._command("sub-remove", str(old))
        elif reload:
            if self._command("sub-reload", str(self._sub_id)):
                self.sub_reloads += 1

    def _command(self, *args) -> bool:
        try:
            self.mpv.command(*args)
            return True
        except Exception:
            return False

    def _tracks(self):
        try:
            return list(self.mpv.track_list or [])
        except Exception:
            return []

    def _source_audio(self) -> Optional[int]:
        for t in self._tracks():
            if t.get("type") == "audio" and not t.get("external"):
                return int(t["id"])
        return None

    def _external_id(self, path: str) -> Optional[int]:
        name = os.path.basename(path)
        ids = [int(t["id"]) for t in self._tracks()
               if t.get("type") == "audio" and t.get("external")
               and os.path.basename(str(t.get("external-filename") or "")) == name]
        return max(ids) if ids else None

    def _set_graph(self, graph: str) -> bool:
        try:
            setattr(self.mpv, "lavfi_complex", graph)
            if not graph:
                setattr(self.mpv, "aid", "auto")
        except Exception:
            return False
        self.graph = graph
        return True

    def _apply_narration(self) -> None:
        if self._closed or not self.loaded or not self._file_ready:
            return
        want = self._narr_want
        if want is None or self._graph_for is None:
            if self.graph:
                self._set_graph("")
            if self._narr_id is not None:
                self._command("audio-remove", str(self._narr_id))
            self._narr_id = self._narr_path = None
            return
        old = None
        if want != self._narr_path or self._narr_id is None:
            if not self._command("audio-add", want, "auto", "narration"):
                return
            new = self._external_id(want)
            if new is None:
                return
            old, self._narr_id, self._narr_path = self._narr_id, new, want
        graph = self._graph_for(self._source_audio(), self._narr_id)
        if graph != self.graph and not self._set_graph(graph):
            self._set_graph(self._graph_for(None, self._narr_id))    # a source without sound
        if old is not None and old != self._narr_id:
            self._command("audio-remove", str(old))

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
                if self.graph:
                    self._set_graph("")
                self.mpv.command("stop")
            self._file_ready = self._held = False
            self._narr_id = self._narr_path = None
            self._sub_id = self._sub_path = None
            self.url = None
            self._pos_us = None
            self._pending = None
            self._inflight = 0
            self._target_us = 0
            return
        at = self.position_us
        if self.graph:                       # the next file has its own track ids
            self._set_graph("")
        self._file_ready = False
        self.url = url
        self._pending = None
        self._inflight = 0
        self._target_us = at
        self._eof = False
        if self._output_ready:
            self._load_file()
        else:
            self._held = True

    def _load_file(self) -> None:
        self._held = False
        self.mpv.loadfile(self.url, "replace", start=f"{self._target_us / US:.6f}",
                          pause="no" if self._playing else "yes")

    def wait_for_output(self) -> None:
        self._output_ready = False

    def output_ready(self) -> None:
        """The view can draw (or never will, and the sound plays alone): load what waits."""
        self._output_ready = True
        if self._held and self.url is not None and not self._closed:
            self._load_file()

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
