"""Cloned voices, for the editor and the Home window's voice page. No Qt here.

A project stores a clone as the take engine reads it (`tts_engine.voxcpm_voice`): engine
"voxcpm" with the sample's path and hash. The Qt voice panel used to store {"engine":
"clone", "voice_id"} instead, which the engine did not know: exports were narrated by
Piseth. `resolve` turns such a voice into the real one.
"""
import copy
import os
import subprocess
import tempfile
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.core import takes
from src.core.timeline import Project

CLONE_ENGINES = ("voxcpm", "clone")
MALE, FEMALE = "ប្រុស (Male)", "ស្រី (Female)"
AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi")
SAMPLE_MAX_S = 20                 # taken from a video


def is_clone(voice: Optional[Mapping[str, Any]]) -> bool:
    return (voice or {}).get("engine") in CLONE_ENGINES


def gender_code(gender: str) -> str:
    return "female" if ("ស្រី" in gender or "female" in gender.lower()) else "male"


def _steps() -> int:
    from src.core.config import config_manager
    return int(config_manager.get("voxcpm_steps", 8) or 8)


@lru_cache(maxsize=64)
def _sha(path: str, _mtime_ns: int, _size: int) -> str:
    return takes.file_sha256(path)


def voice_for(profile: Mapping[str, Any], steps: Optional[int] = None) -> Dict[str, Any]:
    """The voice dict a project stores for a clone profile (as tts_engine.voxcpm_voice, with
    the hash remembered: the panel asks on every change)."""
    ref = str(profile.get("file_path") or "")
    sha = ""
    if ref and os.path.isfile(ref):
        st = os.stat(ref)
        sha = _sha(ref, st.st_mtime_ns, st.st_size)
    pid = str(profile.get("id") or "")
    return {"engine": "voxcpm", "voice_id": pid, "label": str(profile.get("name") or pid),
            "gender": gender_code(str(profile.get("gender") or "")), "ref_path": ref, "ref_sha256": sha,
            "prompt_text": str(profile.get("prompt_text") or ""), "steps": int(steps or _steps())}


def resolve(voice: Mapping[str, Any], profiles: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """`voice` as the engine needs it: an old "clone" one filled in from its profile, or a
    sample found again after the data folder moved. Without a profile the voice keeps no
    sample, so making it fails with a clear message instead of using another voice."""
    out = dict(voice)
    if not is_clone(voice):
        return out
    profile = next((p for p in profiles if str(p.get("id")) == str(voice.get("voice_id"))), None)
    if voice.get("engine") == "clone":
        if profile is None:
            return {**out, "engine": "voxcpm", "ref_path": "", "ref_sha256": "", "prompt_text": "", "steps": 0}
        return voice_for(profile, voice.get("steps"))
    ref = str(voice.get("ref_path") or "")
    if profile is not None and not os.path.isfile(ref) and os.path.isfile(str(profile.get("file_path") or "")):
        found = voice_for(profile)
        out["ref_path"], out["ref_sha256"] = found["ref_path"], found["ref_sha256"]
    return out


def repair_project(p: Project, profiles: Sequence[Mapping[str, Any]]) -> Project:
    """The project with every clone voice resolved; `p` itself when nothing changes."""
    default = p.settings.get("default_voice") or {}
    new_default = resolve(default, profiles)
    segs = {s.id: resolve(s.voice, profiles) for s in p.segments if s.voice}
    if new_default == default and all(segs[s.id] == s.voice for s in p.segments if s.voice):
        return p
    q = p.copy()
    q.settings["default_voice"] = copy.deepcopy(new_default)
    for s in q.segments:
        if s.voice:
            s.voice = segs[s.id]
    return q


def add_clone(name: str, path: str, gender: str, prompt_text: str = "", manager=None) -> Dict[str, Any]:
    """Save a voice sample as a clone profile. The sound of a video is extracted first
    (mono 24 kHz, at most SAMPLE_MAX_S). Raises when the file cannot be read."""
    if manager is None:
        from src.core.voice_manager import voice_manager as manager
    if os.path.splitext(path)[1].lower() not in VIDEO_EXTENSIONS:
        return manager.add_voice(name=name, source_file_path=path, gender=gender, prompt_text=prompt_text)
    from src.utils.ffmpeg_utils import get_ffmpeg_binary
    from src.utils.platform_utils import no_window_flags
    with tempfile.TemporaryDirectory(prefix="aivs_clone_") as folder:
        stem = os.path.splitext(os.path.basename(path))[0]
        wav = os.path.join(folder, f"{stem}.wav")
        subprocess.run([get_ffmpeg_binary(), "-y", "-i", path, "-vn", "-t", str(SAMPLE_MAX_S), "-ac", "1",
                        "-ar", "24000", wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=no_window_flags(), check=True, timeout=60)
        return manager.add_voice(name=name, source_file_path=wav, gender=gender, prompt_text=prompt_text)


def default_clone(config: Mapping[str, Any], profiles: List[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The profile new projects start with, when a clone is the default voice."""
    if str(config.get("default_voice") or "") != "cloned":
        return None
    path = str(config.get("cloned_voice_path") or "")
    found = (next((p for p in profiles if path and p.get("file_path") == path), None)
             or next((p for p in profiles if p.get("is_default")), None))
    return found if found is not None and os.path.isfile(str(found.get("file_path") or "")) else None
