"""
Third-party notices shipped with the app, for Settings > About > Licences.

packaging/make_notices.py writes them at build time to build/licenses/, and the PyInstaller
spec bundles that folder as `licenses` (frozen: BUNDLE_DIR/licenses). From source they exist
only after running `python packaging/make_notices.py`.
"""
import json
from pathlib import Path
from typing import Optional

from src.core import paths

GENERATE_HINT = "python packaging/make_notices.py"


def licences_dir() -> Path:
    if paths.IS_FROZEN:
        return paths.resource_path("licenses")
    return paths.BUNDLE_DIR / "build" / "licenses"


def load_notices(base: Optional[Path] = None) -> Optional[dict]:
    """The notices.json data, or None when it is missing or unreadable."""
    base = base or licences_dir()
    try:
        data = json.loads((base / "notices.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("components"), list):
        return None
    return data


def read_component_text(component: dict, base: Optional[Path] = None) -> str:
    """Full licence text of one component (empty when missing; never reads outside `base`)."""
    base = (base or licences_dir()).resolve()
    rel = str(component.get("text_file") or "")
    if not rel:
        return ""
    path = (base / rel).resolve()
    if base not in path.parents:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
