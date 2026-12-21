import json
import uuid
import shutil
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

from src.core import atomic
from src.core.logger import app_logger
from src.core.paths import BUNDLED_VOICES_DIR, USER_VOICES_DIR, VOICE_PROFILES_FILE
from src.utils.ffmpeg_utils import probe_video

# User-added voice samples (writable). Bundled samples in BUNDLED_VOICES_DIR are read-only.
VOICES_STORAGE_DIR = USER_VOICES_DIR


def _resolve_voice_file(file_path: str) -> str:
    """Return a usable path for a stored voice sample. If the stored absolute path is gone
    (app moved, data migrated, other machine), look the file name up in the user voices dir,
    then in the bundled read-only voices dir."""
    if not file_path:
        return file_path
    p = Path(file_path)
    if p.is_file():
        return file_path
    for base in (VOICES_STORAGE_DIR, BUNDLED_VOICES_DIR):
        candidate = base / p.name
        if candidate.is_file():
            return str(candidate.resolve())
    return file_path


class VoiceManager:
    """Manages persistent custom voice profiles for VoxCPM Voice Cloning.

    The CTk and Qt apps may both be running: the list is read again when the file changed."""

    def __init__(self):
        VOICES_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        self.profiles: List[Dict[str, Any]] = []
        self.version: int = 0
        self._stamp: Optional[tuple] = None
        self._unreadable = False
        self.load()

    @staticmethod
    def _file_stamp() -> Optional[tuple]:
        try:
            st = VOICE_PROFILES_FILE.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def _sync(self) -> None:
        stamp = self._file_stamp()
        if stamp is not None and stamp != self._stamp:
            self.load()

    def load(self):
        self._stamp, self._unreadable = self._file_stamp(), False
        if VOICE_PROFILES_FILE.exists():
            try:
                with open(VOICE_PROFILES_FILE, "r", encoding="utf-8") as f:
                    self.profiles = json.load(f)
                if not isinstance(self.profiles, list):
                    raise ValueError("not a list")
            except Exception as exc:
                app_logger.error(f"Voice profiles {VOICE_PROFILES_FILE} are unreadable: {exc}")
                self.profiles, self._unreadable = [], True
            for prof in self.profiles:
                if isinstance(prof, dict) and prof.get("file_path"):
                    prof["file_path"] = _resolve_voice_file(prof["file_path"])
        else:
            self._seed_default_voices()
        self.version += 1

    def _seed_default_voices(self):
        self.profiles = []
        self.save()

    def save(self):
        self.version += 1
        try:
            if self._unreadable:             # keep the damaged list for repair
                shutil.copy2(VOICE_PROFILES_FILE, VOICE_PROFILES_FILE.with_suffix(".damaged.json"))
                self._unreadable = False
            atomic.atomic_write_json(VOICE_PROFILES_FILE, self.profiles, indent=4)
            self._stamp = self._file_stamp()
        except Exception as e:
            app_logger.error(f"Error saving voice profiles: {e}")

    def get_all(self, query: str = "", sort_by: str = "Recently Added") -> List[Dict[str, Any]]:
        self._sync()
        res = list(self.profiles)
        if query and query.strip():
            q = query.lower().strip()
            res = [v for v in res if q in v.get("name", "").lower() or q in v.get("gender", "").lower()]
        if "Name" in sort_by:
            res.sort(key=lambda v: v.get("name", "").lower())
        elif "Default" in sort_by:
            res.sort(key=lambda v: (not bool(v.get("is_default", False)), v.get("name", "").lower()))
        return res

    def add_voice(
        self,
        name: str,
        source_file_path: str,
        gender: str = "ប្រុស (Male)",
        prompt_text: str = ""
    ) -> Dict[str, Any]:
        src_path = Path(source_file_path)
        if not src_path.exists():
            raise FileNotFoundError(f"រកមិនឃើញឯកសារសំឡេង: {source_file_path}")

        voice_id = f"voice_{uuid.uuid4().hex[:8]}"
        dest_filename = f"{voice_id}_{src_path.name}"
        dest_path = VOICES_STORAGE_DIR / dest_filename
        shutil.copy2(src_path, dest_path)

        meta = probe_video(str(dest_path))
        dur_sec = float(meta.get("duration", 0.0) or 0.0)
        dur_str = f"{dur_sec:.1f}s"
        meta_str = f"Khmer Voice | {dur_str}"

        new_profile = {
            "id": voice_id,
            "name": name.strip() or f"Voice {len(self.profiles) + 1}",
            "file_path": str(dest_path.resolve()),
            "gender": gender,
            "prompt_text": prompt_text.strip(),
            "duration": dur_str,
            "meta": meta_str,
            "is_default": len(self.profiles) == 0,
            "date_added": datetime.now().strftime("%Y-%m-%d")
        }

        self._sync()
        new_profile["is_default"] = not self.profiles
        self.profiles.insert(0, new_profile)
        self.save()
        return new_profile

    def delete_voice(self, voice_id: str) -> bool:
        self._sync()
        target = next((v for v in self.profiles if v.get("id") == voice_id), None)
        if not target:
            return False
        self.profiles = [v for v in self.profiles if v.get("id") != voice_id]
        if target.get("is_default") and self.profiles:
            self.profiles[0]["is_default"] = True

        # Clean up managed file if no other profile references it
        fpath = target.get("file_path", "")
        if fpath:
            still_used = any(v.get("file_path") == fpath for v in self.profiles)
            try:
                p = Path(fpath).resolve()
                if not still_used and p.exists() and VOICES_STORAGE_DIR.resolve() in p.parents:
                    p.unlink()
            except Exception:
                pass

        self.save()
        return True

    def rename_voice(self, voice_id: str, new_name: str) -> bool:
        self._sync()
        for v in self.profiles:
            if v.get("id") == voice_id:
                v["name"] = new_name.strip()
                self.save()
                return True
        return False

    def set_default(self, voice_id: str) -> bool:
        self._sync()
        found = False
        for v in self.profiles:
            is_target = (v.get("id") == voice_id)
            v["is_default"] = is_target
            if is_target:
                found = True
        if found:
            self.save()
        return found

    def get_default(self) -> Optional[Dict[str, Any]]:
        self._sync()
        for v in self.profiles:
            if v.get("is_default"):
                return v
        return self.profiles[0] if self.profiles else None


voice_manager = VoiceManager()
