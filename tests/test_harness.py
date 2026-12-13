"""
P0-1: the test harness itself. Test clips build offline from lavfi on every CI OS and are what
their spec says; the Khmer corpus is well-formed and today's subtitle breaker never cuts
inside a Khmer cluster on it.
"""
import re
import subprocess
import unicodedata

import pytest

from tests.media import SPECS, MediaSpec, build_argv, ffmpeg_binary, probe

# ---------------------------------------------------------------- test media


@pytest.mark.media
@pytest.mark.parametrize("name", sorted(SPECS))
def test_clip_matches_its_spec(media, name):
    spec = SPECS[name]
    info = probe(media[name])
    assert info.duration_s == pytest.approx(spec.duration_s, abs=0.1)
    assert info.has_audio == (spec.kind == "audio" or spec.audio)
    if spec.kind == "video":
        assert (info.width, info.height) == (spec.width, spec.height)
        assert info.fps == pytest.approx(spec.fps)
    else:
        assert not info.has_video
    if info.has_audio:
        assert info.audio_rate == spec.audio_rate
        assert info.channels == spec.channels


@pytest.mark.media
def test_keyframe_every_second(media):
    """Cuts and seeks in later tests rely on a fixed GOP: keyframes at 0, 1 and 2 s."""
    res = subprocess.run(
        [ffmpeg_binary(), "-hide_banner", "-skip_frame", "nokey", "-i", str(media["clip_16x9"]),
         "-vf", "showinfo", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    times = [float(t) for t in re.findall(r"pts_time:([\d.]+)", res.stderr)]
    assert times == pytest.approx([0.0, 1.0, 2.0], abs=0.04)


@pytest.mark.media
def test_clips_are_built_once_per_session(media):
    first = media["clip_no_audio"]
    stamp = first.stat().st_mtime_ns
    assert media["clip_no_audio"] == first
    assert first.stat().st_mtime_ns == stamp


def test_unknown_clip_name_is_an_error(media):
    with pytest.raises(KeyError, match="add it to tests/media.py"):
        media["no_such_clip"]


@pytest.mark.parametrize("name", sorted(SPECS))
def test_media_is_built_offline(name, tmp_path):
    """Every input is a lavfi source: nothing is downloaded or read from outside the repo."""
    argv = build_argv(SPECS[name], tmp_path / "x", "ffmpeg", encoders={"libx264", "aac"})
    inputs = [i for i, a in enumerate(argv) if a == "-i"]
    assert inputs
    for i in inputs:
        assert argv[i - 2:i] == ["-f", "lavfi"], argv


def test_build_without_x264_falls_back_to_mpeg4(tmp_path):
    argv = build_argv(MediaSpec("video", 1.0, 320, 180), tmp_path / "x.mp4", "ffmpeg", encoders={"aac"})
    assert argv[argv.index("-c:v") + 1] == "mpeg4"


@pytest.mark.media
@pytest.mark.parametrize("name", ["clip_16x9", "clip_no_audio", "clip_hires"])
def test_app_probe_agrees_with_the_harness(media, name):
    from src.utils.ffmpeg_utils import probe_video
    spec = SPECS[name]
    info = probe_video(str(media[name]))
    assert info["has_audio"] == spec.audio
    assert info["duration"] == pytest.approx(spec.duration_s, abs=0.1)
    assert info["resolution"] == f"{spec.width}x{spec.height}"


# ---------------------------------------------------------------- Khmer corpus
KHMER_MARKS = re.compile("[ា-៑៓៝]")  # dependent vowels and signs
COENG = "្"


def test_corpus_is_well_formed(khmer_corpus):
    assert len(khmer_corpus) >= 15
    for cid, entry in khmer_corpus.items():
        assert re.fullmatch(r"[a-z0-9_]+", cid)
        assert entry["tags"] and entry["notes"]
        text = entry["text"]
        assert unicodedata.normalize("NFC", text) == text, cid
        assert not text.endswith(COENG) and f"{COENG} " not in text, cid


def test_corpus_covers_the_hard_cases(khmer_corpus):
    texts = "".join(e["text"] for e in khmer_corpus.values())
    for needed in ("​", COENG + "រ", "៌", "៉", "៊", "ៗ", "។", "៕",
                   "១", '"', "\\", "\n"):
        assert needed in texts, f"corpus lacks U+{ord(needed[-1]):04X}"
    assert any(len(e["text"]) > 80 and " " not in e["text"] for e in khmer_corpus.values())


def test_subtitle_breaker_never_cuts_a_cluster(khmer_corpus):
    """Today's breaker (subtitle_cues, 0a-1) on every corpus line: no piece starts with a
    dependent mark or ends with a coeng, and nothing but spaces and ZWSPs is lost."""
    from src.services.subtitle_cues import split_khmer_safe_pieces
    for cid, entry in khmer_corpus.items():
        for limit in range(4, 40):  # many limits, so the cuts land at many different places
            pieces = split_khmer_safe_pieces(entry["text"], max_piece_len=limit)
            for text, _sep in pieces:
                assert text, cid
                assert not KHMER_MARKS.match(text) and not text.startswith(COENG), (cid, limit, text)
                assert not text.endswith(COENG), (cid, limit, text)
            joined = "".join(t for t, _ in pieces)
            assert joined == re.sub(r"[\s​]+", "", entry["text"]), (cid, limit)
