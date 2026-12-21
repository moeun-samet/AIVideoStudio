"""P6a-2: the Settings page on Home and in the editor: saved to config.json, key checks, export
folder, clone engine install shared by both, storage that leaves open projects alone, theme."""
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from src.core import config as cfg_mod  # noqa: E402
from src.core import library as L  # noqa: E402
from src.services import api_keys, storage_cleaner  # noqa: E402
from src.ui_qt import editor_window as EW  # noqa: E402
from src.ui_qt import engine_install, settings_controller as SC  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.home.settings_page import SettingsPage  # noqa: E402
from src.ui_qt.home.window import HomeWindow  # noqa: E402
from src.ui_qt.prefs import EditorPrefs  # noqa: E402
from src.ui_qt.theme import qss, tokens  # noqa: E402
from tests.test_library import lock_elsewhere, record, write_index  # noqa: E402
from tests.test_qt_shell import store, sync_async, tmp_prefs  # noqa: E402,F401


class FakeInstaller:
    def __init__(self, on_progress, on_log):
        self.progress, self.log, self.cancelled = on_progress, on_log, False

    def install(self):
        return True

    def cancel(self):
        self.cancelled = True


class Rig:
    """The Settings page with its background work, network, installer and questions faked."""

    def __init__(self, store, tmp_path):
        self.store, self.answer, self.asked, self.checked, self.jobs = store, True, [], [], []
        self.key_error, self.uninstalled = None, []
        self.install = engine_install.EngineInstall(self._make, run_async=lambda *job: self.jobs.append(job))
        self.prefs = lambda: EditorPrefs(tmp_path / "theme.json")
        self.errors = []

    def _make(self, on_progress, on_log):
        self.installer = FakeInstaller(on_progress, on_log)
        return self.installer

    def _check(self, provider, key):
        self.checked.append((provider, key))
        if self.key_error:
            raise api_keys.KeyCheckError(self.key_error)

    def _ask(self, title, text):
        self.asked.append(title)
        return self.answer

    def _uninstall(self):
        self.uninstalled.append(1)
        return True

    def page(self):
        page = SettingsPage(self.store, confirm=self._ask, prefs=self.prefs, install=self.install,
                            uninstall=self._uninstall, run_async=sync_async, check_key=self._check)
        page.message.connect(lambda kind, text: self.errors.append(text))
        return page


@pytest.fixture
def rig(qapp, store, tmp_path):                              # noqa: F811
    return Rig(store, tmp_path)


@pytest.fixture
def page(rig, qtbot):
    p = rig.page()
    qtbot.addWidget(p)
    return p


