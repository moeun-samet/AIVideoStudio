"""P5-1: the export compiler (T-C1..T-C5 plus one real FFmpeg run).

T-C1 untouched source -> single-source export with stream copy; T-C2 cuts; T-C3 gaps;
T-C4 9:16 and 16:9 + 720p on a cut timeline; T-C5 no original audio. The argv goldens live in
tests/golden/compile_*.json (UPDATE_GOLDEN=1 rewrites them).
"""
import json
import subprocess
from pathlib import Path

import pytest

from src.core import timeline as T
from src.services import export_jobs as ej
from src.services import timeline_compiler as tc
from tests.conftest import check_golden
from tests.media import ffmpeg_binary, probe
from tests.test_export_jobs import failing_runner, write_narration

S = 1_000_000
ROOT = Path(__file__).resolve().parents[1]


def project(*clips, audio=True, size=(1280, 720), duration_s=12.0, path="talk.mp4"):
    """clips: (src_in_s, src_out_s, start_s) on one media."""
    p = T.new_project("compile")
    p.media.append(T.Media(id="m_1", path=path, duration_us=int(duration_s * S),
                           video=T.VideoInfo(w=size[0], h=size[1], fps=(30, 1)),
                           audio=T.AudioInfo(present=audio, sample_rate=48000, channels=2)))
    for i, (a, b, st) in enumerate(clips, 1):
        p.timeline.video.clips.append(T.VideoClip(f"c_{i}", "m_1", int(a * S), int(b * S), int(st * S)))
    return p


def settings(tmp_path, ct=None, **kw):
    for f in ("narr.wav", "subs.ass"):
        (tmp_path / f).write_bytes(b"")
    base = dict(video_path="talk.mp4", narration_path=str(tmp_path / "narr.wav"),
                output_path=str(tmp_path / "out.mp4"), ass_path=str(tmp_path / "subs.ass"),
                fonts_dir=str(ROOT / "assets/fonts"), ffmpeg="ffmpeg", hw_accel="cpu", timeline=ct)
    base.update(kw)
    return ej.NarrationExportSettings(**base)


def argvs(s):
    calls = []
    job = ej.NarrationExportJob(s, runner=failing_runner(calls), probe=lambda p: {"has_audio": True, "duration": 12.0},
                                detect_encoder=lambda: {"codec": "h264_videotoolbox", "label": "HW",
                                                        "extra_args": ["-b:v", "8M"], "is_hw": True})
    with pytest.raises(Exception):
        job.run()
    return calls


