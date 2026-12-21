"""
The project the editor is working on: the UndoStack (single writer, plan 2.2), saving and
media import. Widgets call EditorDocument.do(...) with a pure edit from core.timeline and
listen to `changed`; they never change the project themselves.

An editor started without --project works on a new in-memory project. It is written to
the project store (and locked) on its first edit, so opening and closing the editor does
not leave empty projects in the Library.
"""
import os
from typing import Any, Callable, Iterable, List, Mapping, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from src.__version__ import __version__
from src.core import timeline
from src.core.commands import UndoStack
from src.core.logger import app_logger
from src.core.media_info import media_from_probe
from src.core.project_store import ProjectStoreError
from src.core.takes import STANDARD_VOICES
from src.core.timeline import Project, TimelineError
from src.ui_qt.bridge import call_async

NEW_TITLE = "គម្រោងថ្មី (Untitled)"
VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
SAVE_DELAY_MS = 400

SAVED, SAVING, UNSAVED, SAVE_FAILED = "saved", "saving", "unsaved", "failed"


def _default_voice(config: Mapping[str, Any]) -> dict:
    voice = str(config.get("default_voice") or "piseth")
    if voice == "cloned":
        from src.core.voice_manager import voice_manager
        from src.services import clone_voices
        from src.services.voxcpm_engine_installer import resolve_engine
        profile = clone_voices.default_clone(config, voice_manager.get_all())
        if profile is not None and resolve_engine() is not None:
            return clone_voices.voice_for(profile)
    return {"engine": "edge", "voice_id": voice if voice in STANDARD_VOICES else "piseth", "label": ""}


def new_editor_project(config: Mapping[str, Any]) -> Project:
    """A new project with the user's defaults (voice, speed, original-audio level)."""
    p = timeline.new_project(NEW_TITLE)
    p.app_version = __version__
    p.settings["default_voice"] = _default_voice(config)
    p.settings["default_speed"] = round(float(config.get("speech_speed", 1.06) or 1.0), 2)
    p.timeline.track("orig_audio").gain = round(float(config.get("bg_audio_volume", 0.15) or 0.0), 2)
    return p


