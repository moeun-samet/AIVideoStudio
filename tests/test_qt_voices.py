"""P6a-3: the Home window's voice page, and the editor using a cloned voice for real."""
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, Signal  # noqa: E402

from src.core import config as cfg_mod  # noqa: E402
from src.core import library as L  # noqa: E402
from src.core import takes  # noqa: E402
from src.core import timeline as T  # noqa: E402
from src.core import voice_manager as vm  # noqa: E402
from src.services import clone_voices as cv  # noqa: E402
from src.ui_qt import voice_jobs  # noqa: E402
from src.ui_qt.app import EditorSession  # noqa: E402
from src.ui_qt.editor_window import EditorWindow  # noqa: E402
from src.ui_qt.home import voices_page as VP  # noqa: E402
from src.ui_qt.home.window import HomeWindow  # noqa: E402
from src.ui_qt.prefs import EditorPrefs  # noqa: E402
from tests.media import mp3_tone  # noqa: E402
from tests.test_qt_shell import store, sync_async, tmp_prefs  # noqa: E402,F401
from tests.test_timeline import make_project  # noqa: E402


class FakePlayer(QObject):
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.played, self.closed = [], False

    def play(self, path):
        self.played.append(path)

    def stop(self):
        pass

    def shutdown(self):
        self.closed = True


class Rig:
    def __init__(self, tmp_path):
        self.player, self.engine, self.answer, self.new_name = FakePlayer(), True, True, "ថ្មី"
        self.errors, self.spoken, self.fail, self.prefs_file = [], [], None, tmp_path / "prefs.json"
        self.sample = str(mp3_tone(tmp_path / "me.mp3", hz=220, duration_s=1.0))
        self.out = tmp_path / "spoken.wav"

    def _speak(self, voice, text, progress):
        self.spoken.append((voice["ref_path"], text))
        if self.fail:
            raise RuntimeError(self.fail)
        progress("loading")
        self.out.write_bytes(b"RIFF")
        return str(self.out)

    def prefs(self):
        return EditorPrefs(self.prefs_file)

    def page(self):
        page = VP.VoicesPage(prefs=self.prefs, player=self.player, confirm=lambda *_: self.answer,
                             ask_name=lambda _c: self.new_name, synthesize=self._speak,
                             has_engine=lambda: self.engine, run_async=sync_async)
        page.message.connect(lambda kind, text: self.errors.append(text) if kind == "error" else None)
        return page

    def add(self, name):
        return cv.add_clone(name, self.sample, cv.MALE)


@pytest.fixture
def rig(qapp, tmp_path):
    return Rig(tmp_path)


@pytest.fixture
def page(rig, qtbot):
    def open_():
        p = rig.page()
        qtbot.addWidget(p)
        p.resize(1100, 700)
        p.show()
        p.refresh()
        return p
    return open_


def test_without_voices_the_page_says_how_to_start(page):
    p = page()
    assert p.empty_title == VP.EMPTY_TITLE and not p.dock.isVisible() and p.add_btn.isVisible()


def test_adding_a_voice(page, rig):
    p = page()
    dlg = p.add_voice()
    assert not dlg.save_btn.isEnabled()
    dlg.set_file(rig.sample)
    assert dlg.name.text() == "me" and dlg.save_btn.isEnabled()
    dlg.gender.button(cv.FEMALE).click()
    dlg.prompt.setPlainText("សួស្ដី")
    dlg.save_btn.click()
    prof = vm.voice_manager.get_all()[0]
    assert (prof["name"], prof["gender"], prof["prompt_text"]) == ("me", cv.FEMALE, "សួស្ដី")
    assert list(p.rows) == [prof["id"]] and p.test_voice.currentData() == prof["id"]


