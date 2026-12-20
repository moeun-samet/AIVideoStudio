"""T-L6 (P1-10): Help > About & Licences in the Qt editor lists every component of the
generated notices.json with its full licence text, upstream and exact-source links, filters
by search, refuses non-web links, explains how to replace the LGPL libraries, and is reachable
from the shortcuts overlay (every platform) and the Help menu (macOS)."""
import json

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from src.core import licences  # noqa: E402
from src.ui_qt import editor_window as ew  # noqa: E402
from src.ui_qt.dialogs import about  # noqa: E402
from src.ui_qt.dialogs.shortcuts_overlay import ABOUT_LINK  # noqa: E402
from tests.test_licences import FAKE_PROBES, mn  # noqa: E402
from tests.test_qt_shell import store, tmp_prefs, window  # noqa: E402,F401

COMPONENTS = [
    {"name": "Alpha", "version": "1.0", "license": "MIT", "kind": "python-package",
     "homepage": "https://alpha.example/", "source_url": "https://alpha.example/alpha-1.0.tar.gz",
     "text_file": "texts/alpha.txt", "copyright": "Copyright (c) Alpha", "notes": "", "build_configuration": ""},
    {"name": "Beta Lib", "version": "2.3", "license": "LGPL-2.1-or-later", "kind": "runtime",
     "homepage": "javascript:alert(1)", "source_url": "file:///etc/passwd",
     "text_file": "texts/beta.txt", "copyright": "", "notes": "Loaded as a shared library.",
     "build_configuration": "--disable-gpl"},
    {"name": "Gamma", "version": "0.1", "license": "BSD-3-Clause", "kind": "font",
     "homepage": "", "source_url": "https://gamma.example/src", "text_file": "../outside.txt",
     "copyright": "", "notes": "", "build_configuration": ""},
]


