"""Khmer-safe subtitle cues: split narration text into short on-screen chunks and time them.

Pure functions with no file, UI or ffmpeg dependencies. `generate_ass_file` renders the cues as
ASS dialogue lines. Phase 0a-7 makes `generate_srt_file` use the same cues.

Phase 0a-1 moved this out of `generate_ass_file` without changing behaviour.

How text is split:
- Text splits on whitespace. A token longer than `max_piece_len` is first split before known
  Khmer words (`KHMER_WORD_HINTS`), then, if still too long, between grapheme clusters, so a
  consonant is never separated from its subscript or vowel signs.
- Pieces are grouped into chunks of at most `max_words` pieces, closing a chunk once it reaches
  `max_chars` characters.
- Each chunk gets a share of the segment's duration in proportion to its length (at least 0.4 s,
  clipped to the segment end). Inside a chunk each piece gets a proportional karaoke span (at
  least 0.15 s).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List, Mapping, Sequence, Tuple

from src.services.narration_layout import parse_timecode_s

Piece = Tuple[str, str]  # (text, separator that follows it when it is not last in its chunk)

MAX_PIECE_LEN = 38
MAX_WORDS = 3
MAX_CHUNK_CHARS = 34
MIN_SEGMENT_S = 0.6
MIN_CHUNK_S = 0.4
MIN_WORD_S = 0.15

# A Khmer grapheme cluster: base consonant/independent vowel, coeng + subscript consonants,
# then dependent vowels and signs. Any other character is a cluster on its own.
KHMER_CLUSTER_RE = re.compile(
    r"[ក-ឳ](?:្[ក-អ])*[឴-៑៓៝]*|."
)

KHMER_WORD_HINTS = (
    "ដើម្បី", "បន្ទាប់មក", "ដំបូង", "ចូលទៅកាន់", "គេហទំព័រ", "ផ្លូវការ",
    "របស់", "សម្រាប់", "ជាមួយ", "នៅលើ", "នៅក្នុង", "ត្រង់", "ហើយ",
    "និង", "ដែល", "ព្រោះ", "ដោយសារ", "ប៉ុន្តែ", "ដូច្នេះ", "ឥឡូវនេះ",
    "អ្នកអាច", "យើង", "ពាក្យថា", "ប៊ូតុង", "កម្មវិធី", "វីដេអូ"
)


def split_khmer_safe_pieces(txt: str, max_piece_len: int = MAX_PIECE_LEN) -> List[Piece]:
    """Split text into pieces no longer than `max_piece_len`, never inside a Khmer cluster."""
    tokens = [w.strip() for w in re.split(r'\s+', txt) if w.strip()]
    pieces: List[Piece] = []
    for t_idx, tok in enumerate(tokens):
        is_last_tok = (t_idx == len(tokens) - 1)
        if len(tok) <= max_piece_len:
            pieces.append((tok, "" if is_last_tok else " "))
            continue

        # Split at known Khmer word boundaries first so words like 'ផ្លូវការ' are never cut in half
        marked = tok
        for hw in KHMER_WORD_HINTS:
            marked = marked.replace(hw, f"​{hw}")
        word_parts = [p for p in marked.split("​") if p]

        sub_parts = []
        cur = ""
        for wp in word_parts:
            if cur and len(cur) + len(wp) > max_piece_len:
                sub_parts.append(cur)
                cur = wp
            else:
                cur += wp
        if cur:
            sub_parts.append(cur)

        # If any single part is still huge, split only at cluster boundaries
        final_parts = []
        for sp in sub_parts:
            if len(sp) <= max_piece_len:
                final_parts.append(sp)
            else:
                clusters = KHMER_CLUSTER_RE.findall(sp)
                c_cur = ""
                for cl in clusters:
                    if c_cur and len(c_cur) + len(cl) > max_piece_len:
                        final_parts.append(c_cur)
                        c_cur = cl
                    else:
                        c_cur += cl
                if c_cur:
                    final_parts.append(c_cur)

        for s_idx, sp in enumerate(final_parts):
            sep = ("" if is_last_tok else " ") if s_idx == len(final_parts) - 1 else ""
            pieces.append((sp, sep))
    return pieces


def group_pieces(
    pieces: Sequence[Piece], max_words: int = MAX_WORDS, max_chars: int = MAX_CHUNK_CHARS
) -> List[List[Piece]]:
    """Group pieces into on-screen chunks."""
    chunks: List[List[Piece]] = []
    cur_chk: List[Piece] = []
    cur_len = 0
    for piece, sep in pieces:
        cur_chk.append((piece, sep))
        cur_len += len(piece)
        if len(cur_chk) >= max_words or cur_len >= max_chars:
            chunks.append(cur_chk)
            cur_chk = []
            cur_len = 0
    if cur_chk:
        chunks.append(cur_chk)
    return chunks


@dataclass(frozen=True)
class Cue:
    """One on-screen subtitle chunk."""

    segment_index: int
    start_s: float
    end_s: float                    # clipped to the segment end
    nominal_dur_s: float            # proportional share before clipping; karaoke spans use it
    pieces: Tuple[Piece, ...]

    @property
    def text(self) -> str:
        last = len(self.pieces) - 1
        return "".join(f"{w}{'' if j == last else sep}" for j, (w, sep) in enumerate(self.pieces))

    def word_spans(self) -> List[Tuple[float, float]]:
        """Karaoke start and end, in seconds, for each piece. The last piece ends with the cue."""
        spans = []
        w_start = self.start_s
        w_total_weight = sum(max(1, len(p)) for p, _ in self.pieces)
        last = len(self.pieces) - 1
        for w_idx, (w, _) in enumerate(self.pieces):
            w_frac = max(1, len(w)) / max(1, w_total_weight)
            w_dur = max(MIN_WORD_S, self.nominal_dur_s * w_frac)
            w_end = min(self.end_s, w_start + w_dur)
            if w_idx == last:
                w_end = self.end_s
            spans.append((w_start, w_end))
            w_start = w_end
        return spans


def build_cues(
    segments: Sequence[Mapping[str, Any]],
    max_piece_len: int = MAX_PIECE_LEN,
    max_words: int = MAX_WORDS,
    max_chars: int = MAX_CHUNK_CHARS,
) -> List[Cue]:
    """Cues for every segment with text, in script order."""
    cues: List[Cue] = []
    for seg_idx, seg in enumerate(segments):
        raw_text = seg.get("text", "").strip()
        if not raw_text:
            continue
        start_s = parse_timecode_s(seg.get("start", "00:00"))
        end_s = parse_timecode_s(seg.get("end", "00:05"))
        total_dur = max(MIN_SEGMENT_S, end_s - start_s)

        pieces = split_khmer_safe_pieces(raw_text, max_piece_len)
        if not pieces:
            continue

        chunks = group_pieces(pieces, max_words, max_chars)
        total_weight = sum(sum(max(1, len(p)) for p, _ in chk) for chk in chunks)
        c_start = start_s
        for chk in chunks:
            chk_weight = sum(max(1, len(p)) for p, _ in chk)
            chk_dur = max(MIN_CHUNK_S, total_dur * (chk_weight / max(1, total_weight)))
            c_end = min(end_s, c_start + chk_dur)
            cues.append(Cue(seg_idx, c_start, c_end, chk_dur, tuple(chk)))
            c_start = c_end
    return cues
