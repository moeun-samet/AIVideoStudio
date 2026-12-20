"""
Undo/redo for the v2 project (plan 2.1, 2.2; P0-4).

Edits are pure functions Project -> Project (core/timeline.py). The UndoStack holds the
current Project and, for each step, a PatchCommand: the difference between the project's
JSON form before and after. Patches keep 200 steps small, and lists of items that carry an
"id" are compared by id, so a system update (a take becoming ready, peaks arriving) to one
clip survives undoing an unrelated edit.

    stack = UndoStack(project)
    stack.do(timeline.split_video, t_us, label="Split")
    stack.do(set_text, "s_3", "...", label="Edit text", coalesce_key=("text", "s_3"))
    with stack.macro("Delete and close gap"):
        stack.do(...); stack.do(...)
    stack.undo(); stack.redo()
    stack.apply_system(new_project)   # not undoable (results from background jobs)
    stack.set_clean(); stack.is_clean # saved state

Rules:
- Only the GUI thread calls the stack (single writer, plan 2.2).
- Coalescing: a push with the same `coalesce_key` as the top step, within COALESCE_WINDOW_S of
  it, extends that step instead of adding one (typing, slider drags). Never across the
  saved state, an undo or a macro boundary.
- The stack keeps at most `limit` steps (200); the oldest fall off.
"""
from __future__ import annotations

import copy
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from src.core.timeline import Project, TimelineError

COALESCE_WINDOW_S = 1.0
DEFAULT_LIMIT = 200

_MISSING = object()  # a dict key that does not exist on one side


class IdRef(tuple):
    """Path element that selects the list item whose "id" equals the value."""

    def __new__(cls, item_id: str):
        return super().__new__(cls, (item_id,))

    @property
    def id(self) -> str:
        return self[0]

    def __repr__(self) -> str:
        return f"#{self[0]}"


# ------------------------------------------------------------------ diff / patch
@dataclass
class Op:
    """One change at `path`. kind 'set': old -> new value (either may be _MISSING for a dict
    key that is added or removed). kind 'order': a keyed list changes its ids; `old`/`new`
    are (ids, {id: item}) for the items only that side has."""
    kind: str
    path: Tuple[Any, ...]
    old: Any
    new: Any


def _cp(value: Any) -> Any:
    """Deep copy, except the _MISSING sentinel, which must stay the same object."""
    return value if value is _MISSING else copy.deepcopy(value)


def _keyed(lst: List[Any]) -> bool:
    if not lst or not all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in lst):
        return False
    ids = [x["id"] for x in lst]
    return len(set(ids)) == len(ids)


def diff(before: Any, after: Any, path: Tuple[Any, ...] = ()) -> List[Op]:
    """Ops that turn `before` into `after` (JSON-like values)."""
    if type(before) is not type(after):
        return [Op("set", path, _cp(before), _cp(after))]
    if isinstance(before, dict):
        ops: List[Op] = []
        for k in before.keys() | after.keys():
            b, a = before.get(k, _MISSING), after.get(k, _MISSING)
            if b is _MISSING or a is _MISSING:
                ops.append(Op("set", path + (k,), _cp(b), _cp(a)))
            elif b != a:
                ops += diff(b, a, path + (k,))
        return ops
    if isinstance(before, list):
        if before == after:
            return []
        if _keyed(before) and _keyed(after) or (_keyed(before) and not after) or (not before and _keyed(after)):
            b_ids, a_ids = [x["id"] for x in before], [x["id"] for x in after]
            b_map, a_map = {x["id"]: x for x in before}, {x["id"]: x for x in after}
            ops = []
            if b_ids != a_ids:
                gone = {i: _cp(b_map[i]) for i in b_ids if i not in a_map}
                added = {i: _cp(a_map[i]) for i in a_ids if i not in b_map}
                ops.append(Op("order", path, (b_ids, gone), (a_ids, added)))
            for i in a_ids:
                if i in b_map and b_map[i] != a_map[i]:
                    ops += diff(b_map[i], a_map[i], path + (IdRef(i),))
            return ops
        if len(before) == len(after):
            ops = []
            for idx, (b, a) in enumerate(zip(before, after)):
                if b != a:
                    ops += diff(b, a, path + (idx,))
            return ops
        return [Op("set", path, _cp(before), _cp(after))]
    if before != after:
        return [Op("set", path, _cp(before), _cp(after))]
    return []


def _step(container: Any, key: Any) -> Any:
    if isinstance(key, IdRef):
        for item in container:
            if item.get("id") == key.id:
                return item
        raise KeyError(f"no item {key.id!r}")
    return container[key]