def saved(config_file):
    return json.loads(config_file.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ config.json
def test_api_keys_reach_config_json(page, config_file):
    page.panel.gemini_input.setText(" g-key ")
    page.panel.groq_input.setText("q-key")
    page.panel.save_keys_btn.click()
    assert saved(config_file)["gemini_api_key"] == "g-key" and saved(config_file)["groq_api_key"] == "q-key"
    assert page.panel.keys_status.text() == SC.KEYS_SAVED


def test_api_keys_saved_in_the_editor_reach_config_json(qtbot, store, config_file, tmp_prefs):   # noqa: F811
    win = EW.EditorWindow(EditorSession(store), config={}, prefs=EditorPrefs(tmp_prefs))
    qtbot.addWidget(win)
    win.settings_panel.gemini_input.setText("g-key")
    win.settings_panel.save_keys_btn.click()
    assert saved(config_file)["gemini_api_key"] == "g-key"
    assert win.config["gemini_api_key"] == "g-key"           # used by the next generation


def test_a_failed_save_is_reported(page, rig, monkeypatch):
    monkeypatch.setattr(cfg_mod.config_manager, "save", lambda values=None: False)
    page.panel.save_keys_btn.click()
    assert page.panel.keys_status.text() == SC.SAVE_FAILED and rig.errors == [SC.SAVE_FAILED]


def test_general_options_are_saved_and_shown_again(page, rig, config_file, qtbot):
    page.panel.encoder_seg.button("cpu").click()
    page.panel.steps_seg.button("12").click()
    page.panel.tts_cache_chk.click()
    page.panel.auto_clean_chk.click()
    data = saved(config_file)
    assert (data["hw_accel"], data["voxcpm_steps"], data["tts_cache_enabled"], data["auto_clean_temp"]) == (
        "cpu", 12, False, False)
    again = rig.page()
    qtbot.addWidget(again)
    assert again.panel.encoder_seg.value() == "cpu" and again.panel.steps_seg.value() == "12"
    assert not again.panel.tts_cache_chk.isChecked() and not again.panel.auto_clean_chk.isChecked()


def test_a_key_being_typed_survives_a_refresh(page):
    page.panel.groq_input.insert("half")                     # typed: not setText
    page.refresh()
    assert page.panel.groq_input.text() == "half"


# ------------------------------------------------------------------ keys
def test_the_key_in_the_field_is_checked(page, rig):
    page.panel.gemini_input.setText("typed")
    page.panel.gemini_test.click()
    assert rig.checked == [(api_keys.GEMINI, "typed")]
    assert page.panel.keys_status.text() == SC.KEY_OK.format(name="Gemini") and page.panel.gemini_test.isEnabled()
    rig.key_error = api_keys.BAD_KEY
    page.panel.groq_input.setText("bad")
    page.panel.groq_test.click()
    assert page.panel.keys_status.text() == f"Groq: {api_keys.BAD_KEY}" and page.panel.groq_test.isEnabled()
    page.panel.groq_input.clear()
    page.panel.groq_test.click()
    assert page.panel.keys_status.text() == SC.KEY_EMPTY and len(rig.checked) == 2


@pytest.mark.parametrize("status,text,expected", [
    (401, "Invalid API Key", api_keys.BAD_KEY), (403, "", api_keys.BAD_KEY),
    (400, "API key not valid. Please pass a valid API key.", api_keys.BAD_KEY), (503, "busy", "503 busy")])
def test_a_refused_key_is_told_from_a_busy_service(monkeypatch, status, text, expected):
    import requests
    resp = type("R", (), {"status_code": status, "text": text})()
    monkeypatch.setattr(requests, "get", lambda *a, **k: resp)
    with pytest.raises(api_keys.KeyCheckError) as err:
        api_keys.check_key(api_keys.GROQ, "k")
    assert str(err.value) == expected


def test_no_connection_is_not_called_a_bad_key(monkeypatch):
    import requests

    def fail(*_a, **_k):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(api_keys.KeyCheckError, match=api_keys.NO_CONNECTION):
        api_keys.check_key(api_keys.GROQ, "k")


# ------------------------------------------------------------------ export folder
def test_the_export_folder_is_saved_and_used(page, config_file, tmp_path, monkeypatch):
    monkeypatch.setattr(cfg_mod, "is_inside_app_dir", lambda _p: False)
    out = tmp_path / "exports"
    page.panel.outputDirChosen.emit(str(out))
    assert saved(config_file)["output_dir"] == str(out) and page.panel.output_dir_lbl.full_text == str(out)
    assert EW.output_dir() == str(out)


def test_a_folder_that_cannot_be_written_is_refused(page, rig, tmp_path):
    (tmp_path / "file").write_text("x")
    before = page.panel.output_dir_lbl.full_text
    page.panel.outputDirChosen.emit(str(tmp_path / "file" / "sub"))
    assert len(rig.errors) == 1 and page.panel.output_dir_lbl.full_text == before


def test_a_missing_drive_falls_back_to_the_default_folder(monkeypatch, tmp_path):
    from src.core import constants
    (tmp_path / "file").write_text("x")
    monkeypatch.setattr(constants, "DEFAULT_OUTPUT_DIR", tmp_path / "default")
    monkeypatch.setattr(type(cfg_mod.config_manager), "get_output_dir", lambda _s: tmp_path / "file" / "gone")
    assert EW.output_dir() == str(tmp_path / "default")


# ------------------------------------------------------------------ clone engine
def test_one_install_is_shown_on_every_settings_page(page, rig, qtbot, qapp):
    page.panel.install_btn.click()
    rig.installer.progress(0.4, "torch")
    qapp.processEvents()
    other = rig.page()                                       # e.g. the editor's, opened meanwhile
    qtbot.addWidget(other)
    for p in (page, other):
        assert p.panel.vox_progress.value() == 40 and p.panel.vox_log.text() == "torch"
        assert not p.panel.install_btn.isEnabled()
    other.panel.install_btn.setEnabled(True)
    other.panel.install_btn.click()                          # never a second download
    assert len(rig.jobs) == 1
    rig.jobs[0][1](True)
    assert page.panel.vox_log.text() == other.panel.vox_log.text() == engine_install.DONE_TEXT
    assert page.panel.install_btn.isEnabled() and not rig.install.running


def test_a_failed_install_is_not_called_cancelled(page, rig):
    page.panel.install_btn.click()
    rig.installer.log("Installation failed: disk full", "ERROR")
    rig.jobs[0][1](False)
    assert "disk full" in page.panel.vox_log.text() and rig.errors == [page.panel.vox_log.text()]
    page.panel.install_btn.click()
    page.panel.cancel_install_btn.click()
    assert rig.installer.cancelled
    rig.jobs[1][1](False)
    assert page.panel.vox_log.text() == engine_install.CANCELLED_TEXT and len(rig.errors) == 1


def test_uninstall_asks_first(page, rig):
    rig.answer = False
    page.controller.uninstall_engine()
    assert rig.uninstalled == []
    rig.answer = True
    page.controller.uninstall_engine()
    assert rig.uninstalled == [1] and page.panel.vox_log.text() == SC.UNINSTALLED
    assert page.panel.install_btn.isEnabled()


# ------------------------------------------------------------------ storage
def project_files(store, pid):                               # noqa: F811
    d = store.root / pid
    for name in ("project.json", "cache/proxy.mp4", "audio/take.wav"):
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(b"x" * 100)
    return d


def test_clearing_leaves_projects_open_in_another_editor(store, tmp_path):    # noqa: F811
    write_index(store, record("mine"), record("theirs"), record("old"))
    dirs = {pid: project_files(store, pid) for pid in ("mine", "theirs", "old")}
    lock_elsewhere(store, "theirs")
    where = dict(cache_dir=tmp_path / "c", projects_dir=store.root, logs_dir=tmp_path / "l", temp_dir=tmp_path / "t")
    report = storage_cleaner.scan_storage("mine", **where)
    assert report.buckets["old_projects"].bytes_size == 300
    res = storage_cleaner.clear_storage(["old_projects", "project_caches"], "mine",
                                        projects_file=store.index_file, **where)
    assert res.removed_projects == 1 and not dirs["old"].exists()
    assert (dirs["theirs"] / "audio" / "take.wav").exists() and (dirs["theirs"] / "cache" / "proxy.mp4").exists()
    assert (dirs["mine"] / "project.json").exists() and not (dirs["mine"] / "cache" / "proxy.mp4").exists()
    assert {i.id for i in L.Library(store).items()} == {"mine", "theirs"}


def test_home_does_not_offer_to_delete_every_project(page, qtbot):
    page.show()
    page.panel.show_page("storage")
    assert page.panel.storage_rows["project_caches"].isVisible()
    assert not page.panel.storage_rows["old_projects"].isVisible() and not page.panel.clear_deep_btn.isVisible()
    assert not page.panel.back_btn.isVisible()


# ------------------------------------------------------------------ Home window, theme
def test_primary_buttons_are_filled(page, qapp, qtbot):
    """A bare "background: transparent" on the page used to leave them as outlines."""
    qss.apply_theme(qapp)
    page.resize(1200, 800)
    page.show()
    page.panel.show_page("api")
    qapp.processEvents()
    b = page.panel.save_keys_btn
    assert b.grab().toImage().pixelColor(12, b.height() // 2).name() == tokens.color("accent").lower()


def test_home_has_a_settings_page_and_restyles(qtbot, qapp, rig):
    home = HomeWindow(L.Library(rig.store), make_settings=rig.page)
    qtbot.addWidget(home)
    home.show()
    page = home.show_page("settings")
    try:
        page.panel.preset_cards["light"].click()
        assert tokens.color("bg.panel") in home.sidebar.styleSheet() and tokens.is_light_theme()
        assert rig.prefs().get("ui_theme")["preset"] == "light"
        page.panel.reset_theme_btn.click()
        assert rig.prefs().get("ui_theme") is None and not tokens.is_light_theme()
    finally:
        tokens.reset_custom_theme()
        qss.refresh_app_theme()
    home.show_page("library")
    assert home.stack.currentWidget() is home.library_page
