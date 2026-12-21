"""Shared test setup: repo root on sys.path, fixture loading and golden-file helpers."""
import copy
import itertools
import json
import os
import sys
from pathlib import Path

import pytest

# Qt widget tests (pytest-qt) never open a real window.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN = Path(__file__).resolve().parent / "golden"

# Set UPDATE_GOLDEN=1 to rewrite golden files instead of comparing against them.
# Only do this when a behaviour change is intended, and say so in the PR.
UPDATE_GOLDEN = os.environ.get("UPDATE_GOLDEN") == "1"

_config_names = itertools.count()


@pytest.fixture(autouse=True)
def delete_qt_windows():
    """Delete every top-level widget after a Qt test. Closed windows otherwise stay alive
    until garbage collection, thousands of them pile up across test files, and each later
    apply_theme()/setStyleSheet() re-polishes all of them (minutes, or a stack overflow)."""
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        w.close()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.fixture(autouse=True)
def config_file(monkeypatch, tmp_path_factory):
    """config.json is the developer's own (API keys): tests save to a throwaway file instead,
    and start from the default settings."""
    from src.core import config
    folder = tmp_path_factory.getbasetemp() / "config"
    path = folder / f"{next(_config_names)}.json"
    monkeypatch.setattr(config, "CONFIG_FILE_PATH", path)
    manager = config.config_manager
    own = copy.deepcopy(manager.config)
    manager.config.clear()
    manager.config.update(copy.deepcopy(config.DEFAULT_CONFIG))
    monkeypatch.setattr(manager, "_base", copy.deepcopy(config.DEFAULT_CONFIG))
    yield path
    manager.config.clear()
    manager.config.update(own)


@pytest.fixture(autouse=True)
def voice_files(monkeypatch, tmp_path_factory):
    """The same for cloned voices: tests start without any and never touch the developer's."""
    from src.core import voice_manager as vm
    folder = tmp_path_factory.getbasetemp() / "voices" / str(next(_config_names))
    folder.mkdir(parents=True)
    monkeypatch.setattr(vm, "VOICE_PROFILES_FILE", folder / "voice_profiles.json")
    monkeypatch.setattr(vm, "VOICES_STORAGE_DIR", folder)
    monkeypatch.setattr(vm.voice_manager, "profiles", [])
    monkeypatch.setattr(vm.voice_manager, "_stamp", None)
    return folder


@pytest.fixture(autouse=True)
def no_background_indexing(monkeypatch):
    """Editor windows in tests do not index their (fake) media in the background; the
    indexing tests pass their own IndexController."""
    try:
        from src.ui_qt import indexing
    except ImportError:          # no PySide6
        return
    monkeypatch.setattr(indexing, "AUTO_INDEX", False)


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Test clips built with lavfi on first use: media["clip_16x9"] -> Path. See tests/media.py."""
    from tests.media import MediaLibrary
    return MediaLibrary(tmp_path_factory.mktemp("media"))


@pytest.fixture(scope="session")
def khmer_corpus():
    """Khmer test strings by id: khmer_corpus["coeng_double"]["text"]. See fixtures/khmer_corpus.json."""
    data = json.loads((FIXTURES / "khmer_corpus.json").read_text(encoding="utf-8"))
    return {e["id"]: e for e in data["entries"]}


@pytest.fixture
def khmer_segments():
    """Script segments with Khmer text, long unspaced tokens, empty and zero-length lines."""
    return json.loads((FIXTURES / "khmer_segments.json").read_text(encoding="utf-8"))


def check_golden(name: str, actual: str) -> None:
    """Compare text with tests/golden/<name>, byte for byte."""
    path = GOLDEN / name
    if UPDATE_GOLDEN:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8", newline="")
        return
    assert path.exists(), f"missing golden file {path}; run with UPDATE_GOLDEN=1 to create it"
    expected = path.read_text(encoding="utf-8")
    assert actual == expected, f"output differs from golden file {name}"
