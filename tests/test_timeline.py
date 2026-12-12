"""
P0-3: the v2 project model and its pure edit operations (plan 3.2, 3.3).
T-T2 time mapping · T-T3 split · T-T4 trim · T-T5 ripple delete · T-T6 re-anchor,
plus validation, purity and JSON round trips.
"""
import json
import re
import unicodedata

import pytest

from src.core import timeline as T
from src.core.timeline import (Anchor, Marker, Media, Segment, SubtitleClip, TimelineError, VideoClip,
                               VideoInfo, VoiceClip)

S = 1_000_000


def make_project(fps=(30, 1), duration_s=60):
    """One 60 s source on one clip; four anchored lines at 2, 10, 20 and 40 s with linked
    subtitles 3 s long, one free line at 50 s, a marker at 30 s."""
    p = T.new_project("test", project_id="proj_test")
    p.media.append(Media(id="m_1", path="/v/a.mp4", duration_us=duration_s * S,
                         video=VideoInfo(w=640, h=360, fps=fps)))
    p.timeline.video.clips.append(VideoClip(id="c_1", media="m_1", src_in_us=0,
                                            src_out_us=duration_s * S, start_us=0))
    for i, t in enumerate([2, 10, 20, 40, 50], start=1):
        free = t == 50
        p.segments.append(Segment(id=f"s_{i}", text=f"line {i}",
                                  anchor=None if free else Anchor("m_1", t * S, "c_1")))
        p.timeline.voice.clips.append(VoiceClip(id=f"v_{i}", segment=f"s_{i}", start_us=t * S,
                                                anchor_mode="free" if free else "video"))
        p.timeline.sub.clips.append(SubtitleClip(id=f"t_{i}", segment=f"s_{i}", start_us=t * S,
                                                 end_us=(t + 3) * S))
    p.timeline.markers.append(Marker(id="mk_1", t_us=30 * S, label="mid"))
    assert T.validate(p) == []
    return p


def voice(p, sid):
    return next(c for c in p.timeline.voice.clips if c.segment == sid)


def sub(p, sid):
    return next(c for c in p.timeline.sub.clips if c.segment == sid)


def spans(p):
    return [(c.id, c.start_us, c.src_in_us, c.src_out_us) for c in p.timeline.video.clips]


# ---------------------------------------------------------------- model
def test_new_project_is_valid_and_fit_by_default():
    p = T.new_project("x")
    assert re.fullmatch(r"proj_[0-9A-HJKMNP-TV-Z]{26}", p.id)
    assert p.settings["timing_policy"] == "fit"
    assert [t.id for t in p.timeline.tracks] == ["video", "orig_audio", "voice", "sub"]
    assert T.validate(p) == []


def test_ulids_sort_by_time():
    assert T.new_ulid(1000) < T.new_ulid(2000)
    assert len({T.new_ulid(5) for _ in range(50)}) == 50


def test_json_round_trip_keeps_unknown_keys():
    p = make_project()
    d = p.to_dict()
    d["future_field"] = {"x": 1}
    d["media"][0]["future_media_key"] = 7
    d["timeline"]["tracks"][2]["clips"][0]["future_clip_key"] = "y"
    d["settings"]["future_setting"] = True
    text = json.dumps(d, ensure_ascii=False)
    back = T.Project.from_dict(json.loads(text)).to_dict()
    assert back == d


def test_refuses_other_schema_versions():
    d = make_project().to_dict()
    d["schema_version"] = 1
    with pytest.raises(TimelineError, match="schema_version"):
        T.Project.from_dict(d)


def test_segment_text_is_stored_nfc():
    decomposed = unicodedata.normalize("NFD", "café")
    assert T.Segment(id="s_9", text=decomposed).text == "café"


