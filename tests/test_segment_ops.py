"""T-T7: segment split, merge, insert and delete (P3-6). Each is one pure op, one undo step,
and re-uses a take the project already has whenever a segment's spec hash matches one."""
import pytest

from src.core import segment_status as ss
from src.core import takes
from src.core import timeline as T
from src.core.commands import UndoStack
from tests.test_qt_shell import store  # noqa: F401
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: F401
from tests.timeline_fixture import S, design_project


def _spec(p, sid):
    return takes.spec_hash(takes.segment_spec(p, p.segment_by_id(sid)))


def _voice(p, sid):
    return next(c for c in p.timeline.voice.clips if c.segment == sid)


def _sub(p, sid):
    return next(c for c in p.timeline.sub.clips if c.segment == sid)


def _add_take(p, sid, dur_s=2.0):
    h = _spec(p, sid)
    p.takes[h] = T.Take(file=f"audio/{h}.wav", duration_us=int(dur_s * S))
    return h


def test_split_puts_the_second_half_right_after_with_the_same_voice_settings():
    p = design_project()
    p.segments[1].speed, p.segments[1].timing_policy = 1.2, "push"
    q = T.split_segment(p, "s_2", text_pos=p.segments[1].text.index(" ហើយ"))
    ids = [s.id for s in q.segments]
    assert len(ids) == 9
    new_id = ids[2]
    assert ids[:2] == ["s_1", "s_2"] and ids[3] == "s_3"
    left, right = q.segment_by_id("s_2"), q.segment_by_id(new_id)
    assert left.text.endswith("Chrome") and right.text.startswith("ហើយ")
    assert (right.speed, right.timing_policy) == (1.2, "push")
    # time split in proportion to the text, inside the original subtitle span (9 s - 19 s)
    cut = _sub(q, "s_2").end_us
    assert 9 * S < cut < 19 * S
    assert _sub(q, new_id).start_us == cut == _voice(q, new_id).start_us
    assert _sub(q, new_id).end_us == 19 * S
    assert right.anchor is not None and right.anchor.media == "m_1"
    assert p.segment_by_id("s_2").text != left.text  # pure: the input is untouched


def test_split_at_a_time_clamps_inside_the_span_and_refuses_an_empty_half():
    p = design_project()
    q = T.split_segment(p, "s_2", text_pos=10, at_us=100 * S)
    assert _sub(q, "s_2").end_us == 19 * S - T.MIN_SEGMENT_US
    with pytest.raises(T.TimelineError):
        T.split_segment(p, "s_2", text_pos=0)


def test_split_halves_need_voice_and_split_then_merge_gets_the_original_take_back():
    p = design_project()
    original = _voice(p, "s_2").take
    q = T.split_segment(p, "s_2")
    new_id = q.segments[2].id
    assert set(ss.needs_voice(q)) >= {"s_2", new_id}
    r = T.merge_segments(q, "s_2")
    assert r.segment_by_id("s_2").text == p.segment_by_id("s_2").text
    assert _voice(r, "s_2").take == original
    assert ss.base_status(r, "s_2") == "ready"
    assert [s.id for s in r.segments] == [s.id for s in p.segments]
    assert _sub(r, "s_2").end_us == 19 * S


def test_split_without_a_space_merges_back_without_one():
    p = design_project()
    text = p.segment_by_id("s_3").text
    q = T.split_segment(p, "s_3", text_pos=7)  # in the middle of a Khmer word
    r = T.merge_segments(q, "s_3")
    assert r.segment_by_id("s_3").text == text
    assert _voice(r, "s_3").take == _voice(p, "s_3").take


def test_split_reuses_takes_that_already_exist_for_each_half():
    p = design_project()
    q = T.split_segment(p, "s_2")
    new_id = q.segments[2].id
    left_h, right_h = _add_take(q, "s_2"), _add_take(q, new_id)
    # do the same split again on the original: both halves get the takes straight away
    p.takes.update({left_h: q.takes[left_h], right_h: q.takes[right_h]})
    r = T.split_segment(p, "s_2")
    assert _voice(r, "s_2").take == left_h
    assert _voice(r, r.segments[2].id).take == right_h
    assert ss.base_status(r, "s_2") == ss.base_status(r, r.segments[2].id) == "ready"


def test_merge_joins_neighbours_only_and_extends_the_subtitle():
    p = design_project()
    q = T.merge_segments(p, "s_4")
    assert [s.id for s in q.segments] == ["s_1", "s_2", "s_3", "s_4", "s_6", "s_7", "s_8"]
    assert q.segment_by_id("s_4").text.startswith(p.segment_by_id("s_4").text)
    assert q.segment_by_id("s_4").text.endswith(p.segment_by_id("s_5").text)
    assert (_sub(q, "s_4").start_us, _sub(q, "s_4").end_us) == (33 * S, 57 * S)
    assert not any(c.segment == "s_5" for c in q.timeline.voice.clips + q.timeline.sub.clips)
    assert ss.base_status(q, "s_4") == "stale"  # the joined text has no take yet
    with pytest.raises(T.TimelineError):
        T.merge_segments(p, "s_8")
    with pytest.raises(T.TimelineError):
        T.merge_segments(p, "s_1", "s_3")


