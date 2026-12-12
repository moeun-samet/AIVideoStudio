"""Narration export job and FFmpeg runner (P0-11, T-C1): argv identical to the v1 export,
no widget access, a real run on a 3 s fixture, and a process-tree kill on cancel."""
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from src.core.atomic import pid_alive
from src.services import export_jobs as ej
from src.services import ffmpeg_runner as fr
from src.services import video_processor as vp
from tests.media import ffmpeg_binary, probe

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = json.loads((ROOT / "tests/fixtures/export_argv_v1.json").read_text(encoding="utf-8"))
HW = {"codec": "h264_videotoolbox", "label": "GPU", "extra_args": ["-b:v", "8M", "-allow_sw", "1"], "is_hw": True}
# The cases the golden was captured with, from merge_narration before the move.
CASES = {
    "copy_with_bg": ({}, True, False),
    "copy_no_original_audio": ({"keep_original_audio": False}, True, False),
    "source_without_audio": ({}, False, False),
    "vertical_9x16_ass": ({"aspect": "9:16", "ass": True}, True, False),
    "youtube_16x9_720p": ({"aspect": "16:9", "quality": "720p"}, True, False),
    "quality_1080p_boost": ({"quality": "1080p", "narration_volume": 1.25, "bg_volume": 0.3}, True, False),
    "quality_720p_cpu": ({"quality": "720p"}, True, True),
    "quiet_bg_dropped": ({"bg_volume": 0.005}, True, False),
}


def normalise(argvs, tmp):
    fonts = str((ROOT / "assets/fonts").resolve()).replace("\\", "/").replace(":", "\\:")
    real = os.path.realpath(tmp)
    swaps = [(fonts, "<FONTS>"), (real.replace("\\", "/").replace(":", "\\:"), "<TMP>"), (real, "<TMP>"), (str(tmp), "<TMP>")]

    def one(a):
        for old, new in swaps:
            a = a.replace(old, new)
        return a.replace("\\", "/")
    return [[one(x) for x in argv] for argv in argvs]


@pytest.fixture
def inputs(tmp_path):
    for f in ("video.mp4", "narr.wav", "subs.ass"):
        (tmp_path / f).write_bytes(b"")
    return tmp_path


def failing_runner(calls):
    def run(argv, duration, percent_cb=None, cancel_check=None):
        calls.append(argv)
        return 1, "boom"
    return run


@pytest.mark.parametrize("case", sorted(CASES))
def test_job_argv_matches_the_v1_export(case, inputs):
    kw, has_audio, cpu = CASES[case]
    kw = dict(kw)
    ass = str(inputs / "subs.ass") if kw.pop("ass", False) else None
    s = ej.NarrationExportSettings(str(inputs / "video.mp4"), str(inputs / "narr.wav"),
                                   str(inputs / "out" / "final.mp4"), ass_path=ass,
                                   hw_accel="cpu" if cpu else "auto", fonts_dir=str(ROOT / "assets/fonts"),
                                   ffmpeg="<FFMPEG>", **kw)
    calls = []
    job = ej.NarrationExportJob(s, probe=lambda p: {"has_audio": has_audio, "duration": 3.0},
                                detect_encoder=lambda: dict(HW), runner=failing_runner(calls))
    with pytest.raises(vp.VideoProcessingError):
        job.run()
    assert normalise(calls, inputs) == GOLDEN[case]


def test_ctk_wrapper_uses_the_job(inputs, monkeypatch):
    monkeypatch.setattr(vp, "probe_video", lambda p: {"has_audio": True, "duration": 3.0})
    monkeypatch.setattr(vp, "detect_hardware_encoder", lambda: dict(HW))
    monkeypatch.setattr(vp.config_manager, "get", lambda k, d=None: "auto" if k == "hw_accel" else d)
    calls, notes, pcts = [], [], []
    proc = vp.VideoAudioProcessor()
    proc.ffmpeg_bin = "<FFMPEG>"

    def ok_second(cmd, duration, percent_cb=None, cancel_check=None):
        calls.append(cmd)
        percent_cb(0.5, "half")
        return (0, "") if len(calls) == 2 else (1, "boom")

    proc._run_ffmpeg_with_progress = ok_second
    out = proc.merge_narration(str(inputs / "video.mp4"), str(inputs / "narr.wav"), str(inputs / "out" / "final.mp4"),
                               subtitles_ass_path=str(inputs / "subs.ass"), aspect_ratio="9:16",
                               progress_cb=notes.append, percent_cb=lambda f, m: pcts.append(f))
    assert normalise(calls, inputs) == GOLDEN["vertical_9x16_ass"][:2]      # HW failed, CPU kept ducking
    assert out == str((inputs / "out" / "final.mp4").resolve()) and pcts == [0.5, 0.5]
    assert notes[0].startswith("វីដេអូដើម: រយៈពេល 3.0s") and notes[-1].startswith("ផ្គុំសំឡេង")
    assert "កំពុងប្តូរទៅ CPU libx264 Encoder..." in notes


