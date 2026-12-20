"""
The narration heard in the preview (plan P3-5): the narration master, mixed by
`narration_mixer.render` exactly as the export mixes it, re-rendered in the background a
moment after the narration changes (an edit, a take that arrives, a timing policy).

Takes whose file is not there yet are left silent, but they keep their place, so the other
clips' slots and tempos are the export's. Each take is processed once (tempo and level) and
kept in a cache, so a re-render after one edit only redoes the clips that changed. Every
render goes to a new file (`<project>/preview/narration-<n>.wav`): mpv adds it as a second
audio track and drops the old one, so the playhead never moves (`PlayerController.set_narration`).
`ready(path)` carries the new file, or None when there is nothing to hear.
"""
import hashlib
import json
from pathlib import Path
from typing import Callable, Dict, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from src.core.logger import app_logger
from src.core.timeline import Project, timeline_length
from src.services import narration_mixer
from src.ui_qt.bridge import call_async

DELAY_MS = 350
PREVIEW_DIR = "preview"
CACHE_LIMIT = 400                     # processed takes kept


def audible(p: Project, project_dir) -> Project:
    """The project as the preview can play it now: clips whose take file is missing keep
    their place but no take (the layout skips them, their slot stays)."""
    q = p.copy()
    root = Path(project_dir)
    for c in q.timeline.voice.clips:
        take = q.takes.get(c.take) if c.take else None
        if take is None or not (root / take.file).is_file():
            c.take = None
    return q


def mix_key(p: Project) -> str:
    """What the narration master depends on; an unchanged key needs no new render."""
    voice = p.timeline.voice
    clips = [(c.id, c.segment, c.start_us, c.take, c.trim_in_us, c.trim_out_us, c.tempo, c.gain_db,
              c.fade_in_us, c.fade_out_us) for c in sorted(voice.clips, key=lambda c: c.start_us)]
    durations = {h: t.duration_us for h, t in p.takes.items() if any(c[3] == h for c in clips)}
    policies = {s.id: s.timing_policy for s in p.segments}
    state = [clips, durations, policies, voice.muted, voice.gain,
             p.settings.get("timing_policy"), p.settings.get("max_tempo"), timeline_length(p)]
    return hashlib.sha1(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()


class NarrationPreview(QObject):
    ready = Signal(object)            # str path, or None

    def __init__(self, render: Optional[Callable] = None, run_async: Callable = call_async,
                 delay_ms: int = DELAY_MS, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._render = render or narration_mixer.render
        self._run_async = run_async
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self._start)
        self._wanted: Optional[tuple] = None      # (project, project_dir)
        self._busy = False
        self._again = False
        self._key: Optional[str] = None           # of the file last made (or None: silence)
        self._seq = 0
        self.path: Optional[str] = None
        self.cache: Dict[tuple, object] = {}
        self.renders = 0
        self._closed = False

    def schedule(self, p: Project, project_dir) -> None:
        if self._closed:
            return
        self._wanted = (p, project_dir)
        self._timer.start()

    def flush(self) -> None:
        """Render now (tests, and before playing)."""
        if self._timer.isActive():
            self._timer.stop()
            self._start()

    def close(self) -> None:
        self._closed = True
        self._timer.stop()

    def _start(self) -> None:
        if self._closed or self._wanted is None:
            return
        if self._busy:
            self._again = True
            return
        p, project_dir = self._wanted
        if project_dir is None or not p.timeline.voice.clips:
            self._publish(None, None)
            return
        q = audible(p, project_dir)
        key = mix_key(q)
        if key == self._key:
            return
        if not any(c.take for c in q.timeline.voice.clips) or q.timeline.voice.muted:
            self._publish(None, key)
            return
        self._seq += 1
        out = Path(project_dir) / PREVIEW_DIR / f"narration-{self._seq}.wav"
        self._busy = True
        cache = self.cache
        if len(cache) > CACHE_LIMIT:
            cache.clear()

        def work():
            self._render(q, project_dir, out, cache=cache)
            return str(out)

        def done(path):
            self._busy = False
            self.renders += 1
            self._publish(path, key)
            self._prune(Path(project_dir), keep={path, self._previous})
            self._continue()

        def failed(exc):
            self._busy = False
            app_logger.warning(f"Preview narration not mixed: {exc}")
            self._continue()

        self._previous = self.path
        self._run_async(work, done, failed)

    _previous: Optional[str] = None

    def _continue(self) -> None:
        if self._again and not self._closed:
            self._again = False
            self._start()

    def _publish(self, path: Optional[str], key: Optional[str]) -> None:
        self._key = key
        if path != self.path:
            self.path = path
            self.ready.emit(path)

    @staticmethod
    def _prune(root: Path, keep) -> None:
        """Older renders go; the current one and the one mpv may still be reading stay."""
        folder = root / PREVIEW_DIR
        keep = {str(k) for k in keep if k}
        for f in folder.glob("narration-*.wav"):
            if str(f) not in keep:
                try:
                    f.unlink()
                except OSError:
                    pass
