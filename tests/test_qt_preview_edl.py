"""P2-6 (T-Q10): the preview plays the edited timeline. After an edit the EDL is rebuilt from
the video track; paused, it loads at once at the playhead; playing, it waits for 250 ms of
edit idle and reloads at the current position, so the cut plays within 300 ms."""
import pytest

pytest.importorskip("PySide6")

from src.core import timeline as T  # noqa: E402
from src.ui_qt.document import EditorDocument  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.player.controller import RELOAD_IDLE_MS, PlayerController  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.theme import qss  # noqa: E402
from tests.test_qt_player import FakeMpv, parse  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async, tmp_prefs  # noqa: E402,F401

S = 1_000_000


def make_editor(qapp, qtbot, store, fake, tmp_path, reload_idle_ms):
    qss.apply_theme(qapp)
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=reload_idle_ms)
    w = EditorWindow(session, config=CONFIG, document=doc, player=ctl)
    qtbot.addWidget(w)
    w.resize(1440, 900)
    w.show()
    qtbot.waitExposed(w)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 64)
    w.doc.import_paths([str(clip)])
    qtbot.waitUntil(lambda: w.doc.has_media)
    return w


def loads(fake):
    return [c for c in fake.calls if c[0] == "loadfile"]


@pytest.fixture
def fake():
    return FakeMpv()


def test_reload_idle_matches_the_plan():
    assert RELOAD_IDLE_MS == 250


def test_paused_edits_load_the_cut_at_once_at_the_playhead(qapp, qtbot, store, fake, tmp_path):
    w = make_editor(qapp, qtbot, store, fake, tmp_path, RELOAD_IDLE_MS)
    path = str(tmp_path / "clip.mp4")
    w.seek(4 * S)
    w.timeline.lanes.select_clip("video", w.doc.project.timeline.video.clips[0].id)
    w._on_timeline_tool("split")
    tail = w.doc.project.timeline.video.clips[1].id
    w.doc.do(T.delete_video_clip, tail, label="del")
    last = loads(fake)[-1]
    assert parse(last[1]) == [(path, 0.0, 4.0)]
    assert last[2] == {"start": "4.000000", "pause": "yes"}
    w.doc.undo()                                              # undo is an edit too
    assert parse(loads(fake)[-1][1]) == [(path, 0.0, 4.0), (path, 4.0, 8.0)]
    # a gap left by a plain delete plays as filler, so mpv time stays timeline time
    head = w.doc.project.timeline.video.clips[0].id
    w.doc.do(T.delete_video_clip, head, label="del")
    segs = parse(loads(fake)[-1][1])
    assert segs[0][0].startswith("av://lavfi:color=c=black") and segs[0][2] == 4.0
    assert segs[1] == (path, 4.0, 8.0)


def test_playing_edits_reload_within_300_ms_of_edit_idle(qapp, qtbot, store, fake, tmp_path):
    w = make_editor(qapp, qtbot, store, fake, tmp_path, RELOAD_IDLE_MS)
    path = str(tmp_path / "clip.mp4")
    w.play_pause()
    w.player.tick()
    fake.report("time-pos", 2.0)
    n = len(loads(fake))
    clip = w.doc.project.timeline.video.clips[0].id
    w.doc.do(T.split_video, 6 * S, label="split")
    w.doc.do(T.delete_video_clip, w.doc.project.timeline.video.clips[1].id, label="del")
    reload = w.player._reload
    assert reload.isSingleShot() and reload.interval() == RELOAD_IDLE_MS <= 300
    assert reload.isActive()                                  # each edit restarts the idle wait
    assert len(loads(fake)) == n                             # nothing yet: the edit may go on
    qtbot.wait(150)
    assert len(loads(fake)) == n                             # still inside the 250 ms idle
    fake.report("time-pos", 2.1)
    qtbot.waitUntil(lambda: len(loads(fake)) == n + 1, timeout=2000)
    last = loads(fake)[-1]
    assert parse(last[1]) == [(path, 0.0, 6.0)]
    assert last[2] == {"start": "2.100000", "pause": "no"}


def test_ripple_delete_shortens_the_preview(qapp, qtbot, store, fake, tmp_path):
    w = make_editor(qapp, qtbot, store, fake, tmp_path, 0)
    path = str(tmp_path / "clip.mp4")
    clip = w.doc.project.timeline.video.clips[0].id
    w.doc.do(T.split_video, 3 * S, label="split")
    first = w.doc.project.timeline.video.clips[0].id
    w.timeline.lanes.select_clip("video", first)
    w._on_timeline_tool("ripple")
    assert parse(loads(fake)[-1][1]) == [(path, 3.0, 9.0)]
