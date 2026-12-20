"""The CTk Studio's "narrate and export" pipeline over the Phase 0 services (P0-12).

The Studio gathers its widget values into a `StudioExportRequest`; `StudioExport.run()` does
the rest without touching a widget:

1. builds the v2 project the way migration does (`migrate_v1.build_project`: push timing,
   v1 subtitle style and export settings), under the id the library record will get;
2. renders the takes through `tts_jobs` into the project folder (`audio/<spec hash>.wav`),
   so a re-export reuses them;
3. mixes the narration master (`narration_mixer`, push = the 0a layout) and asks before
   exporting narration that would be cut at the video end;
4. writes the subtitles from the laid-out audio (`subtitle_renderer`, legacy path: the same
   ASS and SRT as 0a) and runs `export_jobs.NarrationExportJob`;
5. saves `project.json` next to the record; the Studio then saves the v1 record and links
   it with `migrate_v1.mark_v2`.

Progress messages and points are the v1 pipeline's. No Tk or Qt here.
"""
from __future__ import annotations

import copy
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core import takes, timecode
from src.core.migrate_v1 import MigrationContext, build_project
from src.core.project_store import ProjectStore
from src.core.timeline import Project
from src.services import narration_layout as nl
from src.services import narration_mixer, subtitle_renderer, timeline_compiler
from src.services.export_jobs import NarrationExportJob, NarrationExportSettings
from src.services.tts_engine import TtsEngine, request_for
from src.services.tts_jobs import TtsJobQueue

CANCELLED = "ដំណើរការត្រូវបានបោះបង់"
CUT_CANCELLED = "បានបោះបង់ការនាំចេញ ព្រោះសំឡេងលើសវីដេអូ"
STEPS = 3
STEP_VOICE = "ផលិតសំឡេង"
STEP_MIX = "ផ្គុំសំឡេង"
STEP_SUBS = "បញ្ចូលអក្សររត់"
STEP_RENDER = "Render វីដេអូ"
NO_CLONE_SAMPLE = "សូម Upload សំឡេងគំរូជាមុនសិន ដោយចុចលើប៊ូតុង [+ Clone]!"


@dataclass
class StudioExportRequest:
    project_id: str
    title: str
    video_path: str
    segments: List[Dict[str, Any]]          # the script panel's v1 rows {start, end, text}
    script_text: str                        # used when there are no rows: one take for all
    output_video: str
    narration_path: str                     # temporary master WAV (removed afterwards)
    goal: str = ""
    tone: str = ""
    category: str = "General"
    voice_label: str = ""
    voice_id: str = "piseth"
    speed: float = 1.0                      # effective: speech speed x tone rate
    pitch: str = "+0Hz"
    control_instruction: str = ""
    config: Dict[str, Any] = field(default_factory=dict)   # studio_* values and voice settings
    profiles: Sequence[Mapping[str, Any]] = ()
    fonts_dir: str = ""
    ffmpeg: str = ""
    extra_vf: Optional[str] = None
    overlay_png: Optional[str] = None
    keep_narration: bool = False
    # the Qt editor's own subtitle style and burn-in (Phase 4), so the export draws what its
    # preview shows; None: the v1 style from `config` (the CTk Studio)
    subtitle_styles: Optional[Dict[str, Any]] = None
    burn_subs: Optional[bool] = None
    quality: Optional[str] = None           # run_project: the export dialog's choice over project.export
    range_us: Optional[Tuple[int, int]] = None   # run_project: export only [in, out) of the timeline


@dataclass
class StudioCallbacks:
    notify: Callable[[str], None] = lambda m: None             # log line + status text
    progress: Callable[[float, str], None] = lambda p, m: None  # loading bar
    log: Callable[[str, str], None] = lambda m, level: None
    confirm_cut: Callable[[str], bool] = lambda message: True
    cancelled: Callable[[], bool] = lambda: False
    step: Callable[[int, str], None] = lambda n, label: None    # export dialog "ជំហាន n/3"


@dataclass
class StudioExportResult:
    output: str
    project: Project
    placements: List[narration_mixer.ClipLayout]
    srt_path: Optional[str]
    duration_s: float
    resolution: str
    encoder: str = ""


def _remove(*paths) -> None:
    for p in paths:
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


