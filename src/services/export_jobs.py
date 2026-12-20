"""Narration export: the v1 export as a job with plain settings and no widget access (P0-11).

`NarrationExportJob(settings).run()` probes the source, builds the FFmpeg graph (aspect
blur-fill or pad, quality scale, Khmer ASS burn-in, studio voice mastering, sidechain ducking
of the original audio), and runs it with the HW -> CPU fallback that keeps ducking (0a-6):
`encode_attempts`. The argv is identical to `VideoAudioProcessor.merge_narration`'s before the
move (snapshot test). The caller resolves config values into `NarrationExportSettings`.

No Tk or Qt here.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.exceptions import VideoProcessingError

NARRATION_FILTERS = ("highpass=f=80,volume={vol:.2f},acompressor=threshold=-16dB:ratio=2.2:attack=10:"
                     "release=140:makeup=1.4,alimiter=limit=0.95")
NARRATION_CHAIN = "[1:a]" + NARRATION_FILTERS
DEFAULT_DUCK = {"enabled": True, "threshold": 0.025, "ratio": 4.5, "attack_ms": 40, "release_ms": 260}
AMIX = "amix=inputs=2:duration=first:dropout_transition=2:normalize=0"


def duck_filter(duck: Optional[Dict[str, Any]] = None) -> str:
    """The sidechain compressor that ducks the original audio under the narration, from the
    orig_audio track's `duck` settings (the defaults are the 0a-6 values)."""
    d = dict(DEFAULT_DUCK)
    d.update({k: v for k, v in (duck or {}).items() if v is not None})
    return (f"sidechaincompress=threshold={float(d['threshold']):g}:ratio={float(d['ratio']):g}:"
            f"attack={float(d['attack_ms']):g}:release={float(d['release_ms']):g}")


def duck_enabled(duck: Optional[Dict[str, Any]] = None) -> bool:
    return bool((duck or DEFAULT_DUCK).get("enabled", True))


def audio_mix_filters(narr_in: str, bg_in: Optional[str], out: str, narration_volume: float = 1.0,
                      bg_volume: float = 0.15, duck: Optional[Dict[str, Any]] = None,
                      use_sidechain: bool = True) -> List[str]:
    """The audio part of the filter graph, shared by the export (`[1:a]`, `[0:a]` -> `[aout]`)
    and the preview (`[aid2]`, `[aid1]` -> `[ao]`, plan P3-5) so both duck the same way:
    the mastered narration, plus the original audio at `bg_volume` (None: none) compressed
    by the narration when ducking is on."""
    narr_chain = narr_in + NARRATION_FILTERS.format(vol=narration_volume)
    if bg_in is None:
        return [f"{narr_chain}{out}"]
    if use_sidechain and duck_enabled(duck):
        return [f"{narr_chain},asplit=2[narr_mix][narr_sc]",
                f"{bg_in}volume={bg_volume:.2f}[bg_vol]",
                f"[bg_vol][narr_sc]{duck_filter(duck)}[bg_duck]",
                f"[bg_duck][narr_mix]{AMIX}{out}"]
    return [f"{bg_in}volume={bg_volume:.2f}[bg]",
            f"{narr_chain}[narr]",
            f"[bg][narr]{AMIX}{out}"]
CPU_ENCODER: Dict[str, Any] = {"codec": "libx264", "label": "CPU (libx264)",
                               "extra_args": ["-preset", "veryfast", "-crf", "21", "-threads", "0"], "is_hw": False}
PREVIEW_QUALITY = "540p"      # quick preview (plan P5-3): half size, x264 ultrafast, CPU
PREVIEW_CODEC_ARGS = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", "-threads", "0"]
PREVIEW_LABEL = "CPU ultrafast (preview)"
PREVIEW_NOTE = "កំពុងនាំចេញមើលសាកល្បង 540p (Quick preview)..."
PREVIEW_SCALE = ("scale=w='trunc(iw*min(1,540/min(iw,ih))/2)*2':"
                 "h='trunc(ih*min(1,540/min(iw,ih))/2)*2'")
