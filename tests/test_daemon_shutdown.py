"""Phase 0a-9: the VoxCPM clone daemon is stopped when the app closes (bug F18: it kept running,
holding the model in memory, after the window closed)."""
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from src.services import vocpm_service

# Stand-in for the daemon: reads JSON lines and exits on {"cmd": "exit"}, like voxcpm_worker.py
DUMMY = (
    "import json, sys\n"
    "for line in sys.stdin:\n"
    "    if json.loads(line).get('cmd') == 'exit':\n"
    "        sys.exit(0)\n"
)
# A daemon that ignores the exit command, so shutdown has to kill it
STUBBORN = "import sys, time\nfor line in sys.stdin:\n    time.sleep(60)\n"


def _spawn(code):
    return subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)


@pytest.fixture
def daemon(monkeypatch):
    d = vocpm_service._PersistentVoxCPMDaemon()
    monkeypatch.setattr(vocpm_service, "_VOXCPM_DAEMON", d)
    yield d
    if d._proc is not None and d._proc.poll() is None:
        d._proc.kill()


def test_shutdown_ends_the_daemon_within_5s(daemon):
    daemon._proc = proc = _spawn(DUMMY)
    t0 = time.monotonic()
    vocpm_service.shutdown_clone_daemon()
    assert proc.wait(timeout=5) == 0
    assert time.monotonic() - t0 < 5


def test_shutdown_kills_a_daemon_that_ignores_exit(daemon, monkeypatch):
    monkeypatch.setattr(vocpm_service, "DAEMON_EXIT_TIMEOUT_S", 0.5)
    daemon._proc = proc = _spawn(STUBBORN)
    vocpm_service.shutdown_clone_daemon()
    assert proc.wait(timeout=5) is not None


def test_shutdown_does_not_wait_for_a_running_synthesis(daemon):
    """A clone render holds the daemon lock for its whole duration; closing must not block on it."""
    daemon._proc = proc = _spawn(DUMMY)
    daemon._lock.acquire()  # a synthesis in progress
    try:
        t = threading.Thread(target=vocpm_service.shutdown_clone_daemon)
        t0 = time.monotonic()
        t.start()
        t.join(5)
        assert not t.is_alive() and time.monotonic() - t0 < 5
        assert proc.wait(timeout=5) == 0
    finally:
        daemon._lock.release()


def test_interpreter_exit_stops_the_daemon(tmp_path):
    """Run a real interpreter that starts a dummy daemon and exits normally: the atexit hook must
    send the exit command. The dummy writes a marker only when it receives that command (if the
    hook did not run, it would just see its stdin close and leave no marker)."""
    marker = tmp_path / "exited"
    dummy = (
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    if json.loads(line).get('cmd') == 'exit':\n"
        f"        open({str(marker)!r}, 'w').close()\n"
        "        sys.exit(0)\n"
    )
    script = (
        "import subprocess, sys\n"
        "from src.services import vocpm_service\n"
        f"p = subprocess.Popen([sys.executable, '-c', {dummy!r}], stdin=subprocess.PIPE, text=True)\n"
        "vocpm_service._VOXCPM_DAEMON._proc = p\n"
    )
    root = Path(__file__).resolve().parent.parent
    subprocess.run([sys.executable, "-c", script], cwd=root, check=True, timeout=30)
    deadline = time.monotonic() + 5
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert marker.exists(), "the daemon did not get the exit command at interpreter exit"


def test_main_window_close_stops_the_daemon(monkeypatch):
    from types import SimpleNamespace
    from src.ui import main_window

    calls = []
    monkeypatch.setattr(main_window, "shutdown_clone_daemon", lambda: calls.append("shutdown"))
    fake = SimpleNamespace(tab_studio=None, _tab_clone=None,
                           withdraw=lambda: calls.append("withdraw"), destroy=lambda: calls.append("destroy"))
    main_window.MainWindow._on_close(fake)
    assert calls == ["withdraw", "shutdown", "destroy"]
