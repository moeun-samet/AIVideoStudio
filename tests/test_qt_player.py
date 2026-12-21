"""P1-5, the preview player (T-Q4).

- The preview EDL: the video track as one mpv edit list on the proxies, gaps as filler.
- PlayerController with a fake mpv: 30 Hz position while playing, one keyframe seek in flight
  while scrubbing, exact seeks otherwise, reload after edits (250 ms idle while playing).
- The editor: Play/Space, frame steps, timeline scrub and playback moving the playhead.
- With our libmpv build (skipped without it): playback across a cut and a gap, exact seeks.
- GL (marked `gl`): MpvView renders through mpv's OpenGL render API, hidden (no window).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402

from src.core import timeline as T  # noqa: E402
from src.services import media_indexer as mi  # noqa: E402
from src.ui_qt import player as player_pkg  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.document import EditorDocument  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.player import edl  # noqa: E402
from src.ui_qt.player.controller import OBSERVED, TICK_MS, PlayerController  # noqa: E402
from src.ui_qt.theme import qss  # noqa: E402
from src.utils import libmpv  # noqa: E402
from tests.test_qt_shell import CONFIG, fake_probe, store, sync_async, tmp_prefs  # noqa: E402,F401

ROOT = Path(__file__).resolve().parent.parent
S = 1_000_000


# ------------------------------------------------------------------ the preview EDL
def project_with(tmp_path, clips, media_files=("a.mp4",), proxy_for=()):
    """clips: (media index, src_in s, src_out s, start s)."""
    p = T.new_project("t")
    for i, name in enumerate(media_files):
        path = tmp_path / name
        path.write_bytes(b"x")
        m = T.Media(id=f"m_{i + 1}", path=str(path), duration_us=60 * S,
                    video=T.VideoInfo(w=3456, h=2164, fps=[25, 1], codec="h264"))
        m.fingerprint.head_tail_sha256 = f"sha{i}"
        p.media.append(m)
        if i in proxy_for:
            paths = mi.cache_paths(m.id)
            (tmp_path / "cache").mkdir(exist_ok=True)
            (tmp_path / paths["proxy"]).write_bytes(b"p")
            m.derived = mi.derived_record(m, {"proxy": paths["proxy"]}, f"sha{i}")
    for n, (mi_, a, b, start) in enumerate(clips):
        p.timeline.video.clips.append(T.VideoClip(f"c_{n}", f"m_{mi_ + 1}", int(a * S), int(b * S), int(start * S)))
    return p


def parse(url):
    """edl:// URL -> [(path, start s, length s)], reading the %len% prefixes as mpv does."""
    assert url.startswith("edl://")
    raw, out, i = url[len("edl://"):].encode("utf-8"), [], 0
    while i < len(raw):
        assert raw[i:i + 1] == b"%"
        j = raw.index(b"%", i + 1)
        n = int(raw[i + 1:j])
        path = raw[j + 1:j + 1 + n].decode("utf-8")
        rest_end = raw.find(b";%", j + 1 + n)
        rest = raw[j + 1 + n:len(raw) if rest_end < 0 else rest_end].decode()
        fields = dict(kv.split("=") for kv in rest.strip(",").split(","))
        out.append((path, float(fields["start"]), float(fields["length"])))
        i = len(raw) if rest_end < 0 else rest_end + 1
    return out


def test_edl_plays_the_track_with_gaps_filled(tmp_path):
    p = project_with(tmp_path, [(0, 10, 12, 1), (0, 0, 1.5, 4)])
    segs = parse(edl.edl_url(p, tmp_path))
    src = str(tmp_path / "a.mp4")
    assert [(s[0] == src, s[1], s[2]) for s in segs] == [
        (False, 0, 1), (True, 10, 2), (False, 0, 1), (True, 0, 1.5)]
    filler = segs[0][0]
    # black and silent, at the proxy size and the media's rate, so the picture does not resize
    w, h = mi.proxy_size(3456, 2164)
    assert (w, h) != edl.FILLER_SIZE
    assert filler.startswith(f"av://lavfi:color=c=black:s={w}x{h}:r=25/1") and "anullsrc" in filler
    assert sum(s[2] for s in segs) == T.timeline_length(p) / S