CPU_CODEC_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-threads", "0"]

Runner = Callable[..., Tuple[int, str]]   # (argv, duration_s, percent_cb, cancel_check) -> (rc, stderr)


def encode_attempts(has_bg: bool, is_hw: bool) -> List[tuple]:
    """Order in which the export tries, as (use_cpu, use_sidechain) pairs.

    Ducking (sidechaincompress) is kept for as long as possible: a hardware encoder failure is
    retried on the CPU with ducking first. Only if that fails too is ducking dropped, on the
    hardware encoder first (in case the filter was the problem) and then on the CPU. Failures
    usually happen at start-up, so the extra attempts cost little.
    """
    attempts = [(False, True)]
    if is_hw:
        attempts.append((True, True))
    if has_bg:
        attempts.append((False, False))
        if is_hw:
            attempts.append((True, False))
    return attempts


@dataclass
class NarrationExportSettings:
    video_path: str
    narration_path: str
    output_path: str
    keep_original_audio: bool = True
    bg_volume: float = 0.15
    narration_volume: float = 1.0
    duck: Optional[Dict[str, Any]] = None  # the orig_audio track's duck settings (None: defaults)
    ass_path: Optional[str] = None
    quality: str = "original"            # original | 1080p | 720p
    aspect: str = "original"             # original | 9:16 | 16:9 (v1 labels accepted)
    hw_accel: str = "auto"               # auto | cpu
    fonts_dir: str = ""
    ffmpeg: str = "ffmpeg"
    extra_vf: Optional[str] = None       # optional video edits filter chain (filter/brightness/rotate/zoom/fade)
    overlay_png: Optional[str] = None    # optional full-res RGBA PNG of Custom Text/Badge overlays
    timeline: Optional[Any] = None       # timeline_compiler.CompiledTimeline: export the edited timeline


@dataclass
class ExportPlan:
    filter_parts: List[str]
    v_map: str
    needs_reencode: bool
    has_bg: bool
    notes: List[str] = field(default_factory=list)   # progress messages, in order
    # the input layout; the defaults are the single-source export: -i video -i narration [-i overlay]
    source_inputs: Optional[List[str]] = None         # argv before the narration's -i (None: -i video)
    bg_label: str = "[0:a]"
    narr_label: str = "[1:a]"
    duration_s: Optional[float] = None                # progress length (None: the probed source)
    narr_input_args: List[str] = field(default_factory=list)   # e.g. -ss for an In/Out range


def _ffmpeg_path(path: str) -> str:
    return str(Path(path).resolve()).replace("\\", "/").replace(":", "\\:")


def plan_export(s: NarrationExportSettings, has_audio: bool) -> ExportPlan:
    return plan_video(s, has_audio)


