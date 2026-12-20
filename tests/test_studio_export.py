"""The CTk Studio pipeline over the Phase 0 services (P0-12): same subtitles and layout as
0a, takes kept in the project folder, the v2 project linked to the library record."""
import os
import wave
from pathlib import Path

import numpy as np
import pytest

from src.core import migrate_v1, timecode
from src.core import project_manager as pm_module
from src.core import project_store as ps
from src.services import narration_layout as nl
from src.services import studio_export as se
from src.services import subtitle_renderer as sr
from src.services.tts_engine import TtsEngine
from src.services.video_processor import generate_srt_file
from tests.media import ffmpeg_binary, probe

ROOT = Path(__file__).resolve().parent.parent
R = 48000
CONFIG = {"speech_speed": 1.0, "bg_audio_volume": 0.15, "studio_sub_color": "ពណ៌លឿង (Yellow Highlight)",
          "studio_sub_size": "មធ្យម (36px)", "studio_sub_pos": "ខាងក្រោម (Bottom)", "studio_sub_box": False,
          "studio_karaoke_sub": True, "studio_burn_sub": True, "studio_export_srt": True,
          "studio_vdo_quality": "ច្បាស់ដើម (Original)", "studio_aspect_ratio": "រក្សាទំហំដើម (Original)",
          "studio_voice_boost": "ធម្មតា (100%)", "keep_original_audio": True, "hw_accel": "cpu"}
DURATIONS = {"សួស្ដី អ្នកទាំងអស់គ្នា": 0.9, "ចុចប៊ូតុងនេះ": 0.6, "ចប់ហើយ": 0.5, "វែងពេក": 2.5,
             "ស្គ្រីបទាំងមូល": 1.2}


class FakeTTS:
    def __init__(self, fail_text=None):
        self.calls = []
        self.fail_text = fail_text

    def __call__(self, text, out, **kw):
        self.calls.append(text)
        if text == self.fail_text:
            raise RuntimeError("Edge មិនឆ្លើយតប")
        n = int(R * DURATIONS[text])
        x = (6000 * np.sin(2 * np.pi * 330 * np.arange(n) / R)).astype(np.int16)
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(R)
            w.writeframes(x.tobytes())
        kw["result_info"]["authentic"] = True
        return out


ROWS = [{"start": "00:00.20", "end": "00:01.10", "text": "សួស្ដី អ្នកទាំងអស់គ្នា"},
        {"start": "00:01.20", "end": "00:01.30", "text": "  "},
        {"start": "00:01.30", "end": "00:02.00", "text": "ចុចប៊ូតុងនេះ"},
        {"start": "00:02.20", "end": "00:02.90", "text": "ចប់ហើយ"}]


@pytest.fixture
def env(tmp_path, media):
    store = ps.ProjectStore(tmp_path / "projects", tmp_path / "projects.json")
    fake = FakeTTS()
    engine = TtsEngine(synthesize=fake, ffmpeg=ffmpeg_binary())
    runner = se.StudioExport(store, engine)
    return {"tmp": tmp_path, "store": store, "fake": fake, "runner": runner, "video": media.path("clip_16x9")}


def request(env, rows=ROWS, pid="proj_20261212_120000", **kw):
    out = env["tmp"] / "out" / "clip_narrated.mp4"
    base = dict(project_id=pid, title="សាកល្បង", video_path=env["video"], segments=[dict(r) for r in rows],
                script_text="ស្គ្រីបទាំងមូល", output_video=str(out), narration_path=str(env["tmp"] / "narr.wav"),
                voice_label="ពិសិដ្ឋ (Piseth - ប្រុស)", voice_id="piseth", speed=1.0, pitch="+0Hz",
                config=dict(CONFIG), fonts_dir=str(ROOT / "assets/fonts"), ffmpeg=ffmpeg_binary())
    base.update(kw)
    return se.StudioExportRequest(**base)