def test_edl_prefers_a_current_proxy(tmp_path):
    p = project_with(tmp_path, [(0, 0, 2, 0), (1, 0, 2, 2)], media_files=("a.mp4", "b.mp4"), proxy_for=(0, 1))
    p.media[1].fingerprint.head_tail_sha256 = "changed"      # proxy made from other bytes
    paths = [s[0] for s in parse(edl.edl_url(p, tmp_path))]
    assert paths == [str(tmp_path / mi.cache_paths("m_1")["proxy"]), str(tmp_path / "b.mp4")]
    os.remove(tmp_path / mi.cache_paths("m_1")["proxy"])
    os.remove(tmp_path / "b.mp4")                            # offline and no proxy: filler
    paths = [s[0] for s in parse(edl.edl_url(p, tmp_path))]
    assert paths[0] == str(tmp_path / "a.mp4") and paths[1].startswith("av://lavfi:")


def test_edl_lengths_count_utf8_bytes(tmp_path):
    name = "ក្លីប A, x;y=1.mp4"                                # Khmer, comma, semicolon, equals
    p = project_with(tmp_path, [(0, 0, 1, 0), (0, 1, 2, 1)], media_files=(name,))
    url = edl.edl_url(p, tmp_path)
    assert f"%{len(str(tmp_path / name).encode('utf-8'))}%" in url
    assert [s[0] for s in parse(url)] == [str(tmp_path / name)] * 2


def test_edl_trims_overlaps_and_is_empty_without_clips(tmp_path):
    p = project_with(tmp_path, [(0, 0, 3, 0), (0, 10, 13, 2), (0, 20, 21, 3.5)])   # the last one is covered
    segs = edl.segments(p, tmp_path)
    assert [(s.start_us, s.end_us, s.src_in_us) for s in segs] == [(0, 3 * S, 0), (3 * S, 5 * S, 11 * S)]
    assert len(parse(edl.edl_url(p, tmp_path))) == 2
    assert edl.edl_url(project_with(tmp_path, []), tmp_path) is None
    assert edl.edl_url(None, tmp_path) is None


# ------------------------------------------------------------------ controller with a fake mpv
class FakeMpv:
    def __init__(self):
        self.observers, self.events, self.calls = {}, [], []
        self._pause = True
        self.terminated = False

    def observe_property(self, name, fn):
        self.observers[name] = fn

    def event_callback(self, *types):
        def register(fn):
            self.events.append((types, fn))
            return fn
        return register

    def report(self, name, value):
        self.observers[name](name, value)

    def restart(self):
        for types, fn in self.events:
            if "playback-restart" in types:
                fn(None)

    def loadfile(self, url, mode="replace", **opts):
        self.calls.append(("loadfile", url, opts))

    def command(self, *args):
        self.calls.append(args)

    @property
    def pause(self):
        return self._pause

    @pause.setter
    def pause(self, value):
        self._pause = value
        self.calls.append(("pause", value))
        self.report("pause", value)

    def terminate(self):
        self.terminated = True
        self.calls.append(("terminate",))

    def seeks(self):
        return [c[1:] for c in self.calls if c[0] == "seek"]


@pytest.fixture
def fake():
    return FakeMpv()


@pytest.fixture
def ctl(qapp, fake):
    c = PlayerController(fake, tick_ms=60_000, reload_idle_ms=60_000)     # ticks by hand
    yield c
    c.shutdown()


def record(ctl):
    out = {"pos": [], "playing": []}
    ctl.positionChanged.connect(out["pos"].append)
    ctl.playingChanged.connect(out["playing"].append)
    return out


def test_controller_observes_the_plan_properties(qapp, fake):
    c = PlayerController(fake)
    assert set(fake.observers) == set(OBSERVED) == {"time-pos", "pause", "duration", "eof-reached",
                                                    "estimated-vf-fps"}
    assert [t for t, _ in fake.events] == [("playback-restart",), ("file-loaded",)]
    assert c._tick.interval() == TICK_MS == 33          # about 30 Hz
    fake.report("duration", 12.5)
    fake.report("estimated-vf-fps", 29.97)
    assert c.duration_us == 12_500_000 and c.fps == 29.97
    c.shutdown()


def test_position_is_sent_once_per_tick_and_only_while_playing(ctl, fake):
    seen = record(ctl)
    ctl.set_source("edl://a")
    fake.report("time-pos", 0.5)
    ctl.tick()
    assert seen == {"pos": [], "playing": []}            # paused: the playhead is the truth
    ctl.play()
    for t in (1.0, 1.01, 1.02):
        fake.report("time-pos", t)
    ctl.tick()
    ctl.tick()
    assert seen == {"pos": [1_020_000], "playing": [True]}
    fake.report("time-pos", 2.5)
    fake.report("pause", True)
    ctl.tick()
    assert seen == {"pos": [1_020_000, 2_500_000], "playing": [True, False]}


