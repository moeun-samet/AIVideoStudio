"""ASS and SRT writers over `subtitle_cues`, with styles from the project model (plan 4.5, 5.3).

Two ASS writers share the Khmer-safe cues:

- **v2** (`render_ass` for a v2 style): `WrapStyle: 2` with explicit `\\N` breaks between
  pieces, so libass never chooses a line break inside Khmer text; every cue is placed with
  `\\an2\\pos(x,y)` from the style's canvas fraction (or the clip's `pos_override`), so the
  position is the same at every resolution (F20). Without karaoke the text is drawn in the
  base colour, not the highlight colour (F23).
- **legacy** (`legacy_ass`): today's CTk output, byte for byte. `video_processor.generate_ass_file`
  calls it, and migrated projects (style preset "v1") render through it so their export
  matches the v1 app.

`render_srt` writes the same cues as SubRip; `parse_srt` reads SubRip back (round trip).

No Tk or Qt here.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core import timecode
from src.services.subtitle_cues import MAX_CHUNK_CHARS, Cue, build_cues

ASS_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
              "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
              "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
EVENT_FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
DEFAULT_STYLE: Dict[str, Any] = {
    "preset": "bold_yellow", "font": "Kantumruy Pro", "size_px": 48, "max_chars": 32,
    "color": "#FFFFFF", "past_color": "#FFFFFFB0", "highlight": "#FFD60A",
    "outline": True, "outline_px": 3, "shadow_px": 2, "box": False, "box_opacity": 0.70,
    "pos": [0.50, 0.68], "karaoke": True, "bold_highlight": True,
}


# ------------------------------------------------------------------ shared
def format_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def format_srt_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _write(path, lines: Sequence[str]) -> str:
    out_p = Path(path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text("\n".join(lines), encoding="utf-8")
    return str(out_p.resolve())


# ------------------------------------------------------------------ legacy (CTk) writer
V1_COLORS = {"white": "&H00FFFFFF&", "yellow": "&H0000FFFF&", "cyan": "&H00FFFF00&", "green": "&H0000FF00&"}


def legacy_ass_lines(segments: Sequence[Mapping[str, Any]], font_size: int = 38, color_choice: str = "yellow",
                     res_x: int = 1920, res_y: int = 1080, sub_position: str = "bottom",
                     sub_box: bool = False, karaoke_highlight: bool = True) -> List[str]:
    """Today's ASS output: fixed alignment and margin, smart wrapping, highlight colour
    without karaoke. Kept byte for byte (golden tests)."""
    c_highlight = V1_COLORS.get(color_choice.lower(), "&H0000FFFF&")
    if color_choice.lower() == "white":
        c_highlight = "&H0000FFFF&"

    c_base = "&H00FFFFFF&"      # upcoming text is clean white
    c_past = "&H70FFFFFF&"      # past spoken text is soft white

    pos_low = (sub_position or "bottom").lower()
    if "center" in pos_low or "កណ្ដាល" in pos_low:
        alignment, margin_v = 5, 20
    elif "top" in pos_low or "លើ" in pos_low:
        alignment, margin_v = 8, 65
    else:
        alignment, margin_v = 2, 58

    if sub_box:
        border_style, outline_val, shadow_val = 3, 6, 0
        back_color = "&H96090B12"
    else:
        border_style, outline_val, shadow_val = 1, 3.5, 2
        back_color = "&H90000000"

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {res_x}",
        f"PlayResY: {res_y}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        ASS_FORMAT,
        f"Style: Default,Kantumruy Pro,{font_size},{c_base},&H000000FF,&H00000000,{back_color},0,0,0,0,100,100,0,0,{border_style},{outline_val},{shadow_val},{alignment},36,36,{margin_v},1",
        "",
        "[Events]",
        EVENT_FORMAT,
    ]

    for cue in build_cues(segments):
        if not karaoke_highlight:
            lines.append(
                f"Dialogue: 0,{format_ass_time(cue.start_s)},{format_ass_time(cue.end_s)},Default,,0,0,0,,{{\\c{c_highlight}}}{cue.text}"
            )
            continue

        chk = cue.pieces
        for w_idx, (w_start, w_end) in enumerate(cue.word_spans()):
            parts = []
            for j, (other_w, sep) in enumerate(chk):
                sep_out = "" if j == len(chk) - 1 else sep
                if j < w_idx:
                    parts.append(f"{{\\c{c_past}}}{other_w}{sep_out}")
                elif j == w_idx:
                    parts.append(f"{{\\c{c_highlight}\\b1}}{other_w}{{\\b0}}{sep_out}")
                else:
                    parts.append(f"{{\\c{c_base}}}{other_w}{sep_out}")

            line_text = "".join(parts)
            lines.append(f"Dialogue: 0,{format_ass_time(w_start)},{format_ass_time(w_end)},Default,,0,0,0,,{line_text}")
    return lines


def legacy_ass(segments: Sequence[Mapping[str, Any]], output_ass, **kw) -> str:
    return _write(output_ass, legacy_ass_lines(segments, **kw))


def srt_lines(cues: Sequence[Cue]) -> List[str]:
    lines: List[str] = []
    for idx, cue in enumerate(cues, start=1):
        lines.append(str(idx))
        lines.append(f"{format_srt_time(cue.start_s)} --> {format_srt_time(cue.end_s)}")
        lines.append(cue.text)
        lines.append("")
    return lines


def legacy_srt(segments: Sequence[Mapping[str, Any]], output_srt) -> str:
    """SubRip with the same cues as the burned-in ASS (0a-7)."""
    return _write(output_srt, srt_lines(build_cues(segments)))


# ------------------------------------------------------------------ colours
def ass_color(hex_color: str) -> Tuple[str, str]:
    """'#RRGGBB' or '#RRGGBBAA' (AA = opacity) as an ASS colour '&HBBGGRR&' and alpha '&HAA&'
    (ASS alpha is transparency: 00 is opaque)."""
    h = (hex_color or "#FFFFFF").lstrip("#")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", h):
        raise ValueError(f"bad colour {hex_color!r}")
    r, g, b = h[0:2], h[2:4], h[4:6]
    opacity = int(h[6:8], 16) if len(h) == 8 else 255
    return f"&H{b}{g}{r}&".upper(), f"&H{255 - opacity:02X}&"


def _style_color(hex_color: str) -> str:
    """A colour for the [V4+ Styles] line: &HAABBGGRR."""
    c, a = ass_color(hex_color)
    return f"&H{a[2:4]}{c[2:8]}"


# ------------------------------------------------------------------ v2 writer
def style_for(p, name: str = "default") -> Dict[str, Any]:
    """A clip style with every field: the default style (filled from its preset, Phase 4)
    under the clip's own style."""
    from src.core import subtitle_style
    styles = p.subtitle_styles or {}
    base = {**DEFAULT_STYLE, **subtitle_style.default_style(styles)}
    return base if name == "default" else {**base, **(styles.get(name) or {})}


