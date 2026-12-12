"""Golden tests for the Khmer-safe subtitle chunker (Phase 0a-1).

The golden ASS files were generated from `main` at 8d157a3, before the chunker was moved out of
`generate_ass_file`. They pin today's output byte for byte, so the move must not change it.
"""
import pytest

from conftest import check_golden
from src.services.video_processor import generate_ass_file
from src.services.subtitle_cues import (
    KHMER_CLUSTER_RE, build_cues, group_pieces, split_khmer_safe_pieces,
)

ASS_CASES = {
    # name: generate_ass_file keyword arguments
    "karaoke_yellow_bottom_16x9": dict(font_size=38, color_choice="yellow", res_x=1920, res_y=1080,
                                       sub_position="bottom", sub_box=False, karaoke_highlight=True),
    "plain_white_center_box": dict(font_size=44, color_choice="white", res_x=1920, res_y=1080,
                                   sub_position="center", sub_box=True, karaoke_highlight=False),
    "karaoke_cyan_top_9x16_box": dict(font_size=56, color_choice="cyan", res_x=1080, res_y=1920,
                                      sub_position="ខាងលើ (Top)", sub_box=True, karaoke_highlight=True),
}


@pytest.mark.parametrize("case", sorted(ASS_CASES))
def test_ass_output_matches_golden(case, khmer_segments, tmp_path):
    out = tmp_path / f"{case}.ass"
    generate_ass_file(khmer_segments, str(out), **ASS_CASES[case])
    check_golden(f"ass_{case}.ass", out.read_text(encoding="utf-8"))


# --- unit tests for the extracted cue builder -------------------------------------------------

COENG = "\u17D2"


def _clusters(text):
    return KHMER_CLUSTER_RE.findall(text)


def test_long_token_splits_before_known_words():
    token = "ថ្ងៃនេះយើងនឹងបង្ហាញអ្នកពីរបៀបចូលទៅកាន់គេហទំព័រផ្លូវការរបស់កម្មវិធីនេះ"
    pieces = split_khmer_safe_pieces(token)
    assert "".join(p for p, _ in pieces) == token
    assert all(len(p) <= 38 for p, _ in pieces)
    assert pieces[1][0].startswith("គេហទំព័រ")


def test_cluster_split_never_breaks_a_cluster():
    token = "ការរៀបចំគម្រោងថ្មីត្រូវចំណាយពេលតិចជាងមុនច្រើនណាស់"
    pieces = split_khmer_safe_pieces(token, max_piece_len=10)
    assert "".join(p for p, _ in pieces) == token
    for p, _ in pieces:
        assert not p.startswith(COENG)
        assert "".join(_clusters(p)) == p
        # a piece boundary never falls inside a cluster of the whole token
    boundaries, pos = set(), 0
    for c in _clusters(token):
        pos += len(c)
        boundaries.add(pos)
    pos = 0
    for p, _ in pieces[:-1]:
        pos += len(p)
        assert pos in boundaries


def test_separators_and_grouping():
    pieces = split_khmer_safe_pieces("ក ខ គ ឃ")
    assert pieces == [("ក", " "), ("ខ", " "), ("គ", " "), ("ឃ", "")]
    assert [len(c) for c in group_pieces(pieces)] == [3, 1]


def test_build_cues_covers_each_segment_in_order(khmer_segments):
    cues = build_cues(khmer_segments)
    assert {c.segment_index for c in cues} == {0, 1, 3, 4, 5, 6, 7, 8}  # 2 is blank
    for seg_idx in {c.segment_index for c in cues}:
        seg_cues = [c for c in cues if c.segment_index == seg_idx]
        assert all(a.end_s == b.start_s for a, b in zip(seg_cues, seg_cues[1:]))
        joined = "".join(c.text + (c.pieces[-1][1]) for c in seg_cues)
        assert joined.split() == khmer_segments[seg_idx]["text"].split()


def test_word_spans_end_with_the_cue(khmer_segments):
    for cue in build_cues(khmer_segments):
        spans = cue.word_spans()
        assert len(spans) == len(cue.pieces)
        assert spans[0][0] == cue.start_s and spans[-1][1] == cue.end_s
        assert all(a[1] == b[0] for a, b in zip(spans, spans[1:]))
