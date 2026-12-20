"""Voice preview playback (src/ui_qt/player/sound.py): libmpv audio only, QtMultimedia fallback."""
import builtins
import os

import pytest

pytest.importorskip("PySide6")

from src.ui_qt.player import sound  # noqa: E402
from src.ui_qt.player.sound import SoundPlayer, SoundUnavailable  # noqa: E402


class FakeMpv:
    def __init__(self):
        self.commands = []
        self.idle_active = True
        self.pause = True
        self.terminated = False

    def command(self, *args):
        self.commands.append(args)
        if args[0] == "stop":
            self.idle_active = True

    def terminate(self):
        self.terminated = True


def test_plays_through_libmpv_and_ends_when_mpv_goes_idle(qapp, tmp_path):
    fake = FakeMpv()
    p = SoundPlayer(mpv_factory=lambda: fake, poll_ms=10)
    ended = []
    p.finished.connect(lambda: ended.append(1))
    p.play(str(tmp_path / "a.wav"))
    assert p.backend == "libmpv" and p.playing and fake.pause is False
    assert fake.commands == [("loadfile", os.path.abspath(str(tmp_path / "a.wav")), "replace")]
    p._check_ended()                     # loadfile is async: still idle before the file starts
    assert p.playing and not ended
    fake.idle_active = False
    p._check_ended()
    fake.idle_active = True
    p._check_ended()
    assert not p.playing and ended == [1]
    p.shutdown()
    assert fake.terminated


def test_a_file_that_never_starts_ends_after_the_timeout(qapp, tmp_path):
    fake = FakeMpv()
    p = SoundPlayer(mpv_factory=lambda: fake, poll_ms=1000)
    ended = []
    p.finished.connect(lambda: ended.append(1))
    p.play(str(tmp_path / "broken.wav"))
    for _ in range(sound.START_TIMEOUT_MS // 1000 - 1):
        p._check_ended()
    assert p.playing
    p._check_ended()
    assert ended == [1]


def test_stop_ends_once(qapp, tmp_path):
    fake = FakeMpv()
    p = SoundPlayer(mpv_factory=lambda: fake)
    ended = []
    p.finished.connect(lambda: ended.append(1))
    p.play(str(tmp_path / "a.wav"))
    p.stop()
    p.stop()
    assert ended == [1] and ("stop",) in fake.commands


def test_without_libmpv_or_qtmultimedia_it_says_so(qapp, tmp_path, monkeypatch):
    real_import = builtins.__import__

    def no_multimedia(name, *args, **kwargs):
        if name.startswith("PySide6.QtMultimedia"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    def no_mpv():
        raise OSError("libmpv missing")
    monkeypatch.setattr(builtins, "__import__", no_multimedia)
    p = SoundPlayer(mpv_factory=no_mpv)
    with pytest.raises(SoundUnavailable, match="libmpv missing"):
        p.play(str(tmp_path / "a.wav"))


def test_real_libmpv_plays_a_wav_to_the_end(qapp, qtbot, tmp_path):
    from src.utils.libmpv import find_libmpv
    if find_libmpv() is None:
        pytest.skip("libmpv not built")
    from tests.media import SPECS, build_argv, ffmpeg_binary
    import subprocess
    spec = next(s for s in SPECS.values() if s.kind == "audio")
    wav = tmp_path / "tone.wav"
    subprocess.run(build_argv(spec, wav, ffmpeg_binary()), check=True, capture_output=True)

    def null_audio():
        player = sound._mpv_backend()
        player["ao"] = "null"            # no sound card on CI, nothing heard locally
        return player
    p = SoundPlayer(mpv_factory=null_audio, poll_ms=20)
    try:
        with qtbot.waitSignal(p.finished, timeout=int(spec.duration_s * 1000) + 5000):
            p.play(str(wav))
        assert p.backend == "libmpv" and not p.playing and p._started    # played, not timed out
    finally:
        p.shutdown()
