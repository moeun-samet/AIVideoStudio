"""Narration layout by policy and the master mix (T-X1..T-X5)."""
import random
import wave

import numpy as np
import pytest

from src.core import timecode
from src.core import timeline as T
from src.services import narration_layout as nl
from src.services import narration_mixer as nm
from tests.media import ffmpeg_binary

S = 1_000_000
R = 48000


def project(starts_s, durs_s, video_s, policy="push", texts=None):
    """One video clip of `video_s`; one segment, voice clip and take per start."""
    p = T.new_project("mix")
    p.settings["timing_policy"] = policy
    p.media.append(T.Media(id="m_1", path="/v.mp4", duration_us=timecode.s_to_us(video_s), video=T.VideoInfo()))
    p.timeline.video.clips.append(T.VideoClip("c_1", "m_1", 0, timecode.s_to_us(video_s), 0))
    for i, (st, d) in enumerate(zip(starts_s, durs_s), 1):
        sid = f"s_{i}"
        p.segments.append(T.Segment(id=sid, text=f"line {i}",
                                    anchor=T.Anchor("m_1", timecode.s_to_us(st))))
        take = None
        if d is not None:
            take = f"take{i}"
            p.takes[take] = T.Take(file=f"audio/{take}.wav", duration_us=timecode.s_to_us(d))
        p.timeline.voice.clips.append(T.VoiceClip(id=f"v_{i}", segment=sid, start_us=timecode.s_to_us(st), take=take))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=sid, start_us=timecode.s_to_us(st),
                                                   end_us=timecode.s_to_us(st) + S))
    return T.check(p)


def golden(starts_s, durs_s, video_s):
    segs = [{"start": timecode.format_cc(timecode.s_to_us(s)), "text": "x"} for s in starts_s]
    return nl.plan_layout(segs, durs_s, R, video_s)


def same(mine, theirs):
    assert len(mine) == len(theirs)
    for a, b in zip(mine, theirs):
        assert (a.start, a.tempo, a.length, a.end, a.cut, a.placed) == \
            (b.start, b.tempo, b.length, b.end, b.cut, b.placed)


# ---------------------------------------------------------------- T-X1 push = post-0a v1
def test_push_matches_v1_on_the_drift_case():
    starts = [0, 4, 8, 12, 16]
    durs = [4.4] * 5                                   # each 10% over its slot (0a-3)
    p = project(starts, durs, 30)
    mine = nm.layout(p)
    same(mine, golden(starts, durs, 30))
    assert all(pl.end <= int(st * R) - int(nl.GAP_S * R) for pl, st in zip(mine, starts[1:]))


def test_push_matches_v1_past_the_end():
    p = project([0, 5], [4.0, 8.0], 10)               # the last line is 3 s too long for its 5 s (0a-4)
    mine = nm.layout(p)
    same(mine, golden([0, 5], [4.0, 8.0], 10))
    assert mine[1].tempo == 1.35 and mine[1].cut_us == pytest.approx((8 / 1.35 - 5) * S, abs=1000)


def test_push_matches_v1_on_random_scripts():
    rng = random.Random(7)
    for _ in range(200):
        n = rng.randint(1, 9)
        starts = sorted(round(rng.uniform(0, 40), 2) for _ in range(n))
        durs = [None if rng.random() < 0.1 else round(rng.uniform(0.3, 9), 3) for _ in range(n)]
        video = round(rng.uniform(5, 45), 2)
        same(nm.layout(project(starts, durs, video)), golden(starts, durs, video))


# ---------------------------------------------------------------- T-X2 fit
def test_fit_keeps_starts_and_flags_overflow():
    p = project([0, 4, 8], [4.4, 7.0, 1.0], 20, policy="fit")
    a, b, c = nm.layout(p)
    assert [pl.start for pl in (a, b, c)] == [0, 4 * R, 8 * R]          # never pushed
    room = 4 * R - int(nl.GAP_S * R)
    assert a.tempo < 1.35 and a.end <= room and a.overflow == 0
    assert b.tempo == 1.35 and b.overflow > 0                          # 7 s cannot fit 4 s at 1.35
    assert b.overflow_us == pytest.approx((7 / 1.35 - (4 - 0.04)) * S, abs=2000)
    assert c.tempo == 1.0 and c.overflow == 0
    p.settings["max_tempo"] = 2.0
    assert nm.layout(p)[1].overflow == 0


# ---------------------------------------------------------------- T-X3 overlap and per-segment policy
def test_overlap_plays_at_its_own_tempo():
    p = project([0, 2], [4.0, 1.0], 20, policy="overlap")
    p.timeline.voice.clips[1].tempo = 1.1
    a, b = nm.layout(p)
    assert (a.start, a.tempo, a.length) == (0, 1.0, 4 * R)
    assert (b.start, b.tempo) == (2 * R, 1.1) and a.end > b.start      # they overlap
    assert a.overflow == b.overflow == 0


def test_a_segment_policy_overrides_the_project():
    p = project([0, 4], [5.0, 1.0], 20, policy="push")
    p.segments[0].timing_policy = "overlap"
    a, b = nm.layout(p)
    assert a.policy == "overlap" and a.tempo == 1.0 and a.end == 5 * R
    assert b.policy == "push" and b.start == 5 * R + int(nl.GAP_S * R)  # pushed by the long take


