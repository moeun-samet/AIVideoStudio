"""
The preview's audio graph (plan P3-5): the narration master mixed with the source's sound
by mpv's lavfi-complex, built with the export's own filters (`export_jobs.audio_mix_filters`),
so the narration is mastered and the original audio is turned down, muted and ducked in
the preview exactly as in the exported file. No Qt here.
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
