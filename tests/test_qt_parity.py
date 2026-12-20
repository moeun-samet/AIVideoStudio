"""P5-5: the CTk Studio features the editor lacked before the cut-over (parity checklist,
docs/editor-redesign/PARITY_CHECKLIST.md): the project category, the narration level (voice
boost) and the logs folder."""
import pytest

pytest.importorskip("PySide6")

from src.core import timeline as T  # noqa: E402
from src.core.project_store import ProjectStore  # noqa: E402
from src.services import narration_mixer  # noqa: E402,F401
from tests import timeline_fixture as F  # noqa: E402
from tests.test_qt_timeline import make_window, tmp_prefs  # noqa: E402,F401  (prefs in tmp)


def test_category_and_voice_boost_ops():
    p = T.new_project("x")
    assert T.set_category(p, "Tutorial").category == "Tutorial"
    assert T.set_category(p, "My old shelf").category == "My old shelf"
    with pytest.raises(T.TimelineError):
        T.set_category(p, " ")
    assert T.set_voice_boost(p, 1.25).export["voice_boost"] == 1.25
    with pytest.raises(T.TimelineError):
        T.set_voice_boost(p, 2.0)
    assert p.category == "General" and "voice_boost" not in p.export     # pure


@pytest.fixture
def win(qapp, qtbot, tmp_path):
    store = ProjectStore(tmp_path / "projects", tmp_path / "projects.json")
    return make_window(qapp, qtbot, store, F.design_project())


def test_project_inspector_sets_category_and_voice_level(win, qapp):
    insp = win.project_inspector
    assert insp.category.currentData() == "General" and insp.voice_boost.currentData() == 1.0
    insp.category.setCurrentIndex(insp.category.findData("Education"))
    insp.category.activated.emit(insp.category.currentIndex())
    assert win.doc.project.category == "Education"
    insp.voice_boost.setCurrentIndex(insp.voice_boost.findData(1.5))
    insp.voice_boost.activated.emit(insp.voice_boost.currentIndex())
    assert win.doc.project.export["voice_boost"] == 1.5
    win.doc.undo()
    qapp.processEvents()
    assert insp.voice_boost.currentData() == 1.0                         # the inspector follows undo
    win.doc.undo()
    qapp.processEvents()
    assert insp.category.currentData() == "General"


def test_a_category_from_an_older_library_is_shown(win, qapp):
    win.doc.do(T.set_category, "Recipes", label="c")
    qapp.processEvents()
    assert win.project_inspector.category.currentText() == "Recipes"


def test_settings_opens_the_logs_folder(win, monkeypatch, tmp_path):
    from src.core import paths
    monkeypatch.setattr(paths, "LOGS_DIR", tmp_path / "logs")
    opened = []
    assert win._open_logs(opener=opened.append) == tmp_path / "logs"
    assert opened == [str(tmp_path / "logs")] and (tmp_path / "logs").is_dir()
    seen = []
    monkeypatch.setattr(win, "_open_logs", lambda: seen.append(1))
    win.settings_panel.logsRequested.disconnect()
    win.settings_panel.logsRequested.connect(win._open_logs)
    win.settings_panel.open_logs_btn.click()
    assert seen == [1]
