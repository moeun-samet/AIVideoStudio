"""
Media indexing and relink matching (plan 3.6; P1-6; T-I1..I5). No Tk or Qt here.

Indexing makes three derived files per source video, in the project's `cache/` folder:

- **peaks**: the audio's absolute peak per 1/200 s, mono, as float16 `.npy` (waveforms);
- **sprite**: one JPEG with a thumbnail every `thumbs_interval_us` (160x90 cells, `COLS` per
  row; the interval grows on long videos so there are at most `MAX_THUMBS`);
- **proxy**: 720p H.264 at a constant frame rate with a keyframe every half second, so the
  preview can scrub it (plan 5.2). VFR sources are re-timed to their base rate.

Each step is an FFmpeg subprocess with `-progress` on stdout, so progress and cancel work.
Derived files are keyed by the source's head/tail SHA-256: an unchanged file (reopened,
relinked or imported twice) re-uses them instead of indexing again.

Relink (plan 3.6) scores a candidate file for a missing media record: `exact` (same name and
size, and the head/tail hash matches: accept silently), `same_length` (duration within one
frame and same resolution: accept after the user confirms) or `refused` with the reason.
"""
from __future__ import annotations

import math
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from src.core import timecode
from src.core.media_info import head_tail_sha256
from src.core.timeline import Media, Project

CACHE_DIR = "cache"
PROXY_HEIGHT = 720
PROXY_GOP_S = 0.5
THUMB_SIZE = (160, 90)
THUMB_INTERVAL_US = 1_000_000
MAX_THUMBS = 600
COLS = 10
PEAKS_PER_SEC = 200
PEAKS_RATE = 8000                      # decode rate for peaks: 40 samples per peak
STEPS = ("peaks", "sprite", "proxy")
STEP_WEIGHT = {"peaks": 0.1, "sprite": 0.2, "proxy": 0.7}

ProgressFn = Callable[[str, float], None]      # (step, 0..1 within the step)


class IndexFailed(RuntimeError):
    """An FFmpeg step failed (the message holds the tail of its log)."""


class Cancelled(RuntimeError):
    pass


