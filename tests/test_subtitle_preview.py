"""P4-1: live ASS in mpv. One style model for the editor, preview and export; the preview's ASS
is the export's (linked spans, style, canvas); the controller adds the file once and reloads
it; a style change reaches mpv inside 300 ms (B3); real libmpv shows and reloads it."""
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from src.core import subtitle_style as sst  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import narration_mixer as nm  # noqa: E402
from src.services import subtitle_renderer as sr  # noqa: E402
from src.ui_qt import subtitle_preview as spv  # noqa: E402
from src.ui_qt.player.controller import PlayerController  # noqa: E402
from src.utils import libmpv  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_narration_preview import MixMpv  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import tmp_prefs  # noqa: E402,F401

S = 1_000_000


# ------------------------------------------------------------------ style model
def test_develop_editor_keys_fold_into_the_default_style_on_load():
    p = F.design_project()
    d = p.to_dict()
    d["subtitle_styles"] = {"enabled": False, "color": "cyan", "font_size": 44, "position": "top",
                            "box": True, "karaoke": False}
    q = T.Project.from_dict(d)
    st = q.subtitle_styles["default"]
    assert set(q.subtitle_styles) == {"default"}
    assert (st["highlight"], st["size_px"], st["pos"], st["box"], st["karaoke"]) == \
        ("#5EEAD4", 44, [0.5, sst.POSITION_Y["top"]], True, False)
    assert st["preset"] == "custom" and q.export["burn_subs"] is False
    assert T.Project.from_dict(q.to_dict()).subtitle_styles == q.subtitle_styles   # once only


def test_set_subtitle_style_presets_fields_and_burn_in():
    p = F.design_project()
    q = T.set_subtitle_style(p, preset="box_pill")
    assert q.subtitle_styles["default"] == sst.preset("box_pill")
    r = T.set_subtitle_style(q, size_px=60, pos=[1.4, -0.2])
    assert r.subtitle_styles["default"]["size_px"] == 60
    assert r.subtitle_styles["default"]["pos"] == [1.0, 0.0]
    assert r.subtitle_styles["default"]["preset"] == "box_pill"          # the card stays chosen
    off = T.set_subtitle_style(r, enabled=False)
    assert off.export["burn_subs"] is False and off.subtitle_styles == r.subtitle_styles
    with pytest.raises(T.TimelineError):
        T.set_subtitle_style(p, preset="nope")


def test_editing_a_migrated_v1_style_leaves_the_legacy_writer():
    from src.core.migrate_v1 import subtitle_style as v1_style
    p = F.design_project()
    p.subtitle_styles = {"default": v1_style({"studio_sub_color": "yellow"})}
    assert "WrapStyle: 2" not in sr.ass_lines(p)                        # the v1 writer
    q = T.set_subtitle_style(p, size_px=50)
    st = q.subtitle_styles["default"]
    assert st["preset"] == "custom" and "v1" not in st
    assert "WrapStyle: 2" in sr.ass_lines(q)


def test_band_and_chip_follow_the_design():
    assert sst.position_chip([0.5, 0.68]) == "Y 68% · ក្រោម"
    assert sst.position_chip([0.5, 0.58]) == "Y 58% · កណ្តាល"
    assert sst.band(0.2) == "top"


# ------------------------------------------------------------------ preview ASS = export ASS
def test_preview_lines_are_the_export_ass_with_linked_spans():
    p = F.design_project()
    lines = sr.preview_lines(p)
    q = p.copy()
    sr.apply_linked_spans(q, nm.layout(q))
    assert lines == sr.ass_lines(q)
    # a linked subtitle takes its voice clip's laid-out audio, not its stored span
    placed = {pl.segment: pl for pl in nm.layout(p) if pl.placed}
    sub = next(c for c in q.timeline.sub.clips if c.segment == "s_2")
    assert abs(sub.start_us - placed["s_2"].start_us) <= 5_000
    assert p.timeline.sub.clips[1].end_us == 19 * S                    # the project is untouched


def test_nothing_to_show_when_burn_in_is_off_or_the_track_hidden():
    p = F.design_project()
    assert sr.preview_lines(T.set_subtitle_style(p, enabled=False)) == []
    assert sr.preview_lines(T.set_track_flags(p, "sub", hidden=True)) == []
    blank = p.copy()
    for s in blank.segments:
        s.text = ""
    assert sr.preview_lines(blank) == []


