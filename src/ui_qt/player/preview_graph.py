"""
The preview's filter graphs. No Qt here.

- Audio (P3-5): the narration master mixed with the source's sound by mpv's lavfi-complex,
  built with the export's own filters (`export_jobs.audio_mix_filters`), so the narration is
  mastered and the original audio is turned down, muted and ducked as in the exported file.
- Canvas (P4-3, plan 5.3): when the export changes the frame (16:9 pad, 9:16 blur-fill), mpv
  applies the same transform with `vf=lavfi=[...]` at half the export size, so the preview's
  picture is the export canvas and the subtitles' `\\an2\\pos` land where the export puts
  them. The bundled libmpv is LGPL-only and has no `boxblur` (GPL); `gblur` with the same
  spread stands in for the blurred background.
"""
from typing import Optional

from src.core.timeline import Project
from src.services.export_jobs import audio_mix_filters

BG_MIN = 0.01                 # the export drops the original audio at or below this gain


def keeps_original(p: Project) -> bool:
    orig = p.timeline.track("orig_audio")
    return (bool((p.export or {}).get("keep_original_audio", True)) and not orig.muted
            and float(orig.gain) > BG_MIN)


def audio_graph(p: Project, source_aid: Optional[int], narration_aid: int) -> str:
    """lavfi-complex for mpv: `[aid<narration>]` (+ `[aid<source>]`) -> `[ao]`."""
    orig = p.timeline.track("orig_audio")
    bg_in = f"[aid{source_aid}]" if source_aid is not None and keeps_original(p) else None
    parts = audio_mix_filters(f"[aid{narration_aid}]", bg_in, "[ao]",
                              narration_volume=float((p.export or {}).get("voice_boost", 1.0)),
                              bg_volume=float(orig.gain), duck=orig.duck)
    return ";".join(parts)


# the export's canvases (export_jobs.plan_export) at half size; gblur sigma ~ boxblur=22:2 / 2
PREVIEW_SCALE = 0.5
BLUR_SIGMA = 9.2


def canvas_vf(p: Project) -> str:
    """mpv `vf` that turns the source into the export canvas ("" for the original frame)."""
    aspect = str((p.settings.get("canvas") or {}).get("aspect", "original")).lower()
    if "9:16" in aspect:
        w, h = int(1080 * PREVIEW_SCALE), int(1920 * PREVIEW_SCALE)
        return ("lavfi=[split=2[vmain][vbg];"
                f"[vbg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},gblur=sigma={BLUR_SIGMA}[vbgb];"
                f"[vmain]scale={w}:{h}:force_original_aspect_ratio=decrease[vfg];"
                "[vbgb][vfg]overlay=(W-w)/2:(H-h)/2]")
    if "16:9" in aspect:
        w, h = int(1920 * PREVIEW_SCALE), int(1080 * PREVIEW_SCALE)
        return f"lavfi=[scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2]"
    return ""
