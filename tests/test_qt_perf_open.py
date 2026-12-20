"""P5-4 (B5): a 500-segment project opens in under a second and an edit refreshes quickly.
Timings are measured by hand (PROJECT_STATE, P5-4); these tests pin down the mechanisms:
statuses in one pass, a memoised take hash, subtitle layout without a whole-project deep
copy, preview cues built only when something draws them, and pool jobs that outlive the app."""
import copy

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QThreadPool  # noqa: E402
import shiboken6  # noqa: E402

from src.core import segment_status as ss  # noqa: E402
from src.core import takes  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import narration_mixer, subtitle_renderer  # noqa: E402
from src.ui_qt import bridge  # noqa: E402
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401  (prefs in tmp)
from tests.test_qt_timeline_perf import big_project  # noqa: E402


def test_statuses_match_base_status_for_every_segment():
    p = big_project(n_seg=60, n_video=4)
    p.segments[3].last_error = "boom"
    p.segments[5].text = "changed"                      # its take is stale now
    p.timeline.voice.clips[7].take = None                # draft
    got = ss.statuses(p)
    assert got == {s.id: ss.base_status(p, s.id) for s in p.segments}
    assert {got["s_3"], got["s_5"], got["s_7"], got["s_0"]} == {ss.ERROR, ss.STALE, ss.DRAFT, ss.READY}


def test_spec_hash_is_memoised_and_unchanged():
    spec = takes.spec_for({"engine": "edge", "voice_id": "km-KH-SreymomNeural"}, "សួស្តី", 1.0, "+0Hz")
    takes.spec_hash.cache_clear()
    h = takes.spec_hash(spec)
    assert takes.spec_hash(spec) == h
    assert takes.spec_hash.cache_info().hits == 1
    assert takes.spec_hash(copy.copy(spec)) == h         # equal specs, equal hashes


def test_laid_out_leaves_the_project_alone_and_matches_a_deep_copy():
    p = big_project(n_seg=40, n_video=4)
    before = p.to_dict()
    q = subtitle_renderer.laid_out(p)
    assert p.to_dict() == before
    ref = copy.deepcopy(p)
    subtitle_renderer.apply_linked_spans(ref, narration_mixer.layout(ref))
    assert [(c.id, c.start_us, c.end_us) for c in q.timeline.sub.clips] == \
        [(c.id, c.start_us, c.end_us) for c in ref.timeline.sub.clips]
    assert q.timeline.voice is p.timeline.voice          # only the subtitle clips are copied
    assert q.timeline.sub is not p.timeline.sub


def test_preview_cues_unchanged_by_the_narrow_copy():
    p = big_project(n_seg=20, n_video=2)
    cues = subtitle_renderer.preview_cues(p)
    assert len(cues) >= 20
    assert subtitle_renderer.preview_lines(p)


class _Mpv:
    """A player that draws subtitles itself (as libmpv does)."""

    def __init__(self):
        self.subs = []

    def set_subtitles(self, path):
        self.subs.append(path)

    def __getattr__(self, name):
        return lambda *a, **k: None


def test_cues_are_built_only_when_something_draws_them(qapp, qtbot, tmp_path, monkeypatch):
    from src.core.project_store import ProjectStore
    store = ProjectStore(tmp_path / "projects", tmp_path / "projects.json")
    w = make_window(qapp, qtbot, store, big_project(n_seg=30, n_video=3))
    calls = []
    real = subtitle_renderer.preview_cues
    monkeypatch.setattr(subtitle_renderer, "preview_cues", lambda p: calls.append(1) or real(p))

    w.player = _Mpv()                                    # mpv draws: nothing needs the cues
    w.timeline.lanes.set_selection([])
    w.doc.do(T.set_title, "a", label="t")
    qapp.processEvents()
    assert calls == []

    w.timeline.lanes.select_clip("sub", "s_0")           # the drag box needs the cue under the playhead
    qapp.processEvents()
    assert len(calls) == 1
    w._update_subtitle_overlay()
    assert len(calls) == 1                               # cached until the next edit


def test_a_job_that_outlives_its_relay_does_not_raise(qapp):
    relay = bridge._Relay()
    job = bridge._Job(lambda: 1, relay)
    job.setAutoDelete(False)
    shiboken6.delete(relay)
    job.run()                                            # used to raise "Signal source has been deleted"
    failing = bridge._Job(lambda: 1 / 0, bridge._Relay())
    failing.setAutoDelete(False)
    shiboken6.delete(failing.relay)
    failing.run()


def test_call_async_still_reports(qapp, qtbot):
    got = []
    bridge.call_async(lambda: 41 + 1, got.append, pool=QThreadPool.globalInstance())
    qtbot.waitUntil(lambda: got == [42], timeout=3000)
