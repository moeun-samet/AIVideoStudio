"""
The v2 project model (plan 3.2) and its pure edit operations (plan 3.3).

- Dataclasses for the parts with rules (media, segments, takes, tracks, clips, markers);
  free-form sections (generation, subtitle styles, export, ui, media.derived) stay dicts.
  Unknown keys are kept in `extra` and written back, so a newer file survives a round trip.
- Time is integer microseconds (`*_us`); src/core/timecode.py is the only converter.
- Every edit operation is pure: it returns a new Project and never changes its input, which
  makes undo (core/commands.py) a matter of keeping states or patches.
- After every video edit the anchored voice clips are re-resolved (resolve_anchors): a voice
  clip follows the source moment its segment is anchored to; when that moment was cut out the
  clip stays at the cut point and is flagged `orphaned`, never deleted.

No Tk or Qt here: both UIs and the services use this module, and pytest tests it headless.
"""
from __future__ import annotations

import copy
import os
import secrets
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, fields
from typing import Any, ClassVar, Dict, List, Optional, Sequence, Tuple

from src.core import timecode as tc

SCHEMA_VERSION = 2
TIMING_POLICIES = ("fit", "push", "overlap")
ANCHOR_MODES = ("video", "free")
MEDIA_STATUSES = ("ok", "missing", "indexing", "error")
TRACK_ORDER = ("video", "orig_audio", "voice", "sub")  # stored order (drawn: sub, voice, video, orig)
ID_PREFIXES = {"media": "m_", "segment": "s_", "video_clip": "c_", "voice_clip": "v_",
               "subtitle_clip": "t_", "marker": "mk_"}
AUDIO_ONLY_FPS = (1000, 1)  # media without video snap to 1 ms


class TimelineError(ValueError):
    """An edit that cannot be applied (bad id, overlap, out of range...)."""


# ------------------------------------------------------------------ helpers
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ulid(now_ms: Optional[int] = None) -> str:
    """26-character ULID: 48-bit millisecond time + 80 random bits, Crockford base32."""
    ms = int(time.time() * 1000) if now_ms is None else now_ms
    value = (ms << 80) | secrets.randbits(80)
    return "".join(_CROCKFORD[(value >> (5 * i)) & 31] for i in reversed(range(26)))


def new_project_id() -> str:
    return "proj_" + new_ulid()


def _split_known(d: Dict[str, Any], cls) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    names = {f.name for f in fields(cls)} - {"extra"}
    known = {k: v for k, v in d.items() if k in names}
    extra = {k: v for k, v in d.items() if k not in names}
    return known, extra


def _with_extra(out: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    for k, v in extra.items():
        out.setdefault(k, copy.deepcopy(v))
    return out


# ------------------------------------------------------------------ media
@dataclass
class VideoInfo:
    w: int = 0
    h: int = 0
    fps: Tuple[int, int] = (30, 1)
    vfr: bool = False
    rotation: int = 0
    codec: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "VideoInfo":
        known, extra = _split_known(d, cls)
        if "fps" in known:
            known["fps"] = tuple(int(x) for x in known["fps"])
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"w": self.w, "h": self.h, "fps": list(self.fps), "vfr": self.vfr,
                            "rotation": self.rotation, "codec": self.codec}, self.extra)


@dataclass
class AudioInfo:
    present: bool = False
    sample_rate: int = 0
    channels: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AudioInfo":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"present": self.present, "sample_rate": self.sample_rate,
                            "channels": self.channels}, self.extra)


@dataclass
class Fingerprint:
    size: int = 0
    mtime_ns: int = 0
    head_tail_sha256: str = ""
    duration_us: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Fingerprint":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"size": self.size, "mtime_ns": self.mtime_ns,
                            "head_tail_sha256": self.head_tail_sha256,
                            "duration_us": self.duration_us}, self.extra)


@dataclass
class Media:
    id: str
    path: str
    duration_us: int
    video: Optional[VideoInfo] = None
    audio: AudioInfo = field(default_factory=AudioInfo)
    fingerprint: Fingerprint = field(default_factory=Fingerprint)
    derived: Dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def fps(self) -> Tuple[int, int]:
        return self.video.fps if self.video else AUDIO_ONLY_FPS

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Media":
        known, extra = _split_known(d, cls)
        known["video"] = VideoInfo.from_dict(known["video"]) if known.get("video") else None
        known["audio"] = AudioInfo.from_dict(known.get("audio") or {})
        known["fingerprint"] = Fingerprint.from_dict(known.get("fingerprint") or {})
        known["derived"] = dict(known.get("derived") or {})
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({
            "id": self.id, "path": self.path, "fingerprint": self.fingerprint.to_dict(),
            "duration_us": self.duration_us,
            "video": self.video.to_dict() if self.video else None,
            "audio": self.audio.to_dict(), "derived": copy.deepcopy(self.derived),
            "status": self.status,
        }, self.extra)


# ------------------------------------------------------------------ script
@dataclass
class Anchor:
    media: str
    src_us: int
    clip: Optional[str] = None  # the video clip that held the moment when it was set (tie-break)
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Anchor":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        out = {"media": self.media, "src_us": self.src_us}
        if self.clip is not None:
            out["clip"] = self.clip
        return _with_extra(out, self.extra)


@dataclass
class Segment:
    id: str
    text: str = ""
    voice: Optional[Dict[str, Any]] = None   # None = project default
    speed: Optional[float] = None
    pitch: Optional[str] = None
    timing_policy: Optional[str] = None
    anchor: Optional[Anchor] = None
    last_error: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.text = unicodedata.normalize("NFC", self.text or "")

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Segment":
        known, extra = _split_known(d, cls)
        known["anchor"] = Anchor.from_dict(known["anchor"]) if known.get("anchor") else None
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({
            "id": self.id, "text": self.text, "voice": copy.deepcopy(self.voice), "speed": self.speed,
            "pitch": self.pitch, "timing_policy": self.timing_policy,
            "anchor": self.anchor.to_dict() if self.anchor else None, "last_error": self.last_error,
        }, self.extra)


@dataclass
class Take:
    file: str
    duration_us: int
    engine: str = "edge"
    voice_id: str = ""
    created_at: str = ""
    peak_dbfs: Optional[float] = None
    authentic: bool = True
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Take":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"file": self.file, "duration_us": self.duration_us, "engine": self.engine,
                            "voice_id": self.voice_id, "created_at": self.created_at,
                            "peak_dbfs": self.peak_dbfs, "authentic": self.authentic}, self.extra)


# ------------------------------------------------------------------ clips
@dataclass
class VideoClip:
    id: str
    media: str
    src_in_us: int
    src_out_us: int
    start_us: int
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def duration_us(self) -> int:
        return self.src_out_us - self.src_in_us

    @property
    def end_us(self) -> int:
        return self.start_us + self.duration_us

    def contains(self, t_us: int) -> bool:
        return self.start_us <= t_us < self.end_us

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "VideoClip":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"id": self.id, "media": self.media, "src_in_us": self.src_in_us,
                            "src_out_us": self.src_out_us, "start_us": self.start_us}, self.extra)


@dataclass
class VoiceClip:
    id: str
    segment: str
    start_us: int
    take: Optional[str] = None
    tempo: float = 1.0
    gain_db: float = 0.0
    trim_in_us: int = 0
    trim_out_us: Optional[int] = None
    fade_in_us: int = 15_000
    fade_out_us: int = 15_000
    anchor_mode: str = "video"
    orphaned: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "VoiceClip":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": self.id, "segment": self.segment, "take": self.take, "start_us": self.start_us,
               "tempo": self.tempo, "gain_db": self.gain_db, "trim_in_us": self.trim_in_us,
               "trim_out_us": self.trim_out_us, "fade_in_us": self.fade_in_us,
               "fade_out_us": self.fade_out_us, "anchor_mode": self.anchor_mode}
        if self.orphaned:
            out["orphaned"] = True
        return _with_extra(out, self.extra)


@dataclass
class SubtitleClip:
    id: str
    segment: str
    start_us: int
    end_us: int
    linked: bool = True
    text_override: Optional[str] = None
    style: str = "default"
    pos_override: Optional[List[float]] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SubtitleClip":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"id": self.id, "segment": self.segment, "linked": self.linked,
                            "start_us": self.start_us, "end_us": self.end_us,
                            "text_override": self.text_override, "style": self.style,
                            "pos_override": copy.deepcopy(self.pos_override)}, self.extra)


@dataclass
class Marker:
    id: str
    t_us: int
    label: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Marker":
        known, extra = _split_known(d, cls)
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"id": self.id, "t_us": self.t_us, "label": self.label}, self.extra)


# ------------------------------------------------------------------ tracks
def _default_duck() -> Dict[str, Any]:
    return {"enabled": True, "threshold": 0.025, "ratio": 4.5, "attack_ms": 40, "release_ms": 260}


@dataclass
class Track:
    """One of the four tracks. Clip type depends on kind; orig_audio has no clips."""
    id: str
    kind: str
    clips: List[Any] = field(default_factory=list)
    locked: bool = False
    hidden: bool = False
    muted: bool = False
    gain: float = 1.0
    linked_to: Optional[str] = None
    duck: Optional[Dict[str, Any]] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    _CLIP_TYPES: ClassVar[Dict[str, Any]] = {"video": VideoClip, "voice": VoiceClip, "subtitle": SubtitleClip}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Track":
        known, extra = _split_known(d, cls)
        clip_cls = cls._CLIP_TYPES.get(known.get("kind"))
        known["clips"] = [clip_cls.from_dict(c) for c in known.get("clips", [])] if clip_cls else []
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "kind": self.kind}
        if self.kind == "orig_audio":
            out.update({"linked_to": self.linked_to, "gain": self.gain, "muted": self.muted,
                        "locked": self.locked, "hidden": self.hidden,
                        "duck": copy.deepcopy(self.duck)})
        else:
            if self.kind != "video":
                out["muted"] = self.muted
            out.update({"locked": self.locked, "hidden": self.hidden})
            if self.kind == "voice":
                out["gain"] = self.gain
            out["clips"] = [c.to_dict() for c in self.clips]
        return _with_extra(out, self.extra)