def test_play_pause_pauses_before_the_tick_saw_playback(ctl, fake):
    ctl.set_source("edl://a")
    ctl.play_pause()
    assert fake.calls[-1] == ("pause", False) and not ctl.playing
    ctl.play_pause()                          # a quick second Space
    assert fake.calls[-1] == ("pause", True)


def test_end_of_file_stops_and_play_restarts_from_the_beginning(ctl, fake):
    seen = record(ctl)
    ctl.set_source("edl://a")
    ctl.play()
    ctl.tick()
    fake.report("time-pos", 3.0)
    fake.report("eof-reached", True)        # keep-open: mpv stays paused on the last frame
    ctl.tick()
    assert seen["playing"] == [True, False] and seen["pos"] == [3_000_000]
    assert not ctl.playing
    ctl.play_pause()
    assert fake.seeks()[-1] == ("0.000000", "absolute+exact") and fake.calls[-1] == ("pause", False)


def test_scrubbing_keeps_one_keyframe_seek_in_flight(qapp, ctl, fake):
    ctl.set_source("edl://a")
    for t in (1, 2, 3):
        ctl.seek(t * S, exact=False)
    assert fake.seeks() == [("1.000000", "absolute+keyframes")]
    assert ctl.seeking and ctl.position_us == 3 * S
    ctl.tick()
    assert len(fake.seeks()) == 1                        # still in flight
    fake.restart()                                       # on mpv's thread in real life
    qapp.processEvents()                                 # no tick needed
    assert fake.seeks()[-1] == ("3.000000", "absolute+keyframes")   # the latest target only
    fake.restart()
    qapp.processEvents()
    ctl.tick()
    assert len(fake.seeks()) == 2 and not ctl.seeking


def test_exact_seek_drops_the_waiting_scrub_target(ctl, fake):
    ctl.set_source("edl://a")
    ctl.seek(1 * S, exact=False)
    ctl.seek(2 * S, exact=False)
    ctl.seek(5 * S, exact=True)
    assert fake.seeks() == [("1.000000", "absolute+keyframes"), ("5.000000", "absolute+exact")]
    fake.restart()
    fake.restart()
    ctl.tick()
    assert len(fake.seeks()) == 2 and not ctl.seeking


def test_position_does_not_echo_while_a_seek_runs(ctl, fake):
    seen = record(ctl)
    ctl.set_source("edl://a")
    ctl.play()
    ctl.seek(8 * S)
    fake.report("time-pos", 1.0)             # before the seek landed
    ctl.tick()
    assert seen["pos"] == []
    fake.restart()
    fake.report("time-pos", 8.0)
    ctl.tick()
    assert seen["pos"] == [8 * S]


def test_sources_load_paused_at_the_position(ctl, fake):
    ctl.seek(1 * S)                          # nothing loaded: ignored
    assert fake.calls == []
    ctl.set_source("edl://a")
    assert fake.calls[-1] == ("loadfile", "edl://a", {"start": "0.000000", "pause": "yes"})
    ctl.seek(2_500_000)
    fake.restart()
    fake.report("time-pos", 2.5)
    ctl.set_source("edl://a")                # unchanged: no reload
    ctl.set_source("edl://b")
    assert fake.calls[-1] == ("loadfile", "edl://b", {"start": "2.500000", "pause": "yes"})
    ctl.set_source(None)
    assert fake.calls[-1] == ("stop",) and not ctl.loaded


def test_reload_while_playing_waits_for_edits_to_settle(qapp, qtbot, fake):
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=80)
    ctl.set_source("edl://a")
    ctl.play()
    ctl.tick()
    fake.report("time-pos", 4.0)
    ctl.set_source("edl://b")
    qtbot.wait(40)
    ctl.set_source("edl://c")                # another edit restarts the wait
    qtbot.wait(50)
    assert [c for c in fake.calls if c[0] == "loadfile"] == [
        ("loadfile", "edl://a", {"start": "0.000000", "pause": "yes"})]
    fake.report("time-pos", 4.2)
    qtbot.waitUntil(lambda: fake.calls[-1][0] == "loadfile", timeout=1000)
    assert fake.calls[-1] == ("loadfile", "edl://c", {"start": "4.200000", "pause": "no"})
    ctl.shutdown()


