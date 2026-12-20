"""P3-5: narration in the preview. The incremental mix equals the full one (T-X6); the preview's
audio graph is the export's; the controller swaps narration tracks without reloading or
seeking; the editor hears regenerated audio; real libmpv keeps the playhead (B2)."""
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from src.core import timeline as T  # noqa: E402
from src.services import export_jobs as ej  # noqa: E402
from src.services import narration_mixer as nm  # noqa: E402
from src.ui_qt import narration_preview as npv  # noqa: E402
from src.ui_qt.player import preview_graph as pg  # noqa: E402
from src.ui_qt.player.controller import PlayerController  # noqa: E402
from src.utils import libmpv  # noqa: E402
from tests.test_narration_mixer import project, read, write_take  # noqa: E402
from tests.test_qt_player import FakeMpv  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import tmp_prefs  # noqa: E402,F401

S = 1_000_000


def half_speed_atempo(calls):
    def atempo(pcm, rate, tempo):
        calls.append(tempo)
        return pcm[: int(len(pcm) / tempo)]
    return atempo


# ------------------------------------------------------------------ T-X6 incremental = full
def test_incremental_mix_equals_a_full_mix(tmp_path):
    p = project([0, 2, 4], [3.0, 1.0, 1.0], 7, policy="fit")
    for i, d in enumerate((3.0, 1.0, 1.0), 1):
        write_take(tmp_path / f"audio/take{i}.wav", d, amp=5000 + 2000 * i, hz=200 + 100 * i)
    calls = []
    cache = {}
    nm.render(p, tmp_path, tmp_path / "a.wav", atempo=half_speed_atempo(calls), cache=cache)
    first_calls = len(calls)
    q = p.copy()
    q.timeline.voice.clips[2].start_us = 5 * S                 # one clip moves
    inc = nm.render(q, tmp_path, tmp_path / "b.wav", atempo=half_speed_atempo(calls), cache=cache)
    assert len(calls) == first_calls                          # nothing re-processed (same tempos)
    full = nm.render(q, tmp_path, tmp_path / "c.wav", atempo=half_speed_atempo([]))
    assert np.array_equal(read(inc.path)[1], read(full.path)[1])


def test_the_cache_is_keyed_by_tempo_and_trim(tmp_path):
    p = project([0, 2], [3.0, 1.0], 6, policy="fit")
    write_take(tmp_path / "audio/take1.wav", 3.0)
    write_take(tmp_path / "audio/take2.wav", 1.0)
    calls, cache = [], {}
    nm.render(p, tmp_path, tmp_path / "a.wav", atempo=half_speed_atempo(calls), cache=cache)
    q = p.copy()
    q.timeline.voice.clips[1].start_us = int(2.5 * S)          # #1's slot shrinks: a new tempo
    nm.render(q, tmp_path, tmp_path / "b.wav", atempo=half_speed_atempo(calls), cache=cache)
    assert len(calls) == 2 and calls[0] != calls[1]


# ------------------------------------------------------------------ graph = export
def test_preview_graph_uses_the_export_filters():
    p = T.new_project("g")
    graph = pg.audio_graph(p, 1, 3)
    export = ";".join(ej.audio_mix_filters("[aid3]", "[aid1]", "[ao]", bg_volume=0.15))
    assert graph == export
    assert "sidechaincompress=threshold=0.025:ratio=4.5:attack=40:release=260" in graph
    assert graph.startswith("[aid3]highpass=f=80,volume=1.00")


def test_duck_off_mute_and_no_source_audio():
    p = T.set_orig_duck(T.new_project("g"), False)
    assert "sidechaincompress" not in pg.audio_graph(p, 1, 2) and "amix" in pg.audio_graph(p, 1, 2)
    q = T.new_project("g")
    q.timeline.track("orig_audio").muted = True
    assert pg.audio_graph(q, 1, 2) == "[aid2]" + ej.NARRATION_FILTERS.format(vol=1.0) + "[ao]"
    assert pg.audio_graph(T.new_project("g"), None, 2).endswith("[ao]")
    assert "[aid" not in pg.audio_graph(T.new_project("g"), None, 2).replace("[aid2]", "")