def default_tracks() -> List[Track]:
    return [
        Track(id="video", kind="video"),
        Track(id="orig_audio", kind="orig_audio", linked_to="video", gain=0.15, duck=_default_duck()),
        Track(id="voice", kind="voice"),
        Track(id="sub", kind="subtitle"),
    ]


@dataclass
class Timeline:
    tracks: List[Track] = field(default_factory=default_tracks)
    markers: List[Marker] = field(default_factory=list)
    in_us: Optional[int] = None
    out_us: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def track(self, track_id: str) -> Track:
        for t in self.tracks:
            if t.id == track_id:
                return t
        raise TimelineError(f"no track {track_id!r}")

    @property
    def video(self) -> Track:
        return self.track("video")

    @property
    def voice(self) -> Track:
        return self.track("voice")

    @property
    def sub(self) -> Track:
        return self.track("sub")

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Timeline":
        known, extra = _split_known(d, cls)
        known["tracks"] = [Track.from_dict(t) for t in known.get("tracks", [])] or default_tracks()
        known["markers"] = [Marker.from_dict(m) for m in known.get("markers", [])]
        return cls(**known, extra=extra)

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({"tracks": [t.to_dict() for t in self.tracks],
                            "markers": [m.to_dict() for m in self.markers],
                            "in_us": self.in_us, "out_us": self.out_us}, self.extra)


# ------------------------------------------------------------------ project
def default_settings() -> Dict[str, Any]:
    return {
        "canvas": {"aspect": "original", "w": 1920, "h": 1080},
        "default_voice": {"engine": "edge", "voice_id": "piseth", "label": ""},
        "default_speed": 1.0, "default_pitch": "+0Hz",
        "timing_policy": "fit", "max_tempo": 1.35, "min_tempo": 0.85,
        "sample_rate": 48000,
    }


@dataclass
class Project:
    id: str
    title: str = ""
    category: str = "General"
    created_at: str = ""
    updated_at: str = ""
    app_version: str = ""
    generation: Dict[str, Any] = field(default_factory=dict)
    settings: Dict[str, Any] = field(default_factory=default_settings)
    media: List[Media] = field(default_factory=list)
    segments: List[Segment] = field(default_factory=list)
    takes: Dict[str, Take] = field(default_factory=dict)
    timeline: Timeline = field(default_factory=Timeline)
    subtitle_styles: Dict[str, Any] = field(default_factory=dict)
    export: Dict[str, Any] = field(default_factory=dict)
    ui: Dict[str, Any] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION
    extra: Dict[str, Any] = field(default_factory=dict)

    # lookups -------------------------------------------------------
    def media_by_id(self, media_id: str) -> Media:
        for m in self.media:
            if m.id == media_id:
                return m
        raise TimelineError(f"no media {media_id!r}")

    def segment_by_id(self, segment_id: str) -> Segment:
        for s in self.segments:
            if s.id == segment_id:
                return s
        raise TimelineError(f"no segment {segment_id!r}")

    def clip_by_id(self, clip_id: str) -> Tuple[Track, Any]:
        for t in self.timeline.tracks:
            for c in t.clips:
                if c.id == clip_id:
                    return t, c
        raise TimelineError(f"no clip {clip_id!r}")

    def all_ids(self) -> List[str]:
        ids = [m.id for m in self.media] + [s.id for s in self.segments]
        ids += [c.id for t in self.timeline.tracks for c in t.clips]
        ids += [m.id for m in self.timeline.markers]
        return ids

    def next_id(self, kind: str) -> str:
        """The next free id for a kind ('video_clip' -> 'c_7')."""
        prefix = ID_PREFIXES[kind]
        n = 0
        for i in self.all_ids():
            if i.startswith(prefix) and i[len(prefix):].isdigit():
                n = max(n, int(i[len(prefix):]))
        return f"{prefix}{n + 1}"

    # serialisation -------------------------------------------------
    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Project":
        if d.get("schema_version") != SCHEMA_VERSION:
            raise TimelineError(f"unsupported schema_version {d.get('schema_version')!r}")
        known, extra = _split_known(d, cls)
        settings = default_settings()
        settings.update(copy.deepcopy(known.get("settings") or {}))
        known["settings"] = settings
        known["media"] = [Media.from_dict(m) for m in known.get("media", [])]
        known["segments"] = [Segment.from_dict(s) for s in known.get("segments", [])]
        known["takes"] = {h: Take.from_dict(t) for h, t in (known.get("takes") or {}).items()}
        known["timeline"] = Timeline.from_dict(known.get("timeline") or {})
        for key in ("generation", "subtitle_styles", "export", "ui"):
            known[key] = copy.deepcopy(known.get(key) or {})
        from src.core import subtitle_style     # the develop editor's top-level style keys (Phase 4)
        known["subtitle_styles"], known["export"] = subtitle_style.normalize(known["subtitle_styles"],
                                                                             known["export"])
        return cls(**known, extra=copy.deepcopy(extra))

    def to_dict(self) -> Dict[str, Any]:
        return _with_extra({
            "schema_version": self.schema_version, "id": self.id, "title": self.title,
            "category": self.category, "created_at": self.created_at, "updated_at": self.updated_at,
            "app_version": self.app_version, "generation": copy.deepcopy(self.generation),
            "settings": copy.deepcopy(self.settings),
            "media": [m.to_dict() for m in self.media],
            "segments": [s.to_dict() for s in self.segments],
            "takes": {h: t.to_dict() for h, t in self.takes.items()},
            "timeline": self.timeline.to_dict(),
            "subtitle_styles": copy.deepcopy(self.subtitle_styles),
            "export": copy.deepcopy(self.export), "ui": copy.deepcopy(self.ui),
        }, self.extra)

    def copy(self) -> "Project":
        return copy.deepcopy(self)


def new_project(title: str = "", project_id: Optional[str] = None, **kw) -> Project:
    """An empty v2 project. New projects use the `fit` timing policy (plan 3.2)."""
    return Project(id=project_id or new_project_id(), title=title, **kw)


# ------------------------------------------------------------------ validation
def validate(p: Project) -> List[str]:
    """Every rule broken by `p` (empty when valid). Never raises."""
    errs: List[str] = []
    if p.schema_version != SCHEMA_VERSION:
        errs.append(f"schema_version must be {SCHEMA_VERSION}")
    counts = Counter(p.all_ids())
    dups = sorted(i for i, n in counts.items() if n > 1)
    if dups:
        errs.append(f"duplicate ids: {dups}")
    if p.settings.get("timing_policy") not in TIMING_POLICIES:
        errs.append(f"settings.timing_policy {p.settings.get('timing_policy')!r} is not one of {TIMING_POLICIES}")

    media = {m.id: m for m in p.media}
    for m in p.media:
        if not m.id.startswith("m_"):
            errs.append(f"media id {m.id!r} must start with m_")
        if m.status not in MEDIA_STATUSES:
            errs.append(f"media {m.id}: status {m.status!r}")
        if m.duration_us < 0:
            errs.append(f"media {m.id}: negative duration")
        if m.video and (m.video.fps[0] <= 0 or m.video.fps[1] <= 0):
            errs.append(f"media {m.id}: bad fps {m.video.fps}")

    segments = {s.id: s for s in p.segments}
    for s in p.segments:
        if s.timing_policy is not None and s.timing_policy not in TIMING_POLICIES:
            errs.append(f"segment {s.id}: timing_policy {s.timing_policy!r}")
        if s.anchor and s.anchor.media not in media:
            errs.append(f"segment {s.id}: anchor media {s.anchor.media!r} does not exist")
        if s.anchor and s.anchor.src_us < 0:
            errs.append(f"segment {s.id}: negative anchor")

    kinds = [t.id for t in p.timeline.tracks]
    if kinds != list(TRACK_ORDER):
        errs.append(f"tracks must be {list(TRACK_ORDER)} in that order, got {kinds}")
        return errs

    prev_end = 0
    for c in p.timeline.video.clips:
        if c.media not in media:
            errs.append(f"video clip {c.id}: media {c.media!r} does not exist")
            continue
        m = media[c.media]
        if c.src_in_us < 0 or c.src_out_us <= c.src_in_us:
            errs.append(f"video clip {c.id}: source range [{c.src_in_us}, {c.src_out_us}) is empty or negative")
        if m.duration_us and c.src_out_us > m.duration_us:
            errs.append(f"video clip {c.id}: ends past the media ({c.src_out_us} > {m.duration_us})")
        if c.start_us < prev_end:
            errs.append(f"video clip {c.id}: overlaps or is out of order at {c.start_us}")
        prev_end = max(prev_end, c.end_us)

    voiced = set()
    for c in p.timeline.voice.clips:
        if c.segment not in segments:
            errs.append(f"voice clip {c.id}: segment {c.segment!r} does not exist")
        if c.take is not None and c.take not in p.takes:
            errs.append(f"voice clip {c.id}: take {c.take!r} does not exist")
        if c.anchor_mode not in ANCHOR_MODES:
            errs.append(f"voice clip {c.id}: anchor_mode {c.anchor_mode!r}")
        if c.anchor_mode == "video" and c.segment in segments and segments[c.segment].anchor is None:
            errs.append(f"voice clip {c.id}: anchored but segment {c.segment} has no anchor")
        if not 0 < c.tempo <= 4:
            errs.append(f"voice clip {c.id}: tempo {c.tempo} out of range")
        if c.start_us < 0:
            errs.append(f"voice clip {c.id}: negative start")
        if c.segment in voiced:
            errs.append(f"segment {c.segment} has more than one voice clip")
        voiced.add(c.segment)

    for c in p.timeline.sub.clips:
        if c.segment not in segments:
            errs.append(f"subtitle clip {c.id}: segment {c.segment!r} does not exist")
        if c.end_us <= c.start_us or c.start_us < 0:
            errs.append(f"subtitle clip {c.id}: empty or negative span")

    for mk in p.timeline.markers:
        if mk.t_us < 0:
            errs.append(f"marker {mk.id}: negative time")
    tl = p.timeline
    if tl.in_us is not None and tl.out_us is not None and tl.out_us <= tl.in_us:
        errs.append("timeline out point must be after the in point")
    return errs