def test_a_failed_add_keeps_the_dialog(page, rig, monkeypatch):
    p = page()
    dlg = p.add_voice(rig.sample)

    def fail(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(vm.voice_manager, "add_voice", fail)
    dlg.save_btn.click()
    assert "disk full" in dlg.error.text() and dlg.isVisible() and dlg.save_btn.isEnabled()
    assert dlg.name.text() == "me"


def test_search_rename_and_delete(page, rig):
    a, b = rig.add("Alpha"), rig.add("Beta")
    p = page()
    p.search.setText("alp")
    p._search_now()
    assert list(p.rows) == [a["id"]]
    p.search.clear()
    p._search_now()
    p.rows[a["id"]].rename_btn.click()
    assert p.profile(a["id"])["name"] == "ថ្មី" and p.rows[a["id"]].name.full_text == "ថ្មី"
    rig.answer = False
    p.rows[b["id"]].delete_btn.click()
    assert p.profile(b["id"]) is not None
    rig.answer = True
    p.rows[b["id"]].delete_btn.click()
    assert list(p.rows) == [a["id"]] and not os.path.exists(b["file_path"]) and os.path.exists(rig.sample)


def test_one_sample_plays_at_a_time_and_stops_on_leaving(page, rig):
    a, b = rig.add("a"), rig.add("b")
    p = page()
    p.rows[a["id"]].play_btn.click()
    p.rows[b["id"]].play_btn.click()
    assert rig.player.played == [a["file_path"], b["file_path"]]
    assert not p.rows[a["id"]].playing and p.rows[b["id"]].playing
    rig.player.finished.emit()
    assert p.playing_id == "" and not p.rows[b["id"]].playing
    p.rows[a["id"]].play_btn.click()
    p.hide()
    assert p.playing_id == ""


def test_a_missing_sample_is_reported(page, rig):
    a = rig.add("a")
    p = page()
    os.remove(a["file_path"])
    p.rows[a["id"]].play_btn.click()
    p.test_btn.click()
    assert rig.errors == [VP.MISSING_SAMPLE] * 2 and rig.player.played == [] and rig.spoken == []


def test_hearing_a_voice_say_something(page, rig, qapp):
    a = rig.add("a")
    p = page()
    p.test_text.setText("សាកល្បង")
    p.test_btn.click()
    assert rig.spoken == [(a["file_path"], "សាកល្បង")] and rig.player.played == [str(rig.out)]
    assert p.test_btn.isEnabled() and p.test_btn.text() == VP.TEST_BUTTON
    rig.fail = "no memory"
    p.test_btn.click()
    assert "no memory" in rig.errors[0] and p.test_btn.isEnabled()
    p.close_page()
    assert rig.player.closed and not rig.out.exists()


def test_nothing_plays_after_leaving_the_page(page, rig):
    rig.add("a")
    p = page()
    p.hide()
    p.test()
    assert len(rig.spoken) == 1 and rig.player.played == []


def test_without_the_engine_the_page_leads_to_settings(page, rig, qtbot, store):    # noqa: F811
    rig.add("a")
    rig.engine = False
    home = HomeWindow(L.Library(store), make_voices=rig.page)
    qtbot.addWidget(home)
    home.show()
    p = home.show_page("voices")
    dock_top = p.dock.mapTo(home, p.dock.rect().topLeft()).y()
    assert home._toast_anchor().bottom() <= dock_top         # toasts do not cover the test button
    assert p.banner.isVisible() and not p.test_btn.isEnabled()
    p.engine_btn.click()
    assert home.current == "settings" and home.pages["settings"].panel.page() == "api"


# ------------------------------------------------------------------ default voice
def test_use_in_new_projects(page, rig, config_file, monkeypatch, qtbot, store):    # noqa: F811
    from src.services import voxcpm_engine_installer as inst
    a, b = rig.add("a"), rig.add("b")
    p = page()
    assert p.default_id() == ""                              # new projects still use Piseth
    p.rows[b["id"]].use_btn.click()
    assert p.default_id() == b["id"] and not p.rows[b["id"]].badge.isHidden()
    data = json.loads(config_file.read_text(encoding="utf-8"))
    assert data["default_voice"] == "cloned" and data["cloned_voice_path"] == b["file_path"]
    monkeypatch.setattr(inst, "resolve_engine", lambda *_a: inst.EngineLocation(Path("py"), Path("w"), Path("."), "legacy"))
    win = EditorWindow(EditorSession(store), config=cfg_mod.config_manager.config, prefs=rig.prefs())
    qtbot.addWidget(win)
    assert win.doc.project.settings["default_voice"]["voice_id"] == b["id"]
    # the editor's last used values win over config.json, so they are changed too
    prefs = rig.prefs()
    prefs.set("user_defaults", {"default_voice": {"engine": "edge", "voice_id": "sreymom"}, "tone": "x"})
    prefs.save()
    assert p.default_id() == ""
    p.use(a["id"])
    saved = rig.prefs().get("user_defaults")
    assert saved["default_voice"]["voice_id"] == a["id"] and saved["tone"] == "x" and p.default_id() == a["id"]


# ------------------------------------------------------------------ editor
def editor(qtbot, store, path, project=None):                # noqa: F811
    session = EditorSession(store, migrate=lambda *_: None)
    if project is not None:
        store.save(project)
        session.open(project.id)
    win = EditorWindow(session, config={}, prefs=EditorPrefs(path))
    qtbot.addWidget(win)
    return win


def test_a_clone_chosen_in_the_editor_can_be_generated(qtbot, store, tmp_prefs, rig):    # noqa: F811
    a = rig.add("a")
    p = make_project()
    for s in p.segments:
        s.voice = None
    win = editor(qtbot, store, tmp_prefs, p)
    win.voice_panel.mode_seg.button("clone").click()
    voice = win.doc.project.settings["default_voice"]
    assert voice["engine"] == "voxcpm" and voice["ref_path"] == a["file_path"]
    req = voice_jobs.request_for(win.doc.project, win.doc.project.segments[0].id)
    assert req.ref_path == a["file_path"] and req.spec.ref_audio_sha256 == takes.file_sha256(a["file_path"])
    assert win.voice_panel.mode_seg.value() == "clone"       # and the panel still shows it


def test_an_old_clone_project_is_repaired_on_open(qtbot, store, tmp_prefs, rig):    # noqa: F811
    a = rig.add("a")
    p = T.set_default_voice(make_project(), voice={"engine": "clone", "voice_id": a["id"], "label": "a"})
    win = editor(qtbot, store, tmp_prefs, p)
    assert win.doc.project.settings["default_voice"]["ref_path"] == a["file_path"]
    assert not win.doc.stack.can_undo


def test_a_classic_clone_default_kept_as_a_standard_voice_is_piseth(qtbot, store, tmp_prefs):    # noqa: F811
    prefs = EditorPrefs(tmp_prefs)
    prefs.set("user_defaults", {"default_voice": {"engine": "edge", "voice_id": "cloned", "label": ""}})
    prefs.save()
    win = editor(qtbot, store, tmp_prefs)
    assert win.doc.project.settings["default_voice"]["voice_id"] == "piseth"
