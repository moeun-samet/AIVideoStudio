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
        """Write projects.json atomically: a temp file next to it, then os.replace.

        A crash or full disk while writing leaves the previous file untouched.
        """
        self.version += 1
        tmp = self.data_file.with_name(self.data_file.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.projects, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            for attempt in range(3):
                try:
                    os.replace(tmp, self.data_file)
                    break
                except PermissionError:
                    # Windows: another process (antivirus, indexer) may hold the file briefly
                    if attempt == 2:
                        raise
                    time.sleep(0.05)
        except Exception as e:
            app_logger.error(f"Failed to save projects history: {e}")
            try:
                tmp.unlink()
            except OSError:
                pass

    def get_all(self) -> List[Dict[str, Any]]:
        return list(self.projects)

    def get_project(self, proj_id: str) -> Optional[Dict[str, Any]]:
        for p in self.projects:
            if p.get("id") == proj_id:
                return dict(p)
        return None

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
        for p in self.projects:
            if p.get("video_path") == video_path and abs(p.get("duration", 0) - duration) < 2:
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

        # Create new project record
        new_id = f"proj_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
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
        self.projects = [p for p in self.projects if p.get("id") != proj_id]
        if len(self.projects) < initial_len:
            self._save()
            return True
        return False

    def clear_all(self) -> bool:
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
