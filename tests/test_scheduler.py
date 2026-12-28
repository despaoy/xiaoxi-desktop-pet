import unittest
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication

from desktop_pet.core.scheduler import Scheduler


class SchedulerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.scheduler = Scheduler(self.qt)
        self.addCleanup(self.scheduler.close)

    def test_single_shot_releases_job_and_forwards_args(self):
        callback = Mock()
        timer = self.scheduler.call_later(0, callback, 5, 'ok')
        self.qt.processEvents()
        self.qt.processEvents()
        callback.assert_called_once_with(5, 'ok')
        self.assertFalse(self.scheduler._jobs)
        self.scheduler.cancel(timer)

    def test_cancel_and_close_are_idempotent(self):
        callback = Mock()
        timer = self.scheduler.call_later(0, callback)
        self.scheduler.cancel(timer)
        self.scheduler.cancel(None)
        self.scheduler.cancel(timer)
        self.qt.processEvents()
        self.scheduler.call_later(0, callback)
        self.scheduler.close()
        self.assertIsNone(self.scheduler.every(20, callback))
        self.qt.processEvents()
        callback.assert_not_called()

    def test_periodic_callback_can_cancel_itself(self):
        callback = Mock()
        timer = self.scheduler.every(1000, callback)
        callback.side_effect = lambda: self.scheduler.cancel(timer)
        self.assertTrue(timer.isActive())
        timer.timeout.emit()
        self.assertFalse(timer.isActive())
        callback.assert_called_once()
        with self.assertRaises(ValueError):
            self.scheduler.every(0, callback)

    def test_error_does_not_prevent_other_callbacks(self):
        callback = Mock()
        with self.assertLogs(level='ERROR'):
            self.scheduler.call_later(0, Mock(side_effect=RuntimeError('error')))
            self.scheduler.call_later(0, callback)
            self.qt.processEvents()
        callback.assert_called_once()
