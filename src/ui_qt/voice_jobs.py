"""
The editor's voice jobs (plan 2.2, P3-1): `TtsJobQueue` behind Qt signals.

A segment's voice is queued with `submit(project, project_dir, segment_id)`: its spec gives
the take hash, the queue renders it in the engine's lane (Edge 3, VoxCPM 1) and de-duplicates
segments that share a take. Queue events arrive on the queue's dispatcher thread; they are
handed to the GUI thread through a queued signal before anything else happens, so the
editor only ever sees `takeReady`, `jobFailed` and `changed` on the GUI thread.

`progress()` gives the generating segments {segment id: 0..1} for the timeline and the
Script panel; `counts()` the queued, running and finished jobs of the current batch for the
progress card ("ផលិតសំឡេង 4/14").
"""
from pathlib import Path
from typing import Callable, Dict, Optional, Set

from PySide6.QtCore import QObject, Qt, Signal

from src.core import takes
from src.core.timeline import Project, TimelineError
from src.services.tts_jobs import BACKGROUND, NORMAL, NOW, JobEvent, TtsJobQueue  # noqa: F401
from src.services.tts_engine import TakeRequest

QUEUED_PROGRESS = 0.0
STARTED_PROGRESS = 0.15         # a job that has started but sent no progress yet
ENGINES = ("edge", "voxcpm")


def request_for(project: Project, segment_id: str) -> Optional[TakeRequest]:
    """The take request of a segment, or None when its voice cannot be made here (no text,
    or a voice the queue has no engine for)."""
    seg = project.segment_by_id(segment_id)
    if not (seg.text or "").strip():
        return None
    spec = takes.segment_spec(project, seg)
    if spec.engine not in ENGINES:
        return None
    voice = seg.voice or project.settings.get("default_voice") or {}
    ref = voice.get("ref_path") if spec.engine == "voxcpm" else None
    if spec.engine == "voxcpm" and not ref:
        return None
    return TakeRequest(spec, ref_path=ref)


class VoiceJobs(QObject):
    takeReady = Signal(str, object)        # take hash, Take
    jobFailed = Signal(str, object, str)   # take hash, segment ids, error
    changed = Signal()                     # progress or counts moved
    _event = Signal(object)                # JobEvent, from the dispatcher thread

    def __init__(self, render: Optional[Callable] = None, parent: Optional[QObject] = None,
                 queue: Optional[TtsJobQueue] = None):
        super().__init__(parent)
        if queue is None:
            if render is None:
                from src.services.tts_engine import TtsEngine
                render = TtsEngine().render
            queue = TtsJobQueue(render, on_event=self._event.emit)
        self.queue = queue
        self._owners: Dict[str, Set[str]] = {}     # take hash -> segment ids (live jobs)
        self._progress: Dict[str, float] = {}      # take hash -> 0..1 (live jobs)
        self._dropped: Set[str] = set()            # cancelled by the user, events still due
        self.batch_total = 0
        self.batch_done = 0
        self._closed = False
        self._event.connect(self._handle, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------------ requests
    def submit(self, project: Project, project_dir, segment_id: str, priority: int = NORMAL) -> Optional[str]:
        """Queue a segment's voice; returns its take hash, or None when nothing is queued
        (the take is already there, or the voice cannot be made here)."""
        if self._closed:
            return None
        try:
            req = request_for(project, segment_id)
        except TimelineError:
            return None
        if req is None:
            return None
        h = takes.spec_hash(req.spec)
        if h in project.takes and (project_dir is None or (Path(project_dir) / takes.take_rel_path(h)).is_file()):
            return None
        self._dropped.discard(h)                   # wanted again: its events count
        new_job = h not in self._owners
        self._owners.setdefault(h, set()).add(segment_id)
        self._progress.setdefault(h, QUEUED_PROGRESS)
        if new_job:
            self.batch_total += 1
        self.queue.submit(req, project_dir, owner=segment_id, priority=priority)
        self.changed.emit()
        return h

    def cancel_all(self) -> int:
        """Stop what has not started; running takes finish (they are valid audio)."""
        n = self.queue.cancel_all()
        return n

    def cancel_segments(self, segment_ids) -> int:
        """The user cancelled these segments' voices (the toast's "បោះបង់", P3-3): they stop
        generating at once. A job nobody else wants is dropped, or told to stop when it is
        running; if it still finishes, its file stays cached but is not attached."""
        wanted = set(segment_ids)
        n = 0
        for h, owners in list(self._owners.items()):
            mine = owners & wanted
            if not mine:
                continue
            for sid in mine:
                owners.discard(sid)
                self.queue.cancel(owner=sid, take_hash=h, stop_running=True)
            if not owners:
                self._owners.pop(h, None)
                self._progress.pop(h, None)
                self._dropped.add(h)
                self.batch_total = max(self.batch_done, self.batch_total - 1)
            n += 1
        if n:
            self.changed.emit()
        return n

    def segment_progress(self, segment_id: str) -> Optional[float]:
        for h, owners in self._owners.items():
            if segment_id in owners:
                return self._progress.get(h, QUEUED_PROGRESS)
        return None

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.queue.cancel_all()
            self.queue.shutdown(wait=False)
        except Exception:
            pass

    # ------------------------------------------------------------------ state
    @property
    def busy(self) -> bool:
        return bool(self._owners)

    def progress(self) -> Dict[str, float]:
        """{segment id: 0..1} of the segments whose voice is queued or being made."""
        out: Dict[str, float] = {}
        for h, owners in self._owners.items():
            for sid in owners:
                out[sid] = max(out.get(sid, 0.0), self._progress.get(h, 0.0))
        return out

    def running_segments(self) -> Set[str]:
        return {sid for h, owners in self._owners.items() if self._progress.get(h, 0.0) > 0
                for sid in owners}

    def counts(self):
        """(finished, total) of the jobs since the batch started."""
        return self.batch_done, self.batch_total

    def reset_batch(self) -> None:
        """A new batch (a new script): counts start again from the jobs still live."""
        self.batch_total = len(self._owners)
        self.batch_done = 0
        self.changed.emit()

    # ------------------------------------------------------------------ queue events
    def _handle(self, ev: JobEvent) -> None:
        if self._closed:
            return
        h = ev.take_hash
        if h in self._dropped and h not in self._owners:
            if ev.kind in ("done", "failed", "cancelled"):
                self._dropped.discard(h)
            return
        if ev.kind == "started":
            self._progress[h] = max(self._progress.get(h, 0.0), STARTED_PROGRESS)
        elif ev.kind == "progress":
            self._progress[h] = min(0.95, self._progress.get(h, STARTED_PROGRESS) + 0.2)
        elif ev.kind in ("done", "failed", "cancelled"):
            owners = sorted(self._owners.pop(h, set()) | set(ev.owners))
            self._progress.pop(h, None)
            if ev.kind == "cancelled":
                self.batch_total = max(self.batch_done, self.batch_total - 1)
            else:
                self.batch_done += 1
            if ev.kind == "done" and ev.result is not None:
                self.takeReady.emit(h, ev.result.take)
            elif ev.kind == "failed":
                self.jobFailed.emit(h, owners, ev.error)
        self.changed.emit()