@pytest.mark.parametrize("breakage, message", [
    (lambda p: p.timeline.video.clips.append(VideoClip("c_2", "m_1", 0, 5 * S, 30 * S)), "overlaps"),
    (lambda p: setattr(p.timeline.video.clips[0], "src_out_us", 61 * S), "past the media"),
    (lambda p: setattr(p.timeline.voice.clips[0], "segment", "s_99"), "does not exist"),
    (lambda p: setattr(p.timeline.voice.clips[0], "take", "nohash"), "take"),
    (lambda p: setattr(p.timeline.sub.clips[0], "end_us", 0), "empty"),
    (lambda p: p.segments.append(Segment(id="s_1")), "duplicate ids"),
    (lambda p: p.timeline.tracks.reverse(), "tracks must be"),
    (lambda p: p.settings.update(timing_policy="stretch"), "timing_policy"),
    (lambda p: setattr(p.timeline.voice.clips[0], "tempo", 0), "tempo"),
    (lambda p: p.timeline.voice.clips.append(VoiceClip("v_9", "s_1", 0)), "more than one voice clip"),
])
def test_validation_catches(breakage, message):
    p = make_project()
    breakage(p)
    assert any(message in e for e in T.validate(p)), T.validate(p)


def test_next_id():
    p = make_project()
    assert p.next_id("video_clip") == "c_2"
    assert p.next_id("segment") == "s_6"
    assert p.next_id("marker") == "mk_2"


# ---------------------------------------------------------------- T-T2 mapping
def test_timeline_to_source_and_gaps():
    p = T.move_video(make_project(), "c_1", 5 * S)
    assert T.timeline_to_source(p, 2 * S) is None  # gap before the clip
    clip, media, src = T.timeline_to_source(p, 15 * S)
    assert (clip.id, media, src) == ("c_1", "m_1", 10 * S)
    assert T.timeline_to_source(p, 65 * S) is None  # past the end
    assert T.timeline_length(p) == 65 * S


def test_source_to_timeline_finds_every_copy():
    p = make_project()
    p.timeline.video.clips = [VideoClip("c_1", "m_1", 0, 10 * S, 0), VideoClip("c_2", "m_1", 5 * S, 15 * S, 20 * S)]
    hits = T.source_to_timeline(p, "m_1", 7 * S)
    assert [(t, c.id) for t, c in hits] == [(7 * S, "c_1"), (22 * S, "c_2")]
    assert T.source_to_timeline(p, "m_1", 16 * S) == []


# ---------------------------------------------------------------- T-T3 split
def test_split_snaps_to_a_frame_and_meets():
    p = make_project()
    q = T.split_video(p, 10_010_000)  # 10.01 s -> frame 300 at 30 fps
    assert spans(q) == [("c_1", 0, 0, 10 * S), ("c_2", 10 * S, 10 * S, 60 * S)]
    assert [voice(q, s).start_us for s in ("s_1", "s_2", "s_3", "s_4")] == [2 * S, 10 * S, 20 * S, 40 * S]
    assert spans(p) == [("c_1", 0, 0, 60 * S)]  # input untouched


def test_split_at_ntsc_rate():
    q = T.split_video(make_project(fps=(30000, 1001)), 10 * S)
    left, right = q.timeline.video.clips
    assert left.src_out_us == right.src_in_us == 10_010_000  # frame 300
    assert right.start_us == left.end_us


@pytest.mark.parametrize("t", [0, 60 * S, 70 * S])
def test_split_refused_on_edges_and_gaps(t):
    with pytest.raises(TimelineError):
        T.split_video(make_project(), t)


def test_locked_track_refuses_edits():
    p = make_project()
    p.timeline.video.locked = True
    with pytest.raises(TimelineError, match="locked"):
        T.split_video(p, 5 * S)


# ---------------------------------------------------------------- T-T4 trim
def two_clips():
    return T.split_video(make_project(), 30 * S)  # c_1 [0,30) c_2 [30,60)


def test_trim_out_without_ripple_leaves_a_gap():
    q = T.trim_video(two_clips(), "c_1", src_out_us=25 * S)
    assert spans(q) == [("c_1", 0, 0, 25 * S), ("c_2", 30 * S, 30 * S, 60 * S)]
    assert T.timeline_to_source(q, 27 * S) is None
    assert voice(q, "s_4").start_us == 40 * S


