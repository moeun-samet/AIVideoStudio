"""P3-2: Script panel rows and pills, Script / Segment inspector sync, Enter edits and Esc
leaves, and script search (D12). T-Q12, T-Q16."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from src.core import segment_status as ss  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.ui_qt.inspector import segment as seg_insp  # noqa: E402
from src.ui_qt.panels import script as sp  # noqa: E402
from src.ui_qt.voice_jobs import VoiceJobs  # noqa: E402
from tests import timeline_fixture as F  # noqa: E402
from tests.test_progressive_generation import fake_take  # noqa: E402
from tests.test_qt_shell import store  # noqa: E402,F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401

S = 1_000_000


@pytest.fixture
def win(qapp, qtbot, store):  # noqa: F811
    w = make_window(qapp, qtbot, store, F.design_project(draft=8))
    w.rail.select("script")
    w.show_panel("script")
    qapp.processEvents()
    return w


def seg_ids(w):
    return [s.id for s in w.doc.project.segments]


def visible_rows(w):
    lw = w.script_panel.list_widget
    return [w.script_panel.rows[i].segment_id for i in range(lw.count()) if not lw.isRowHidden(i)]


# ------------------------------------------------------------------ pure helpers
def test_find_all_is_case_insensitive_and_finds_every_match():
    assert sp.find_all("Gmail and gmail.com", "GMAIL") == [(0, 5), (10, 5)]
    assert sp.find_all("សួស្តី សួស្តី", "សួស្តី") == [(0, 6), (7, 6)]
    assert sp.find_all("abc", "") == []


def test_pill_text_and_colours():
    assert sp.pill_text(ss.READY) == "រួចរាល់"
    assert sp.pill_text("generating", 0.45) == "កំពុងផលិត 45%"
    fg, bg, border = sp.pill_colors("overflow")
    assert (fg, border) == ("#FCA5A5", "#EF4444")


# ------------------------------------------------------------------ rows (T-Q12)
def test_rows_show_number_start_and_status(win):
    panel = win.script_panel
    rows = panel.rows
    assert [r.segment_id for r in rows] == seg_ids(win)
    assert [r.number for r in rows] == list(range(1, 9))
    assert rows[0].start_us == 1 * S and rows[2].start_us == 20 * S
    assert rows[F.STALE - 1].status == ss.STALE
    assert rows[F.OVERFLOWING - 1].status == "overflow"
    assert rows[7].status == ss.DRAFT
    assert rows[0].status == ss.READY
    assert panel.header.meta.text() == "8 ឃ្លា · 04:21"
    assert panel.list_widget.isVisible() and not panel.empty.isVisible()


def test_row_height_follows_the_khmer_lines(win):
    panel = win.script_panel
    from PySide6.QtWidgets import QStyleOptionViewItem
    hint = panel.delegate.sizeHint(QStyleOptionViewItem(), panel.list_widget.model().index(0, 0))
    one_line = sp.ROW_PAD_Y * 2 + sp.META_H + sp.META_GAP + sp.LINE_H
    assert one_line <= hint.height() <= one_line + sp.LINE_H + 1


def test_choosing_a_row_selects_the_segment_and_seeks(win, qtbot):
    panel = win.script_panel
    panel.list_widget.setCurrentRow(2)
    sid = seg_ids(win)[2]
    lanes = win.timeline.lanes
    assert lanes.selection == [("voice", "v_3")]
    assert lanes.playhead_us == 20 * S
    assert win.inspector_stack.isVisible()
    assert win.inspector_stack.currentWidget() is win.segment_inspector
    assert win.segment_inspector.segment_id == sid
    assert win.segment_inspector.header.title.text() == "ឃ្លា #3 (Segment)"
    assert win.segment_inspector.pill.text() == "រួចរាល់ (Ready)"
    assert win.segment_inspector.start_tile.value.text() == "00:20.00"
    assert win.segment_inspector.end_tile.value.text() == "00:32.00"
    assert win.segment_inspector.audio_tile.value.text() == "11.40s"


def test_timeline_selection_comes_back_to_the_script(win):
    lanes = win.timeline.lanes
    panel = win.script_panel
    seeks = []
    panel.segmentSelected.connect(lambda sid, us: seeks.append(sid))
    lanes.select_clip("voice", "v_5")
    assert panel.selected_id == "s_5" and panel.list_widget.currentRow() == 4
    assert win.segment_inspector.pill.text() == "ត្រូវផលិតឡើងវិញ (Stale)"
    lanes.select_clip("sub", "s_2")
    assert panel.list_widget.currentRow() == 1
    lanes.select_clip("video", "c_1")
    assert panel.selected_id is None and panel.list_widget.currentRow() == -1
    assert win.inspector_stack.currentWidget() is win.video_inspector
    assert seeks == []                                  # no echo back to the timeline


def test_editing_text_in_the_inspector_is_one_step_and_marks_stale(win, qtbot):
    win.script_panel.list_widget.setCurrentRow(0)
    insp = win.segment_inspector
    before = win.doc.project.segments[0].text
    insp.text_edit.setFocus()
    insp.text_edit.setPlainText(before + " ថ្មី")
    insp.text_edit.setPlainText(before + " ថ្មីៗ")
    assert win.doc.project.segments[0].text == before + " ថ្មីៗ"
    assert win.script_panel.rows[0].status == ss.STALE
    assert insp.pill.text() == "ត្រូវផលិតឡើងវិញ (Stale)"
    assert insp.text_edit.text() == before + " ថ្មីៗ"       # the caret's text is kept
    win.doc.undo()
    assert win.doc.project.segments[0].text == before


def test_enter_edits_and_esc_leaves(win, qtbot):
    panel = win.script_panel
    panel.list_widget.setCurrentRow(3)
    panel.list_widget.setFocus()
    qtbot.keyClick(panel.list_widget, Qt.Key.Key_Return)
    insp = win.segment_inspector
    assert insp.text_edit.hasFocus()
    assert insp.text_edit.textCursor().position() == len(insp.text_edit.text())
    qtbot.keyClick(insp.text_edit, Qt.Key.Key_Escape)
    assert panel.list_widget.hasFocus()
    assert win.doc.project.segments[3].text == F.TEXTS[3]


def test_voice_speed_and_timing_apply_to_the_segment(win):
    win.timeline.lanes.select_clip("voice", "v_2")
    insp = win.segment_inspector
    insp.voice.setCurrentIndex(insp.voice.findText(seg_insp.VOICES[1][1]))
    assert win.doc.project.segment_by_id("s_2").voice["voice_id"] == "sreymom"
    insp.speed.setValue(112)
    insp.speed.setValue(115)
    assert win.doc.project.segment_by_id("s_2").speed == 1.15
    insp.policy.button("push").click()
    assert win.doc.project.segment_by_id("s_2").timing_policy == "push"
    win.doc.undo()
    win.doc.undo()
    assert win.doc.project.segment_by_id("s_2").speed is None      # the drag was one step
    insp.voice.setCurrentIndex(0)                                   # project default
    assert win.doc.project.segment_by_id("s_2").voice is None


def test_add_selects_the_new_segment_for_typing(win):
    win.seek(40 * S)
    win.script_panel.add_btn.click()
    assert len(win.doc.project.segments) == 9
    sid = win.script_panel.selected_id
    assert sid is not None and win.doc.project.segment_by_id(sid).text == ""
    assert win.segment_inspector.segment_id == sid
    assert win.segment_inspector.header.title.text().startswith("ឃ្លា #")


def test_empty_project_shows_the_empty_note(qapp, qtbot, store):  # noqa: F811
    w = make_window(qapp, qtbot, store)
    w.rail.select("script")
    assert w.script_panel.empty.isVisibleTo(w.script_panel)
    assert not w.script_panel.list_widget.isVisibleTo(w.script_panel)


# ------------------------------------------------------------------ search (T-Q16)
def test_ctrl_f_opens_and_focuses_the_search(qapp, qtbot, store):  # noqa: F811
    w = make_window(qapp, qtbot, store, F.design_project())
    w.rail.select("media")
    w.shortcuts.trigger("search", "Ctrl+F")
    panel = w.script_panel
    assert w.rail.current == "script" and panel.isVisible()
    assert panel.search_open and panel.search_edit.hasFocus()
    assert panel.header.title.isHidden()


def test_search_filters_counts_and_jumps(win, qtbot):
    panel = win.script_panel
    stack = win.doc.stack
    undo_before = (stack.can_undo, stack.undo_label)
    panel.open_search()
    qtbot.keyClicks(panel.search_edit, "gmail")             # lines 1, 2 and 7
    assert visible_rows(win) == ["s_1", "s_2", "s_7"]
    assert panel.counter.text() == "1/3"
    qtbot.keyClick(panel.search_edit, Qt.Key.Key_Return)
    assert panel.selected_id == "s_1"
    assert win.timeline.lanes.selection == [("voice", "v_1")]
    assert win.timeline.lanes.playhead_us == 1 * S
    qtbot.keyClick(panel.search_edit, Qt.Key.Key_Return)
    assert panel.selected_id == "s_2" and panel.counter.text() == "2/3"
    assert win.timeline.lanes.playhead_us == 9 * S
    qtbot.keyClick(panel.search_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert panel.selected_id == "s_1" and panel.counter.text() == "1/3"
    qtbot.keyClick(panel.search_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert panel.selected_id == "s_7" and panel.counter.text() == "3/3"     # wraps
    assert panel.search_edit.hasFocus()                    # typing can go on
    qtbot.keyClick(panel.search_edit, Qt.Key.Key_Escape)
    assert not panel.search_open and panel.query == ""
    assert visible_rows(win) == seg_ids(win)
    assert (stack.can_undo, stack.undo_label) == undo_before


def test_search_matches_khmer_and_reports_no_match(win, qtbot):
    panel = win.script_panel
    panel.open_search()
    panel.search_edit.setText("ពាក្យសម្ងាត់")
    assert visible_rows(win) == ["s_8"]
    panel.search_edit.setText("zzz")
    assert visible_rows(win) == [] and panel.counter.text() == "0/0"
    assert panel.jump(1) is None


def test_filter_survives_an_edit(win, qtbot):
    panel = win.script_panel
    panel.open_search()
    panel.search_edit.setText("Chrome")
    assert visible_rows(win) == ["s_2"]
    win.doc.do(T.update_segment_text, "s_3", "បើក Chrome ម្តងទៀត", label="edit")
    assert visible_rows(win) == ["s_2", "s_3"]


# ------------------------------------------------------------------ regenerate
def test_regenerate_queues_the_segment_and_the_take_attaches(qapp, qtbot, store):  # noqa: F811
    jobs = VoiceJobs(render=fake_take)
    w = make_window(qapp, qtbot, store, F.design_project(draft=8), voice_jobs=jobs)
    w.timeline.lanes.select_clip("voice", "v_8")
    insp = w.segment_inspector
    assert insp.regenerate.text() == seg_insp.GENERATE_TEXT
    insp.regenerate.click()
    qtbot.waitUntil(lambda: ss.base_status(w.doc.project, "s_8") == ss.READY, timeout=5000)
    qtbot.waitUntil(lambda: w.script_panel.rows[7].status == ss.READY, timeout=2000)
    assert insp.pill.text() == "រួចរាល់ (Ready)"
    assert insp.regenerate.text() == seg_insp.REGENERATE_TEXT
