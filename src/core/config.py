import copy
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional
from src.core import atomic
from src.core.constants import CONFIG_FILE_PATH, OUTPUT_DIR, DEFAULT_GEMINI_MODEL, DEFAULT_VOCPM_API_URL
from src.core.paths import IS_PORTABLE, LEGACY_ROOT_DIR, is_inside_app_dir
from src.core.logger import app_logger

DEFAULT_CONFIG: Dict[str, Any] = {
    "gemini_api_key": "",
    "gemini_model": DEFAULT_GEMINI_MODEL,
    "vocpm_api_key": "",
    "vocpm_api_url": DEFAULT_VOCPM_API_URL,
    "default_voice": "piseth",  # "piseth" or "sreymom"
    "speech_speed": 1.06,
    "bg_audio_volume": 0.15,
    "keep_original_audio": True,
    "hw_accel": "auto",         # "auto" (NVENC/QSV/AMF -> CPU) or "cpu"
    "voxcpm_steps": 8,          # 6=Fast, 8=Balanced, 12=High Quality
    "tts_cache_enabled": True,
    "ui_theme_preset": "Liquid Glass Sapphire",
    "ui_custom_colors": {},
    "sidebar_collapsed": False,
    "studio_pane_mode": "balance",
    "studio_voice_mode": "សំឡេងស្តង់ដារ (ពិសិដ្ឋ & ស្រីមុំ)",
    "studio_std_voice": "ពិសិដ្ឋ (Piseth - ប្រុស)",
    "studio_clone_voice": "",
    "studio_tone": "",
    "studio_burn_sub": True,
    "studio_export_srt": False,
    "studio_sub_box": False,
    "studio_karaoke_sub": True,
    "studio_sub_color": "ពណ៌លឿង (Yellow Highlight)",
    "studio_sub_size": "មធ្យម (36px)",
    "studio_sub_pos": "ខាងក្រោម (Bottom)",
    "studio_vdo_quality": "ច្បាស់ដើម (Original)",
    "studio_aspect_ratio": "រក្សាទំហំដើម (Original)",
    "studio_voice_boost": "ធម្មតា (100%)",
    "studio_monitor_expanded": False,
    "studio_card2_open": True,
    "studio_card3_open": True,
    "studio_card4_open": True,
    "last_export_dir": "",
    "editor_qt_beta": True,     # Studio opens the Qt editor (needs PySide6); off = Classic Studio
    "editor_cutover": True,     # the P5-5 cut-over turned editor_qt_beta on once (see load)
    "output_dir": str(OUTPUT_DIR)
}

def apply_editor_cutover(config: Dict[str, Any]) -> bool:
    """End of Phase 5: the Qt editor becomes the Studio. Configs saved before it hold
    `editor_qt_beta: False` (the Settings page wrote the key on every save while the editor
    was an opt-in beta), so the flag is turned on once; a user who turns it off afterwards
    keeps Classic Studio. True when the config changed."""
    if config.get("editor_cutover"):
        return False
    config["editor_qt_beta"] = True
    config["editor_cutover"] = True
    return True


_MISSING = object()


class ConfigManager:
    """Manages application configuration, reading and writing to config.json.

    The CTk app and the Qt app may run together on the same file, so a save writes only the
    keys changed here since the last load or save and takes every other key from the file."""
    
    def __init__(self):
        self._config: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self._base: Dict[str, Any] = copy.deepcopy(self._config)     # as of the last load or save
        self.load()

    def load(self) -> Dict[str, Any]:
        if CONFIG_FILE_PATH.exists():
            try:
                with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    self._config.update(loaded)
                self._base = copy.deepcopy(self._config)
                if apply_editor_cutover(self._config):
                    self.save()
                app_logger.debug("Configuration loaded successfully from config.json")
            except Exception as e:
                app_logger.error(f"Failed to load config.json: {e}. Using defaults.")
        else:
            self.save()
        return self._config

    def save(self, new_data: Dict[str, Any] = None) -> bool:
        if new_data:
            self._config.update(new_data)
        try:
            for key, value in (self._read_file() or {}).items():
                if self._config.get(key, _MISSING) == self._base.get(key, _MISSING):
                    self._config[key] = value                        # not changed here
            atomic.atomic_write_json(CONFIG_FILE_PATH, self._config, indent=4)
            self._base = copy.deepcopy(self._config)
            app_logger.info("Configuration saved successfully.")
            return True
        except Exception as e:
            app_logger.error(f"Failed to save configuration: {e}")
            return False

    @staticmethod
    def _read_file() -> Optional[Dict[str, Any]]:
        try:
            data = json.loads(CONFIG_FILE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def get_output_dir(self) -> Path:
        """Absolute folder for generated audio/video. Never relative to the CWD (which is "/"
        for a Finder-launched .app) and never inside the read-only program folder."""
        raw = str(self._config.get("output_dir") or "").strip()
        if not raw:
            return OUTPUT_DIR
        p = Path(os.path.expanduser(raw))
        if not p.is_absolute():
            # Old configs stored "output" relative to the project/executable folder
            p = LEGACY_ROOT_DIR / p
        if not IS_PORTABLE and is_inside_app_dir(p):
            app_logger.warning(f"output_dir '{p}' is inside the program folder; using {OUTPUT_DIR}")
            self._config["output_dir"] = str(OUTPUT_DIR)
            self.save()  # persist the correction so it happens only once
            return OUTPUT_DIR
        return p

    def get(self, key: str, default: Any = None) -> Any:
        return self._config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._config[key] = value

    @property
    def config(self) -> Dict[str, Any]:
        return self._config

config_manager = ConfigManager()
