"""
Optional Voice Clone engine (VoxCPM) as an on-demand add-on.

The main installer never ships torch. When the user asks for Voice Clone, this module
uses the bundled `uv` to build a private Python 3.12 environment in
DATA_DIR/engines/voxcpm/ with the pinned inference dependencies, then copies the bundled
VoxCPM source and worker next to it:

    engines/voxcpm/
        .venv/            uv venv (torch, transformers, ...)
        python/           uv-managed CPython used by .venv (kept inside the engine dir)
        src/voxcpm/       VoxCPM inference source (from the app bundle)
        voxcpm_worker.py  persistent synthesis daemon
        engine.json       written last: the "installed" marker

The ~2.5 GB model is still downloaded into the Hugging Face cache on first use.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

from src.core.logger import app_logger
from src.core.paths import BUNDLE_DIR, CACHE_DIR, DATA_DIR, LEGACY_ROOT_DIR
from src.utils.platform_utils import IS_MAC, IS_WINDOWS, ensure_executable, no_window_flags

ENGINE_DIR = DATA_DIR / "engines" / "voxcpm"
ENGINE_PYTHON_VERSION = "3.12"
MODEL_SIZE_GB = 2.5
MIN_FREE_GB = 8.0
REQUIREMENTS_NAME = "engine-requirements.txt"


# ---------------------------------------------------------------------------
# Locating things
# ---------------------------------------------------------------------------

def venv_python(venv_dir: Path) -> Path:
    return venv_dir / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def bundled_engine_source() -> Optional[Path]:
    """VoxCPM source shipped with the app (frozen: BUNDLE_DIR/engines/voxcpm; source: ./VoxCPM)."""
    for cand in (BUNDLE_DIR / "engines" / "voxcpm", LEGACY_ROOT_DIR / "VoxCPM"):
        if ((cand / "voxcpm_worker.py").is_file()
                and (cand / "src" / "voxcpm" / "__init__.py").is_file()
                and (cand / REQUIREMENTS_NAME).is_file()):
            return cand
    return None


def find_uv() -> Optional[str]:
    """Bundled uv first (pinned + checksum-verified at build time), then uv on PATH (dev)."""
    name = "uv.exe" if IS_WINDOWS else "uv"
    for cand in (BUNDLE_DIR / "tools" / name, LEGACY_ROOT_DIR / "packaging" / "vendor" / "uv" / name):
        if cand.is_file():
            return ensure_executable(str(cand))
    return shutil.which("uv")


def has_nvidia_gpu() -> bool:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return False
    try:
        r = subprocess.run([exe, "-L"], capture_output=True, text=True, timeout=10, creationflags=no_window_flags())
        return r.returncode == 0 and "GPU" in (r.stdout or "")
    except Exception:
        return False


def estimated_download_gb() -> float:
    """Rough first-install download (Python + libraries), excluding the model."""
    if IS_MAC:
        return 1.0
    return 3.5 if has_nvidia_gpu() else 1.2


@dataclass
class EngineLocation:
    python: Path
    worker: Path
    cwd: Path
    kind: str           # "installed" (add-on) or "legacy" (developer VoxCPM/.venv)
    device: str = ""


def read_manifest(engine_dir: Path = ENGINE_DIR) -> Optional[dict]:
    try:
        return json.loads((engine_dir / "engine.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def resolve_engine(engine_dir: Path = ENGINE_DIR) -> Optional[EngineLocation]:
    """Resolution order: installed add-on -> developer VoxCPM/.venv checkout -> None."""
    manifest = read_manifest(engine_dir)
    py, worker = venv_python(engine_dir / ".venv"), engine_dir / "voxcpm_worker.py"
    if manifest and py.is_file() and worker.is_file():
        return EngineLocation(py, worker, engine_dir, "installed", str(manifest.get("device", "")))

    legacy = LEGACY_ROOT_DIR / "VoxCPM"
    py, worker = venv_python(legacy / ".venv"), legacy / "voxcpm_worker.py"
    if py.exists() and worker.is_file():
        return EngineLocation(py, worker, legacy, "legacy")
    return None


# ---------------------------------------------------------------------------
# Install / uninstall
# ---------------------------------------------------------------------------

class EngineInstallCancelled(Exception):
    pass


class VoxCPMEngineInstaller:
    """Blocking install/uninstall; run install() in a worker thread.

    on_progress(fraction 0..1, message) and on_log(message, level) are called from that
    thread: UI code must marshal them onto the Tk thread (e.g. widget.after)."""

    def __init__(
        self,
        on_progress: Optional[Callable[[float, str], None]] = None,
        on_log: Optional[Callable[[str, str], None]] = None,
        engine_dir: Path = ENGINE_DIR,
    ):
        self.engine_dir = Path(engine_dir)
        self._on_progress = on_progress or (lambda f, m: None)
        self._on_log = on_log or (lambda m, lvl: None)
        self._cancel = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._fraction = 0.0

    # -- callbacks ---------------------------------------------------------
    def _progress(self, fraction: float, msg: str) -> None:
        self._fraction = max(self._fraction, min(1.0, fraction))
        self._on_progress(self._fraction, msg)

    def _log(self, msg: str, level: str = "INFO") -> None:
        getattr(app_logger, level.lower() if level.lower() in ("info", "warning", "error") else "info")(f"[VoxCPM engine] {msg}")
        self._on_log(msg, level)

    def cancel(self) -> None:
        self._cancel.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise EngineInstallCancelled()

    # -- subprocess helper ------------------------------------------------
    def _uv_env(self) -> dict:
        env = dict(os.environ)
        env.update({
            "UV_CACHE_DIR": str(CACHE_DIR / "uv"),
            "UV_PYTHON_INSTALL_DIR": str(self.engine_dir / "python"),
            "UV_PYTHON_PREFERENCE": "only-managed",
            "UV_NO_CONFIG": "1",
            "UV_NO_PROGRESS": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        env.pop("VIRTUAL_ENV", None)
        return env

    def _run(self, cmd: List[str], stage: str, lo: float, hi: float, cwd: Optional[Path] = None,
             timeout_s: int = 3600) -> List[str]:
        """Run a command, stream its output to the log, nudge progress lo->hi as lines arrive."""
        self._check_cancel()
        self._log(f"$ {' '.join(Path(c).name if i == 0 else c for i, c in enumerate(cmd))}")
        lines: List[str] = []
        start = time.time()
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            cwd=str(cwd) if cwd else None, env=self._uv_env(),
            text=True, encoding="utf-8", errors="replace", creationflags=no_window_flags(),
        )
        try:
            assert self._proc.stdout is not None
            for raw in self._proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                lines.append(line)
                self._log(line)
                low = line.lower()
                if "resolved" in low:
                    self._progress(lo + (hi - lo) * 0.2, stage)
                elif "downloading" in low or "downloaded" in low:
                    self._progress(min(hi - 0.02, self._fraction + (hi - lo) * 0.04), f"{stage} — {line.strip()[:70]}")
                elif "prepared" in low:
                    self._progress(lo + (hi - lo) * 0.85, stage)
                if self._cancel.is_set():
                    break
                if time.time() - start > timeout_s:
                    self._proc.kill()
                    raise RuntimeError(f"{stage}: timed out after {timeout_s}s")
            rc = self._proc.wait()
        finally:
            self._proc = None
        self._check_cancel()
        if rc != 0:
            tail = "\n".join(lines[-15:])
            raise RuntimeError(f"{stage} failed (exit {rc}).\n{tail}")
        self._progress(hi, stage)
        return lines

    # -- public API -----------------------------------------------------------
    def install(self) -> bool:
        """Build the engine. Returns True on success; on failure or cancel the partial
        engine folder is removed and False is returned."""
        self._cancel.clear()
        self._fraction = 0.0
        try:
            src = bundled_engine_source()
            if src is None:
                raise RuntimeError("VoxCPM source is missing from this build of the app.")
            uv = find_uv()
            if not uv:
                raise RuntimeError("The bundled 'uv' installer tool is missing from this build of the app.")

            parent = self.engine_dir.parent
            parent.mkdir(parents=True, exist_ok=True)
            free_gb = shutil.disk_usage(parent).free / 1024 ** 3
            if free_gb < MIN_FREE_GB:
                raise RuntimeError(f"Not enough disk space: {free_gb:.1f} GB free, {MIN_FREE_GB:.0f} GB needed.")

            self._progress(0.02, "កំពុងរៀបចំ (Preparing)...")
            if self.engine_dir.exists():
                self._log("Removing a previous partial/old engine install")
                shutil.rmtree(self.engine_dir, ignore_errors=True)
            self.engine_dir.mkdir(parents=True)

            venv_dir = self.engine_dir / ".venv"
            self._run([uv, "venv", "--python", ENGINE_PYTHON_VERSION, str(venv_dir)],
                      "កំពុងដំឡើង Python 3.12 (Installing Python)", 0.03, 0.12)
            py = venv_python(venv_dir)

            pip_cmd = [uv, "pip", "install", "--python", str(py), "-r", str(src / REQUIREMENTS_NAME)]
            if not IS_MAC:
                # uv detects the NVIDIA driver and picks the matching CUDA wheels, else CPU wheels
                pip_cmd += ["--torch-backend", "auto"]
            self._run(pip_cmd, "កំពុងទាញយក PyTorch & Libraries (Downloading)", 0.12, 0.85)

            self._progress(0.87, "កំពុងចម្លង VoxCPM Engine (Copying engine files)...")
            shutil.copytree(src / "src" / "voxcpm", self.engine_dir / "src" / "voxcpm",
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            shutil.copy2(src / "voxcpm_worker.py", self.engine_dir / "voxcpm_worker.py")
            if (src / "LICENSE").is_file():
                shutil.copy2(src / "LICENSE", self.engine_dir / "LICENSE")
            self._check_cancel()

            probe = (
                "import sys, json; sys.path.insert(0, 'src');"
                "import torch, voxcpm.core;"
                "dev = 'cuda' if torch.cuda.is_available() else ("
                "'mps' if getattr(torch.backends, 'mps', None) and torch.backends.mps.is_available() else 'cpu');"
                "print('AIVS_PROBE ' + json.dumps({'torch': torch.__version__, 'device': dev}))"
            )
            out = self._run([str(py), "-c", probe], "កំពុងពិនិត្យ Engine (Verifying)", 0.88, 0.97,
                            cwd=self.engine_dir, timeout_s=600)
            info = {}
            for line in out:
                if line.startswith("AIVS_PROBE "):
                    info = json.loads(line[len("AIVS_PROBE "):])
            if not info:
                raise RuntimeError("Engine verification did not report a result.")

            from src.__version__ import __version__ as app_version
            manifest = {
                "engine": "voxcpm",
                "installed_at": datetime.now().isoformat(timespec="seconds"),
                "app_version": app_version,
                "python": ENGINE_PYTHON_VERSION,
                "torch": info.get("torch"),
                "device": info.get("device"),
                "platform": sys.platform,
            }
            (self.engine_dir / "engine.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            self._progress(1.0, f"ដំឡើងរួចរាល់ (Installed) — torch {info.get('torch')} on {info.get('device')}")
            self._log(f"Voice Clone engine installed: torch {info.get('torch')}, device {info.get('device')}", "SUCCESS")
            return True

        except EngineInstallCancelled:
            self._log("Installation cancelled", "WARNING")
            self._cleanup()
            return False
        except Exception as exc:
            self._log(f"Installation failed: {exc}", "ERROR")
            self._cleanup()
            return False

    def _cleanup(self) -> None:
        shutil.rmtree(self.engine_dir, ignore_errors=True)

    def uninstall(self) -> bool:
        """Remove the add-on engine folder only (never the developer VoxCPM/.venv or the HF model cache)."""
        try:
            from src.services.vocpm_service import shutdown_clone_daemon
            shutdown_clone_daemon()
        except Exception:
            pass
        if not self.engine_dir.exists():
            return True
        shutil.rmtree(self.engine_dir, ignore_errors=True)
        ok = not self.engine_dir.exists()
        self._log("Voice Clone engine removed" if ok else f"Could not fully remove {self.engine_dir}",
                  "SUCCESS" if ok else "WARNING")
        return ok
