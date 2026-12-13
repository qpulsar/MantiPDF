"""Small helper to run blocking work (network / AI calls) off the GUI thread.

Usage:
    run_in_background(fn, arg1, arg2, on_result=callback, on_error=err_callback)

Callbacks are always invoked on the GUI thread (queued signal delivery), so
they may safely touch widgets. IMPORTANT: ``fn`` must never touch PyMuPDF
documents or Qt widgets - extract all data on the GUI thread first.
"""
import logging
import traceback

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal, pyqtSlot

logger = logging.getLogger("worker")

# Keep strong references to running tasks so their signal objects are not
# garbage-collected before the queued signals are delivered.
_active = set()


class _Signals(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    finished = pyqtSignal()


class _Task(QRunnable):
    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = _Signals()
        self.setAutoDelete(True)

    @pyqtSlot()
    def run(self):
        try:
            res = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # never let an exception escape a thread
            logger.error("Background task failed: %s\n%s", e, traceback.format_exc())
            self.signals.error.emit(str(e))
        else:
            self.signals.result.emit(res)
        finally:
            self.signals.finished.emit()


def run_in_background(fn, *args, on_result=None, on_error=None, on_finished=None, **kwargs):
    task = _Task(fn, args, kwargs)
    signals = task.signals
    _active.add(signals)
    if on_result:
        signals.result.connect(on_result)
    if on_error:
        signals.error.connect(on_error)
    if on_finished:
        signals.finished.connect(on_finished)
    signals.finished.connect(lambda: _active.discard(signals))
    QThreadPool.globalInstance().start(task)
    return signals
