"""
Starting the Qt editor from the CustomTkinter app.

The editor is a separate process of the same executable (`AIVideoStudio --editor
[--project <id>]`); Tk and Qt never share a process. This module imports neither.
When the `editor_qt_beta` setting is on (the default since the Phase 5 cut-over) and PySide6
is installed, the sidebar's Studio and the Library's Edit open the Qt editor; with it off, or
without PySide6, they open Classic Studio, which stays for one release.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, List, Mapping, Optional

from src.core.paths import IS_FROZEN

BETA_FLAG = "editor_qt_beta"
MAIN_SCRIPT = Path(__file__).resolve().parent.parent.parent / "main.py"


def qt_available() -> bool:
    """True when PySide6 can be imported (it is not bundled in release builds yet)."""
    try:
        return importlib.util.find_spec("PySide6") is not None
    except (ImportError, ValueError):
        return False


def editor_beta_enabled(config: Mapping[str, Any], qt: Optional[bool] = None) -> bool:
    if not bool(config.get(BETA_FLAG, False)):
        return False
    return qt_available() if qt is None else qt


def editor_argv(project_id: Optional[str] = None, frozen: bool = IS_FROZEN,
                executable: str = sys.executable, main_script: Path = MAIN_SCRIPT) -> List[str]:
    argv = [executable] if frozen else [executable, str(main_script)]
    argv.append("--editor")
    if project_id:
        argv += ["--project", project_id]
    return argv


def _detached_kwargs() -> dict:
    # Own process group, so closing the CTk app does not take the editor with it.
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def launch_editor(project_id: Optional[str] = None,
                  popen: Callable[..., Any] = subprocess.Popen) -> Any:
    """Start the editor process and return its Popen; it runs on after this call returns."""
    return popen(editor_argv(project_id), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, close_fds=True, **_detached_kwargs())


_new_editor: Any = None   # the editor started without a project, while it runs


def open_studio(project_id: Optional[str] = None,
                popen: Callable[..., Any] = subprocess.Popen) -> Any:
    """Studio in the Qt editor. A project opens in its own editor (its `.lock` refuses a
    second one); Studio without a project reuses the new-project editor while it is still
    running instead of starting another."""
    global _new_editor
    if project_id:
        return launch_editor(project_id, popen=popen)
    running = _new_editor is not None and getattr(_new_editor, "poll", lambda: 0)() is None
    if not running:
        _new_editor = launch_editor(None, popen=popen)
    return _new_editor
