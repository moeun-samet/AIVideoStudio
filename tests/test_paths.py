"""Tests for src/core/paths.py: layout resolution and one-time legacy data migration."""
import json
import logging
import sys
from pathlib import Path

import platformdirs
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core import paths  # noqa: E402

LOG = logging.getLogger("test_paths")


def _make_legacy_root(root: Path) -> dict:
    """Create an old-style portable folder with config, projects, voices and profiles."""
    (root / "data").mkdir(parents=True)
    voices = root / "assets" / "voices"
    voices.mkdir(parents=True)
    (root / "config.json").write_text(json.dumps({"gemini_model": "x", "output_dir": "output"}), encoding="utf-8")
    (root / "data" / "projects.json").write_text(json.dumps([{"id": "p1"}]), encoding="utf-8")
    user_voice = voices / "voice_abc_me.wav"
    user_voice.write_bytes(b"RIFF" + b"\0" * 100)
    unreferenced = voices / "voice_bundled_sample.ogg"
    unreferenced.write_bytes(b"OggS")
    outside = root / "elsewhere.wav"
    outside.write_bytes(b"RIFF")
    profiles = [
        {"id": "voice_abc", "name": "Me", "file_path": str(user_voice)},
        {"id": "voice_out", "name": "Outside", "file_path": str(outside)},
        {"id": "voice_missing", "name": "Gone", "file_path": str(voices / "nope.wav")},
    ]
    (root / "voice_profiles.json").write_text(json.dumps(profiles), encoding="utf-8")
    return {"user_voice": user_voice, "unreferenced": unreferenced, "outside": outside}


def _layout(tmp_path: Path) -> paths.Layout:
    data = tmp_path / "AppData"
    return paths.Layout(
        portable=False,
        data_dir=data,
        logs_dir=data / "Logs",
        cache_dir=data / "Cache",
        config_file=data / "config.json",
        voice_profiles_file=data / "voice_profiles.json",
        user_voices_dir=data / "voices",
        projects_file=data / "projects.json",
        default_output_dir=tmp_path / "Movies" / "AI Video Studio",
    )


def test_portable_layout_keeps_legacy_locations(tmp_path):
    lay = paths.build_layout(portable=True, legacy_root=tmp_path, home=tmp_path)
    assert lay.config_file == tmp_path / "config.json"
    assert lay.voice_profiles_file == tmp_path / "voice_profiles.json"
    assert lay.user_voices_dir == tmp_path / "assets" / "voices"
    assert lay.projects_file == tmp_path / "data" / "projects.json"
    assert lay.logs_dir == tmp_path / "logs"
    assert lay.default_output_dir == tmp_path / "output"


def test_installed_layout_uses_per_user_dirs(tmp_path):
    (tmp_path / "Videos").mkdir()
    (tmp_path / "Movies").mkdir()
    lay = paths.build_layout(portable=False, legacy_root=tmp_path / "legacy", home=tmp_path)
    data = Path(platformdirs.user_data_dir("AIVideoStudio", appauthor=False))
    assert lay.data_dir == data
    assert lay.config_file == data / "config.json"
    assert lay.user_voices_dir == data / "voices"
    assert lay.projects_file == data / "projects.json"
    assert lay.logs_dir == Path(platformdirs.user_log_dir("AIVideoStudio", appauthor=False))
    expected_media = "Movies" if sys.platform == "darwin" else "Videos"
    assert lay.default_output_dir == tmp_path / expected_media / "AI Video Studio"


def test_default_output_falls_back_to_home(tmp_path):
    lay = paths.build_layout(portable=False, legacy_root=tmp_path, home=tmp_path)
    assert lay.default_output_dir == tmp_path / "AI Video Studio"


