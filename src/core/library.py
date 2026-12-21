"""
The project library behind the Home window (plan 7.9, P6a-1): the records of projects.json as
plain items, and the few changes the Library page makes. No Qt.

Every read goes to the file and every change is a locked read-modify-write (`update_index`),
because other editors and the CTk app write the same index.
"""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from src.core.project_store import ProjectLocked, ProjectStore, read_index, update_index
from src.core.timeline import CATEGORIES

ALL, FAVORITES = "all", "favorites"      # filters besides the categories
DEFAULT_CATEGORY = CATEGORIES[0]


@dataclass(frozen=True)
class LibraryItem:
    id: str
    title: str
    video_path: str = ""
    output_path: str = ""          # the last exported video ("" when never exported)
    duration_s: float = 0.0
    category: str = DEFAULT_CATEGORY
    favorite: bool = False
    updated_at: str = ""           # "YYYY-MM-DD HH:MM", local time
    segments: int = 0
    goal: str = ""

    @property
    def exported(self) -> bool:
        return bool(self.output_path) and os.path.isfile(self.output_path)

    @property
    def picture_path(self) -> str:
        """The video the card shows: the exported one, else the source."""
        return self.output_path if self.exported else self.video_path


def _number(value: Any) -> float:
    try:
        return max(0.0, float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0


def item_from_record(rec: Mapping[str, Any]) -> Optional[LibraryItem]:
    pid = str(rec.get("id") or "")
    if not pid:
        return None
    video = str(rec.get("video_path") or "")
    segs, count = rec.get("segments"), rec.get("segment_count")     # the count: v2 saves only
    return LibraryItem(
        id=pid, title=str(rec.get("title") or "") or (Path(video).stem if video else "Untitled"),
        video_path=video, output_path=str(rec.get("final_video_path") or ""),
        duration_s=_number(rec.get("duration")),
        category=str(rec.get("category") or DEFAULT_CATEGORY), favorite=bool(rec.get("is_favorite")),
        updated_at=str(rec.get("updated_at") or rec.get("created_at") or ""),
        segments=int(_number(count)) if count is not None else (len(segs) if isinstance(segs, list) else 0),
        goal=str(rec.get("goal") or ""))


def filter_items(items: Iterable[LibraryItem], which: str = ALL, query: str = "") -> List[LibraryItem]:
    """`which` is ALL, FAVORITES or a category; `query` matches title, goal or category."""
    q = " ".join(query.lower().split())
    out = []
    for it in items:
        if which == FAVORITES and not it.favorite:
            continue
        if which not in (ALL, FAVORITES) and it.category != which:
            continue
        if q and not any(q in s.lower() for s in (it.title, it.goal, it.category)):
            continue
        out.append(it)
    return out


class Library:
    def __init__(self, store: ProjectStore):
        self.store = store

    def stamp(self) -> Tuple[int, int]:
        """Changes when the index file does (to skip needless refreshes)."""
        try:
            st = self.store.index_file.stat()
        except OSError:
            return (0, 0)
        return (st.st_mtime_ns, st.st_size)

    def items(self) -> List[LibraryItem]:
        """All projects, most recently changed first."""
        found = [item_from_record(r) for r in read_index(self.store.index_file)]
        return sorted((i for i in found if i is not None), key=lambda i: i.updated_at, reverse=True)

    def _check_free(self, project_id: str) -> None:
        owner = self.store.lock_owner(project_id)
        if owner:
            raise ProjectLocked(project_id, owner)

    def _update(self, project_id: str, fields: Dict[str, Any]) -> None:
        def change(records):
            for rec in records:
                if rec.get("id") == project_id:
                    rec.update(fields)
            return records
        update_index(self.store.index_file, change)

    def set_favorite(self, project_id: str, on: bool) -> None:
        self._update(project_id, {"is_favorite": bool(on)})

    def set_category(self, project_id: str, category: str) -> None:
        """Refused (ProjectLocked) while an editor has the project: its next save would write
        its own category back. A closed project takes the index's category when it is opened."""
        self._check_free(project_id)
        self._update(project_id, {"category": str(category).strip() or DEFAULT_CATEGORY})

    def delete(self, project_id: str) -> None:
        """The project folder (script, takes, caches) and its record. The source video and
        exported videos are never touched. Raises ProjectLocked while an editor has it."""
        self.store.delete(project_id)

    def delete_many(self, project_ids: Iterable[str]) -> Tuple[List[str], List[str]]:
        """(deleted, kept because an editor has them open)."""
        deleted, kept = [], []
        for pid in project_ids:
            try:
                self.delete(pid)
                deleted.append(pid)
            except ProjectLocked:
                kept.append(pid)
        return deleted, kept
