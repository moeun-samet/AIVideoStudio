"""The VoxCPM engine download (gigabytes, minutes). One job for the whole app: it keeps running
while the user moves between Home and the editor, and every Settings page shows it."""
from typing import Callable, Optional

from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal

from src.ui_qt.bridge import call_async

STARTING_TEXT = "កំពុងចាប់ផ្តើមដំឡើង VoxCPM Engine..."
DONE_TEXT = "ដំឡើង VoxCPM Engine ជោគជ័យ ១០០%! អាចប្រើសំឡេង Clone បានហើយ។"
CANCELLED_TEXT = "ការដំឡើងត្រូវបានបោះបង់។"
CANCELLING_TEXT = "កំពុងបោះបង់ការដំឡើង VoxCPM..."


FAILED_TEXT = "ដំឡើងមិនបាន៖ {error}"


def _make_installer(on_progress, on_log):
    from src.services.voxcpm_engine_installer import VoxCPMEngineInstaller
    return VoxCPMEngineInstaller(on_progress=on_progress, on_log=on_log)


class EngineInstall(QObject):
    progress = Signal(float, str)
    finished = Signal(bool, str)              # installed, message
    failed = Signal(str)
    _fromWorker = Signal(float, str)

    def __init__(self, make_installer: Callable = _make_installer, run_async: Callable = call_async,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        self._make, self._run = make_installer, run_async
        self._installer = None
        self._cancelled, self._last_error = False, ""
        self.fraction, self.text = 0.0, ""
        self._fromWorker.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.cancel)     # the pool waits for the job otherwise

    @property
    def running(self) -> bool:
        return self._installer is not None

    def start(self) -> None:
        if self.running:
            return
        self._cancelled, self._last_error = False, ""
        inst = self._installer = self._make(lambda f, m: self._fromWorker.emit(float(f), str(m)), self._on_log)
        self._on_progress(0.02, STARTING_TEXT)
        self._run(inst.install, self._done, self._error)

    def cancel(self) -> None:
        if self.running:
            self._cancelled = True
            self._installer.cancel()
            self._on_progress(self.fraction, CANCELLING_TEXT)

    def _on_log(self, message: str, level: str) -> None:
        if level == "ERROR":                  # worker thread: only remembered
            self._last_error = str(message)

    def _on_progress(self, fraction: float, text: str) -> None:
        if self.running:                      # a late report after the end is dropped
            self.fraction, self.text = fraction, text
            self.progress.emit(fraction, text)

    def _done(self, ok: bool) -> None:
        """install() answers False both when cancelled and when it failed (it logs why)."""
        self._installer = None
        if ok or self._cancelled:
            self.finished.emit(bool(ok), DONE_TEXT if ok else CANCELLED_TEXT)
        else:
            self.failed.emit(FAILED_TEXT.format(error=self._last_error or "?"))

    def _error(self, exc: Exception) -> None:
        self._installer = None
        self.failed.emit(FAILED_TEXT.format(error=exc))


_shared: Optional[EngineInstall] = None


def shared() -> EngineInstall:
    global _shared
    if _shared is None:
        _shared = EngineInstall()
    return _shared
