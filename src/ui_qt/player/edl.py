"""
The preview's edit list (plan 5.2): the video track as one mpv EDL, so mpv time is
timeline time and cuts play without seeking at clip boundaries.

Each clip plays from its proxy when the proxy was made from the media's current bytes,
otherwise from the original file. Gaps (and clips whose file is missing) play a black,
silent filler at the proxy size. No Qt here, so it is tested without a display.

The list is passed inline (`edl://seg;seg;...`): every path is written as `%<bytes>%path`,
so commas, semicolons and Khmer names need no escaping. The filler is an `av://lavfi`
source, which mpv opens inside an EDL only with `load-unsafe-playlists`; the player sets it
because it only ever loads lists built here.
"""
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from src.core.timeline import Media, Project
from src.services import media_indexer as mi

US = 1_000_000
FILLER_SIZE = (1280, 720)
FILLER_RATE = 48000


@dataclass(frozen=True)
class Segment:
    start_us: int           # timeline
    end_us: int
    path: Optional[str]     # None: filler
    src_in_us: int = 0

    @property
    def length_us(self) -> int:
        return self.end_us - self.start_us


def source_path(media: Optional[Media], project_dir) -> Optional[str]:
    if media is None:
        return None
    proxy = mi.derived_path(media, "proxy", project_dir)
    if proxy:
        return proxy
    return media.path if media.path and os.path.isfile(media.path) else None


def segments(p: Project, project_dir) -> List[Segment]:
    """Back-to-back segments from 0 to the end of the last clip (the timeline length)."""
    media = {m.id: m for m in p.media}
    out: List[Segment] = []
    t = 0
    for c in sorted(p.timeline.video.clips, key=lambda c: (c.start_us, c.end_us)):
        if c.end_us <= t:
            continue
        if c.start_us > t:
            out.append(Segment(t, c.start_us, None))
        start = max(t, c.start_us)
        out.append(Segment(start, c.end_us, source_path(media.get(c.media), project_dir),
                           c.src_in_us + (start - c.start_us)))
        t = c.end_us
    return out


def filler_format(p: Project) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """Size and rate of the first video media's proxy, so the picture does not resize at a gap."""
    for m in p.media:
        v = m.video
        if v and v.w and v.h:
            num, den = v.fps if v.fps and v.fps[0] > 0 and v.fps[1] > 0 else (30, 1)
            return mi.proxy_size(v.w, v.h, v.rotation), (int(num), int(den))
    return FILLER_SIZE, (30, 1)


def filler_url(size: Tuple[int, int], fps: Tuple[int, int]) -> str:
    w, h = size
    return (f"av://lavfi:color=c=black:s={w}x{h}:r={fps[0]}/{fps[1]}[out0];"
            f"anullsrc=r={FILLER_RATE}:cl=stereo[out1]")


def _seconds(us: int) -> str:
    return f"{us / US:.6f}"


def _entry(path: str, start_us: int, length_us: int) -> str:
    return f"%{len(path.encode('utf-8'))}%{path},start={_seconds(start_us)},length={_seconds(length_us)}"


def edl_url(p: Optional[Project], project_dir) -> Optional[str]:
    """The `edl://` URL mpv plays for the project, or None when there is nothing to play."""
    if p is None:
        return None
    segs = segments(p, project_dir)
    if not segs:
        return None
    filler = filler_url(*filler_format(p))
    return "edl://" + ";".join(_entry(s.path, s.src_in_us, s.length_us) if s.path
                               else _entry(filler, 0, s.length_us) for s in segs)