def canvas_of(p) -> Tuple[int, int]:
    c = p.settings.get("canvas") or {}
    return int(c.get("w") or 1920), int(c.get("h") or 1080)


def subtitle_rows(p) -> List[Dict[str, Any]]:
    """The subtitle track as cue-builder rows in timeline time (seconds), in start order."""
    track = p.timeline.sub
    if track.hidden:
        return []
    texts = {s.id: s.text for s in p.segments}
    rows = []
    for clip in sorted(track.clips, key=lambda c: c.start_us):
        text = clip.text_override if clip.text_override is not None else texts.get(clip.segment, "")
        rows.append({"start": timecode.us_to_s(clip.start_us), "end": timecode.us_to_s(clip.end_us),
                     "text": text, "clip": clip})
    return rows


def wrap_pieces(pieces: Sequence[Tuple[str, str]], max_chars: int) -> List[List[int]]:
    """Piece indexes per line: a line is closed before a piece that would take it past
    `max_chars`. Pieces are never split, so Khmer clusters stay whole."""
    lines: List[List[int]] = [[]]
    width = 0
    for i, (w, sep) in enumerate(pieces):
        add = len(w) if not lines[-1] else len(pieces[i - 1][1]) + len(w)
        if lines[-1] and width + add > max_chars:
            lines.append([])
            width, add = 0, len(w)
        lines[-1].append(i)
        width += add
    return lines


def _cue_text(pieces, lines, paint) -> str:
    """The cue's text with `\\N` between lines; `paint(i)` gives the override tags for piece i."""
    out = []
    for n, idxs in enumerate(lines):
        if n:
            out.append("\\N")
        for k, i in enumerate(idxs):
            w, sep = pieces[i]
            out.append(f"{paint(i)}{w}{sep if k < len(idxs) - 1 else ''}")
    return "".join(out)


