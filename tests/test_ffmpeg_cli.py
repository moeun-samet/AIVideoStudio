"""P1-1c: our own FFmpeg program.

- The app finds it: AIVS_FFMPEG first, then tools/ffmpeg in a frozen build, before the
  imageio-ffmpeg binary.
- The build gate (check_native --cli) on recorded -version/-encoders/-filters output.
- The Khmer ASS render check, with whatever FFmpeg the tests use.
- With a local build (skipped without one): the full gate passes.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

from src.utils import ffmpeg_utils as fu
from src.utils.khmer_render_check import khmer_subtitle_check

ROOT = Path(__file__).resolve().parent.parent
THIRDPARTY = ROOT / "packaging" / "thirdparty"
spec = importlib.util.spec_from_file_location("check_native", THIRDPARTY / "check_native.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

OWN_BUILD = ROOT / "build" / ("thirdparty-windows/out/tools/ffmpeg.exe" if sys.platform == "win32"
                              else "thirdparty-macos/out/tools/ffmpeg")


@pytest.fixture
def no_cache(monkeypatch):
    monkeypatch.setattr(fu, "_FFMPEG_BIN_CACHE", None)
    monkeypatch.delenv(fu.FFMPEG_ENV, raising=False)


def test_env_override_comes_first(no_cache, monkeypatch, tmp_path):
    exe = tmp_path / "ffmpeg"
    monkeypatch.setenv(fu.FFMPEG_ENV, str(exe))
    assert fu.get_ffmpeg_binary() != str(exe)            # missing: ignored
    exe.write_bytes(b"\0")
    fu._FFMPEG_BIN_CACHE = None
    assert fu.get_ffmpeg_binary() == str(exe)


def test_frozen_build_prefers_its_tools_ffmpeg(no_cache, monkeypatch, tmp_path):
    from src.core import paths
    frameworks = tmp_path / "App.app" / "Contents" / "Frameworks"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths, "BUNDLE_DIR", frameworks)
    monkeypatch.setattr(fu, "_bundled_imageio_ffmpeg", lambda: "/imageio/ffmpeg")
    assert fu.bundled_ffmpeg_cli() is None
    (frameworks / "tools").mkdir(parents=True)
    own = frameworks / "tools" / fu.CLI_NAME
    own.write_bytes(b"\0")
    assert fu.get_ffmpeg_binary() == str(own)
    # BUNDLE_DIR may be Contents/Resources in a .app: Frameworks is looked at too
    monkeypatch.setattr(paths, "BUNDLE_DIR", tmp_path / "App.app" / "Contents" / "Resources")
    assert fu.bundled_ffmpeg_cli() == str(own)


VERSION = """ffmpeg version n9.1 Copyright (c) 2000-2026 the FFmpeg developers
built with Apple clang version 17.0.0
configuration: --enable-gpl --enable-libx264 --enable-libass --enable-videotoolbox
libavutil      60. 26.100 / 60. 26.100
"""
ENCODERS = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V....D h264_videotoolbox    VideoToolbox H.264 Encoder (codec h264)
 A....D aac                  AAC (Advanced Audio Coding)
 A....D pcm_s16le            PCM signed 16-bit little-endian
"""
FILTERS = "Filters:\n  T.. = Timeline support\n" + "".join(
    f" ... {name:<20} V->V       x\n" for name in check.CLI_FILTERS)


def test_gate_accepts_a_complete_gpl_build():
    assert check.cli_problems(VERSION, ENCODERS, FILTERS, "n9.1", "darwin") == []


def test_gate_rejects_wrong_version_nonfree_and_missing_parts():
    assert check.cli_problems(VERSION.replace("n9.1", "9.0"), ENCODERS, FILTERS, "n9.1", "darwin") == [
        "ffmpeg version is '9.0', pinned n9.1"]
    nonfree = VERSION.replace("--enable-gpl", "--enable-gpl --enable-nonfree")
    assert check.cli_problems(nonfree, ENCODERS, FILTERS, "n9.1", "darwin") == [
        "ffmpeg configured with --enable-nonfree: may not be distributed"]
    lgpl = VERSION.replace("--enable-gpl --enable-libx264 ", "")
    assert check.cli_problems(lgpl, ENCODERS, FILTERS, "n9.1", "darwin") == [
        "ffmpeg not configured with --enable-gpl", "ffmpeg not configured with --enable-libx264"]
    no_vt = ENCODERS.replace("h264_videotoolbox", "h264_other")
    assert check.cli_problems(VERSION, no_vt, FILTERS, "n9.1", "darwin") == ["encoder h264_videotoolbox missing"]
    assert check.cli_problems(VERSION, ENCODERS, FILTERS, "n9.1", "win32") == [
        "encoder h264_nvenc missing", "encoder h264_qsv missing", "encoder h264_amf missing"]
    no_ass = FILTERS.replace(" ass ", " xyz ")
    assert check.cli_problems(VERSION, ENCODERS, no_ass, "n9.1", "darwin") == ["filter ass missing"]


@pytest.mark.media
def test_khmer_line_is_rendered(tmp_path):
    from tests.media import ffmpeg_binary
    got = khmer_subtitle_check(ffmpeg_binary(), ROOT / "assets" / "fonts")
    assert got["error"] == "" and got["lit"] > 200
    assert khmer_subtitle_check(ffmpeg_binary(), tmp_path)["error"].startswith("font missing")


@pytest.mark.skipif(not OWN_BUILD.is_file(), reason="our FFmpeg program is not built (packaging/thirdparty)")
def test_our_build_passes_the_gate():
    report = {}
    assert check.check_cli(str(OWN_BUILD), report) == [], report
    assert report["cli_version"].startswith("ffmpeg version n9.1")
