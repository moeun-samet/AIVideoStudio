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


def test_flag_is_on_by_default_after_the_cut_over():
    from src.core.config import DEFAULT_CONFIG
    assert DEFAULT_CONFIG["editor_qt_beta"] is True and DEFAULT_CONFIG["editor_cutover"] is True


def test_cut_over_turns_the_editor_on_once():
    from src.core.config import apply_editor_cutover
    old = {"editor_qt_beta": False}                     # saved by the Settings page during the beta
    assert apply_editor_cutover(old) is True
    assert old == {"editor_qt_beta": True, "editor_cutover": True}
    chose_classic = {"editor_qt_beta": False, "editor_cutover": True}
    assert apply_editor_cutover(chose_classic) is False
    assert chose_classic["editor_qt_beta"] is False     # Classic Studio stays when chosen afterwards


class _Proc:
    def __init__(self):
        self.code = None

    def poll(self):
        return self.code


def test_studio_reuses_the_running_new_project_editor(monkeypatch):
    monkeypatch.setattr(editor_launch, "_new_editor", None)
    started = []

    def popen(argv, **kw):
        started.append(argv)
        return _Proc()

    first = editor_launch.open_studio(popen=popen)
    assert editor_launch.open_studio(popen=popen) is first and len(started) == 1
    first.code = 0                                      # closed: Studio starts a new one
    assert editor_launch.open_studio(popen=popen) is not first and len(started) == 2
    editor_launch.open_studio("proj_3", popen=popen)    # a project always gets its own editor
    editor_launch.open_studio("proj_3", popen=popen)
    assert [a[-1] for a in started[2:]] == ["proj_3", "proj_3"] and len(started) == 4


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


# ------------------------------------------------------------------ CTk routing (P5-5 cut-over)
class _Sidebar:
    def __init__(self):
        self.active = None

    def set_active(self, tid):
        self.active = tid


def _window(qt_on, launch_ok=True):
    """A MainWindow without Tk: only the attributes the routing reads."""
    from types import SimpleNamespace
    from src.ui import main_window as mw
    w = SimpleNamespace(sidebar=_Sidebar(), switched=[], opened=[], classic=[])
    w.tab_studio, w._tab_clone, w._tab_library, w._tab_guide, w._tab_settings = "S", None, "L", None, None
    w.current_tab = "L"
    w._qt_studio = lambda: qt_on
    w._switch_tab = lambda tid: w.switched.append(tid)

    def open_qt(pid=None):
        w.opened.append(pid)
        return launch_ok
    w._open_qt_studio = open_qt
    w._open_classic_studio = lambda d: w.classic.append(d)
    w._current_tab_id = lambda: mw.MainWindow._current_tab_id(w)
    return w, mw.MainWindow


def test_studio_opens_the_qt_editor_and_the_window_stays_put():
    w, MW = _window(qt_on=True)
    MW._navigate(w, "studio")
    assert w.opened == [None] and w.switched == [] and w.sidebar.active == "library"
    MW._handle_new_project(w)                           # the sidebar's New project: editor already open
    assert w.switched == []
    MW._handle_edit_project(w, {"id": "proj_7"})
    assert w.opened == [None, "proj_7"] and w.classic == []


def test_classic_studio_when_the_editor_is_off_or_fails():
    w, MW = _window(qt_on=False)
    MW._navigate(w, "studio")
    assert w.opened == [] and w.switched == ["studio"] and w.sidebar.active == "studio"
    MW._handle_edit_project(w, {"id": "proj_7"})
    assert w.classic == [{"id": "proj_7"}]
    w, MW = _window(qt_on=True, launch_ok=False)
    MW._navigate(w, "studio")
    assert w.opened == [None] and w.switched == ["studio"]
    MW._handle_edit_project(w, {"id": "proj_8"})
    assert w.classic == [{"id": "proj_8"}]
