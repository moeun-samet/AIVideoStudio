"""TTS job queue: lanes, priority, dedupe, cancel, retry, event order (T-J1..T-J5)."""
import threading
from pathlib import Path

import pytest

from src.core import takes
from src.core.takes import TakeSpec
from src.core.timeline import Take
from src.services import tts_jobs as tj
from src.services.tts_engine import TakeRequest, TakeResult


def req(text, engine="edge"):
    voice = "custom" if engine == "voxcpm" else "piseth"
    return TakeRequest(TakeSpec(engine, voice, text))


def h(text, engine="edge"):
    return takes.spec_hash(req(text, engine).spec)


class FakeRender:
    """Blocks every render until `gate` is set; records order and concurrency per lane."""

    def __init__(self, gate=True, fail_times=0, progress=()):
        self.gate = threading.Event()
        if gate:
            self.gate.set()
        self.lock = threading.Lock()
        self.started, self.calls = [], 0
        self.running = {"edge": 0, "voxcpm": 0}
        self.peak = {"edge": 0, "voxcpm": 0}
        self.fail_times = fail_times
        self.progress = progress
        self.stops = []

    def __call__(self, request, project_dir, progress_cb, cancelled):
        lane = request.spec.engine
        with self.lock:
            self.calls += 1
            self.started.append(request.spec.text)
            self.running[lane] += 1
            self.peak[lane] = max(self.peak[lane], self.running[lane])
            fail = self.fail_times > 0
            self.fail_times -= 1 if fail else 0
        try:
            self.gate.wait(10)
            for m in self.progress:
                progress_cb(m)
            self.stops.append(cancelled())
            if fail:
                raise RuntimeError("edge timeout")
            hh = takes.spec_hash(request.spec)
            return TakeResult(hh, Path(project_dir) / f"{hh}.wav", Take(file=f"audio/{hh}.wav", duration_us=1), False)
        finally:
            with self.lock:
                self.running[lane] -= 1


@pytest.fixture
def make_queue():
    made = []

    def make(render, **kw):
        events = []
        q = tj.TtsJobQueue(render, on_event=events.append, sleep=kw.pop("sleep", lambda s: None), **kw)
        made.append(q)
        return q, events

    yield make
    for q in made:
        q.shutdown(wait=True, timeout=5)


def wait_started(render, n):
    for _ in range(1000):
        with render.lock:
            if len(render.started) >= n:
                return
        threading.Event().wait(0.005)
    raise AssertionError(f"only {len(render.started)} started")


# ---------------------------------------------------------------- T-J1 lanes
def test_edge_runs_three_at_once_and_voxcpm_one(make_queue, tmp_path):
    render = FakeRender(gate=False)
    q, _ = make_queue(render)
    for i in range(7):
        q.submit(req(f"e{i}"), tmp_path, f"s{i}")
    for i in range(3):
        q.submit(req(f"v{i}", "voxcpm"), tmp_path, f"c{i}")
    wait_started(render, 4)
    threading.Event().wait(0.05)
    assert render.running == {"edge": 3, "voxcpm": 1}
    assert q.pending() == {"queued": 6, "running": 4}
    render.gate.set()
    assert q.wait_idle()
    assert render.peak == {"edge": 3, "voxcpm": 1} and render.calls == 10


# ---------------------------------------------------------------- T-J2 priority
def test_priority_then_submission_order_and_bump(make_queue, tmp_path):
    render = FakeRender(gate=False)
    q, _ = make_queue(render, lanes={"edge": 1})
    q.submit(req("first"), tmp_path, "x")
    wait_started(render, 1)
    q.submit(req("A"), tmp_path, "a", tj.NORMAL)
    q.submit(req("B"), tmp_path, "b", tj.BACKGROUND)
    q.submit(req("C"), tmp_path, "c", tj.NOW)
    q.submit(req("D"), tmp_path, "d", tj.NORMAL)
    q.submit(req("E"), tmp_path, "e", tj.BACKGROUND)
    q.submit(req("E"), tmp_path, "e2", tj.NOW)        # the user asked for E now: it jumps ahead
    q.submit(req("A"), tmp_path, "a2", tj.BACKGROUND)  # a lower priority never demotes
    render.gate.set()
    assert q.wait_idle()
    assert render.started == ["first", "C", "E", "A", "D", "B"]