def v2_ass_lines(p) -> List[str]:
    res_x, res_y = canvas_of(p)
    base = style_for(p)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {res_x}", f"PlayResY: {res_y}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", ASS_FORMAT,
    ]
    names = sorted({"default"} | {r["clip"].style for r in subtitle_rows(p)})
    for name in names:
        st = style_for(p, name)
        if st.get("box"):
            back = _style_color("#000000" + f"{int(round(float(st.get('box_opacity', 0.7)) * 255)):02X}")
            border, outline, shadow = 3, st.get("outline_px", 3), 0
        else:
            back, border = "&H90000000", 1
            outline = st.get("outline_px", 3) if st.get("outline", True) else 0
            shadow = st.get("shadow_px", 0)
        lines.append(f"Style: {_style_name(name)},{st['font']},{st['size_px']},{_style_color(st['color'])},"
                     f"&H000000FF,&H00000000,{back},0,0,0,0,100,100,0,0,{border},{outline},{shadow},2,36,36,0,1")
    lines += ["", "[Events]", EVENT_FORMAT]

    for row in subtitle_rows(p):
        clip = row["clip"]
        st = style_for(p, clip.style)
        x, y = clip.pos_override or st.get("pos") or base["pos"]
        place = f"{{\\an2\\pos({round(float(x) * res_x)},{round(float(y) * res_y)})}}"
        max_chars = int(st.get("max_chars") or MAX_CHUNK_CHARS)
        base_c, base_a = ass_color(st["color"])
        past_c, past_a = ass_color(st["past_color"])
        hi_c, hi_a = ass_color(st["highlight"])
        b1 = "\\b1" if st.get("bold_highlight", True) else ""
        name = _style_name(clip.style)
        # pieces no longer than a line, so a line only overflows on one unbreakable cluster run
        for cue in build_cues([row], max_piece_len=max_chars, max_chars=max_chars):
            wrapped = wrap_pieces(cue.pieces, max_chars)
            if not st.get("karaoke", True):
                text = _cue_text(cue.pieces, wrapped, lambda i: f"{{\\c{base_c}\\1a{base_a}}}" if i == 0 else "")
                lines.append(f"Dialogue: 0,{format_ass_time(cue.start_s)},{format_ass_time(cue.end_s)},"
                             f"{name},,0,0,0,,{place}{text}")
                continue
            for w_idx, (w_start, w_end) in enumerate(cue.word_spans()):
                def paint(i, w_idx=w_idx):
                    if i < w_idx:
                        return f"{{\\c{past_c}\\1a{past_a}\\b0}}"
                    if i == w_idx:
                        return f"{{\\c{hi_c}\\1a{hi_a}{b1}}}"
                    return f"{{\\c{base_c}\\1a{base_a}\\b0}}"
                lines.append(f"Dialogue: 0,{format_ass_time(w_start)},{format_ass_time(w_end)},"
                             f"{name},,0,0,0,,{place}{_cue_text(cue.pieces, wrapped, paint)}")
    return lines


def _style_name(name: str) -> str:
    return "Default" if name == "default" else re.sub(r"[^A-Za-z0-9_]", "_", name)


def _legacy_kwargs(p) -> Dict[str, Any]:
    st = style_for(p)
    v1 = st.get("v1") or {}
    res_x, res_y = canvas_of(p)
    return {"font_size": int(st.get("size_px", 38)), "color_choice": v1.get("color", "yellow"),
            "res_x": res_x, "res_y": res_y, "sub_position": v1.get("position", "bottom"),
            "sub_box": bool(st.get("box", False)), "karaoke_highlight": bool(st.get("karaoke", True))}


def ass_lines(p) -> List[str]:
    """The ASS document for a project: legacy for migrated (preset "v1") styles, else v2."""
    if style_for(p).get("preset") == "v1":
        return legacy_ass_lines([{k: r[k] for k in ("start", "end", "text")} for r in subtitle_rows(p)],
                                **_legacy_kwargs(p))
    return v2_ass_lines(p)


def apply_linked_spans(p, placements) -> None:
    """Linked subtitle clips take their voice clip's laid-out audio span, rounded to
    centiseconds as the v1 pipeline's synced segments were (plan 3.3). Export and preview
    both call this, so the preview's subtitles sit where the export's do. Mutates `p`."""
    from src.services import narration_mixer
    from src.utils.script_utils import format_timecode_precise
    spans = narration_mixer.linked_subtitle_spans(p, placements)
    for clip in p.timeline.sub.clips:
        if clip.id in spans:
            start_us, end_us = spans[clip.id]
            clip.start_us = timecode.parse_or(format_timecode_precise(timecode.us_to_s(start_us)), 0)
            clip.end_us = timecode.parse_or(format_timecode_precise(timecode.us_to_s(end_us)), 0)


def laid_out(p):
    """`p` with linked subtitle clips at their laid-out spans, without touching `p`: only the
    subtitle clips are copied (a deep copy of a 500-segment project costs ~50 ms, B5)."""
    from src.services import narration_mixer
    q = copy.copy(p)
    q.timeline = copy.copy(p.timeline)
    sub = p.timeline.sub
    q.timeline.tracks = [t if t is not sub else copy.copy(t) for t in p.timeline.tracks]
    q.timeline.sub.clips = [copy.copy(c) for c in sub.clips]
    apply_linked_spans(q, narration_mixer.layout(q))
    return q