def test_an_edit_back_to_the_playing_list_cancels_the_reload(qapp, qtbot, fake):
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=30)
    ctl.set_source("edl://a")
    ctl.play()
    ctl.tick()
    ctl.set_source("edl://b")                 # edit
    ctl.set_source("edl://a")                 # undo
    qtbot.wait(80)
    assert [c[1] for c in fake.calls if c[0] == "loadfile"] == ["edl://a"]
    ctl.set_source("edl://b")
    ctl.set_source("edl://b")                 # same list again: one reload
    qtbot.waitUntil(lambda: [c[1] for c in fake.calls if c[0] == "loadfile"] == ["edl://a", "edl://b"],
                    timeout=1000)
    qtbot.wait(80)
    assert [c[1] for c in fake.calls if c[0] == "loadfile"] == ["edl://a", "edl://b"]
    ctl.shutdown()


def test_shutdown_frees_the_renderer_before_mpv_ends(ctl, fake):
    order = []
    ctl.shutdown(before_terminate=lambda: order.append("free"))
    order.append(fake.calls[-1][0])
    assert order == ["free", "terminate"] and fake.terminated
    ctl.shutdown()
    assert fake.calls.count(("terminate",)) == 1


# ------------------------------------------------------------------ the editor
@pytest.fixture
def editor(qapp, qtbot, store, fake, tmp_path):
    qss.apply_theme(qapp)
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=0)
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


def test_editor_loads_the_track_into_the_player(editor, fake, tmp_path):
    loads = [c for c in fake.calls if c[0] == "loadfile"]
    assert loads and parse(loads[-1][1]) == [(str(tmp_path / "clip.mp4"), 0.0, 12.0)]
    assert not editor.preview.banner.isVisible()


def test_play_button_and_space_toggle_playback(editor, fake, qtbot, qapp):
    t = editor.preview.transport
    t.play.click()
    assert fake.calls[-1] == ("pause", False)
    editor.player.tick()
    assert t.play.accessibleName() == "Pause" and t.play.toolTip() == "Pause · Space"
    editor.timeline.lanes.view.setFocus()
    qapp.processEvents()
    qtbot.keyClick(editor.timeline.lanes.view, Qt.Key.Key_Space)
    assert fake.calls[-1] == ("pause", True)
    editor.player.tick()
    assert t.play.accessibleName() == "Play"


def test_frame_steps_seek_exactly(editor, fake):
    editor.preview.transport.next.click()
    assert fake.seeks()[-1] == ("0.033333", "absolute+exact")
    assert editor.timeline.lanes.playhead_us == 33_333


def test_timeline_scrub_seeks_by_keyframe_then_exactly(editor, fake, qtbot):
    ruler = editor.timeline.lanes.ruler
    x0 = 200
    qtbot.mousePress(ruler, Qt.MouseButton.LeftButton, pos=QPoint(x0, 10))
    assert fake.seeks()[-1][1] == "absolute+keyframes"
    fake.restart()
    qtbot.mouseMove(ruler, QPoint(x0 + 40, 10))
    qtbot.mouseRelease(ruler, Qt.MouseButton.LeftButton, pos=QPoint(x0 + 40, 10))
    us = editor.timeline.lanes.playhead_us
    assert fake.seeks()[-1] == (f"{us / S:.6f}", "absolute+exact")


def test_a_click_on_the_lanes_ends_with_an_exact_seek(editor, fake, qtbot):
    vp = editor.timeline.lanes.view.viewport()
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(300, 20))
    us = editor.timeline.lanes.playhead_us
    assert us > 0 and fake.seeks()[-2:] == [(f"{us / S:.6f}", "absolute+keyframes"),
                                             (f"{us / S:.6f}", "absolute+exact")]


def test_playback_moves_the_playhead_unless_the_user_drags_it(editor, fake):
    lanes = editor.timeline.lanes
    editor.play_pause()
    fake.report("time-pos", 5.0)
    editor.player.tick()
    assert lanes.playhead_us == 5 * S
    assert "00:05.00 " in editor.preview.transport.timecode.text()
    lanes.ruler.dragging = True
    fake.report("time-pos", 6.0)
    editor.player.tick()
    assert lanes.playhead_us == 5 * S
    lanes.ruler.dragging = False