def is_video_path(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in VIDEO_EXTENSIONS


def _default_probe(path: str):
    from src.utils.ffmpeg_utils import probe_media
    return probe_media(path)


class EditorDocument(QObject):
    changed = Signal(str)            # edit | undo | redo | system | load
    saveStateChanged = Signal(str)   # saved | saving | unsaved | failed
    importStarted = Signal(int)      # number of files
    importFinished = Signal(list)    # media ids added
    message = Signal(str, str)       # kind (info | error), text

    def __init__(self, session, config: Mapping[str, Any],
                 probe: Callable[[str], Any] = _default_probe, run_async=call_async,
                 save_delay_ms: int = SAVE_DELAY_MS, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.session = session
        self.config = config
        self._probe = probe
        self._run_async = run_async
        self.persisted = session.project is not None
        project = session.project or new_editor_project(config)
        self.stack = UndoStack(project)
        self.stack.set_clean()
        self.save_state = SAVED
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(save_delay_ms)
        self._save_timer.timeout.connect(self.save)
        self._pending_imports = 0
        self._system_dirty = False       # a system update (index results) not yet saved

    # state ------------------------------------------------------------
    @property
    def project(self) -> Project:
        return self.stack.current

    @property
    def dirty(self) -> bool:
        """There are changes not written to project.json yet."""
        return not self.stack.is_clean or self._system_dirty

    @property
    def has_media(self) -> bool:
        return bool(self.project.media)

    def _set_save_state(self, state: str) -> None:
        if state != self.save_state:
            self.save_state = state
            self.saveStateChanged.emit(state)

    # edits ------------------------------------------------------------
    def do(self, fn: Callable[..., Project], *args, label: str, coalesce_key: Any = None,
           merge: bool = False, **kwargs) -> bool:
        try:
            pushed = self.stack.do(fn, *args, label=label, coalesce_key=coalesce_key, merge=merge, **kwargs)
        except TimelineError as exc:
            self.message.emit("error", str(exc))
            return False
        if pushed:
            self._edited("edit")
        return pushed

    def undo(self) -> None:
        if self.stack.undo() is not None:
            self._edited("undo")

    def redo(self) -> None:
        if self.stack.redo() is not None:
            self._edited("redo")

    def apply_system(self, fn: Callable[..., Project], *args, **kwargs) -> bool:
        """A change that is not an undo step (derived files ready, take ready): saved like an
        edit, but Undo does not step over it."""
        try:
            new = fn(self.project, *args, **kwargs)
        except TimelineError as exc:
            app_logger.warning(f"Editor system update skipped: {exc}")
            return False
        self.stack.apply_system(new)
        self._system_dirty = True
        self._edited("system")
        return True

    def _edited(self, event: str) -> None:
        self._set_save_state(UNSAVED)
        self._save_timer.start()
        self.changed.emit(event)

    # saving -----------------------------------------------------------
    def save(self) -> bool:
        """Write project.json now (the first save also locks the new project)."""
        self._save_timer.stop()
        if self.stack.is_clean and not self._system_dirty:     # nothing new (a new project undone to empty stays unsaved)
            self._set_save_state(SAVED)
            return True
        self._set_save_state(SAVING)
        p = self.project
        try:
            store = self.session.store
            if not self.persisted:
                store.project_dir(p.id).mkdir(parents=True, exist_ok=True)
                store.acquire_lock(p.id)
            store.save(p)
        except (OSError, ProjectStoreError) as exc:
            app_logger.error(f"Editor save failed: {exc}")
            self._set_save_state(SAVE_FAILED)
            self.message.emit("error", f"រក្សាទុកមិនបាន៖ {exc}")
            return False
        self.persisted = True
        self.session.project = p
        self._system_dirty = False
        self.stack.set_clean()
        self._set_save_state(SAVED)
        return True

    def flush(self) -> None:
        """Save pending changes now (window closing)."""
        if self._save_timer.isActive() or (self.persisted and (not self.stack.is_clean or self._system_dirty)):
            self.save()

    # import -----------------------------------------------------------
    def import_paths(self, paths: Iterable[str]) -> List[str]:
        """Probe the video files in the background and add them to the project.
        Returns the paths accepted (other files are skipped with a message)."""
        accepted = [os.path.abspath(p) for p in paths if p and is_video_path(p)]
        skipped = [p for p in paths if p and not is_video_path(p)]
        if skipped:
            self.message.emit("error", "មិនមែនជាឯកសារវីដេអូ៖ " + ", ".join(os.path.basename(s) for s in skipped))
        if not accepted:
            return []
        self._pending_imports += 1
        self.importStarted.emit(len(accepted))
        probe = self._probe

        def work():
            return [(path, probe(path) if os.path.isfile(path) else None) for path in accepted]

        self._run_async(work, self._imported, self._import_failed)
        return accepted

    def _imported(self, results) -> None:
        self._pending_imports -= 1
        added = []
        with self.stack.macro("នាំចូលវីដេអូ (Import)"):
            for path, info in results:
                media = media_from_probe("m_new", path, info)
                if media.status != "ok":
                    self.message.emit("error", f"អានវីដេអូមិនបាន៖ {os.path.basename(path)}")
                    continue
                before = {m.id for m in self.project.media}
                try:
                    self.stack.do(timeline.import_media, media, label="នាំចូលវីដេអូ (Import)")
                except TimelineError as exc:
                    self.message.emit("error", str(exc))
                    continue
                added += [m.id for m in self.project.media if m.id not in before]
        if added:
            self._edited("edit")
        self.importFinished.emit(added)

    def _import_failed(self, exc: Exception) -> None:
        self._pending_imports -= 1
        app_logger.error(f"Editor import failed: {exc}")
        self.message.emit("error", f"នាំចូលមិនបាន៖ {exc}")
        self.importFinished.emit([])

    def replace_video_path(self, path: str, reset_script: bool = True) -> bool:
        """Probe `path` in the background and immediately switch the active timeline video to it."""
        if not path or not is_video_path(path):
            if path:
                self.message.emit("error", f"មិនមែនជាឯកសារវីដេអូ៖ {os.path.basename(path)}")
            return False
        abs_path = os.path.abspath(path)
        self._pending_imports += 1
        self.importStarted.emit(1)
        probe = self._probe

        def work():
            return abs_path, (probe(abs_path) if os.path.isfile(abs_path) else None)

        def done(res):
            self._pending_imports -= 1
            p_str, info = res
            media = media_from_probe("m_new", p_str, info)
            if media.status != "ok":
                self.message.emit("error", f"អានវីដេអូមិនបាន៖ {os.path.basename(p_str)}")
                self.importFinished.emit([])
                return
            before = {m.id for m in self.project.media}
            ok = self.do(
                timeline.replace_primary_media,
                media,
                reset_script=reset_script,
                label="ប្តូរវីដេអូ (Replace Video)",
            )
            if ok:
                added = [m.id for m in self.project.media if m.id not in before]
                primary = timeline.primary_media(self.project)
                self.importFinished.emit(added or ([primary.id] if primary else []))
            else:
                self.importFinished.emit([])

        self._run_async(work, done, self._import_failed)
        return True

    @property
    def importing(self) -> bool:
        return self._pending_imports > 0