def check(p: Project) -> Project:
    errs = validate(p)
    if errs:
        raise TimelineError("; ".join(errs))
    return p


# ------------------------------------------------------------------ time mapping (3.3)
def timeline_length(p: Project) -> int:
    clips = p.timeline.video.clips
    return max((c.end_us for c in clips), default=0)


def clip_at(p: Project, t_us: int) -> Optional[VideoClip]:
    for c in p.timeline.video.clips:
        if c.contains(t_us):
            return c
    return None


def timeline_to_source(p: Project, t_us: int) -> Optional[Tuple[VideoClip, str, int]]:
    """(clip, media id, source µs) shown at timeline time t, or None in a gap."""
    c = clip_at(p, t_us)
    if c is None:
        return None
    return c, c.media, c.src_in_us + (t_us - c.start_us)


def source_to_timeline(p: Project, media_id: str, src_us: int) -> List[Tuple[int, VideoClip]]:
    """Every timeline time (with its clip) that shows source moment src_us of media_id."""
    out = []
    for c in p.timeline.video.clips:
        if c.media == media_id and c.src_in_us <= src_us < c.src_out_us:
            out.append((c.start_us + (src_us - c.src_in_us), c))
    return out


def snap_for_media(p: Project, media_id: str, us: int) -> int:
    num, den = p.media_by_id(media_id).fps
    return tc.snap_to_frame(us, num, den)


def _min_frame_us(p: Project, media_id: str) -> int:
    num, den = p.media_by_id(media_id).fps
    return tc.frame_to_us(1, num, den)


# ------------------------------------------------------------------ anchors
def _cut_point(p: Project, anchor: Anchor) -> Optional[int]:
    """Where an anchor whose moment was cut out should sit: the timeline edge of the remaining
    footage nearest to it in the source (for a ripple delete, the start of the deleted range)."""
    best: Optional[Tuple[int, int]] = None  # (distance in source, timeline time)
    for c in p.timeline.video.clips:
        if c.media != anchor.media:
            continue
        if anchor.src_us < c.src_in_us:
            cand = (c.src_in_us - anchor.src_us, c.start_us)
        elif anchor.src_us >= c.src_out_us:
            cand = (anchor.src_us - c.src_out_us, c.end_us)
        else:
            continue
        if best is None or cand < best:
            best = cand
    return None if best is None else best[1]


def resolve_anchors(p: Project) -> Project:
    """Place every anchored voice clip at its segment's source moment (in place on `p`).

    With several matches the clip named in the anchor wins, then the match nearest the voice
    clip's current start. With none the voice clip is orphaned at the cut point. Linked
    subtitle clips move by the same amount as their voice clip."""
    segs = {s.id: s for s in p.segments}
    subs_by_seg: Dict[str, List[SubtitleClip]] = {}
    for sc in p.timeline.sub.clips:
        subs_by_seg.setdefault(sc.segment, []).append(sc)
    for vc in p.timeline.voice.clips:
        if vc.anchor_mode != "video":
            continue
        seg = segs.get(vc.segment)
        if seg is None or seg.anchor is None:
            continue
        hits = source_to_timeline(p, seg.anchor.media, seg.anchor.src_us)
        if hits:
            preferred = [h for h in hits if h[1].id == seg.anchor.clip]
            t, clip = preferred[0] if preferred else min(hits, key=lambda h: (abs(h[0] - vc.start_us), h[0]))
            seg.anchor.clip = clip.id
            vc.orphaned = False
        else:
            cut = _cut_point(p, seg.anchor)
            t = vc.start_us if cut is None else cut
            vc.orphaned = True
        delta = t - vc.start_us
        vc.start_us = t
        if delta:
            for sc in subs_by_seg.get(vc.segment, []):
                if sc.linked:
                    sc.start_us += delta
                    sc.end_us += delta
    return p


def _shift_after(p: Project, at_us: int, delta: int, removed: Optional[Tuple[int, int]] = None) -> None:
    """Shift free voice clips, unlinked subtitles, markers and in/out points that start at or
    after `at_us` by `delta`. Items inside a removed range [a, b) move to a."""
    def moved(t: int) -> int:
        if removed and removed[0] <= t < removed[1]:
            return removed[0]
        return t + delta if t >= at_us else t

    for vc in p.timeline.voice.clips:
        if vc.anchor_mode == "free":
            new = moved(vc.start_us)
            shift = new - vc.start_us
            vc.start_us = new
            if shift:
                for sc in p.timeline.sub.clips:
                    if sc.segment == vc.segment and sc.linked:
                        sc.start_us += shift
                        sc.end_us += shift
    voiced = {vc.segment for vc in p.timeline.voice.clips}
    for sc in p.timeline.sub.clips:
        if not sc.linked or sc.segment not in voiced:
            new = moved(sc.start_us)
            sc.end_us += new - sc.start_us
            sc.start_us = new
    for mk in p.timeline.markers:
        mk.t_us = moved(mk.t_us)
    tl = p.timeline
    if tl.in_us is not None:
        tl.in_us = moved(tl.in_us)
    if tl.out_us is not None:
        tl.out_us = moved(tl.out_us)


def _video_edit_done(p: Project) -> Project:
    p.timeline.video.clips.sort(key=lambda c: c.start_us)
    resolve_anchors(p)
    return check(p)


def _editable(p: Project, track_id: str) -> None:
    if p.timeline.track(track_id).locked:
        raise TimelineError(f"track {track_id} is locked")


# ------------------------------------------------------------------ video edits
def split_video(p: Project, t_us: int) -> Project:
    """Split the video clip under t at the frame nearest t; the right half gets a new id."""
    _editable(p, "video")
    q = p.copy()
    c = clip_at(q, t_us)
    if c is None:
        raise TimelineError(f"no video clip at {tc.format_cc(t_us)}")
    src = snap_for_media(q, c.media, c.src_in_us + (t_us - c.start_us))
    if src <= c.src_in_us or src >= c.src_out_us:
        raise TimelineError("split point is on a clip edge")
    right = VideoClip(id=q.next_id("video_clip"), media=c.media, src_in_us=src,
                      src_out_us=c.src_out_us, start_us=c.start_us + (src - c.src_in_us),
                      extra=copy.deepcopy(c.extra))
    c.src_out_us = src
    q.timeline.video.clips.append(right)
    return _video_edit_done(q)


def trim_video(p: Project, clip_id: str, src_in_us: Optional[int] = None,
               src_out_us: Optional[int] = None, ripple: bool = False) -> Project:
    """Move a clip's in and/or out point (frame-snapped).

    Without ripple the other edge stays where it is on the timeline and the change opens or
    closes a gap. With ripple the clip keeps its start and later content moves by the change in
    length. Growing into the next clip is refused unless ripple is on."""
    _editable(p, "video")
    q = p.copy()
    _, c = q.clip_by_id(clip_id)
    if not isinstance(c, VideoClip):
        raise TimelineError(f"{clip_id} is not a video clip")
    m = q.media_by_id(c.media)
    new_in = c.src_in_us if src_in_us is None else snap_for_media(q, c.media, src_in_us)
    new_out = c.src_out_us if src_out_us is None else snap_for_media(q, c.media, src_out_us)
    if new_in < 0 or (m.duration_us and new_out > m.duration_us):
        raise TimelineError("trim goes past the media")
    if new_out - new_in < _min_frame_us(q, c.media):
        raise TimelineError("a clip must stay at least one frame long")
    old_end = c.end_us
    if ripple:
        delta = (new_out - new_in) - c.duration_us
        c.src_in_us, c.src_out_us = new_in, new_out
        for other in q.timeline.video.clips:
            if other is not c and other.start_us >= old_end:
                other.start_us += delta
        _shift_after(q, old_end, delta, removed=(c.end_us, old_end) if delta < 0 else None)
    else:
        c.start_us += new_in - c.src_in_us
        c.src_in_us, c.src_out_us = new_in, new_out
        if c.start_us < 0:
            raise TimelineError("trim would start before 00:00")
        for other in q.timeline.video.clips:
            if other is not c and other.start_us < c.end_us and c.start_us < other.end_us:
                raise TimelineError(f"trim would overlap clip {other.id}")
    return _video_edit_done(q)


def move_video(p: Project, clip_id: str, start_us: int) -> Project:
    """Move a video clip to a new start (frame-snapped); overlapping another clip is refused."""
    _editable(p, "video")
    q = p.copy()
    _, c = q.clip_by_id(clip_id)
    if not isinstance(c, VideoClip):
        raise TimelineError(f"{clip_id} is not a video clip")
    new_start = snap_for_media(q, c.media, start_us)
    if new_start < 0:
        raise TimelineError("a clip cannot start before 00:00")
    for other in q.timeline.video.clips:
        if other is not c and other.start_us < new_start + c.duration_us and new_start < other.end_us:
            raise TimelineError(f"move would overlap clip {other.id}")
    c.start_us = new_start
    return _video_edit_done(q)