def test_export_honours_duck_off_too():
    settings = ej.NarrationExportSettings("v.mp4", "n.wav", "o.mp4", duck={"enabled": False})
    plan = ej.ExportPlan([], "0:v", False, True, [])
    argv = ej.build_argv(settings, plan, [])
    graph = argv[argv.index("-filter_complex") + 1]
    assert "sidechaincompress" not in graph and "[bg][narr]amix" in graph


# ------------------------------------------------------------------ controller (fake mpv)
class MixMpv(FakeMpv):
    """A fake mpv with a track list, external audio tracks and lavfi-complex."""

    def __init__(self, source_audio=True):
        super().__init__()
        self.track_list = [{"id": 1, "type": "video"}] + ([{"id": 1, "type": "audio"}] if source_audio else [])
        self.lavfi_complex = ""
        self.aid = "auto"
        self.next_id = 2 if source_audio else 1
        self.reject_graph = None

    def command(self, *args):
        super().command(*args)
        if args[0] == "audio-add":
            self.track_list.append({"id": self.next_id, "type": "audio", "external": True,
                                    "external-filename": args[1]})
            self.next_id += 1
        elif args[0] == "audio-remove":
            self.track_list = [t for t in self.track_list
                               if not (t["type"] == "audio" and t["id"] == int(args[1]))]

    def __setattr__(self, name, value):
        if name == "lavfi_complex" and getattr(self, "reject_graph", None) and value and \
                self.reject_graph in value:
            raise RuntimeError("bad graph")
        object.__setattr__(self, name, value)

    def file_loaded(self):
        for types, fn in self.events:
            if "file-loaded" in types:
                fn(None)


def graph_for(src, narr):
    return f"src={src};narr={narr}"


def loaded_controller(qapp, fake):
    c = PlayerController(fake, tick_ms=60_000, reload_idle_ms=60_000)
    c.set_source("edl://x")
    fake.file_loaded()
    qapp.processEvents()
    return c


def test_controller_adds_mixes_and_swaps_narration(qapp):
    fake = MixMpv()
    c = loaded_controller(qapp, fake)
    c.set_narration("/p/preview/narration-1.wav", graph_for)
    assert c.narration_track == 2 and fake.lavfi_complex == "src=1;narr=2"
    loads = [x for x in fake.calls if x[0] == "loadfile"]
    c.set_narration("/p/preview/narration-2.wav", graph_for)          # a re-render
    assert c.narration_track == 3 and fake.lavfi_complex == "src=1;narr=3"
    assert ("audio-remove", "2") in fake.calls
    assert [x for x in fake.calls if x[0] == "loadfile"] == loads   # no reload
    assert not fake.seeks()                                          # and no seek
    c.set_narration(None)
    assert fake.lavfi_complex == "" and fake.aid == "auto" and c.narration_track is None
    c.shutdown()


def test_controller_waits_for_the_file_and_re_adds_after_a_reload(qapp):
    fake = MixMpv()
    c = PlayerController(fake, tick_ms=60_000, reload_idle_ms=60_000)
    c.set_source("edl://a")
    c.set_narration("/p/n-1.wav", graph_for)
    assert not any(x[0] == "audio-add" for x in fake.calls)          # not loaded yet
    fake.file_loaded()
    qapp.processEvents()
    assert c.narration_track == 2
    c.set_source("edl://b")                                           # an edit reloads the EDL
    assert fake.lavfi_complex == ""                                   # old ids cleared first
    fake.track_list = [{"id": 1, "type": "video"}, {"id": 1, "type": "audio"}]
    fake.next_id = 2
    fake.file_loaded()
    qapp.processEvents()
    assert c.narration_track == 2 and fake.lavfi_complex == "src=1;narr=2"
    c.shutdown()