def test_closing_the_editor_ends_mpv(editor, fake):
    editor.close()
    assert fake.terminated


def test_a_missing_libmpv_shows_the_banner(qapp, qtbot, store, monkeypatch):
    monkeypatch.setattr(player_pkg, "create", lambda parent=None: (None, None, player_pkg.MISSING_TEXT))
    session = EditorSession(store)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=sync_async, save_delay_ms=0)
    w = EditorWindow(session, config=CONFIG, document=doc)
    qtbot.addWidget(w)
    w.show()
    assert w.player is None and w.preview.banner.isVisible()
    assert w.preview.banner.text() == "Preview មិនដំណើរការ · libmpv មិនអាចផ្ទុកបាន"
    w.play_pause()                           # no player: nothing happens
    clip = store.root.parent / "clip.mp4"
    clip.write_bytes(b"x" * 64)
    w.doc.import_paths([str(clip)])
    qtbot.waitUntil(lambda: w.doc.has_media)
    t = w.preview.transport
    assert not t.play.isEnabled() and t.next.isEnabled() and t.prev.isEnabled()


def test_headless_platforms_get_no_player_and_no_banner(qapp):
    assert player_pkg.create() == (None, None, "")


# ------------------------------------------------------------------ our libmpv build
needs_libmpv = pytest.mark.skipif(libmpv.find_libmpv() is None, reason="libmpv not built (packaging/thirdparty)")


@needs_libmpv
@pytest.mark.media
def test_real_mpv_plays_across_a_cut_and_a_gap(qapp, qtbot, media):
    from src.ui_qt.player.controller import create_mpv
    clip = str(media["clip_16x9"])
    p = T.new_project("t")
    p.media.append(T.Media(id="m_1", path=clip, duration_us=3 * S,
                           video=T.VideoInfo(w=640, h=360, fps=[30, 1], codec="h264")))
    p.timeline.video.clips += [T.VideoClip("c_1", "m_1", 2 * S, 3 * S, 0),        # 0-1 s
                               T.VideoClip("c_2", "m_1", 0, 1 * S, 1_500_000)]    # gap, 1.5-2.5 s
    ctl = PlayerController(create_mpv(vo="null", ao="null"))
    seen = record(ctl)
    try:
        ctl.set_source(edl.edl_url(p, None))
        qtbot.waitUntil(lambda: ctl.duration_us > 0, timeout=5000)
        assert abs(ctl.duration_us - 2_500_000) < 40_000
        ctl.seek(1_700_000)
        qtbot.waitUntil(lambda: not ctl.seeking and ctl._pos_us is not None
                        and abs(ctl._pos_us - 1_700_000) < 34_000, timeout=5000)
        ctl.seek(0)
        qtbot.waitUntil(lambda: not ctl.seeking and ctl._pos_us is not None and ctl._pos_us < 34_000,
                        timeout=5000)
        ctl.play()
        qtbot.waitUntil(lambda: seen["playing"] == [True, False], timeout=10_000)
        pos = seen["pos"]
        assert pos == sorted(pos) and abs(pos[-1] - 2_500_000) < 60_000
        assert 20 <= len(pos) <= 2.5 * 1000 / TICK_MS + 3       # about 30 Hz over 2.5 s
    finally:
        ctl.shutdown()


@needs_libmpv
def test_mpv_starts_under_a_decimal_comma_locale(qapp):
    import locale
    from src.ui_qt.player.controller import create_mpv
    for name in ("de_DE.UTF-8", "fr_FR.UTF-8", "km_KH.UTF-8"):
        try:
            locale.setlocale(locale.LC_NUMERIC, name)
            break
        except locale.Error:
            continue
    else:
        pytest.skip("no non-C numeric locale installed")
    try:
        player = create_mpv(vo="null", ao="null")
        assert locale.setlocale(locale.LC_NUMERIC) == "C"
        player.terminate()
    finally:
        locale.setlocale(locale.LC_NUMERIC, "C")


