"""
Background indexing for the editor (plan 3.6, P1-6): after media is imported (and the
project is on disk), each video gets its peaks, thumbnail sprite and 720p proxy from
services.media_indexer, one file at a time on the thread pool. Progress goes to the Media
panel; the result is recorded as a system update (not an undo step) and saved.

A failure is shown on the media row, not in a dialog, and is not retried until the project
is opened again (or `retry`).
"""
import os
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from src.core.logger import app_logger
from src.services import media_indexer as mi
from src.ui_qt.bridge import call_async

AUTO_INDEX = True            # tests turn this off for windows that do not test indexing
CHANGED_TEXT = "ឯកសារបានផ្លាស់ប្តូរ ចាប់តាំងពីនាំចូល (file changed since import)"

INDEXING, FAILED = "indexing", "failed"


class _Relay(QObject):
    """Lives on the GUI thread; emitted from the worker, so the slot runs queued."""
    step = Signal(str, str, float)       # media id, step, fraction of the step


class IndexController(QObject):
    progressChanged = Signal(str)        # media id: queued, progressed, done or failed

    def __init__(self, doc, ffmpeg: Optional[str] = None, index_fn: Optional[Callable] = None,
                 run_async=call_async, enabled: bool = True, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.doc = doc
        self.ffmpeg = ffmpeg
        self.index_fn = index_fn or mi.index_media
        self.run_async = run_async
        self.enabled = enabled
        self.progress: Dict[str, float] = {}     # queued or running media: overall 0..1
        self.failed: Dict[str, str] = {}
        self.queue: List[str] = []
        self.running: Optional[str] = None
        self._cancel: Optional[mi.Cancel] = None
        self._relay = _Relay(self)
        self._relay.step.connect(self._on_step)
        doc.changed.connect(lambda _event: self.schedule())
        doc.saveStateChanged.connect(lambda state: state == "saved" and self.schedule())

    def project_dir(self):
        return self.doc.session.store.project_dir(self.doc.project.id)

    def state(self, media_id: str) -> Optional[Tuple[str, object]]:
        """(INDEXING, 0..1), (FAILED, message) or None."""
        if media_id in self.progress:
            return INDEXING, self.progress[media_id]
        if media_id in self.failed:
            return FAILED, self.failed[media_id]
        return None

    @property
    def busy(self) -> bool:
        return self.running is not None or bool(self.queue)

    # ------------------------------------------------------------------ queue
    def schedule(self) -> None:
        """Queue the media whose derived files are missing (only once the project is saved:
        the cache lives in its folder)."""
        if not self.enabled or not self.doc.persisted:
            return
        p = self.doc.project
        ids = {m.id for m in p.media}
        for mid in [q for q in self.queue if q not in ids]:     # removed (undo of an import)
            self.queue.remove(mid)
            self.progress.pop(mid, None)
            self.progressChanged.emit(mid)
        for mid in mi.needs_index(p, self.project_dir()):
            if mid in self.failed or mid == self.running or mid in self.queue:
                continue
            if not os.path.isfile(p.media_by_id(mid).path):
                continue
            self.queue.append(mid)
            self.progress[mid] = 0.0
            self.progressChanged.emit(mid)
        self._next()

    def retry(self, media_id: str) -> None:
        if self.failed.pop(media_id, None) is not None:
            self.progressChanged.emit(media_id)
            self.schedule()

    def cancel_all(self) -> None:
        """Window closing: stop the running FFmpeg and drop the queue."""
        self.enabled = False
        for mid in self.queue:
            self.progress.pop(mid, None)
        self.queue.clear()
        if self._cancel is not None:
            self._cancel.set()

    def _next(self) -> None:
        if self.running is not None or not self.queue or not self.enabled:
            return
        mid = self.queue.pop(0)
        self.running = mid
        snapshot, project_dir = self.doc.project, self.project_dir()
        cancel = self._cancel = mi.Cancel()
        index_fn, ffmpeg, relay = self.index_fn, self.ffmpeg, self._relay

        def work():
            return index_fn(snapshot, mid, project_dir, ffmpeg,
                            on_progress=lambda step, frac: relay.step.emit(mid, step, frac), cancel=cancel)

        self.run_async(work, lambda result: self._done(mid, result), lambda exc: self._failed(mid, exc))

    # ------------------------------------------------------------------ results (GUI thread)
    def _on_step(self, media_id: str, step: str, frac: float) -> None:
        if media_id != self.running:
            return
        value = mi.overall(step, frac)
        if value >= self.progress.get(media_id, 0.0) + 0.01 or value >= 1.0:
            self.progress[media_id] = value
            self.progressChanged.emit(media_id)

    def _finish(self, media_id: str) -> None:
        self.running = None
        self._cancel = None
        self.progress.pop(media_id, None)

    def _done(self, media_id: str, result: mi.IndexResult) -> None:
        self._finish(media_id)
        media = {m.id: m for m in self.doc.project.media}.get(media_id)
        if media is not None:
            if result.source_sha != media.fingerprint.head_tail_sha256:
                # indexing again would only find the same bytes: wait for a relink (P2-8)
                self.failed[media_id] = CHANGED_TEXT
            else:
                self.doc.apply_system(mi.apply_result, result)
        self.progressChanged.emit(media_id)
        self._next()

    def _failed(self, media_id: str, exc: Exception) -> None:
        self._finish(media_id)
        if not isinstance(exc, mi.Cancelled):
            app_logger.error(f"Indexing {media_id} failed: {exc}")
            self.failed[media_id] = str(exc) or type(exc).__name__
        self.progressChanged.emit(media_id)
        self._next()
