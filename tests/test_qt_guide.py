"""P6a-4: the Home window's guide names what the app really shows, and its buttons lead there."""
import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402

from src.core import library as L  # noqa: E402
from src.ui_qt import shortcuts  # noqa: E402
from src.ui_qt.home import guide_page as G  # noqa: E402
from src.ui_qt.home.window import HomeWindow  # noqa: E402
from src.ui_qt.theme import tokens  # noqa: E402
from tests.test_qt_shell import store, tmp_prefs  # noqa: E402,F401

UI = Path(G.__file__).resolve().parents[1]


@pytest.fixture
def home(qtbot, store, tmp_prefs):  # noqa: F811
    w = HomeWindow(L.Library(store))
    qtbot.addWidget(w)
    w.show()
    return w


def test_button_names_in_the_guide_exist_in_the_app():
    source = "\n".join(p.read_text(encoding="utf-8") for p in UI.rglob("*.py") if p.name != "guide_page.py")
    names = [n for t in G.TOPICS for s in t.steps for n in re.findall(r"«(.+?)»", s)]
    assert len(names) > 15
    assert [n for n in names if f'"{n}"' not in source] == []


def test_topics_are_numbered_and_show_a_single_ampersand(home):
    page = home.show_page("guide")
    assert [c.topic for c in page.cards] == list(G.TOPICS)
    labels = [lb.text() for c in page.cards for lb in c.findChildren(G.W.QLabel)]
    assert not any("&&" in t for t in labels)
    assert any("API Keys & VoxCPM" in t for t in labels) and "៤" in labels
    assert G.khmer_number(10) == "១០"


def test_each_button_leads_somewhere(home, qtbot):
    new = []
    home.newProjectRequested.connect(lambda: new.append(1))
    where = {}
    for i, topic in enumerate(G.TOPICS):
        page = home.show_page("guide")
        qtbot.mouseClick(page.cards[i].button, Qt.MouseButton.LeftButton)
        where[topic.target] = home.current
    assert where == {"api": "settings", "new": "guide", "library": "library", "voices": "voices"}
    assert new == [1]
    assert home.pages["settings"].panel.page() == "api"


def test_every_editor_shortcut_is_listed(home):
    page = home.show_page("guide")
    listed = [r.shortcut for r in page.shortcuts.rows]
    assert set(shortcuts.REGISTRY) <= set(listed)
    assert len(listed) == len(shortcuts.REGISTRY) + len(home.home_shortcuts())


def test_home_shortcuts_are_the_ones_bound(home):
    def text(seq):
        return QKeySequence(seq).toString(QKeySequence.SequenceFormat.PortableText)
    bound = {text(a.shortcut()) for a in home.actions() if not a.shortcut().isEmpty()}
    assert {text(s.sequences[0]) for s in home.home_shortcuts()} == bound


def test_page_shortcut_opens_the_page_it_names(home):
    for s in home.home_shortcuts():
        if s.id in home.nav:
            action = next(a for a in home.actions() if a.shortcut() == QKeySequence(s.sequences[0]))
            action.trigger()
            assert home.current == s.id


def test_guide_fits_the_smallest_window_and_follows_the_theme(home, qtbot, monkeypatch):
    home.resize(home.minimumSize())
    page = home.show_page("guide")
    qtbot.wait(20)
    assert page.scroll.widget().width() <= page.scroll.viewport().width()
    color = "#123456"
    real = tokens.color
    monkeypatch.setattr(G, "C", lambda name, *a: color if name == "bg.surface" else real(name, *a))
    home.apply_theme()
    assert all(color in c.styleSheet() for c in [*page.cards, page.shortcuts])