@pytest.fixture
def notices_dir(tmp_path):
    d = tmp_path / "licenses"
    (d / "texts").mkdir(parents=True)
    (d / "texts" / "alpha.txt").write_text("MIT License\n\nPermission is hereby granted", encoding="utf-8")
    (d / "texts" / "beta.txt").write_text("GNU LESSER GENERAL PUBLIC LICENSE", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("must not be shown", encoding="utf-8")
    (d / "notices.json").write_text(json.dumps({"schema": 1, "app": {}, "components": COMPONENTS}), encoding="utf-8")
    return d


@pytest.fixture
def dialog(qapp, qtbot, notices_dir):
    opened, folders = [], []
    dlg = about.AboutDialog(None, licence_dir=notices_dir, open_url=opened.append, open_folder=folders.append)
    qtbot.addWidget(dlg)
    dlg.show()
    qapp.processEvents()
    dlg.opened, dlg.folders = opened, folders
    return dlg


def test_lists_every_component_with_its_text(dialog):
    assert [c["name"] for c in dialog.visible_components()] == ["Alpha", "Beta Lib", "Gamma"]
    assert dialog.list.item(0).text() == "Alpha  1.0  —  MIT"
    assert dialog.count.text() == "3 components"
    assert dialog.current["name"] == "Alpha"
    assert dialog.heading.text() == "Alpha 1.0"
    assert "Licence: MIT" in dialog.details.text() and "Copyright (c) Alpha" in dialog.details.text()
    assert dialog.text.toPlainText().startswith("MIT License")
    assert not dialog.missing.isVisible()
    assert dialog.select("Beta Lib")
    assert dialog.text.toPlainText().startswith("GNU LESSER GENERAL PUBLIC LICENSE")
    assert dialog.text.toPlainText().endswith("--- build configuration ---\n--disable-gpl")
    assert "Loaded as a shared library." in dialog.details.text()
    assert dialog.select("Gamma")
    assert dialog.text.toPlainText() == about.NO_TEXT          # never reads outside the folder
    assert not dialog.select("Nope")


def test_links_open_only_web_urls(dialog):
    dialog.upstream.click()
    dialog.source.click()
    assert dialog.opened == ["https://alpha.example/", "https://alpha.example/alpha-1.0.tar.gz"]
    dialog.select("Beta Lib")
    assert not dialog.upstream.isEnabled() and not dialog.source.isEnabled()
    dialog._open(dialog.current, "homepage")
    dialog._open(dialog.current, "source_url")
    assert len(dialog.opened) == 2
    dialog.select("Gamma")
    assert not dialog.upstream.isEnabled() and dialog.source.isEnabled()
    dialog.folder.click()
    assert dialog.folders == [dialog.licence_dir]


def test_search_filters_and_counts(dialog):
    dialog.select("Beta Lib")
    dialog.search.setText("LGPL")
    assert [c["name"] for c in dialog.visible_components()] == ["Beta Lib"]
    assert dialog.count.text() == "1/3 components" and dialog.current["name"] == "Beta Lib"
    dialog.search.setText("")
    dialog.select("Gamma")
    dialog.search.setText("a")                                  # all three match; Gamma stays selected
    assert len(dialog.visible_components()) == 3 and dialog.current["name"] == "Gamma"
    assert dialog.list.currentRow() == 2
    dialog.search.setText("FONT")                               # kind, case-insensitive
    assert [c["name"] for c in dialog.visible_components()] == ["Gamma"] and dialog.current["name"] == "Gamma"
    dialog.search.setText("zzz")
    assert dialog.visible_components() == [] and dialog.current is None
    assert dialog.text.toPlainText() == "" and not dialog.source.isEnabled() and not dialog.upstream.isEnabled()
    dialog.search.setText("")
    assert len(dialog.visible_components()) == 3 and dialog.count.text() == "3 components"
    assert about.matches({"name": "Ünïcode"}, "üNÏ") and about.matches({}, "  ")


def test_missing_notices_show_how_to_generate_them(qapp, qtbot, tmp_path):
    dlg = about.AboutDialog(None, licence_dir=tmp_path / "nowhere")
    qtbot.addWidget(dlg)
    dlg.show()
    qapp.processEvents()
    assert dlg.missing.isVisible() and licences.GENERATE_HINT in dlg.missing.text()
    assert not dlg.list.isVisible() and dlg.count.text() == "0 components"


def test_replacing_the_lgpl_libraries_is_explained(dialog):
    text = dialog.replace_text.text()
    assert "PySide6" in text and "shiboken6" in text and about.libmpv_name() in text and "LGPL" in text
    assert about.libmpv_name() in ("libmpv-2.dll", "libmpv.2.dylib", "libmpv.so.2")


def test_generated_notices_are_all_listed(qapp, qtbot, tmp_path):
    out = tmp_path / "licenses"
    mn.write_outputs(mn.collect(probes=FAKE_PROBES), out)
    data = licences.load_notices(out)
    dlg = about.AboutDialog(None, licence_dir=out)
    qtbot.addWidget(dlg)
    assert [c["name"] for c in dlg.visible_components()] == [c["name"] for c in data["components"]]
    for c in data["components"]:
        assert dlg.select(c["name"])
        assert dlg.text.toPlainText() not in ("", about.NO_TEXT), c["name"]
        assert dlg.source.isEnabled() or dlg.upstream.isEnabled(), c["name"]


def test_reachable_from_the_shortcuts_overlay(window, qapp, monkeypatch, notices_dir):
    monkeypatch.setattr(licences, "licences_dir", lambda: notices_dir)
    window.overlay.open()
    link = window.overlay.card.about_link
    assert link.text() == ABOUT_LINK.replace("&", "&&")
    link.click()
    qapp.processEvents()
    assert not window.overlay.isVisible()
    dlg = window.about_dialog
    assert dlg is not None and dlg.isVisible() and dlg.isModal() and len(dlg.components) == 3
    dlg.close_button.click()
    assert not dlg.isVisible()
    assert window.show_about() is dlg                          # one dialog, reused
    dlg.reject()


def test_help_menu_on_macos_only(window, qapp, qtbot, store, monkeypatch):
    assert window.help_menu is None                            # offscreen: no menu bar, layout unchanged
    assert window.topbar.mapTo(window, window.topbar.rect().topLeft()).y() == 0

    class Cocoa:
        instance = staticmethod(QApplication.instance)       # the window sets the app icon

        @staticmethod
        def platformName():
            return "cocoa"

    monkeypatch.setattr(ew, "QGuiApplication", Cocoa)
    from src.ui_qt.app import EditorSession
    w = ew.EditorWindow(EditorSession(store), config={})
    qtbot.addWidget(w)
    acts = w.help_menu.actions()
    assert [a.text() for a in acts] == [ABOUT_LINK.replace("&", "&&"), "ផ្លូវកាត់ក្តារចុច (Shortcuts)"]
    assert acts[0].menuRole() == QAction.MenuRole.AboutRole
    acts[1].trigger()
    assert w.overlay.isVisibleTo(w)