def test_trim_in_without_ripple_keeps_the_out_edge_and_orphans_cut_lines():
    q = T.trim_video(two_clips(), "c_1", src_in_us=12 * S)
    assert spans(q)[0] == ("c_1", 12 * S, 12 * S, 30 * S)
    assert voice(q, "s_1").orphaned and voice(q, "s_1").start_us == 12 * S
    assert voice(q, "s_2").orphaned and voice(q, "s_2").start_us == 12 * S
    assert not voice(q, "s_3").orphaned and voice(q, "s_3").start_us == 20 * S


def test_ripple_trim_out_pulls_later_content_in():
    q = T.trim_video(two_clips(), "c_1", src_out_us=25 * S, ripple=True)
    assert spans(q) == [("c_1", 0, 0, 25 * S), ("c_2", 25 * S, 30 * S, 60 * S)]
    assert voice(q, "s_4").start_us == 35 * S       # anchored: follows its footage
    assert voice(q, "s_5").start_us == 45 * S       # free: after the edit, shifted
    assert q.timeline.markers[0].t_us == 25 * S     # marker at 30 was inside the removed tail
    assert sub(q, "s_4").start_us == 35 * S and sub(q, "s_4").end_us == 38 * S


def test_ripple_trim_can_grow_into_later_content():
    p = T.trim_video(two_clips(), "c_1", src_out_us=25 * S, ripple=True)
    q = T.trim_video(p, "c_1", src_out_us=28 * S, ripple=True)
    assert spans(q) == [("c_1", 0, 0, 28 * S), ("c_2", 28 * S, 30 * S, 60 * S)]


@pytest.mark.parametrize("kw, message", [
    ({"src_out_us": 61 * S}, "past the media"),
    ({"src_in_us": 29_990_000}, "one frame"),
    ({"src_out_us": 35 * S}, "overlap"),
])
def test_trim_refusals(kw, message):
    with pytest.raises(TimelineError, match=message):
        T.trim_video(two_clips(), "c_1", **kw)


# ---------------------------------------------------------------- T-T5 ripple delete
def test_ripple_delete_inside_one_clip():
    p = make_project()
    q = T.ripple_delete(p, 15 * S, 25 * S)
    assert spans(q) == [("c_1", 0, 0, 15 * S), ("c_2", 15 * S, 25 * S, 60 * S)]
    assert T.timeline_length(q) == 50 * S
    assert [voice(q, s).start_us for s in ("s_1", "s_2")] == [2 * S, 10 * S]
    assert voice(q, "s_3").orphaned and voice(q, "s_3").start_us == 15 * S   # its moment was deleted
    assert voice(q, "s_4").start_us == 30 * S and not voice(q, "s_4").orphaned
    assert voice(q, "s_5").start_us == 40 * S                                # free, after b
    assert q.timeline.markers[0].t_us == 20 * S
    assert (sub(q, "s_3").start_us, sub(q, "s_3").end_us) == (15 * S, 18 * S)
    assert (sub(q, "s_4").start_us, sub(q, "s_4").end_us) == (30 * S, 33 * S)
    assert len(q.segments) == 5 and len(q.timeline.voice.clips) == 5      # nothing deleted


def test_ripple_delete_across_clips():
    p = T.split_video(make_project(), 30 * S)
    q = T.ripple_delete(p, 25 * S, 35 * S)
    assert spans(q) == [("c_1", 0, 0, 25 * S), ("c_2", 25 * S, 35 * S, 60 * S)]
    assert voice(q, "s_4").start_us == 30 * S


def test_ripple_delete_whole_clip():
    p = T.split_video(make_project(), 30 * S)
    q = T.delete_video_clip(p, "c_1", ripple=True)
    assert spans(q) == [("c_2", 0, 30 * S, 60 * S)]
    assert voice(q, "s_4").start_us == 10 * S
    assert all(voice(q, s).orphaned for s in ("s_1", "s_2", "s_3"))
    assert all(voice(q, s).start_us == 0 for s in ("s_1", "s_2", "s_3"))