def ripple_delete(p: Project, a_us: int, b_us: int) -> Project:
    """Remove timeline range [a, b) from the video track and close the gap.

    Clips inside are removed, clips across an edge are trimmed (a clip across the whole range
    is split around it), later clips move left by b - a. Free voice clips, unlinked subtitles,
    markers and in/out points after b move too; those inside move to a. Anchored voice clips
    are re-resolved, and orphaned at a if their moment was deleted."""
    _editable(p, "video")
    if b_us <= a_us:
        raise TimelineError("empty range")
    q = p.copy()
    # snap both edges to the frame grid of the footage under them
    ca, cb = clip_at(q, a_us), clip_at(q, b_us)
    if ca is not None:
        a_us = ca.start_us + (snap_for_media(q, ca.media, ca.src_in_us + a_us - ca.start_us) - ca.src_in_us)
    if cb is not None:
        b_us = cb.start_us + (snap_for_media(q, cb.media, cb.src_in_us + b_us - cb.start_us) - cb.src_in_us)
    if b_us <= a_us:
        raise TimelineError("range is shorter than a frame")
    gap = b_us - a_us
    kept: List[VideoClip] = []
    for c in q.timeline.video.clips:
        if c.end_us <= a_us:
            kept.append(c)
        elif c.start_us >= b_us:
            c.start_us -= gap
            kept.append(c)
        elif c.start_us < a_us and c.end_us > b_us:  # spans the range: keep both sides
            right = VideoClip(id="", media=c.media, src_in_us=c.src_in_us + (b_us - c.start_us),
                              src_out_us=c.src_out_us, start_us=a_us, extra=copy.deepcopy(c.extra))
            c.src_out_us = c.src_in_us + (a_us - c.start_us)
            kept += [c, right]
        elif c.start_us < a_us:  # tail cut
            c.src_out_us = c.src_in_us + (a_us - c.start_us)
            kept.append(c)
        elif c.end_us > b_us:  # head cut
            c.src_in_us += b_us - c.start_us
            c.start_us = a_us
            kept.append(c)
        # else: wholly inside, removed
    q.timeline.video.clips = kept
    for c in kept:
        if c.id == "":
            c.id = q.next_id("video_clip")
    _shift_after(q, b_us, -gap, removed=(a_us, b_us))
    return _video_edit_done(q)


def delete_video_clip(p: Project, clip_id: str, ripple: bool = False) -> Project:
    """Remove one video clip, leaving a gap or (ripple) closing it."""
    _editable(p, "video")
    _, c = p.clip_by_id(clip_id)
    if ripple:
        return ripple_delete(p, c.start_us, c.end_us)
    q = p.copy()
    q.timeline.video.clips = [x for x in q.timeline.video.clips if x.id != clip_id]
    return _video_edit_done(q)


def insert_gap(p: Project, t_us: int, dur_us: int) -> Project:
    """Open `dur_us` of black at t (splitting the clip there) and move everything after it."""
    _editable(p, "video")
    if dur_us <= 0:
        raise TimelineError("gap length must be positive")
    q = p
    c = clip_at(q, t_us)
    if c is not None and t_us != c.start_us:
        try:
            q = split_video(q, t_us)
        except TimelineError:
            pass  # t sits within a frame of an edge: insert at that edge
        c = clip_at(q, t_us)
        if c is not None and c.start_us < t_us:
            t_us = c.end_us if t_us - c.start_us > c.end_us - t_us else c.start_us
    q = q.copy()
    for other in q.timeline.video.clips:
        if other.start_us >= t_us:
            other.start_us += dur_us
    _shift_after(q, t_us, dur_us)
    return _video_edit_done(q)


# ------------------------------------------------------------------ voice edits
def move_voice(p: Project, clip_id: str, start_us: int) -> Project:
    """Move a voice clip by hand. Over footage it re-anchors to the source moment there; over
    a gap it becomes free. A linked subtitle moves with it."""
    _editable(p, "voice")
    q = p.copy()
    _, vc = q.clip_by_id(clip_id)
    if not isinstance(vc, VoiceClip):
        raise TimelineError(f"{clip_id} is not a voice clip")
    if start_us < 0:
        raise TimelineError("a clip cannot start before 00:00")
    seg = q.segment_by_id(vc.segment)
    hit = timeline_to_source(q, start_us)
    if hit is None:
        vc.anchor_mode = "free"
    else:
        clip, media_id, src = hit
        seg.anchor = Anchor(media=media_id, src_us=src, clip=clip.id)
        vc.anchor_mode = "video"
    vc.orphaned = False
    delta = start_us - vc.start_us
    vc.start_us = start_us
    for sc in q.timeline.sub.clips:
        if sc.segment == vc.segment and sc.linked:
            sc.start_us += delta
            sc.end_us += delta
    return check(q)


def reanchor(p: Project, segment_id: str, t_us: Optional[int] = None) -> Project:
    """Anchor a segment to the source moment at timeline time t (default: where its voice clip
    starts now). Used to rescue orphaned clips."""
    q = p.copy()
    seg = q.segment_by_id(segment_id)
    vc = next((c for c in q.timeline.voice.clips if c.segment == segment_id), None)
    t = t_us if t_us is not None else (vc.start_us if vc else None)
    if t is None:
        raise TimelineError(f"segment {segment_id} has no voice clip and no time was given")
    hit = timeline_to_source(q, t)
    if hit is None:
        raise TimelineError(f"no footage at {tc.format_cc(t)} to anchor to")
    clip, media_id, src = hit
    seg.anchor = Anchor(media=media_id, src_us=src, clip=clip.id)
    if vc is not None:
        vc.anchor_mode = "video"
    return check(resolve_anchors(q))


def orphaned_clips(p: Project) -> List[VoiceClip]:
    return [c for c in p.timeline.voice.clips if c.orphaned]



# ------------------------------------------------------------------ project edits (P1-4)
ASPECTS = ("original", "16:9", "9:16")


def canvas_for(aspect: str, media: Optional[Media]) -> Dict[str, Any]:
    """The export canvas for an aspect preset: 16:9 is 1920x1080, 9:16 is 1080x1920 and
    original is the source frame (1920x1080 when there is no video)."""
    if aspect == "9:16":
        w, h = 1080, 1920
    elif aspect == "16:9":
        w, h = 1920, 1080
    elif media is not None and media.video is not None and media.video.w:
        w, h = media.video.w, media.video.h
    else:
        w, h = 1920, 1080
    return {"aspect": aspect, "w": w, "h": h}


def primary_media(p: Project) -> Optional[Media]:
    """The media of the first video clip, else the first media."""
    clips = p.timeline.video.clips
    if clips:
        try:
            return p.media_by_id(clips[0].media)
        except TimelineError:
            pass
    return p.media[0] if p.media else None


def set_title(p: Project, title: str) -> Project:
    q = p.copy()
    q.title = " ".join(str(title).split())
    return q


def set_aspect(p: Project, aspect: str) -> Project:
    if aspect not in ASPECTS:
        raise TimelineError(f"unknown aspect {aspect!r}")
    q = p.copy()
    q.settings["canvas"] = canvas_for(aspect, primary_media(q))
    return q


EXPORT_QUALITIES = ("original", "1080p", "720p", "540p")   # 540p: quick preview (P5-3)


def set_export_options(p: Project, aspect: Optional[str] = None, **options) -> Project:
    """The export dialog's choices as one edit: `quality`, `burn_subs`, `srt` (project.export)
    and the canvas `aspect`."""
    unknown = set(options) - {"quality", "burn_subs", "srt"}
    if unknown:
        raise TimelineError(f"unknown export options {sorted(unknown)}")
    if "quality" in options and options["quality"] not in EXPORT_QUALITIES:
        raise TimelineError(f"unknown quality {options['quality']!r}")
    q = set_aspect(p, aspect) if aspect is not None and aspect != aspect_of(p) else p.copy()
    for key in ("burn_subs", "srt"):
        if key in options:
            options[key] = bool(options[key])
    q.export.update(options)
    return q


def set_last_output(p: Project, path: str) -> Project:
    """The video the last export wrote; the Library shows the project as exported."""
    q = p.copy()
    q.export["last_output"] = str(path)
    return q


CATEGORIES = ("General", "Education", "Tutorial", "Technology", "Khmer", "Entertainment", "Work")
VOICE_BOOSTS = (1.0, 1.25, 1.5)


def set_category(p: Project, category: str) -> Project:
    """The Library category (the CTk Studio's category box). Any non-empty name is kept, so a
    category from an older Library survives."""
    category = str(category or "").strip()
    if not category:
        raise TimelineError("empty category")
    q = p.copy()
    q.category = category
    return q


def set_voice_boost(p: Project, boost: float) -> Project:
    """Narration level in the mix: 100%, 125% or 150% (the CTk Studio's voice boost)."""
    boost = round(float(boost), 2)
    if boost not in VOICE_BOOSTS:
        raise TimelineError(f"unknown voice boost {boost!r}")
    q = p.copy()
    q.export["voice_boost"] = boost
    return q


def aspect_of(p: Project) -> str:
    return str((p.settings.get("canvas") or {}).get("aspect", "original"))


def import_media(p: Project, media: Media) -> Project:
    """Add a media item (it gets the next media id). The first readable video also becomes
    the video track's clip, and the canvas follows it when the aspect is original."""
    q = p.copy()
    m = copy.deepcopy(media)
    m.id = q.next_id("media")
    q.media.append(m)
    if not q.timeline.video.clips and m.status == "ok" and m.duration_us > 0:
        _editable(q, "video")
        q.timeline.video.clips.append(VideoClip(id=q.next_id("video_clip"), media=m.id, src_in_us=0,
                                                src_out_us=m.duration_us, start_us=0))
    aspect = (q.settings.get("canvas") or {}).get("aspect", "original")
    q.settings["canvas"] = canvas_for(aspect, primary_media(q))
    return check(q)


