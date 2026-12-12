"""
The indexer's derived files as the editor draws them (P1-6): the thumbnail sprite as a QImage
and the audio peaks as an array. Loaded on first use and kept while the file is unchanged.
Files made from other bytes than the media's (source_sha differs) are not used.
"""
import os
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


class MediaAssets:
    def __init__(self, project_dir: Callable[[], object]):
        self._project_dir = project_dir
        self._cache: Dict[Tuple[str, str], Tuple[Tuple[str, int], object]] = {}

    def _file(self, media: Media, key: str) -> Optional[str]:
        d = media.derived or {}
        if not d.get(key) or d.get("source_sha") != media.fingerprint.head_tail_sha256 or \
                not media.fingerprint.head_tail_sha256:
            return None
        try:
            path = os.path.join(str(self._project_dir()), str(d[key]))
        except Exception:
            return None
        return path if os.path.isfile(path) else None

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
