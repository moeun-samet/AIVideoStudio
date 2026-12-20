"""
Live subtitles in the preview (plan 5.3, P4-1).

`subtitle_renderer.preview_lines` builds the ASS the export would burn in (same style,
canvas `PlayRes`, linked spans from the layout, `WrapStyle: 2`), in timeline time, which is
mpv's time on the preview EDL. `SubtitlePreview` writes it to `<project>/preview/subtitles.ass`
150 ms after the last change and emits `ready(path)`; the player adds the file once and
reloads it after that (`PlayerController.set_subtitles`). Rendering takes a few milliseconds,
so a style change is on screen well inside the 300 ms budget (B3). Unchanged documents are
not rewritten. `ready(None)`: nothing to show (burn-in off, track hidden, no text).
"""
import hashlib
import os
import tempfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from src.core.logger import app_logger
from src.core.timeline import Project
from src.services import subtitle_renderer

DELAY_MS = 150
FILE_NAME = "subtitles.ass"


def write_atomic(path: Path, text: str) -> None:
    """mpv may reload while the file is written: write next to it and rename over it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".subtitles-", suffix=".ass", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class SubtitlePreview(QObject):
    ready = Signal(object)            # str path, or None

    def __init__(self, delay_ms: int = DELAY_MS, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self.flush)
        self._wanted: Optional[tuple] = None      # (project, project_dir)
        self._key: Optional[str] = None
        self.path: Optional[str] = None
        self.writes = 0
        self._closed = False

    def schedule(self, p: Project, project_dir) -> None:
        if self._closed:
            return
        self._wanted = (p, project_dir)
        self._timer.start()

    def flush(self) -> None:
        """Write now (the timer does this 150 ms after the last change)."""
        self._timer.stop()
        if self._closed or self._wanted is None:
            return
        p, project_dir = self._wanted
        self._wanted = None
        try:
            lines = subtitle_renderer.preview_lines(p)
        except Exception as err:  # noqa: BLE001 - a bad style must not break editing
            app_logger.warning(f"Preview subtitles skipped: {err}")
            lines = []
        if not lines:
            if self._key is not None:
                self._key = None
                self.path = None
                self.ready.emit(None)
            return
        text = "\n".join(lines)
        root = Path(project_dir) if project_dir else Path(tempfile.gettempdir()) / "aivs_preview"
        path = root / "preview" / FILE_NAME if project_dir else root / FILE_NAME
        key = hashlib.sha1(f"{path}\n{text}".encode("utf-8")).hexdigest()
        if key == self._key:
            return
        try:
            write_atomic(path, text)
        except OSError as err:
            app_logger.warning(f"Preview subtitles not written: {err}")
            return
        self._key = key
        self.path = str(path)
        self.writes += 1
        self.ready.emit(self.path)

    def close(self) -> None:
        self._closed = True
        self._timer.stop()