def switch_active_media(p: Project, media_id: str, reset_script: bool = True) -> Project:
    """Switch the active video track on the timeline to an existing media item.
    When `reset_script` is True, clears stale scripts, subtitles, voice clips, takes, and
    last export path so the new video starts completely fresh (undoable via Ctrl+Z)."""
    _editable(p, "video")
    q = p.copy()
    m = q.media_by_id(media_id)
    if m.status != "ok" or m.duration_us <= 0:
        raise TimelineError(f"media {media_id!r} cannot be placed on the timeline")
    q.timeline.video.clips = [
        VideoClip(id=q.next_id("video_clip"), media=m.id, src_in_us=0, src_out_us=m.duration_us, start_us=0)
    ]
    q.timeline.markers = []
    q.timeline.in_us = None
    q.timeline.out_us = None
    if reset_script:
        q.segments = []
        q.timeline.voice.clips = []
        q.timeline.sub.clips = []
        q.takes = {}
        q.export.pop("last_output", None)
    else:
        resolve_anchors(q)
    aspect = (q.settings.get("canvas") or {}).get("aspect", "original")
    q.settings["canvas"] = canvas_for(aspect, m)
    return check(q)


def replace_primary_media(p: Project, media: Media, reset_script: bool = True) -> Project:
    """Import (or reuse by path) `media` and immediately switch the active timeline video to it."""
    _editable(p, "video")
    q = p.copy()
    m = copy.deepcopy(media)
    if m.status != "ok" or m.duration_us <= 0:
        raise TimelineError("វីដេអូថ្មីនេះមិនអាចអានបានទេ។")
    norm_new = os.path.normcase(os.path.abspath(m.path)) if m.path else ""
    existing = None
    if norm_new:
        for item in q.media:
            if item.path and os.path.normcase(os.path.abspath(item.path)) == norm_new and item.status == "ok":
                existing = item
                break
    if existing is not None:
        target_id = existing.id
    else:
        m.id = q.next_id("media")
        q.media.append(m)
        target_id = m.id
    return switch_active_media(q, target_id, reset_script=reset_script)


def remove_media(p: Project, media_id: str) -> Project:
    """Remove an inactive media file from the project's media bin."""
    q = p.copy()
    q.media_by_id(media_id)
    if any(c.media == media_id for c in q.timeline.video.clips):
        raise TimelineError("មិនអាចលុបវីដេអូដែលកំពុងប្រើលើ Timeline បានទេ! សូមប្តូរទៅវីដេអូផ្សេងជាមុនសិន។")
    q.media = [m for m in q.media if m.id != media_id]
    for s in q.segments:
        if s.anchor and s.anchor.media == media_id:
            s.anchor = None
    return check(q)


def set_generation_settings(
    p: Project,
    goal: Optional[str] = None,
    tone: Optional[str] = None,
) -> Project:
    """Update AI script generation metadata (video goal & narration tone)."""
    q = p.copy()
    if goal is not None:
        q.generation["goal"] = unicodedata.normalize("NFC", str(goal))
    if tone is not None:
        q.generation["tone"] = str(tone)
    return q


def set_default_voice(
    p: Project,
    voice: Optional[Dict[str, Any]] = None,
    speed: Optional[float] = None,
    pitch: Optional[str] = None,
) -> Project:
    """Update project default voice, speaking speed, and/or pitch."""
    q = p.copy()
    if voice is not None:
        q.settings["default_voice"] = copy.deepcopy(voice)
    if speed is not None:
        q.settings["default_speed"] = round(max(0.65, min(1.80, float(speed))), 2)
    if pitch is not None:
        q.settings["default_pitch"] = str(pitch)
    return q


def apply_generated_script(
    p: Project,
    items: List[Dict[str, Any]],
    goal: str = "",
    tone: str = "",
) -> Project:
    """Replace script segments + draft voice/subtitle clips from AI-generated [{time, text}]."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    if goal:
        q.generation["goal"] = unicodedata.normalize("NFC", goal)
    if tone:
        q.generation["tone"] = tone

    q.segments = []
    q.timeline.voice.clips = []
    q.timeline.sub.clips = []

    parsed: List[Tuple[int, Optional[int], str]] = []
    for item in items:
        text = unicodedata.normalize("NFC", str(item.get("text") or "").strip())
        if not text:
            continue
        raw_t = item.get("start_us")
        if raw_t is not None:
            t_us = max(0, int(raw_t))
        else:
            raw_str = str(item.get("start") or item.get("time") or "00:00").strip()
            t_us = tc.parse_or(raw_str, 0)
        end_us: Optional[int] = None
        if item.get("end_us") is not None:
            end_us = max(0, int(item["end_us"]))
        elif item.get("end"):
            end_us = tc.parse(str(item["end"]).strip())
        parsed.append((t_us, end_us, text))

    parsed.sort(key=lambda row: row[0])
    total_len = timeline_length(q)

    # If every segment parsed to 0 (no timestamps provided), spread evenly across the video
    if len(parsed) > 1 and all(row[0] == 0 for row in parsed):
        span = total_len if total_len > 0 else len(parsed) * 4_000_000
        step = max(1_000_000, span // len(parsed))
        parsed = [(i * step, (i + 1) * step, row[2]) for i, row in enumerate(parsed)]

    for idx, (start_us, parsed_end_us, text) in enumerate(parsed):
        seg_id = q.next_id("segment")
        hit = timeline_to_source(q, start_us)
        if hit is not None:
            clip, media_id, src = hit
            anchor = Anchor(media=media_id, src_us=src, clip=clip.id)
            anchor_mode = "video"
        else:
            anchor = None
            anchor_mode = "free"

        q.segments.append(Segment(id=seg_id, text=text, anchor=anchor))
        vc_id = q.next_id("voice_clip")
        q.timeline.voice.clips.append(
            VoiceClip(id=vc_id, segment=seg_id, start_us=start_us, anchor_mode=anchor_mode)
        )

        # Use explicit end time if valid, else up to next segment (or +4s / end of video)
        if parsed_end_us is not None and parsed_end_us > start_us:
            end_us = parsed_end_us
        elif idx + 1 < len(parsed) and parsed[idx + 1][0] > start_us:
            end_us = parsed[idx + 1][0]
        elif total_len > start_us:
            end_us = min(total_len, start_us + 4_000_000)
        else:
            end_us = start_us + 3_000_000
        if end_us <= start_us:
            end_us = start_us + 1_000_000

        sc_id = q.next_id("subtitle_clip")
        q.timeline.sub.clips.append(
            SubtitleClip(id=sc_id, segment=seg_id, start_us=start_us, end_us=end_us, linked=True)
        )

    return check(q)


# ------------------------------------------------------------------ progressive generation (P3-1)
def _generated_times(item: Dict[str, Any]) -> Tuple[int, Optional[int]]:
    raw_t = item.get("start_us")
    if raw_t is not None:
        start = max(0, int(raw_t))
    else:
        start = tc.parse_or(str(item.get("start") or item.get("time") or "00:00").strip(), 0)
    end: Optional[int] = None
    if item.get("end_us") is not None:
        end = max(0, int(item["end_us"]))
    elif item.get("end"):
        end = tc.parse(str(item["end"]).strip())
    return start, end


def begin_generated_script(p: Project, goal: str = "", tone: str = "") -> Project:
    """A new script is coming: the old segments and their voice and subtitle clips go."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    if goal:
        q.generation["goal"] = unicodedata.normalize("NFC", goal)
    if tone:
        q.generation["tone"] = tone
    q.segments = []
    q.timeline.voice.clips = []
    q.timeline.sub.clips = []
    return check(q)


def append_generated_segment(p: Project, item: Dict[str, Any]) -> Project:
    """One streamed segment at its start time, with a draft voice clip and a subtitle clip
    up to its end (or 4 s); the segment is the project's last."""
    text = unicodedata.normalize("NFC", str(item.get("text") or "").strip())
    if not text:
        raise TimelineError("a generated segment needs text")
    start, end = _generated_times(item)
    total = timeline_length(p)
    if end is None or end <= start:
        end = min(total, start + 4_000_000) if total > start else start + 3_000_000
    end = max(end, start + 500_000)
    q = add_segment(p, text, start, end - start)
    return q


def reconcile_generated_segment(p: Project, segment_id: str, item: Dict[str, Any],
                                shown_text: str) -> Project:
    """The final script's version of a streamed segment. The text (and times) change only
    while the segment still shows what the stream gave it: a user edit wins. Returns the
    project itself when there is nothing to change."""
    try:
        seg = p.segment_by_id(segment_id)
    except TimelineError:
        return p
    text = unicodedata.normalize("NFC", str(item.get("text") or "").strip())
    if not text or seg.text != unicodedata.normalize("NFC", shown_text or ""):
        return p
    start, end = _generated_times(item)
    voice = next((c for c in p.timeline.voice.clips if c.segment == segment_id), None)
    sub = next((c for c in p.timeline.sub.clips if c.segment == segment_id), None)
    same_times = (voice is None or voice.start_us == start) and \
        (sub is None or end is None or (sub.start_us, sub.end_us) == (start, end))
    if text == seg.text and same_times:
        return p
    q = p.copy()
    q.segment_by_id(segment_id).text = text
    for c in q.timeline.voice.clips:
        if c.segment == segment_id:
            c.start_us = start
    for c in q.timeline.sub.clips:
        if c.segment == segment_id:
            c.start_us = start
            if end is not None and end > start:
                c.end_us = end
            elif c.end_us <= start:
                c.end_us = start + 500_000
    return check(q)