def preview_lines(p) -> List[str]:
    """The ASS the export would burn in for `p` now, in timeline time: linked spans from the
    estimated layout (the mixer commits the same placements), the project's style and
    canvas. Empty when nothing would be burned in (burn-in off, track hidden, no text)."""
    if not p.export.get("burn_subs", True) or p.timeline.sub.hidden:
        return []
    q = laid_out(p)
    if not any((r["text"] or "").strip() for r in subtitle_rows(q)):
        return []
    return ass_lines(q)


@dataclass
class PreviewCue:
    """A cue as the preview draws its box (P4-3): timeline µs, the wrapped lines, the style
    and the canvas-fraction position (`\\an2\\pos`: the bottom centre of the text)."""
    start_us: int
    end_us: int
    lines: List[str]
    style: Dict[str, Any]
    pos: Tuple[float, float]


def preview_cues(p) -> List[PreviewCue]:
    """The cues the preview shows, wrapped as the ASS writer wraps them (same rows, linked
    spans, style and `max_chars`). Empty when nothing would be burned in."""
    if not p.export.get("burn_subs", True) or p.timeline.sub.hidden:
        return []
    q = laid_out(p)
    base = style_for(q)
    out = []
    for row in subtitle_rows(q):
        clip = row["clip"]
        st = style_for(q, clip.style)
        x, y = clip.pos_override or st.get("pos") or base["pos"]
        max_chars = int(st.get("max_chars") or MAX_CHUNK_CHARS)
        for cue in build_cues([row], max_piece_len=max_chars, max_chars=max_chars):
            wrapped = wrap_pieces(cue.pieces, max_chars)
            lines = ["".join(cue.pieces[i][0] + (cue.pieces[i][1] if k < len(idxs) - 1 else "")
                             for k, i in enumerate(idxs)) for idxs in wrapped]
            out.append(PreviewCue(timecode.s_to_us(cue.start_s), timecode.s_to_us(cue.end_s), lines, st,
                                  (float(x), float(y))))
    return out


def cue_at(cues: Sequence[PreviewCue], t_us: int) -> Optional[PreviewCue]:
    return next((c for c in cues if c.start_us <= t_us < c.end_us), None)


def shift_to_range(p, lo_us: int, hi_us: int) -> None:
    """Subtitle clips in place, in the time of an export of [lo, hi): clipped to the range,
    moved by -lo, and dropped when nothing of them is left (In/Out export, P5-3)."""
    keep = []
    for c in p.timeline.sub.clips:
        a, b = max(lo_us, c.start_us), min(hi_us, c.end_us)
        if b > a:
            c.start_us, c.end_us = a - lo_us, b - lo_us
            keep.append(c)
    p.timeline.sub.clips = keep


def render_ass(p, out_path) -> str:
    return _write(out_path, ass_lines(p))


def project_cues(p) -> List[Cue]:
    st = style_for(p)
    rows = [{k: r[k] for k in ("start", "end", "text")} for r in subtitle_rows(p)]
    if st.get("preset") == "v1":
        return build_cues(rows)
    max_chars = int(st.get("max_chars") or MAX_CHUNK_CHARS)
    return build_cues(rows, max_piece_len=max_chars, max_chars=max_chars)


def render_srt(p, out_path) -> str:
    return _write(out_path, srt_lines(project_cues(p)))


def export_srt_lines(p) -> List[str]:
    """The SRT the editor exports (P4-4): the burned-in subtitles' cues (linked spans from
    the layout, the style's `max_chars`), whether or not they are burned in."""
    q = laid_out(p)
    return srt_lines(project_cues(q))


def export_srt(p, out_path) -> str:
    return _write(out_path, export_srt_lines(p))


# ------------------------------------------------------------------ SRT import
_SRT_TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")


def _srt_us(m) -> int:
    h, mi, s, frac = m.groups()
    return ((int(h) * 60 + int(mi)) * 60 + int(s)) * timecode.US_PER_S + int(frac.ljust(3, "0")) * 1000


def parse_srt(text: str) -> List[Tuple[int, int, str]]:
    """(start_us, end_us, text) for every cue in a SubRip document. Multi-line cue text is
    joined with newlines; malformed blocks are skipped."""
    out = []
    for block in re.split(r"\r?\n\s*\r?\n", text.lstrip("﻿").strip()):
        rows = block.splitlines()
        for i, row in enumerate(rows[:2]):
            times = _SRT_TIME.findall(row)
            if "-->" in row and len(times) == 2:
                a, b = _SRT_TIME.finditer(row)
                body = "\n".join(rows[i + 1:]).strip()
                if body:
                    out.append((_srt_us(a), _srt_us(b), body))
                break
    return out
