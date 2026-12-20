"""P4-2: subtitle presets and the Style inspector (design editor-06a).
T-S1 Khmer cluster-safe breaking, T-S2 an ASS snapshot per preset, T-S3 SRT and ASS share
cues, for each of the five presets; the panel, the inspector and their undo steps."""
import re

import pytest

pytest.importorskip("PySide6")

from src.core import subtitle_style as sst  # noqa: E402
from src.core import timecode  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.services import subtitle_renderer as sr  # noqa: E402
from src.services.subtitle_cues import KHMER_CLUSTER_RE  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.conftest import check_golden  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

TAG = re.compile(r"\{[^}]*\}")


def preset_project(key):
    p = F.design_project()
    p.settings["canvas"] = {"aspect": "16:9", "w": 1920, "h": 1080}
    return T.set_subtitle_style(p, preset=key)


def dialogue_lines(lines):
    """(start, end, [visible line texts]) per Dialogue."""
    out = []
    for ln in lines:
        if ln.startswith("Dialogue:"):
            f = ln.split(",", 9)
            out.append((f[1], f[2], TAG.sub("", f[9]).split("\\N")))
    return out


@pytest.mark.parametrize("key", sst.PRESET_ORDER)
def test_t_s1_lines_break_only_between_khmer_clusters(key):
    p = preset_project(key)
    st = p.subtitle_styles["default"]
    texts = {s.text.replace(" ", "") for s in p.segments}
    for _a, _b, lines in dialogue_lines(sr.ass_lines(p)):
        for line in lines:
            assert line.strip()
            clusters = KHMER_CLUSTER_RE.findall(line)
            assert "".join(clusters) == line                        # the line is whole clusters
        joined = "".join(lines).replace(" ", "")
        assert any(joined in t for t in texts)                       # nothing lost or doubled
        assert all(len(ln) <= st["max_chars"] or " " not in ln for ln in lines)


@pytest.mark.parametrize("key", sst.PRESET_ORDER)
def test_t_s2_ass_snapshot_per_preset(key):
    check_golden(f"ass_preset_{key}.ass", "\n".join(sr.ass_lines(preset_project(key))))


@pytest.mark.parametrize("key", sst.PRESET_ORDER)
def test_t_s3_srt_and_ass_share_cues(key):
    p = preset_project(key)
    cues = sr.project_cues(p)
    spans = sorted({(a, b) for a, b, _ in dialogue_lines(sr.ass_lines(p))})
    for cue in cues:
        start, end = sr.format_ass_time(cue.start_s), sr.format_ass_time(cue.end_s)
        inside = [s for s in spans if s[0] >= start and s[1] <= end]
        assert inside and inside[0][0] == start and inside[-1][1] == end
    srt = sr.srt_lines(cues)
    assert sum(1 for ln in srt if "-->" in ln) == len(cues)


def test_presets_differ_as_drawn():
    box, center, karaoke = sst.preset("box_pill"), sst.preset("tiktok_center"), sst.preset("karaoke")
    assert box["box"] and not box["outline"] and not box["karaoke"]
    assert sst.band(center["pos"][1]) == "center" and center["size_px"] > sst.preset("clean")["size_px"]
    assert karaoke["karaoke"] and karaoke["highlight"] == "#22C55E"
    lines = sr.ass_lines(preset_project("box_pill"))
    style = next(ln for ln in lines if ln.startswith("Style: Default"))
    assert style.split(",")[15] == "3"                               # BorderStyle 3: an opaque box


# ------------------------------------------------------------------ editor
@pytest.fixture
def win(qapp, qtbot, store):  # noqa: F811
    w = make_window(qapp, qtbot, store, F.design_project())
    w.rail.select("subtitle")
    w.show_panel("subtitle")
    return w


def test_rail_has_the_subtitle_tab_and_the_style_inspector_shows_with_it(win):
    assert list(win.rail.tabs)[:6] == ["media", "script", "ai", "voice", "subtitle", "edit"]
    assert win.left.currentWidget() is win.subtitle_panel
    assert not win.inspector_stack.isHidden() and win.inspector_stack.currentWidget() is win.style_inspector
    win.timeline.lanes.select_clip("sub", "s_3")
    win._sync_inspector()
    assert win.inspector_stack.currentWidget() is win.style_inspector  # a subtitle: still the style
    win.timeline.lanes.select_clip("voice", "v_3")
    win._sync_inspector()
    assert win.inspector_stack.currentWidget() is win.segment_inspector
    win.timeline.lanes.set_selection([])
    win.show_panel("media")
    assert win.inspector_stack.isHidden()


def test_preset_card_is_one_undo_step(win):
    before = win.doc.project.to_dict()
    win.subtitle_panel.cards["tiktok_center"].click()
    assert win.doc.project.subtitle_styles["default"] == sst.preset("tiktok_center")
    assert win.subtitle_panel.chosen == "tiktok_center"
    assert win.style_inspector.position_buttons["center"].isChecked()
    win.doc.undo()
    assert win.doc.project.to_dict() == before


def test_inspector_controls_edit_the_style_and_drags_merge(win):
    si = win.style_inspector
    depth = len(win.doc.stack._steps)
    for v in (50, 54, 60):                                           # a slider drag
        si.size.setValue(v)
    assert win.doc.project.subtitle_styles["default"]["size_px"] == 60
    assert len(win.doc.stack._steps) == depth + 1
    si.chars.setValue(24)
    si.colors.swatches[1].click()
    si.highlights.swatches[2].click()
    si.box.setChecked(True)
    si.box_pct.setValue(55)
    si.outline.setChecked(False)
    si.position_buttons["top"].click()
    st = win.doc.project.subtitle_styles["default"]
    assert (st["max_chars"], st["color"], st["highlight"], st["box"], st["box_opacity"], st["outline"]) == \
        (24, "#FFD60A", "#22C55E", True, 0.55, False)
    assert st["pos"] == [0.5, sst.POSITION_Y["top"]] and si.xy.text() == "50% / 20%"
    assert len(win.doc.stack._steps) == depth + 8
    win.doc.undo()
    assert win.doc.project.subtitle_styles["default"]["pos"][1] == 0.68


def test_burn_switch_and_srt_button(win):
    win.subtitle_panel.burn_chk.setChecked(False)
    assert win.doc.project.export["burn_subs"] is False
    win.doc.undo()
    assert win.subtitle_panel.burn_chk.isChecked()
    assert win.subtitle_panel.srt_btn.isEnabled()