def test_delete_without_ripple_keeps_times():
    p = T.split_video(make_project(), 30 * S)
    q = T.delete_video_clip(p, "c_1")
    assert spans(q) == [("c_2", 30 * S, 30 * S, 60 * S)]
    assert voice(q, "s_4").start_us == 40 * S


def test_ripple_delete_moves_in_out_points():
    p = make_project()
    p.timeline.in_us, p.timeline.out_us = 5 * S, 45 * S
    q = T.ripple_delete(p, 15 * S, 25 * S)
    assert (q.timeline.in_us, q.timeline.out_us) == (5 * S, 35 * S)


def test_insert_gap_pushes_everything_after():
    q = T.insert_gap(make_project(), 15 * S, 4 * S)
    assert spans(q) == [("c_1", 0, 0, 15 * S), ("c_2", 19 * S, 15 * S, 60 * S)]
    assert voice(q, "s_3").start_us == 24 * S and voice(q, "s_5").start_us == 54 * S
    assert voice(q, "s_2").start_us == 10 * S
    assert q.timeline.markers[0].t_us == 34 * S


# ---------------------------------------------------------------- T-T6 re-anchor
def test_moving_a_voice_clip_onto_footage_reanchors_it():
    p = T.ripple_delete(make_project(), 15 * S, 25 * S)  # t=30 now shows source 40
    q = T.move_voice(p, "v_2", 33 * S)
    assert q.segment_by_id("s_2").anchor.src_us == 43 * S
    assert voice(q, "s_2").anchor_mode == "video"
    assert (sub(q, "s_2").start_us, sub(q, "s_2").end_us) == (33 * S, 36 * S)
    r = T.ripple_delete(q, 0, 5 * S)  # the new anchor holds through later edits
    assert voice(r, "s_2").start_us == 28 * S


def test_moving_a_voice_clip_into_a_gap_makes_it_free():
    p = T.move_video(make_project(), "c_1", 10 * S)
    q = T.move_voice(p, "v_1", 3 * S)
    assert voice(q, "s_1").anchor_mode == "free" and voice(q, "s_1").start_us == 3 * S
    r = T.insert_gap(q, 5 * S, 2 * S)  # free clips before the edit point stay
    assert voice(r, "s_1").start_us == 3 * S


def test_reanchor_rescues_an_orphan():
    p = T.ripple_delete(make_project(), 15 * S, 25 * S)
    assert voice(p, "s_3").orphaned
    q = T.reanchor(p, "s_3")
    assert not voice(q, "s_3").orphaned
    assert q.segment_by_id("s_3").anchor.src_us == 25 * S   # footage now at t=15


def test_moving_footage_carries_anchored_lines():
    p = T.split_video(make_project(), 30 * S)
    q = T.move_video(p, "c_2", 70 * S)
    assert voice(q, "s_4").start_us == 80 * S
    assert voice(q, "s_2").start_us == 10 * S
    assert voice(q, "s_5").start_us == 50 * S  # free: stays


def test_duplicate_footage_prefers_the_clip_that_held_the_anchor():
    p = make_project()
    p.timeline.video.clips = [VideoClip("c_1", "m_1", 0, 30 * S, 0), VideoClip("c_2", "m_1", 0, 30 * S, 30 * S)]
    p.segments[1].anchor = Anchor("m_1", 10 * S, "c_2")
    p = T.resolve_anchors(p)
    assert voice(p, "s_2").start_us == 40 * S
    p.segments[1].anchor.clip = "c_1"
    assert voice(T.resolve_anchors(p), "s_2").start_us == 10 * S


def test_operations_never_change_their_input():
    p = make_project()
    before = json.dumps(p.to_dict(), sort_keys=True)
    T.split_video(p, 10 * S)
    T.ripple_delete(p, 1 * S, 3 * S)
    T.trim_video(p, "c_1", src_out_us=50 * S, ripple=True)
    T.move_voice(p, "v_2", 12 * S)
    T.insert_gap(p, 5 * S, S)
    assert json.dumps(p.to_dict(), sort_keys=True) == before