def test_insert_goes_in_time_order_and_fills_the_gap_up_to_the_next_line():
    p = design_project()
    q = T.insert_segment(p, 30 * S, "ថ្មី")
    ids = [s.id for s in q.segments]
    new_id = ids[3]
    assert ids[:3] == ["s_1", "s_2", "s_3"] and ids[4] == "s_4"
    assert (_sub(q, new_id).start_us, _sub(q, new_id).end_us) == (30 * S, 33 * S)
    assert _voice(q, new_id).start_us == 30 * S and _voice(q, new_id).take is None
    first = T.insert_segment(p, 0)
    assert first.segments[0].id not in {s.id for s in p.segments}
    assert _sub(first, first.segments[0].id).end_us == 1 * S
    last = T.insert_segment(p, 95 * S)
    assert last.segments[-1].id not in {s.id for s in p.segments}
    assert _sub(last, last.segments[-1].id).end_us == 99 * S


def test_insert_reuses_a_take_for_text_the_project_already_voiced():
    p = design_project()
    q = T.delete_segment(p, "s_2")
    r = T.insert_segment(q, 9 * S, p.segment_by_id("s_2").text)
    new_id = r.segments[1].id
    assert _voice(r, new_id).take == _voice(p, "s_2").take
    assert ss.base_status(r, new_id) == "ready"


def test_each_op_is_one_undo_step():
    p = design_project()
    stack = UndoStack(p)
    for fn, args in ((T.split_segment, ("s_2",)), (T.merge_segments, ("s_4",)),
                     (T.insert_segment, (30 * S,)), (T.delete_segment, ("s_7",))):
        before = stack.current.to_dict()
        stack.do(fn, *args, label=fn.__name__)
        assert stack.current.to_dict() != before
        stack.undo()
        assert stack.current.to_dict() == before
        stack.redo()


# ------------------------------------------------------------------ editor (Script row menu, inspector)
@pytest.fixture
def win(qapp, qtbot, store):  # noqa: F811
    return make_window(qapp, qtbot, store, design_project())


def _menu_actions(menu):
    return {a.text(): a for a in menu.actions() if a.text()}


def test_script_row_menu_offers_insert_split_merge_delete(win):
    from src.ui_qt.panels import script as sp
    menu = win.script_panel.context_menu("s_2")
    acts = _menu_actions(menu)
    assert list(acts) == [sp.MENU_INSERT_ABOVE, sp.MENU_INSERT_BELOW, sp.MENU_SPLIT, sp.MENU_MERGE,
                          sp.MENU_UNLINK_TIMING, sp.MENU_UNLINK_TEXT, sp.MENU_DELETE]
    assert acts[sp.MENU_MERGE].isEnabled()
    assert not _menu_actions(win.script_panel.context_menu("s_8"))[sp.MENU_MERGE].isEnabled()


def test_split_at_playhead_then_merge_from_the_script_menu_round_trips_with_undo(win):
    from src.ui_qt.panels import script as sp
    original = win.doc.project.to_dict()
    take = _voice(win.doc.project, "s_2").take
    win.timeline.lanes.playhead_us = 12 * S
    _menu_actions(win.script_panel.context_menu("s_2"))[sp.MENU_SPLIT].trigger()
    p = win.doc.project
    assert len(p.segments) == 9 and _sub(p, "s_2").end_us == 12 * S
    new_id = p.segments[2].id
    assert win._selected_segment_id() == new_id
    assert win.script_panel.selected_id == new_id
    _menu_actions(win.script_panel.context_menu("s_2"))[sp.MENU_MERGE].trigger()
    p = win.doc.project
    assert [s.id for s in p.segments] == [f"s_{i}" for i in range(1, 9)]
    assert p.segment_by_id("s_2").text == original["segments"][1]["text"]
    assert _voice(p, "s_2").take == take
    win.doc.undo()
    win.doc.undo()
    assert win.doc.project.to_dict() == original


def test_insert_above_and_below_put_the_row_next_to_it_and_select_it(win):
    from src.ui_qt.panels import script as sp
    _menu_actions(win.script_panel.context_menu("s_3"))[sp.MENU_INSERT_BELOW].trigger()
    p = win.doc.project
    below = p.segments[3].id
    assert below not in {f"s_{i}" for i in range(1, 9)}
    assert (_sub(p, below).start_us, _sub(p, below).end_us) == (32 * S, 33 * S)
    assert win._selected_segment_id() == below
    _menu_actions(win.script_panel.context_menu("s_2"))[sp.MENU_INSERT_ABOVE].trigger()
    p = win.doc.project
    above = p.segments[1].id
    assert (_sub(p, above).start_us, _sub(p, above).end_us) == (8 * S, 9 * S)
    assert [s.id for s in p.segments][2] == "s_2"


def test_inspector_split_here_splits_at_the_caret(win):
    from src.ui_qt.inspector import segment as seg_insp
    win._select_segment_on_timeline("s_2")
    si = win.segment_inspector
    assert si.segment_id == "s_2"
    text = si.text_edit.toPlainText()
    pos = text.index(" ហើយ")
    cur = si.text_edit.textCursor()
    cur.setPosition(pos)
    si.text_edit.setTextCursor(cur)
    acts = _menu_actions(si.text_menu())
    assert acts[seg_insp.SPLIT_HERE_TEXT].isEnabled()
    acts[seg_insp.SPLIT_HERE_TEXT].trigger()
    p = win.doc.project
    assert p.segment_by_id("s_2").text == text[:pos]
    assert p.segments[2].text == text[pos:].strip()
    cur.setPosition(0)
    win._select_segment_on_timeline("s_2")
    si.text_edit.setTextCursor(cur)
    assert not _menu_actions(si.text_menu())[seg_insp.SPLIT_HERE_TEXT].isEnabled()
