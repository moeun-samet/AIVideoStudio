"""Native QtMultimedia fallback preview player when libmpv is not bundled.

Uses QMediaPlayer + QVideoSink painted on a pure QWidget so translucent overlays (like the
AI scanning beam) composite cleanly over live video on Windows without native HWND z-order issues.
"""
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtWidgets import QWidget


@dataclass
class _EdlSeg:
    path: Optional[str]   # None = black gap filler
    src_in_us: int
    tl_start_us: int
    tl_end_us: int


def _parse_edl_segments(url: Optional[str]) -> List[_EdlSeg]:
    """Parse mpv inline `edl://` into timeline segments so cuts & deletes play accurately."""
    if not url:
        return []
    if os.path.isfile(url):
        return [_EdlSeg(url, 0, 0, 10**12)]
    if not url.startswith("edl://"):
        return []
    raw = url[len("edl://"):].encode("utf-8")
    out: List[_EdlSeg] = []
    i, tl_cursor = 0, 0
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
        path = raw[j + 1:j + 1 + n].decode("utf-8", errors="ignore")
        nxt = raw.find(b";%", j + 1 + n)
        rest = raw[j + 1 + n:(len(raw) if nxt < 0 else nxt)].decode("utf-8", errors="ignore")
        start_s, length_s = 0.0, 0.0
        for part in rest.strip(",").split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                try:
                    if k == "start":
                        start_s = float(v)
                    elif k == "length":
                        length_s = float(v)
                except ValueError:
                    pass
        dur_us = max(0, int(round(length_s * 1_000_000)))
        src_in_us = max(0, int(round(start_s * 1_000_000)))
        real_path = path if (path and not path.startswith("av://") and os.path.isfile(path)) else None
        if dur_us > 0:
            out.append(_EdlSeg(real_path, src_in_us, tl_cursor, tl_cursor + dur_us))
            tl_cursor += dur_us
        if nxt < 0:
            break
        i = nxt + 1
    return out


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
        self.hidden = False              # the video track is hidden: black picture, sound on
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._on_frame)

    def set_video_edits(self, edits: Dict[str, Any]) -> None:
        self._edits = dict(edits or {})
        self.update()

    def set_hidden(self, hidden: bool) -> None:
        if bool(hidden) != self.hidden:
            self.hidden = bool(hidden)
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
        if self._image is not None and not self._image.isNull() and not self.hidden:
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
    """QMediaPlayer wrapper matching PlayerController's public signals & methods,
    including live Mute/Volume and real EDL cut-skipping playback."""
    positionChanged = Signal(int)   # µs (timeline time)
    playingChanged = Signal(bool)

    def __init__(self, view: QtVideoView, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.view = view
        self.url: Optional[str] = None
        self._source_path: Optional[str] = None
        self._segments: List[_EdlSeg] = []
        self._seg_idx: int = 0
        self._playing = False
        self._target_us = 0
        self._jumping = False

        self._audio = QAudioOutput(self)
        self._audio.setVolume(1.0)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoSink(view.sink)

        self._player.positionChanged.connect(self._on_pos)
        self._player.playbackStateChanged.connect(self._on_state)

    @property
    def loaded(self) -> bool:
        return bool(self._segments) and self._source_path is not None

    @property
    def playing(self) -> bool:
        return self._playing

    def set_muted(self, muted: bool) -> None:
        try:
            self._audio.setMuted(bool(muted))
        except Exception:
            pass

    def set_volume(self, vol: float) -> None:
        try:
            self._audio.setVolume(max(0.0, min(1.0, float(vol))))
        except Exception:
            pass

    def set_source(self, url: Optional[str]) -> None:
        if url == self.url:
            return
        self.url = url
        self._segments = _parse_edl_segments(url)
        first_media = next((s for s in self._segments if s.path), None)
        path = first_media.path if first_media else None
        if not path:
            self._source_path = None
            self._player.stop()
            self._player.setSource(QUrl())
            self.view.clear()
            return
        if path != self._source_path:
            self._source_path = path
            self._player.setSource(QUrl.fromLocalFile(path))
            self._player.pause()
        self._seg_idx = 0
        # Keep playhead mapped to the new cut list
        self.seek(min(self._target_us, self._segments[-1].tl_end_us if self._segments else 0))

    def _seg_for_tl(self, us: int) -> int:
        for i, s in enumerate(self._segments):
            if s.tl_start_us <= us < s.tl_end_us:
                return i
        return max(0, len(self._segments) - 1)

    def _switch_file_if_needed(self, path: Optional[str]) -> None:
        if path and path != self._source_path:
            was_playing = self._playing
            self._source_path = path
            self._player.setSource(QUrl.fromLocalFile(path))
            if was_playing:
                self._player.play()

    def play_pause(self) -> None:
        if not self.loaded:
            return
        if self._playing:
            self._player.pause()
        else:
            total = self._segments[-1].tl_end_us if self._segments else 0
            if total > 0 and self._target_us >= total - 80_000:
                self.seek(0)
            self._player.play()

    def seek(self, us: int, exact: bool = True) -> None:
        if not self.loaded:
            return
        total = self._segments[-1].tl_end_us if self._segments else 0
        self._target_us = max(0, min(total, int(us))) if total > 0 else max(0, int(us))
        idx = self._seg_for_tl(self._target_us)
        self._seg_idx = idx
        seg = self._segments[idx]
        if seg.path is None:
            # In a black gap: skip visual to black
            self.view.clear()
            return
        self._switch_file_if_needed(seg.path)
        src_us = seg.src_in_us + (self._target_us - seg.tl_start_us)
        self._jumping = True
        try:
            self._player.setPosition(max(0, src_us // 1000))
        finally:
            self._jumping = False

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
        if not self._playing or self._jumping or not self._segments:
            return
        src_us = int(ms) * 1000
        seg = self._segments[min(self._seg_idx, len(self._segments) - 1)]
        seg_src_end = seg.src_in_us + (seg.tl_end_us - seg.tl_start_us)
        # If playback reached the end of this cut clip, jump seamlessly to the next clip!
        if src_us >= seg_src_end - 40_000:
            nxt = self._seg_idx + 1
            while nxt < len(self._segments) and self._segments[nxt].path is None:
                nxt += 1
            if nxt < len(self._segments):
                self._seg_idx = nxt
                nseg = self._segments[nxt]
                self._switch_file_if_needed(nseg.path)
                self._jumping = True
                try:
                    self._player.setPosition(nseg.src_in_us // 1000)
                finally:
                    self._jumping = False
                self._target_us = nseg.tl_start_us
                self.positionChanged.emit(nseg.tl_start_us)
                return
            self._player.pause()
            self._target_us = seg.tl_end_us
            self.positionChanged.emit(seg.tl_end_us)
            return
        tl_us = seg.tl_start_us + max(0, src_us - seg.src_in_us)
        self._target_us = tl_us
        self.positionChanged.emit(tl_us)

    def _on_state(self, state) -> None:
        now_playing = state == QMediaPlayer.PlaybackState.PlayingState
        if now_playing != self._playing:
            self._playing = now_playing
            self.playingChanged.emit(now_playing)
