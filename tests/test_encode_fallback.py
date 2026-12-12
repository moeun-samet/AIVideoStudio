"""Phase 0a-6: when the hardware encoder fails, the CPU retry keeps sidechain ducking
(bug F11: the CPU retry was always built without it, so ducking was silently lost)."""
import pytest

from src.services import video_processor as vp

HW = {"codec": "h264_videotoolbox", "label": "GPU", "extra_args": ["-b:v", "8M"], "is_hw": True}
CPU = {"codec": "libx264", "label": "CPU", "extra_args": ["-preset", "veryfast"], "is_hw": False}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Call merge_narration with a fake ffmpeg. `fails(argv)` decides which runs fail."""
    video = tmp_path / "in.mp4"
    narration = tmp_path / "narr.wav"
    video.write_bytes(b"x")
    narration.write_bytes(b"x")
    monkeypatch.setattr(vp, "probe_video", lambda p: {"has_audio": True, "duration": 10.0})
    real_get = vp.config_manager.get
    monkeypatch.setattr(vp.config_manager, "get", lambda k, d=None: "auto" if k == "hw_accel" else real_get(k, d))

    def _run(fails, encoder=HW, keep_original_audio=True, quality="1080p"):
        monkeypatch.setattr(vp, "detect_hardware_encoder", lambda: encoder)
        calls = []

        def fake_ffmpeg(self, cmd, duration, percent_cb=None, cancel_check=None):
            calls.append(cmd)
            return (1, "boom") if fails(cmd) else (0, "")

        monkeypatch.setattr(vp.VideoAudioProcessor, "_run_ffmpeg_with_progress", fake_ffmpeg)
        proc = vp.VideoAudioProcessor()
        try:
            proc.merge_narration(str(video), str(narration), str(tmp_path / "out.mp4"),
                                 keep_original_audio=keep_original_audio, video_quality=quality)
            ok = True
        except vp.VideoProcessingError:
            ok = False
        return ok, calls

    return _run


def _codec(cmd):
    return cmd[cmd.index("-c:v") + 1]


def _ducked(cmd):
    return "sidechaincompress" in cmd[cmd.index("-filter_complex") + 1]


def test_cpu_retry_after_hw_failure_keeps_ducking(run):
    ok, calls = run(fails=lambda cmd: _codec(cmd) == HW["codec"])
    assert ok
    first_cpu = next(c for c in calls if _codec(c) == "libx264")
    assert _ducked(first_cpu)
    assert _ducked(calls[-1])


def _steps(calls):
    return [("cpu" if _codec(c) == "libx264" else _codec(c), _ducked(c)) for c in calls]


def test_full_order_when_everything_fails(run):
    ok, calls = run(fails=lambda cmd: True)
    assert not ok
    assert _steps(calls) == [(HW["codec"], True), ("cpu", True), (HW["codec"], False), ("cpu", False)]


def test_filter_problem_falls_back_to_hw_without_ducking(run):
    # the ducking filter fails on every encoder: the export still uses the GPU, as before 0a-6
    ok, calls = run(fails=_ducked)
    assert ok
    assert _steps(calls) == [(HW["codec"], True), ("cpu", True), (HW["codec"], False)]


def test_cpu_encoder_retries_only_without_ducking(run):
    ok, calls = run(fails=lambda cmd: True, encoder=CPU)
    assert _steps(calls) == [("cpu", True), ("cpu", False)]


def test_no_original_audio_means_no_ducking_retry(run):
    ok, calls = run(fails=lambda cmd: True, keep_original_audio=False)
    assert [_codec(c) for c in calls] == [HW["codec"], "libx264"]
    assert not any(_ducked(c) for c in calls)


def test_stream_copy_keeps_its_single_codec(run):
    ok, calls = run(fails=lambda cmd: True, quality="original")
    assert [(_codec(c), _ducked(c)) for c in calls] == [("copy", True), ("copy", False)]


def test_first_success_stops(run):
    ok, calls = run(fails=lambda cmd: False)
    assert ok and len(calls) == 1 and _ducked(calls[0])


@pytest.mark.parametrize("has_bg, is_hw, expected", [
    (True, True, [(False, True), (True, True), (False, False), (True, False)]),
    (True, False, [(False, True), (False, False)]),
    (False, True, [(False, True), (True, True)]),
    (False, False, [(False, True)]),
])
def test_encode_attempts(has_bg, is_hw, expected):
    assert vp.encode_attempts(has_bg, is_hw) == expected