class StudioExport:
    def __init__(self, store: ProjectStore, engine: TtsEngine,
                 probe_video: Optional[Callable[[str], Dict[str, Any]]] = None,
                 probe_media: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
                 atempo: Optional[Callable] = None, export_runner: Optional[Callable] = None,
                 detect_encoder: Optional[Callable] = None, lanes: Optional[Dict[str, int]] = None):
        from src.utils import ffmpeg_utils
        self.store, self.engine = store, engine
        self.probe_video = probe_video or ffmpeg_utils.probe_video
        self.probe_media = probe_media or ffmpeg_utils.probe_media
        self.atempo, self.export_runner, self.detect_encoder = atempo, export_runner, detect_encoder
        self.lanes = lanes
        self.last_encoder = ""

    # ---------------------------------------------------------------- pipeline
    def run(self, req: StudioExportRequest, cb: StudioCallbacks) -> StudioExportResult:
        self._check(cb)
        v_meta = self.probe_video(req.video_path)
        v_dur = float(v_meta.get("duration", 60.0))
        spoken = [i for i, s in enumerate(req.segments) if str(s.get("text", "")).strip()]
        whole = not spoken                   # no script rows: the whole script is one take
        rows = req.segments if not whole else [
            {"start": "00:00", "end": timecode.format_cc(timecode.s_to_us(v_dur)), "text": req.script_text}]
        project = self.build(req, rows, v_dur)
        if whole:
            project.segments[0].timing_policy = "overlap"   # v1 placed it at 0 as it came
        script_index = {f"s_{n}": i for n, i in enumerate(spoken or [0], 1)}

        voice = project.settings["default_voice"]
        if voice["engine"] == "voxcpm" and not (voice.get("ref_path") and os.path.exists(voice["ref_path"])):
            raise RuntimeError(NO_CLONE_SAMPLE)
        project_dir = self.store.project_dir(project.id)
        (project_dir / takes.AUDIO_DIR).mkdir(parents=True, exist_ok=True)

        if whole:
            cb.progress(0.60, "កំពុងផលិតសំឡេងភាសាខ្មែរ (Khmer TTS)...")
        else:
            cb.notify(f"កំពុងផលិតសំឡេងស៊ីចង្វាក់គ្នា ({len(spoken)} ឈុត) តាមពេលវេលាវីដេអូ...")
        self.synthesize(project, project_dir, req, cb)

        self._check(cb)
        kw = {"atempo": self.atempo} if self.atempo else {}
        mix = narration_mixer.render(project, project_dir, req.narration_path,
                                     length_us=timecode.s_to_us(v_dur), cancelled=cb.cancelled, **kw)
        if not whole:
            cb.notify("សំឡេងត្រូវបានផ្គុំស៊ីចង្វាក់គ្នាតាមម៉ោងវីដេអូ ១០០%!")
            self._confirm_cut(mix.placements, script_index, req, cb)

        ass_path, srt_path = None, None
        if not whole:
            self.sync_subtitles(project, mix.placements)
            ass_path, srt_path = self.write_subtitles(project, project_dir, req, cb)

        self._check(cb)
        cb.progress(0.85, "សំឡេងត្រូវបានបង្កើតរួចរាល់! កំពុងកាត់តវីដេអូ Subtitle និងផ្គុំសំឡេង...")
        try:
            out = self.export(project, req, ass_path, cb)
        finally:
            _remove(ass_path, None if req.keep_narration else req.narration_path)
        project.export["last_output"] = out
        self.store.save(project, update_index=False)
        cb.progress(0.98, "កំពុងរក្សាទុកវីដេអូសម្រេច...")
        return StudioExportResult(out, project, mix.placements, srt_path, v_dur,
                                  str(v_meta.get("resolution", "1080p")))

    def run_project(self, project: Project, req: StudioExportRequest, cb: StudioCallbacks) -> StudioExportResult:
        """Export the editor's project as it stands (plan P5-1): its video track with cuts and
        gaps (`timeline_compiler`), its takes (missing or stale ones are rendered), its voice
        layout, subtitle style and export settings. The editor's project is not changed: the
        result carries the exported copy."""
        self._check(cb)
        project = copy.deepcopy(project)
        if req.subtitle_styles is not None:
            project.subtitle_styles = copy.deepcopy(dict(req.subtitle_styles))
        if req.burn_subs is not None:
            project.export["burn_subs"] = bool(req.burn_subs)
        if req.quality:
            project.export["quality"] = req.quality
        voice = project.settings.get("default_voice") or {}
        if voice.get("engine") == "voxcpm" and not (voice.get("ref_path") and os.path.exists(voice["ref_path"])):
            raise RuntimeError(NO_CLONE_SAMPLE)
        ct = timeline_compiler.compile_timeline(project, req.range_us)
        full_us = max(c.end_us for c in project.timeline.video.clips)
        project_dir = self.store.project_dir(project.id)
        (project_dir / takes.AUDIO_DIR).mkdir(parents=True, exist_ok=True)

        texts = {seg.id for seg in project.segments if seg.text.strip()}
        spoken = [c for c in project.timeline.voice.clips if c.segment in texts]
        cb.step(1, STEP_VOICE)
        cb.notify(f"កំពុងផលិតសំឡេងស៊ីចង្វាក់គ្នា ({len(spoken)} ឈុត) តាមពេលវេលាវីដេអូ...")
        self.synthesize(project, project_dir, req, cb)

        self._check(cb)
        cb.step(2, STEP_MIX)
        kw = {"atempo": self.atempo} if self.atempo else {}
        mix = narration_mixer.render(project, project_dir, req.narration_path, length_us=full_us,
                                     cancelled=cb.cancelled, **kw)
        cb.notify("សំឡេងត្រូវបានផ្គុំស៊ីចង្វាក់គ្នាតាមម៉ោងវីដេអូ ១០០%!")
        self._confirm_cut(mix.placements, {s.id: i for i, s in enumerate(project.segments)}, req, cb)
        self.sync_subtitles(project, mix.placements)
        subs = project
        if req.range_us is not None:          # subtitles in the range's own time
            subs = copy.deepcopy(project)
            subtitle_renderer.shift_to_range(subs, ct.offset_us, ct.offset_us + ct.length_us)
        ass_path, srt_path = self.write_subtitles(subs, project_dir, req, cb)

        self._check(cb)
        cb.step(3, STEP_SUBS if ass_path else STEP_RENDER)
        cb.progress(0.85, "សំឡេងត្រូវបានបង្កើតរួចរាល់! កំពុងកាត់តវីដេអូ Subtitle និងផ្គុំសំឡេង...")
        try:
            out = self.export(project, req, ass_path, cb, timeline=ct)
        finally:
            _remove(ass_path, None if req.keep_narration else req.narration_path)
        project.export["last_output"] = out
        cb.progress(0.98, "កំពុងរក្សាទុកវីដេអូសម្រេច...")
        return StudioExportResult(out, project, mix.placements, srt_path, ct.length_s,
                                  str(project.export.get("quality") or "original"), self.last_encoder)

    @staticmethod
    def _check(cb: StudioCallbacks) -> None:
        if cb.cancelled():
            raise InterruptedError(CANCELLED)

    def build(self, req: StudioExportRequest, rows, v_dur: float) -> Project:
        record = {"id": req.project_id, "title": req.title, "video_path": req.video_path,
                  "final_video_path": req.output_video, "duration": v_dur, "category": req.category,
                  "goal": req.goal, "tone": req.tone, "voice": req.voice_label, "voice_id": req.voice_id,
                  "speed": req.speed, "pitch": req.pitch, "segments": rows}
        ctx = MigrationContext(config=req.config, profiles=req.profiles, probe=self.probe_media)
        project, _ = build_project(record, ctx)
        if req.subtitle_styles is not None:
            project.subtitle_styles = copy.deepcopy(dict(req.subtitle_styles))
        if req.burn_subs is not None:
            project.export["burn_subs"] = bool(req.burn_subs)
        return project

    # ---------------------------------------------------------------- takes
    def synthesize(self, project: Project, project_dir: Path, req: StudioExportRequest,
                   cb: StudioCallbacks) -> None:
        segments = {s.id: s for s in project.segments}
        clips = [c for c in project.timeline.voice.clips
                 if c.segment in segments and segments[c.segment].text.strip()]
        total = len(clips)
        if not total:
            return
        starts = {c.segment: timecode.format_cc(c.start_us) for c in clips}
        state = {"done": 0, "failed": None}
        results: Dict[str, Any] = {}
        finished = threading.Event()
        lock = threading.Lock()

        def on_event(ev):
            if ev.kind == "progress":
                cb.notify(ev.message)
            elif ev.kind == "retry":
                cb.log(f"Retrying TTS after a pause: {ev.error}", "WARNING")
            elif ev.kind == "done":
                with lock:
                    results[ev.take_hash] = ev.result
                    for owner in ev.owners:
                        state["done"] += 1
                        msg = f"ផលិតសំឡេងជោគជ័យ {state['done']}/{total} (ម៉ោង {starts.get(owner, '00:00')})..."
                        cb.progress(0.15 + state["done"] / max(1, total) * 0.60, msg)
                        cb.log(msg, "INFO")
                    if state["done"] >= total:
                        finished.set()
            elif ev.kind == "failed":
                state["failed"] = ev.error or "TTS failed"
                finished.set()

        queue = TtsJobQueue(self.engine.render, on_event=on_event, lanes=self.lanes)
        try:
            requests = {}
            for clip in clips:
                r = request_for(project, segments[clip.segment])
                r.control_instruction = req.control_instruction
                requests[clip.id] = r
                queue.submit(r, project_dir, owner=clip.segment)
            while not finished.wait(0.1):
                if cb.cancelled():
                    raise InterruptedError(CANCELLED)
            if state["failed"]:
                raise RuntimeError(state["failed"])
            if cb.cancelled():
                raise InterruptedError(CANCELLED)
        finally:
            queue.shutdown(wait=False)   # drops what is still queued; a running take finishes
        for clip in clips:
            h = takes.spec_hash(requests[clip.id].spec)
            project.takes[h] = results[h].take
            clip.take = h

    # ---------------------------------------------------------------- after the mix
    def _confirm_cut(self, placements, script_index, req, cb) -> None:
        """v1's warning before exporting narration that runs past the video end."""
        legacy = [nl.Placement(script_index.get(p.segment, 0), p.rate, p.start, p.tempo, p.length, p.end,
                               p.cut, p.placed) for p in placements]
        warning = nl.cut_warning_text(legacy)
        if not warning:
            return
        cb.log(nl.cut_log_text(legacy), "WARNING")
        if not cb.confirm_cut(warning):
            _remove(req.narration_path)
            cb.log("Export cancelled: narration past video end", "WARNING")
            raise InterruptedError(CUT_CANCELLED)
        cb.log("Export anyway: narration past video end will be cut", "WARNING")

    @staticmethod
    def sync_subtitles(project: Project, placements) -> None:
        """Linked subtitles take the laid-out audio span (shared with the preview)."""
        subtitle_renderer.apply_linked_spans(project, placements)

    def write_subtitles(self, project, project_dir: Path, req, cb):
        ass_path = srt_path = None
        if project.export.get("burn_subs", True):
            path = project_dir / "cache" / f"{Path(req.output_video).stem}.ass"
            try:
                subtitle_renderer.render_ass(project, path)
                ass_path = str(path)
                cb.notify("បានរៀបចំ Subtitle អក្សរខ្មែរ (Kantumruy Pro) រួចរាល់!")
            except Exception as err:  # noqa: BLE001 - v1 exported without subtitles then
                cb.log(f"Could not generate ASS subtitle: {err}", "WARNING")
        if project.export.get("srt", False):
            path = Path(req.output_video).with_suffix(".srt")
            try:
                subtitle_renderer.render_srt(project, path)
                srt_path = str(path)
                cb.notify(f"បានបង្កើតឯកសារ Subtitle (.srt): {path.name}")
            except Exception as err:  # noqa: BLE001
                cb.log(f"Could not generate SRT subtitle: {err}", "WARNING")
        return ass_path, srt_path

    def export(self, project: Project, req: StudioExportRequest, ass_path: Optional[str], cb,
               timeline: Optional[timeline_compiler.CompiledTimeline] = None) -> str:
        ex = project.export
        ffmpeg = req.ffmpeg
        if not ffmpeg:
            from src.utils.ffmpeg_utils import get_ffmpeg_binary
            ffmpeg = get_ffmpeg_binary()
        settings = NarrationExportSettings(
            video_path=req.video_path, narration_path=req.narration_path, output_path=req.output_video,
            keep_original_audio=bool(ex.get("keep_original_audio", True))
            and not project.timeline.track("orig_audio").muted,     # the header's Mute (P2-7)
            bg_volume=float(project.timeline.track("orig_audio").gain),
            narration_volume=float(ex.get("voice_boost", 1.0)), ass_path=ass_path,
            duck=project.timeline.track("orig_audio").duck,
            quality=ex.get("quality", "original"), aspect=project.settings.get("canvas", {}).get("aspect", "original"),
            hw_accel=ex.get("hw_accel", "auto"), fonts_dir=req.fonts_dir, ffmpeg=ffmpeg,
            extra_vf=req.extra_vf, overlay_png=req.overlay_png, timeline=timeline)

        def percent(frac: float, msg: str) -> None:
            cb.progress(0.85 + max(0.0, min(1.0, frac)) * 0.12, msg)

        job = NarrationExportJob(settings, probe=self.probe_video, detect_encoder=self.detect_encoder,
                                 runner=self.export_runner, notify=cb.notify, percent=percent)
        out = job.run(cb.cancelled)
        self.last_encoder = job.encoder_label
        return out
