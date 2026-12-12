"""Phase 0a-7: SRT subtitles use the same Khmer-safe cues as the burned-in ASS
(bug F22: SRT had its own chunker with other limits, so the two files disagreed)."""
import re

from src.services.subtitle_cues import build_cues
from src.services.video_processor import generate_ass_file, generate_srt_file


def _ass_seconds(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _srt_seconds(t):
    h, m, rest = t.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _ass_cues(path):
    out = []
    for m in re.finditer(r"^Dialogue: 0,([^,]+),([^,]+),Default,,0,0,0,,\{[^}]*\}(.*)$", path.read_text(encoding="utf-8"), re.M):
        out.append((_ass_seconds(m.group(1)), _ass_seconds(m.group(2)), m.group(3)))
    return out


def _srt_cues(path):
    out = []
    for block in path.read_text(encoding="utf-8").strip().split("\n\n"):
        lines = block.splitlines()
        start, end = lines[1].split(" --> ")
        out.append((_srt_seconds(start), _srt_seconds(end), "\n".join(lines[2:])))
    return out


def test_srt_cues_match_the_ass_cues_one_to_one(khmer_segments, tmp_path):
    ass, srt = tmp_path / "s.ass", tmp_path / "s.srt"
    generate_ass_file(khmer_segments, str(ass), karaoke_highlight=False)
    generate_srt_file(khmer_segments, str(srt))
    a, s = _ass_cues(ass), _srt_cues(srt)
    assert [c[2] for c in s] == [c[2] for c in a]
    assert len(s) == len(a)
    for (a0, a1, _), (s0, s1, _) in zip(a, s):
        assert abs(a0 - s0) <= 0.01 and abs(a1 - s1) <= 0.01


def test_srt_output_matches_golden(khmer_segments, tmp_path):
    from conftest import check_golden

    out = tmp_path / "s.srt"
    generate_srt_file(khmer_segments, str(out))
    check_golden("srt_khmer.srt", out.read_text(encoding="utf-8"))


def test_srt_numbers_cues_from_one_and_skips_blank_lines(tmp_path):
    out = tmp_path / "s.srt"
    generate_srt_file([{"start": "00:00", "end": "00:02", "text": "  "},
                       {"start": "00:02", "end": "00:04.5", "text": "សួស្តី"}], str(out))
    assert out.read_text(encoding="utf-8").splitlines()[:3] == ["1", "00:00:02,000 --> 00:00:04,500", "សួស្តី"]


def test_build_cues_is_what_both_files_use(khmer_segments, tmp_path):
    out = tmp_path / "s.srt"
    generate_srt_file(khmer_segments, str(out))
    assert [c[2] for c in _srt_cues(out)] == [c.text for c in build_cues(khmer_segments)]