class Cancel:
    """Set from any thread; the running FFmpeg process is terminated at the next progress line."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    @property
    def is_set(self) -> bool:
        return self._event.is_set()


# ------------------------------------------------------------------ paths and plans
def cache_paths(media_id: str) -> Dict[str, str]:
    """Derived files relative to the project folder."""
    return {"proxy": f"{CACHE_DIR}/{media_id}_proxy{PROXY_HEIGHT}.mp4",
            "thumbs": f"{CACHE_DIR}/{media_id}_thumbs.jpg",
            "peaks": f"{CACHE_DIR}/{media_id}_peaks.npy"}


def thumb_interval_us(duration_us: int) -> int:
    """1 s, or longer so a long video has at most MAX_THUMBS thumbnails (whole ms)."""
    if duration_us <= MAX_THUMBS * THUMB_INTERVAL_US:
        return THUMB_INTERVAL_US
    return int(math.ceil(duration_us / MAX_THUMBS / 1000.0)) * 1000


def sprite_grid(duration_us: int, interval_us: int) -> Tuple[int, int, int]:
    """(thumbnail count, columns, rows)."""
    n = max(1, int(math.ceil(duration_us / max(1, interval_us))))
    cols = min(COLS, n)
    return n, cols, int(math.ceil(n / cols))


def proxy_size(w: int, h: int, rotation: int = 0) -> Tuple[int, int]:
    """Displayed size scaled down to PROXY_HEIGHT (never up), even dimensions."""
    if rotation in (90, 270):
        w, h = h, w
    if w <= 0 or h <= 0:
        return 0, 0
    if h <= PROXY_HEIGHT:
        return w - w % 2, h - h % 2
    out_w = int(round(w * PROXY_HEIGHT / h / 2.0)) * 2
    return out_w, PROXY_HEIGHT


def _fps_arg(fps: Tuple[int, int]) -> str:
    num, den = fps
    return f"{num}/{den}" if den != 1 else str(num)


def proxy_argv(ffmpeg: str, src: str, out: str, media: Media) -> List[str]:
    v = media.video
    w, h = proxy_size(v.w, v.h, v.rotation)
    num, den = v.fps
    gop = max(1, int(round(num / den * PROXY_GOP_S)))
    argv = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1", "-i", src,
            "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", f"scale={w}:{h}:flags=bicubic,format=yuv420p",
            "-r", _fps_arg(v.fps), "-fps_mode", "cfr",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-g", str(gop), "-keyint_min", str(gop),
            "-sc_threshold", "0", "-bf", "0",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "48000",
            "-movflags", "+faststart", out]
    return argv


def sprite_argv(ffmpeg: str, src: str, out: str, duration_us: int) -> List[str]:
    interval = thumb_interval_us(duration_us)
    _n, cols, rows = sprite_grid(duration_us, interval)
    tw, th = THUMB_SIZE
    vf = (f"fps=1000000/{interval},"
          f"scale={tw}:{th}:force_original_aspect_ratio=decrease:flags=bilinear,"
          f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:color=black,tile={cols}x{rows}")
    return [ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1", "-i", src,
            "-an", "-vf", vf, "-frames:v", "1", "-q:v", "4", out]


def peaks_argv(ffmpeg: str, src: str) -> List[str]:
    return [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-i", src, "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", str(PEAKS_RATE), "-f", "s16le", "pipe:1"]


def peaks_from_pcm(pcm_s16le: bytes, rate: int = PEAKS_RATE, per_sec: int = PEAKS_PER_SEC):
    """Absolute peak (0..1) per 1/per_sec of mono s16le audio, as float16."""
    import numpy as np
    pcm = np.frombuffer(pcm_s16le[: len(pcm_s16le) // 2 * 2], dtype=np.int16)
    win = rate // per_sec
    n = int(math.ceil(len(pcm) / win)) if len(pcm) else 0
    if n == 0:
        return np.zeros(0, dtype=np.float16)
    padded = np.zeros(n * win, dtype=np.int32)
    padded[: len(pcm)] = np.abs(pcm.astype(np.int32))
    return (padded.reshape(n, win).max(axis=1) / 32768.0).astype(np.float16)


def load_peaks(path):
    import numpy as np
    try:
        return np.load(str(path), allow_pickle=False)
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ running FFmpeg
def parse_progress(line: str, duration_us: int) -> Optional[float]:
    """Fraction done from an FFmpeg `-progress` line (out_time_us / out_time_ms are µs)."""
    key, _, value = line.strip().partition("=")
    if key not in ("out_time_us", "out_time_ms") or duration_us <= 0:
        return None
    try:
        us = int(value)
    except ValueError:
        return None
    return min(1.0, max(0.0, us / duration_us))


def run_ffmpeg(argv: Sequence[str], duration_us: int, on_progress: ProgressFn, cancel: Cancel,
               step: str = "", capture_stdout: bool = False) -> bytes:
    """Run one step and return its stdout when `capture_stdout` (peaks); otherwise stdout is
    FFmpeg's `-progress` stream. Raises Cancelled or IndexFailed."""
    from src.utils.platform_utils import no_window_flags
    proc = subprocess.Popen(list(argv), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, creationflags=no_window_flags())
    out, err = bytearray(), bytearray()

    def drain(stream, sink):
        for chunk in iter(lambda: stream.read(1 << 16), b""):
            sink.extend(chunk)

    def progress(stream):
        for raw in iter(stream.readline, b""):
            frac = parse_progress(raw.decode("utf-8", "replace"), duration_us)
            if frac is not None and not cancel.is_set:
                on_progress(step, frac)

    readers = [threading.Thread(target=drain, args=(proc.stderr, err), daemon=True),
               threading.Thread(target=drain if capture_stdout else progress,
                                args=(proc.stdout, out) if capture_stdout else (proc.stdout,), daemon=True)]
    for t in readers:
        t.start()
    while proc.poll() is None:
        if cancel.is_set:
            proc.terminate()
        try:
            proc.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            pass
    for t in readers:
        t.join()
    if cancel.is_set:
        raise Cancelled(step)
    if proc.returncode != 0:
        msg = err.decode("utf-8", "replace").strip()[-2000:]
        raise IndexFailed(f"{step}: FFmpeg exited with {proc.returncode}: {msg}")
    on_progress(step, 1.0)
    return bytes(out)


# ------------------------------------------------------------------ indexing
@dataclass
class IndexResult:
    media_id: str
    source_sha: str
    derived: Dict[str, object] = field(default_factory=dict)
    reused: bool = False


def derived_record(media: Media, paths: Mapping[str, str], source_sha: str) -> Dict[str, object]:
    duration = media.duration_us
    rec: Dict[str, object] = {"source_sha": source_sha}
    if "proxy" in paths:
        rec["proxy"] = paths["proxy"]
    if "thumbs" in paths:
        interval = thumb_interval_us(duration)
        _n, cols, _rows = sprite_grid(duration, interval)
        rec.update({"thumbs": paths["thumbs"], "thumbs_interval_us": interval,
                    "thumb_size": list(THUMB_SIZE), "thumbs_cols": cols})
    if "peaks" in paths:
        rec.update({"peaks": paths["peaks"], "peaks_per_sec": PEAKS_PER_SEC})
    return rec


