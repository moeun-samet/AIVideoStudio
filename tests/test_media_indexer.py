"""T-I1..T-I5 (P1-6): probe parsing of recorded FFmpeg output (incl. VFR), the derived files
(peaks, sprite, 720p CFR proxy) made with the bundled FFmpeg, progress, cancel and failure
without leftovers, fingerprint re-use, relink scoring (exact, same length, refused) and batch
relink."""
import os
import shutil
import struct
from pathlib import Path

import pytest

from src.core import timeline as T
from src.core.commands import UndoStack
from src.core.media_info import fingerprint, media_from_probe
from src.services import media_indexer as mi
from src.utils import ffmpeg_utils

S = 1_000_000

# ------------------------------------------------------------------ T-I1 probe parsing

VFR_RECORDING = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'Screen Recording 2026-12-01 at 10.12.44.mov':
  Duration: 00:04:21.37, start: 0.000000, bitrate: 10734 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709, progressive), 3456x2164 [SAR 1:1 DAR 216:135], 10500 kb/s, 52.17 fps, 60 tbr, 6k tbn (default)
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 191 kb/s (default)
"""
PHONE_ROTATED = """  Duration: 00:00:12.03, start: 0.000000, bitrate: 17000 kb/s
  Stream #0:0[0x1](und): Video: hevc (Main) (hvc1 / 0x31637668), yuv420p(tv, bt709), 1920x1080, 16000 kb/s, 29.97 fps, 29.97 tbr, 600 tbn (default)
      Side data:
        displaymatrix: rotation of -90.00 degrees
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz, mono, fltp, 96 kb/s (default)
"""


def test_probe_parsing_of_recorded_outputs():
    v = ffmpeg_utils.parse_ffmpeg_info(VFR_RECORDING)
    assert (v["w"], v["h"], v["codec"], v["fps"], v["vfr"]) == (3456, 2164, "h264", (60, 1), True)
    assert v["duration_us"] == 261_370_000 and (v["sample_rate"], v["channels"]) == (48000, 2)
    r = ffmpeg_utils.parse_ffmpeg_info(PHONE_ROTATED)
    assert (r["codec"], r["fps"], r["vfr"], r["rotation"], r["channels"]) == ("hevc", (30000, 1001), False, 90, 1)
    # within the tolerance: CFR
    near = VFR_RECORDING.replace("52.17 fps", "59.94 fps").replace("60 tbr", "59.94 tbr")
    assert ffmpeg_utils.parse_ffmpeg_info(near)["vfr"] is False
    assert ffmpeg_utils.parse_ffmpeg_info(near)["fps"] == (60000, 1001)
    # a few percent off the base rate is a variable frame rate (screen recordings)
    assert ffmpeg_utils.parse_ffmpeg_info(VFR_RECORDING.replace("52.17 fps", "58.20 fps"))["vfr"] is True
    assert ffmpeg_utils.parse_ffmpeg_info(VFR_RECORDING.replace("52.17 fps", "59.80 fps"))["vfr"] is False


def test_vfr_reaches_the_media_record(tmp_path):
    f = tmp_path / "rec.mov"
    f.write_bytes(b"x" * 100)
    m = media_from_probe("m_1", str(f), ffmpeg_utils.parse_ffmpeg_info(VFR_RECORDING))
    assert m.video.vfr and m.video.fps == (60, 1)
    assert T.Media.from_dict(m.to_dict()).video.vfr


# ------------------------------------------------------------------ plans (no FFmpeg)


def video_media(mid="m_1", path="/v.mp4", w=3456, h=2164, fps=(60, 1), dur=10 * S, audio=True, rotation=0):
    return T.Media(id=mid, path=path, duration_us=dur, video=T.VideoInfo(w=w, h=h, fps=fps, rotation=rotation),
                   audio=T.AudioInfo(present=audio, sample_rate=48000 if audio else 0, channels=2 if audio else 0))


def test_proxy_plan():
    assert mi.proxy_size(3456, 2164) == (1150, 720)
    assert mi.proxy_size(1920, 1080) == (1280, 720)
    assert mi.proxy_size(1080, 1920) == (404, 720)
    assert mi.proxy_size(1920, 1080, rotation=90) == (404, 720)      # displayed upright
    assert mi.proxy_size(641, 361) == (640, 360)                      # never upscaled; even
    assert mi.proxy_size(0, 0) == (0, 0)
    argv = mi.proxy_argv("ffmpeg", "/in.mov", "/out.mp4", video_media(fps=(60, 1)))
    s = " ".join(argv)
    assert "scale=1150:720" in s and "-r 60 " in s and "-fps_mode cfr" in s
    assert "-g 30 -keyint_min 30" in s and "-progress pipe:1" in s and argv[-1] == "/out.mp4"
    ntsc = " ".join(mi.proxy_argv("ffmpeg", "/in", "/out", video_media(fps=(30000, 1001))))
    assert "-r 30000/1001" in ntsc and "-g 15 " in ntsc
    assert "-map 0:a:0?" in s                                         # optional audio


def test_sprite_plan():
    assert mi.thumb_interval_us(261 * S) == S
    assert mi.thumb_interval_us(600 * S) == S
    assert mi.thumb_interval_us(3600 * S) == 6 * S                    # at most 600 thumbnails
    assert mi.sprite_grid(261 * S, S) == (261, 10, 27)
    assert mi.sprite_grid(3 * S, S) == (3, 3, 1)
    assert mi.sprite_grid(0, S) == (1, 1, 1)
    vf = mi.sprite_argv("ffmpeg", "/in", "/out.jpg", 261 * S)[mi.sprite_argv("ffmpeg", "/in", "/o", 261 * S).index("-vf") + 1]
    assert "fps=1000000/1000000" in vf and "scale=160:90" in vf and "tile=10x27" in vf


def test_peaks_from_pcm():
    rate = mi.PEAKS_RATE
    win = rate // mi.PEAKS_PER_SEC
    samples = [0] * win + [16384] + [0] * (win - 1) + [-32768] + [0] * 5
    pk = mi.peaks_from_pcm(struct.pack(f"<{len(samples)}h", *samples))
    assert list(pk.astype(float)) == [0.0, 0.5, 1.0] and str(pk.dtype) == "float16"
    assert len(mi.peaks_from_pcm(b"")) == 0
    assert len(mi.peaks_from_pcm(b"\x01")) == 0                       # half a sample is dropped


def test_progress_lines_and_overall():
    assert mi.parse_progress("out_time_us=1500000\n", 3 * S) == 0.5
    assert mi.parse_progress("out_time_ms=6000000", 3 * S) == 1.0     # clamped
    assert mi.parse_progress("out_time_us=N/A", 3 * S) is None
    assert mi.parse_progress("frame=12", 3 * S) is None
    assert mi.parse_progress("out_time_us=5", 0) is None
    assert mi.overall("peaks", 1.0) == pytest.approx(0.1)
    assert mi.overall("sprite", 0.5) == pytest.approx(0.2)
    assert mi.overall("proxy", 1.0) == pytest.approx(1.0)


def test_cancel_stops_the_running_process():
    import sys
    import time
    cancel = mi.Cancel()
    script = "import sys, time; print('out_time_us=1000', flush=True); time.sleep(60)"
    t0 = time.monotonic()
    with pytest.raises(mi.Cancelled):
        mi.run_ffmpeg([sys.executable, "-c", script], 3 * S, lambda st, f: cancel.set(), cancel, "proxy")
    assert time.monotonic() - t0 < 20


def test_failed_step_reports_the_log_tail():
    import sys
    with pytest.raises(mi.IndexFailed) as exc:
        mi.run_ffmpeg([sys.executable, "-c", "import sys; sys.stderr.write('bad input'); sys.exit(3)"],
                      S, lambda st, f: None, mi.Cancel(), "sprite")
    assert str(exc.value) == "sprite: FFmpeg exited with 3: bad input"


# ------------------------------------------------------------------ real FFmpeg runs


def project_with(media_paths, ff_probe=ffmpeg_utils.probe_media):
    p = T.new_project("idx")
    for i, path in enumerate(media_paths, 1):
        p.media.append(media_from_probe(f"m_{i}", str(path), ff_probe(str(path))))
    return p


@pytest.mark.media
def test_index_makes_proxy_sprite_and_peaks(media, tmp_path):
    from tests.media import ffmpeg_binary, probe
    ff = ffmpeg_binary()
    p = project_with([media.path("clip_16x9"), media.path("clip_hires")])
    seen = []
    r = mi.index_media(p, "m_1", tmp_path, ff, on_progress=lambda st, f: seen.append((st, f)))
    d = r.derived
    assert not r.reused and d["source_sha"] == p.media[0].fingerprint.head_tail_sha256
    assert d["proxy"] == "cache/m_1_proxy720.mp4" and d["thumbs"] == "cache/m_1_thumbs.jpg"
    assert d["peaks"] == "cache/m_1_peaks.npy" and d["peaks_per_sec"] == 200
    assert (d["thumbs_interval_us"], d["thumb_size"], d["thumbs_cols"]) == (S, [160, 90], 3)
    pr = probe(tmp_path / d["proxy"])
    assert (pr.width, pr.height, pr.fps, pr.has_audio) == (640, 360, 30.0, True)
    peaks = mi.load_peaks(tmp_path / d["peaks"])
    assert len(peaks) == 600 and 0.05 < float(peaks.max()) <= 1.0
    for step in mi.STEPS:
        fr = [f for st, f in seen if st == step]
        assert fr and fr[-1] == 1.0 and fr == sorted(fr), step
    assert [st for st, _f in seen] == sorted((st for st, _f in seen), key=mi.STEPS.index)
    seen.clear()
    hi = mi.index_media(p, "m_2", tmp_path, ff, on_progress=lambda st, f: seen.append((st, f)))
    assert ("peaks", 1.0) in seen                                       # skipped step still completes
    pr = probe(tmp_path / hi.derived["proxy"])
    assert (pr.width, pr.height) == (1150, 720) and "peaks" not in hi.derived      # no audio track
    assert not list((tmp_path / "cache").glob("*.part*"))
    p.media[1].status = "error"
    p = mi.apply_result(mi.apply_result(p, r), hi)
    assert p.media[1].status == "ok"
    assert mi.needs_index(p, tmp_path) == []


@pytest.mark.media
def test_cancel_and_failure_leave_nothing_behind(media, tmp_path):
    from tests.media import ffmpeg_binary
    ff = ffmpeg_binary()
    p = project_with([media.path("clip_long")])
    cancel = mi.Cancel()

    def run(argv, dur, on_progress, c, step="", capture_stdout=False):
        if step == "proxy":
            cancel.set()
        return mi.run_ffmpeg(argv, dur, on_progress, c, step, capture_stdout)

    with pytest.raises(mi.Cancelled):
        mi.index_media(p, "m_1", tmp_path, ff, cancel=cancel, run=run)
    cache = tmp_path / "cache"
    assert not (cache / "m_1_proxy720.mp4").exists() and not list(cache.glob("*.part*"))
    broken = tmp_path / "broken.mp4"
    shutil.copy(media.path("clip_16x9"), broken)
    p2 = project_with([broken])
    with open(broken, "r+b") as f:                 # keep the probe result, break the bytes
        f.seek(0)
        f.write(b"\0" * os.path.getsize(broken))
    with pytest.raises(mi.IndexFailed) as exc:
        mi.index_media(p2, "m_1", tmp_path / "p2", ff)
    assert "FFmpeg exited" in str(exc.value)
    assert not list((tmp_path / "p2" / "cache").glob("*"))


def test_an_interrupted_step_removes_its_part_file(tmp_path):
    src = tmp_path / "v.mp4"
    src.write_bytes(b"v" * 100)
    p = T.new_project("part")
    p.media.append(video_media("m_1", str(src), audio=False))

    def run(argv, dur, on_progress, cancel, step="", capture_stdout=False):
        Path(argv[-1]).write_bytes(b"half")
        if step == "proxy":
            raise mi.Cancelled(step)

    with pytest.raises(mi.Cancelled):
        mi.index_media(p, "m_1", tmp_path / "proj", "ffmpeg", run=run)
    assert sorted(f.name for f in (tmp_path / "proj" / "cache").iterdir()) == ["m_1_thumbs.jpg"]


# ------------------------------------------------------------------ T-I2 fingerprint re-use


def fake_index(project, media_id, project_dir):
    """Write placeholder derived files as an index run would (no FFmpeg)."""
    m = project.media_by_id(media_id)
    paths = mi.cache_paths(media_id)
    for rel in paths.values():
        f = project_dir / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"derived")
    return mi.apply_result(project, mi.IndexResult(media_id, m.fingerprint.head_tail_sha256,
                                                   mi.derived_record(m, paths, m.fingerprint.head_tail_sha256)))


def two_files(tmp_path, same=True):
    a = tmp_path / "a.mp4"
    b = tmp_path / "b.mp4"
    a.write_bytes(b"A" * 5000)
    b.write_bytes(b"A" * 5000 if same else b"B" * 5000)
    p = T.new_project("fp")
    for i, f in enumerate((a, b), 1):
        m = video_media(f"m_{i}", str(f), w=640, h=360, fps=(30, 1), dur=3 * S)
        m.fingerprint = fingerprint(str(f), 3 * S)
        p.media.append(m)
    return p


def test_unchanged_files_reuse_their_derived_files(tmp_path):
    p = two_files(tmp_path)
    proj = tmp_path / "proj"
    p = fake_index(p, "m_1", proj)
    assert mi.needs_index(p, proj) == ["m_2"]
    calls = []
    r = mi.index_media(p, "m_1", proj, "ffmpeg", run=lambda *a, **k: calls.append(a))
    assert r.reused and calls == []                                    # reopened: nothing runs
    r2 = mi.index_media(p, "m_2", proj, "ffmpeg", run=lambda *a, **k: calls.append(a))
    assert r2.reused and r2.derived["proxy"] == "cache/m_1_proxy720.mp4" and calls == []   # same bytes
    (proj / "cache" / "m_1_thumbs.jpg").unlink()                       # a derived file went away
    assert set(mi.needs_index(p, proj)) == {"m_1", "m_2"}
    assert mi.reusable(p, p.media[0], proj, p.media[0].fingerprint.head_tail_sha256) is None


def test_changed_bytes_are_indexed_again(tmp_path):
    p = two_files(tmp_path, same=False)
    proj = tmp_path / "proj"
    p = fake_index(p, "m_1", proj)
    assert mi.needs_index(p, proj) == ["m_2"]
    # m_1's file is rewritten: its fingerprint no longer matches the derived files
    (tmp_path / "a.mp4").write_bytes(b"C" * 5000)
    p.media[0].fingerprint = fingerprint(str(tmp_path / "a.mp4"), 3 * S)
    assert mi.needs_index(p, proj) == ["m_1", "m_2"]
    p.media[1].status = "missing"
    assert mi.needs_index(p, proj) == ["m_1"]


# ------------------------------------------------------------------ T-I3..I5 relink


def probe_of(duration_us, w, h, video=True):
    return lambda path: {"has_video": video, "duration_us": duration_us, "w": w, "h": h}


@pytest.fixture
def moved(tmp_path):
    """A recording that moved from old/ to new/, with a renamed copy and other files."""
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "day1").mkdir(parents=True)
    (new / "day1").mkdir(parents=True)
    data = os.urandom(3 << 20)
    src = old / "day1" / "rec.mov"
    src.write_bytes(data)
    m = video_media("m_1", str(src), w=1920, h=1080, fps=(30, 1), dur=12 * S)
    m.fingerprint = fingerprint(str(src), 12 * S)
    (new / "day1" / "rec.mov").write_bytes(data)
    (new / "renamed.mov").write_bytes(data)
    (new / "upper").mkdir()
    (new / "upper" / "REC.MOV").write_bytes(data)
    (new / "clip.mov").write_bytes(data)                                 # beside, not under, day1/
    (new / "day1" / "other.mov").write_bytes(data[:-1] + bytes([data[-1] ^ 0xFF]))   # same size, other bytes
    src.unlink()
    return m, old, new


def test_relink_scoring(moved):
    m, _old, new = moved
    no_probe = lambda path: pytest.fail("an exact match must not need a probe")   # noqa: E731
    exact = mi.score_candidate(m, str(new / "day1" / "rec.mov"), no_probe)
    assert (exact.kind, exact.accepted, exact.reason) == (mi.EXACT, True, "")
    assert mi.score_candidate(m, str(new / "upper" / "REC.MOV"), no_probe).kind == mi.EXACT   # name case
    # renamed: not exact, but the same length and size -> confirm
    same = mi.score_candidate(m, str(new / "renamed.mov"), probe_of(12 * S + 20_000, 1920, 1080))
    assert same.kind == mi.SAME_LENGTH and same.accepted and "same length" in same.reason
    # same name and size but other bytes falls through to the length check
    other = new / "day1" / "other.mov"
    m2 = T.Media.from_dict({**m.to_dict(), "path": str(moved[1] / "day1" / "other.mov")})
    assert mi.score_candidate(m2, str(other), probe_of(12 * S, 1920, 1080)).kind == mi.SAME_LENGTH
    # refused, with the reason
    longer = mi.score_candidate(m, str(new / "renamed.mov"), probe_of(13 * S, 1920, 1080))
    assert longer.kind == mi.REFUSED and not longer.accepted and "duration 00:13.00 ≠ 00:12.00" in longer.reason
    frame_off = mi.score_candidate(m, str(new / "renamed.mov"), probe_of(12 * S + 40_000, 1920, 1080))
    assert frame_off.kind == mi.REFUSED                                 # more than one frame at 30 fps
    size = mi.score_candidate(m, str(new / "renamed.mov"), probe_of(12 * S, 1280, 720))
    assert size.kind == mi.REFUSED and "1280×720 ≠ 1920×1080" in size.reason
    audio = mi.score_candidate(m, str(new / "renamed.mov"), probe_of(12 * S, 0, 0, video=False))
    assert audio.kind == mi.REFUSED and "not a video" in audio.reason
    assert mi.score_candidate(m, str(new / "renamed.mov"), lambda p: None).kind == mi.REFUSED
    gone = mi.score_candidate(m, str(new / "nope.mov"), no_probe)
    assert gone.kind == mi.REFUSED and "not found" in gone.reason


def test_batch_relink_finds_the_others_under_the_new_folder(moved, tmp_path):
    m, old, new = moved
    p = T.new_project("batch")
    p.media.append(m)
    for i, rel in enumerate(("day1/other.mov", "day1/sub/gone.mov", "clip.mov"), 2):
        p.media.append(video_media(f"m_{i}", str(old / rel)))
    assert mi.missing_media(p) == ["m_1", "m_2", "m_3", "m_4"]
    found = mi.batch_candidates(p, "m_1", str(new / "day1" / "rec.mov"))
    assert found == {"m_2": str(new / "day1" / "other.mov")}          # gone.mov is not there; outside is skipped
    assert mi.batch_candidates(p, "m_1", str(new / "day1" / "rec.mov"), missing=["m_3"]) == {}


def test_relink_is_an_undoable_edit_that_keeps_derived_files(moved):
    m, _old, new = moved
    m.derived = {"source_sha": m.fingerprint.head_tail_sha256, "proxy": "cache/m_1_proxy720.mp4"}
    m.status = "missing"
    p = T.new_project("relink")
    p.media.append(m)
    stack = UndoStack(p)
    target = str(new / "day1" / "rec.mov")
    stack.do(mi.relink, "m_1", target, fingerprint(target, 12 * S), label="Relink")
    cur = stack.current.media_by_id("m_1")
    assert cur.path == os.path.abspath(target) and cur.status == "ok"
    assert cur.derived["proxy"] == "cache/m_1_proxy720.mp4"            # same bytes: re-used
    assert cur.fingerprint.head_tail_sha256 == m.fingerprint.head_tail_sha256
    stack.undo()
    assert stack.current.media_by_id("m_1").status == "missing"
    other = str(new / "day1" / "other.mov")                              # other bytes: rebuilt later
    stack.do(mi.relink, "m_1", other, fingerprint(other, 12 * S), label="Relink")
    assert stack.current.media_by_id("m_1").fingerprint.head_tail_sha256 != m.fingerprint.head_tail_sha256
