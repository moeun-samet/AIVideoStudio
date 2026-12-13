"""Subtitle renderer: styles from the model, WrapStyle 2 and \\an2\\pos, SRT round trip,
and the legacy path for migrated projects (T-S1..T-S4)."""
import json

import pytest

from src.core import timeline as T
from src.core import timecode
from src.core.migrate_v1 import subtitle_style
from src.services import subtitle_renderer as sr
from src.services.subtitle_cues import KHMER_CLUSTER_RE
from src.services.video_processor import generate_ass_file, generate_srt_file

S = 1_000_000
LONG = "សូមចុចលើប៊ូតុងនេះដើម្បីចូលទៅកាន់គេហទំព័រផ្លូវការរបស់យើង ហើយបន្ទាប់មកជ្រើសរើសកម្មវិធី"


def project(rows, style=None, canvas=(1080, 1920)):
    p = T.new_project("subs")
    p.settings["canvas"] = {"aspect": "9:16", "w": canvas[0], "h": canvas[1]}
    if style is not None:
        p.subtitle_styles = {"default": style}
    for i, (start, end, text) in enumerate(rows, 1):
        p.segments.append(T.Segment(id=f"s_{i}", text=text))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=f"s_{i}",
                                                   start_us=timecode.s_to_us(start), end_us=timecode.s_to_us(end)))
    return p


def dialogues(lines):
    return [ln for ln in lines if ln.startswith("Dialogue:")]


def text_of(dialogue):
    return dialogue.split(",", 9)[9]


# ---------------------------------------------------------------- T-S1 style -> header
def test_header_comes_from_the_style_and_canvas():
    style = {"font": "Kantumruy Pro", "size_px": 52, "color": "#FFFFFF", "past_color": "#FFFFFFB0",
             "highlight": "#FFD60A", "outline": True, "outline_px": 4, "shadow_px": 1, "box": False,
             "pos": [0.5, 0.8], "karaoke": True, "max_chars": 20}
    lines = sr.ass_lines(project([(0, 2, "សួស្ដី")], style))
    assert "PlayResX: 1080" in lines and "PlayResY: 1920" in lines and "WrapStyle: 2" in lines
    (st,) = [ln for ln in lines if ln.startswith("Style:")]
    f = st[len("Style: "):].split(",")
    assert f[:4] == ["Default", "Kantumruy Pro", "52", "&H00FFFFFF"]
    assert (f[15], f[16], f[17], f[18], f[21]) == ("1", "4", "1", "2", "0")   # border, outline, shadow, \an2, MarginV
    boxed = sr.ass_lines(project([(0, 2, "ក")], dict(style, box=True, box_opacity=0.5)))
    f = [ln for ln in boxed if ln.startswith("Style:")][0].split(",")
    assert f[6] == "&H7F000000" and f[15] == "3" and f[17] == "0"
    flat = sr.ass_lines(project([(0, 2, "ក")], dict(style, outline=False)))
    assert [ln for ln in flat if ln.startswith("Style:")][0].split(",")[16] == "0"


def test_colours_convert_to_ass():
    assert sr.ass_color("#FFD60A") == ("&H0AD6FF&", "&H00&")
    assert sr.ass_color("#FFFFFFB0") == ("&HFFFFFF&", "&H4F&")
    with pytest.raises(ValueError):
        sr.ass_color("yellow")


# ---------------------------------------------------------------- T-S2 position and wrapping
def test_every_cue_is_placed_by_canvas_fraction():
    p = project([(0, 2, "ក ខ"), (2, 4, "គ ឃ")], {"pos": [0.5, 0.68], "karaoke": False})
    p.timeline.sub.clips[1].pos_override = [0.25, 0.1]
    a, b = dialogues(sr.ass_lines(p))
    assert text_of(a).startswith("{\\an2\\pos(540,1306)}")
    assert text_of(b).startswith("{\\an2\\pos(270,192)}")
    wide = project([(0, 2, "ក")], {"pos": [0.5, 0.68], "karaoke": False}, canvas=(1920, 1080))
    assert text_of(dialogues(sr.ass_lines(wide))[0]).startswith("{\\an2\\pos(960,734)}")


def test_lines_break_between_pieces_never_inside_khmer():
    p = project([(0, 6, LONG)], {"max_chars": 18, "karaoke": False})
    for d in dialogues(sr.ass_lines(p)):
        body = text_of(d).split("}", 1)[1]
        body = body.replace("{\\c&HFFFFFF&\\1a&H00&}", "")
        for line in body.split("\\N"):
            assert 0 < len(line) <= 18
            assert "".join(KHMER_CLUSTER_RE.findall(line)) == line
    assert any("\\N" in text_of(d) for d in dialogues(sr.ass_lines(p)))
    assert sr.wrap_pieces([("ab", " "), ("cd", " "), ("ef", "")], 5) == [[0, 1], [2]]
    assert sr.wrap_pieces([("abcdefgh", "")], 5) == [[0]]