def derived_path(media: Media, key: str, project_dir) -> Optional[str]:
    """A derived file of the media ("proxy", "thumbs", "peaks") when it exists and was made
    from the media's current bytes."""
    d = media.derived or {}
    sha = media.fingerprint.head_tail_sha256
    if not d.get(key) or not sha or d.get("source_sha") != sha or project_dir is None:
        return None
    path = os.path.normpath(os.path.join(str(project_dir), str(d[key])))   # stored with "/"
    return path if os.path.isfile(path) else None


def complete(derived: Mapping[str, object], project_dir, needs_audio: bool) -> bool:
    """All derived files of a record exist."""
    keys = ["proxy", "thumbs"] + (["peaks"] if needs_audio else [])
    return all(derived.get(k) and (Path(project_dir) / str(derived[k])).is_file() for k in keys)


def reusable(project: Project, media: Media, project_dir, source_sha: str) -> Optional[Dict[str, object]]:
    """Derived files already made from the same bytes: this media's own (reopened, relinked)
    or another media record's in the project (the same file imported twice)."""
    needs_audio = bool(media.audio and media.audio.present)
    for m in [media] + [o for o in project.media if o.id != media.id]:
        d = m.derived or {}
        if d.get("source_sha") == source_sha and complete(d, project_dir, needs_audio):
            return dict(d)
    return None


def _safe_replace(src: Path, dst: Path, attempts: int = 6) -> None:
    """Windows-resilient atomic replace retrying brief Defender/QMediaPlayer file locks."""
    last_err: Optional[OSError] = None
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            last_err = exc
            time.sleep(0.12 * (i + 1))
    if last_err is not None:
        raise last_err


def index_media(project: Project, media_id: str, project_dir, ffmpeg: Optional[str] = None,
                on_progress: ProgressFn = lambda step, frac: None, cancel: Optional[Cancel] = None,
                run: Callable = run_ffmpeg) -> IndexResult:
    """Make (or re-use) the derived files of one media record. `project` is a snapshot; the
    caller applies the result as a system update."""
    media = project.media_by_id(media_id)
    cancel = cancel or Cancel()
    sha = head_tail_sha256(media.path)
    found = reusable(project, media, project_dir, sha)
    if found is not None:
        for step in STEPS:
            on_progress(step, 1.0)
        return IndexResult(media_id, sha, found, reused=True)
    if ffmpeg is None:
        from src.utils.ffmpeg_utils import get_ffmpeg_binary
        ffmpeg = get_ffmpeg_binary()
    root = Path(project_dir)
    (root / CACHE_DIR).mkdir(parents=True, exist_ok=True)
    rel = cache_paths(media_id)
    made: Dict[str, str] = {}
    duration = media.duration_us
    if media.audio and media.audio.present:
        pcm = run(peaks_argv(ffmpeg, media.path), duration, on_progress, cancel, "peaks", True)
        import numpy as np
        tmp = root / (rel["peaks"] + ".part.npy")
        np.save(str(tmp), peaks_from_pcm(pcm))
        _safe_replace(tmp, root / rel["peaks"])
        made["peaks"] = rel["peaks"]
    else:
        on_progress("peaks", 1.0)
    if media.video is not None:
        for step, argv_fn in (("sprite", lambda out: sprite_argv(ffmpeg, media.path, out, duration)),
                              ("proxy", lambda out: proxy_argv(ffmpeg, media.path, out, media))):
            final = root / rel["thumbs" if step == "sprite" else "proxy"]
            part = final.with_name(final.stem + ".part" + final.suffix)
            try:
                run(argv_fn(str(part)), duration, on_progress, cancel, step)
                _safe_replace(part, final)
            finally:
                if part.exists():
                    try:
                        part.unlink()
                    except OSError:
                        pass
            made["thumbs" if step == "sprite" else "proxy"] = str(final.relative_to(root)).replace(os.sep, "/")
    return IndexResult(media_id, sha, derived_record(media, made, sha))


def overall(step: str, frac: float) -> float:
    """Progress of the whole job from one step's progress."""
    done = 0.0
    for s in STEPS:
        if s == step:
            return done + STEP_WEIGHT[s] * frac
        done += STEP_WEIGHT[s]
    return done


def apply_result(project: Project, result: IndexResult) -> Project:
    """The project with the derived files recorded and the media marked ok (a system update)."""
    p = project.copy()
    m = p.media_by_id(result.media_id)
    m.derived = dict(result.derived)
    m.status = "ok"
    return p


