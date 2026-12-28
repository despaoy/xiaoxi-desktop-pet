"""Lifetime-bound timers owned by the application's Qt thread."""
import logging

from PySide6.QtCore import QObject, QTimer, Slot


class Scheduler(QObject):
    """Use Qt's event dispatcher for delayed and periodic work, with no polling loop."""

    def __init__(self, parent):
        super().__init__(parent)
        self.closed = False
        self._jobs = {}

    def call_later(self, ms, callback, *args):
        return self._schedule(ms, True, callback, args)

    def every(self, ms, callback, *args):
        if ms < 1:
            raise ValueError('Periodic timers require a positive interval')
        return self._schedule(ms, False, callback, args)

    def _schedule(self, ms, once, callback, args):
        if self.closed:
            return None
        timer = QTimer(self)
        timer.setSingleShot(once)
        timer.timeout.connect(self._dispatch)
        self._jobs[timer] = (callback, args)
        timer.start(max(0, int(ms)))
        return timer

    @Slot()
    def _dispatch(self):
        timer = self.sender()
        job = self._jobs.get(timer)
        if job is None:
            return
        if timer.isSingleShot():
            self.cancel(timer)
        callback, args = job
        try:
            callback(*args)
        except Exception:
            logging.exception('Scheduled callback failed: %s', getattr(callback, '__name__', type(callback).__name__))

    def cancel(self, timer):
        if self._jobs.pop(timer, None) is not None:
            timer.stop()
            timer.deleteLater()

    def close(self):
        self.closed = True
        for timer in tuple(self._jobs):
            self.cancel(timer)