def test_missing_inputs_and_no_ui_imports(tmp_path):
    s = ej.NarrationExportSettings(str(tmp_path / "nope.mp4"), str(tmp_path / "n.wav"), str(tmp_path / "o.mp4"))
    with pytest.raises(vp.VideoProcessingError):
        ej.NarrationExportJob(s, probe=lambda p: {}).run()
    code = ("import sys; import src.services.export_jobs, src.services.ffmpeg_runner; "
            "bad = [m for m in sys.modules if m.split('.')[0] in ('tkinter', 'customtkinter', 'PySide6')]; "
            "print(bad); sys.exit(1 if bad else 0)")
    res = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr


# ---------------------------------------------------------------- one real export
def write_narration(path, seconds=3.0, rate=48000):
    n = int(rate * seconds)
    x = (8000 * np.sin(2 * np.pi * 220 * np.arange(n) / rate)).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(x.tobytes())


@pytest.mark.media
def test_real_export_on_a_3s_fixture(media, tmp_path):
    from src.services.subtitle_renderer import legacy_ass
    narr = tmp_path / "narr.wav"
    write_narration(narr)
    ass = tmp_path / "subs.ass"
    legacy_ass([{"start": "00:00.20", "end": "00:02.50", "text": "សួស្ដី អ្នកទាំងអស់គ្នា"}], str(ass))
    s = ej.NarrationExportSettings(media.path("clip_16x9"), str(narr), str(tmp_path / "out.mp4"), ass_path=str(ass),
                                   quality="720p", hw_accel="cpu", fonts_dir=str(ROOT / "assets/fonts"),
                                   ffmpeg=ffmpeg_binary())
    fractions = []
    job = ej.NarrationExportJob(s, probe=lambda p: {"has_audio": True, "duration": 3.0},
                                percent=lambda f, m: fractions.append(f))
    out = job.run()
    info = probe(out)
    assert (info.width, info.height) == (1280, 720) and info.has_audio
    assert abs(info.duration_s - 3.0) < 0.2
    assert len(job.attempts) == 1 and "sidechaincompress" in job.attempts[0][job.attempts[0].index("-filter_complex") + 1]
    assert fractions and fractions == sorted(fractions) and fractions[-1] >= 0.9


# ---------------------------------------------------------------- runner
def test_cancel_kills_the_whole_tree_even_when_silent(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    script = ("import subprocess, sys, time\n"
              "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
              f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
              "time.sleep(120)\n")
    started = time.monotonic()

    def cancelled():
        return pid_file.exists() and pid_file.read_text().strip() != ""

    with pytest.raises(fr.FfmpegCancelled) as err:
        fr.run([sys.executable, "-c", script], with_progress=False, cancelled=cancelled, poll_s=0.05)
    assert isinstance(err.value, InterruptedError) and str(err.value) == fr.CANCEL_MESSAGE
    grandchild = int(pid_file.read_text())
    for _ in range(100):
        if not pid_alive(grandchild):
            break
        time.sleep(0.05)
    assert not pid_alive(grandchild)
    assert time.monotonic() - started < 30


def test_failure_returns_the_stderr_tail():
    res = fr.run([sys.executable, "-c", "import sys\nfor i in range(200): print('line', i, file=sys.stderr)\nsys.exit(3)"],
                 with_progress=False)
    assert res.returncode == 3
    lines = res.stderr_tail.splitlines()
    assert len(lines) == fr.STDERR_TAIL_LINES and lines[-1] == "line 199"


def test_progress_parsing_and_v1_percent_messages(monkeypatch):
    assert fr.parse_progress_us("out_time_us=1500000") == 1_500_000
    assert fr.parse_progress_us("out_time_ms=2000000\n") == 2_000_000      # FFmpeg writes µs here too
    assert fr.parse_progress_us("out_time=00:00:01.5") is None and fr.parse_progress_us("out_time_us=N/A") is None

    def fake_run(argv, duration, on_progress, cancelled):
        for k in range(0, 101):
            on_progress(k / 100)
        return fr.RunResult(0, "")

    monkeypatch.setattr(fr, "run", fake_run)
    msgs = []
    assert ej.default_runner(["ffmpeg"], 3.0, percent_cb=lambda f, m: msgs.append(m)) == (0, "")
    expected, last = [], -1                          # v1's loop in _run_ffmpeg_with_progress
    for k in range(0, 101):
        pct = int(k / 100 * 100)
        if pct >= last + 5 or pct >= 99:
            last = pct
            expected.append(f"FFmpeg កំពុងផ្គុំវីដេអូ {pct}%...")
    assert msgs == expected and msgs[-2:] == ["FFmpeg កំពុងផ្គុំវីដេអូ 99%...", "FFmpeg កំពុងផ្គុំវីដេអូ 100%..."]
