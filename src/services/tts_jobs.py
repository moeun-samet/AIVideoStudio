"""TTS job queue: lanes, priority, de-duplication, cancel, retry and events (plan 2.2).

- **Lanes.** Edge has 3 workers (the Edge socket semaphore, F9); VoxCPM has 1 (the daemon
  lock). A job runs in the lane of its spec's engine.
- **Priority.** Lower runs first (`NOW` for the line the user asked for, `NORMAL` for
  "generate all", `BACKGROUND` for prefetch); equal priorities run in submission order.
- **De-duplication.** A job is keyed by (project folder, take hash). Submitting a key that is
  queued or running adds an owner (for example a second segment with the same text) instead
  of a second job, and raises the priority if the new one is higher.
- **Cancel.** A queued job loses the owners cancelled; with none left it is dropped at once.
  A running job is allowed to finish and its take is kept: it is valid audio for its hash.
- **Retry.** A failed render is retried (once by default, after 0.25 s on Edge and 0.8 s on
  VoxCPM, as v1 did) before the job fails.
- **Events.** Per job: `queued`, `started`, any `progress`/`retry`, then exactly one of
  `done`, `failed` or `cancelled` (`cancelled` only before `started`). Events are delivered
  in order on one dispatcher thread, never under the queue lock, so a handler may call back
  into the queue. The Qt bridge turns them into queued signals.

No Tk or Qt here.
"""
from __future__ import annotations

import heapq
import itertools
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from src.core import takes
from src.services.tts_engine import TakeCancelled, TakeRequest, TakeResult

NOW, NORMAL, BACKGROUND = 0, 10, 20
DEFAULT_LANES = {"edge": 3, "voxcpm": 1}
DEFAULT_RETRIES = {"edge": 1, "voxcpm": 1}
DEFAULT_RETRY_DELAY_S = {"edge": 0.25, "voxcpm": 0.8}

Render = Callable[..., TakeResult]
Key = Tuple[str, str]   # (project folder, take hash)


@dataclass(frozen=True)
class JobEvent:
    kind: str                       # queued | started | progress | retry | done | failed | cancelled
    take_hash: str
    project_dir: str
    owners: Tuple[str, ...] = ()
    result: Optional[TakeResult] = None
    error: str = ""
    attempt: int = 0
    message: str = ""


@dataclass
class _Job:
    key: Key
    request: TakeRequest
    lane: str
    priority: int
    seq: int
    owners: Set[str] = field(default_factory=set)
    state: str = "queued"           # queued | running | finished
    stop: bool = False