def test_export_draws_the_editors_style(tmp_path):
    from src.services.studio_export import StudioExport, StudioExportRequest
    styles = {"default": sst.preset("tiktok_center")}
    req = StudioExportRequest(project_id="p1", title="t", video_path="/v.mp4", segments=[], script_text="",
                              output_video=str(tmp_path / "o.mp4"), narration_path=str(tmp_path / "n.wav"),
                              config={"studio_sub_color": "white"}, subtitle_styles=styles, burn_subs=False)
    exp = StudioExport.__new__(StudioExport)
    exp.probe_media = lambda path: {}
    project = exp.build(req, [{"start": "00:00", "end": "00:03", "text": "សួស្តី"}], 3.0)
    assert project.subtitle_styles == styles and project.export["burn_subs"] is False


# ------------------------------------------------------------------ SubtitlePreview
def test_subtitle_preview_writes_once_per_change(qapp, tmp_path):
    prev = spv.SubtitlePreview(delay_ms=0)
    got = []
    prev.ready.connect(got.append)
    p = F.design_project()
    prev.schedule(p, tmp_path)
    prev.flush()
    path = tmp_path / "preview" / spv.FILE_NAME
    assert got == [str(path)] and path.read_text(encoding="utf-8") == "\n".join(sr.preview_lines(p))
    prev.schedule(p.copy(), tmp_path)
    prev.flush()
    assert prev.writes == 1 and len(got) == 1                          # unchanged: not rewritten
    q = T.set_subtitle_style(p, size_px=64)
    prev.schedule(q, tmp_path)
    prev.flush()
    assert prev.writes == 2 and got[-1] == str(path) and "Kantumruy Pro,64," in path.read_text(encoding="utf-8")
    prev.schedule(T.set_subtitle_style(q, enabled=False), tmp_path)
    prev.flush()
    assert got[-1] is None
    assert not list((tmp_path / "preview").glob(".subtitles-*"))      # no temp files left


# ------------------------------------------------------------------ controller (fake mpv)
class SubMpv(MixMpv):
    def __init__(self):
        super().__init__()
        self.opts = {}

    def __setitem__(self, name, value):
        self.opts[name] = value

    def command(self, *args):
        super().command(*args)
        if args[0] == "sub-add":
            self.track_list.append({"id": self.next_id, "type": "sub", "external": True,
                                    "external-filename": args[1]})
            self.next_id += 1
        elif args[0] == "sub-remove":
            self.track_list = [t for t in self.track_list
                               if not (t["type"] == "sub" and t["id"] == int(args[1]))]


def loaded(qapp, fake):
    c = PlayerController(fake, tick_ms=60_000, reload_idle_ms=60_000)
    c.set_source("edl://x")
    fake.file_loaded()
    qapp.processEvents()
    return c


def test_controller_adds_the_ass_once_then_reloads_it(qapp):
    fake = SubMpv()
    c = loaded(qapp, fake)
    c.configure_subtitles("/fonts")
    assert fake.opts == {"sub-ass-shaper": "complex", "embeddedfonts": "yes", "sub-ass-override": "no",
                         "sub-fonts-dir": "/fonts"}
    c.set_subtitles("/p/preview/subtitles.ass")
    sid = c.subtitle_track
    assert ("sub-add", "/p/preview/subtitles.ass", "select", "subtitles") in fake.calls and sid is not None
    c.set_subtitles("/p/preview/subtitles.ass")
    assert ("sub-reload", str(sid)) in fake.calls and c.subtitle_track == sid and c.sub_reloads == 1
    assert len([x for x in fake.calls if x[0] == "sub-add"]) == 1
    c.set_subtitles(None)
    assert ("sub-remove", str(sid)) in fake.calls and c.subtitle_track is None
    c.shutdown()