# ---------------------------------------------------------------- T-S3 karaoke, overrides, track state
def test_karaoke_and_plain_colours():
    style = {"color": "#FFFFFF", "past_color": "#FFFFFFB0", "highlight": "#FFD60A", "karaoke": True}
    k = dialogues(sr.ass_lines(project([(0, 3, "ក ខ គ")], style)))
    assert len(k) == 3                                        # one event per spoken piece
    assert "{\\c&H0AD6FF&\\1a&H00&\\b1}ខ" in text_of(k[1])
    assert "{\\c&HFFFFFF&\\1a&H4F&\\b0}ក" in text_of(k[1])     # past text is softer
    plain = dialogues(sr.ass_lines(project([(0, 3, "ក ខ គ")], dict(style, karaoke=False))))
    assert len(plain) == 1 and "0AD6FF" not in plain[0]        # F23: not drawn in the highlight colour
    no_bold = dialogues(sr.ass_lines(project([(0, 3, "ក ខ")], dict(style, bold_highlight=False))))
    assert "\\b1" not in "".join(no_bold)


def test_timeline_times_overrides_hidden_track_and_clip_styles():
    p = project([(10, 12.5, "ក"), (1, 2, "ខ")], {"karaoke": False})
    p.timeline.sub.clips[0].text_override = "ផ្សេង"
    d1, d2 = dialogues(sr.ass_lines(p))
    assert d1.startswith("Dialogue: 0,0:00:01.00,0:00:02.00,") and d2.startswith("Dialogue: 0,0:00:10.00,0:00:12.50,")
    assert text_of(d2).endswith("ផ្សេង")
    p.subtitle_styles["title"] = {"size_px": 80, "karaoke": False}
    p.timeline.sub.clips[1].style = "title"
    lines = sr.ass_lines(p)
    assert any(ln.startswith("Style: title,Kantumruy Pro,80,") for ln in lines)
    assert dialogues(lines)[0].split(",")[3] == "title"
    p.timeline.sub.hidden = True
    assert dialogues(sr.ass_lines(p)) == []


# ---------------------------------------------------------------- T-S4 SRT round trip
def test_srt_round_trips(tmp_path):
    p = project([(0.5, 2.25, "សួស្ដី អ្នកទាំងអស់គ្នា"), (3, 7, LONG)], {"max_chars": 34})
    out = tmp_path / "x.srt"
    sr.render_srt(p, out)
    cues = sr.project_cues(p)
    back = sr.parse_srt(out.read_text(encoding="utf-8"))
    assert [(a, b, t) for a, b, t in back] == \
        [(timecode.s_to_us(round(c.start_s, 3)), timecode.s_to_us(round(c.end_s, 3)), c.text) for c in cues]
    assert back[0][0] == 500_000 and back[0][2] == "សួស្ដី អ្នកទាំងអស់គ្នា"


def test_parse_srt_is_forgiving():
    text = "﻿1\r\n00:00:01,000 --> 00:00:02,500\r\nបន្ទាត់ ១\r\nបន្ទាត់ ២\r\n\r\nbad block\r\n\r\n" \
           "3\n00:01:00.5 --> 00:01:01.75\nចប់\n"
    assert sr.parse_srt(text) == [(1_000_000, 2_500_000, "បន្ទាត់ ១\nបន្ទាត់ ២"), (60_500_000, 61_750_000, "ចប់")]


# ---------------------------------------------------------------- compat: migrated projects and CTk
def test_migrated_project_renders_exactly_as_the_ctk_app(khmer_segments, tmp_path):
    config = {"studio_sub_color": "ពណ៌ខៀវខ្ចី (Cyan Highlight)", "studio_sub_size": "ធំ (44px)",
              "studio_sub_pos": "ខាងលើ (Top)", "studio_sub_box": True, "studio_karaoke_sub": True}
    spoken = [s for s in khmer_segments if s.get("text", "").strip()]
    rows = [(timecode.us_to_s(timecode.parse_or(s["start"], 0)), timecode.us_to_s(timecode.parse_or(s["end"], 0)),
             s["text"]) for s in spoken]
    p = project(rows, subtitle_style(config), canvas=(1080, 1920))
    sr.render_ass(p, tmp_path / "v2.ass")
    generate_ass_file(spoken, str(tmp_path / "ctk.ass"), font_size=44, color_choice="cyan", res_x=1080,
                      res_y=1920, sub_position="ខាងលើ (Top)", sub_box=True, karaoke_highlight=True)
    assert (tmp_path / "v2.ass").read_bytes() == (tmp_path / "ctk.ass").read_bytes()
    sr.render_srt(p, tmp_path / "v2.srt")
    generate_srt_file(spoken, str(tmp_path / "ctk.srt"))
    assert (tmp_path / "v2.srt").read_bytes() == (tmp_path / "ctk.srt").read_bytes()