def attach_take(p: Project, take_hash: str, take: "Take") -> Project:
    """A take finished: it joins the project's takes and every voice clip whose segment it
    was made for (the segment's spec still hashes to it) points at it. A system update:
    clips whose text changed meanwhile keep what they had."""
    from src.core import takes as takes_mod
    q = p.copy()
    q.takes[take_hash] = take
    for c in q.timeline.voice.clips:
        if c.take == take_hash:
            continue
        try:
            seg = q.segment_by_id(c.segment)
        except TimelineError:
            continue
        if takes_mod.spec_hash(takes_mod.segment_spec(q, seg)) == take_hash:
            c.take = take_hash
            c.trim_in_us = 0
            c.trim_out_us = None
            seg.last_error = None
    return check(q)


def set_segment_error(p: Project, segment_ids: List[str], error: Optional[str]) -> Project:
    """Record (or clear, with None) a failed voice for these segments."""
    q = p.copy()
    for sid in segment_ids:
        try:
            q.segment_by_id(sid).last_error = error
        except TimelineError:
            continue
    return check(q)


def add_segment(p: Project, text: str = "", start_us: int = 0, dur_us: int = 3_000_000) -> Project:
    """Append a new script segment with linked voice and subtitle clips."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    start_us = max(0, int(start_us))
    dur_us = max(500_000, int(dur_us))
    seg_id = q.next_id("segment")
    hit = timeline_to_source(q, start_us)
    if hit is not None:
        clip, media_id, src = hit
        anchor = Anchor(media=media_id, src_us=src, clip=clip.id)
        anchor_mode = "video"
    else:
        anchor = None
        anchor_mode = "free"
    q.segments.append(Segment(id=seg_id, text=text, anchor=anchor))
    q.timeline.voice.clips.append(
        VoiceClip(id=q.next_id("voice_clip"), segment=seg_id, start_us=start_us, anchor_mode=anchor_mode)
    )
    q.timeline.sub.clips.append(
        SubtitleClip(id=q.next_id("subtitle_clip"), segment=seg_id, start_us=start_us,
                     end_us=start_us + dur_us, linked=True)
    )
    return check(q)


def update_segment_text(p: Project, segment_id: str, text: str) -> Project:
    """Edit a segment's Khmer narration text (NFC-normalized)."""
    q = p.copy()
    seg = q.segment_by_id(segment_id)
    seg.text = unicodedata.normalize("NFC", text or "")
    return check(q)


def delete_segment(p: Project, segment_id: str) -> Project:
    """Remove a segment and its linked voice & subtitle clips."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    q.segment_by_id(segment_id)  # validate existence
    q.segments = [s for s in q.segments if s.id != segment_id]
    q.timeline.voice.clips = [c for c in q.timeline.voice.clips if c.segment != segment_id]
    q.timeline.sub.clips = [c for c in q.timeline.sub.clips if c.segment != segment_id]
    return check(q)


# ------------------------------------------------------------------ segment split / merge / insert (P3-6)
MIN_SEGMENT_US = 500_000


def segment_span(q: Project, segment_id: str) -> Tuple[int, int]:
    """(start, end) of a segment on the timeline: its subtitle span, else its voice clip
    start plus the default length."""
    sub = next((c for c in q.timeline.sub.clips if c.segment == segment_id), None)
    if sub is not None:
        return sub.start_us, sub.end_us
    voice = next((c for c in q.timeline.voice.clips if c.segment == segment_id), None)
    start = voice.start_us if voice is not None else 0
    return start, start + 3_000_000


def _anchor_at(q: Project, t_us: int) -> Tuple[Optional[Anchor], str]:
    hit = timeline_to_source(q, t_us)
    if hit is None:
        return None, "free"
    clip, media_id, src = hit
    return Anchor(media=media_id, src_us=src, clip=clip.id), "video"


def reuse_takes(q: Project, segment_ids: Sequence[str]) -> List[str]:
    """Point each segment's voice clip at a take the project already has for the segment's
    current spec (its text, voice, speed): a split undone by a merge, or text typed back,
    needs no new voice. Mutates `q`; returns the segments that got a take."""
    from src.core import takes as takes_mod
    got = []
    for sid in segment_ids:
        try:
            seg = q.segment_by_id(sid)
        except TimelineError:
            continue
        if not (seg.text or "").strip():
            continue
        h = takes_mod.spec_hash(takes_mod.segment_spec(q, seg))
        if h not in q.takes:
            continue
        for c in q.timeline.voice.clips:
            if c.segment == sid and c.take != h:
                c.take, c.trim_in_us, c.trim_out_us = h, 0, None
                seg.last_error = None
                got.append(sid)
    return got


def _place_after(q: Project, new_seg: Segment, after_id: Optional[str]) -> None:
    ids = [s.id for s in q.segments]
    at = ids.index(after_id) + 1 if after_id in ids else len(ids)
    q.segments.insert(at, new_seg)


def split_point(text: str, frac: float) -> int:
    """Where to cut `text` for a split at `frac` (0..1) of it: the nearest word break that
    leaves text on both sides, else that share of its characters."""
    frac = min(max(frac, 0.0), 1.0)
    target = len(text) * frac
    breaks = [i for i, ch in enumerate(text) if ch.isspace() and text[:i].strip() and text[i:].strip()]
    if breaks:
        return min(breaks, key=lambda i: abs(i - target))
    return min(max(1, round(target)), max(1, len(text) - 1))


def split_segment(p: Project, segment_id: str, text_pos: Optional[int] = None,
                  at_us: Optional[int] = None) -> Project:
    """Split a segment in two: the text at `text_pos` (default: the word break nearest the
    same share of the text as `at_us` is of the segment's span, else the middle), the time at
    `at_us` (default: in proportion to the text). The second half is a
    new segment right after it, with the same voice, speed and timing policy; both halves
    get a take the project already has for their text, else they need a new voice."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    seg = q.segment_by_id(segment_id)
    text = seg.text or ""
    start, end = segment_span(q, segment_id)
    if text_pos is None:
        text_pos = split_point(text, (at_us - start) / max(1, end - start) if at_us is not None else 0.5)
    left, right = text[:text_pos].strip(), text[text_pos:].strip()
    if not left or not right:
        raise TimelineError("nothing to split: one half would be empty")
    if at_us is None:
        at_us = start + (end - start) * len(left) // max(1, len(left) + len(right))
    at_us = int(min(max(at_us, start + MIN_SEGMENT_US), end - MIN_SEGMENT_US)) \
        if end - start >= 2 * MIN_SEGMENT_US else (start + end) // 2
    seg.text = unicodedata.normalize("NFC", left)
    seg.last_error = None
    new_id = q.next_id("segment")
    anchor, mode = _anchor_at(q, at_us)
    twin = Segment(id=new_id, text=right, voice=copy.deepcopy(seg.voice), speed=seg.speed, pitch=seg.pitch,
                   timing_policy=seg.timing_policy, anchor=anchor)
    _place_after(q, twin, segment_id)
    old_sub = next((c for c in q.timeline.sub.clips if c.segment == segment_id), None)
    if old_sub is not None:
        old_sub.end_us = at_us
    q.timeline.voice.clips.append(VoiceClip(id=q.next_id("voice_clip"), segment=new_id, start_us=at_us,
                                            anchor_mode=mode))
    q.timeline.sub.clips.append(SubtitleClip(id=q.next_id("subtitle_clip"), segment=new_id, start_us=at_us,
                                             end_us=max(end, at_us + MIN_SEGMENT_US), linked=True,
                                             style=old_sub.style if old_sub is not None else "default"))
    reuse_takes(q, [segment_id, new_id])
    return check(q)


def merge_segments(p: Project, first_id: str, second_id: Optional[str] = None) -> Project:
    """Join a segment with the next one in the script (or `second_id`, which must follow it):
    one text, one subtitle span from the first's start to the second's end. The first keeps
    its voice clip and settings; it gets a take the project already has for the joined text."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    ids = [s.id for s in q.segments]
    if first_id not in ids:
        raise TimelineError(f"no segment {first_id!r}")
    i = ids.index(first_id)
    if i + 1 >= len(ids):
        raise TimelineError("the last segment has nothing after it to merge with")
    if second_id is None:
        second_id = ids[i + 1]
    elif second_id != ids[i + 1]:
        raise TimelineError("only neighbouring segments can be merged")
    a, b = q.segments[i], q.segments[i + 1]
    _, b_end = segment_span(q, b.id)
    left, right = (a.text or "").strip(), (b.text or "").strip()
    joined = [left + " " + right, left + right] if left and right else [left or right]
    a.text = unicodedata.normalize("NFC", joined[0])
    a.last_error = None
    if len(joined) > 1:  # a split undone: keep whichever join already has a voice (Khmer often has no space)
        from src.core import takes as takes_mod
        for t in joined:
            a.text = unicodedata.normalize("NFC", t)
            if takes_mod.spec_hash(takes_mod.segment_spec(q, a)) in q.takes:
                break
        else:
            a.text = unicodedata.normalize("NFC", joined[0])
    sub_a = next((c for c in q.timeline.sub.clips if c.segment == a.id), None)
    if sub_a is not None:
        sub_a.end_us = max(sub_a.end_us, b_end)
    q.segments = [s for s in q.segments if s.id != b.id]
    q.timeline.voice.clips = [c for c in q.timeline.voice.clips if c.segment != b.id]
    q.timeline.sub.clips = [c for c in q.timeline.sub.clips if c.segment != b.id]
    reuse_takes(q, [a.id])
    return check(q)


def insert_segment(p: Project, at_us: int, text: str = "", dur_us: Optional[int] = None,
                   index: Optional[int] = None) -> Project:
    """A new segment at `at_us`, placed in the script in time order (or at `index`, for
    "insert above / below" a row). Its subtitle runs to the next segment's start (at most
    4 s, at least 0.5 s) unless `dur_us` is given."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    at_us = max(0, int(at_us))
    starts = sorted((segment_span(q, s.id)[0], s.id) for s in q.segments)
    before = [sid for st, sid in starts if st <= at_us]
    after = [st for st, _sid in starts if st > at_us]
    if dur_us is None:
        dur_us = min(4_000_000, (after[0] - at_us) if after else 4_000_000)
    dur_us = max(MIN_SEGMENT_US, int(dur_us))
    new_id = q.next_id("segment")
    anchor, mode = _anchor_at(q, at_us)
    seg = Segment(id=new_id, text=unicodedata.normalize("NFC", text or ""), anchor=anchor)
    if index is not None:
        q.segments.insert(max(0, min(int(index), len(q.segments))), seg)
    elif before:
        _place_after(q, seg, before[-1])
    else:
        q.segments.insert(0, seg)
    q.timeline.voice.clips.append(VoiceClip(id=q.next_id("voice_clip"), segment=new_id, start_us=at_us,
                                            anchor_mode=mode))
    q.timeline.sub.clips.append(SubtitleClip(id=q.next_id("subtitle_clip"), segment=new_id, start_us=at_us,
                                             end_us=at_us + dur_us, linked=True))
    reuse_takes(q, [new_id])
    return check(q)


