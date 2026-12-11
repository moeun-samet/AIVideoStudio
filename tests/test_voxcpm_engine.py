"""Tests for the optional Voice Clone engine: resolution order and install clean-up."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.services import voxcpm_engine_installer as eng  # noqa: E402


def _fake_venv(venv: Path) -> Path:
    py = eng.venv_python(venv)
    py.parent.mkdir(parents=True)
    py.write_text("")
    return py


def _fake_installed(engine_dir: Path, device="mps") -> None:
    _fake_venv(engine_dir / ".venv")
    (engine_dir / "voxcpm_worker.py").write_text("")
    (engine_dir / "engine.json").write_text(json.dumps({"device": device, "torch": "2.x"}))


def test_installed_engine_wins_over_legacy(tmp_path, monkeypatch):
    legacy_root = tmp_path / "project"
    _fake_venv(legacy_root / "VoxCPM" / ".venv")
    (legacy_root / "VoxCPM" / "voxcpm_worker.py").write_text("")
    monkeypatch.setattr(eng, "LEGACY_ROOT_DIR", legacy_root)
    engine_dir = tmp_path / "data" / "engines" / "voxcpm"
    _fake_installed(engine_dir)

    loc = eng.resolve_engine(engine_dir)
    assert loc.kind == "installed"
    assert loc.cwd == engine_dir
    assert loc.device == "mps"


def test_legacy_used_when_no_addon(tmp_path, monkeypatch):
    legacy_root = tmp_path / "project"
    _fake_venv(legacy_root / "VoxCPM" / ".venv")
    (legacy_root / "VoxCPM" / "voxcpm_worker.py").write_text("")
    monkeypatch.setattr(eng, "LEGACY_ROOT_DIR", legacy_root)

    loc = eng.resolve_engine(tmp_path / "data" / "engines" / "voxcpm")
    assert loc.kind == "legacy"
    assert loc.worker == legacy_root / "VoxCPM" / "voxcpm_worker.py"


def test_partial_install_without_manifest_is_not_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(eng, "LEGACY_ROOT_DIR", tmp_path / "nowhere")
    engine_dir = tmp_path / "engines" / "voxcpm"
    _fake_installed(engine_dir)
    (engine_dir / "engine.json").unlink()  # interrupted install never wrote the marker
    assert eng.resolve_engine(engine_dir) is None


def test_install_failure_removes_partial_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(eng, "bundled_engine_source", lambda: None)
    engine_dir = tmp_path / "engines" / "voxcpm"
    engine_dir.mkdir(parents=True)
    (engine_dir / "junk").write_text("x")
    logs = []
    inst = eng.VoxCPMEngineInstaller(on_log=lambda m, lvl: logs.append((lvl, m)), engine_dir=engine_dir)

    assert inst.install() is False
    assert not engine_dir.exists()
    assert any(lvl == "ERROR" and "source is missing" in m for lvl, m in logs)


def test_cancel_before_start_cleans_up(tmp_path, monkeypatch):
    src = tmp_path / "src_engine"
    (src / "src" / "voxcpm").mkdir(parents=True)
    (src / "src" / "voxcpm" / "__init__.py").write_text("")
    (src / "voxcpm_worker.py").write_text("")
    (src / eng.REQUIREMENTS_NAME).write_text("")
    monkeypatch.setattr(eng, "bundled_engine_source", lambda: src)
    monkeypatch.setattr(eng, "find_uv", lambda: sys.executable)  # never reached
    engine_dir = tmp_path / "engines" / "voxcpm"
    inst = eng.VoxCPMEngineInstaller(engine_dir=engine_dir)
    inst._cancel.set()
    monkeypatch.setattr(inst._cancel, "clear", lambda: None)  # keep the pre-set cancel

    assert inst.install() is False
    assert not engine_dir.exists()


def test_uninstall_only_touches_engine_dir(tmp_path):
    engine_dir = tmp_path / "data" / "engines" / "voxcpm"
    _fake_installed(engine_dir)
    sibling = tmp_path / "data" / "voices"
    sibling.mkdir(parents=True)
    (sibling / "me.wav").write_text("x")

    assert eng.VoxCPMEngineInstaller(engine_dir=engine_dir).uninstall() is True
    assert not engine_dir.exists()
    assert (sibling / "me.wav").is_file()
