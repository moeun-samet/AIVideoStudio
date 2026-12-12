"""Media records from probe results, and the fingerprint used to relink moved files (plan 3.6).

No Tk or Qt here. Probing itself runs FFmpeg and lives in `utils.ffmpeg_utils.probe_media`;
this module only turns its result into a `timeline.Media`.
"""
from __future__ import annotations

import hashlib
import os
from typing import Any, Mapping, Optional

from src.core.timeline import AudioInfo, Fingerprint, Media, VideoInfo

HEAD_TAIL_BYTES = 1 << 20  # 1 MiB from each end: fast on a 4 GB file, still specific


def head_tail_sha256(path, span: int = HEAD_TAIL_BYTES) -> str:
    """sha256 of the size plus the first and last `span` bytes."""
    size = os.path.getsize(path)
    h = hashlib.sha256(str(size).encode("ascii"))
    with open(path, "rb") as f:
        h.update(f.read(span))
        if size > span:
            f.seek(max(span, size - span))
            h.update(f.read(span))
    return h.hexdigest()


def fingerprint(path, duration_us: int) -> Fingerprint:
    st = os.stat(path)
    return Fingerprint(size=st.st_size, mtime_ns=st.st_mtime_ns,
                       head_tail_sha256=head_tail_sha256(path), duration_us=int(duration_us))


def media_from_probe(media_id: str, path: str, info: Optional[Mapping[str, Any]]) -> Media:
    """A media record for `path`: status `missing` when the file is gone, `error` when FFmpeg
    could not read it, else `ok` with the probed facts and a fingerprint."""
    path = os.path.abspath(path) if path else path
    if not path or not os.path.isfile(path):
        return Media(id=media_id, path=path or "", duration_us=0, video=VideoInfo(), status="missing")
    if not info:
        return Media(id=media_id, path=path, duration_us=0, video=VideoInfo(), status="error")
    duration = int(info.get("duration_us") or 0)
    video = None
    if info.get("has_video"):
        video = VideoInfo(w=int(info.get("w") or 0), h=int(info.get("h") or 0),
                          fps=tuple(info.get("fps") or (30, 1)), vfr=bool(info.get("vfr")),
                          rotation=int(info.get("rotation") or 0), codec=str(info.get("codec") or ""))
    audio = AudioInfo(present=bool(info.get("has_audio")),
                      sample_rate=int(info.get("sample_rate") or 0), channels=int(info.get("channels") or 0))
    return Media(id=media_id, path=path, duration_us=duration, video=video, audio=audio,
                 fingerprint=fingerprint(path, duration), status="ok")