# ------------------------------------------------------------------ subtitle link / SRT (P4-4)
def _sub_of(q: Project, segment_id: str) -> SubtitleClip:
    clip = next((c for c in q.timeline.sub.clips if c.segment == segment_id), None)
    if clip is None:
        raise TimelineError(f"segment {segment_id!r} has no subtitle clip")
    return clip


def set_subtitle_link(p: Project, segment_id: str, timing: Optional[bool] = None, text: Optional[bool] = None,
                      span: Optional[Tuple[int, int]] = None) -> Project:
    """Link or unlink a subtitle from its segment (plan 3.3).
    timing=False freezes its span (at `span`, the laid-out span the viewer saw, when given):
    it no longer follows the voice. timing=True follows the voice again.
    text=False gives it its own copy of the segment text (`text_override`), edited apart
    from the narration; text=True shows the segment text again."""
    _editable(p, "sub")
    q = p.copy()
    clip = _sub_of(q, segment_id)
    if timing is not None:
        clip.linked = bool(timing)
        if not timing and span is not None:
            a, b = int(span[0]), int(span[1])
            if b > a:
                clip.start_us, clip.end_us = a, b
    if text is not None:
        clip.text_override = None if text else q.segment_by_id(segment_id).text
    return check(q)


def set_subtitle_text(p: Project, segment_id: str, text: str) -> Project:
    """The subtitle's own text (its segment's text stays the narration). Unlinks the text."""
    _editable(p, "sub")
    q = p.copy()
    _sub_of(q, segment_id).text_override = unicodedata.normalize("NFC", text or "")
    return check(q)


def import_srt(p: Project, cues: Sequence[Tuple[int, int, str]]) -> Project:
    """Replace the script with an SRT's cues: one segment per cue (line breaks become
    spaces), its subtitle at the cue's exact times and unlinked, so they are kept when the
    voice is generated; the voice clip starts at the cue. Takes the project already has for
    a cue's text are re-used."""
    _editable(p, "voice")
    _editable(p, "sub")
    q = p.copy()
    rows = [(int(a), int(b), " ".join(str(t).split())) for a, b, t in cues if str(t).strip() and int(b) > int(a)]
    if not rows:
        raise TimelineError("the SRT has no cues")
    q.segments = []
    q.timeline.voice.clips = []
    q.timeline.sub.clips = []
    for a, b, text in sorted(rows, key=lambda r: r[0]):
        sid = q.next_id("segment")
        anchor, mode = _anchor_at(q, a)
        q.segments.append(Segment(id=sid, text=unicodedata.normalize("NFC", text), anchor=anchor))
        q.timeline.voice.clips.append(VoiceClip(id=q.next_id("voice_clip"), segment=sid, start_us=a,
                                                anchor_mode=mode))
        q.timeline.sub.clips.append(SubtitleClip(id=q.next_id("subtitle_clip"), segment=sid, start_us=a,
                                                 end_us=b, linked=False))
    reuse_takes(q, [s.id for s in q.segments])
    return check(q)


def set_subtitle_style(p: Project, **updates: Any) -> Project:
    """Change the default subtitle style (Phase 4): `preset` starts from that preset, other
    keys are style fields (size_px, max_chars, color, highlight, outline, outline_px, box,
    box_opacity, pos, karaoke, ...). `enabled` turns burn-in on or off (export.burn_subs).
    The develop editor's keys (color names, font_size, position) are translated."""
    from src.core import subtitle_style as sst
    q = p.copy()
    updates = dict(updates)
    chosen = updates.pop("preset", None)
    fields, burn = sst.updates_for(updates)
    if chosen is not None:
        if chosen not in sst.PRESETS:
            raise TimelineError(f"no subtitle preset {chosen!r}")
        style = sst.preset(chosen)
    else:
        style = sst.default_style(q.subtitle_styles)
        if fields and style.get("preset") == "v1":     # a migrated style: edits leave the v1 writer
            style.pop("v1", None)
            style["preset"] = "custom"
    if "pos" in fields:
        x, y = (float(v) for v in fields["pos"])
        fields["pos"] = [round(min(max(x, 0.0), 1.0), 4), round(min(max(y, 0.0), 1.0), 4)]
    if fields or chosen is not None:
        style.update(fields)
        q.subtitle_styles[sst.DEFAULT_NAME] = style
    if burn is not None:
        q.export["burn_subs"] = burn
    return q


def set_orig_audio(p: Project, muted: Optional[bool] = None, gain: Optional[float] = None) -> Project:
    """Mute/unmute or adjust original video audio track gain (0.0 .. 1.0)."""
    q = p.copy()
    track = q.timeline.track("orig_audio")
    if muted is not None:
        track.muted = bool(muted)
    if gain is not None:
        track.gain = round(max(0.0, min(1.0, float(gain))), 2)
    return check(q)


# ------------------------------------------------------------------ markers and In / Out (P2-5)
def toggle_marker(p: Project, t_us: int, within_us: int = 0, label: str = "") -> Project:
    """M: add a marker at t, or remove the one already within `within_us` of t."""
    q = p.copy()
    t_us = max(0, int(t_us))
    near = [m for m in q.timeline.markers if abs(m.t_us - t_us) <= within_us]
    if near:
        hit = min(near, key=lambda m: abs(m.t_us - t_us))
        q.timeline.markers = [m for m in q.timeline.markers if m is not hit]
    else:
        q.timeline.markers.append(Marker(id=q.next_id("marker"), t_us=t_us, label=label))
        q.timeline.markers.sort(key=lambda m: m.t_us)
    return check(q)


def remove_marker(p: Project, marker_id: str) -> Project:
    q = p.copy()
    before = len(q.timeline.markers)
    q.timeline.markers = [m for m in q.timeline.markers if m.id != marker_id]
    if len(q.timeline.markers) == before:
        raise TimelineError(f"no marker {marker_id}")
    return check(q)


def set_in_point(p: Project, t_us: Optional[int]) -> Project:
    """I: the In point at t (None clears it). An Out point at or before t is cleared."""
    q = p.copy()
    tl = q.timeline
    tl.in_us = None if t_us is None else max(0, int(t_us))
    if tl.in_us is not None and tl.out_us is not None and tl.out_us <= tl.in_us:
        tl.out_us = None
    return check(q)


def set_out_point(p: Project, t_us: Optional[int]) -> Project:
    """O: the Out point at t (None clears it). An In point at or after t is cleared."""
    q = p.copy()
    tl = q.timeline
    tl.out_us = None if t_us is None else max(0, int(t_us))
    if tl.in_us is not None and tl.out_us is not None and tl.in_us >= tl.out_us:
        tl.in_us = None
    return check(q)


# ------------------------------------------------------------------ selections (P2-5b)
# A selection is a list of (kind, key): ("video", clip id), ("voice", voice clip id) or
# ("sub", segment id), as the timeline reports it. Voice and subtitle entries both stand for
# their segment.
TIMING_POLICIES = ("fit", "push", "overlap")
_UNSET: Any = object()


def selection_segments(p: Project, selection: List[Tuple[str, str]]) -> List[str]:
    """The segment ids a selection covers, in script order, without repeats."""
    want = set()
    voice_seg = {c.id: c.segment for c in p.timeline.voice.clips}
    for kind, key in selection:
        if kind == "voice" and key in voice_seg:
            want.add(voice_seg[key])
        elif kind == "sub" and any(s.id == key for s in p.segments):
            want.add(key)
    return [s.id for s in p.segments if s.id in want]


def selection_video(p: Project, selection: List[Tuple[str, str]]) -> List[str]:
    ids = {key for kind, key in selection if kind == "video"}
    return [c.id for c in sorted(p.timeline.video.clips, key=lambda c: c.start_us) if c.id in ids]


def delete_selection(p: Project, selection: List[Tuple[str, str]], ripple: bool = False) -> Project:
    """Delete every selected video clip (right to left, so ripple closes each gap) and every
    selected segment, as one edit."""
    q = p
    video = selection_video(p, selection)
    segs = selection_segments(p, selection)
    if not video and not segs:
        raise TimelineError("nothing selected")
    for cid in reversed(video):
        q = delete_video_clip(q, cid, ripple=ripple)
    for sid in segs:
        q = delete_segment(q, sid)
    return q


def set_segments(p: Project, segment_ids: List[str], voice: Any = _UNSET, speed: Any = _UNSET,
                 timing_policy: Any = _UNSET) -> Project:
    """Set voice, speed and/or timing policy on several segments (the multi-select inspector).
    None means "the project default"; arguments left out are not touched."""
    if timing_policy is not _UNSET and timing_policy is not None and timing_policy not in TIMING_POLICIES:
        raise TimelineError(f"unknown timing policy {timing_policy!r}")
    q = p.copy()
    for sid in segment_ids:
        seg = q.segment_by_id(sid)
        if voice is not _UNSET:
            seg.voice = copy.deepcopy(voice)
        if speed is not _UNSET:
            seg.speed = None if speed is None else round(float(speed), 2)
        if timing_policy is not _UNSET:
            seg.timing_policy = timing_policy
    return check(q)


