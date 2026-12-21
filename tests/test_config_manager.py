"""config.json is shared by the CTk app and the Qt app: a save writes what changed here and
keeps what the other process saved meanwhile."""
import json

from src.core.config import DEFAULT_CONFIG, ConfigManager


def on_disk(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_save_keeps_the_other_process_changes(config_file):
    ctk, qt = ConfigManager(), ConfigManager()
    qt.save({"gemini_api_key": "from-qt"})
    ctk.set("sidebar_collapsed", True)                 # the CTk app saves its older copy later
    assert ctk.save()
    assert on_disk(config_file)["gemini_api_key"] == "from-qt"
    assert on_disk(config_file)["sidebar_collapsed"] is True
    assert ctk.get("gemini_api_key") == "from-qt"      # and now knows the key


def test_the_last_save_wins_for_the_same_key(config_file):
    a, b = ConfigManager(), ConfigManager()
    a.save({"voxcpm_steps": 6})
    b.save({"voxcpm_steps": 12})
    assert on_disk(config_file)["voxcpm_steps"] == 12


def test_a_change_inside_a_value_is_saved(config_file):
    m = ConfigManager()
    m.config["ui_custom_colors"]["accent"] = "#112233"
    m.save()
    assert on_disk(config_file)["ui_custom_colors"] == {"accent": "#112233"}
    assert DEFAULT_CONFIG["ui_custom_colors"] == {}


def test_a_file_that_was_unreadable_at_the_start_keeps_its_keys(config_file):
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text("{", encoding="utf-8")      # e.g. half written by an old version
    m = ConfigManager()
    config_file.write_text(json.dumps({"groq_api_key": "k", "editor_cutover": True}), encoding="utf-8")
    m.save({"hw_accel": "cpu"})
    assert on_disk(config_file)["groq_api_key"] == "k" and on_disk(config_file)["hw_accel"] == "cpu"