def _write(doc: Any, path: Tuple[Any, ...], value: Any) -> Any:
    if not path:
        return copy.deepcopy(value)
    parent = doc
    for key in path[:-1]:
        parent = _step(parent, key)
    last = path[-1]
    if isinstance(last, IdRef):
        for n, item in enumerate(parent):
            if item.get("id") == last.id:
                parent[n] = copy.deepcopy(value)
                return doc
        raise KeyError(f"no item {last.id!r}")
    if value is _MISSING:
        parent.pop(last, None)
    else:
        parent[last] = _cp(value)
    return doc


def _reorder(doc: Any, path: Tuple[Any, ...], to_side: Tuple[List[str], Dict[str, Any]]) -> Any:
    ids, extra_items = to_side
    lst = doc
    for key in path:
        lst = _step(lst, key)
    current = {x["id"]: x for x in lst}
    new_list = [current[i] if i in current else copy.deepcopy(extra_items[i]) for i in ids]
    lst[:] = new_list
    return doc


def apply_ops(doc: Any, ops: List[Op]) -> Any:
    for op in ops:
        doc = _write(doc, op.path, op.new) if op.kind == "set" else _reorder(doc, op.path, op.new)
    return doc


def revert_ops(doc: Any, ops: List[Op]) -> Any:
    for op in reversed(ops):
        doc = _write(doc, op.path, op.old) if op.kind == "set" else _reorder(doc, op.path, op.old)
    return doc


# ------------------------------------------------------------------ commands
@dataclass
class PatchCommand:
    label: str
    ops: List[Op]
    coalesce_key: Any = None
    time_s: float = 0.0
    merged: int = 1  # how many pushes this step holds


@dataclass
class _Macro:
    label: str
    start: Project
    depth: int = 1