def copy_payload(p: Project, selection: List[Tuple[str, str]]) -> Dict[str, Any]:
    """What Copy keeps: the selected video clips and segments, with their start offsets from
    the earliest one. Plain data, so it survives later edits to the project."""
    items: List[Dict[str, Any]] = []
    for cid in selection_video(p, selection):
        _, c = p.clip_by_id(cid)
        items.append({"kind": "video", "media": c.media, "src_in_us": c.src_in_us,
                      "src_out_us": c.src_out_us, "start_us": c.start_us})
    for sid in selection_segments(p, selection):
        seg = p.segment_by_id(sid)
        vc = next((c for c in p.timeline.voice.clips if c.segment == sid), None)
        sc = next((c for c in p.timeline.sub.clips if c.segment == sid), None)
        start = vc.start_us if vc is not None else (sc.start_us if sc is not None else 0)
        items.append({"kind": "segment", "text": seg.text, "voice": copy.deepcopy(seg.voice),
                      "speed": seg.speed, "pitch": seg.pitch, "timing_policy": seg.timing_policy,
                      "start_us": start,
                      "take": vc.take if vc is not None else None,
                      "trim_in_us": vc.trim_in_us if vc is not None else 0,
                      "trim_out_us": vc.trim_out_us if vc is not None else None,
                      "gain_db": vc.gain_db if vc is not None else 0.0,
                      "sub_len_us": (sc.end_us - sc.start_us) if sc is not None else 3_000_000,
                      "text_override": sc.text_override if sc is not None else None})
    if not items:
        raise TimelineError("nothing selected")
    t0 = min(it["start_us"] for it in items)
    for it in items:
        it["offset_us"] = it.pop("start_us") - t0
    return {"items": items}


def paste(p: Project, payload: Dict[str, Any], at_us: int) -> Tuple[Project, List[Tuple[str, str]]]:
    """Paste a copy_payload at `at_us`, keeping the items' spacing. Video clips must land on
    free space and on media the project still has; segments get new ids, anchor to the
    footage under them, and re-use their take when the project still holds it.
    Returns the project and the pasted items as a selection."""
    items = list((payload or {}).get("items") or [])
    if not items:
        raise TimelineError("nothing to paste")
    q = p.copy()
    at_us = max(0, int(at_us))
    pasted: List[Tuple[str, str]] = []
    if any(it["kind"] == "video" for it in items):
        _editable(q, "video")
    if any(it["kind"] == "segment" for it in items):
        _editable(q, "voice")
        _editable(q, "sub")
    for it in items:
        if it["kind"] != "video":
            continue
        q.media_by_id(it["media"])                      # raises when the media is gone
        start = at_us + int(it["offset_us"])
        clip = VideoClip(id=q.next_id("video_clip"), media=it["media"], src_in_us=int(it["src_in_us"]),
                         src_out_us=int(it["src_out_us"]), start_us=start)
        for other in q.timeline.video.clips:
            if other.start_us < clip.end_us and clip.start_us < other.end_us:
                raise TimelineError(f"paste would overlap clip {other.id}")
        q.timeline.video.clips.append(clip)
        pasted.append(("video", clip.id))
    q.timeline.video.clips.sort(key=lambda c: c.start_us)
    for it in items:
        if it["kind"] != "segment":
            continue
        start = at_us + int(it["offset_us"])
        seg_id = q.next_id("segment")
        hit = timeline_to_source(q, start)
        anchor = Anchor(media=hit[1], src_us=hit[2], clip=hit[0].id) if hit is not None else None
        q.segments.append(Segment(id=seg_id, text=it["text"], voice=copy.deepcopy(it.get("voice")),
                                  speed=it.get("speed"), pitch=it.get("pitch"),
                                  timing_policy=it.get("timing_policy"), anchor=anchor))
        take = it.get("take") if it.get("take") in q.takes else None
        vc = VoiceClip(id=q.next_id("voice_clip"), segment=seg_id, start_us=start, take=take,
                       trim_in_us=int(it.get("trim_in_us") or 0), trim_out_us=it.get("trim_out_us"),
                       gain_db=float(it.get("gain_db") or 0.0),
                       anchor_mode="video" if anchor is not None else "free")
        q.timeline.voice.clips.append(vc)
        q.timeline.sub.clips.append(SubtitleClip(id=q.next_id("subtitle_clip"), segment=seg_id, start_us=start,
                                                 end_us=start + max(500_000, int(it.get("sub_len_us") or 0)),
                                                 linked=True, text_override=it.get("text_override")))
        pasted.append(("voice", vc.id))
    if any(it["kind"] == "video" for it in items):
        resolve_anchors(q)
    return check(q), pasted


def set_orig_duck(p: Project, enabled: bool) -> Project:
    """Turn ducking of the original audio under the narration on or off; the other duck
    settings (threshold, ratio, attack, release) are kept."""
    q = p.copy()
    track = q.timeline.track("orig_audio")
    duck = dict(track.duck or _default_duck())
    duck["enabled"] = bool(enabled)
    track.duck = duck
    return check(q)


def set_track_flags(
    p: Project,
    track_id: str,
    locked: Optional[bool] = None,
    muted: Optional[bool] = None,
    hidden: Optional[bool] = None,
) -> Project:
    """Toggle lock / mute / hide flags on any timeline track (sub, voice, video, orig_audio)."""
    q = p.copy()
    track = q.timeline.track(track_id)
    if locked is not None:
        track.locked = bool(locked)
    if muted is not None:
        track.muted = bool(muted)
    if hidden is not None:
        track.hidden = bool(hidden)
    return check(q)


def default_video_edits() -> Dict[str, Any]:
    return {
        "filter": "none",
        "brightness": 0,
        "contrast": 0,
        "saturation": 0,
        "zoom": 100,
        "rotate": 0,
        "flip_h": False,
        "speed": 1.0,
        "fade_in": False,
        "fade_out": False,
    }


def set_video_edits(p: Project, **updates: Any) -> Project:
    """Update live video color grading / transform / speed settings stored in project.ui['video_edits']."""
    q = p.copy()
    cur = default_video_edits()
    cur.update(copy.deepcopy(q.ui.get("video_edits") or {}))
    cur.update(copy.deepcopy(updates))
    q.ui["video_edits"] = cur
    return q


def add_video_overlay(
    p: Project,
    text: str,
    style: str = "headline",
    color: str = "#FFFFFF",
    bg: str = "rgba(15,15,22,0.72)",
    font_size: int = 32,
    x: float = 0.5,
    y: float = 0.22,
) -> Project:
    """Add a draggable text/badge overlay placed on the video canvas at normalized (x, y)."""
    q = p.copy()
    overlays = list(copy.deepcopy(q.ui.get("video_overlays") or []))
    oid = f"ov_{len(overlays) + 1}_{secrets.token_hex(2)}"
    overlays.append({
        "id": oid,
        "text": unicodedata.normalize("NFC", str(text or "អក្សរថ្មី")),
        "style": str(style),
        "color": str(color),
        "bg": str(bg),
        "font_size": max(14, min(72, int(font_size))),
        "x": round(max(0.05, min(0.95, float(x))), 4),
        "y": round(max(0.05, min(0.95, float(y))), 4),
    })
    q.ui["video_overlays"] = overlays
    return q


def update_video_overlay(p: Project, overlay_id: str, **updates: Any) -> Project:
    """Update position (x, y), text, color, or font_size of a video canvas overlay."""
    q = p.copy()
    overlays = list(copy.deepcopy(q.ui.get("video_overlays") or []))
    for ov in overlays:
        if ov.get("id") == overlay_id:
            if "text" in updates:
                ov["text"] = unicodedata.normalize("NFC", str(updates["text"] or ""))
            if "x" in updates:
                ov["x"] = round(max(0.05, min(0.95, float(updates["x"]))), 4)
            if "y" in updates:
                ov["y"] = round(max(0.05, min(0.95, float(updates["y"]))), 4)
            if "color" in updates:
                ov["color"] = str(updates["color"])
            if "bg" in updates:
                ov["bg"] = str(updates["bg"])
            if "font_size" in updates:
                ov["font_size"] = max(14, min(72, int(updates["font_size"])))
            break
    q.ui["video_overlays"] = overlays
    return q


def delete_video_overlay(p: Project, overlay_id: str) -> Project:
    """Remove a text/badge overlay from the video canvas."""
    q = p.copy()
    overlays = [ov for ov in (q.ui.get("video_overlays") or []) if ov.get("id") != overlay_id]
    q.ui["video_overlays"] = copy.deepcopy(overlays)
    return q


def default_avatar() -> Dict[str, Any]:
    return {
        "enabled": False,
        "character": "piseth_cute",
        "shape": "card",        # "card" | "circle"
        "size": 150,            # 90 .. 240 px reference on 720p canvas
        "x": 0.84,
        "y": 0.74,
        "mic_glow": True,
    }


def set_avatar(p: Project, **updates: Any) -> Project:
    """Update cute talking studio avatar configuration in project.ui['avatar']."""
    q = p.copy()
    cur = default_avatar()
    cur.update(copy.deepcopy(q.ui.get("avatar") or {}))
    for k, v in updates.items():
        if k in ("x", "y"):
            cur[k] = round(max(0.08, min(0.92, float(v))), 4)
        elif k == "size":
            cur[k] = max(60, min(280, int(v)))
        else:
            cur[k] = copy.deepcopy(v)
    q.ui["avatar"] = cur
    return q