def needs_index(project: Project, project_dir) -> List[str]:
    """Video media whose derived files are missing or were made from other bytes."""
    out = []
    for m in project.media:
        if m.status in ("missing", "error") or m.video is None:
            continue
        d = m.derived or {}
        if d.get("source_sha") != m.fingerprint.head_tail_sha256 or \
                not complete(d, project_dir, bool(m.audio and m.audio.present)):
            out.append(m.id)
    return out


# ------------------------------------------------------------------ relink (plan 3.6)
EXACT, SAME_LENGTH, REFUSED = "exact", "same_length", "refused"


@dataclass(frozen=True)
class RelinkMatch:
    kind: str
    path: str
    reason: str = ""

    @property
    def accepted(self) -> bool:
        return self.kind != REFUSED


def missing_media(project: Project) -> List[str]:
    return [m.id for m in project.media if not m.path or not os.path.isfile(m.path)]


def score_candidate(media: Media, path: str, probe: Callable[[str], Optional[Mapping]]) -> RelinkMatch:
    """How a candidate file matches a missing media record (plan 3.6, step 3)."""
    if not os.path.isfile(path):
        return RelinkMatch(REFUSED, path, "រកមិនឃើញឯកសារ (file not found)")
    fp = media.fingerprint
    same_name = os.path.basename(path).casefold() == os.path.basename(media.path).casefold()
    if same_name and fp.size and os.path.getsize(path) == fp.size and fp.head_tail_sha256:
        if head_tail_sha256(path) == fp.head_tail_sha256:
            return RelinkMatch(EXACT, path)
    info = probe(path)
    if not info or not info.get("has_video"):
        return RelinkMatch(REFUSED, path, "មិនមែនជាវីដេអូ (not a video)")
    v = media.video
    num, den = v.fps if v else (30, 1)
    frame = timecode.frame_to_us(1, num, den)
    dur = int(info.get("duration_us") or 0)
    if abs(dur - media.duration_us) > frame:
        return RelinkMatch(REFUSED, path, f"រយៈពេលខុសគ្នា (duration {timecode.format_cc(dur, True)} ≠ "
                                          f"{timecode.format_cc(media.duration_us, True)})")
    if v and (int(info.get("w") or 0), int(info.get("h") or 0)) != (v.w, v.h):
        return RelinkMatch(REFUSED, path, f"ទំហំរូបភាពខុសគ្នា (size {info.get('w')}×{info.get('h')} ≠ "
                                          f"{v.w}×{v.h})")
    return RelinkMatch(SAME_LENGTH, path, "ឯកសារផ្សេង ប៉ុន្តែប្រវែងដូចគ្នា (a different file with the same length)")


def batch_candidates(project: Project, relinked_id: str, new_path: str,
                     missing: Optional[Iterable[str]] = None) -> Dict[str, str]:
    """After one media moved from folder A to B, the other missing media found under B with
    the same path relative to A (plan 3.6, step 4)."""
    old = project.media_by_id(relinked_id).path
    old_dir, new_dir = os.path.dirname(old), os.path.dirname(new_path)
    ids = list(missing) if missing is not None else missing_media(project)
    out: Dict[str, str] = {}
    for mid in ids:
        if mid == relinked_id:
            continue
        m = project.media_by_id(mid)
        try:
            rel = os.path.relpath(m.path, old_dir)
        except ValueError:          # another drive on Windows
            continue
        if rel.startswith(os.pardir):
            continue
        cand = os.path.normpath(os.path.join(new_dir, rel))
        if os.path.isfile(cand):
            out[mid] = cand
    return out


def mark_missing(project: Project) -> Project:
    """The open-time check (plan 3.6, step 1): media whose file is gone get status `missing`,
    and a missing one whose file is back is `ok` again. Returns the project itself when
    nothing changed."""
    gone = set(missing_media(project))
    if all((m.status == "missing") == (m.id in gone) for m in project.media
           if m.status in ("ok", "missing")):
        return project
    p = project.copy()
    for m in p.media:
        if m.id in gone and m.status == "ok":
            m.status = "missing"
        elif m.id not in gone and m.status == "missing":
            m.status = "ok"
    return p


def relink_all(project: Project, relinks: Iterable[Tuple[str, str, object]]) -> Project:
    """Several relinks (one file, then the batch found next to it) as one undoable edit."""
    p = project
    for media_id, new_path, fp in relinks:
        p = relink(p, media_id, new_path, fp)
    return p


def relink(project: Project, media_id: str, new_path: str, fingerprint) -> Project:
    """An undoable edit: the media points at the new file. Derived files stay when the bytes
    are the same (the next index run re-uses them), otherwise they are rebuilt."""
    p = project.copy()
    m = p.media_by_id(media_id)
    m.path = os.path.abspath(new_path)
    m.fingerprint = fingerprint
    m.status = "ok"
    return p
