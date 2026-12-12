"""v1 -> v2 project migration (plan 3.7).

A v1 project is one record in the library index (`projects.json`): a video path, a list of
`{start, end, text}` segments and the voice label, tone and speed used. Migration builds the
v2 `project.json` in `projects/<id>/`, copies any narration audio the v1 TTS cache still holds
into `audio/<take hash>.wav`, writes atomically, and only then adds the `v2` key to the index
record. It copies data and never deletes v1 data, so the CTk app keeps reading the record.

It is idempotent (records with a `v2` key are skipped) and isolated (a record that fails is
logged and stays v1). Migrated projects use the `push` timing policy, which reproduces the v1
narration layout.

Everything app-specific (config values, voice profiles, the TTS cache folder, the media probe)
comes in through `MigrationContext`, so tests run without the app's globals.
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core import atomic, takes, timecode
from src.core.media_info import media_from_probe
from src.core.project_store import ProjectStore, read_index, update_index
from src.core.timeline import (Anchor, Project, Segment, SubtitleClip, Take, VideoClip, VoiceClip,
                               check, default_settings, new_project)

V1_BACKUP_FILE = "projects.v1.bak.json"
MEDIA_ID = "m_1"
VIDEO_CLIP_ID = "c_1"
DEFAULT_SUB_SPAN_US = 3_000_000   # a v1 segment without a usable end
REFERENCE_HEIGHT = 1080           # v1 subtitle margins are in 1080p pixels

# v1 subtitle placement (video_processor.generate_ass_file): ASS alignment and vertical margin.
V1_POSITIONS = {"bottom": (2, 58), "center": (5, 20), "top": (8, 65)}
V1_HIGHLIGHTS = {"yellow": "#FFFF00", "cyan": "#00FFFF", "green": "#00FF00"}


def _log():
    from src.core.logger import app_logger
    return app_logger


@dataclass
class MigrationContext:
    config: Mapping[str, Any] = field(default_factory=dict)
    profiles: Sequence[Mapping[str, Any]] = ()
    tts_cache_dir: Optional[Path] = None
    probe: Callable[[str], Optional[Dict[str, Any]]] = lambda path: None
    # Copies a recovered v1 take into the project. P0-7's engine can pass a 48 kHz converter.
    import_audio: Callable[[Path, Path], None] = shutil.copyfile
    app_version: str = ""

    @classmethod
    def from_app(cls) -> "MigrationContext":
        from src.__version__ import __version__
        from src.core.config import config_manager
        from src.core.constants import APP_CACHE_DIR
        from src.core.voice_manager import voice_manager
        from src.utils.ffmpeg_utils import probe_media
        return cls(config=dict(config_manager.config), profiles=list(voice_manager.get_all()),
                   tts_cache_dir=APP_CACHE_DIR / "tts_cache", probe=probe_media,
                   app_version=__version__)


@dataclass
class MigrationResult:
    project_id: str
    status: str                        # migrated | skipped | failed
    project: Optional[Project] = None
    error: str = ""
    recovered: int = 0                 # takes found in the v1 cache
    missing_media: bool = False


# ------------------------------------------------------------------ settings from v1
def _clone_name(label: str) -> str:
    return label.replace("សំឡេង Clone:", "").replace("Clone:", "").strip()


def resolve_voice(record: Mapping[str, Any], ctx: MigrationContext) -> Tuple[Dict[str, Any], Optional[str]]:
    """settings.default_voice for a v1 record, and the clone reference file (v1 cache key).

    As in the v1 pipeline: a label containing `Clone` is VoxCPM with the profile matched by
    name (or the saved `voice_id`), falling back to the configured clone file; `ស្រីមុំ` or
    `sreymom` is Edge Sreymom; anything else is Edge Piseth.
    """
    label = str(record.get("voice") or "")
    voice_id = str(record.get("voice_id") or "")
    is_clone = ("Clone" in label or "ផ្ទាល់ខ្លួន" in label
                or bool(voice_id and voice_id not in takes.STANDARD_VOICES))
    if not is_clone:
        vid = "sreymom" if ("ស្រីមុំ" in label or "sreymom" in label.lower() or voice_id == "sreymom") else "piseth"
        return {"engine": "edge", "voice_id": vid, "label": label}, None
    name = _clone_name(label)
    profile = next((p for p in ctx.profiles if voice_id and p.get("id") == voice_id), None)
    profile = profile or next((p for p in ctx.profiles if name and p.get("name") == name), None)
    ref = (profile or {}).get("file_path") or ctx.config.get("cloned_voice_path") or None
    voice = {"engine": "voxcpm", "voice_id": (profile or {}).get("id") or voice_id or name or "custom",
             "label": label, "ref_path": ref or "",
             "ref_sha256": takes.file_sha256(ref) if ref and os.path.isfile(ref) else "",
             "prompt_text": str(ctx.config.get("cloned_voice_prompt", "") or ""),
             "steps": int(ctx.config.get("voxcpm_steps", 8) or 8)}
    return voice, ref


def voice_params(record: Mapping[str, Any], ctx: MigrationContext) -> Tuple[float, str]:
    """(speed, pitch). Records saved after 0a-8 carry the effective values (they have a
    `pitch`); older ones get speech_speed x the tone's rate and the tone's pitch, as the v1
    pipeline computed them."""
    if record.get("pitch") is not None and record.get("speed") is not None:
        return float(record["speed"]), str(record["pitch"])
    from src.utils.script_utils import effective_voice_params
    return effective_voice_params(str(record.get("tone") or ""), float(ctx.config.get("speech_speed", 1.0)))


def v1_position(label: str) -> str:
    low = (label or "bottom").lower()
    if "center" in low or "កណ្ដាល" in low:
        return "center"
    if "top" in low or "លើ" in low:
        return "top"
    return "bottom"


def v1_color(label: str) -> str:
    low = (label or "").lower()
    if "cyan" in low or "ខៀវ" in low:
        return "cyan"
    if "green" in low or "បៃតង" in low:
        return "green"
    if "white" in low or "ស" in low:
        return "white"
    return "yellow"


def subtitle_style(config: Mapping[str, Any]) -> Dict[str, Any]:
    """The default subtitle style from the studio_sub_* keys, with the values the v1 ASS
    writer uses, so a migrated project renders the same."""
    color = v1_color(str(config.get("studio_sub_color", "")))
    m = re.search(r"(\d+)", str(config.get("studio_sub_size", "")))
    size = int(m.group(1)) if m else 38
    position = v1_position(str(config.get("studio_sub_pos", "")))
    alignment, margin_v = V1_POSITIONS[position]
    y = {"bottom": 1 - margin_v / REFERENCE_HEIGHT, "center": 0.5, "top": margin_v / REFERENCE_HEIGHT}[position]
    box = bool(config.get("studio_sub_box", False))
    return {
        "preset": "v1", "font": "Kantumruy Pro", "size_px": size, "max_chars": 34,
        "color": "#FFFFFF", "past_color": "#FFFFFF8F",
        "highlight": V1_HIGHLIGHTS.get(color, V1_HIGHLIGHTS["yellow"]),   # v1 "white" still highlights yellow
        "outline": True, "outline_px": 6 if box else 3.5, "shadow_px": 0 if box else 2,
        "box": box, "box_opacity": 0.41, "pos": [0.5, round(y, 4)],
        "karaoke": bool(config.get("studio_karaoke_sub", True)), "bold_highlight": True,
        "v1": {"color": color, "position": position, "alignment": alignment, "margin_v": margin_v},
    }


def aspect_of(config: Mapping[str, Any]) -> str:
    low = str(config.get("studio_aspect_ratio", "")).lower()
    if "9:16" in low or "tiktok" in low:
        return "9:16"
    if "16:9" in low or "youtube" in low:
        return "16:9"
    return "original"


def export_settings(config: Mapping[str, Any], record: Mapping[str, Any]) -> Dict[str, Any]:
    q = str(config.get("studio_vdo_quality", "")).lower()
    quality = "1080p" if "1080p" in q else ("720p" if "720p" in q else "original")
    b = str(config.get("studio_voice_boost", ""))
    boost = 1.5 if "150%" in b else (1.25 if "125%" in b else 1.0)
    last = str(record.get("final_video_path") or "")
    return {"filename": Path(last).stem if last else "", "quality": quality,
            "burn_subs": bool(config.get("studio_burn_sub", True)),
            "srt": bool(config.get("studio_export_srt", False)),
            "keep_original_audio": bool(config.get("keep_original_audio", True)), "voice_boost": boost,
            "hw_accel": "cpu" if str(config.get("hw_accel", "auto")).lower() == "cpu" else "auto",
            "range": "all", "last_output": last}


def _iso(stamp: Any) -> str:
    try:
        return datetime.strptime(str(stamp), "%Y-%m-%d %H:%M").astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return ""


# ------------------------------------------------------------------ build
@dataclass
class _Recovered:
    take_hash: str
    source: Path


def build_project(record: Mapping[str, Any], ctx: MigrationContext) -> Tuple[Project, List[_Recovered]]:
    """The v2 project for a v1 record, and the v1 cache files to copy in as takes. Reads the
    media and the cache; writes nothing."""
    pid = str(record.get("id") or "")
    voice, ref = resolve_voice(record, ctx)
    speed, pitch = voice_params(record, ctx)
    settings = default_settings()
    settings.update({"default_voice": voice, "default_speed": speed, "default_pitch": pitch,
                     "timing_policy": "push"})

    p = new_project(title=str(record.get("title") or ""), project_id=pid,
                    category=str(record.get("category") or "General"),
                    created_at=_iso(record.get("created_at")), app_version=ctx.app_version,
                    settings=settings)
    p.generation = {k: str(record.get(k) or "") for k in ("goal", "tone")}
    p.subtitle_styles = {"default": subtitle_style(ctx.config)}
    p.export = export_settings(ctx.config, record)
    p.timeline.track("orig_audio").gain = float(ctx.config.get("bg_audio_volume", 0.15))
    p.extra["migrated_from_v1"] = {k: record[k] for k in ("thumbnail_path", "is_favorite", "resolution",
                                                          "updated_at") if k in record}

    # segments: v1 order, empty ones dropped
    rows = []
    for seg in record.get("segments") or []:
        if not isinstance(seg, Mapping):
            continue
        text = takes.nfc(str(seg.get("text") or ""))
        if not text:
            continue
        start = timecode.parse_or(seg.get("start"), 0)
        end = timecode.parse(seg.get("end"))
        rows.append((text, start, end))

    # media and the one video clip
    path = str(record.get("video_path") or "")
    media = None
    if path:
        # A missing file keeps its record (status "missing") so the editor can relink it.
        media = media_from_probe(MEDIA_ID, path, ctx.probe(path) if os.path.isfile(path) else None)
        if not media.duration_us:   # missing or unreadable: the v1 record's length
            media.duration_us = timecode.s_to_us(float(record.get("duration") or 0))
        if not media.duration_us:   # ...or the end of the script
            media.duration_us = max(((e if e and e > s else s + DEFAULT_SUB_SPAN_US) for _, s, e in rows),
                                    default=0)
        p.media.append(media)
    length = media.duration_us if media else 0
    if media and length:
        p.timeline.video.clips.append(VideoClip(id=VIDEO_CLIP_ID, media=MEDIA_ID, src_in_us=0,
                                                src_out_us=length, start_us=0))
    if media:
        canvas_w, canvas_h = (media.video.w, media.video.h) if media.video and media.video.w else (1920, 1080)
    else:
        canvas_w, canvas_h = 1920, 1080
    aspect = aspect_of(ctx.config)
    if aspect == "9:16":
        canvas_w, canvas_h = 1080, 1920
    elif aspect == "16:9":
        canvas_w, canvas_h = 1920, 1080
    p.settings["canvas"] = {"aspect": aspect, "w": canvas_w, "h": canvas_h}

    recovered: List[_Recovered] = []
    is_clone = voice["engine"] == "voxcpm"
    tag = "custom" if is_clone else voice["voice_id"]
    for n, (text, start, end) in enumerate(rows, 1):
        sid, vid, tid = f"s_{n}", f"v_{n}", f"t_{n}"
        anchored = bool(media and length and start < length)
        anchor = Anchor(media=MEDIA_ID, src_us=start, clip=VIDEO_CLIP_ID) if anchored else None
        p.segments.append(Segment(id=sid, text=text, anchor=anchor))
        take_hash = takes.spec_hash(takes.spec_for(voice, text, speed, pitch))
        hit = takes.v1_cache_hit(ctx.tts_cache_dir, takes.v1_cache_name(
            is_clone, tag, text, speed, pitch, ref, voice.get("prompt_text"), voice.get("steps", 8)))
        duration = takes.wav_duration_us(hit) if hit else None
        if hit and duration:
            info = takes.wav_info(hit) or {}
            p.takes[take_hash] = Take(file=takes.take_rel_path(take_hash), duration_us=duration,
                                      engine=voice["engine"], voice_id=voice["voice_id"],
                                      created_at=datetime.fromtimestamp(hit.stat().st_mtime).astimezone()
                                      .isoformat(timespec="seconds"),
                                      authentic=True,
                                      extra={"source": "v1_cache", "sample_rate": info.get("sample_rate", 0)})
            recovered.append(_Recovered(take_hash, hit))
        p.timeline.voice.clips.append(VoiceClip(id=vid, segment=sid, start_us=start,
                                                take=take_hash if take_hash in p.takes else None,
                                                anchor_mode="video" if anchored else "free"))
        sub_end = end if end is not None and end > start else start + DEFAULT_SUB_SPAN_US
        p.timeline.sub.clips.append(SubtitleClip(id=tid, segment=sid, start_us=start, end_us=sub_end))
    return check(p), recovered


# ------------------------------------------------------------------ write
def backup_index_once(index_file: Path) -> Optional[Path]:
    """Copy projects.json to projects.v1.bak.json the first time only."""
    index_file = Path(index_file)
    bak = index_file.with_name(V1_BACKUP_FILE)
    if bak.exists() or not index_file.is_file():
        return bak if bak.exists() else None
    atomic.atomic_write_bytes(bak, index_file.read_bytes())
    return bak


def _copy_take(ctx: MigrationContext, src: Path, dst: Path) -> None:
    if dst.is_file():
        return                          # takes are immutable: an earlier run already copied it
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
    try:
        ctx.import_audio(Path(src), tmp)
        os.replace(tmp, dst)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def mark_v2(store: ProjectStore, project_id: str) -> None:
    """Add the "v2" key to the project's index record (every v1 field stays)."""
    rel = store.rel_path(project_id)

    def change(records):
        for rec in records:
            if rec.get("id") == project_id:
                rec["v2"] = rel        # every v1 field stays for the CTk app
        return records

    update_index(store.index_file, change)


