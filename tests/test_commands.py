"""
P0-4: undo/redo (src/core/commands.py).
T-U1 round trips · T-U2 coalescing · T-U3 limit · T-U4 clean index,
plus system updates that survive undo, macros, diff/patch and take references.
"""
import copy
import json
import random

import pytest

from src.core import commands as C
from src.core import timeline as T
from src.core.timeline import Take, TimelineError
from tests.test_timeline import S, make_project, voice


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def tick(self, s=0.1):
        self.t += s


def dump(p):
    return json.dumps(p.to_dict(), sort_keys=True, ensure_ascii=False)


def set_text(p, sid, text):
    q = p.copy()
    q.segment_by_id(sid).text = text
    return q


def set_gain(p, gain):
    q = p.copy()
    q.timeline.track("orig_audio").gain = gain
    return q


# ---------------------------------------------------------------- diff / patch
@pytest.mark.parametrize("before, after", [
    ({"a": 1}, {"a": 2}),
    ({"a": 1}, {"b": 1}),
    ({"a": [1, 2]}, {"a": [1, 2, 3]}),
    ({"a": [{"id": "x", "v": 1}, {"id": "y", "v": 2}]}, {"a": [{"id": "y", "v": 3}, {"id": "z", "v": 0}]}),
    ({"a": []}, {"a": [{"id": "x"}]}),
    ({"a": [{"id": "x"}]}, {"a": []}),
    ({"a": None}, {"a": {"b": 1}}),
    ({"a": {"b": {"c": 1}}}, {"a": {"b": {"c": 1, "d": [1]}}}),
])
def test_diff_apply_revert(before, after):
    ops = C.diff(before, after)
    assert C.apply_ops(copy.deepcopy(before), ops) == after
    assert C.revert_ops(copy.deepcopy(after), ops) == before


def test_keyed_lists_diff_by_id():
    before = {"clips": [{"id": "a", "t": 1}, {"id": "b", "t": 2}]}
    after = {"clips": [{"id": "a", "t": 1}, {"id": "b", "t": 5}]}
    (op,) = C.diff(before, after)
    assert op.path == ("clips", C.IdRef("b"), "t")


# ---------------------------------------------------------------- T-U1 round trips
EDITS = [
    lambda p, r: T.split_video(p, r.randrange(1, T.timeline_length(p) - 1)),
    lambda p, r: T.ripple_delete(p, *sorted(r.sample(range(0, T.timeline_length(p)), 2))),
    lambda p, r: T.move_voice(p, r.choice(p.timeline.voice.clips).id, r.randrange(0, 50 * S)),
    lambda p, r: T.insert_gap(p, r.randrange(0, T.timeline_length(p)), r.randrange(1, 5) * S),
    lambda p, r: set_text(p, r.choice(p.segments).id, f"text {r.random():.3f}"),
    lambda p, r: set_gain(p, round(r.random(), 2)),
]


@pytest.mark.parametrize("seed", range(8))
def test_random_edits_undo_and_redo_exactly(seed):
    rnd = random.Random(seed)
    stack = C.UndoStack(make_project())
    states = [dump(stack.current)]
    while len(states) < 25:
        try:
            new = rnd.choice(EDITS)(stack.current, rnd)
        except (TimelineError, ValueError):
            continue
        if stack.push(new, label="edit"):
            states.append(dump(stack.current))
            assert T.validate(stack.current) == []
    for expected in reversed(states[:-1]):
        stack.undo()
        assert dump(stack.current) == expected
    assert not stack.can_undo
    for expected in states[1:]:
        stack.redo()
        assert dump(stack.current) == expected
    assert not stack.can_redo


def test_labels_and_noop_pushes():
    stack = C.UndoStack(make_project())
    assert not stack.push(stack.current.copy(), label="nothing")
    stack.do(T.split_video, 10 * S, label="Split")
    assert stack.undo_label == "Split" and stack.redo_label == ""
    stack.undo()
    assert stack.redo_label == "Split" and stack.undo_label == ""


def test_failed_edit_changes_nothing():
    stack = C.UndoStack(make_project())
    before = dump(stack.current)
    with pytest.raises(TimelineError):
        stack.do(T.split_video, 99 * S, label="Split")
    assert dump(stack.current) == before and len(stack) == 0


def test_new_edit_drops_the_redo_branch():
    stack = C.UndoStack(make_project())
    stack.do(T.split_video, 10 * S, label="a")
    stack.do(T.split_video, 20 * S, label="b")
    stack.undo()
    stack.do(set_text, "s_1", "new", label="c")
    assert not stack.can_redo and len(stack) == 2 and stack.undo_label == "c"


# ---------------------------------------------------------------- T-U2 coalescing
def test_typing_coalesces_into_one_step():
    clock = Clock()
    stack = C.UndoStack(make_project(), clock=clock)
    for i, text in enumerate(["s", "su", "sua", "suas"]):
        clock.tick(0.3)
        stack.do(set_text, "s_1", text, label="Edit text", coalesce_key=("text", "s_1"))
    assert len(stack) == 1 and stack.current.segment_by_id("s_1").text == "suas"
    stack.undo()
    assert stack.current.segment_by_id("s_1").text == "line 1"