def test_migration_copies_and_rewrites_voice_paths(tmp_path):
    legacy = tmp_path / "legacy"
    files = _make_legacy_root(legacy)
    lay = _layout(tmp_path)

    done = paths._migrate(legacy, lay, LOG)

    assert json.loads(lay.config_file.read_text(encoding="utf-8"))["gemini_model"] == "x"
    assert json.loads(lay.projects_file.read_text(encoding="utf-8")) == [{"id": "p1"}]
    migrated_voice = lay.user_voices_dir / files["user_voice"].name
    assert migrated_voice.is_file()
    # Unreferenced files in assets/voices are bundled samples: not copied
    assert not (lay.user_voices_dir / files["unreferenced"].name).exists()

    profiles = {p["id"]: p for p in json.loads(lay.voice_profiles_file.read_text(encoding="utf-8"))}
    assert profiles["voice_abc"]["file_path"] == str(migrated_voice.resolve())
    assert profiles["voice_out"]["file_path"] == str(files["outside"])  # outside legacy voices: untouched
    assert profiles["voice_missing"]["file_path"].endswith("nope.wav")

    # Copy, never move
    assert (legacy / "config.json").is_file()
    assert files["user_voice"].is_file()
    assert (legacy / "voice_profiles.json").is_file()
    kinds = sorted(line.split(":", 1)[0] for line in done)
    assert kinds == ["config", "projects", "voice", "voice profiles"]


def test_migration_is_idempotent_and_never_overwrites(tmp_path):
    legacy = tmp_path / "legacy"
    _make_legacy_root(legacy)
    lay = _layout(tmp_path)
    paths._migrate(legacy, lay, LOG)

    lay.config_file.write_text(json.dumps({"gemini_model": "user-changed"}), encoding="utf-8")
    second = paths._migrate(legacy, lay, LOG)

    assert second == []
    assert json.loads(lay.config_file.read_text(encoding="utf-8"))["gemini_model"] == "user-changed"


def test_migration_skipped_in_portable_mode(tmp_path):
    legacy = tmp_path / "legacy"
    _make_legacy_root(legacy)
    lay = paths.build_layout(portable=True, legacy_root=legacy, home=tmp_path)
    assert paths._migrate(legacy, lay, LOG) == []


def test_migration_with_nothing_to_migrate(tmp_path):
    (tmp_path / "legacy").mkdir()
    lay = _layout(tmp_path)
    assert paths._migrate(tmp_path / "legacy", lay, LOG) == []
    assert not lay.config_file.exists()


def test_corrupt_legacy_profiles_do_not_crash(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "voice_profiles.json").write_text("{not json", encoding="utf-8")
    lay = _layout(tmp_path)
    assert paths._migrate(legacy, lay, LOG) == []
    assert not lay.voice_profiles_file.exists()


def test_is_inside_app_dir():
    assert paths.is_inside_app_dir(paths.BUNDLE_DIR)
    assert paths.is_inside_app_dir(paths.BUNDLE_DIR / "output")
    assert not paths.is_inside_app_dir(Path.home() / "Movies" / "AI Video Studio")


def test_resource_path_points_into_bundle():
    font = paths.resource_path("assets", "fonts", "KhmerOSBattambang.ttf")
    assert font == paths.ASSETS_DIR / "fonts" / "KhmerOSBattambang.ttf"
    assert font.is_file()


def test_env_var_enables_portable(monkeypatch, tmp_path):
    monkeypatch.setenv("AIVS_PORTABLE", "1")
    assert paths._is_portable(tmp_path)
    monkeypatch.setenv("AIVS_PORTABLE", "0")
    assert not paths._is_portable(tmp_path)
    (tmp_path / "portable.flag").write_text("")
    assert paths._is_portable(tmp_path)


def test_second_legacy_root_only_fills_gaps(tmp_path):
    """Project-folder data wins; an old wizard install only supplies what is still missing."""
    first = tmp_path / "first"
    first.mkdir()
    (first / "config.json").write_text(json.dumps({"gemini_model": "from-first"}), encoding="utf-8")
    second = tmp_path / "second"
    _make_legacy_root(second)
    lay = _layout(tmp_path)

    paths._migrate(first, lay, LOG)
    paths._migrate(second, lay, LOG)

    assert json.loads(lay.config_file.read_text(encoding="utf-8"))["gemini_model"] == "from-first"
    assert lay.projects_file.is_file()
    assert lay.voice_profiles_file.is_file()


def test_legacy_roots_only_lists_existing_dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "LEGACY_ROOT_DIR", tmp_path)
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    assert paths.legacy_roots() == [tmp_path]
    old = tmp_path / "LocalAppData" / "Programs" / "AIVideoStudio"
    old.mkdir(parents=True)
    assert paths.legacy_roots() == [tmp_path, old]