def test_a_source_without_sound_gets_the_narration_alone(qapp):
    fake = MixMpv(source_audio=False)
    c = loaded_controller(qapp, fake)
    c.set_narration("/p/n-1.wav", graph_for)
    assert fake.lavfi_complex == "src=None;narr=1"
    fake2 = MixMpv()
    fake2.reject_graph = "src=1"                                      # mpv refuses the mix
    c2 = loaded_controller(qapp, fake2)
    c2.set_narration("/p/n-1.wav", graph_for)
    assert fake2.lavfi_complex == "src=None;narr=2"
    c.shutdown()
    c2.shutdown()


# ------------------------------------------------------------------ NarrationPreview
def sync_async(fn, done, failed=None):
    try:
        r = fn()
    except Exception as exc:  # noqa: BLE001
        if failed:
            failed(exc)
        return
    done(r)


def test_preview_renders_after_edits_and_skips_unchanged(qapp, tmp_path):
    p = project([0, 2], [1.0, 1.0], 4, policy="fit")
    write_take(tmp_path / "audio/take1.wav", 1.0)
    calls = []

    def render(q, project_dir, out, cache=None):
        calls.append([c.take for c in q.timeline.voice.clips])
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"RIFF")
    prev = npv.NarrationPreview(render=render, run_async=sync_async, delay_ms=0)
    seen = []
    prev.ready.connect(seen.append)
    prev.schedule(p, tmp_path)
    prev.flush()
    assert calls == [["take1", None]]                     # take2's file is not there: silent, kept
    assert seen == [str(tmp_path / "preview/narration-1.wav")]
    prev.schedule(p.copy(), tmp_path)
    prev.flush()
    assert len(calls) == 1                                # nothing changed
    write_take(tmp_path / "audio/take2.wav", 1.0)         # a regenerated take arrives
    prev.schedule(p, tmp_path)
    prev.flush()
    assert calls[-1] == ["take1", "take2"] and seen[-1].endswith("narration-2.wav")
    q = p.copy()
    q.timeline.voice.muted = True
    prev.schedule(q, tmp_path)
    prev.flush()
    assert seen[-1] is None                               # muted: the source alone


def test_old_renders_are_pruned(qapp, tmp_path):
    p = project([0], [1.0], 3, policy="fit")
    write_take(tmp_path / "audio/take1.wav", 1.0)

    def render(q, project_dir, out, cache=None):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"RIFF")
    prev = npv.NarrationPreview(render=render, run_async=sync_async, delay_ms=0)
    for i in range(4):
        q = p.copy()
        q.timeline.voice.clips[0].start_us = i * 100_000
        prev.schedule(q, tmp_path)
        prev.flush()
    left = sorted(f.name for f in (tmp_path / "preview").glob("*.wav"))
    assert left == ["narration-3.wav", "narration-4.wav"]


# ------------------------------------------------------------------ editor
def render_stub(q, project_dir, out, cache=None):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(b"RIFF")


@pytest.fixture
def editor(qapp, qtbot, store, tmp_path, tmp_prefs):  # noqa: F811
    from src.core import takes
    from src.ui_qt.app import EditorSession
    from src.ui_qt.document import EditorDocument
    from src.ui_qt.editor_window import EditorWindow
    from src.ui_qt.theme import qss
    from tests import timeline_fixture as F
    from tests.test_qt_shell import CONFIG, fake_probe, sync_async as doc_async
    from tests.test_qt_track_headers import FakeView
    qss.apply_theme(qapp)
    proj = F.design_project()
    stand_in = tmp_path / "media" / "gmail.mp4"
    stand_in.parent.mkdir(parents=True)
    stand_in.write_bytes(b"x")
    proj.media[0].path = str(stand_in)
    session = EditorSession(store)
    session.project = proj
    pdir = Path(session.store.project_dir(proj.id))
    for t in proj.takes.values():                                      # the takes' files exist
        (pdir / t.file).parent.mkdir(parents=True, exist_ok=True)
        (pdir / t.file).write_bytes(b"RIFF")
    fake = MixMpv()
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=0)
    prev = npv.NarrationPreview(render=render_stub, run_async=sync_async, delay_ms=0)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=doc_async, save_delay_ms=0)
    w = EditorWindow(session, config=CONFIG, document=doc, player=ctl, player_view=FakeView(),
                     narration_preview=prev)
    qtbot.addWidget(w)
    fake.file_loaded()
    qapp.processEvents()
    prev.flush()
    w.fake, w.pdir, w.takes_mod = fake, pdir, takes
    return w


