"""
Segment status from the project alone (plan 3.4): draft, ready, stale or error.

`generating` (a queued or running job) and `overflow` (layout past the slot) depend on the
job queue and the narration layout; the editor adds them on top (Phase 3).
"""
from collections import Counter
from typing import Dict, List, Optional

from src.core import takes
from src.core.timeline import Project, VoiceClip

DRAFT, READY, STALE, ERROR = "draft", "ready", "stale", "error"


def clip_for(project: Project, segment_id: str) -> Optional[VoiceClip]:
    for c in project.timeline.voice.clips:
        if c.segment == segment_id:
            return c
    return None


def base_status(project: Project, segment_id: str) -> str:
    seg = project.segment_by_id(segment_id)
    if seg.last_error:
        return ERROR
    clip = clip_for(project, segment_id)
    if clip is None or not clip.take:
        return DRAFT
    if clip.take == takes.spec_hash(takes.segment_spec(project, seg)) and clip.take in project.takes:
        return READY
    return STALE


def status_counts(project: Project) -> Dict[str, int]:
    counts = Counter(base_status(project, s.id) for s in project.segments)
    return {k: counts.get(k, 0) for k in (READY, STALE, DRAFT, ERROR)}


def needs_voice(project: Project) -> List[str]:
    """Segments with text whose voice is missing, out of date or failed (draft, stale,
    error): what "ផលិតទាំងអស់ (Generate all)" makes (P3-3)."""
    return [s.id for s in project.segments
            if (s.text or "").strip() and base_status(project, s.id) in (DRAFT, STALE, ERROR)]