def v1_synced(rows, video_s):
    """What the 0a pipeline gives the subtitle writers: rows re-timed from plan_layout."""
    durs = [DURATIONS.get(r["text"].strip()) if r["text"].strip() else None for r in rows]
    synced = [dict(r) for r in rows]
    for pl in nl.plan_layout(rows, durs, R, video_s):
        if pl.placed:
            synced[pl.index]["start"], synced[pl.index]["end"] = nl.subtitle_timecodes(pl)
    return synced


@pytest.mark.media
def test_export_matches_0a_and_keeps_takes(env):
    notes, progress = [], []
    cb = se.StudioCallbacks(notify=notes.append, progress=lambda p, m: progress.append(p))
    res = env["runner"].run(request(env), cb)
    # the video
    info = probe(res.output)
    assert info.has_audio and abs(info.duration_s - 3.0) < 0.2 and (info.width, info.height) == (640, 360)
    assert not os.path.exists(env["tmp"] / "narr.wav")                     # temporary master removed
    # subtitles: the same as the 0a pipeline at the same rate
    synced = v1_synced(ROWS, 3.0)
    v1_srt = env["tmp"] / "v1.srt"
    generate_srt_file(synced, str(v1_srt))
    assert Path(res.srt_path).read_bytes() == v1_srt.read_bytes()
    assert sr.ass_lines(res.project) == sr.legacy_ass_lines(synced, font_size=36, color_choice="yellow",
                                                            res_x=640, res_y=360, sub_position="bottom")
    # takes in the project folder, project.json next to the record
    pdir = env["store"].project_dir(res.project.id)
    saved = env["store"].load(res.project.id).project
    assert saved.settings["timing_policy"] == "push" and saved.export["last_output"] == res.output
    files = sorted(p.name for p in (pdir / "audio").iterdir())
    assert len(files) == 3 and all(c.take and f"{c.take}.wav" in files for c in saved.timeline.voice.clips)
    assert "សំឡេងត្រូវបានផ្គុំស៊ីចង្វាក់គ្នាតាមម៉ោងវីដេអូ ១០០%!" in notes and notes[-1].startswith("ផ្គុំសំឡេង")
    assert progress[-1] == 0.98 and max(progress) <= 0.98
    # a second export reuses every take
    env["fake"].calls.clear()
    env["runner"].run(request(env), se.StudioCallbacks())
    assert env["fake"].calls == []


@pytest.mark.media
def test_cut_warning_cancel_and_accept(env):
    rows = ROWS[:3] + [{"start": "00:02.00", "end": "00:02.90", "text": "វែងពេក"}]
    asked = []

    def refuse(msg):
        asked.append(msg)
        return False

    with pytest.raises(InterruptedError, match=se.CUT_CANCELLED):
        env["runner"].run(request(env, rows), se.StudioCallbacks(confirm_cut=refuse))
    assert "ឃ្លា 04" in asked[0] and not os.path.exists(env["tmp"] / "narr.wav")
    assert not os.path.exists(request(env).output_video)
    res = env["runner"].run(request(env, rows), se.StudioCallbacks(confirm_cut=lambda m: True))
    assert os.path.exists(res.output) and res.placements[-1].cut > 0


def fast_runner(env, **kw):
    return se.StudioExport(env["store"], TtsEngine(synthesize=kw.pop("fake", env["fake"]), ffmpeg=ffmpeg_binary()),
                           export_runner=lambda argv, d, percent_cb=None, cancel_check=None: (0, ""), **kw)


@pytest.mark.media
def test_whole_script_without_rows(env):
    res = fast_runner(env).run(request(env, rows=[]), se.StudioCallbacks())
    (seg,) = res.project.segments
    assert seg.text == "ស្គ្រីបទាំងមូល" and seg.timing_policy == "overlap" and res.srt_path is None
    assert res.placements[0].tempo == 1.0 and res.placements[0].start == 0


