"""Cloned voices (P6a-3): stored so that narration really uses the clone, old projects repaired,
and a profile list that two processes can share."""
import json

import pytest

from src.core import takes
from src.core import timeline as T
from src.core import voice_manager as vm
from src.services import clone_voices as cv
from src.services.tts_engine import TtsEngine, request_for
from tests.media import mp3_tone
from tests.test_timeline import make_project


@pytest.fixture
def sample(tmp_path):
    return str(mp3_tone(tmp_path / "me.mp3", hz=220, duration_s=1.0))


@pytest.fixture
def manager(voice_files):
    return vm.VoiceManager()


def heard(project, tmp_path):
    """(voice, reference) the speech service is asked for, for the first segment."""
    got = []

    def synthesize(_text, _out, **kw):
        got.append((kw["voice"], kw["reference_audio"]))
        raise RuntimeError("stop here")
    with pytest.raises(RuntimeError):
        TtsEngine(synthesize=synthesize).render(request_for(project, project.segments[0]), tmp_path)
    return got[0]


def test_a_clone_is_what_narration_uses(manager, sample, tmp_path):
    prof = cv.add_clone("me", sample, cv.FEMALE, "ពាក្យ", manager=manager)
    p = T.set_default_voice(make_project(), voice=cv.voice_for(prof, steps=12))
    for s in p.segments:
        s.voice = None
    assert heard(p, tmp_path) == ("custom", prof["file_path"])
    spec = takes.segment_spec(p, p.segments[0])
    assert (spec.engine, spec.prompt_text, spec.steps) == ("voxcpm", "ពាក្យ", 12) and spec.ref_audio_sha256
    assert p.settings["default_voice"]["gender"] == "female"


def test_projects_saved_with_the_old_clone_voice_are_repaired(manager, sample, tmp_path):
    prof = cv.add_clone("me", sample, cv.MALE, manager=manager)
    p = make_project()
    old = {"engine": "clone", "voice_id": prof["id"], "label": "me", "gender": "male"}
    p.settings["default_voice"] = dict(old)
    p.segments[0].voice = dict(old)
    fixed = cv.repair_project(p, manager.get_all())
    assert heard(fixed, tmp_path) == ("custom", prof["file_path"])
    assert fixed.settings["default_voice"]["engine"] == "voxcpm" and p.settings["default_voice"] == old
    assert cv.repair_project(fixed, manager.get_all()) is fixed


def test_a_deleted_clone_is_an_error_and_not_another_voice():
    fixed = cv.resolve({"engine": "clone", "voice_id": "gone", "label": "x"}, [])
    assert fixed["engine"] == "voxcpm" and fixed["ref_path"] == ""


def test_a_moved_sample_is_found_and_keeps_its_takes(manager, sample):
    prof = cv.add_clone("me", sample, cv.MALE, manager=manager)
    voice = cv.voice_for(prof)
    moved = cv.resolve(dict(voice, ref_path="/old/place/me.mp3"), manager.get_all())
    assert moved == voice                                    # same content, same take hashes


def test_a_standard_voice_is_left_alone():
    p = make_project()
    assert cv.repair_project(p, []) is p


def test_the_sound_of_a_video_becomes_the_sample(manager, media):
    prof = cv.add_clone("from video", str(media["clip_16x9"]), cv.MALE, manager=manager)
    assert prof["file_path"].endswith(".wav") and takes.wav_duration_us(prof["file_path"]) > 0


def test_the_default_clone_for_new_projects(manager, sample):
    prof = cv.add_clone("me", sample, cv.MALE, manager=manager)
    config = {"default_voice": "cloned", "cloned_voice_path": prof["file_path"]}
    assert cv.default_clone(config, manager.get_all())["id"] == prof["id"]
    assert cv.default_clone({"default_voice": "piseth"}, manager.get_all()) is None
    assert cv.default_clone(config, []) is None


# ------------------------------------------------------------------ profile list
def test_two_processes_keep_each_others_voices(voice_files, sample):
    a, b = vm.VoiceManager(), vm.VoiceManager()
    first = a.add_voice("one", sample)
    second = b.add_voice("two", sample)
    assert {p["id"] for p in a.get_all()} == {first["id"], second["id"]}
    assert first["is_default"] and not second["is_default"]
    a.delete_voice(first["id"])
    assert [p["id"] for p in b.get_all()] == [second["id"]] and b.get_all()[0]["is_default"]


def test_a_damaged_list_is_kept_for_repair(voice_files, sample):
    vm.VOICE_PROFILES_FILE.write_text("[{", encoding="utf-8")
    m = vm.VoiceManager()
    m.add_voice("new", sample)
    assert (voice_files / "voice_profiles.damaged.json").read_text(encoding="utf-8") == "[{"
    assert [p["name"] for p in json.loads(vm.VOICE_PROFILES_FILE.read_text(encoding="utf-8"))] == ["new"]
