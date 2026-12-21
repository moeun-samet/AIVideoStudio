"""
v2 projects on disk (plan 3.5; P0-5).

    DATA_DIR/projects/<id>/
      project.json            atomic save (temp, fsync, os.replace)
      project.bak.json        the previous good save
      project.autosave.json   written while there are unsaved changes; removed on save
      .lock                   pid + host + time of the editor that has it open
      audio/                  takes (immutable)
      cache/                  derived files (deletable)
    DATA_DIR/projects.json    the library index shared with the CTk app; v2 records carry
                              "v2": "projects/<id>/project.json"

The index is shared by two processes, so every write is a read-modify-write under a file lock
(index_lock) that keeps keys and records written by the other process (merge_index).
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

from src.core import atomic, timecode
from src.core.timeline import Project, TimelineError, primary_media, timeline_length

PROJECT_FILE = "project.json"
BACKUP_FILE = "project.bak.json"
AUTOSAVE_FILE = "project.autosave.json"
LOCK_FILE = ".lock"
AUTOSAVE_INTERVAL_S = 5.0
INDEX_TIME_FORMAT = "%Y-%m-%d %H:%M"   # what the CTk Library shows and sorts by


class ProjectStoreError(RuntimeError):
    pass


class ProjectLocked(ProjectStoreError):
    """Another editor process has the project open."""

    def __init__(self, project_id: str, info: Dict[str, Any]):
        super().__init__(f"project {project_id} is open in another editor (pid {info.get('pid')} on "
                         f"{info.get('host')})")
        self.project_id = project_id
        self.info = info


class ProjectCorrupt(ProjectStoreError):
    pass


@dataclass(frozen=True)
class LoadResult:
    project: Project
    source: str            # "main" or "backup" (project.json was unreadable)
    problem: str = ""


@dataclass(frozen=True)
class RecoveryInfo:
    project_id: str
    autosave_path: Path
    autosave_time: float   # epoch seconds
    saved_time: Optional[float]


# ------------------------------------------------------------------ index
def index_lock(index_file: Path) -> atomic.FileLock:
    return atomic.FileLock(Path(str(index_file) + ".lock"))


def read_index(index_file: Path) -> List[Dict[str, Any]]:
    try:
        data = json.loads(Path(index_file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise ProjectStoreError(f"library index {index_file} is unreadable: {exc}") from exc
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def merge_index(mine: List[Dict[str, Any]], disk: List[Dict[str, Any]],
                deleted: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """Records to write when `mine` is an in-memory copy loaded earlier and `disk` is the file
    now. Keys only the disk copy has (added by the other process) are kept; records only on
    disk are kept at the front unless this process deleted them."""
    deleted = set(deleted)
    disk_by_id = {r.get("id"): r for r in disk}
    mine_ids = {r.get("id") for r in mine}
    out = [r for r in disk if r.get("id") not in mine_ids and r.get("id") not in deleted]
    for rec in mine:
        theirs = disk_by_id.get(rec.get("id"))
        if theirs:
            for k, v in theirs.items():
                rec.setdefault(k, v)
        out.append(rec)
    return out


def update_index(index_file: Path, change: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Locked read-modify-write of the library index."""
    with index_lock(index_file):
        records = read_index(index_file)
        records = change(records)
        atomic.atomic_write_json(index_file, records, indent=2)
        return records


def _summary_segments(p: Project) -> List[Dict[str, str]]:
    """v1-style segments (MM:SS.cc start/end, text) so the CTk Library can show the project."""
    texts = {s.id: s.text for s in p.segments}
    return [{"start": timecode.format_cc(c.start_us), "end": timecode.format_cc(c.end_us),
             "text": c.text_override or texts.get(c.segment, "")} for c in p.timeline.sub.clips]


def index_record(p: Project, rel_path: str, now: datetime) -> Dict[str, Any]:
    """A full v1-shaped record for a project that exists only as v2."""
    stamp = now.strftime(INDEX_TIME_FORMAT)
    video = p.media[0].path if p.media else ""
    return {
        "id": p.id, "title": p.title or (Path(video).stem if video else "Untitled Video"),
        "video_path": video, "final_video_path": p.export.get("last_output", ""), "thumbnail_path": "",
        "duration": round(timecode.us_to_s(timeline_length(p)), 2),
        "resolution": p.export.get("quality", "1080p"), "category": p.category, "is_favorite": False,
        "created_at": stamp, "updated_at": stamp, "goal": p.generation.get("goal", ""),
        "tone": p.generation.get("tone", ""), "voice": p.settings.get("default_voice", {}).get("label", ""),
        "speed": p.settings.get("default_speed", 1.0), "segments": _summary_segments(p),
        "segment_count": len(p.segments), "v2": rel_path,
    }


