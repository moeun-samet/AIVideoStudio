"""editor_prefs.json in the user data folder: the editor's own UI state (splitter sizes, the
selected rail panel). The Qt process reads config.json but writes only this file."""
import json
from pathlib import Path
from typing import Any, Dict, Optional

from src.core import atomic
from src.core.logger import app_logger

PREFS_NAME = "editor_prefs.json"


def prefs_path() -> Path:
    from src.core.paths import DATA_DIR
    return DATA_DIR / PREFS_NAME


class EditorPrefs:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else prefs_path()
        self.data: Dict[str, Any] = {}
        try:
            loaded = json.loads(self.path.read_text("utf-8"))
            if isinstance(loaded, dict):
                self.data = loaded
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            app_logger.warning(f"Ignoring unreadable {self.path.name}: {exc}")

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    def save(self) -> None:
        try:
            atomic.atomic_write_bytes(self.path, (json.dumps(self.data, indent=2) + "\n").encode("utf-8"))
        except OSError as exc:
            app_logger.warning(f"Could not save {self.path.name}: {exc}")
