"""
Card pictures for the Library page: one frame per video, taken with FFmpeg on a small thread
pool and kept as JPEGs in the cache folder. The key holds the file's time and size, so a
video exported again gets a new picture.
"""
import hashlib
import os
from pathlib import Path
from typing import Callable, Dict, Optional, Set

from PySide6.QtCore import QObject, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

from src.ui_qt.bridge import call_async

WIDTH = 480
MAX_THREADS = 2


def thumb_name(path: str) -> Optional[str]:
    """Cache file name for a video, or None when the file is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return "home_" + hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()[:20] + ".jpg"


def make_thumb(path: str, folder: Path, extract: Optional[Callable] = None) -> Optional[QImage]:
    """The cached picture, made first when needed. Runs on the pool."""
    name = thumb_name(path)
    if name is None:
        return None
    if extract is None:
        from src.utils.ffmpeg_utils import extract_video_thumbnail as extract
    out = Path(folder) / name
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{out.stem}.{os.getpid()}.tmp.jpg")
        try:
            for offset in ("00:00:01", "00:00:00"):          # a clip shorter than a second
                if extract(path, str(tmp), offset, WIDTH):
                    os.replace(tmp, out)
                    break
        finally:
            tmp.unlink(missing_ok=True)
    img = QImage(str(out)) if out.is_file() else QImage()
    return None if img.isNull() else img


class ThumbLoader(QObject):
    ready = Signal(str, QPixmap)          # video path, picture

    def __init__(self, folder: Optional[Path] = None, run_async=None, extract=None,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        if folder is None:
            from src.core.paths import CACHE_DIR
            folder = CACHE_DIR / "thumbs"
        self.folder = Path(folder)
        self._extract = extract
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(MAX_THREADS)
        self._run = run_async or (lambda fn, done, err: call_async(fn, done, err, pool=self._pool))
        self._pixmaps: Dict[str, QPixmap] = {}       # by cache name
        self._asked: Set[str] = set()                # in progress or failed, by cache name
        self._closed = False

    def cached(self, path: str) -> Optional[QPixmap]:
        name = thumb_name(path) if path else None
        return self._pixmaps.get(name) if name else None

    def request(self, path: str) -> None:
        name = thumb_name(path) if path else None
        if name is None or name in self._asked or name in self._pixmaps or self._closed:
            return
        self._asked.add(name)
        folder, extract = self.folder, self._extract
        self._run(lambda: make_thumb(path, folder, extract),
                  lambda img: self._done(path, name, img), lambda _exc: None)

    def _done(self, path: str, name: str, img: Optional[QImage]) -> None:
        if img is None or self._closed:
            return
        self._asked.discard(name)
        pm = QPixmap.fromImage(img)
        self._pixmaps[name] = pm
        self.ready.emit(path, pm)

    def close(self) -> None:
        self._closed = True
        self._pool.clear()
        self._pool.waitForDone(3000)
