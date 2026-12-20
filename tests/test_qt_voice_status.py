"""P3-3 (design editor-05): the segment status flow on a fake job queue. An edit turns the
segment stale at once; Regenerate / R / Generate all queue voices whose progress shows in
the pill, the inspector's progress button, the clip and the toolbar; the toast's "បោះបង់"
cancels only those segments. T-Q13 and the T-J cancel case."""
import threading

import pytest

pytest.importorskip("PySide6")

from src.core import segment_status as ss  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import tts_jobs as tj  # noqa: E402
from src.services.tts_engine import TakeCancelled  # noqa: E402
from src.ui_qt.inspector import segment as seg_insp  # noqa: E402
from src.ui_qt.voice_jobs import VoiceJobs  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_progressive_generation import fake_take  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401


class GatedRender:
    """A fake engine that reports progress, then waits for the gate (or a stop)."""

    def __init__(self):
        self.gate = threading.Event()
        self.started = []

    def __call__(self, request, project_dir, progress_cb=None, cancelled=None):
        self.started.append(request.spec.text)
        if progress_cb:
            progress_cb("50%")
        while not self.gate.wait(0.02):
            if cancelled and cancelled():
                raise TakeCancelled("stopped")
        return fake_take(request, project_dir, progress_cb=None, cancelled=cancelled)


@pytest.fixture
def setup(qapp, qtbot, store):  # noqa: F811
    render = GatedRender()
    jobs = VoiceJobs(render=render)
    w = make_window(qapp, qtbot, store, F.design_project(draft=8), voice_jobs=jobs)
    yield w, render
    render.gate.set()


def status(w, sid):
    return ss.base_status(w.doc.project, sid)


def edit(w, sid, text):
    w.doc.do(T.update_segment_text, sid, text, label="edit")


# ------------------------------------------------------------------ pure status
def test_needs_voice_lists_draft_stale_and_failed_segments():
    p = F.design_project(draft=8)
    assert ss.needs_voice(p) == ["s_5", "s_8"]
    p = T.set_segment_error(p, ["s_1"], "edge offline")
    p = T.update_segment_text(p, "s_2", "")                      # no text: nothing to make
    assert ss.needs_voice(p) == ["s_1", "s_5", "s_8"]


# ------------------------------------------------------------------ edit -> stale at once
def test_an_edit_is_stale_at_once_with_the_hint_and_the_count(setup):
    w, _ = setup
    tb = w.timeline.toolbar
    assert tb.status.full_text == "2 ឃ្លាត្រូវការសំឡេង"
    assert not tb.generate_all.isHidden()
    w.timeline.lanes.select_clip("voice", "v_3")
    insp = w.segment_inspector
    assert insp.stale_hint.isHidden()
    insp.text_edit.setPlainText(F.TEXTS[2] + " ពណ៌ខៀវ")
    assert status(w, "s_3") == ss.STALE
    assert not insp.stale_hint.isHidden() and insp.stale_text.text() == seg_insp.STALE_HINT
    assert insp.pill.text() == "ត្រូវផលិតឡើងវិញ (Stale)"
    assert insp.audio_tile.value.text() == "—"
    assert w.script_panel.rows[2].status == ss.STALE
    assert tb.status.full_text == "3 ឃ្លាត្រូវការសំឡេង"


# ------------------------------------------------------------------ regenerate flow
def test_regenerate_shows_progress_everywhere_then_ready(setup, qtbot):
    w, render = setup
    edit(w, "s_3", F.TEXTS[2] + " ពណ៌ខៀវ")
    w.timeline.lanes.select_clip("voice", "v_3")
    insp = w.segment_inspector
    insp.regenerate.click()
    toast = w.toasts.current
    assert toast is not None and "#3" in toast.text and toast.action.text() == "បោះបង់"
    qtbot.waitUntil(lambda: insp.regenerate.progress is not None and insp.regenerate.progress > 0.15, timeout=3000)
    assert insp.pill.text().startswith("កំពុងផលិត ") and insp.pill.text().endswith("%")
    assert insp.regenerate.text().startswith("កំពុងផលិតឡើងវិញ… ")
    assert insp.regenerate.toolTip() == seg_insp.CANCEL_TIP
    assert "s_3" in w.timeline.lanes.voice_progress
    assert w.script_panel.rows[2].status == "generating"
    assert w.timeline.toolbar.status.full_text == "កំពុងផលិត #3 ឡើងវិញ · 2 ឃ្លាត្រូវការសំឡេង"
    render.gate.set()
    qtbot.waitUntil(lambda: status(w, "s_3") == ss.READY, timeout=5000)
    qtbot.waitUntil(lambda: not w.voice_jobs.busy, timeout=2000)
    assert insp.regenerate.progress is None and insp.regenerate.text() == seg_insp.REGENERATE_TEXT
    assert insp.stale_hint.isHidden()
    assert w.timeline.toolbar.status.full_text == "2 ឃ្លាត្រូវការសំឡេង"
    assert w.doc.stack.undo_label == "edit"                 # the take is not an undo step


