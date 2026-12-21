"""
Background work for the editor (plan 2.2): a job runs on the Qt thread pool with plain
inputs, and its result or error comes back to the GUI thread through a queued signal, so
no widget is touched off the GUI thread.
"""
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, Signal


class _Relay(QObject):
    done = Signal(object)
    failed = Signal(object)


class _Job(QRunnable):
    def __init__(self, fn: Callable[[], Any], relay: _Relay):
        super().__init__()
        self.fn, self.relay = fn, relay
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:          # reported on the GUI thread
            self._emit(self.relay.failed, exc)
        else:
            self._emit(self.relay.done, result)

    @staticmethod
    def _emit(signal, value) -> None:
        """A job that ends after the app (or its relay) is gone has no one to tell: Qt
        raises "Signal source has been deleted" from the pool thread then (P5-4)."""
        try:
            signal.emit(value)
        except RuntimeError:
            pass


_live = set()   # relays kept alive until their job reports


def call_async(fn: Callable[[], Any], on_done: Callable[[Any], None],
               on_error: Optional[Callable[[Exception], None]] = None,
               pool: Optional[QThreadPool] = None) -> None:
    """Run fn() on the pool; on_done(result) / on_error(exc) run on the GUI thread."""
    relay = _Relay()
    _live.add(relay)

    def finish(cb, value):
        _live.discard(relay)
        relay.deleteLater()
        if cb is not None:
            cb(value)

    relay.done.connect(lambda r: finish(on_done, r))
    relay.failed.connect(lambda e: finish(on_error, e))
    (pool or QThreadPool.globalInstance()).start(_Job(fn, relay))


def pending() -> int:
    """Jobs whose result has not been delivered yet."""
    return len(_live)


def is_gui_thread() -> bool:
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance()
    return app is not None and QThread.currentThread() is app.thread()