# ---------------------------------------------------------------- T-X4 past the end
@pytest.mark.parametrize("policy", ["fit", "push", "overlap"])
def test_audio_past_the_timeline_end_is_cut_and_reported(policy):
    p = project([8, 12], [5.0, 1.0], 10, policy=policy)
    a, b = nm.layout(p)
    assert a.end == 10 * R and a.cut > 0
    assert not b.placed and b.cut == b.length          # starts after the end: reported whole


def test_takes_trims_and_linked_subtitles():
    p = project([0, 3], [2.0, None], 10, policy="fit")
    clip = p.timeline.voice.clips[0]
    clip.trim_in_us, clip.trim_out_us = 500_000, 1_500_000
    (a,) = nm.layout(p)                                 # the clip without a take is skipped
    assert a.take_len == R and a.length == R
    spans = nm.linked_subtitle_spans(p, [a])
    assert spans == {"t_1": (0, timecode.s_to_us(1.0))}
    short = nm.ClipLayout("v", "s_1", "fit", R, 100, R, 1.0, 100, R + 100, 0, 0, True)
    assert short.subtitle_span_us() == (S, S + 800_000)  # at least 0.8 s


# ---------------------------------------------------------------- T-X5 mix: placement, summing, limiter
def write_take(path, seconds, amp=4000, hz=440, rate=R):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * seconds)
    x = (amp * np.sin(2 * np.pi * hz * np.arange(n) / rate)).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(x.tobytes())


def read(path):
    with wave.open(str(path), "rb") as w:
        return w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.int32)


def test_mix_places_levels_and_fades(tmp_path):
    p = project([1, 3], [1.0, 1.0], 5, policy="fit")
    write_take(tmp_path / "audio/take1.wav", 1.0, amp=3000)
    write_take(tmp_path / "audio/take2.wav", 1.0, amp=9000, rate=24000)   # resampled, as v1 did
    res = nm.render(p, tmp_path, tmp_path / "cache/narration.wav", atempo=nm.ffmpeg_atempo(ffmpeg_binary()))
    rate, pcm = read(res.path)
    assert rate == R and len(pcm) == 5 * R
    assert not pcm[:R].any() and not pcm[2 * R:3 * R].any() and not pcm[4 * R:].any()
    first, second = pcm[R:2 * R], pcm[3 * R:4 * R]
    assert abs(int(np.abs(first).max()) - 28000) <= 2 and abs(int(np.abs(second).max()) - 28000) <= 60
    fade = int(0.015 * R)
    assert abs(first[0]) <= 1 and np.abs(first[:fade // 4]).max() < 28000 * 0.3       # fade-in
    assert res.peak <= 28000 + 2                                                      # limiter idle


def test_overlap_is_summed_and_limited(tmp_path):
    p = project([0, 0.5], [1.0, 1.0], 3, policy="overlap")
    write_take(tmp_path / "audio/take1.wav", 1.0, amp=20000, hz=300)
    write_take(tmp_path / "audio/take2.wav", 1.0, amp=20000, hz=300)
    res = nm.render(p, tmp_path, tmp_path / "n.wav", atempo=nm.ffmpeg_atempo(ffmpeg_binary()))
    _, pcm = read(res.path)
    assert res.peak <= nm.LIMIT_CEILING + 1 and np.abs(pcm).max() < 32767         # never clips
    assert np.abs(pcm[int(0.6 * R):int(0.9 * R)]).max() > 30000                     # summed, then limited
    # the first take, far from the overlap, is untouched by the limiter
    alone = p.copy()
    alone.timeline.voice.clips.pop()
    ref = nm.render(alone, tmp_path, tmp_path / "a.wav", atempo=nm.ffmpeg_atempo(ffmpeg_binary()))
    _, solo = read(ref.path)
    quiet = slice(int(0.05 * R), int(0.5 * R) - int(nm.LIMIT_RELEASE_S * R) - 10)
    assert np.array_equal(pcm[quiet], solo[quiet])


def test_limiter_gain_moves_smoothly():
    x = np.zeros(R)
    x[R // 2] = 64000.0                                  # one spike, twice the ceiling
    y = nm.limit(x.copy() + 1000.0, R)
    gain = y / (x + 1000.0)
    assert gain[R // 2] == pytest.approx(nm.LIMIT_CEILING / 65000.0)
    assert np.max(np.abs(np.diff(gain))) <= 1.0 / int(nm.LIMIT_RELEASE_S * R) + 1e-9
    assert gain[0] == 1.0 and gain[-1] == 1.0
    quiet = np.full(10, 1000.0)
    assert nm.limit(quiet, R) is quiet                   # nothing over the ceiling: unchanged


def test_tempo_runs_through_atempo_and_muted_track_is_silent(tmp_path):
    p = project([0, 2], [3.0, 1.0], 6, policy="fit")       # 3 s into 1.96 s: capped at 1.35
    write_take(tmp_path / "audio/take1.wav", 3.0)
    write_take(tmp_path / "audio/take2.wav", 1.0)
    calls = []

    def fake_atempo(pcm, rate, tempo):
        calls.append(tempo)
        return pcm[: int(len(pcm) / tempo)] * 0.5          # atempo output can come back quieter

    res = nm.render(p, tmp_path, tmp_path / "n.wav", atempo=fake_atempo)
    assert calls == [1.35] and res.placements[0].length == int(3 * R / 1.35)
    _, pcm = read(res.path)
    assert abs(int(np.abs(pcm[:R]).max()) - 28000) <= 2         # levelled again after tempo, as v1 did
    p.timeline.voice.muted = True
    res = nm.render(p, tmp_path, tmp_path / "m.wav", atempo=fake_atempo)
    assert res.peak == 0
