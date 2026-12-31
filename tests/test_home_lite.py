"""Home shortcuts keep their bindings on resize and disappear on the same frame."""
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from desktop_pet.qt_hub.__main__ import demo_snapshot
from desktop_pet.qt_hub.pages import HomePage


class HomeLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = Mock()
        self.page = HomePage(self.owner)
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.page.deleteLater)
        self.data = demo_snapshot()
        self.data['favorites'].append('shortcuts.lock')
        self.page.resize(920, 780)
        self.page.update_snapshot(self.data)

    def test_resize_keeps_binding_and_full_title(self):
        p = self.page
        p.show()
        p.resize(460, 950)
        self.qt.processEvents()
        last = p.favorites.itemAtPosition(1, 1).widget()
        self.assertEqual(last.toolTip(), '锁定电脑')
        p.resize(980, 780)
        self.qt.processEvents()
        self.assertIs(p.favorites.itemAtPosition(0, 3).widget(), last)
        last.click()
        self.owner.dispatch.assert_called_once_with('action.invoke', {'id': 'shortcuts.lock'}, last)

    def test_changed_snapshot_immediately_hides_old_widgets(self):
        p = self.page
        old = [p.task_rows.itemAt(0).widget(), p.favorites.itemAt(0).widget()]
        p.update_snapshot(dict(self.data, todos=[], favorites=[], reminders=[]))
        self.assertTrue(all(w.isHidden() for w in old))
        self.assertTrue(p.reminder.isHidden())
        self.assertEqual(p.favorites.count(), 0)
        self.assertEqual(p.task_rows.itemAt(0).widget().text(), '暂无待办')
