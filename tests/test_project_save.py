"""Phase 0a-8: projects keep the speed, voice id and pitch they were made with (bug F14: speed was
never passed, so every project said 1.0), and projects.json is written atomically."""
import json

import pytest

from src.core import project_manager as pm_module


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(pm_module, "PROJECTS_DATA_FILE", tmp_path / "projects.json")
    return pm_module.ProjectManager()


def _reload(manager):
    return json.loads(manager.data_file.read_text(encoding="utf-8"))


def test_saved_record_keeps_speed_voice_id_and_pitch(manager):
    rec = manager.save_project("t", "/v.mp4", [], voice="ពិសិដ្ឋ (Piseth - ប្រុស)", speed=1.12,
                               voice_id="piseth", pitch="+2Hz", duration=10.0)
    stored = _reload(manager)[0]
    assert (stored["speed"], stored["voice_id"], stored["pitch"]) == (1.12, "piseth", "+2Hz")
    assert stored["id"] == rec["id"]


def test_update_by_video_path_keeps_the_new_values(manager):
    manager.save_project("t", "/v.mp4", [], speed=1.0, voice_id="piseth", pitch="+0Hz", duration=10.0)
    manager.save_project("t", "/v.mp4", [], speed=1.25, voice_id="voice_abc", pitch="-2Hz", duration=10.5)
    stored = _reload(manager)
    assert len(stored) == 1
    assert (stored[0]["speed"], stored[0]["voice_id"], stored[0]["pitch"]) == (1.25, "voice_abc", "-2Hz")


def test_crash_while_writing_leaves_the_old_file_intact(manager, monkeypatch):
    manager.save_project("first", "/a.mp4", [{"start": "00:00", "end": "00:02", "text": "ក"}], duration=5.0)
    before = manager.data_file.read_bytes()

    def crash(obj, fp, **kwargs):
        fp.write('[{"id": "half-writ')
        raise OSError("disk full")

    monkeypatch.setattr(pm_module.json, "dump", crash)
    manager.save_project("second", "/b.mp4", [], duration=7.0)
    monkeypatch.undo()

    assert manager.data_file.read_bytes() == before
    assert not list(manager.data_file.parent.glob("*.tmp"))


def test_crash_between_write_and_replace_leaves_the_old_file_intact(manager, monkeypatch):
    manager.save_project("first", "/a.mp4", [], duration=5.0)
    before = manager.data_file.read_bytes()
    monkeypatch.setattr(pm_module.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("power cut")))
    manager.save_project("second", "/b.mp4", [], duration=7.0)
    monkeypatch.undo()
    assert manager.data_file.read_bytes() == before


def test_effective_voice_params_match_the_tone_preset():
    from src.core.constants import NARRATION_TONE_PRESETS
    from src.utils.script_utils import effective_voice_params

    tone, preset = next(iter(NARRATION_TONE_PRESETS.items()))
    speed, pitch = effective_voice_params(tone, 1.1)
    assert speed == pytest.approx(1.1 * float(preset.get("rate_mult", 1.0)))
    assert pitch == str(preset.get("pitch", "+0Hz"))
    assert effective_voice_params("no such tone", 1.2) == (1.2, "+0Hz")


class _Combo:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


@pytest.mark.parametrize("mode, std, clone, expected", [
    ("សំឡេងស្តង់ដារ", "ពិសិដ្ឋ (Piseth - ប្រុស)", "", "piseth"),
    ("សំឡេងស្តង់ដារ", "ស្រីមុំ (Sreymom - ស្រី)", "", "sreymom"),
    ("សំឡេង Clone ផ្ទាល់ខ្លួន", "", "សំឡេង Clone: Dara", "voice_123_dara"),
    ("សំឡេង Clone ផ្ទាល់ខ្លួន", "", "សំឡេង Clone: Unknown", "custom"),
])
def test_selected_voice_id(mode, std, clone, expected, monkeypatch):
    from types import SimpleNamespace
    from src.ui.components import studio_tab

    monkeypatch.setattr(studio_tab.voice_manager, "get_all",
                        lambda *a, **k: [{"id": "voice_123_dara", "name": "Dara"}])
    fake = SimpleNamespace(seg_voice_mode=_Combo(mode), combo_std_voice=_Combo(std), combo_clone_voice=_Combo(clone))
    assert studio_tab.StudioTab._selected_voice_id(fake) == expected
