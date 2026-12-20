"""
The indexer's derived files as the editor draws them (P1-6): the thumbnail sprite as a QImage
and the audio peaks as an array. Loaded on first use and kept while the file is unchanged.
Files made from other bytes than the media's (source_sha differs) are not used.

Voice takes (P2-1) get their peaks from the take's WAV in the project folder, read directly
(takes are PCM written by the TTS engine), at the same rate as the media peaks.
"""
import os
import wave
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

from src.core.timeline import Media
from src.services import media_indexer as mi


@dataclass
class Sprite:
    image: QImage
    interval_us: int
    cell_w: int
    cell_h: int
    cols: int
    count: int

    def index_at(self, src_us: int) -> int:
        return max(0, min(self.count - 1, int(src_us) // max(1, self.interval_us)))

    def cell(self, src_us: int) -> QRect:
        """The sprite cell showing the source frame at src_us."""
        i = self.index_at(src_us)
        return QRect((i % self.cols) * self.cell_w, (i // self.cols) * self.cell_h, self.cell_w, self.cell_h)


@dataclass
class Peaks:
    values: object         # numpy float16 array, 0..1
    per_sec: int


def wav_peaks(path, per_sec: int = mi.PEAKS_PER_SEC):
    """Absolute peak (0..1) per 1/per_sec of a 16-bit PCM WAV (channels mixed by maximum),
    as float16, or None when the file cannot be read."""
    import numpy as np
    try:
        with wave.open(str(path), "rb") as w:
            rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            if rate <= 0 or ch <= 0 or width != 2:
                return None
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    except (OSError, EOFError, wave.Error):
        return None
    if ch > 1:
        pcm = np.abs(pcm[: len(pcm) // ch * ch].reshape(-1, ch).astype(np.int32)).max(axis=1)
    else:
        pcm = np.abs(pcm.astype(np.int32))
    win = max(1, rate // per_sec)
    n = -(-len(pcm) // win)
    if n == 0:
        return np.zeros(0, dtype=np.float16)
    padded = np.zeros(n * win, dtype=np.int32)
    padded[: len(pcm)] = pcm
    return (padded.reshape(n, win).max(axis=1) / 32768.0).astype(np.float16)


class MediaAssets:
    def __init__(self, project_dir: Callable[[], object]):
        self._project_dir = project_dir
        self._cache: Dict[Tuple[str, str], Tuple[Tuple[str, int], object]] = {}

    def clear(self) -> None:
        """Forget everything loaded (after the cache folders were cleaned)."""
        self._cache.clear()

    def _file(self, media: Media, key: str) -> Optional[str]:
        try:
            return mi.derived_path(media, key, self._project_dir())
        except Exception:
            return None

    def _cached(self, media: Media, key: str, load):
        path = self._file(media, key)
        if path is None:
            return None
        stamp = (path, os.stat(path).st_mtime_ns)
        hit = self._cache.get((media.id, key))
        if hit is not None and hit[0] == stamp:
            return hit[1]
        value = load(path)
        self._cache[(media.id, key)] = (stamp, value)
        return value

    def sprite(self, media: Optional[Media]) -> Optional[Sprite]:
        if media is None:
            return None
        d = media.derived or {}

        def load(path):
            image = QImage(path)
            if image.isNull():
                return None
            interval = int(d.get("thumbs_interval_us") or mi.thumb_interval_us(media.duration_us))
            size = d.get("thumb_size") or mi.THUMB_SIZE
            count, cols, _rows = mi.sprite_grid(media.duration_us, interval)
            return Sprite(image, interval, int(size[0]), int(size[1]), int(d.get("thumbs_cols") or cols), count)

        return self._cached(media, "thumbs", load)

    def peaks(self, media: Optional[Media]) -> Optional[Peaks]:
        if media is None:
            return None

        def load(path):
            values = mi.load_peaks(path)
            if values is None or not len(values):
                return None
            return Peaks(values, int((media.derived or {}).get("peaks_per_sec") or mi.PEAKS_PER_SEC))

        return self._cached(media, "peaks", load)

    def take_peaks(self, take_hash: Optional[str], take) -> Optional[Peaks]:
        """Peaks of a voice take (`take`: the project's Take record). A take's file never
        changes under its hash, but a regenerated file is re-read when its mtime moves."""
        if not take_hash or take is None or not getattr(take, "file", ""):
            return None
        try:
            path = os.path.join(str(self._project_dir()), take.file)
            stamp = (path, os.stat(path).st_mtime_ns)
        except Exception:
            return None
        key = ("take", take_hash)
        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        values = wav_peaks(path)
        value = Peaks(values, mi.PEAKS_PER_SEC) if values is not None and len(values) else None
        self._cache[key] = (stamp, value)
        return value