@pytest.mark.media
def test_cancel_failure_and_missing_clone_sample(env):
    with pytest.raises(InterruptedError, match=se.CANCELLED):
        fast_runner(env).run(request(env), se.StudioCallbacks(cancelled=lambda: True))
    calls = {"n": 0}

    def cancel_after_first():
        calls["n"] += 1
        return calls["n"] > 3

    with pytest.raises(InterruptedError):
        fast_runner(env).run(request(env, pid="proj_b"), se.StudioCallbacks(cancelled=cancel_after_first))
    failing = FakeTTS(fail_text="ចុចប៊ូតុងនេះ")
    with pytest.raises(RuntimeError, match="Edge មិនឆ្លើយតប"):
        fast_runner(env, fake=failing).run(request(env, pid="proj_c"), se.StudioCallbacks())
    assert failing.calls.count("ចុចប៊ូតុងនេះ") == 2                          # retried once, as v1 did
    with pytest.raises(RuntimeError, match=r"\[\+ Clone\]"):
        fast_runner(env).run(request(env, pid="proj_d", voice_label="សំឡេង Clone: Nobody", voice_id="custom",
                                     config=dict(CONFIG, cloned_voice_path="/no/such.wav")), se.StudioCallbacks())


# ---------------------------------------------------------------- the library record
def test_record_and_v2_project_share_an_id(tmp_path, monkeypatch):
    monkeypatch.setattr(pm_module, "PROJECTS_DATA_FILE", tmp_path / "projects.json")
    pm = pm_module.ProjectManager()
    pid = pm.id_for("/v.mp4", 10.0)
    assert pid.startswith("proj_") and pm.get_project(pid) is None
    store = ps.ProjectStore(tmp_path / "projects", tmp_path / "projects.json")
    (store.project_dir(pid) / "audio").mkdir(parents=True)
    rec = pm.save_project("t", "/v.mp4", [], duration=10.0, proj_id=pid)
    assert rec["id"] == pid
    migrate_v1.mark_v2(store, pid)
    assert pm.id_for("/v.mp4", 11.0) == pid                                # same video: same project
    assert pm.id_for("/v.mp4", 20.0) != pid
    pm.toggle_favorite(pid)                                                # a CTk save keeps the link
    (r,) = ps.read_index(tmp_path / "projects.json")
    assert r["v2"] == store.rel_path(pid) and r["is_favorite"] is True


def test_synced_subtitles_round_to_centiseconds_as_v1():
    from src.core import timeline as T
    from src.services.narration_mixer import ClipLayout
    p = T.new_project("x")
    p.segments.append(T.Segment(id="s_1", text="ក"))
    p.timeline.sub.clips.append(T.SubtitleClip(id="t_1", segment="s_1", start_us=0, end_us=1))
    start = int(1.363 * R)                                   # pushed: not on the centisecond grid
    pl = ClipLayout("v_1", "s_1", "push", R, R, start, 1.0, int(0.917 * R), start + int(0.917 * R), 0, 0, True)
    se.StudioExport.sync_subtitles(p, [pl])
    clip = p.timeline.sub.clips[0]
    assert (clip.start_us, clip.end_us) == (1_360_000, 2_280_000)
    assert nl.subtitle_timecodes(nl.Placement(0, R, start, 1.0, int(0.917 * R), start + int(0.917 * R), 0, True)) \
        == ("00:01.36", "00:02.28")                          # what the 0a pipeline wrote