GL_SCRIPT = r"""
import json, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtGui import QColor, QOpenGLContext
from PySide6.QtWidgets import QApplication
app = QApplication([])
probe = QOpenGLContext()
if not probe.create():
    print(json.dumps({"skip": "no OpenGL context"})); sys.exit(0)
from src.ui_qt.player.controller import create_mpv
from src.ui_qt.player.view import MpvView
player = create_mpv(vo="libmpv", ao="null")
view = MpvView(player)
view.resize(320, 180)
frames = []
view.frameReady.connect(lambda: frames.append(1))
view.grabFramebuffer()              # initializeGL on a hidden widget: no window is shown
# top half blue, bottom half red: shows whether the picture is upright
player.loadfile("av://lavfi:color=c=red:s=320x180[a];color=c=blue:s=320x90[b];[a][b]overlay=0:0[out0]",
                pause="yes")
deadline = time.time() + 10
while time.time() < deadline and (not frames or player.time_pos is None):
    app.processEvents()
    time.sleep(0.02)
img = view.grabFramebuffer()        # paintGL into the widget's framebuffer
w, h = img.width(), img.height()
out = {"top": QColor(img.pixel(w // 2, h // 5)).name(), "bottom": QColor(img.pixel(w // 2, h * 4 // 5)).name(),
       "frames": len(frames), "error": view.error, "visible": view.isVisible(),
       "size": [w, h], "dpr": view.devicePixelRatioF()}
view.release()
player.terminate()
print(json.dumps(out))
"""


@needs_libmpv
@pytest.mark.gl
@pytest.mark.skipif(sys.platform != "darwin", reason="GL tests run on macOS (CI and local)")
def test_the_view_renders_mpv_upright_through_the_opengl_render_api(tmp_path):
    script = tmp_path / "gl_check.py"
    script.write_text(GL_SCRIPT, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}     # the real platform
    env["QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"] = "1"            # no Dock icon, no window
    run = subprocess.run([sys.executable, "-B", str(script), str(ROOT)], capture_output=True,
                         text=True, timeout=60, env=env, cwd=str(tmp_path))
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert out["error"] is None and not out["visible"] and out["frames"] >= 1
    assert out["size"] == [round(320 * out["dpr"]), round(180 * out["dpr"])]     # device pixels
    top, bottom = (QColor(out[k]) for k in ("top", "bottom"))     # YUV round trip: within a step
    assert top.blue() > 240 and top.red() < 16 and top.green() < 16, out
    assert bottom.red() > 240 and bottom.blue() < 16 and bottom.green() < 16, out


# ------------------------------------------------------------------ loading before the view can draw
def loads(mpv):
    return [(c[1], c[2]["start"], c[2]["pause"]) for c in mpv.calls if c[0] == "loadfile"]


def test_the_first_load_waits_for_the_video_output(qapp):
    """A saved project sets its source while the window is built. mpv drops the video of a
    file loaded before the render context exists (black preview; unloaded without sound)."""
    mpv = FakeMpv()
    ctl = PlayerController(mpv)
    ctl.wait_for_output()
    ctl.set_source("edl://a")
    ctl.set_source("edl://b")
    ctl.seek(2_000_000)
    assert loads(mpv) == [] and ctl.loaded
    ctl.output_ready()
    assert loads(mpv) == [("edl://b", "2.000000", "yes")]
    ctl.output_ready()                                        # a new GL context: nothing waits
    assert len(loads(mpv)) == 1
    ctl.set_source("edl://c")
    assert [u for u, *_ in loads(mpv)] == ["edl://b", "edl://c"]
    ctl.shutdown()


def test_a_source_removed_while_waiting_is_not_loaded(qapp):
    mpv = FakeMpv()
    ctl = PlayerController(mpv)
    ctl.wait_for_output()
    ctl.set_source("edl://a")
    ctl.set_source(None)
    ctl.output_ready()
    assert loads(mpv) == []
    ctl.shutdown()


def test_the_view_releases_the_load_when_ready_or_failed(qapp, monkeypatch):
    from src.ui_qt import player as player_pkg
    from src.ui_qt.player import controller as controller_mod
    monkeypatch.setattr(player_pkg, "HEADLESS", ())
    for signal, args in (("ready", ()), ("failed", ("no OpenGL",))):
        mpv = FakeMpv()
        mpv.report = lambda *_a: None                         # nothing observes yet
        monkeypatch.setattr(controller_mod, "create_mpv", lambda: mpv)
        ctl, view, problem = player_pkg.create()
        assert problem == "" and mpv.calls[0] == ("pause", True)      # never plays by itself
        ctl.set_source("edl://a")
        assert loads(mpv) == []
        getattr(view, signal).emit(*args)
        assert len(loads(mpv)) == 1
        ctl.shutdown()
        view.deleteLater()