def test_controller_re_adds_after_the_edl_reloads(qapp):
    fake = SubMpv()
    c = PlayerController(fake, tick_ms=60_000, reload_idle_ms=60_000)
    c.set_source("edl://a")
    c.set_subtitles("/p/s.ass")
    assert not any(x[0] == "sub-add" for x in fake.calls)              # waits for the file
    fake.file_loaded()
    qapp.processEvents()
    assert c.subtitle_track is not None
    c.set_source("edl://b")
    fake.track_list = [{"id": 1, "type": "video"}, {"id": 1, "type": "audio"}]
    fake.file_loaded()
    qapp.processEvents()
    assert len([x for x in fake.calls if x[0] == "sub-add"]) == 2 and c.subtitle_track is not None
    c.shutdown()


# ------------------------------------------------------------------ editor (B3)
@pytest.fixture
def editor(qapp, qtbot, store, tmp_path, tmp_prefs):  # noqa: F811
    from src.ui_qt.app import EditorSession
    from src.ui_qt.document import EditorDocument
    from src.ui_qt.editor_window import EditorWindow
    from src.ui_qt.theme import qss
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
    fake = SubMpv()
    ctl = PlayerController(fake, tick_ms=60_000, reload_idle_ms=0)
    doc = EditorDocument(session, CONFIG, probe=fake_probe, run_async=doc_async, save_delay_ms=0)
    w = EditorWindow(session, config=CONFIG, document=doc, player=ctl, player_view=FakeView())
    qtbot.addWidget(w)
    fake.file_loaded()
    qapp.processEvents()
    w.subtitle_preview.flush()
    w.fake = fake
    return w


def test_editor_shows_the_export_ass_with_the_export_fonts(editor):
    w, fake = editor, editor.fake
    assert fake.opts.get("sub-ass-shaper") == "complex" and fake.opts.get("sub-fonts-dir")
    path = Path(w.subtitle_preview.path)
    assert path.parent.name == "preview" and w.player.subtitle_track is not None
    assert path.read_text(encoding="utf-8") == "\n".join(sr.preview_lines(w.doc.project))


def test_style_change_reaches_mpv_inside_300ms(editor, qtbot):
    w, fake = editor, editor.fake
    before = w.player.sub_reloads
    t0 = time.monotonic()
    w._set_subtitle_style({"size_px": 62})
    qtbot.waitUntil(lambda: w.player.sub_reloads > before, timeout=1000)
    assert time.monotonic() - t0 < 0.3
    assert "Kantumruy Pro,62," in Path(w.subtitle_preview.path).read_text(encoding="utf-8")


def test_burn_in_off_removes_the_track(editor):
    w = editor
    w._set_subtitle_style({"enabled": False})
    w.subtitle_preview.flush()
    assert w.player.subtitle_track is None


# ------------------------------------------------------------------ real libmpv (B3)
needs_libmpv = pytest.mark.skipif(libmpv.find_libmpv() is None, reason="libmpv not built (packaging/thirdparty)")


@needs_libmpv
@pytest.mark.media
def test_real_mpv_shows_and_reloads_the_preview_ass(qapp, qtbot, media, tmp_path):
    from src.ui_qt.player.controller import create_mpv
    p = T.new_project("s")
    p.segments.append(T.Segment(id="s_1", text="សួស្តីអ្នកទាំងអស់គ្នា"))
    p.timeline.sub.clips.append(T.SubtitleClip(id="t_1", segment="s_1", start_us=0, end_us=3 * S))
    path = tmp_path / "subtitles.ass"
    spv.write_atomic(path, "\n".join(sr.preview_lines(p)))
    ctl = PlayerController(create_mpv(vo="null", ao="null"))
    try:
        ctl.configure_subtitles(str(Path("assets/fonts").resolve()))
        ctl.set_source(str(media["clip_16x9"]))
        qtbot.waitUntil(lambda: ctl._file_ready, timeout=5000)
        ctl.set_subtitles(str(path))
        assert ctl.subtitle_track is not None
        ctl.seek(1 * S)
        qtbot.waitUntil(lambda: "សួស្តី" in (ctl.mpv.sub_text or ""), timeout=3000)
        p.segments[0].text = "លាហើយ"
        spv.write_atomic(path, "\n".join(sr.preview_lines(p)))
        t0 = time.monotonic()
        ctl.set_subtitles(str(path))
        qtbot.waitUntil(lambda: "លាហើយ" in (ctl.mpv.sub_text or ""), timeout=3000)
        assert time.monotonic() - t0 < 0.3
    finally:
        ctl.shutdown()
