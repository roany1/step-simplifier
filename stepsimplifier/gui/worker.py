"""Background execution of long geometric operations (keeps the UI responsive)."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QThread, Signal, Slot


class _Job(QObject):
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs

    @Slot()
    def run(self):
        try:
            if self.kwargs.get("progress") is True:
                self.kwargs["progress"] = self._report
            res = self.fn(*self.args, **self.kwargs)
            self.done.emit(res)
        except Exception as exc:  # pragma: no cover - surfaced to the UI
            self.failed.emit(f"{exc}\n\n{traceback.format_exc()}")

    def _report(self, frac: float, msg: str = ""):
        self.progress.emit(float(frac), str(msg))


class Runner(QObject):
    """Runs one job at a time in a QThread; callbacks run in the GUI thread."""
    started = Signal(str)
    progress = Signal(float, str)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread = None
        self._job = None
        self._on_done = None
        self._on_error = None
        self.busy = False

    def run(self, label: str, fn, *args, on_done=None, on_error=None, **kwargs):
        if self.busy:
            return False
        self.busy = True
        self._on_done, self._on_error = on_done, on_error
        th = QThread()
        job = _Job(fn, args, kwargs)
        job.moveToThread(th)
        th.started.connect(job.run)
        job.progress.connect(self._prog)
        job.done.connect(self._ok)
        job.failed.connect(self._err)
        self._thread, self._job = th, job
        self.started.emit(label)
        th.start()
        return True

    @Slot(float, str)
    def _prog(self, f, msg):
        self.progress.emit(f, msg)

    def _stop(self):
        th = self._thread
        if th is not None:
            th.quit()
            th.wait()
        self._thread = None
        self._job = None
        self.busy = False
        self.finished.emit()

    @Slot(object)
    def _ok(self, res):
        cb = self._on_done
        self._stop()
        if cb:
            cb(res)

    @Slot(str)
    def _err(self, msg):
        cb = self._on_error
        self._stop()
        if cb:
            cb(msg)