class UndoStack:
    def __init__(self, project: Project, limit: int = DEFAULT_LIMIT,
                 clock: Callable[[], float] = time.monotonic):
        self._current = project
        self._doc = project.to_dict()
        self._steps: List[PatchCommand] = []
        self._index = 0           # steps[:index] are applied
        self._clean: Optional[int] = 0
        self.limit = limit
        self._clock = clock
        self._macro: Optional[_Macro] = None
        self._listeners: List[Callable[[str, "UndoStack"], None]] = []
        self._no_coalesce_until_push = False
        self._stepped = False                  # the last change was an undo or redo

    # state ----------------------------------------------------------
    @property
    def current(self) -> Project:
        return self._current

    @property
    def can_undo(self) -> bool:
        return self._macro is None and self._index > 0

    @property
    def can_redo(self) -> bool:
        return self._macro is None and self._index < len(self._steps)

    @property
    def undo_label(self) -> str:
        return self._steps[self._index - 1].label if self.can_undo else ""

    @property
    def redo_label(self) -> str:
        return self._steps[self._index].label if self.can_redo else ""

    @property
    def is_clean(self) -> bool:
        return self._macro is None and self._clean == self._index

    @property
    def index(self) -> int:
        return self._index

    def __len__(self) -> int:
        return len(self._steps)

    def set_clean(self) -> None:
        """Mark the current state as saved."""
        self._clean = self._index
        self._no_coalesce_until_push = True
        self._emit("clean")

    def subscribe(self, fn: Callable[[str, "UndoStack"], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn)

    def _emit(self, event: str) -> None:
        for fn in list(self._listeners):
            fn(event, self)

    def _set_current(self, project: Project, doc: Dict[str, Any]) -> None:
        self._current, self._doc = project, doc

    # editing ---------------------------------------------------------
    def do(self, fn: Callable[..., Project], *args, label: str, coalesce_key: Any = None,
           merge: bool = False, **kwargs) -> bool:
        """Run a pure edit on the current project and push it. A TimelineError leaves
        everything unchanged and propagates."""
        new = fn(self._current, *args, **kwargs)
        return self.push(new, label=label, coalesce_key=coalesce_key, merge=merge)

    def push(self, new: Project, label: str, coalesce_key: Any = None, merge: bool = False) -> bool:
        """Make `new` current as one undo step. Returns False when nothing changed.

        `merge` (with a coalesce_key) joins the top step whenever it has the same key, with no
        time window and across saves: one long operation that edits in parts, such as a
        script arriving segment by segment (P3-1), stays one undo step unless another edit
        or an undo comes between its parts."""
        new_doc = new.to_dict()
        if self._macro is not None:
            self._set_current(Project.from_dict(new_doc), new_doc)
            return True
        ops = diff(self._doc, new_doc)
        if not ops:
            return False
        now = self._clock()
        del self._steps[self._index:]          # a new edit drops the redo branch
        if self._clean is not None and self._clean > self._index:
            self._clean = None                 # the saved state was on the dropped branch
        top = self._steps[-1] if self._steps else None
        joins = coalesce_key is not None and top is not None and top.coalesce_key == coalesce_key
        merging = joins and merge and not self._stepped        # a save does not stop a merge
        if merging and self._clean == self._index:
            self._clean = None                 # the saved state was this step's earlier part
        if merging or (joins and not self._no_coalesce_until_push and self._clean != self._index
                       and now - top.time_s <= COALESCE_WINDOW_S):
            before = revert_ops(copy.deepcopy(self._doc), top.ops)
            top.ops = diff(before, new_doc)
            top.time_s, top.merged = now, top.merged + 1
            if not top.ops:  # the edits cancelled out
                self._steps.pop()
                self._index -= 1
        else:
            self._steps.append(PatchCommand(label, ops, coalesce_key, now))
            self._index += 1
            self._trim()
        self._no_coalesce_until_push = False
        self._stepped = False
        self._set_current(Project.from_dict(new_doc), new_doc)
        self._emit("push")
        return True

    def _trim(self) -> None:
        while len(self._steps) > self.limit:
            self._steps.pop(0)
            self._index -= 1
            if self._clean is not None:
                self._clean = self._clean - 1 if self._clean > 0 else None

    def undo(self) -> Optional[Project]:
        if not self.can_undo:
            return None
        step = self._steps[self._index - 1]
        doc = revert_ops(copy.deepcopy(self._doc), step.ops)
        self._index -= 1
        self._no_coalesce_until_push = True
        self._stepped = True
        self._set_current(Project.from_dict(doc), doc)
        self._emit("undo")
        return self._current

    def redo(self) -> Optional[Project]:
        if not self.can_redo:
            return None
        step = self._steps[self._index]
        doc = apply_ops(copy.deepcopy(self._doc), step.ops)
        self._index += 1
        self._no_coalesce_until_push = True
        self._stepped = True
        self._set_current(Project.from_dict(doc), doc)
        self._emit("redo")
        return self._current

    def apply_system(self, new: Project) -> None:
        """A change that is not an undo step (take ready, proxy ready). It stays in place when
        later steps are undone or redone, as long as it touches other paths than they do."""
        doc = new.to_dict()
        self._set_current(Project.from_dict(doc), doc)
        self._emit("system")

    @contextmanager
    def macro(self, label: str) -> Iterator["UndoStack"]:
        """Group several pushes into one undo step. If the block raises, the project goes back
        to where the block started and the error propagates."""
        if self._macro is not None:
            self._macro.depth += 1
            try:
                yield self
            finally:
                self._macro.depth -= 1
            return
        self._macro = _Macro(label, self._current)
        try:
            yield self
        except BaseException:
            start = self._macro.start
            self._macro = None
            self._set_current(start, start.to_dict())
            raise
        start, self._macro = self._macro.start, None
        end = self._current
        self._set_current(start, start.to_dict())
        self.push(end, label=label)

    # take clean-up support (plan 3.5) --------------------------------
    def referenced_takes(self) -> Set[str]:
        """Take hashes used by the current state or that an undo/redo step could bring back."""
        refs: Set[str] = set(self._current.takes)
        for step in self._steps:
            for op in step.ops:
                for value in (op.old, op.new):
                    _collect_takes(op.path, value, refs)
        return refs


def _collect_takes(path: Tuple[Any, ...], value: Any, refs: Set[str]) -> None:
    if value is _MISSING or value is None:
        return
    if path[:1] == ("takes",):
        if len(path) >= 2:
            refs.add(path[1])
        elif isinstance(value, dict):
            refs.update(value)
        return
    if path and path[-1] == "take" and isinstance(value, str):
        refs.add(value)
        return
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], dict):  # order op side
        for item in value[1].values():
            _collect_takes(path, item, refs)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            _collect_takes(path + (k,), v, refs)
    elif isinstance(value, list):
        for v in value:
            _collect_takes(path + (0,), v, refs)


__all__ = ["COALESCE_WINDOW_S", "DEFAULT_LIMIT", "IdRef", "Op", "PatchCommand", "UndoStack",
           "apply_ops", "diff", "revert_ops", "TimelineError"]