@pytest.mark.parametrize("breaker", ["pause", "other_key", "undo", "save", "other_edit"])
def test_coalescing_stops(breaker):
    clock = Clock()
    stack = C.UndoStack(make_project(), clock=clock)
    stack.do(set_gain, 0.2, label="Gain", coalesce_key="gain")
    clock.tick(0.2)
    key = "gain"
    if breaker == "pause":
        clock.tick(C.COALESCE_WINDOW_S + 0.1)
    elif breaker == "other_key":
        key = "gain2"
    elif breaker == "undo":
        stack.undo()
        stack.redo()
    elif breaker == "save":
        stack.set_clean()
    elif breaker == "other_edit":
        stack.do(set_text, "s_1", "x", label="Text")
    stack.do(set_gain, 0.3, label="Gain", coalesce_key=key)
    assert len(stack) == 2 if breaker != "other_edit" else len(stack) == 3


def test_coalesced_edits_that_cancel_out_leave_no_step():
    clock = Clock()
    stack = C.UndoStack(make_project(), clock=clock)
    stack.do(set_gain, 0.5, label="Gain", coalesce_key="gain")
    clock.tick()
    stack.do(set_gain, 0.15, label="Gain", coalesce_key="gain")
    assert len(stack) == 0 and not stack.can_undo


# ---------------------------------------------------------------- T-U3 limit
def test_stack_keeps_at_most_the_limit():
    stack = C.UndoStack(make_project(), limit=200)
    for i in range(205):
        stack.do(set_text, "s_1", f"v{i}", label=f"e{i}")
    assert len(stack) == 200
    for _ in range(200):
        assert stack.undo() is not None
    assert not stack.can_undo
    assert stack.current.segment_by_id("s_1").text == "v4"


# ---------------------------------------------------------------- T-U4 clean index
def test_clean_index_follows_undo_and_redo():
    stack = C.UndoStack(make_project())
    assert stack.is_clean
    stack.do(set_text, "s_1", "a", label="a")
    assert not stack.is_clean
    stack.set_clean()
    stack.do(set_text, "s_1", "b", label="b")
    assert not stack.is_clean
    stack.undo()
    assert stack.is_clean
    stack.undo()
    assert not stack.is_clean
    stack.redo()
    assert stack.is_clean


def test_clean_state_lost_when_its_branch_is_dropped():
    stack = C.UndoStack(make_project())
    stack.do(set_text, "s_1", "a", label="a")
    stack.set_clean()
    stack.undo()
    stack.do(set_text, "s_1", "b", label="b")
    for _ in range(3):
        assert not stack.is_clean
        stack.undo()


def test_clean_state_lost_when_it_falls_off_the_limit():
    stack = C.UndoStack(make_project(), limit=3)
    stack.set_clean()
    for i in range(5):
        stack.do(set_text, "s_1", f"v{i}", label="e")
    while stack.undo():
        assert not stack.is_clean


# ---------------------------------------------------------------- system updates, macros
def test_system_update_survives_undo_of_another_edit():
    stack = C.UndoStack(make_project())
    stack.do(set_text, "s_1", "edited", label="Text")
    ready = stack.current.copy()
    ready.takes["abc"] = Take(file="audio/abc.wav", duration_us=2 * S)
    voice(ready, "s_2").take = "abc"
    stack.apply_system(ready)
    stack.undo()
    assert stack.current.segment_by_id("s_1").text == "line 1"
    assert voice(stack.current, "s_2").take == "abc" and "abc" in stack.current.takes
    stack.redo()
    assert voice(stack.current, "s_2").take == "abc"


def test_macro_is_one_step_and_rolls_back_on_error():
    stack = C.UndoStack(make_project())
    with stack.macro("Split twice"):
        stack.do(T.split_video, 10 * S, label="a")
        stack.do(T.split_video, 20 * S, label="b")
    assert len(stack) == 1 and stack.undo_label == "Split twice"
    assert len(stack.current.timeline.video.clips) == 3
    before = dump(stack.current)
    with pytest.raises(TimelineError):
        with stack.macro("Bad"):
            stack.do(T.split_video, 30 * S, label="c")
            stack.do(T.split_video, 99 * S, label="d")
    assert dump(stack.current) == before and len(stack) == 1


def test_listeners_hear_every_change():
    stack = C.UndoStack(make_project())
    events = []
    stack.subscribe(lambda e, s: events.append(e))
    stack.do(set_text, "s_1", "a", label="a")
    stack.undo()
    stack.redo()
    stack.apply_system(stack.current)
    stack.set_clean()
    assert events == ["push", "undo", "redo", "system", "clean"]


def test_referenced_takes_include_undo_history():
    stack = C.UndoStack(make_project())

    def give_take(p, sid, h):
        q = p.copy()
        q.takes[h] = Take(file=f"audio/{h}.wav", duration_us=S)
        voice(q, sid).take = h
        return q

    def drop_take(p, sid, h):
        q = p.copy()
        voice(q, sid).take = None
        del q.takes[h]
        return q

    stack.do(give_take, "s_1", "h1", label="a")
    stack.do(drop_take, "s_1", "h1", label="b")
    stack.do(give_take, "s_2", "h2", label="c")
    assert stack.referenced_takes() == {"h1", "h2"}