def index_entry(index_file: Path, project_id: str) -> Optional[Dict[str, Any]]:
    """The project's library record, or None (also when the index is unreadable)."""
    try:
        return next((r for r in read_index(index_file) if r.get("id") == project_id), None)
    except ProjectStoreError:
        return None


# ------------------------------------------------------------------ store
class ProjectStore:
    def __init__(self, root: Optional[Path] = None, index_file: Optional[Path] = None,
                 clock: Callable[[], float] = time.time):
        if root is None or index_file is None:
            from src.core import paths
            root = root or paths.PROJECTS_DIR
            index_file = index_file or paths.PROJECTS_FILE
        self.root = Path(root)
        self.index_file = Path(index_file)
        self._clock = clock
        self._held_locks: Set[str] = set()

    # layout ---------------------------------------------------------
    def project_dir(self, project_id: str) -> Path:
        if not project_id or any(c in project_id for c in "/\\:") or project_id in (".", ".."):
            raise ProjectStoreError(f"bad project id {project_id!r}")
        return self.root / project_id

    def rel_path(self, project_id: str) -> str:
        return f"{self.root.name}/{project_id}/{PROJECT_FILE}"

    def exists(self, project_id: str) -> bool:
        d = self.project_dir(project_id)
        return (d / PROJECT_FILE).is_file() or (d / BACKUP_FILE).is_file()

    def list_ids(self) -> List[str]:
        if not self.root.is_dir():
            return []
        return sorted(d.name for d in self.root.iterdir() if (d / PROJECT_FILE).is_file())

    # save / load ----------------------------------------------------
    def save(self, p: Project, update_index: bool = True,
             replace: Optional[Callable[[str, str], None]] = None) -> Path:
        """Atomic save. The previous good project.json becomes project.bak.json; the autosave is
        removed; the library index gets (or keeps) this project's record."""
        d = self.project_dir(p.id)
        for sub in ("audio", "cache"):
            (d / sub).mkdir(parents=True, exist_ok=True)
        now = datetime.fromtimestamp(self._clock()).astimezone()
        if not p.created_at:
            p.created_at = now.isoformat(timespec="seconds")
        p.updated_at = now.isoformat(timespec="seconds")
        data = (json.dumps(p.to_dict(), ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        main = d / PROJECT_FILE
        if main.is_file():
            try:
                old = main.read_bytes()
                json.loads(old)
                atomic.atomic_write_bytes(d / BACKUP_FILE, old)
            except (OSError, ValueError):
                pass  # the current file is damaged: keep the older backup
        atomic.atomic_write_bytes(main, data, replace=replace)
        try:
            (d / AUTOSAVE_FILE).unlink()
        except FileNotFoundError:
            pass
        if update_index:
            self._index_saved(p, now)
        return main

    def _index_saved(self, p: Project, now: datetime) -> None:
        rel = self.rel_path(p.id)

        def change(records):
            for rec in records:
                if rec.get("id") == p.id:
                    rec["v2"] = rel
                    rec["title"] = p.title or rec.get("title", "")
                    rec["updated_at"] = now.strftime(INDEX_TIME_FORMAT)
                    length = timeline_length(p)
                    if length:
                        rec["duration"] = round(timecode.us_to_s(length), 2)
                    # What the Library shows and filters by (P6a-1). "segments" stays as it is:
                    # Classic Studio reads its v1 rows, so the count has a key of its own.
                    rec["category"] = p.category or rec.get("category", "General")
                    rec["goal"] = p.generation.get("goal") or rec.get("goal", "")
                    rec["segment_count"] = len(p.segments)
                    media = primary_media(p)
                    if media is not None:
                        rec["video_path"] = media.path
                    if p.export.get("last_output"):
                        rec["final_video_path"] = p.export["last_output"]
                    return records
            return [index_record(p, rel, now)] + records

        update_index(self.index_file, change)

    def _read(self, path: Path) -> Project:
        try:
            return Project.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            raise
        except (OSError, ValueError, TypeError, KeyError, TimelineError) as exc:
            raise ProjectCorrupt(f"{path.name}: {exc}") from exc

    def load(self, project_id: str) -> LoadResult:
        """project.json, or the backup when it is missing or damaged."""
        d = self.project_dir(project_id)
        try:
            return LoadResult(self._read(d / PROJECT_FILE), "main")
        except (FileNotFoundError, ProjectCorrupt) as first:
            problem = str(first)
            try:
                return LoadResult(self._read(d / BACKUP_FILE), "backup", problem)
            except (FileNotFoundError, ProjectCorrupt) as second:
                raise ProjectCorrupt(f"project {project_id}: {problem}; backup: {second}") from second

    # autosave / recovery --------------------------------------------
    def autosave(self, p: Project) -> Path:
        d = self.project_dir(p.id)
        path = d / AUTOSAVE_FILE
        data = (json.dumps(p.to_dict(), ensure_ascii=False) + "\n").encode("utf-8")
        atomic.atomic_write_bytes(path, data)
        return path

    def recovery_info(self, project_id: str) -> Optional[RecoveryInfo]:
        """An autosave newer than the last save (an editor quit or crashed with unsaved edits)."""
        d = self.project_dir(project_id)
        auto = d / AUTOSAVE_FILE
        if not auto.is_file():
            return None
        auto_t = auto.stat().st_mtime_ns
        main = d / PROJECT_FILE
        saved_t = main.stat().st_mtime_ns if main.is_file() else None
        if saved_t is not None and saved_t >= auto_t:
            return None
        return RecoveryInfo(project_id, auto, auto_t / 1e9, None if saved_t is None else saved_t / 1e9)

    def load_autosave(self, project_id: str) -> Project:
        return self._read(self.project_dir(project_id) / AUTOSAVE_FILE)

    def discard_autosave(self, project_id: str) -> None:
        try:
            (self.project_dir(project_id) / AUTOSAVE_FILE).unlink()
        except FileNotFoundError:
            pass

    # lock -----------------------------------------------------------
    def lock_path(self, project_id: str) -> Path:
        return self.project_dir(project_id) / LOCK_FILE

    def lock_owner(self, project_id: str) -> Optional[Dict[str, Any]]:
        """Who holds the project's lock, or None when it is free (or the holder is gone)."""
        info = atomic.read_lock(self.lock_path(project_id))
        if info is None or atomic.lock_is_stale(info, None, self._clock()):
            return None
        return info

    def acquire_lock(self, project_id: str, force: bool = False) -> None:
        """Mark the project as open in this process. Raises ProjectLocked when another live
        editor holds it (unless force). A lock left by a process that is gone is taken over."""
        path = self.lock_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        if project_id in self._held_locks and path.is_file():
            return
        for _ in range(3):
            if atomic.try_create_lock(path, atomic.lock_info()):
                self._held_locks.add(project_id)
                return
            info = atomic.read_lock(path) or {}
            mine = info.get("pid") == os.getpid() and info.get("host") == atomic.this_host()
            if not (force or mine or atomic.lock_is_stale(info, None, self._clock())):
                raise ProjectLocked(project_id, info)
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        raise ProjectStoreError(f"could not lock project {project_id}")

    def release_lock(self, project_id: str) -> None:
        path = self.lock_path(project_id)
        info = atomic.read_lock(path)
        if info and info.get("pid") == os.getpid() and info.get("host") == atomic.this_host():
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        self._held_locks.discard(project_id)

    def release_all_locks(self) -> None:
        for pid in list(self._held_locks):
            self.release_lock(pid)

    # delete ---------------------------------------------------------
    def delete(self, project_id: str) -> None:
        """Remove the v2 folder and the index record. The source video is never touched."""
        if self.lock_owner(project_id) and project_id not in self._held_locks:
            raise ProjectLocked(project_id, self.lock_owner(project_id) or {})
        shutil.rmtree(self.project_dir(project_id), ignore_errors=True)
        update_index(self.index_file, lambda recs: [r for r in recs if r.get("id") != project_id])
        self._held_locks.discard(project_id)


class Autosaver:
    """Writes the autosave every AUTOSAVE_INTERVAL_S while there are unsaved changes. The editor
    calls tick() from a timer; nothing here starts threads."""

    def __init__(self, store: ProjectStore, current: Callable[[], Project], is_dirty: Callable[[], bool],
                 interval_s: float = AUTOSAVE_INTERVAL_S, clock: Callable[[], float] = time.monotonic):
        self.store, self.current, self.is_dirty = store, current, is_dirty
        self.interval_s = interval_s
        self._clock = clock
        self._last: float = clock()  # the first autosave comes one interval after edits start
        self.last_error: Optional[str] = None

    def tick(self) -> bool:
        """Autosave if due. True when a file was written."""
        now = self._clock()
        if not self.is_dirty():
            self._last = now
            return False
        if now - self._last < self.interval_s:
            return False
        self._last = now
        try:
            self.store.autosave(self.current())
            self.last_error = None
            return True
        except OSError as exc:
            self.last_error = str(exc)
            return False
