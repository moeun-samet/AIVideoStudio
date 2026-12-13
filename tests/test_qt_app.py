"""T-Q1: the Qt editor process boots with or without a project, takes the project lock,
refuses a project another editor has open, and the CTk launcher builds the right command."""
import json
import os
import subprocess
import sys
import time

import pytest

pytest.importorskip("PySide6")

from src.core import project_store as ps  # noqa: E402
from src.ui_qt import app as qt_app  # noqa: E402
from src.ui_qt.editor_window import window_title  # noqa: E402
from src.ui_qt.document import NEW_TITLE  # noqa: E402
from src.utils import editor_launch  # noqa: E402
from tests.conftest import ROOT  # noqa: E402
from tests.test_timeline import make_project  # noqa: E402


@pytest.fixture(autouse=True)
def tmp_prefs(tmp_path, monkeypatch):
    from src.ui_qt import prefs as prefs_mod
    monkeypatch.setattr(prefs_mod, "prefs_path", lambda: tmp_path / "editor_prefs.json")


@pytest.fixture
def store(tmp_path):
    return ps.ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")


def no_migrate(project_id, store):
    pass


class Errors:
    def __init__(self):
        self.shown = []

    def __call__(self, title, text):
        self.shown.append((title, text))


def boot(argv, store, qtbot, migrate=no_migrate):
    errors = Errors()
    code, window, session = qt_app.run_editor(argv, store=store, show_error=errors,
                                              migrate=migrate, exec_app=False)
    if window is not None:
        qtbot.addWidget(window)
    return code, window, session, errors


@pytest.mark.parametrize("argv,project", [
    (["--editor"], None),
    ([], None),
    (["--editor", "--project", "proj_1"], "proj_1"),
    (["--project=proj_2", "--editor"], "proj_2"),
])
def test_parse_editor_args(argv, project):
    assert qt_app.parse_editor_args(argv).project_id == project


@pytest.mark.parametrize("argv", [["--project"], ["--project", "--editor"], ["--project", "--bogus"], ["--project="], ["--bogus"]])
def test_bad_arguments_are_refused(argv):
    with pytest.raises(qt_app.UsageError):
        qt_app.parse_editor_args(argv)


def test_bad_arguments_exit_with_usage(store, capsys):
    code, window, session = qt_app.run_editor(["--editor", "--nope"], store=store, exec_app=False)
    assert (code, window, session) == (qt_app.EXIT_USAGE, None, None)
    assert "usage:" in capsys.readouterr().err


def test_boots_without_a_project(store, qtbot):
    code, window, session, errors = boot(["--editor"], store, qtbot)
    assert code == qt_app.EXIT_OK and not errors.shown
    assert window.isVisible()
    assert window.windowTitle() == window_title(NEW_TITLE)          # a new, unsaved project
    assert session.project is None
    assert store.list_ids() == []


def test_opening_a_project_takes_its_lock_until_the_window_closes(store, qtbot):
    p = make_project()
    p.title = "វីដេអូសាកល្បង"
    store.save(p)
    calls = []
    code, window, session, errors = boot(["--editor", "--project", p.id], store, qtbot,
                                         migrate=lambda pid, st: calls.append(pid))
    assert code == qt_app.EXIT_OK and not errors.shown
    assert calls == [p.id]                                  # migration checked first
    assert session.project.id == p.id and session.load_source == "main"
    assert window.windowTitle().startswith("វីដេអូសាកល្បង - ")
    assert store.lock_owner(p.id)["pid"] == os.getpid()
    window.close()
    assert not store.lock_path(p.id).exists()


def test_a_project_open_in_another_editor_is_refused(store, qtbot):
    p = make_project()
    store.save(p)
    other = {"pid": 4242, "host": "another-machine", "created_at": time.time()}
    store.lock_path(p.id).write_text(json.dumps(other), "utf-8")
    code, window, session, errors = boot(["--editor", "--project", p.id], store, qtbot)
    assert code == qt_app.EXIT_LOCKED and window is None
    assert len(errors.shown) == 1
    title, text = errors.shown[0]
    assert title == qt_app.LOCKED_TITLE and "4242" in text and "another-machine" in text
    assert json.loads(store.lock_path(p.id).read_text("utf-8")) == other    # untouched


def test_a_missing_project_is_reported(store, qtbot):
    code, window, session, errors = boot(["--editor", "--project", "proj_missing"], store, qtbot)
    assert code == qt_app.EXIT_MISSING and window is None
    assert len(errors.shown) == 1 and "proj_missing" in errors.shown[0][1]
    assert not store.lock_path("proj_missing").exists()


def test_an_unreadable_project_releases_the_lock(store, qtbot):
    p = make_project()
    store.save(p)
    d = store.project_dir(p.id)
    for name in os.listdir(d):
        if name.endswith(".json") or name.endswith(".bak"):
            (d / name).write_text("{broken", "utf-8")
    code, window, session, errors = boot(["--editor", "--project", p.id], store, qtbot)
    assert code == qt_app.EXIT_MISSING and window is None
    assert not store.lock_path(p.id).exists()


def test_main_routes_editor_arguments_to_the_qt_app():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-B", str(ROOT / "main.py"), "--editor", "--nope"],
                       capture_output=True, text=True, timeout=120, env=env, cwd=str(ROOT))
    assert r.returncode == qt_app.EXIT_USAGE, r.stderr
    assert "usage: AIVideoStudio --editor" in r.stderr


# ------------------------------------------------------------------ CTk side


@pytest.mark.parametrize("flag,qt,expected", [
    (False, True, False), (True, False, False), (True, True, True), (None, True, False)])
def test_beta_buttons_need_the_flag_and_pyside6(flag, qt, expected):
    config = {} if flag is None else {"editor_qt_beta": flag}
    assert editor_launch.editor_beta_enabled(config, qt=qt) is expected


def test_flag_is_off_by_default():
    from src.core.config import DEFAULT_CONFIG
    assert DEFAULT_CONFIG["editor_qt_beta"] is False


def test_editor_argv_for_source_and_frozen_runs():
    assert editor_launch.editor_argv("proj_1", frozen=True, executable="/app/AIVideoStudio") == \
        ["/app/AIVideoStudio", "--editor", "--project", "proj_1"]
    argv = editor_launch.editor_argv(None, frozen=False, executable="/py", main_script=ROOT / "main.py")
    assert argv == ["/py", str(ROOT / "main.py"), "--editor"]


def test_launch_editor_starts_a_detached_process():
    seen = {}

    def popen(argv, **kw):
        seen.update(argv=argv, **kw)
        return "proc"

    assert editor_launch.launch_editor("proj_9", popen=popen) == "proc"
    assert seen["argv"][-3:] == ["--editor", "--project", "proj_9"]
    assert seen["stdin"] == seen["stdout"] == seen["stderr"] == subprocess.DEVNULL
    if sys.platform == "win32":
        assert seen["creationflags"] & subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        assert seen["start_new_session"] is True