class TtsJobQueue:
    def __init__(self, render: Render, on_event: Optional[Callable[[JobEvent], None]] = None,
                 lanes: Optional[Dict[str, int]] = None, retries: Optional[Dict[str, int]] = None,
                 retry_delay_s: Optional[Dict[str, float]] = None,
                 sleep: Callable[[float], None] = time.sleep):
        self._render = render
        self._on_event = on_event
        self._lanes = dict(lanes or DEFAULT_LANES)
        self._retries = dict(DEFAULT_RETRIES, **(retries or {}))
        self._delay = dict(DEFAULT_RETRY_DELAY_S, **(retry_delay_s or {}))
        self._sleep = sleep
        self._lock = threading.Condition()
        self._heaps: Dict[str, List[Tuple[int, int, _Job]]] = {lane: [] for lane in self._lanes}
        self._jobs: Dict[Key, _Job] = {}
        self._seq = itertools.count()
        self._closed = False
        self._events: "queue.Queue[Optional[JobEvent]]" = queue.Queue()
        self._dispatcher = threading.Thread(target=self._dispatch, name="tts-events", daemon=True)
        self._dispatcher.start()
        self._workers: List[threading.Thread] = []
        for lane, n in self._lanes.items():
            for i in range(n):
                t = threading.Thread(target=self._work, args=(lane,), name=f"tts-{lane}-{i}", daemon=True)
                t.start()
                self._workers.append(t)

    # ---------------------------------------------------------------- submit / cancel
    def submit(self, request: TakeRequest, project_dir, owner: str, priority: int = NORMAL) -> str:
        """Queue the take for `request` on behalf of `owner`; returns its hash."""
        h = takes.spec_hash(request.spec)
        key = (str(Path(project_dir)), h)
        lane = request.spec.engine if request.spec.engine in self._lanes else next(iter(self._lanes))
        with self._lock:
            if self._closed:
                raise RuntimeError("the TTS queue is shut down")
            job = self._jobs.get(key)
            if job is not None:
                job.owners.add(owner)
                job.stop = False              # wanted again before a stop took effect
                if job.state == "queued" and priority < job.priority:
                    job.priority = priority
                    heapq.heappush(self._heaps[job.lane], (priority, job.seq, job))
                    self._lock.notify_all()
                return h
            job = _Job(key, request, lane, priority, next(self._seq), {owner})
            self._jobs[key] = job
            self._emit(job, "queued")
            heapq.heappush(self._heaps[lane], (priority, job.seq, job))
            self._lock.notify_all()
        return h

    def cancel(self, owner: Optional[str] = None, take_hash: Optional[str] = None,
               stop_running: bool = False) -> int:
        """Drop `owner` (from every job, or from `take_hash`'s), or every owner of `take_hash`.
        Queued jobs left without owners are cancelled; returns how many. A running job is
        left to finish (its audio is valid) unless `stop_running`: then it is told to stop
        and, if the render gives up, reported as cancelled."""
        n = 0
        with self._lock:
            for job in list(self._jobs.values()):
                if take_hash is not None and job.key[1] != take_hash:
                    continue
                if owner is not None:
                    if owner not in job.owners:
                        continue
                    job.owners.discard(owner)
                else:
                    job.owners.clear()
                if not job.owners and job.state == "queued":
                    n += self._drop(job)
                elif not job.owners and job.state == "running" and stop_running:
                    job.stop = True
                    n += 1
        return n

    def cancel_all(self) -> int:
        with self._lock:
            return sum(self._drop(j) for j in list(self._jobs.values()) if j.state == "queued")

    def _drop(self, job: _Job) -> int:          # caller holds the lock
        job.state = "finished"
        del self._jobs[job.key]
        self._emit(job, "cancelled")
        return 1

    # ---------------------------------------------------------------- state
    def status(self, take_hash: str, project_dir=None) -> Optional[str]:
        """'queued', 'running' or None."""
        with self._lock:
            for (d, h), job in self._jobs.items():
                if h == take_hash and (project_dir is None or d == str(Path(project_dir))):
                    return job.state
        return None

    def pending(self) -> Dict[str, int]:
        with self._lock:
            out = {"queued": 0, "running": 0}
            for job in self._jobs.values():
                out[job.state] += 1
            return out

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Block until no job is queued or running and every event has been delivered."""
        end = time.monotonic() + timeout
        with self._lock:
            while self._jobs:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._lock.wait(left)
        while self._events.unfinished_tasks:
            if time.monotonic() > end:
                return False
            time.sleep(0.005)
        return True

    def shutdown(self, wait: bool = True, timeout: float = 10.0) -> None:
        """Cancel queued jobs and stop the workers (a running render is left to finish)."""
        with self._lock:
            self._closed = True
            for job in list(self._jobs.values()):
                if job.state == "queued":
                    self._drop(job)
                else:
                    job.stop = True
            self._lock.notify_all()
        if wait:
            end = time.monotonic() + timeout
            for t in self._workers:
                t.join(max(0.0, end - time.monotonic()))
        self._events.put(None)
        if wait:
            self._dispatcher.join(max(0.0, end - time.monotonic()))

    # ---------------------------------------------------------------- workers
    def _next(self, lane: str) -> Optional[_Job]:
        heap = self._heaps[lane]
        with self._lock:
            while True:
                while heap:
                    _, _, job = heapq.heappop(heap)
                    if job.state == "queued":  # a bumped job leaves an older entry: skip it
                        job.state = "running"
                        self._emit(job, "started")
                        return job
                if self._closed:
                    return None
                self._lock.wait()

    def _work(self, lane: str) -> None:
        while True:
            job = self._next(lane)
            if job is None:
                return
            result, error, attempt = None, "", 0
            while True:
                try:
                    result = self._render(job.request, job.key[0],
                                          progress_cb=lambda m, j=job: self._progress(j, m),
                                          cancelled=lambda j=job: j.stop)
                    break
                except TakeCancelled as exc:
                    error = f"cancelled: {exc}"
                    break
                except Exception as exc:  # noqa: BLE001 - reported as a failed job
                    error = str(exc) or type(exc).__name__
                    if attempt >= self._retries.get(lane, 0) or job.stop:
                        break
                    attempt += 1
                    with self._lock:
                        self._emit(job, "retry", error=error, attempt=attempt)
                    self._sleep(self._delay.get(lane, 0.0))
            with self._lock:
                job.state = "finished"
                self._jobs.pop(job.key, None)
                if result is not None:
                    self._emit(job, "done", result=result, attempt=attempt)
                elif job.stop and error.startswith("cancelled:"):
                    self._emit(job, "cancelled", error=error, attempt=attempt)
                else:
                    self._emit(job, "failed", error=error, attempt=attempt)
                self._lock.notify_all()

    def _progress(self, job: _Job, message: str) -> None:
        with self._lock:
            self._emit(job, "progress", message=str(message))

    # ---------------------------------------------------------------- events
    def _emit(self, job: _Job, kind: str, **kw: Any) -> None:   # caller holds the lock
        self._events.put(JobEvent(kind, job.key[1], job.key[0], tuple(sorted(job.owners)), **kw))

    def _dispatch(self) -> None:
        while True:
            ev = self._events.get()
            try:
                if ev is None:
                    return
                if self._on_event is not None:
                    try:
                        self._on_event(ev)
                    except Exception as exc:  # noqa: BLE001 - a bad handler must not stop delivery
                        from src.core.logger import app_logger
                        app_logger.error(f"TTS event handler failed on {ev.kind}: {exc}")
            finally:
                self._events.task_done()


def events_for(events: Iterable[JobEvent], take_hash: str) -> List[str]:
    """The kinds of one job's events, in order (for tests and logs)."""
    return [e.kind for e in events if e.take_hash == take_hash]