def plan_video(s: NarrationExportSettings, has_audio: bool, src: str = "0:v", overlay_index: int = 2,
               pre_parts: Optional[List[str]] = None) -> ExportPlan:
    """The video half of the graph: aspect, quality, edits, ASS burn-in and overlay PNG, applied
    to `src` (an input stream "0:v", or a filter label such as "[vcat]" that `pre_parts` make)."""
    notes: List[str] = []
    parts: List[str] = list(pre_parts or [])
    src_tag = src if src.startswith("[") else f"[{src}]"
    aspect_low = (s.aspect or "original").lower()
    cur_v = src
    if "9:16" in aspect_low or "tiktok" in aspect_low or "vertical" in aspect_low:
        notes.append("កំពុងបម្លែងទម្រង់ TikTok / Reels (9:16 Vertical Blur-Fill)...")
        parts.append(
            f"{src_tag}split=2[vmain][vbg];"
            "[vbg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=22:2[vbgb];"
            "[vmain]scale=1080:1920:force_original_aspect_ratio=decrease[vfg];"
            "[vbgb][vfg]overlay=(W-w)/2:(H-h)/2[vasp]"
        )
        cur_v = "[vasp]"
    elif "16:9" in aspect_low or "youtube" in aspect_low:
        parts.append(f"{src_tag}scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2[vasp]")
        cur_v = "[vasp]"

    post_vf = []
    if cur_v == src:
        if s.quality == "1080p":
            post_vf.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2")
            notes.append("កែសម្រួលទំហំវីដេអូទៅ 1080p Full HD...")
        elif s.quality == "720p":
            post_vf.append("scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2")
            notes.append("កែសម្រួលទំហំវីដេអូទៅ 720p HD...")
        elif s.quality == PREVIEW_QUALITY:      # short side 540, same shape, never upscaled
            post_vf.append(PREVIEW_SCALE)
            notes.append(PREVIEW_NOTE)
    elif s.quality == PREVIEW_QUALITY:          # the canvas at half size: 540x960 or 960x540
        post_vf.append("scale=iw/2:ih/2")
        notes.append(PREVIEW_NOTE)

    if s.extra_vf:
        post_vf.append(s.extra_vf)

    if s.ass_path and os.path.exists(s.ass_path):
        post_vf.append(f"ass='{_ffmpeg_path(s.ass_path)}':fontsdir='{_ffmpeg_path(s.fonts_dir)}':shaping=complex")
        notes.append("បានភ្ជាប់ Subtitle អក្សរខ្មែរ (Kantumruy Pro + Complex Shaping)...")

    has_overlay_png = bool(s.overlay_png and os.path.exists(s.overlay_png))
    cur_tag = cur_v if cur_v.startswith("[") else f"[{cur_v}]"
    if post_vf and has_overlay_png:
        parts.append(f"{cur_tag}{','.join(post_vf)}[vpre]")
        parts.append(f"[vpre][{overlay_index}:v]overlay=0:0:format=auto[vout]")
        v_map, needs_reencode = "[vout]", True
        notes.append("បានភ្ជាប់អក្សរ និងស្លាកកាត់តលើវីដេអូ...")
    elif has_overlay_png:
        parts.append(f"{cur_tag}[{overlay_index}:v]overlay=0:0:format=auto[vout]")
        v_map, needs_reencode = "[vout]", True
        notes.append("បានភ្ជាប់អក្សរ និងស្លាកកាត់តលើវីដេអូ...")
    elif post_vf:
        parts.append(f"{cur_tag}{','.join(post_vf)}[vout]")
        v_map, needs_reencode = "[vout]", True
    else:
        v_map, needs_reencode = cur_v, cur_v.startswith("[")
    has_bg = has_audio and s.keep_original_audio and s.bg_volume > 0.01
    return ExportPlan(parts, v_map, needs_reencode, has_bg, notes)


def build_argv(s: NarrationExportSettings, plan: ExportPlan, v_codec_args: List[str],
               use_sidechain: bool = True) -> List[str]:
    """The FFmpeg argv for one attempt."""
    parts = list(plan.filter_parts)
    parts += audio_mix_filters(plan.narr_label, plan.bg_label if plan.has_bg else None, "[aout]",
                               narration_volume=s.narration_volume, bg_volume=s.bg_volume, duck=s.duck,
                               use_sidechain=use_sidechain)
    sources = ["-i", s.video_path] if plan.source_inputs is None else list(plan.source_inputs)
    inputs = [*sources, *plan.narr_input_args, "-i", s.narration_path]
    if s.overlay_png and os.path.exists(s.overlay_png):
        inputs += ["-i", s.overlay_png]
    return [s.ffmpeg, "-y", *inputs,
            "-filter_complex", ";".join(parts), "-map", plan.v_map, "-map", "[aout]",
            *v_codec_args,
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", *length_args(plan.duration_s),
            str(Path(s.output_path))]


