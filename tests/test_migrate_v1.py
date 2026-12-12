"""v1 -> v2 migration (plan 3.7, T-M1..T-M5) and the take identity it relies on."""
import copy
import hashlib
import json
import os
import wave

import pytest

from src.core import migrate_v1 as mig
from src.core import project_manager as pm_module
from src.core import project_store as ps
from src.core import takes
from src.core import timeline as T
from src.core.media_info import head_tail_sha256, media_from_probe
from src.utils import ffmpeg_utils

S = 1_000_000
EDU = "បង្រៀន / អប់រំ (Educational & Step-by-Step)"      # rate x1.14, pitch +2Hz
PROBE = {"duration_us": 3 * S, "has_video": True, "w": 640, "h": 360, "fps": (30, 1), "codec": "h264",
         "rotation": 0, "has_audio": True, "sample_rate": 48000, "channels": 2}
CONFIG = {
    "speech_speed": 1.06, "bg_audio_volume": 0.2,
    "studio_sub_color": "ពណ៌ខៀវខ្ចី (Cyan Highlight)", "studio_sub_size": "ធំ (44px)",
    "studio_sub_pos": "ខាងលើ (Top)", "studio_sub_box": True, "studio_karaoke_sub": False,
    "studio_vdo_quality": "720p HD", "studio_aspect_ratio": "បញ្ឈរ TikTok / Reels (9:16 Blur-Fill)",
    "studio_voice_boost": "បង្កើនសំឡេង (125%)", "studio_burn_sub": True, "studio_export_srt": True,
    "cloned_voice_prompt": "ជំរាបសួរ", "voxcpm_steps": 10,
}


def old_v1_cache_name(is_cloning, voice_tag, text, speed, pitch, ref_path=None, prompt_text=None, steps=8):
    """vocpm_service._compute_cache_key as it was before it delegated to takes (golden copy)."""
    ref_sig = ""
    if is_cloning and ref_path and os.path.exists(str(ref_path)):
        st = os.stat(str(ref_path))
        ref_sig = f"{os.path.basename(str(ref_path))}|{st.st_mtime_ns}|{st.st_size}"
    raw_key = f"{'clone' if is_cloning else 'std_v4_edge'}|{voice_tag}|{text.strip()}|{round(float(speed or 1.0), 2)}|{pitch}|{ref_sig}|{str(prompt_text or '').strip()}|{steps if is_cloning else 0}"
    return f"tts_{hashlib.sha256(raw_key.encode('utf-8')).hexdigest()[:24]}.wav"


