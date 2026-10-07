"""Run a function on the Qt main (GUI) thread from any thread."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, Qt, QThread, Signal, Slot


class _Invoker(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _run(self, job):
        job()


_invoker: _Invoker | None = None


def install() -> None:
    """Create the invoker on the main thread (call once after QApplication exists)."""
    global _invoker
    if _invoker is None:
        _invoker = _Invoker()


def is_main_thread() -> bool:
    app = QCoreApplication.instance()
    return app is not None and QThread.currentThread() is app.thread()


def call_on_main(fn: Callable[[], Any], wait: bool = False, timeout: float = 3.0) -> Any:
    """Call `fn` on the GUI thread. With wait=True, block until it ran and return its result (or raise)."""
    if _invoker is None or is_main_thread():
        return fn()
    if not wait:
        _invoker.call.emit(fn)
        return None
    done = threading.Event()
    box: dict = {}

    def job():
        try:
            box["result"] = fn()
        except BaseException as e:
            box["error"] = e
        finally:
            done.set()
    _invoker.call.emit(job)
    if not done.wait(timeout):
        raise TimeoutError("the UI thread did not respond")
    if "error" in box:
        raise box["error"]
    return box.get("result")
