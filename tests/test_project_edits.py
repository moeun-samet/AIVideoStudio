"""P1-4 model edits: title, aspect preset and media import (pure ops for the editor's undo
stack), the shared canvas rule, and segment status from the project alone (plan 3.4)."""
import pytest

from src.core import segment_status as st
from src.core import takes
from src.core import timeline as T
from src.core.timeline import Media, Segment, Take, TimelineError, VideoInfo, VoiceClip

S = 1_000_000


def media(path="/v/rec.mp4", w=1280, h=720, dur=12 * S, status="ok"):
    return Media(id="ignored", path=path, duration_us=dur, video=VideoInfo(w=w, h=h, fps=(30, 1)),
                 status=status)


def test_import_first_media_makes_the_video_clip_and_canvas():
    p = T.new_project("x")
    q = T.import_media(p, media())
    assert p.media == [] and p.timeline.video.clips == []          # pure
    assert [m.id for m in q.media] == ["m_1"]
    assert [(c.id, c.media, c.src_in_us, c.src_out_us, c.start_us) for c in q.timeline.video.clips] == \
        [("c_1", "m_1", 0, 12 * S, 0)]
    assert q.settings["canvas"] == {"aspect": "original", "w": 1280, "h": 720}


def test_import_more_media_keeps_the_timeline():
    q = T.import_media(T.import_media(T.new_project("x"), media()), media("/v/b.mp4", 1920, 1080, 5 * S))
    assert [m.id for m in q.media] == ["m_1", "m_2"]
    assert len(q.timeline.video.clips) == 1 and q.settings["canvas"]["w"] == 1280


@pytest.mark.parametrize("status,dur", [("missing", 12 * S), ("error", 12 * S), ("ok", 0)])
def test_unreadable_media_is_listed_without_a_clip(status, dur):
    q = T.import_media(T.new_project("x"), media(status=status, dur=dur))
    assert len(q.media) == 1 and q.timeline.video.clips == []


def test_import_refuses_a_locked_video_track():
    p = T.new_project("x")
    p.timeline.video.locked = True
    with pytest.raises(TimelineError):
        T.import_media(p, media())


@pytest.mark.parametrize("aspect,size", [("original", (1280, 720)), ("16:9", (1920, 1080)),
                                         ("9:16", (1080, 1920))])
def test_set_aspect(aspect, size):
    p = T.import_media(T.new_project("x"), media())
    q = T.set_aspect(p, aspect)
    assert q.settings["canvas"] == {"aspect": aspect, "w": size[0], "h": size[1]}
    assert p.settings["canvas"]["aspect"] == "original"


def test_set_aspect_rejects_unknown_and_handles_no_media():
    with pytest.raises(TimelineError):
        T.set_aspect(T.new_project("x"), "4:3")
    assert T.set_aspect(T.new_project("x"), "original").settings["canvas"] == \
        {"aspect": "original", "w": 1920, "h": 1080}


def test_aspect_follows_new_primary_media():
    p = T.set_aspect(T.new_project("x"), "9:16")
    q = T.import_media(p, media())
    assert q.settings["canvas"] == {"aspect": "9:16", "w": 1080, "h": 1920}


def test_set_title_collapses_whitespace():
    assert T.set_title(T.new_project("x"), "  a \n b  ").title == "a b"


def test_canvas_for_matches_v1_migration_rules():
    assert T.canvas_for("original", None) == {"aspect": "original", "w": 1920, "h": 1080}
    assert T.canvas_for("original", media(w=0, h=0)) == {"aspect": "original", "w": 1920, "h": 1080}
    assert T.canvas_for("original", media(w=3456, h=2164))["w"] == 3456


# ------------------------------------------------------------------ segment status


def project_with(text="សួស្តី", take=None, store_take=True, error=None):
    p = T.new_project("x")
    p.segments.append(Segment(id="s_1", text=text, last_error=error))
    if take is not None:
        p.timeline.voice.clips.append(VoiceClip(id="v_1", segment="s_1", start_us=0, take=take,
                                                anchor_mode="free"))
        if store_take:
            p.takes[take] = Take(file=takes.take_rel_path(take), duration_us=S)
    return p


def current_hash(p):
    return takes.spec_hash(takes.segment_spec(p, p.segments[0]))


def test_status_draft_ready_stale_error():
    p = project_with()
    assert st.base_status(p, "s_1") == st.DRAFT
    h = current_hash(p)
    assert st.base_status(project_with(take=h), "s_1") == st.READY
    assert st.base_status(project_with(take=h, store_take=False), "s_1") == st.STALE
    assert st.base_status(project_with(take="0" * 24), "s_1") == st.STALE
    assert st.base_status(project_with(take=h, error="boom"), "s_1") == st.ERROR
    edited = project_with(take=h)
    edited.segments[0].text = "សួស្តី បង"
    assert st.base_status(edited, "s_1") == st.STALE


def test_status_counts():
    p = project_with(take=current_hash(project_with()))
    p.segments.append(Segment(id="s_2", text="ថ្មី"))
    assert st.status_counts(p) == {st.READY: 1, st.STALE: 0, st.DRAFT: 1, st.ERROR: 0}