def length_args(duration_s: Optional[float]) -> List[str]:
    """Bound the output by the known length. `-shortest` with a filter graph stops a few frames
    early or late depending on thread timing (exports were 0.2 s short or long at random), so
    it is only the fallback when the length is unknown."""
    if duration_s and duration_s > 0:
        return ["-t", f"{duration_s:.6f}"]
    return ["-shortest"]


def default_runner(argv, duration, percent_cb=None, cancel_check=None) -> Tuple[int, str]:
    """`ffmpeg_runner.run` with v1's percent messages (every 5%, then 99%+)."""
    from src.services import ffmpeg_runner
    last = [-1]

    def on_progress(frac: float) -> None:
        pct = int(frac * 100)
        if percent_cb and (pct >= last[0] + 5 or pct >= 99):
            last[0] = pct
            percent_cb(frac, f"FFmpeg កំពុងផ្គុំវីដេអូ {pct}%...")

    res = ffmpeg_runner.run(argv, duration, on_progress, cancel_check)
    return res.returncode, res.stderr_tail


class NarrationExportJob:
    def __init__(self, settings: NarrationExportSettings,
                 probe: Optional[Callable[[str], Dict[str, Any]]] = None,
                 detect_encoder: Optional[Callable[[], Dict[str, Any]]] = None,
                 runner: Optional[Runner] = None,
                 notify: Optional[Callable[[str], None]] = None,
                 percent: Optional[Callable[[float, str], None]] = None,
                 log=None):
        self.s = settings
        self._probe = probe
        self._detect = detect_encoder
        self._runner = runner or default_runner
        self._notify = notify
        self._percent = percent
        if log is None:
            from src.core.logger import app_logger
            log = app_logger
        self._log = log
        self.attempts: List[List[str]] = []
        self.encoder_label = ""            # the encoder of the attempt that succeeded

    def notify(self, msg: str) -> None:
        self._log.info(msg)
        if self._notify:
            self._notify(msg)

    def run(self, cancelled: Optional[Callable[[], bool]] = None) -> str:
        s = self.s
        sources = s.timeline.paths if s.timeline is not None else [s.video_path]
        for path in sources:
            if not os.path.exists(path):
                raise VideoProcessingError(f"រកមិនឃើញឯកសារវីដេអូដើម: {path}")
        if not os.path.exists(s.narration_path):
            raise VideoProcessingError(f"រកមិនឃើញឯកសារសំឡេងអត្ថាធិប្បាយ: {s.narration_path}")
        out_file = Path(s.output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)

        if s.timeline is not None:
            from src.services import timeline_compiler
            has_audio, duration = s.timeline.has_audio, s.timeline.length_s
            plan = timeline_compiler.plan(s, s.timeline)
        else:
            probe = self._probe
            if probe is None:
                from src.utils.ffmpeg_utils import probe_video as probe
            info = probe(s.video_path)
            has_audio = info.get("has_audio", False)
            duration = info.get("duration", 0.0)
            plan = plan_export(s, has_audio)
            plan.duration_s = float(duration or 0.0) or None
        self.notify(f"វីដេអូដើម: រយៈពេល {duration:.1f}s | សំឡេងដើម: {'មាន' if has_audio else 'គ្មាន'}")

        for note in plan.notes:
            self.notify(note)
        if plan.has_bg:
            self.notify(f"កំពុងបន្ថយសំឡេងដើមស្វ័យប្រវត្តិ (Sidechain {int(s.bg_volume * 100)}%) & Studio Audio Mastering...")
        else:
            self.notify(f"កំពុងកែលម្អគុណភាពសំឡេងអត្ថាធិប្បាយ Studio ({int(s.narration_volume * 100)}%)...")

        hw: Dict[str, Any] = {}
        if s.quality == PREVIEW_QUALITY:
            hw = {"codec": "libx264", "label": PREVIEW_LABEL, "extra_args": [], "is_hw": False}
            v_primary = v_cpu = list(PREVIEW_CODEC_ARGS)
            self.notify(f"FFmpeg កំពុង Render វីដេអូតាមរយៈ {hw['label']}...")
        elif plan.needs_reencode:
            if str(s.hw_accel).lower() != "cpu":
                detect = self._detect
                if detect is None:
                    from src.utils.ffmpeg_utils import detect_hardware_encoder as detect
                hw = detect()
            else:
                hw = dict(CPU_ENCODER)
            v_primary = ["-c:v", hw["codec"], *hw["extra_args"], "-pix_fmt", "yuv420p"]
            v_cpu = list(CPU_CODEC_ARGS)
            self.notify(f"FFmpeg កំពុង Render វីដេអូតាមរយៈ {hw['label']}...")
        else:
            v_primary = ["-c:v", "copy"]
            v_cpu = v_primary
            self.notify("FFmpeg កំពុង Muxing វីដេអូរហ័ស (Direct Copy Stream)...")

        try:
            is_hw = plan.needs_reencode and hw.get("is_hw", False)
            rc, err_txt = 1, ""
            for step, (use_cpu, use_sidechain) in enumerate(encode_attempts(plan.has_bg, is_hw)):
                if step > 0:
                    if use_cpu and is_hw:
                        self._log.warning(f"Hardware encoder {hw['codec']} failed; falling back to CPU libx264...")
                        self.notify("កំពុងប្តូរទៅ CPU libx264 Encoder...")
                    if plan.has_bg and not use_sidechain:
                        self._log.warning("Retrying audio mix without sidechaincompress: the original audio will not duck under the narration")
                        self.notify("កំពុងព្យាយាមម្តងទៀត ដោយមិនបន្ថយសំឡេងដើម (no ducking)...")
                argv = build_argv(s, plan, v_cpu if use_cpu else v_primary, use_sidechain)
                self.attempts.append(argv)
                rc, err_txt = self._runner(argv, duration, percent_cb=self._percent, cancel_check=cancelled)
                if rc == 0:
                    if s.quality == PREVIEW_QUALITY:
                        self.encoder_label = PREVIEW_LABEL
                    elif not plan.needs_reencode:
                        self.encoder_label = "Stream copy"
                    else:
                        self.encoder_label = CPU_ENCODER["label"] if use_cpu or not is_hw else hw.get("label", "")
                    break
            if rc != 0:
                self._log.error(f"FFmpeg error: {err_txt}")
                raise VideoProcessingError(f"FFmpeg បញ្ចូលសំឡេង និងវីដេអូបរាជ័យ:\n{err_txt[-400:]}")
            self.notify("ផ្គុំសំឡេង, វីដេអូ និង Subtitle ខ្មែរសម្រេចជោគជ័យ ១០០%!")
            return str(out_file.resolve())
        except InterruptedError:
            raise
        except Exception as e:  # v1 wraps every failure, its own included, in this message
            self._log.error(f"Execution error in NarrationExportJob: {e}", exc_info=True)
            raise VideoProcessingError(f"ដំណើរការ FFmpeg បរាជ័យ: {e}")


class ExportQueue:
    """Exports run one at a time, in order (plan P5-2; a queue UI is deferred). `submit(fn)`
    returns a `concurrent.futures.Future`; a job still waiting can be cancelled."""

    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="export")
        self._lock = threading.Lock()
        self._jobs: List[Any] = []

    def submit(self, fn: Callable[[], Any]):
        fut = self._pool.submit(fn)
        with self._lock:
            self._jobs.append(fut)
        fut.add_done_callback(self._forget)
        return fut

    def _forget(self, fut) -> None:
        with self._lock:
            if fut in self._jobs:
                self._jobs.remove(fut)

    @property
    def pending(self) -> int:
        """Jobs submitted and not finished, the running one included."""
        with self._lock:
            return len(self._jobs)

    def shutdown(self, wait: bool = False) -> None:
        self._pool.shutdown(wait=wait, cancel_futures=True)