def test_editor_hears_the_narration_with_the_export_mix(editor):
    w, fake = editor, editor.fake
    assert w._narration_path and w._narration_path.endswith("narration-1.wav")
    assert w.player.narration_track is not None
    assert fake.lavfi_complex == pg.audio_graph(w.doc.project, 1, w.player.narration_track)
    assert "sidechaincompress" in fake.lavfi_complex


def test_track_flags_go_into_the_graph(editor):
    w, fake = editor, editor.fake
    w._on_track_flag_toggled("orig_audio", "mute", True)
    w.narration_preview.flush()
    assert "[aid1]" not in fake.lavfi_complex
    assert getattr(fake, "mute", False) is False                       # mpv itself stays unmuted
    w.doc.do(T.set_orig_duck, False, label="duck")
    w._on_track_flag_toggled("orig_audio", "mute", False)
    assert "[aid1]" in fake.lavfi_complex and "sidechaincompress" not in fake.lavfi_complex
    w._on_track_flag_toggled("voice", "mute", True)                    # narration muted: source alone
    w.narration_preview.flush()
    assert w._narration_path is None and fake.lavfi_complex == ""


def test_a_regenerated_take_is_heard_without_a_seek(editor):
    w, fake = editor, editor.fake
    w.doc.do(T.update_segment_text, "s_1", "ថ្មី", label="e")
    w.narration_preview.flush()
    first = w._narration_path
    seeks = len(fake.seeks())
    loads = len([x for x in fake.calls if x[0] == "loadfile"])
    seg = w.doc.project.segment_by_id("s_1")
    h = w.takes_mod.spec_hash(w.takes_mod.segment_spec(w.doc.project, seg))
    (w.pdir / f"audio/{h}.wav").write_bytes(b"RIFF")
    w.doc.apply_system(T.attach_take, h, T.Take(file=f"audio/{h}.wav", duration_us=2 * S))
    w.narration_preview.flush()
    assert w._narration_path != first
    assert fake.lavfi_complex.startswith(f"[aid{w.player.narration_track}]")
    assert len(fake.seeks()) == seeks
    assert len([x for x in fake.calls if x[0] == "loadfile"]) == loads    # the take alone: no reload


# ------------------------------------------------------------------ real libmpv (B2)
needs_libmpv = pytest.mark.skipif(libmpv.find_libmpv() is None, reason="libmpv not built (packaging/thirdparty)")


@needs_libmpv
@pytest.mark.media
def test_real_mpv_swaps_narration_without_moving_the_playhead(qapp, qtbot, media, tmp_path):
    from src.ui_qt.player.controller import create_mpv
    clip = str(media["clip_16x9"])
    n1, n2 = tmp_path / "narration-1.wav", tmp_path / "narration-2.wav"
    write_take(n1, 3.0, hz=500)
    write_take(n2, 3.0, hz=900)
    ctl = PlayerController(create_mpv(vo="null", ao="null"))
    p = T.new_project("g")
    try:
        ctl.set_source(clip)
        qtbot.waitUntil(lambda: ctl._file_ready, timeout=5000)
        ctl.set_narration(str(n1), lambda s, n: pg.audio_graph(p, s, n))
        assert ctl.narration_track is not None and ctl.graph
        ctl.play()
        qtbot.waitUntil(lambda: ctl.position_us > 500_000, timeout=5000)
        before = ctl.position_us
        ctl.set_narration(str(n2), lambda s, n: pg.audio_graph(p, s, n))
        qtbot.wait(300)
        after = ctl.position_us
        assert after >= before and after - before < 1_000_000       # it went on, no jump back or ahead
        assert str(n2.name) in ctl.graph or ctl.narration_track is not None
        ctl.set_narration(None)
        assert ctl.graph == ""
    finally:
        ctl.shutdown()