def migrate_record(record: Mapping[str, Any], store: ProjectStore, ctx: MigrationContext,
                   force: bool = False) -> MigrationResult:
    """Migrate one index record. Never raises: a failure is logged and the record stays v1."""
    pid = str(record.get("id") or "")
    if not force and record.get("v2") and pid and store.exists(pid):
        return MigrationResult(pid, "skipped")
    try:
        if not pid:
            raise ValueError("record has no id")
        store.project_dir(pid)          # refuses ids that are not a safe folder name
        project, recovered = build_project(record, ctx)
        audio_dir = store.project_dir(pid)
        for r in recovered:
            _copy_take(ctx, r.source, audio_dir / takes.take_rel_path(r.take_hash))
        store.save(project, update_index=False)
        mark_v2(store, pid)
    except Exception as exc:  # noqa: BLE001 - one bad record must not stop the rest
        _log().error(f"v1 -> v2 migration failed for {pid or '?'}: {exc}")
        return MigrationResult(pid, "failed", error=str(exc))
    missing = bool(project.media and project.media[0].status == "missing")
    return MigrationResult(pid, "migrated", project, recovered=len(recovered), missing_media=missing)


def migrate_all(store: ProjectStore, ctx: MigrationContext) -> List[MigrationResult]:
    """The one-time bulk pass: back up the index, then migrate every record without `v2`."""
    backup_index_once(store.index_file)
    return [migrate_record(rec, store, ctx) for rec in read_index(store.index_file)]


def ensure_v2(project_id: str, store: ProjectStore, ctx: MigrationContext) -> MigrationResult:
    """Lazy migration when the editor opens a project: migrate it if it is still v1."""
    record = next((r for r in read_index(store.index_file) if r.get("id") == project_id), None)
    if record is None:
        if store.exists(project_id):
            return MigrationResult(project_id, "skipped")
        return MigrationResult(project_id, "failed", error="no such project")
    if record.get("v2") and store.exists(project_id):
        return MigrationResult(project_id, "skipped")
    backup_index_once(store.index_file)
    return migrate_record(record, store, ctx, force=True)