def write_wav(path, seconds=1.0, rate=24000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return path


@pytest.fixture
def env(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(os.urandom(4096))
    cache = tmp_path / "tts_cache"
    cache.mkdir()
    ref = tmp_path / "dara.wav"
    write_wav(ref, 2.0)
    store = ps.ProjectStore(tmp_path / "projects", tmp_path / "projects.json")
    ctx = mig.MigrationContext(config=dict(CONFIG), tts_cache_dir=cache, probe=lambda p: dict(PROBE),
                               profiles=[{"id": "voice_dara", "name": "Dara", "file_path": str(ref)}],
                               app_version="9.9.9")
    return {"tmp": tmp_path, "video": str(video), "cache": cache, "ref": str(ref), "store": store, "ctx": ctx}


def std_old(env):
    """A v1 record from before 0a-8: MM:SS times, no voice_id or pitch, Khmer labels."""
    return {"id": "proj_20261101_101010", "title": "របៀបប្រើកម្មវិធី", "video_path": env["video"],
            "final_video_path": "/out/clip_narrated.mp4", "thumbnail_path": "/t.jpg", "duration": 3.0,
            "resolution": "1080p", "category": "Tutorial", "is_favorite": True,
            "created_at": "2026-11-01 10:10", "updated_at": "2026-11-02 09:00",
            "goal": "បង្រៀនការប្រើកម្មវិធី", "tone": EDU, "voice": "ពិសិដ្ឋ (Piseth - ប្រុស)", "speed": 1.0,
            "segments": [{"start": "00:00", "end": "00:01", "text": "សួស្ដីអ្នកទាំងអស់គ្នា"},
                         {"start": "00:01", "end": "00:02", "text": "   "},
                         {"start": "00:02", "end": "00:03", "text": "ចុចប៊ូតុងនេះ"}]}


def std_new(env):
    """A record saved after 0a-2/0a-8: MM:SS.cc times, voice_id, effective speed and pitch."""
    return {"id": "proj_20261201_080000", "title": "ស្រីមុំ", "video_path": env["video"], "duration": 3.0,
            "created_at": "2026-12-01 08:00", "updated_at": "2026-12-01 08:00", "tone": EDU,
            "voice": "ស្រីមុំ (Sreymom - ស្រី)", "voice_id": "sreymom", "speed": 1.2, "pitch": "+6Hz",
            "segments": [{"start": "00:00.50", "end": "00:01.75", "text": "ជំរាបសួរ"},
                         {"start": "00:01.75", "end": "00:01.75", "text": "ចប់"}]}


def clone_rec(env):
    return {"id": "proj_20261205_120000", "title": "clone", "video_path": env["video"], "duration": 3.0,
            "tone": "", "voice": "សំឡេង Clone: Dara", "speed": 1.0,
            "segments": [{"start": "00:00", "end": "00:02", "text": "សំឡេងខ្ញុំ"}]}


def missing_rec(env):
    return {"id": "proj_20261206_090000", "title": "gone", "video_path": "/nowhere/gone.mp4", "duration": 12.5,
            "voice": "ពិសិដ្ឋ", "speed": 1.0,
            "segments": [{"start": "00:05", "end": "00:08", "text": "នៅតែមាន"},
                         {"start": "00:20", "end": "", "text": "ក្រោយវីដេអូ"}]}


def write_index(env, records):
    env["store"].index_file.write_text(json.dumps(records, ensure_ascii=False, indent=2), "utf-8")


# ---------------------------------------------------------------- take identity
def test_v1_cache_name_matches_the_old_formula(env):
    cases = [(False, "piseth", "  សួស្ដី ", 1.2084, "+2Hz"), (False, "sreymom", "abc", None, "+0Hz"),
             (True, "custom", "ក", 1.0, "-3Hz", env["ref"], " prompt ", 10), (True, "custom", "ក", 1.0, "+0Hz", None, None)]
    for case in cases:
        assert takes.v1_cache_name(*case) == old_v1_cache_name(*case)


def test_vocpm_service_uses_the_shared_cache_name(monkeypatch, tmp_path):
    from src.services import vocpm_service as vs
    monkeypatch.setattr(vs, "_tts_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(vs.config_manager, "get", lambda k, d=None: True if k == "tts_cache_enabled" else d)
    svc = vs.VoCPMTTSService.__new__(vs.VoCPMTTSService)
    got = svc._compute_cache_key(False, "piseth", "សួស្ដី", 1.06, "+2Hz")
    assert got == tmp_path / old_v1_cache_name(False, "piseth", "សួស្ដី", 1.06, "+2Hz")


def test_spec_hash_is_stable_and_sensitive():
    base = takes.TakeSpec("voxcpm", "voice_dara", "សួស្ដី", 1.06, "+2Hz", "ab" * 32, "ជំរាបសួរ", 10)
    h = takes.spec_hash(base)
    assert len(h) == 24 and h == takes.spec_hash(copy.copy(base))
    assert h == "53123b024d384b59d82bf657"                      # pinned: changing it orphans every take
    for change in ({"engine": "edge"}, {"voice_id": "x"}, {"text": "សួស្ដីៗ"}, {"speed": 1.07},
                   {"pitch": "+3Hz"}, {"ref_audio_sha256": "cd" * 32}, {"prompt_text": "x"}, {"steps": 8},
                   {"engine_rev": "voxcpm2-2"}):
        assert takes.spec_hash(takes.TakeSpec(**{**base.__dict__, **change})) != h, change
    # speed counts to 2 dp; text is NFC and trimmed; Edge ignores the clone-only fields
    assert takes.spec_hash(takes.TakeSpec(**{**base.__dict__, "speed": 1.0601})) == h
    assert takes.spec_hash(takes.TakeSpec("edge", "piseth", " Café ")) == \
        takes.spec_hash(takes.TakeSpec("edge", "piseth", "Café"))
    assert takes.spec_hash(takes.TakeSpec("edge", "piseth", "a", ref_audio_sha256="x", steps=8)) == \
        takes.spec_hash(takes.TakeSpec("edge", "piseth", "a"))


# ---------------------------------------------------------------- probe and media
FFMPEG_I = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':
  Duration: 00:04:21.03, start: 0.000000, bitrate: 10766 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709, progressive), 3456x2164 [SAR 1:1 DAR 216:135], 10500 kb/s, 29.97 fps, 29.97 tbr, 30k tbn (default)
      Side data:
        displaymatrix: rotation of -90.00 degrees
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz, 5.1, fltp, 256 kb/s (default)
  Stream #0:2[0x3](und): Video: mjpeg (Baseline), yuvj420p, 320x180, 90k tbr (attached pic)
"""


def test_parse_ffmpeg_info():
    info = ffmpeg_utils.parse_ffmpeg_info(FFMPEG_I)
    assert info["duration_us"] == 261_030_000 and info["codec"] == "h264"
    assert (info["w"], info["h"], info["fps"], info["rotation"]) == (3456, 2164, (30000, 1001), 90)
    assert (info["sample_rate"], info["channels"]) == (44100, 6)
    audio_only = ffmpeg_utils.parse_ffmpeg_info(
        "  Duration: 00:00:01.50, start\n  Stream #0:0: Audio: pcm_s16le, 24000 Hz, mono, s16, 384 kb/s\n")
    assert not audio_only["has_video"] and audio_only["channels"] == 1 and audio_only["duration_us"] == 1_500_000
    assert ffmpeg_utils.fps_fraction(25.0) == (25, 1) and ffmpeg_utils.fps_fraction(59.94) == (60000, 1001)


@pytest.mark.media
def test_probe_media_on_a_real_clip(media):
    info = ffmpeg_utils.probe_media(media.path("clip_16x9"))
    assert info and abs(info["duration_us"] - 3 * S) < 100_000
    assert (info["w"], info["h"], info["fps"]) == (640, 360, (30, 1))
    assert info["has_audio"] and info["sample_rate"] == 48000 and info["channels"] == 2


def test_fingerprint_sees_both_ends(tmp_path):
    f = tmp_path / "v.bin"
    data = bytearray(os.urandom(3 << 20))
    f.write_bytes(data)
    first = head_tail_sha256(f)
    data[-1] ^= 0xFF
    f.write_bytes(data)
    assert head_tail_sha256(f) != first
    data[(3 << 20) // 2] ^= 0xFF                 # the middle is not read
    second = head_tail_sha256(f)
    f.write_bytes(data)
    assert head_tail_sha256(f) == second
    assert media_from_probe("m_1", str(tmp_path / "nope.mp4"), None).status == "missing"
    assert media_from_probe("m_1", str(f), None).status == "error"


# ---------------------------------------------------------------- T-M1 real-shape records
def test_old_standard_record(env):
    p, recovered = mig.build_project(std_old(env), env["ctx"])
    assert recovered == []
    assert p.id == "proj_20261101_101010" and p.title == "របៀបប្រើកម្មវិធី" and p.category == "Tutorial"
    assert p.created_at.startswith("2026-11-01T10:10") and p.app_version == "9.9.9"
    s = p.settings
    assert s["timing_policy"] == "push"
    assert s["default_voice"] == {"engine": "edge", "voice_id": "piseth", "label": "ពិសិដ្ឋ (Piseth - ប្រុស)"}
    assert s["default_speed"] == pytest.approx(1.06 * 1.14) and s["default_pitch"] == "+2Hz"
    assert s["canvas"] == {"aspect": "9:16", "w": 1080, "h": 1920}
    assert p.generation == {"goal": "បង្រៀនការប្រើកម្មវិធី", "tone": EDU}
    # media and timeline
    (m,) = p.media
    assert m.status == "ok" and m.duration_us == 3 * S and m.video.fps == (30, 1) and m.fingerprint.size == 4096
    (c,) = p.timeline.video.clips
    assert (c.src_in_us, c.src_out_us, c.start_us) == (0, 3 * S, 0)
    assert [x.text for x in p.segments] == ["សួស្ដីអ្នកទាំងអស់គ្នា", "ចុចប៊ូតុងនេះ"]   # the blank one is dropped
    assert [x.anchor.src_us for x in p.segments] == [0, 2 * S]
    assert [(v.start_us, v.anchor_mode, v.take) for v in p.timeline.voice.clips] == [(0, "video", None), (2 * S, "video", None)]
    assert [(t.start_us, t.end_us, t.linked) for t in p.timeline.sub.clips] == [(0, S, True), (2 * S, 3 * S, True)]
    assert p.timeline.track("orig_audio").gain == 0.2
    assert p.extra["migrated_from_v1"]["is_favorite"] is True
    assert T.validate(p) == []


def test_new_standard_record_keeps_saved_voice_values(env):
    p, _ = mig.build_project(std_new(env), env["ctx"])
    s = p.settings
    assert s["default_voice"]["voice_id"] == "sreymom"
    assert (s["default_speed"], s["default_pitch"]) == (1.2, "+6Hz")         # not recomputed from the tone
    assert [x.anchor.src_us for x in p.segments] == [500_000, 1_750_000]
    # an end that is not after the start gets a default span
    assert [(t.start_us, t.end_us) for t in p.timeline.sub.clips] == [(500_000, 1_750_000), (1_750_000, 4_750_000)]


def test_subtitle_style_and_export_from_config(env):
    p, _ = mig.build_project(std_old(env), env["ctx"])
    st = p.subtitle_styles["default"]
    assert st["highlight"] == "#00FFFF" and st["size_px"] == 44 and st["box"] is True
    assert (st["outline_px"], st["shadow_px"], st["karaoke"]) == (6, 0, False)
    assert st["v1"] == {"color": "cyan", "position": "top", "alignment": 8, "margin_v": 65}
    assert st["font"] == "Kantumruy Pro"
    assert p.export == {"filename": "clip_narrated", "quality": "720p", "burn_subs": True, "srt": True,
                        "keep_original_audio": True, "voice_boost": 1.25, "hw_accel": "auto", "range": "all",
                        "last_output": "/out/clip_narrated.mp4"}
    defaults = mig.subtitle_style({})          # the app's defaults: yellow, bottom, 38 px, karaoke
    assert defaults["highlight"] == "#FFFF00" and defaults["v1"]["position"] == "bottom"
    assert defaults["size_px"] == 38 and defaults["karaoke"] is True and defaults["outline_px"] == 3.5
    assert mig.subtitle_style({"studio_sub_color": "ពណ៌ស (White)"})["highlight"] == "#FFFF00"  # as v1 renders it


# ---------------------------------------------------------------- T-M2 clone and missing video
def test_clone_record_maps_to_the_profile(env):
    p, _ = mig.build_project(clone_rec(env), env["ctx"])
    v = p.settings["default_voice"]
    assert (v["engine"], v["voice_id"], v["ref_path"]) == ("voxcpm", "voice_dara", env["ref"])
    assert v["ref_sha256"] == takes.file_sha256(env["ref"])
    assert (v["prompt_text"], v["steps"]) == ("ជំរាបសួរ", 10)
    by_id = dict(clone_rec(env), voice="Clone", voice_id="voice_dara")      # 0a-8 saved the profile id
    assert mig.build_project(by_id, env["ctx"])[0].settings["default_voice"]["voice_id"] == "voice_dara"


def test_missing_video_still_migrates(env):
    p, _ = mig.build_project(missing_rec(env), env["ctx"])
    (m,) = p.media
    assert m.status == "missing" and m.path == os.path.abspath("/nowhere/gone.mp4")
    assert m.duration_us == 12_500_000                       # from the v1 record
    assert p.timeline.video.clips[0].src_out_us == 12_500_000
    s1, s2 = p.segments
    assert s1.anchor.src_us == 5 * S and s2.anchor is None   # past the end of the video: free
    assert [v.anchor_mode for v in p.timeline.voice.clips] == ["video", "free"]
    assert p.timeline.sub.clips[1].end_us == 23 * S
    assert T.validate(p) == []


# ---------------------------------------------------------------- T-M3 audio recovery
def test_audio_is_recovered_from_the_v1_cache(env):
    rec = std_old(env)
    speed, pitch = 1.06 * 1.14, "+2Hz"
    write_wav(env["cache"] / old_v1_cache_name(False, "piseth", "សួស្ដីអ្នកទាំងអស់គ្នា", speed, pitch), 1.5)
    (env["cache"] / old_v1_cache_name(False, "piseth", "ចុចប៊ូតុងនេះ", speed, pitch)).write_bytes(b"x" * 500)  # broken stub
    write_index(env, [rec])
    (res,) = mig.migrate_all(env["store"], env["ctx"])
    assert res.status == "migrated" and res.recovered == 1
    p = env["store"].load(rec["id"]).project
    v1, v2 = p.timeline.voice.clips
    assert v1.take and v2.take is None
    take = p.takes[v1.take]
    assert take.duration_us == 1_500_000 and take.engine == "edge" and take.authentic
    assert take.extra["sample_rate"] == 24000
    assert v1.take == takes.spec_hash(takes.segment_spec(p, p.segments[0]))  # reads as ready
    wav = env["store"].project_dir(rec["id"]) / take.file
    assert wav.is_file() and takes.wav_duration_us(wav) == 1_500_000


def test_clone_audio_is_recovered_with_the_reference_signature(env):
    rec = clone_rec(env)
    name = old_v1_cache_name(True, "custom", "សំឡេងខ្ញុំ", 1.06, "+0Hz", env["ref"], "ជំរាបសួរ", 10)  # speech_speed, no tone
    write_wav(env["cache"] / name, 0.8)
    p, recovered = mig.build_project(rec, env["ctx"])
    assert len(recovered) == 1 and p.timeline.voice.clips[0].take in p.takes
    os.utime(env["ref"], ns=(1, 1))                          # v1 keys on the file's mtime: now a miss
    assert mig.build_project(rec, env["ctx"])[1] == []


# ---------------------------------------------------------------- T-M4 idempotency and isolation
def test_migration_is_idempotent_and_backs_up_once(env):
    records = [std_old(env), std_new(env), clone_rec(env), missing_rec(env)]
    write_index(env, records)
    original = env["store"].index_file.read_bytes()
    first = mig.migrate_all(env["store"], env["ctx"])
    assert [r.status for r in first] == ["migrated"] * 4
    assert [r.missing_media for r in first] == [False, False, False, True]
    bak = env["tmp"] / mig.V1_BACKUP_FILE
    assert bak.read_bytes() == original
    files = {r.project_id: (env["store"].project_dir(r.project_id) / ps.PROJECT_FILE).read_bytes() for r in first}

    second = mig.migrate_all(env["store"], env["ctx"])
    assert [r.status for r in second] == ["skipped"] * 4
    assert bak.read_bytes() == original                       # not overwritten by the changed index
    for pid, data in files.items():
        assert (env["store"].project_dir(pid) / ps.PROJECT_FILE).read_bytes() == data


def test_one_bad_record_does_not_stop_the_rest(env, monkeypatch):
    bad_id = dict(std_old(env), id="../escape")
    no_id = {"title": "no id", "segments": []}
    write_index(env, [bad_id, no_id, std_new(env)])
    results = mig.migrate_all(env["store"], env["ctx"])
    assert [r.status for r in results] == ["failed", "failed", "migrated"]
    recs = ps.read_index(env["store"].index_file)
    assert "v2" not in recs[0] and "v2" not in recs[1] and recs[2]["v2"]
    assert not (env["tmp"] / "escape").exists()

    # a failure while writing leaves the record v1, and a later run migrates it
    rec = clone_rec(env)
    write_index(env, [rec])
    monkeypatch.setattr(env["store"], "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    (res,) = mig.migrate_all(env["store"], env["ctx"])
    assert res.status == "failed" and "disk full" in res.error
    assert "v2" not in ps.read_index(env["store"].index_file)[0]
    monkeypatch.undo()
    assert mig.migrate_all(env["store"], env["ctx"])[0].status == "migrated"


def test_lazy_migration_on_open(env):
    write_index(env, [std_old(env), std_new(env)])
    res = mig.ensure_v2("proj_20261201_080000", env["store"], env["ctx"])
    assert res.status == "migrated" and res.project.title == "ស្រីមុំ"
    assert (env["tmp"] / mig.V1_BACKUP_FILE).is_file()
    assert mig.ensure_v2("proj_20261201_080000", env["store"], env["ctx"]).status == "skipped"
    recs = {r["id"]: r for r in ps.read_index(env["store"].index_file)}
    assert "v2" not in recs["proj_20261101_101010"]           # only the opened project
    assert mig.ensure_v2("proj_unknown", env["store"], env["ctx"]).status == "failed"


# ---------------------------------------------------------------- T-M5 CTk still reads the index
def test_ctk_still_reads_and_writes_the_index(env, monkeypatch):
    records = [std_old(env), clone_rec(env)]
    write_index(env, records)
    mig.migrate_all(env["store"], env["ctx"])
    monkeypatch.setattr(pm_module, "PROJECTS_DATA_FILE", env["store"].index_file)
    manager = pm_module.ProjectManager()
    got = {r["id"]: r for r in manager.get_all()}
    for before in records:
        after = got[before["id"]]
        assert {k: v for k, v in after.items() if k != "v2"} == before   # every v1 field unchanged
        assert after["v2"] == env["store"].rel_path(before["id"])
    # a CTk edit keeps the v2 key
    manager.toggle_favorite(records[1]["id"])
    again = {r["id"]: r for r in ps.read_index(env["store"].index_file)}
    assert again[records[1]["id"]]["v2"] and again[records[1]["id"]]["is_favorite"] is True