# ---------------------------------------------------------------- T-J3 dedupe
def test_same_take_is_rendered_once_for_every_owner(make_queue, tmp_path):
    render = FakeRender(gate=False)
    q, events = make_queue(render)
    h1 = q.submit(req("ដដែល"), tmp_path, "s_1")
    assert q.submit(req("ដដែល"), tmp_path, "s_7") == h1
    assert q.status(h1) in ("queued", "running")
    render.gate.set()
    assert q.wait_idle()
    assert render.calls == 1
    (done,) = [e for e in events if e.kind == "done"]
    assert done.owners == ("s_1", "s_7") and done.result.take_hash == h1
    # another project folder is another job; after a job ends the same key queues again
    q.submit(req("ដដែល"), tmp_path / "other", "s_1")
    q.submit(req("ដដែល"), tmp_path, "s_1")
    assert q.wait_idle() and render.calls == 3 and q.status(h1) is None


# ---------------------------------------------------------------- T-J4 cancel
def test_cancel_drops_queued_and_lets_running_finish(make_queue, tmp_path):
    render = FakeRender(gate=False)
    q, events = make_queue(render, lanes={"edge": 1})
    running = q.submit(req("run"), tmp_path, "s_1")
    wait_started(render, 1)
    shared = q.submit(req("shared"), tmp_path, "s_2")
    q.submit(req("shared"), tmp_path, "s_3")
    alone = q.submit(req("alone"), tmp_path, "s_4")
    q.submit(req("other"), tmp_path, "s_5")
    assert q.cancel(owner="s_2") == 0                 # s_3 still wants it
    assert q.cancel(owner="s_4") == 1                 # dropped at once
    assert q.cancel(owner="s_1") == 0                 # running: left to finish
    assert q.cancel(take_hash=shared) == 1            # every owner of a hash
    render.gate.set()
    assert q.wait_idle()
    assert render.started == ["run", "other"]
    assert tj.events_for(events, alone) == ["queued", "cancelled"]
    assert tj.events_for(events, running) == ["queued", "started", "done"]   # result kept


def test_cancel_all_and_shutdown(make_queue, tmp_path):
    render = FakeRender(gate=False)
    q, events = make_queue(render, lanes={"edge": 1})
    q.submit(req("run"), tmp_path, "a")
    wait_started(render, 1)
    q.submit(req("q1"), tmp_path, "b")
    q.submit(req("q2"), tmp_path, "c")
    assert q.cancel_all() == 2
    q.submit(req("q3"), tmp_path, "d")
    threading.Timer(0.05, render.gate.set).start()
    q.shutdown(wait=True, timeout=5)                   # q3 dropped; the running job finishes
    assert render.started == ["run"] and render.stops == [True]   # it was told to stop
    assert [e.kind for e in events if e.kind in ("cancelled", "done")].count("cancelled") == 3
    with pytest.raises(RuntimeError):
        q.submit(req("late"), tmp_path, "e")


# ---------------------------------------------------------------- T-J5 retry and event order
def test_retry_then_success_and_event_order(make_queue, tmp_path):
    delays = []
    render = FakeRender(fail_times=1, progress=("50%", "90%"))
    q, events = make_queue(render, sleep=delays.append)
    hh = q.submit(req("ក"), tmp_path, "s_1")
    assert q.wait_idle()
    assert tj.events_for(events, hh) == ["queued", "started", "progress", "progress", "retry",
                                         "progress", "progress", "done"]   # both attempts report
    retry = next(e for e in events if e.kind == "retry")
    assert retry.attempt == 1 and "edge timeout" in retry.error and delays == [0.25]
    assert [e.message for e in events if e.kind == "progress"] == ["50%", "90%"] * 2


def test_failure_after_retries(make_queue, tmp_path):
    delays = []
    render = FakeRender(fail_times=5)
    q, events = make_queue(render, sleep=delays.append)
    hh = q.submit(req("ខ", "voxcpm"), tmp_path, "s_1")
    assert q.wait_idle()
    assert tj.events_for(events, hh) == ["queued", "started", "retry", "failed"]
    failed = events[-1]
    assert failed.attempt == 1 and failed.error == "edge timeout" and delays == [0.8]
    assert render.calls == 2


def test_handlers_may_call_back_and_a_bad_handler_does_not_stop_delivery(tmp_path):
    render = FakeRender()
    seen = []
    holder = {}

    def handler(ev):
        seen.append((ev.kind, ev.take_hash))
        if ev.kind == "done" and ev.take_hash == h("one"):
            holder["q"].submit(req("two"), tmp_path, "s_2")     # re-entrant: no deadlock
        if ev.kind == "queued":
            raise ValueError("bad handler")

    q = tj.TtsJobQueue(render, on_event=handler)
    holder["q"] = q
    try:
        q.submit(req("one"), tmp_path, "s_1")
        for _ in range(200):
            if ("done", h("two")) in seen:
                break
            threading.Event().wait(0.01)
        assert q.wait_idle()
        assert ("done", h("one")) in seen and ("done", h("two")) in seen
    finally:
        q.shutdown()