def test_toast_cancel_stops_only_that_segment(setup, qtbot):
    w, render = setup
    edit(w, "s_3", F.TEXTS[2] + " ពណ៌ខៀវ")
    w._queue_voices(["s_5"], now=False)
    w.timeline.lanes.select_clip("voice", "v_3")
    w.segment_inspector.regenerate.click()
    qtbot.waitUntil(lambda: len(render.started) >= 1, timeout=3000)
    w.toasts.current.action.click()
    assert "s_3" not in w.voice_jobs.progress()
    assert "s_5" in w.voice_jobs.progress()                   # other segments go on
    assert w.segment_inspector.regenerate.progress is None
    render.gate.set()
    qtbot.waitUntil(lambda: not w.voice_jobs.busy, timeout=5000)
    qtbot.wait(100)
    assert status(w, "s_3") == ss.STALE                       # never attached
    assert status(w, "s_5") == ss.READY


def test_clicking_the_progress_button_cancels(setup, qtbot):
    w, render = setup
    w.timeline.lanes.select_clip("voice", "v_8")
    insp = w.segment_inspector
    assert insp.regenerate.text() == seg_insp.GENERATE_TEXT
    insp.regenerate.click()
    qtbot.waitUntil(lambda: insp.status == "generating", timeout=3000)
    insp.regenerate.click()
    assert not w.voice_jobs.busy
    assert insp.status == ss.DRAFT
    render.gate.set()
    qtbot.wait(150)
    assert status(w, "s_8") == ss.DRAFT


def test_r_regenerates_the_selected_segments(setup, qtbot):
    w, render = setup
    edit(w, "s_1", F.TEXTS[0] + " ថ្មី")
    w.timeline.lanes.set_selection([("voice", "v_1"), ("voice", "v_5")])
    assert w.shortcuts.trigger("regenerate", "R")
    assert set(w.voice_jobs.progress()) == {"s_1", "s_5"}
    assert "2 ឃ្លា" in w.toasts.current.text
    render.gate.set()
    qtbot.waitUntil(lambda: status(w, "s_1") == ss.READY and status(w, "s_5") == ss.READY, timeout=5000)


def test_generate_all_makes_every_missing_voice(setup, qtbot):
    w, render = setup
    render.gate.set()
    tb = w.timeline.toolbar
    tb.generate_all.click()
    qtbot.waitUntil(lambda: not ss.needs_voice(w.doc.project), timeout=5000)
    qtbot.waitUntil(lambda: tb.generate_all.isHidden(), timeout=2000)
    assert tb.status.full_text == ""


def test_regenerating_a_ready_segment_says_so(setup):
    from pathlib import Path
    w, _ = setup
    take = w.doc.project.takes[w.doc.project.timeline.voice.clips[0].take]
    f = Path(w.project_dir()) / take.file                     # the take's file is there
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"RIFF")
    w.timeline.lanes.select_clip("voice", "v_1")
    w.segment_inspector.regenerate.click()
    assert not w.voice_jobs.busy
    assert "រួចរាល់ហើយ" in w.toasts.current.text


def test_a_failed_voice_can_be_retried(qapp, qtbot, store):  # noqa: F811
    calls = []

    def flaky(request, project_dir, progress_cb=None, cancelled=None):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("edge offline")
        return fake_take(request, project_dir)
    jobs = VoiceJobs(render=flaky, queue=tj.TtsJobQueue(flaky, lanes={"edge": 1}, retries={"edge": 0}))
    jobs.queue._on_event = jobs._event.emit
    w = make_window(qapp, qtbot, store, F.design_project(draft=8), voice_jobs=jobs)
    w._queue_voices(["s_8"], now=True)
    qtbot.waitUntil(lambda: status(w, "s_8") == ss.ERROR, timeout=5000)
    w.timeline.lanes.select_clip("voice", "v_8")
    assert w.segment_inspector.pill.text() == "បរាជ័យ (Error)"
    w.segment_inspector.regenerate.click()
    qtbot.waitUntil(lambda: status(w, "s_8") == ss.READY, timeout=5000)


# ------------------------------------------------------------------ queue: stop a running job
def test_queue_stops_a_running_job_when_asked(tmp_path):
    render = GatedRender()
    events = []
    q = tj.TtsJobQueue(render, lanes={"edge": 1}, on_event=events.append)
    p = F.design_project()
    from src.ui_qt.voice_jobs import request_for
    h = q.submit(request_for(p, "s_1"), tmp_path, "s_1")
    for _ in range(100):
        if render.started:
            break
        threading.Event().wait(0.02)
    assert q.cancel(owner="s_1", stop_running=True) == 1
    assert q.wait_idle(5)
    q.shutdown()
    assert [e.kind for e in events if e.take_hash == h][-1] == "cancelled"
