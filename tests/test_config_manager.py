"""config.json may be shared by two copies of the app: a save writes what changed here and
keeps what the other process saved meanwhile."""
import json

from src.core.config import DEFAULT_CONFIG, ConfigManager


def on_disk(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_save_keeps_the_other_process_changes(config_file):
    old, new = ConfigManager(), ConfigManager()
    new.save({"gemini_api_key": "from-new"})
    old.set("studio_sub_box", True)                 # saves its older copy later
    assert old.save()
    assert on_disk(config_file)["gemini_api_key"] == "from-new"
    assert on_disk(config_file)["studio_sub_box"] is True
    assert old.get("gemini_api_key") == "from-new"      # and now knows the key


def test_the_last_save_wins_for_the_same_key(config_file):
    a, b = ConfigManager(), ConfigManager()
    a.save({"voxcpm_steps": 6})
    b.save({"voxcpm_steps": 12})
    assert on_disk(config_file)["voxcpm_steps"] == 12


def test_a_change_inside_a_value_is_saved(config_file):
    m = ConfigManager()
    m.save({"window": {"w": 1}})
    m.config["window"]["w"] = 2
    m.save()
    assert on_disk(config_file)["window"] == {"w": 2}


def test_keys_of_the_removed_ui_do_no_harm(config_file):
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(json.dumps({"editor_qt_beta": False, "sidebar_collapsed": True, "groq_api_key": "k"}),
                           encoding="utf-8")
    m = ConfigManager()
    assert m.get("groq_api_key") == "k" and m.save()
    assert on_disk(config_file)["groq_api_key"] == "k"
    assert "editor_qt_beta" not in DEFAULT_CONFIG


def test_a_file_that_was_unreadable_at_the_start_keeps_its_keys(config_file):
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text("{", encoding="utf-8")      # e.g. half written by an old version
    m = ConfigManager()
    config_file.write_text(json.dumps({"groq_api_key": "k", "other": True}), encoding="utf-8")
    m.save({"hw_accel": "cpu"})
    assert on_disk(config_file)["groq_api_key"] == "k" and on_disk(config_file)["hw_accel"] == "cpu"
