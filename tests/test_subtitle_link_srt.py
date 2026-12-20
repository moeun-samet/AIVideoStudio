"""P4-4: unlink a subtitle's timing and text from its segment; SRT import and export over the
burned-in cues (T-S4: SRT round-trips)."""
import pytest

pytest.importorskip("PySide6")

from src.core import timeline as T  # noqa: E402
from src.services import narration_mixer as nm  # noqa: E402
from src.services import subtitle_renderer as sr  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = 1_000_000


def sub(p, sid):
    return next(c for c in p.timeline.sub.clips if c.segment == sid)


# ------------------------------------------------------------------ T-S4 SRT
def test_t_s4_srt_round_trips_through_import():
    p = F.design_project()
    first = "\n".join(sr.export_srt_lines(p))
    q = T.import_srt(p, sr.parse_srt(first))
    assert "\n".join(sr.export_srt_lines(q)) == first
    assert all(not c.linked for c in q.timeline.sub.clips)            # the SRT's times are kept
    r = T.import_srt(q, sr.parse_srt("\n".join(sr.export_srt_lines(q))))
    assert [s.text for s in r.segments] == [s.text for s in q.segments]


def test_exported_srt_has_the_burned_in_cues():
    p = F.design_project()
    cues = sr.parse_srt("\n".join(sr.export_srt_lines(p)))
    q = p.copy()
    sr.apply_linked_spans(q, nm.layout(q))
    assert [(a, b) for a, b, _ in cues] == [(round(c.start_s * 1000) * 1000, round(c.end_s * 1000) * 1000)
                                            for c in sr.project_cues(q)]


def test_import_reuses_takes_and_rejects_empty_files():
    p = F.design_project()
    text = p.segment_by_id("s_1").text
    q = T.import_srt(p, [(1 * S, 7 * S, text), (9 * S, 12 * S, "ថ្មី\nបន្ទាត់ពីរ")])
    assert [s.text for s in q.segments] == [text, "ថ្មី បន្ទាត់ពីរ"]
    first = q.timeline.voice.clips[0]
    assert first.take == next(c for c in p.timeline.voice.clips if c.segment == "s_1").take
    assert (sub(q, q.segments[1].id).start_us, sub(q, q.segments[1].id).end_us) == (9 * S, 12 * S)
    with pytest.raises(T.TimelineError):
        T.import_srt(p, [])


# ------------------------------------------------------------------ unlink
def test_unlinked_timing_is_frozen_and_ignores_the_voice():
    p = F.design_project()
    q = T.set_subtitle_link(p, "s_2", timing=False, span=(10 * S, 15 * S))
    assert not sub(q, "s_2").linked and (sub(q, "s_2").start_us, sub(q, "s_2").end_us) == (10 * S, 15 * S)
    r = q.copy()
    sr.apply_linked_spans(r, nm.layout(r))
    assert (sub(r, "s_2").start_us, sub(r, "s_2").end_us) == (10 * S, 15 * S)
    back = T.set_subtitle_link(q, "s_2", timing=True)
    assert sub(back, "s_2").linked


def test_unlinked_text_is_its_own_and_the_narration_keeps_its_text():
    p = F.design_project()
    q = T.set_subtitle_link(p, "s_3", text=False)
    assert sub(q, "s_3").text_override == p.segment_by_id("s_3").text
    r = T.set_subtitle_text(q, "s_3", "អក្សររត់ខ្លី")
    assert r.segment_by_id("s_3").text == p.segment_by_id("s_3").text     # the voice is unchanged
    assert any("អក្សររត់ខ្លី" in ln for ln in sr.ass_lines(r))
    assert T.set_subtitle_link(r, "s_3", text=True).timeline.sub.clips[2].text_override is None


# ------------------------------------------------------------------ editor
@pytest.fixture
def win(qapp, qtbot, store):  # noqa: F811
    return make_window(qapp, qtbot, store, F.design_project())


def _acts(menu):
    return {a.text(): a for a in menu.actions() if a.text()}


def test_script_menu_unlinks_timing_where_it_is_shown(win):
    from src.ui_qt.panels import script as sp
    shown = win._laid_out_span("s_2")
    _acts(win.script_panel.context_menu("s_2"))[sp.MENU_UNLINK_TIMING].trigger()
    c = sub(win.doc.project, "s_2")
    assert not c.linked and (c.start_us, c.end_us) == shown
    assert sp.MENU_LINK_TIMING in _acts(win.script_panel.context_menu("s_2"))
    win.doc.undo()
    assert sub(win.doc.project, "s_2").linked


def test_unlinked_text_is_edited_in_the_segment_inspector(win):
    from src.ui_qt.panels import script as sp
    _acts(win.script_panel.context_menu("s_3"))[sp.MENU_UNLINK_TEXT].trigger()
    si = win.segment_inspector
    assert si.segment_id == "s_3" and not si.sub_text_box.isHidden()
    si.sub_text_edit.setPlainText("ខ្លី")
    assert sub(win.doc.project, "s_3").text_override == "ខ្លី"
    assert win.doc.project.segment_by_id("s_3").text != "ខ្លី"
    _acts(win.script_panel.context_menu("s_3"))[sp.MENU_LINK_TEXT].trigger()
    assert sub(win.doc.project, "s_3").text_override is None


def test_import_and_export_srt_from_the_editor(win, tmp_path, monkeypatch):
    path = tmp_path / "in.srt"
    path.write_text("1\n00:00:01,000 --> 00:00:03,500\nសួស្តី\n\n2\n00:00:04,000 --> 00:00:06,000\nលាហើយ\n",
                    encoding="utf-8-sig")
    assert win._import_srt(str(path))
    assert [s.text for s in win.doc.project.segments] == ["សួស្តី", "លាហើយ"]
    out = tmp_path / "out.srt"
    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(win, "_show_dialog", lambda *a, **k: None)
    win._export_srt()
    assert sr.parse_srt(out.read_text(encoding="utf-8")) == sr.parse_srt(path.read_text(encoding="utf-8-sig"))
    win.doc.undo()
    assert len(win.doc.project.segments) == 8
    assert win.subtitle_panel.import_btn.isEnabled()