# ---------------------------------------------------------------- the editor's project (P5-1)
def editor_project(env, media):
    from src.core import timeline as T
    S = timecode.US_PER_S
    src = probe(media.path("clip_long"))
    p = T.new_project("timeline")
    p.media.append(T.Media(id="m_1", path=str(media.path("clip_long")), duration_us=int(src.duration_s * S),
                           video=T.VideoInfo(w=src.width, h=src.height, fps=(30, 1)),
                           audio=T.AudioInfo(present=True, sample_rate=48000, channels=2)))
    # 0-2 s and 6-8 s of the source, back to back: a 4 s timeline with a cut at 2 s
    p.timeline.video.clips += [T.VideoClip("c_1", "m_1", 0, 2 * S, 0), T.VideoClip("c_2", "m_1", 6 * S, 8 * S, 2 * S)]
    for i, (text, at, src_s) in enumerate((("សួស្ដី អ្នកទាំងអស់គ្នា", 0.2, 0.2), ("  ", 1.5, 1.5),
                                           ("ចុចប៊ូតុងនេះ", 2.4, 6.4)), 1):
        p.segments.append(T.Segment(id=f"s_{i}", text=text, anchor=T.Anchor("m_1", int(src_s * S))))
        p.timeline.voice.clips.append(T.VoiceClip(id=f"v_{i}", segment=f"s_{i}", start_us=int(at * S)))
        p.timeline.sub.clips.append(T.SubtitleClip(id=f"t_{i}", segment=f"s_{i}", start_us=int(at * S),
                                                   end_us=int((at + 1) * S)))
    return T.check(p)


@pytest.mark.media
def test_run_project_exports_the_edited_timeline(env, media):
    import copy
    p = editor_project(env, media)
    before = copy.deepcopy(p.to_dict())
    runner = env["runner"]
    res = runner.run_project(p, request(env, quality="720p"), se.StudioCallbacks())
    info = probe(res.output)
    assert abs(info.duration_s - 4.0) < 0.2 and (info.width, info.height) == (1280, 720) and info.has_audio
    assert p.to_dict() == before                                   # the editor's project is untouched
    assert sorted(env["fake"].calls) == sorted(["សួស្ដី អ្នកទាំងអស់គ្នា", "ចុចប៊ូតុងនេះ"])   # blank line skipped
    clips = {c.segment: c for c in res.project.timeline.voice.clips}
    assert clips["s_1"].take and clips["s_3"].take and clips["s_2"].take is None
    assert res.duration_s == 4.0 and res.project.export["last_output"] == res.output
    # a second export reuses the takes
    env["fake"].calls.clear()
    seen = []
    se.StudioExport(env["store"], runner.engine,
                    export_runner=lambda argv, d, percent_cb=None, cancel_check=None: (seen.append((argv, d)) or (0, ""))
                    ).run_project(p, request(env), se.StudioCallbacks())
    assert env["fake"].calls == [] and seen[0][1] == 4.0
    graph = seen[0][0][seen[0][0].index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=1[vcat][acat]" in graph and "sidechaincompress" in graph and "ass=" in graph


@pytest.mark.media
def test_run_project_exports_an_in_out_range(env, media):
    p = editor_project(env, media)
    seen = {}

    def runner(argv, duration, percent_cb=None, cancel_check=None):
        graph = argv[argv.index("-filter_complex") + 1]
        ass = graph.split("ass='", 1)[1].split("'", 1)[0].replace("\\:", ":")
        seen.update(argv=argv, duration=duration, ass=Path(ass).read_text(encoding="utf-8"))
        return 0, ""
    res = se.StudioExport(env["store"], env["runner"].engine, export_runner=runner).run_project(
        p, request(env, range_us=(2 * timecode.US_PER_S, 4 * timecode.US_PER_S)), se.StudioCallbacks())
    a = seen["argv"]
    narr = a.index(str(env["tmp"] / "narr.wav"))
    assert a[narr - 3:narr] == ["-ss", "2.000000", "-i"] and seen["duration"] == 2.0 and res.duration_s == 2.0
    events = [ln for ln in seen["ass"].splitlines() if ln.startswith("Dialogue:")]
    assert events and all(ln.split(",")[1] < "0:00:02.00" for ln in events)   # line 3 (at 2.4 s) now starts at 0.4 s
    assert not any("សួស្ដី" in ln for ln in events)                           # line 1 is outside the range