def golden(name, calls, tmp_path):
    from tests.test_export_jobs import normalise
    check_golden(f"compile_{name}.json", json.dumps(normalise(calls, tmp_path), ensure_ascii=False, indent=1) + "\n")


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    """Sources are checked before FFmpeg runs: a placeholder talk.mp4 in the working folder."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "talk.mp4").write_bytes(b"")


# ---------------------------------------------------------------- compile_timeline
def test_split_without_change_is_one_piece_and_stays_a_copy(tmp_path):
    ct = tc.compile_timeline(project((0, 5, 0), (5, 12, 5)))
    assert ct.identity and len(ct.pieces) == 1 and ct.length_us == 12 * S
    s = settings(tmp_path, ct, ass_path=None)
    calls = argvs(s)
    assert calls[0][calls[0].index("-c:v") + 1] == "copy"
    assert calls[0][:4] == ["ffmpeg", "-y", "-i", "talk.mp4"]


def test_pieces_follow_the_track_with_gaps_and_ranges():
    p = project((0, 2, 1), (6, 8, 3))           # gap 0-1, cut between, clips back to back
    ct = tc.compile_timeline(p)
    assert [(pc.start_us // S, pc.end_us // S, pc.path is None, pc.src_in_us // S) for pc in ct.pieces] == [
        (0, 1, True, 0), (1, 3, False, 0), (3, 5, False, 6)]
    assert not ct.identity and ct.length_us == 5 * S and ct.size == (1280, 720)
    part = tc.compile_timeline(p, range_us=(int(1.5 * S), 4 * S))
    assert [(pc.start_us, pc.end_us, pc.src_in_us) for pc in part.pieces] == [
        (0, int(1.5 * S), int(0.5 * S)), (int(1.5 * S), int(2.5 * S), 6 * S)]
    assert part.length_us == int(2.5 * S)
    with pytest.raises(T.TimelineError):
        tc.compile_timeline(p, range_us=(4 * S, 4 * S))
    with pytest.raises(T.TimelineError):
        tc.compile_timeline(T.new_project("empty"))


def test_rotated_media_and_other_sizes_are_scaled_to_the_first():
    p = project((0, 2, 0))
    p.media.append(T.Media(id="m_2", path="/videos/phone.mp4", duration_us=5 * S,
                           video=T.VideoInfo(w=1920, h=1080, fps=(60, 1), rotation=90)))
    p.timeline.video.clips.append(T.VideoClip("c_9", "m_2", 0, 1 * S, 2 * S))
    ct = tc.compile_timeline(p)
    assert ct.pieces[1].size == (1080, 1920)
    parts = tc.concat_filters(ct, with_audio=True)
    assert "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720" in parts[2]
    assert "fps=30/1" in parts[2]
    assert parts[3].startswith("anullsrc=")           # phone clip has no audio: silence
    assert parts[-1] == "[v0][a0][v1][a1]concat=n=2:v=1:a=1[vcat][acat]"


# ---------------------------------------------------------------- argv goldens (T-C1..T-C5)
def test_tc1_untouched_source_matches_the_single_source_export(tmp_path):
    ct = tc.compile_timeline(project((0, 12, 0)))
    s = settings(tmp_path, ct)
    plain = argvs(settings(tmp_path, None))
    assert argvs(s) == plain                           # same graph as before the compiler
    golden("identity", plain, tmp_path)


def test_tc2_cuts(tmp_path):
    calls = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2), (10, 12, 4)))))
    a = calls[0]
    assert a.count("-ss") == 3 and a[a.index("-filter_complex") - 2:a.index("-filter_complex")] == ["-i", str(tmp_path / "narr.wav")]
    graph = a[a.index("-filter_complex") + 1]
    assert "concat=n=3:v=1:a=1[vcat][acat]" in graph and "[3:a]highpass" in graph
    assert "[bg_vol][narr_sc]sidechaincompress" in graph and "[acat]volume=0.15" in graph
    golden("cuts", calls, tmp_path)


def test_tc3_gaps(tmp_path):
    calls = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 1), (4, 6, 5)))))
    graph = calls[0][calls[0].index("-filter_complex") + 1]
    assert "color=c=black:s=1280x720:r=30/1:d=1.000000" in graph
    assert graph.count("anullsrc") == 2                # gap at 0-1 and gap at 3-5
    golden("gaps", calls, tmp_path)


@pytest.mark.parametrize("name,kw", [("9x16", {"aspect": "9:16"}),
                                     ("16x9_720p", {"aspect": "16:9", "quality": "720p"}),
                                     ("720p", {"quality": "720p"})])
def test_tc4_canvas_and_quality_on_a_cut_timeline(tmp_path, name, kw):
    calls = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2))), **kw))
    graph = calls[0][calls[0].index("-filter_complex") + 1]
    if name == "9x16":
        assert "[vcat]split=2[vmain][vbg]" in graph
    elif name == "16x9_720p":                         # aspect wins, as in the single-source export
        assert "[vcat]scale=1920:1080" in graph and "1280:720" not in graph
    else:
        assert "[vcat]scale=1280:720" in graph
    golden(f"canvas_{name}", calls, tmp_path)


def test_tc5_no_original_audio(tmp_path):
    silent = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2), audio=False))))
    muted = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2))),
                           keep_original_audio=False))
    for calls in (silent, muted):
        graph = calls[0][calls[0].index("-filter_complex") + 1]
        assert "concat=n=2:v=1:a=0[vcat]" in graph and "[acat]" not in graph and "sidechain" not in graph
        assert "[2:a]highpass" in graph
        assert len(calls) == 1                         # CPU, nothing to retry without ducking
    golden("no_original_audio", silent, tmp_path)


def test_overlay_png_comes_after_the_narration(tmp_path):
    png = tmp_path / "ov.png"
    png.write_bytes(b"")
    a = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2))), overlay_png=str(png)))[0]
    assert a[a.index(str(png)) - 1] == "-i"
    assert "[vpre][3:v]overlay=0:0" in a[a.index("-filter_complex") + 1]


def test_missing_source_is_reported_before_ffmpeg(tmp_path):
    s = settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2), path="gone.mp4")))
    with pytest.raises(Exception, match="gone.mp4"):
        ej.NarrationExportJob(s, runner=lambda *a, **k: pytest.fail("ran")).run()


# ---------------------------------------------------------------- one real export
def _mean_luma(video, at_s, tmp_path):
    import numpy as np
    from PIL import Image
    out = tmp_path / f"f{at_s}.png"
    subprocess.run([ffmpeg_binary(), "-v", "error", "-y", "-ss", str(at_s), "-i", str(video), "-frames:v", "1",
                    str(out)], check=True, capture_output=True, timeout=60)
    return float(np.asarray(Image.open(out).convert("L"), dtype=float).mean())


@pytest.mark.media
def test_real_export_of_cuts_gaps_and_a_silent_clip(media, tmp_path):
    long_clip, silent = media.path("clip_long"), media.path("clip_no_audio")
    src, src2 = probe(long_clip), probe(silent)
    p = T.new_project("real")
    p.media.append(T.Media(id="m_1", path=str(long_clip), duration_us=int(src.duration_s * S),
                           video=T.VideoInfo(w=src.width, h=src.height, fps=(30, 1)),
                           audio=T.AudioInfo(present=True, sample_rate=48000, channels=2)))
    p.media.append(T.Media(id="m_2", path=str(silent), duration_us=int(src2.duration_s * S),
                           video=T.VideoInfo(w=src2.width, h=src2.height, fps=(30, 1))))
    for c in (T.VideoClip("c_1", "m_1", 0, 2 * S, 0), T.VideoClip("c_2", "m_1", 6 * S, 8 * S, 3 * S),
              T.VideoClip("c_3", "m_2", 0, 1 * S, 5 * S)):
        p.timeline.video.clips.append(c)
    ct = tc.compile_timeline(p)                         # 0-2 clip, 2-3 gap, 3-5 cut, 5-6 silent clip
    narr = tmp_path / "narr.wav"
    write_narration(narr, seconds=6.0)
    s = ej.NarrationExportSettings(str(long_clip), str(narr), str(tmp_path / "out.mp4"), quality="720p",
                                   hw_accel="cpu", ffmpeg=ffmpeg_binary(), timeline=ct)
    job = ej.NarrationExportJob(s)
    out = job.run()
    info = probe(out)
    assert (info.width, info.height) == (1280, 720) and info.has_audio
    assert abs(info.duration_s - 6.0) < 0.2, info.duration_s
    assert len(job.attempts) == 1
    assert _mean_luma(out, 2.5, tmp_path) < 8           # the gap is black
    assert _mean_luma(out, 1.0, tmp_path) > 30          # test pattern


# ---------------------------------------------------------------- T-C6 and the queue (P5-2)
def test_tc6_hw_failure_falls_back_to_cpu_and_keeps_ducking(tmp_path):
    calls = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2))), hw_accel="auto"))
    codecs = [a[a.index("-c:v") + 1] for a in calls]
    ducked = ["sidechaincompress" in a[a.index("-filter_complex") + 1] for a in calls]
    assert list(zip(codecs, ducked)) == [("h264_videotoolbox", True), ("libx264", True),
                                         ("h264_videotoolbox", False), ("libx264", False)]


def test_successful_attempt_names_its_encoder(tmp_path):
    seen = []

    def second_ok(argv, duration, percent_cb=None, cancel_check=None):
        seen.append(argv)
        return (0, "") if len(seen) == 2 else (1, "hw failed")
    s = settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2))), hw_accel="auto")
    job = ej.NarrationExportJob(s, runner=second_ok, detect_encoder=lambda: {
        "codec": "h264_videotoolbox", "label": "Apple VideoToolbox GPU", "extra_args": [], "is_hw": True})
    job.run()
    assert job.encoder_label == "CPU (libx264)"
    copy_job = ej.NarrationExportJob(settings(tmp_path, tc.compile_timeline(project((0, 12, 0))), ass_path=None),
                                     runner=lambda *a, **k: (0, ""), probe=lambda p: {"has_audio": True, "duration": 12})
    copy_job.run()
    assert copy_job.encoder_label == "Stream copy"


def test_export_queue_runs_jobs_one_at_a_time_in_order():
    import threading
    import time
    q = ej.ExportQueue()
    order, running = [], []
    gate = threading.Event()

    def job(n):
        def run():
            running.append(n)
            assert len(running) == 1                     # never two at once
            if n == 0:
                gate.wait(2)
            order.append(n)
            running.remove(n)
            return n
        return run
    futs = [q.submit(job(n)) for n in range(3)]
    assert q.pending == 3
    assert futs[2].cancel()                               # still waiting: can be cancelled
    gate.set()
    assert [futs[0].result(2), futs[1].result(2)] == [0, 1] and order == [0, 1]
    for _ in range(50):
        if q.pending == 0:
            break
        time.sleep(0.01)
    assert q.pending == 0
    q.shutdown()


def test_set_export_options_is_one_edit():
    p = project((0, 2, 0))
    q = T.set_export_options(p, aspect="9:16", quality="720p", burn_subs=0, srt=1)
    assert q.export["quality"] == "720p" and q.export["burn_subs"] is False and q.export["srt"] is True
    assert T.aspect_of(q) == "9:16" and T.aspect_of(p) == "original"
    with pytest.raises(T.TimelineError):
        T.set_export_options(p, quality="4k")
    with pytest.raises(T.TimelineError):
        T.set_export_options(p, codec="hevc")


# ---------------------------------------------------------------- T-C7 In/Out range and quick preview (P5-3)
def test_tc7_range_reads_the_narration_from_the_range_start(tmp_path):
    ct = tc.compile_timeline(project((0, 2, 0), (6, 8, 2)), range_us=(1 * S, 3 * S))
    assert ct.offset_us == S and ct.length_us == 2 * S and not ct.identity
    a = argvs(settings(tmp_path, ct))[0]
    narr = a.index(str(tmp_path / "narr.wav"))
    assert a[narr - 3:narr] == ["-ss", "1.000000", "-i"]
    assert a[a.index("-t", narr):a.index("-t", narr) + 2] == ["-t", "2.000000"]   # output length
    golden("range", [a], tmp_path)


def test_tc7_quick_preview_is_half_size_ultrafast_on_the_cpu(tmp_path):
    for kw, scale in (({}, ej.PREVIEW_SCALE), ({"aspect": "16:9"}, "scale=iw/2:ih/2")):
        calls = argvs(settings(tmp_path, tc.compile_timeline(project((0, 2, 0), (6, 8, 2))),
                               quality="540p", hw_accel="auto", **kw))
        a = calls[0]
        assert a[a.index("-c:v"):a.index("-c:v") + 6] == ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]
        assert scale in a[a.index("-filter_complex") + 1]
        assert all("h264_videotoolbox" not in x for x in calls)   # never the HW encoder
    golden("preview_16x9", calls, tmp_path)


def test_shift_to_range_moves_and_clips_subtitles():
    from src.services import subtitle_renderer as sr
    p = project((0, 12, 0))
    for i, (a, b) in enumerate(((0, 1), (2, 4), (5, 9), (10, 11)), 1):
        p.segments.append(T.Segment(id=f"s_{i}", text=f"line {i}"))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=f"s_{i}", start_us=a * S, end_us=b * S))
    sr.shift_to_range(p, 3 * S, 8 * S)
    assert [(c.id, c.start_us // S, c.end_us // S) for c in p.timeline.sub.clips] == [("t_2", 0, 1), ("t_3", 2, 5)]


@pytest.mark.media
def test_real_quick_preview_of_an_in_out_range(media, tmp_path):
    long_clip = media.path("clip_long")
    src = probe(long_clip)
    p = project((0, 2, 0), (6, 8, 2), size=(src.width, src.height), duration_s=src.duration_s, path=str(long_clip))
    ct = tc.compile_timeline(p, range_us=(1 * S, 4 * S))           # 1 s of clip A, 2 s of clip B
    narr = tmp_path / "narr.wav"
    write_narration(narr, seconds=4.0)
    s = ej.NarrationExportSettings(str(long_clip), str(narr), str(tmp_path / "preview.mp4"), quality="540p",
                                   aspect="16:9", ffmpeg=ffmpeg_binary(), timeline=ct)
    job = ej.NarrationExportJob(s)
    info = probe(job.run())
    assert (info.width, info.height) == (960, 540) and info.has_audio
    assert abs(info.duration_s - 3.0) < 0.1, info.duration_s
    assert job.encoder_label == ej.PREVIEW_LABEL
