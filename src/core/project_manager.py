import json
import os
import shutil
import time
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
from src.core.paths import PROJECTS_FILE
from src.core.logger import app_logger

PROJECTS_DATA_FILE = PROJECTS_FILE

class ProjectManager:
    """
    Manages persistent projects & video generation history.
    Allows loading previous projects back into Studio with full script,
    timecodes, video path, goal, and tone intact for seamless re-editing.
    """

    def __init__(self):
        self.data_file = PROJECTS_DATA_FILE
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.projects: List[Dict[str, Any]] = []
        self.version: int = 0
        self._deleted: set = set()  # ids removed in this session (kept out of the merge)
        self._load()

    def _load(self):
        if self.data_file.exists():
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    self.projects = json.load(f)
            except Exception as e:
                app_logger.warning(f"Could not load projects history: {e}")
                self.projects = []
        else:
            self.projects = []
        self.version += 1

    def _save(self):
        """Write projects.json atomically, merged with what is on disk now.

        The Qt editor is another process that adds records and keys (such as "v2") to the same
        file. Under the index lock the file is re-read, keys and records only it has are kept
        (records deleted here stay deleted), and the result is written with temp file + fsync +
        os.replace, so a crash leaves the previous file untouched.
        """
        from src.core.project_store import ProjectStoreError, index_lock, merge_index, read_index
        from src.core.atomic import atomic_write_json
        self.version += 1
        try:
            with index_lock(self.data_file):
                try:
                    disk = read_index(self.data_file)
                except ProjectStoreError as exc:
                    app_logger.warning(f"Projects history on disk is unreadable, overwriting it: {exc}")
                    disk = []
                self.projects = merge_index(self.projects, disk, self._deleted)
                atomic_write_json(self.data_file, self.projects, indent=2)
        except Exception as e:
            app_logger.error(f"Failed to save projects history: {e}")

    def get_all(self) -> List[Dict[str, Any]]:
        return list(self.projects)

    def get_project(self, proj_id: str) -> Optional[Dict[str, Any]]:
        for p in self.projects:
            if p.get("id") == proj_id:
                return dict(p)
        return None

    def _new_id(self) -> str:
        new_id = f"proj_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        taken = {p.get("id") for p in self.projects}
        if new_id in taken:  # two projects in the same second
            n = 2
            while f"{new_id}_{n}" in taken:
                n += 1
            new_id = f"{new_id}_{n}"
        return new_id

    def _match(self, video_path: str, duration: float) -> Optional[Dict[str, Any]]:
        """The record save_project updates when no id is given: same video, length within 2 s."""
        for p in self.projects:
            if p.get("video_path") == video_path and abs(p.get("duration", 0) - duration) < 2:
                return p
        return None

    def id_for(self, video_path: str, duration: float) -> str:
        """The id save_project will use for this video: the matching record's, or a new one.
        Passing it back as `proj_id` keeps the v2 project folder and the record together."""
        match = self._match(video_path, duration)
        return match["id"] if match else self._new_id()

    def save_project(
        self,
        title: str,
        video_path: str,
        segments: List[Dict[str, Any]],
        goal: str = "",
        tone: str = "",
        voice: str = "piseth",
        speed: float = 1.0,
        final_video_path: Optional[str] = None,
        duration: float = 0.0,
        resolution: str = "1080p",
        category: str = "General",
        thumbnail_path: Optional[str] = None,
        proj_id: Optional[str] = None,
        voice_id: Optional[str] = None,
        pitch: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or update a project record.

        `speed` is the effective TTS speed used (speech speed setting x tone rate). `voice_id` is
        "piseth", "sreymom", or a clone profile id; `voice` stays the display label. `voice_id` and
        `pitch` are written only when given, so older callers do not erase them.
        """
        voice_fields = {k: v for k, v in (("voice_id", voice_id), ("pitch", pitch)) if v is not None}
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        
        # Check if project already exists to update
        if proj_id:
            for p in self.projects:
                if p.get("id") == proj_id:
                    p["title"] = title
                    p["video_path"] = video_path
                    p["segments"] = segments
                    p["goal"] = goal
                    p["tone"] = tone
                    p["voice"] = voice
                    p["speed"] = speed
                    p.update(voice_fields)
                    if final_video_path:
                        p["final_video_path"] = final_video_path
                    if duration > 0:
                        p["duration"] = duration
                    if resolution:
                        p["resolution"] = resolution
                    if category:
                        p["category"] = category
                    if thumbnail_path:
                        p["thumbnail_path"] = thumbnail_path
                    p["updated_at"] = now_str
                    self._save()
                    return p

        # Check by matching video_path to update recent
        p = None if proj_id else self._match(video_path, duration)
        if p is not None:
            p["title"] = title or p.get("title")
            p["segments"] = segments
            p["goal"] = goal or p.get("goal")
            p["tone"] = tone or p.get("tone")
            p["voice"] = voice
            p["speed"] = speed
            p.update(voice_fields)
            if category:
                p["category"] = category
            if final_video_path:
                p["final_video_path"] = final_video_path
            if thumbnail_path:
                p["thumbnail_path"] = thumbnail_path
            p["updated_at"] = now_str
            self._save()
            return p

        # Create new project record (under `proj_id` when the caller reserved one with id_for)
        new_id = proj_id or self._new_id()
        record = {
            "id": new_id,
            "title": title or Path(video_path).stem if video_path else "Untitled Video",
            "video_path": video_path,
            "final_video_path": final_video_path or "",
            "thumbnail_path": thumbnail_path or "",
            "duration": duration,
            "resolution": resolution or "1080p",
            "category": category,
            "is_favorite": False,
            "created_at": now_str,
            "updated_at": now_str,
            "goal": goal,
            "tone": tone,
            "voice": voice,
            "speed": speed,
            **voice_fields,
            "segments": segments or []
        }
        # Prepend so newest appears first
        self.projects.insert(0, record)
        self._save()
        return record

    def delete_project(self, proj_id: str) -> bool:
        initial_len = len(self.projects)
        self._deleted.add(proj_id)
        self.projects = [p for p in self.projects if p.get("id") != proj_id]
        if len(self.projects) < initial_len:
            self._save()
            return True
        return False

    def clear_all(self) -> bool:
        self._deleted.update(p.get("id") for p in self.projects)
        self.projects = []
        self._save()
        return True

    def clear_all_projects(self) -> bool:
        return self.clear_all()

    def toggle_favorite(self, proj_id: str) -> bool:
        for p in self.projects:
            if p.get("id") == proj_id:
                p["is_favorite"] = not p.get("is_favorite", False)
                self._save()
                return p["is_favorite"]
        return False

    def set_category(self, proj_id: str, category: str) -> bool:
        for p in self.projects:
            if p.get("id") == proj_id:
                p["category"] = category
                self._save()
                return True
        return False

# Global singleton
project_manager = ProjectManager()
